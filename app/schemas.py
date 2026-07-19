from typing import Any, Literal
from uuid import uuid4

from pydantic import BaseModel, Field


class ChatTurn(BaseModel):
    role: Literal["user", "assistant"]
    content: str


class AgentChatRequest(BaseModel):
    """One chat turn. Conversation history is owned by another service and passed in."""

    user_id: str
    conversation_id: str | None = None
    # Reference to the cloud account to act on. The agent resolves credentials + defaults
    # from this (via core-api later); None -> local .env fallback. Non-secret identifier.
    cloud_account_id: str | None = None
    message: str
    history: list[ChatTurn] = Field(default_factory=list)
    # Optional overrides. Normally absent — resolved from cloud_account_id instead.
    region: str | None = None
    credentials: dict[str, str] | None = None


class PlanStep(BaseModel):
    id: str
    description: str
    service: str
    method: str
    parameters: dict[str, Any] = Field(default_factory=dict)
    preview_command: str | None = None


class ActionPlan(BaseModel):
    plan_id: str = Field(default_factory=lambda: f"plan_{uuid4().hex}")
    summary: str
    risk_level: Literal["MEDIUM", "HIGH"] = "MEDIUM"
    requires_confirmation: bool = True
    steps: list[PlanStep] = Field(default_factory=list)


class AgentChatResponse(BaseModel):
    kind: Literal["reply", "plan"]
    response: str
    conversation_id: str | None = None
    # Present only when kind == "plan".
    plan: ActionPlan | None = None


class ConfirmRequest(BaseModel):
    user_id: str
    cloud_account_id: str | None = None
    region: str | None = None
    credentials: dict[str, str] | None = None


class StepResult(BaseModel):
    id: str
    service: str
    method: str
    success: bool
    response: dict[str, Any] | None = None
    error: str | None = None


class ExecutionOutcome(BaseModel):
    executed: bool
    success: bool
    message: str
    steps: list[StepResult] = Field(default_factory=list)
