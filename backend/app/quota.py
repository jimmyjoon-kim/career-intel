"""Per-user daily limits on paid actions, and per-user views of runs and spend.

Every limit is protective: it can only stop a paid action, never start one. The administrator is exempt.
Counts come from the user_actions table (one row per action started, rolling 24 hours)."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .config import get_settings
from .models import AgentRun, UsageLog, User, UserAction

LABELS = {"ask": "questions to the Ask agent", "search": "web job searches",
          "locations": "location searches", "role_added": "added roles"}


def limit_for(action: str) -> int:
    return int(getattr(get_settings(), f"quota_{action}_per_day"))


def used(db: Session, user_id: int, action: str) -> int:
    since = datetime.now(timezone.utc) - timedelta(hours=24)
    return db.scalar(select(func.count(UserAction.id)).where(
        UserAction.user_id == user_id, UserAction.action == action, UserAction.at >= since)) or 0


def available(db: Session, user: User, action: str) -> bool:
    return bool(user.is_admin) or used(db, user.id, action) < limit_for(action)


def message(action: str) -> str:
    return (f"Daily limit reached: {limit_for(action)} {LABELS.get(action, action)} in 24 hours. "
            "The limit frees up gradually; try again later.")


def charge(db: Session, user: User, action: str) -> None:
    """Record one paid action, or raise 429 when the user has used their daily allowance. Admin is never limited."""
    if user.is_admin:
        return
    if used(db, user.id, action) >= limit_for(action):
        raise HTTPException(429, message(action))
    db.add(UserAction(user_id=user.id, action=action))
    db.commit()


def try_charge(db: Session, user: User, action: str) -> bool:
    """Like charge, but returns False instead of raising (for actions that may be skipped while the rest still saves)."""
    try:
        charge(db, user, action)
        return True
    except HTTPException:
        return False


def own_run_ids(db: Session, user_id: int) -> list[int]:
    return list(db.scalars(select(AgentRun.id).where(AgentRun.requested_by == user_id)))


def own_usage(db: Session, user_id: int, since: datetime) -> list[UsageLog]:
    """Usage rows tied to this user's own runs. Calls with no run (Ask) are not attributed to a user."""
    ids = own_run_ids(db, user_id)
    if not ids:
        return []
    return list(db.scalars(select(UsageLog).where(UsageLog.at >= since, UsageLog.run_id.in_(ids))))


def own_month_spend(db: Session, user_id: int) -> float:
    start = datetime.now(timezone.utc).replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    return sum(u.cost_usd for u in own_usage(db, user_id, start))
