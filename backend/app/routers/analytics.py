from __future__ import annotations

from typing import Any, Dict

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.deps import any_user, get_session
from app.errors import ApiError
from app.models import User
from app.services import analytics

router = APIRouter(tags=["analytics"])


@router.get("/dashboard/summary")
def dashboard_summary(_: User = Depends(any_user), session: Session = Depends(get_session)) -> Dict[str, Any]:
    return analytics.dashboard(session)


@router.get("/portfolio/summary")
def portfolio_summary(_: User = Depends(any_user), session: Session = Depends(get_session)) -> Dict[str, Any]:
    return {
        "indicators": analytics.indicators(session),
        "risk_distribution": analytics.risk_distribution(session)["bands"],
        "trends": analytics.trends(session)["weeks"],
        "outcomes": analytics.outcomes(session),
    }


@router.get("/portfolio/risk-distribution")
def risk_distribution(_: User = Depends(any_user), session: Session = Depends(get_session)) -> Dict[str, Any]:
    return analytics.risk_distribution(session)


@router.get("/portfolio/trends")
def trends(
    weeks: int = Query(default=12, ge=1, le=52),
    _: User = Depends(any_user),
    session: Session = Depends(get_session),
) -> Dict[str, Any]:
    return analytics.trends(session, weeks)


@router.get("/portfolio/segments")
def segments(
    dimension: str = "history", _: User = Depends(any_user), session: Session = Depends(get_session)
) -> Dict[str, Any]:
    try:
        return analytics.segments(session, dimension)
    except KeyError:
        raise ApiError(
            422,
            "VALIDATION_ERROR",
            "Unknown segment dimension.",
            [{"field": "dimension", "message": "Unknown dimension."}],
        )


@router.get("/portfolio/overrides")
def overrides(_: User = Depends(any_user), session: Session = Depends(get_session)) -> Dict[str, Any]:
    return analytics.outcomes(session)
