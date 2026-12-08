"""
Сервис BI-аналитики (п. 21, 22 ТЗ).

Реализует:
- Dashboard руководителя (в реальном времени)
- Аналитика по предприятиям
- Статистика ПМО
"""
from datetime import date, datetime, timedelta
from typing import Optional
from sqlalchemy import select, func, case, and_
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.pmo import PmoCase, PmoCaseStatus, PmoRouteStep, RouteStepStatus
from app.models.queue import QueueTicket, TicketStatus
from app.models.patient import Patient
from app.models.enterprise import Enterprise
from app.models.employee import Employee
from app.models.risk_assessment import PatientRiskAssessment, RiskCategory
from app.models.medical_record import MedicalRecord


async def get_executive_dashboard(db: AsyncSession) -> dict:
    """
    Dashboard руководителя (п. 21 ТЗ).
    Данные за сегодня.
    """
    today = date.today()

    # 1. Статистика ПМО за сегодня
    result = await db.execute(
        select(
            func.count(PmoCase.id).label("total"),
            func.count(case((PmoCase.status == PmoCaseStatus.COMPLETED, 1))).label("completed"),
            func.count(case((PmoCase.status == PmoCaseStatus.IN_PROGRESS, 1))).label("in_progress"),
        ).where(func.date(PmoCase.created_at) == today)
    )
    pmo_stats = result.one()

    # 2. Статистика очереди
    result = await db.execute(
        select(
            func.count(QueueTicket.id).label("total"),
            func.count(case((QueueTicket.status == TicketStatus.COMPLETED, 1))).label("completed"),
            func.count(case((QueueTicket.status == TicketStatus.WAITING, 1))).label("waiting"),
        ).where(func.date(QueueTicket.issued_at) == today)
    )
    queue_stats = result.one()

    # 3. Среднее время ожидания (минуты)
    result = await db.execute(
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
    avg_wait_seconds = result.scalar() or 0
    avg_wait_minutes = int(avg_wait_seconds / 60)

    # 4. Среднее время ПМО (минуты)
    result = await db.execute(
        select(
            func.avg(
                func.extract("epoch", PmoCase.completed_at) -
                func.extract("epoch", PmoCase.started_at)
            )
        ).where(
            PmoCase.status == PmoCaseStatus.COMPLETED,
            func.date(PmoCase.completed_at) == today,
            PmoCase.started_at.isnot(None),
        )
    )
    avg_pmo_seconds = result.scalar() or 0
    avg_pmo_minutes = int(avg_pmo_seconds / 60)

    # 5. Самая большая очередь (по точкам обслуживания)
    result = await db.execute(
        select(
            QueueTicket.service_point_id,
            func.count(QueueTicket.id).label("waiting_count"),
        ).where(
            QueueTicket.status == TicketStatus.WAITING,
        ).group_by(QueueTicket.service_point_id)
        .order_by(func.count(QueueTicket.id).desc())
        .limit(1)
    )
    max_queue = result.first()

    return {
        "date": today.isoformat(),
        "pmo": {
            "total": pmo_stats.total,
            "completed": pmo_stats.completed,
            "in_progress": pmo_stats.in_progress,
            "problems": pmo_stats.total - pmo_stats.completed - pmo_stats.in_progress,
        },
        "queue": {
            "total": queue_stats.total,
            "completed": queue_stats.completed,
            "waiting": queue_stats.waiting,
        },
        "avg_wait_minutes": avg_wait_minutes,
        "avg_pmo_minutes": avg_pmo_minutes,
        "max_queue": {
            "service_point_id": max_queue[0] if max_queue else None,
            "waiting_count": max_queue[1] if max_queue else 0,
        },
    }


async def get_enterprise_analytics(
    db: AsyncSession,
    enterprise_id: int,
    start_date: Optional[date] = None,
    end_date: Optional[date] = None,
) -> dict:
    """
    Аналитика по предприятию (п. 22 ТЗ).
    """
    if not start_date:
        start_date = date.today() - timedelta(days=365)
    if not end_date:
        end_date = date.today()

    # 1. Общее количество обследованных
    result = await db.execute(
        select(func.count(PmoCase.id)).where(
            PmoCase.employee_id.in_(
                select(Employee.id).where(Employee.enterprise_id == enterprise_id)
            ),
            PmoCase.created_at.between(
                datetime.combine(start_date, datetime.min.time()),
                datetime.combine(end_date, datetime.max.time()),
            ),
        )
    )
    total_examined = result.scalar() or 0

    # 2. Завершили ПМО
    result = await db.execute(
        select(func.count(PmoCase.id)).where(
            PmoCase.employee_id.in_(
                select(Employee.id).where(Employee.enterprise_id == enterprise_id)
            ),
            PmoCase.status == PmoCaseStatus.COMPLETED,
            PmoCase.completed_at.between(
                datetime.combine(start_date, datetime.min.time()),
                datetime.combine(end_date, datetime.max.time()),
            ),
        )
    )
    completed = result.scalar() or 0

    # 3. Выявлено заболеваний (упрощённо: количество записей с диагнозом)
    result = await db.execute(
        select(func.count(MedicalRecord.id)).where(
            MedicalRecord.patient_id.in_(
                select(Employee.patient_id).where(Employee.enterprise_id == enterprise_id)
            ),
            MedicalRecord.diagnosis.isnot(None),
            MedicalRecord.diagnosis != "",
            MedicalRecord.examination_date.between(start_date, end_date),
        )
    )
    diseases_detected = result.scalar() or 0

    # 4. Распределение по категориям риска
    result = await db.execute(
        select(
            PatientRiskAssessment.risk_category,
            func.count(PatientRiskAssessment.id),
        ).where(
            PatientRiskAssessment.patient_id.in_(
                select(Employee.patient_id).where(Employee.enterprise_id == enterprise_id)
            ),
            PatientRiskAssessment.assessed_at.between(
                datetime.combine(start_date, datetime.min.time()),
                datetime.combine(end_date, datetime.max.time()),
            ),
        ).group_by(PatientRiskAssessment.risk_category)
    )
    risk_distribution = {row[0].value: row[1] for row in result.all()}

    return {
        "enterprise_id": enterprise_id,
        "period": {
            "start": start_date.isoformat(),
            "end": end_date.isoformat(),
        },
        "total_examined": total_examined,
        "completed_pmo": completed,
        "diseases_detected": diseases_detected,
        "risk_distribution": {
            "high": risk_distribution.get("high", 0),
            "medium": risk_distribution.get("medium", 0),
            "low": risk_distribution.get("low", 0),
        },
    }