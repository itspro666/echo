"""Goals and milestones."""

import uuid
from datetime import datetime, timezone

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, get_session
from app.core.errors import NotFoundError
from app.models.account import User
from app.models.goals import Goal, GoalMilestone
from app.schemas.common import MessageResponse
from app.schemas.goals import GoalCreate, GoalOut, GoalUpdate, MilestoneCreate, MilestoneOut

router = APIRouter(prefix="/goals", tags=["goals"])


def _get_goal(session: Session, user_id: uuid.UUID, goal_id: uuid.UUID) -> Goal:
    goal = session.scalar(select(Goal).where(Goal.id == goal_id, Goal.user_id == user_id))
    if goal is None:
        raise NotFoundError("goal not found")
    return goal


@router.get("", response_model=list[GoalOut])
def list_goals(
    status: str | None = None,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
):
    query = select(Goal).where(Goal.user_id == user.id)
    if status:
        query = query.where(Goal.status == status)
    return list(session.scalars(query.order_by(Goal.created_at.desc())).all())


@router.post("", response_model=GoalOut, status_code=201)
def create_goal(
    payload: GoalCreate,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
):
    goal = Goal(
        user_id=user.id,
        title=payload.title,
        description=payload.description,
        priority=payload.priority,
        target_date=payload.target_date,
        status="active",
        progress_percentage=0.0,
    )
    session.add(goal)
    session.flush()
    for index, milestone in enumerate(payload.milestones):
        session.add(
            GoalMilestone(
                goal_id=goal.id,
                title=milestone.title,
                description=milestone.description,
                position=milestone.position or index,
                status="pending",
                created_at=datetime.now(timezone.utc),
            )
        )
    session.commit()
    return goal


@router.patch("/{goal_id}", response_model=GoalOut)
def update_goal(
    goal_id: uuid.UUID,
    payload: GoalUpdate,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
):
    goal = _get_goal(session, user.id, goal_id)
    for field_name, value in payload.model_dump(exclude_unset=True).items():
        setattr(goal, field_name, value)
    if payload.status == "completed" and goal.completed_at is None:
        goal.completed_at = datetime.now(timezone.utc)
        goal.progress_percentage = 100.0
    session.commit()
    return goal


@router.post("/{goal_id}/milestones", response_model=MilestoneOut, status_code=201)
def add_milestone(
    goal_id: uuid.UUID,
    payload: MilestoneCreate,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
):
    goal = _get_goal(session, user.id, goal_id)
    milestone = GoalMilestone(
        goal_id=goal.id,
        title=payload.title,
        description=payload.description,
        position=payload.position,
        status="pending",
        created_at=datetime.now(timezone.utc),
    )
    session.add(milestone)
    session.commit()
    return milestone


@router.post("/{goal_id}/milestones/{milestone_id}/complete", response_model=MilestoneOut)
def complete_milestone(
    goal_id: uuid.UUID,
    milestone_id: uuid.UUID,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
):
    goal = _get_goal(session, user.id, goal_id)
    milestone = session.scalar(
        select(GoalMilestone).where(
            GoalMilestone.id == milestone_id, GoalMilestone.goal_id == goal.id
        )
    )
    if milestone is None:
        raise NotFoundError("milestone not found")
    milestone.status = "completed"
    milestone.completed_at = datetime.now(timezone.utc)
    total = max(1, len(goal.milestones))
    done = len([item for item in goal.milestones if item.status == "completed"])
    goal.progress_percentage = round(100.0 * done / total, 1)
    session.commit()
    return milestone


@router.delete("/{goal_id}", response_model=MessageResponse)
def delete_goal(
    goal_id: uuid.UUID,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
):
    goal = _get_goal(session, user.id, goal_id)
    session.delete(goal)
    session.commit()
    return MessageResponse(message="goal deleted")
