from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.session import get_db
from app.models.queue import QueueTicket, ServicePoint, TicketStatus
from app.schemas.queue import QueueStateResponse
from app.services.queue_service import get_queue_state

router = APIRouter()


@router.get(
    "/board/state",
    response_model=QueueStateResponse,
    summary="Состояние очереди для табло (REST fallback)",
)
async def board_state(
    service_point_id: int | None = None,
    db: AsyncSession = Depends(get_db),
):
    """
    REST-эндпоинт для табло (если WebSocket недоступен).
    Табло может опрашивать этот эндпоинт каждые 2-3 секунды.
    """
    return await get_queue_state(db, service_point_id)


@router.get(
    "/board/voice/{ticket_number}",
    summary="Текст для голосового оповещения",
)
async def get_voice_text(
    ticket_number: str,
    cabinet: str | None = None,
    db: AsyncSession = Depends(get_db),
):
    """
    Возвращает текст для синтеза речи (TTS).
    Пример: "А-001, 201 кабинет"
    """
    # Находим талон
    result = await db.execute(
        select(QueueTicket).where(QueueTicket.ticket_number == ticket_number)
    )
    ticket = result.scalar_one_or_none()
    
    if not ticket:
        raise HTTPException(status_code=404, detail="Талон не найден")
    
    # Формируем текст
    cabinet_text = f", {cabinet} кабинет" if cabinet else ""
    voice_text = f"{ticket_number}{cabinet_text}"
    
    return {
        "ticket_number": ticket_number,
        "voice_text": voice_text,
        "voice_text_en": f"Ticket {ticket_number}{cabinet_text}",  # Для английского TTS
    }


@router.get(
    "/board/announcements",
    summary="Последние вызовы для табло",
)
async def get_recent_announcements(
    limit: int = 10,
    db: AsyncSession = Depends(get_db),
):
    """
    Возвращает последние вызванные талоны (для отображения на табло).
    """
    result = await db.execute(
        select(QueueTicket)
        .where(QueueTicket.status.in_([TicketStatus.CALLED, TicketStatus.IN_SERVICE]))
        .order_by(QueueTicket.called_at.desc())
        .limit(limit)
    )
    tickets = result.scalars().all()
    
    return [
        {
            "ticket_number": t.ticket_number,
            "cabinet": t.service_point.cabinet_number if t.service_point else None,
            "floor": t.service_point.floor if t.service_point else None,
            "status": t.status.value,
            "called_at": t.called_at.isoformat() if t.called_at else None,
        }
        for t in tickets
    ]