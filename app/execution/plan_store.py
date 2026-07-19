import time
from dataclasses import dataclass

from app.schemas import ActionPlan

_DEFAULT_TTL_SECONDS = 15 * 60


@dataclass
class _StoredPlan:
    plan: ActionPlan
    user_id: str
    stored_at: float


class PlanStore:
    """Holds proposed write plans awaiting explicit confirmation before execution.

    Single-process, in-memory, and non-persistent — plans are lost on restart and are not
    shared across instances. Swap for a shared store (Redis, a DB table) before running more
    than one instance.

    A plan is retrievable exactly once (`pop`), by the same `user_id` that generated it, and
    only within its TTL — preventing replay of a stale or already-executed confirmation.
    """

    def __init__(self, ttl_seconds: float = _DEFAULT_TTL_SECONDS) -> None:
        self._ttl_seconds = ttl_seconds
        self._plans: dict[str, _StoredPlan] = {}

    def store(self, plan: ActionPlan, user_id: str) -> None:
        self._plans[plan.plan_id] = _StoredPlan(
            plan=plan, user_id=user_id, stored_at=time.monotonic()
        )

    def pop(self, plan_id: str, user_id: str) -> ActionPlan | None:
        stored = self._plans.pop(plan_id, None)
        if stored is None:
            return None
        if stored.user_id != user_id:
            return None
        if time.monotonic() - stored.stored_at > self._ttl_seconds:
            return None
        return stored.plan


plan_store = PlanStore()
