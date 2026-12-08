from fastapi import APIRouter, Depends, HTTPException
from datetime import date, datetime
from sqlalchemy import select, func, and_, or_
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.dependencies import get_current_user, require_role
from app.db.session import get_db
from app.models.user import User, UserRole
from app.models.pmo import PmoCase, PmoCaseStatus, PmoRouteStep, RouteStepStatus
from app.models.employee import Employee
from app.models.patient import Patient
from app.models.queue import QueueTicket, TicketStatus
from app.services.routing_service import calculate_route_progress

router = APIRouter()


@router.get(
    "/today-cases",
    summary="Случаи ПМО на сегодня",
)
async def get_today_cases(
    status_filter: str | None = None,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role(
        UserRole.REGISTRAR,
        UserRole.SYSTEM_ADMIN,
        UserRole.CMT_HEAD,
    )),
):
    """
    Возвращает все случаи ПМО на сегодня с прогрессом и цветовой индикацией.
    """
    today = date.today()

    query = (
        select(PmoCase)
        .options(
            selectinload(PmoCase.employee).selectinload(Employee.patient),
            selectinload(PmoCase.route_steps),
        )
        .where(func.date(PmoCase.planned_date) == today)
    )

    if status_filter:
        query = query.where(PmoCase.status == PmoCaseStatus(status_filter))

    result = await db.execute(query.order_by(PmoCase.planned_date))
    cases = result.scalars().all()

    cases_data = []
    for case in cases:
        # Рассчитываем прогресс
        progress = await calculate_route_progress(db, case.id)

        # Определяем статус
        if case.status == PmoCaseStatus.COMPLETED:
            status_color = "🟢"
            status_text = "Завершён"
        elif case.status == PmoCaseStatus.CANCELLED:
            status_color = "⚫"
            status_text = "Отменён"
        elif progress["status_color"] == "🔴":
            status_color = "🔴"
            status_text = "Проблема"
        elif progress["status_color"] == "🟡":
            status_color = "🟡"
            status_text = "Задержка"
        else:
            status_color = "🟢"
            status_text = "Штатно"

        cases_data.append({
            "id": case.id,
            "patient_id": case.employee.patient.id,
            "patient_name": case.employee.patient.full_name,
            "enterprise_name": case.employee.enterprise.name if case.employee.enterprise else None,
            "position": case.employee.position,
            "planned_date": case.planned_date.isoformat() if case.planned_date else None,
            "status": case.status.value,
            "status_color": status_color,
            "status_text": status_text,
            "progress": progress,
            "started_at": case.started_at.isoformat() if case.started_at else None,
            "completed_at": case.completed_at.isoformat() if case.completed_at else None,
        })

    return cases_data


@router.get(
    "/cases/{case_id}/route",
    summary="Маршрут пациента",
)
async def get_case_route(
    case_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role(
        UserRole.REGISTRAR,
        UserRole.SYSTEM_ADMIN,
    )),
):
    """
    Возвращает детальный маршрут пациента с шагами.
    """
    result = await db.execute(
        select(PmoCase)
        .options(
            selectinload(PmoCase.employee).selectinload(Employee.patient),
            selectinload(PmoCase.route_steps),
        )
        .where(PmoCase.id == case_id)
    )
    case = result.scalar_one_or_none()

    if not case:
        raise HTTPException(status_code=404, detail="Случай не найден")

    steps_data = []
    for step in case.route_steps:
        steps_data.append({
            "id": step.id,
            "step_order": step.step_order,
            "step_type": step.step_type,
            "specialist_role": step.specialist_role,
            "cabinet": step.cabinet,
            "status": step.status.value,
            "started_at": step.started_at.isoformat() if step.started_at else None,
            "completed_at": step.completed_at.isoformat() if step.completed_at else None,
        })

    return {
        "case_id": case.id,
        "patient_name": case.employee.patient.full_name,
        "steps": steps_data,
    }


@router.post(
    "/cases/{case_id}/start",
    summary="Начать ПМО",
)
async def start_case(
    case_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role(UserRole.REGISTRAR)),
):
    """
    Регистрирует приход пациента и начинает ПМО.
    """
    result = await db.execute(
        select(PmoCase).where(PmoCase.id == case_id)
    )
    case = result.scalar_one_or_none()

    if not case:
        raise HTTPException(status_code=404, detail="Случай не найден")

    if case.status != PmoCaseStatus.PLANNED:
        raise HTTPException(status_code=400, detail="ПМО уже начато или завершено")

    case.status = PmoCaseStatus.IN_PROGRESS
    case.started_at = datetime.now()
    await db.commit()

    return {"message": "ПМО начато", "case_id": case.id}