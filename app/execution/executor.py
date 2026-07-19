import json
import re
from typing import Any

import boto3
import botocore.exceptions

from app.core.config import settings
from app.schemas import ActionPlan, ExecutionOutcome, StepResult

# boto3 methods considered read-only. The aws_read tool is restricted to these so reads can
# run without confirmation safely.
READ_ONLY_PREFIXES = ("describe", "list", "get", "head", "lookup", "batch_get", "search")

_REF_PATTERN = re.compile(r"\{\{\s*([^{}]+?)\s*\}\}")


class AwsError(Exception):
    """A validation or AWS-call error we want to surface (to the user or back to the model)."""


def is_read_method(method: str) -> bool:
    return method.startswith(READ_ONLY_PREFIXES)


def _serialize(obj: Any) -> Any:
    # boto3 responses can contain datetimes and other non-JSON-serializable values.
    return json.loads(json.dumps(obj, default=str))


def cli_preview(service: str, method: str, parameters: dict[str, Any] | None) -> str:
    """Best-effort human-readable AWS CLI-ish preview of a boto3 call."""
    parts = [f"aws {service} {method.replace('_', '-')}"]
    for key, value in (parameters or {}).items():
        flag = "--" + re.sub(r"(?<!^)(?=[A-Z])", "-", key).lower()
        if isinstance(value, (dict, list)):
            parts.append(f"{flag} '{json.dumps(value, default=str)}'")
        else:
            parts.append(f"{flag} {value}")
    return " ".join(parts)


class AwsExecutor:
    def __init__(self) -> None:
        self._available_services = set(boto3.Session().get_available_services())

    # --- client + validation ---------------------------------------------------
    def _client(self, service: str, region: str | None, credentials: dict[str, str] | None):
        creds = {k: v for k, v in (credentials or settings.aws_credentials()).items() if v}
        return boto3.client(service, region_name=region or settings.aws_region, **creds)

    def _validate_service(self, service: str) -> None:
        if service not in self._available_services:
            raise AwsError(f"Unknown AWS service '{service}'.")

    @staticmethod
    def _validate_method(client, service: str, method: str) -> None:
        if method.startswith("_") or not hasattr(client, method):
            raise AwsError(f"Unknown method '{service}.{method}'.")

    def _call(self, service: str, method: str, parameters: dict, region, credentials) -> dict:
        self._validate_service(service)
        client = self._client(service, region, credentials)
        self._validate_method(client, service, method)
        try:
            response = getattr(client, method)(**(parameters or {}))
        except botocore.exceptions.ParamValidationError as exc:
            raise AwsError(f"Invalid parameters for {service}.{method}: {exc}") from exc
        except botocore.exceptions.ClientError as exc:
            raise AwsError(f"AWS error calling {service}.{method}: {exc}") from exc
        if isinstance(response, dict):
            response.pop("ResponseMetadata", None)
        return _serialize(response)

    # --- reads (auto-executed in the loop) --------------------------------------
    def run_read(
        self,
        service: str,
        method: str,
        parameters: dict[str, Any] | None,
        region: str | None = None,
        credentials: dict[str, str] | None = None,
        defaults: dict[str, str] | None = None,
    ) -> dict:
        if not is_read_method(method):
            raise AwsError(
                f"'{service}.{method}' is not a read-only operation. Use propose_aws_change "
                "for anything that creates, updates, or deletes."
            )
        # Resolve any {{default.*}} tokens (reads have no prior-step outputs).
        params = self._resolve_refs(parameters or {}, {}, defaults or {})
        return self._call(service, method, params, region, credentials)

    # --- writes (executed on confirmation) --------------------------------------
    def execute_plan(
        self,
        plan: ActionPlan,
        region: str | None = None,
        credentials: dict[str, str] | None = None,
        defaults: dict[str, str] | None = None,
    ) -> ExecutionOutcome:
        if not settings.execution_enabled:
            return ExecutionOutcome(
                executed=False, success=False,
                message="Execution is disabled by server configuration.",
            )

        defaults = defaults or {}
        outputs: dict[str, Any] = {}
        results: list[StepResult] = []
        all_ok = True

        for step in plan.steps:
            try:
                params = self._resolve_refs(step.parameters, outputs, defaults)
                response = self._call(step.service, step.method, params, region, credentials)
                outputs[step.id] = response
                results.append(
                    StepResult(id=step.id, service=step.service, method=step.method,
                               success=True, response=response)
                )
            except Exception as exc:  # noqa: BLE001 - report, don't crash
                all_ok = False
                results.append(
                    StepResult(id=step.id, service=step.service, method=step.method,
                               success=False, error=str(exc))
                )
                break  # stop on first failure; no auto-rollback

        message = (
            "All steps completed successfully." if all_ok
            else "Execution stopped after a step failed."
        )
        return ExecutionOutcome(executed=True, success=all_ok, message=message, steps=results)

    # --- {{step_id.Field}} and {{default.key}} reference resolution -------------
    def _resolve_refs(self, value: Any, outputs: dict[str, Any], defaults: dict[str, Any]) -> Any:
        if isinstance(value, dict):
            return {k: self._resolve_refs(v, outputs, defaults) for k, v in value.items()}
        if isinstance(value, list):
            return [self._resolve_refs(v, outputs, defaults) for v in value]
        if isinstance(value, str):
            return self._resolve_str(value, outputs, defaults)
        return value

    def _resolve_str(self, value: str, outputs: dict[str, Any], defaults: dict[str, Any]) -> Any:
        whole = _REF_PATTERN.fullmatch(value.strip())
        if whole:
            # Whole string is a single reference -> return the resolved (possibly non-str) value.
            return self._lookup(whole.group(1), outputs, defaults)
        # Inline reference(s) -> substitute as strings.
        return _REF_PATTERN.sub(lambda m: str(self._lookup(m.group(1), outputs, defaults)), value)

    def _lookup(self, path: str, outputs: dict[str, Any], defaults: dict[str, Any]) -> Any:
        tokens = self._tokenize(path)
        if not tokens:
            raise AwsError(f"Invalid reference '{{{{{path}}}}}'.")

        # Account defaults: {{default.<key>}} -> trusted value from the defaults dict.
        if tokens[0] == "default":
            if len(tokens) < 2:
                raise AwsError(f"Invalid default reference '{{{{{path}}}}}'.")
            key = tokens[1]
            if key not in defaults:
                raise AwsError(
                    f"No account default named '{key}'. Available: "
                    f"{', '.join(sorted(defaults)) or '(none)'}."
                )
            cursor: Any = defaults[key]
            remaining = tokens[2:]
        else:
            # Prior step output: {{step_id.Field[...]}}
            step_id = tokens[0]
            if step_id not in outputs:
                raise AwsError(f"Reference to unknown or not-yet-run step '{step_id}'.")
            cursor = outputs[step_id]
            remaining = tokens[1:]

        for token in remaining:
            try:
                cursor = cursor[token]
            except (KeyError, IndexError, TypeError) as exc:
                raise AwsError(f"Could not resolve reference '{{{{{path}}}}}': {exc}") from exc
        return cursor

    @staticmethod
    def _tokenize(path: str) -> list[Any]:
        # "run.Instances[0].InstanceId" -> ["run", "Instances", 0, "InstanceId"]
        tokens: list[Any] = []
        for part in path.split("."):
            match = re.match(r"^([^\[\]]+)((?:\[\d+\])*)$", part)
            if not match:
                tokens.append(part)
                continue
            tokens.append(match.group(1))
            for index in re.findall(r"\[(\d+)\]", match.group(2)):
                tokens.append(int(index))
        return tokens
