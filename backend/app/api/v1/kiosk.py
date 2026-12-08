from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.kiosk_auth import get_kiosk_device
from app.db.session import get_db
from app.models.device import KioskDevice
from app.models.patient import Patient
from app.models.queue import ServicePoint, QueueTicket
from app.schemas.queue import KioskTicketResponse
from app.services.queue_service import issue_ticket
from app.models.queue import TicketPriority

router = APIRouter()


@router.post(
    "/tickets",
    response_model=KioskTicketResponse,
    summary="Выдать талон через киоск",
)
async def kiosk_issue_ticket(
    snils: str | None = None,
    phone: str | None = None,
    service_point_id: int | None = None,
    priority: TicketPriority = TicketPriority.NORMAL,
    db: AsyncSession = Depends(get_db),
    device: KioskDevice = Depends(get_kiosk_auth),
):
    """
    Киоск выдаёт талон по СНИЛС или телефону.
    Если service_point_id не указан — определяется автоматически (регистратура).
    """
    if not snils and not phone:
        raise HTTPException(status_code=400, detail="Укажите СНИЛС или телефон")

    # Ищем пациента
    query = select(Patient)
    if snils:
        query = query.where(Patient.snils == snils)
    else:
        query = query.where(Patient.phone == phone)

    result = await db.execute(query)
    patient = result.scalar_one_or_none()
    if not patient:
        raise HTTPException(status_code=404, detail="Пациент не найден")

    # Если точка не указана — берём регистратуру
    if not service_point_id:
        result = await db.execute(
            select(ServicePoint).where(
                ServicePoint.point_type == "registration",
                ServicePoint.is_active == True,
            ).limit(1)
        )
        point = result.scalar_one_or_none()
        if not point:
            raise HTTPException(status_code=404, detail="Регистратура не найдена")
        service_point_id = point.id

    # Считаем позицию в очереди
    from app.models.queue import TicketStatus
    result = await db.execute(
        select(QueueTicket).where(
            QueueTicket.service_point_id == service_point_id,
            QueueTicket.status == TicketStatus.WAITING,
        )
    )
    waiting = result.scalars().all()
    position = len(waiting) + 1

    # Выдаём талон
    ticket = await issue_ticket(
        db=db,
        patient_id=patient.id,
        service_point_id=service_point_id,
        priority=priority,
    )

    # Получаем данные точки для ответа
    result = await db.execute(
        select(ServicePoint).where(ServicePoint.id == service_point_id)
    )
    point = result.scalar_one_or_none()

    return KioskTicketResponse(
        ticket_id=ticket.id,
        ticket_number=ticket.ticket_number,
        cabinet=point.cabinet_number,
        floor=point.floor,
        position_in_queue=position,
        qr_token=ticket.qr_token,
        estimated_wait_minutes=position * (point.avg_service_time_minutes or 10),
    )


@router.get(
    "/ticket/{qr_token}",
    summary="Получить информацию о талоне по QR",
)
async def get_ticket_by_qr(
    qr_token: str,
    db: AsyncSession = Depends(get_db),
    device: KioskDevice = Depends(get_kiosk_auth),
):
    """Киоск может проверить статус талона по QR-коду."""
    result = await db.execute(
        select(QueueTicket).where(QueueTicket.qr_token == qr_token)
    )
    ticket = result.scalar_one_or_none()
    if not ticket:
        raise HTTPException(status_code=404, detail="Талон не найден")

    return {
        "ticket_number": ticket.ticket_number,
        "status": ticket.status.value,
        "cabinet": ticket.service_point.cabinet_number if ticket.service_point else None,
        "floor": ticket.service_point.floor if ticket.service_point else None,
        "issued_at": ticket.issued_at.isoformat(),
    }