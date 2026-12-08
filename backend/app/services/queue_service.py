"""
Сервис управления электронной очередью.

Реализует:
- Выдачу талонов (обычных и для ПМО)
- Вызов следующего пациента с учётом приоритетов
- Перенаправление между кабинетами (умная очередь)
- Статистику ожидания и обслуживания
"""
import secrets
import uuid
from datetime import datetime, timezone, date
from typing import Optional
from sqlalchemy import select, func, and_
from sqlalchemy.ext.asyncio import AsyncSession
from app.core.websocket_manager import manager
from app.services.queue_service import get_queue_state

from app.models.queue import (
    QueueTicket, QueueSession, ServicePoint,
    TicketStatus, TicketPriority, ServicePointType,
)
from app.models.patient import Patient
from app.models.pmo import PmoRouteStep, RouteStepStatus


def generate_ticket_number(prefix: str, counter: int) -> str:
    """Генерирует номер талона: A-001, B-045."""
    return f"{prefix}-{counter:03d}"


def generate_qr_token() -> str:
    """Уникальный токен для QR-кода талона."""
    return uuid.uuid4().hex


async def get_next_ticket_number(db: AsyncSession, prefix: str) -> str:
    """Считает следующий номер талона для префикса на сегодня."""
    today = date.today()
    result = await db.execute(
        select(func.count(QueueTicket.id)).where(
            QueueTicket.prefix == prefix,
            func.date(QueueTicket.issued_at) == today,
        )
    )
    count = result.scalar() or 0
    return generate_ticket_number(prefix, count + 1)


PREFIX_MAP = {
    ServicePointType.REGISTRATION: "A",
    ServicePointType.DOCTOR_CABINET: "B",
    ServicePointType.LAB: "C",
    ServicePointType.FD: "D",
    ServicePointType.IMAGING: "E",
    ServicePointType.PROCEDURE: "F",
}


async def issue_ticket(
    db: AsyncSession,
    patient_id: int,
    service_point_id: int,
    priority: TicketPriority = TicketPriority.NORMAL,
    route_step_id: Optional[int] = None,
    metadata: Optional[dict] = None,
) -> QueueTicket:
    """
    Выдаёт новый талон.

    Если указан route_step_id — это талон умной очереди (часть маршрута ПМО).
    """
    # Проверяем точку обслуживания
    result = await db.execute(
        select(ServicePoint).where(ServicePoint.id == service_point_id)
    )
    point = result.scalar_one_or_none()
    if not point:
        raise ValueError(f"Точка обслуживания {service_point_id} не найдена")

    prefix = PREFIX_MAP.get(point.point_type, "X")
    ticket_number = await get_next_ticket_number(db, prefix)

    ticket = QueueTicket(
        ticket_number=ticket_number,
        prefix=prefix,
        patient_id=patient_id,
        service_point_id=service_point_id,
        route_step_id=route_step_id,
        status=TicketStatus.WAITING,
        priority=priority,
        issued_at=datetime.now(timezone.utc),
        qr_token=generate_qr_token(),
        metadata=metadata or {},
    )
    db.add(ticket)
    await db.commit()
    await db.refresh(ticket)
    return ticket


async def call_next_ticket(
    db: AsyncSession,
    service_point_id: int,
    user_id: int,
) -> Optional[QueueTicket]:
    """
    Вызывает следующего пациента из очереди точки обслуживания.

    Алгоритм:
    1. Сначала — URGENT (по времени выдачи)
    2. Затем — HIGH
    3. Затем — NORMAL
    4. Затем — LOW
    """
    result = await db.execute(
        select(ServicePoint).where(ServicePoint.id == service_point_id)
    )
    point = result.scalar_one_or_none()
    if not point:
        raise ValueError("Точка обслуживания не найдена")

    # Находим активную сессию
    today = date.today()
    session_result = await db.execute(
        select(QueueSession).where(
            QueueSession.service_point_id == service_point_id,
            QueueSession.session_date == today,
            QueueSession.ended_at.is_(None),
        )
    )
    session = session_result.scalar_one_or_none()

    # Ищем следующий талон с учётом приоритета
    priorities = [
        TicketPriority.URGENT,
        TicketPriority.HIGH,
        TicketPriority.NORMAL,
        TicketPriority.LOW,
    ]

    next_ticket = None
    for priority in priorities:
        result = await db.execute(
            select(QueueTicket).where(
                QueueTicket.service_point_id == service_point_id,
                QueueTicket.status == TicketStatus.WAITING,
                QueueTicket.priority == priority,
            ).order_by(QueueTicket.issued_at.asc()).limit(1)
        )
        next_ticket = result.scalar_one_or_none()
        if next_ticket:
            break

    if not next_ticket:
        return None

    # Вызываем
    now = datetime.now(timezone.utc)
    next_ticket.status = TicketStatus.CALLED
    next_ticket.called_at = now
    next_ticket.session_id = session.id if session else None

    await db.commit()
    await db.refresh(next_ticket)

    # 🔔 Уведомляем табло о вызове
    from app.core.websocket_manager import manager
    from app.services.queue_service import get_queue_state
    
    state = await get_queue_state(db, service_point_id)
    
    # Получаем данные пациента для голосового оповещения
    patient_name = next_ticket.patient.full_name if next_ticket.patient else "Пациент"
    cabinet = next_ticket.service_point.cabinet_number if next_ticket.service_point else ""
    
    await manager.broadcast("board", {
        "type": "ticket_called",
        "data": {
            "ticket_number": next_ticket.ticket_number,
            "patient_name": patient_name,
            "cabinet": cabinet,
            "floor": next_ticket.service_point.floor if next_ticket.service_point else None,
            "voice_message": f"{next_ticket.ticket_number}, {cabinet} кабинет",
        },
        "queue_state": state,
    })

    return next_ticket


async def start_service(
    db: AsyncSession,
    ticket_id: int,
    user_id: int,
) -> QueueTicket:
    """Начало обслуживания."""
    # ... существующий код ...

    await db.commit()
    await db.refresh(ticket)

    # 🔔 Уведомляем табло
    from app.core.websocket_manager import manager
    await manager.broadcast("board", {
        "type": "service_started",
        "data": {
            "ticket_number": ticket.ticket_number,
            "status": "in_service",
        },
    })

    return ticket


async def start_service(
    db: AsyncSession,
    ticket_id: int,
    user_id: int,
) -> QueueTicket:
    """Начало обслуживания (пациент зашёл в кабинет)."""
    result = await db.execute(select(QueueTicket).where(QueueTicket.id == ticket_id))
    ticket = result.scalar_one_or_none()
    if not ticket:
        raise ValueError("Талон не найден")
    if ticket.status != TicketStatus.CALLED:
        raise ValueError(f"Талон в статусе {ticket.status.value}, ожидался CALLED")

    ticket.status = TicketStatus.IN_SERVICE
    ticket.service_started_at = datetime.now(timezone.utc)
    ticket.served_by_user_id = user_id
    await db.commit()
    await db.refresh(ticket)
    return ticket


async def complete_service(
    db: AsyncSession,
    ticket_id: int,
) -> QueueTicket:
    """Завершение обслуживания."""
    result = await db.execute(select(QueueTicket).where(QueueTicket.id == ticket_id))
    ticket = result.scalar_one_or_none()
    if not ticket:
        raise ValueError("Талон не найден")

    ticket.status = TicketStatus.COMPLETED
    ticket.completed_at = datetime.now(timezone.utc)

    # Обновляем шаг маршрута, если это умная очередь
    if ticket.route_step_id:
        step_result = await db.execute(
            select(PmoRouteStep).where(PmoRouteStep.id == ticket.route_step_id)
        )
        step = step_result.scalar_one_or_none()
        if step:
            step.status = RouteStepStatus.COMPLETED
            step.completed_at = datetime.now(timezone.utc)
            step.doctor_user_id = ticket.served_by_user_id

    await db.commit()
    await db.refresh(ticket)
    from app.core.websocket_manager import manager
    from app.services.queue_service import get_queue_state
    
    if ticket.service_point_id:
        state = await get_queue_state(db, ticket.service_point_id)
        await manager.broadcast("board", {
            "type": "service_completed",
            "data": {
                "ticket_number": ticket.ticket_number,
                "status": "completed",
            },
            "queue_state": state,
        })
    return ticket


async def get_queue_state(
    db: AsyncSession,
    service_point_id: Optional[int] = None,
) -> dict:
    """
    Возвращает состояние очереди для табло.
    """
    query = select(QueueTicket).where(
        QueueTicket.status.in_([TicketStatus.WAITING, TicketStatus.CALLED])
    )
    if service_point_id:
        query = query.where(QueueTicket.service_point_id == service_point_id)

    result = await db.execute(query.order_by(QueueTicket.issued_at.asc()))
    tickets = result.scalars().all()

    waiting = [t for t in tickets if t.status == TicketStatus.WAITING]
    called = [t for t in tickets if t.status == TicketStatus.CALLED]

    # Статистика
    today = date.today()
    stats_result = await db.execute(
        select(
            func.avg(
                func.extract("epoch", QueueTicket.called_at) -
                func.extract("epoch", QueueTicket.issued_at)
            )
        ).where(
            QueueTicket.status == TicketStatus.COMPLETED,
            func.date(QueueTicket.completed_at) == today,
            QueueTicket.called_at.isnot(None),
        )
    )
    avg_wait_seconds = stats_result.scalar() or 0

    return {
        "waiting_count": len(waiting),
        "called_count": len(called),
        "waiting_tickets": [
            {"number": t.ticket_number, "priority": t.priority.value}
            for t in waiting[:20]
        ],
        "called_tickets": [
            {"number": t.ticket_number, "cabinet": t.service_point.cabinet_number if t.service_point else None}
            for t in called
        ],
        "avg_wait_minutes": int(avg_wait_seconds / 60),
    }
