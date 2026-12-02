from typing import Any

from fastapi import APIRouter, Depends
from sqlmodel import col, func, select

from app.api.deps import SessionDep, require_admin_or_manager
from app.models import Metrics, User, UserRole

# Guard on the router: every metrics endpoint is Admin/Manager only.
router = APIRouter(
    prefix="/metrics",
    tags=["metrics"],
    dependencies=[Depends(require_admin_or_manager)],
)


@router.get("/", response_model=Metrics)
def read_metrics(session: SessionDep) -> Any:
    """
    Simple user metrics (stub).
    """
    rows = session.exec(select(User.role, func.count()).group_by(col(User.role))).all()
    active = session.exec(
        select(func.count()).select_from(User).where(col(User.is_active))
    ).one()
    counts: dict[str, int] = dict(rows)
    # Always report every role, with 0 for roles that have no users.
    by_role = {role.value: counts.get(role.value, 0) for role in UserRole}
    return Metrics(
        total_users=sum(by_role.values()), active_users=active, users_by_role=by_role
    )
