"""
Сервис формирования заключений и проверки комплектности ПМО (п. 16, 17 ТЗ).
"""
from datetime import datetime, timezone
from typing import Optional
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.pmo import PmoCase, PmoRouteStep, RouteStepStatus
from app.models.medical_record import MedicalRecord
from app.models.conclusion import PmoConclusion, FitnessCategory, EcpIntegrationLog, EcpLogStatus
from app.models.user import User


async def check_case_completeness(db: AsyncSession, case_id: int) -> dict:
    """
    Автоматическая проверка комплектности ПМО перед формированием заключения.
    """
    # 1. Проверяем шаги маршрута
    result = await db.execute(
        select(PmoRouteStep).where(PmoRouteStep.case_id == case_id)
    )
    steps = result.scalars().all()
    
    total_steps = len(steps)
    completed_steps = sum(1 for s in steps if s.status == RouteStepStatus.COMPLETED)
    pending_steps = [s.specialist_role for s in steps if s.status != RouteStepStatus.COMPLETED]

    # 2. Проверяем наличие заключений врачей (упрощённо: наличие мед. записи для шагов типа 'doctor')
    missing_doctor_records = []
    for step in steps:
        if step.step_type == "doctor" and step.status == RouteStepStatus.COMPLETED:
            record_result = await db.execute(
                select(MedicalRecord).where(
                    MedicalRecord.route_step_id == step.id
                )
            )
            if not record_result.scalar_one_or_none():
                missing_doctor_records.append(step.specialist_role)

    is_complete = (total_steps > 0) and (completed_steps == total_steps) and (len(missing_doctor_records) == 0)

    return {
        "is_complete": is_complete,
        "total_steps": total_steps,
        "completed_steps": completed_steps,
        "pending_roles": pending_steps,
        "missing_doctor_records": missing_doctor_records,
        "message": "ПМО завершён полностью" if is_complete else f"Не пройдено: {', '.join(pending_steps + missing_doctor_records)}"
    }


async def create_conclusion(
    db: AsyncSession,
    case_id: int,
    doctor_user: User,
    fitness_category: FitnessCategory,
    recommendations: Optional[str] = None,
    restrictions: Optional[str] = None,
) -> PmoConclusion:
    """
    Формирует итоговое заключение.
    Если ПМО не завершён, система выдаст предупреждение, но позволит сохранить (с флагом is_complete=False).
    """
    completeness = await check_case_completeness(db, case_id)

    conclusion = PmoConclusion(
        case_id=case_id,
        fitness_category=fitness_category,
        recommendations=recommendations,
        restrictions=restrictions,
        doctor_user_id=doctor_user.id,
        signed_at=datetime.now(timezone.utc),
        is_complete=completeness["is_complete"],
        completeness_check_details=completeness,
    )
    db.add(conclusion)
    await db.commit()
    await db.refresh(conclusion)

    # Автоматически создаём лог для отправки в ЕЦП (п. 19 ТЗ)
    await _create_ecp_log_for_conclusion(db, conclusion)

    return conclusion


async def _create_ecp_log_for_conclusion(db: AsyncSession, conclusion: PmoConclusion):
    """Создаёт запись в журнале интеграции со статусом CREATED."""
    # Здесь в будущем будет маппинг данных в формат ЕЦП. Пока формируем базовый JSON.
    payload = {
        "document_type": "pmo_conclusion",
        "case_id": conclusion.case_id,
        "patient_id": conclusion.case.patient_id,
        "fitness_category": conclusion.fitness_category.value,
        "signed_at": conclusion.signed_at.isoformat(),
        "doctor_snils": "000-000-000 00",  # Заглушка, взять из профиля врача
    }

    log = EcpIntegrationLog(
        conclusion_id=conclusion.id,
        document_type="pmo_conclusion",
        payload=payload,
        status=EcpLogStatus.CREATED,
        retry_count=0,
    )
    db.add(log)
    await db.commit()