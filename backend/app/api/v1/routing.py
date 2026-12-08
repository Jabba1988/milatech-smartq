from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.dependencies import get_current_user, require_role
from app.db.session import get_db
from app.models.reference import ResearchType, DoctorRole
from app.models.user import User, UserRole
from app.schemas.routing import (
    ResearchTypeCreate, ResearchTypeRead,
    DoctorRoleCreate, DoctorRoleRead,
    NextStepRecommendation, RouteProgress,
)
from app.services.routing_service import (
    recommend_next_step, calculate_route_progress,
)

router = APIRouter()


# === Справочники ===

@router.get(
    "/research-types",
    response_model=list[ResearchTypeRead],
    summary="Список типов исследований",
)
async def list_research_types(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    result = await db.execute(
        select(ResearchType).where(ResearchType.is_active == True)
    )
    return result.scalars().all()


@router.post(
    "/research-types",
    response_model=ResearchTypeRead,
    summary="Создать тип исследования",
)
async def create_research_type(
    data: ResearchTypeCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role(
        UserRole.SYSTEM_ADMIN,
        UserRole.CMT_HEAD,
    )),
):
    research = ResearchType(**data.model_dump())
    db.add(research)
    await db.commit()
    await db.refresh(research)
    return research


@router.get(
    "/doctor-roles",
    response_model=list[DoctorRoleRead],
    summary="Список ролей врачей",
)
async def list_doctor_roles(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    result = await db.execute(
        select(DoctorRole).where(DoctorRole.is_active == True)
    )
    return result.scalars().all()


@router.post(
    "/doctor-roles",
    response_model=DoctorRoleRead,
    summary="Создать роль врача",
)
async def create_doctor_role(
    data: DoctorRoleCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role(
        UserRole.SYSTEM_ADMIN,
        UserRole.CMT_HEAD,
    )),
):
    doctor = DoctorRole(**data.model_dump())
    db.add(doctor)
    await db.commit()
    await db.refresh(doctor)
    return doctor


# === Маршрутизация ===

@router.get(
    "/cases/{case_id}/next-step",
    response_model=NextStepRecommendation,
    summary="Рекомендация следующего шага маршрута",
)
async def get_next_step(
    case_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """
    Возвращает рекомендацию: куда направить пациента дальше.
    Учитывает загрузку кабинетов, приоритеты, зависимости.
    """
    recommendation = await recommend_next_step(db, case_id)
    if not recommendation:
        raise HTTPException(status_code=404, detail="Нет доступных шагов")
    return recommendation


@router.get(
    "/cases/{case_id}/progress",
    response_model=RouteProgress,
    summary="Прогресс маршрута пациента",
)
async def get_route_progress(
    case_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """
    Возвращает прогресс прохождения маршрута с цветовой индикацией.
    """
    return await calculate_route_progress(db, case_id)