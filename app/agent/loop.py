import json
import logging

import anthropic

from app.agent.prompt import system_prompt
from app.agent.tools import TOOLS
from app.core.config import settings
from app.execution.executor import AwsError, AwsExecutor, cli_preview
from app.execution.plan_store import plan_store
from app.resolve.account import AccountResolver, default_resolver, resolve_context
from app.schemas import ActionPlan, AgentChatRequest, AgentChatResponse, PlanStep

logger = logging.getLogger(__name__)

_MAX_TOOL_RESULT_CHARS = 60_000


class AwsAgent:
    """AWS-specialist agent: a Claude tool-use loop.

    - plain question  -> Claude answers in text (no tool)               -> kind="reply"
    - read request    -> Claude calls aws_read (executed in-loop)       -> kind="reply" (with data)
    - change request  -> Claude calls propose_aws_change (not executed) -> kind="plan"
    """

    def __init__(
        self,
        executor: AwsExecutor | None = None,
        resolver: AccountResolver | None = None,
    ) -> None:
        self.executor = executor or AwsExecutor()
        self.resolver = resolver or default_resolver()
        self._client: anthropic.Anthropic | None = None

    def _get_client(self) -> anthropic.Anthropic:
        if self._client is None:
            self._client = anthropic.Anthropic(api_key=settings.anthropic_api_key)
        return self._client

    def chat(self, request: AgentChatRequest) -> AgentChatResponse:
        if not settings.anthropic_api_key:
            return AgentChatResponse(
                kind="reply", conversation_id=request.conversation_id,
                response="The agent is not configured with an Anthropic API key.",
            )

        credentials, region, defaults = resolve_context(
            self.resolver,
            cloud_account_id=request.cloud_account_id,
            credentials_override=request.credentials,
            region_override=request.region,
        )

        client = self._get_client()
        messages: list[dict] = [{"role": t.role, "content": t.content} for t in request.history]
        messages.append({"role": "user", "content": request.message})

        for _ in range(settings.max_agent_steps):
            response = client.messages.create(
                model=settings.anthropic_model,
                max_tokens=settings.max_tokens,
                system=system_prompt(region, defaults),
                tools=TOOLS,
                messages=messages,
            )

            if response.stop_reason != "tool_use":
                text = "".join(b.text for b in response.content if b.type == "text").strip()
                return AgentChatResponse(
                    kind="reply", response=text or "(no response)",
                    conversation_id=request.conversation_id,
                )

            # Record the assistant turn (may contain text + tool_use blocks).
            messages.append({"role": "assistant", "content": response.content})

            # A proposed change ends the turn: build a plan and wait for confirmation.
            proposal = next(
                (b for b in response.content
                 if b.type == "tool_use" and b.name == "propose_aws_change"),
                None,
            )
            if proposal is not None:
                plan = self._build_plan(proposal.input)
                plan_store.store(plan, user_id=request.user_id)
                return AgentChatResponse(
                    kind="plan", response=self._plan_text(plan),
                    conversation_id=request.conversation_id, plan=plan,
                )

            # Otherwise execute the read tool call(s) and feed results back.
            tool_results = [
                self._run_read(block, region, credentials, defaults)
                for block in response.content
                if block.type == "tool_use"
            ]
            messages.append({"role": "user", "content": tool_results})

        return AgentChatResponse(
            kind="reply", conversation_id=request.conversation_id,
            response="I couldn't complete that within the allowed number of steps. "
                     "Please refine your request.",
        )

    def _run_read(self, block, region: str, credentials: dict | None, defaults: dict) -> dict:
        if block.name != "aws_read":
            return self._tool_error(block.id, f"Unknown tool '{block.name}'.")
        if not settings.execution_enabled:
            return self._tool_error(block.id, "Execution is disabled; cannot read live data.")

        inp = block.input or {}
        try:
            data = self.executor.run_read(
                inp.get("service", ""), inp.get("method", ""), inp.get("parameters") or {},
                region=region, credentials=credentials, defaults=defaults,
            )
            content = json.dumps(data, default=str)
            if len(content) > _MAX_TOOL_RESULT_CHARS:
                content = content[:_MAX_TOOL_RESULT_CHARS] + "...(truncated)"
            return {"type": "tool_result", "tool_use_id": block.id, "content": content}
        except AwsError as exc:
            return self._tool_error(block.id, str(exc))
        except Exception as exc:  # noqa: BLE001
            logger.exception("aws_read failed")
            return self._tool_error(block.id, f"Unexpected error: {exc}")

    @staticmethod
    def _tool_error(tool_use_id: str, message: str) -> dict:
        return {"type": "tool_result", "tool_use_id": tool_use_id, "content": message, "is_error": True}

    @staticmethod
    def _build_plan(data: dict) -> ActionPlan:
        steps: list[PlanStep] = []
        for raw in data.get("steps", []):
            params = raw.get("parameters") or {}
            steps.append(
                PlanStep(
                    id=raw["id"], description=raw["description"],
                    service=raw["service"], method=raw["method"], parameters=params,
                    preview_command=cli_preview(raw["service"], raw["method"], params),
                )
            )
        return ActionPlan(
            summary=data.get("summary", "Proposed AWS changes."),
            risk_level=data.get("risk", "MEDIUM"),
            requires_confirmation=True, steps=steps,
        )

    @staticmethod
    def _plan_text(plan: ActionPlan) -> str:
        lines = [
            plan.summary, "",
            f"Risk: {plan.risk_level} — this needs your confirmation before running.", "",
            "Planned steps:",
        ]
        for i, step in enumerate(plan.steps, 1):
            lines.append(f"{i}. {step.description}")
            if step.preview_command:
                lines.append(f"   `{step.preview_command}`")
        return "\n".join(lines)


agent = AwsAgent()
