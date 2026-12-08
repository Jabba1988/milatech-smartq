from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.dependencies import get_current_user, require_role
from app.db.session import get_db
from app.models.user import User, UserRole
from app.schemas.bi import (
    ExecutiveDashboardResponse,
    EnterpriseAnalyticsRequest,
    EnterpriseAnalyticsResponse,
)
from app.services.bi_service import get_executive_dashboard, get_enterprise_analytics

router = APIRouter()


@router.get(
    "/dashboard/executive",
    response_model=ExecutiveDashboardResponse,
    summary="Dashboard руководителя (п. 21 ТЗ)",
)
async def executive_dashboard(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role(
        UserRole.CHIEF_DOCTOR,
        UserRole.CMT_HEAD,
        UserRole.SYSTEM_ADMIN,
    )),
):
    """
    Возвращает сводку за сегодня:
    - Сколько пришло / прошло / проблемных
    - Среднее время ПМО и ожидания
    - Самая большая очередь
    """
    return await get_executive_dashboard(db)


@router.get(
    "/analytics/enterprise/{enterprise_id}",
    response_model=EnterpriseAnalyticsResponse,
    summary="Аналитика по предприятию (п. 22 ТЗ)",
)
async def enterprise_analytics(
    enterprise_id: int,
    start_date: str | None = Query(None, description="Начало периода (YYYY-MM-DD)"),
    end_date: str | None = Query(None, description="Конец периода (YYYY-MM-DD)"),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role(
        UserRole.CHIEF_DOCTOR,
        UserRole.CMT_HEAD,
        UserRole.STATISTICIAN,
    )),
):
    """
    Аналитика по предприятию с фильтрацией по периоду.
    """
    from datetime import date
    start = date.fromisoformat(start_date) if start_date else None
    end = date.fromisoformat(end_date) if end_date else None

    return await get_enterprise_analytics(db, enterprise_id, start, end)