from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.dependencies import get_current_user, require_role
from app.db.session import get_db
from app.models.queue import ServicePoint, QueueTicket
from app.models.user import User, UserRole
from app.schemas.queue import (
    ServicePointCreate, ServicePointRead,
    TicketIssueRequest, QueueTicketRead,
    QueueStateResponse, KioskTicketResponse,
)
from app.services.queue_service import (
    issue_ticket, call_next_ticket, start_service,
    complete_service, get_queue_state,
)

router = APIRouter()


# === Точки обслуживания ===

@router.get(
    "/service-points",
    response_model=list[ServicePointRead],
    summary="Список точек обслуживания",
)
async def list_service_points(
    point_type: str | None = None,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    query = select(ServicePoint).where(ServicePoint.is_active == True)
    if point_type:
        query = query.where(ServicePoint.point_type == point_type)
    result = await db.execute(query.order_by(ServicePoint.name))
    return result.scalars().all()


@router.post(
    "/service-points",
    response_model=ServicePointRead,
    status_code=status.HTTP_201_CREATED,
    summary="Создать точку обслуживания",
)
async def create_service_point(
    data: ServicePointCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role(
        UserRole.SYSTEM_ADMIN,
        UserRole.CMT_HEAD,
    )),
):
    point = ServicePoint(**data.model_dump())
    db.add(point)
    await db.commit()
    await db.refresh(point)
    return point


# === Управление талонами ===

@router.post(
    "/tickets",
    response_model=QueueTicketRead,
    status_code=status.HTTP_201_CREATED,
    summary="Выдать талон",
)
async def create_ticket(
    data: TicketIssueRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role(
        UserRole.SYSTEM_ADMIN,
        UserRole.REGISTRAR,
        UserRole.QUEUE_OPERATOR,
    )),
):
    try:
        ticket = await issue_ticket(
            db=db,
            patient_id=data.patient_id,
            service_point_id=data.service_point_id,
            priority=data.priority,
            route_step_id=data.route_step_id,
            metadata=data.metadata,
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    return ticket


@router.post(
    "/tickets/call-next/{service_point_id}",
    response_model=QueueTicketRead,
    summary="Вызвать следующего пациента",
)
async def call_next(
    service_point_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """
    Вызывает следующего пациента из очереди точки обслуживания.
    Используется врачом/оператором на рабочем месте.
    """
    ticket = await call_next_ticket(
        db=db,
        service_point_id=service_point_id,
        user_id=current_user.id,
    )
    if not ticket:
        raise HTTPException(status_code=404, detail="Очередь пуста")
    return ticket


@router.post(
    "/tickets/{ticket_id}/start",
    response_model=QueueTicketRead,
    summary="Начать обслуживание",
)
async def start_ticket_service(
    ticket_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    try:
        ticket = await start_service(db, ticket_id, current_user.id)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    return ticket


@router.post(
    "/tickets/{ticket_id}/complete",
    response_model=QueueTicketRead,
    summary="Завершить обслуживание",
)
async def complete_ticket_service(
    ticket_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    try:
        ticket = await complete_service(db, ticket_id)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    return ticket


# === Состояние очереди (для табло) ===

@router.get(
    "/queue/state",
    response_model=QueueStateResponse,
    summary="Состояние очереди (для табло)",
)
async def queue_state(
    service_point_id: int | None = None,
    db: AsyncSession = Depends(get_db),
    # Публичный эндпоинт — табло в холле не авторизуется
):
    return await get_queue_state(db, service_point_id)