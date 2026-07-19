"""Resolve everything the agent needs to act on an AWS account.

The agent is given a non-secret `cloud_account_id` reference and resolves the account's
credentials, default parameters, and region through an `AccountResolver`. This keeps secrets
out of the chat payload (they never transit chat-core) and keeps the resolver swappable:

- `EnvAccountResolver`  -> local/testing: reads the agent's own settings/.env.
- `CoreApiAccountResolver` -> production stub: fetch from core-api by cloud_account_id.
"""

from abc import ABC, abstractmethod
from dataclasses import dataclass, field

from app.core.config import settings


@dataclass
class ResolvedAccount:
    credentials: dict[str, str] = field(default_factory=dict)       # boto3 client kwargs
    default_parameters: dict[str, str] = field(default_factory=dict)  # {region, vpc, subnet, ...}
    region: str | None = None


class AccountResolver(ABC):
    @abstractmethod
    def resolve(self, cloud_account_id: str | None) -> ResolvedAccount:
        raise NotImplementedError


class EnvAccountResolver(AccountResolver):
    """Local/testing resolver. Credentials + defaults come from the agent's own .env.

    Single-account mode: `cloud_account_id` is accepted but ignored.
    """

    def resolve(self, cloud_account_id: str | None) -> ResolvedAccount:
        return ResolvedAccount(
            credentials=settings.aws_credentials(),
            default_parameters=settings.default_parameters(),
            region=settings.aws_region,
        )


class CoreApiAccountResolver(AccountResolver):
    """Production resolver (stub): fetch the account bundle from core-api by id.

    Intended contract:
        GET {base_url}/v1/provider-connections/{cloud_account_id}/resolve
        -> { "credentials": {...}, "default_parameters": {...}, "region": "eu-west-3" }
    Wire this (httpx + service-token auth) when core-api is connected.
    """

    def __init__(self, base_url: str, timeout: float = 30.0) -> None:
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout

    def resolve(self, cloud_account_id: str | None) -> ResolvedAccount:
        raise NotImplementedError(
            "CoreApiAccountResolver is not wired yet. Use EnvAccountResolver for local testing."
        )


def default_resolver() -> AccountResolver:
    """The resolver the app uses. Env-backed for now; swap for CoreApiAccountResolver later."""
    return EnvAccountResolver()


def resolve_context(
    resolver: AccountResolver,
    *,
    cloud_account_id: str | None,
    credentials_override: dict[str, str] | None = None,
    region_override: str | None = None,
) -> tuple[dict[str, str], str, dict[str, str]]:
    """Return (credentials, region, default_parameters), applying request-level overrides.

    Precedence: explicit request value > resolved account > settings default.
    """
    account = resolver.resolve(cloud_account_id)
    credentials = credentials_override or account.credentials
    region = region_override or account.region or settings.aws_region
    return credentials, region, account.default_parameters
