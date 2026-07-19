from fastapi import APIRouter, HTTPException

from app.agent.loop import agent
from app.core.config import settings
from app.execution.plan_store import plan_store
from app.resolve.account import resolve_context
from app.schemas import (
    AgentChatRequest,
    AgentChatResponse,
    ConfirmRequest,
    ExecutionOutcome,
)

router = APIRouter()


@router.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok", "service": "aws-agent", "version": settings.app_version}


@router.post("/v1/agent/chat", response_model=AgentChatResponse)
def agent_chat(request: AgentChatRequest) -> AgentChatResponse:
    """One conversational turn.

    Returns either a plain reply (chat / read answer) or a plan awaiting confirmation
    (for create/update/delete). Conversation history is supplied by the caller.
    """
    return agent.chat(request)


@router.post("/v1/agent/plan/{plan_id}/confirm", response_model=ExecutionOutcome)
def confirm_plan(plan_id: str, request: ConfirmRequest) -> ExecutionOutcome:
    """Approve and execute a previously proposed plan (runs its write steps in order)."""
    plan = plan_store.pop(plan_id, user_id=request.user_id)
    if plan is None:
        raise HTTPException(status_code=404, detail="Plan not found, already confirmed, or expired.")

    credentials, region, defaults = resolve_context(
        agent.resolver,
        cloud_account_id=request.cloud_account_id,
        credentials_override=request.credentials,
        region_override=request.region,
    )
    return agent.executor.execute_plan(
        plan, region=region, credentials=credentials, defaults=defaults
    )
