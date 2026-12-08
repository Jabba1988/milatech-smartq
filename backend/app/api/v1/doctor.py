from fastapi import APIRouter, Depends, HTTPException
from datetime import date
from sqlalchemy import select, func
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.dependencies import get_current_user, require_role
from app.db.session import get_db
from app.models.user import User, UserRole
from app.models.pmo import PmoCase, PmoCaseStatus, PmoRouteStep, RouteStepStatus
from app.models.employee import Employee
from app.models.patient import Patient
from app.models.medical_record import MedicalRecord, FormTemplate, VitalSigns
from app.models.research_result import LabTestOrder, FunctionalResearchResult
from app.services.medical_record_service import create_medical_record, get_patient_medical_history

router = APIRouter()


@router.get(
    "/my-queue",
    summary="Очередь врача на сегодня",
)
async def get_doctor_queue(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role(
        UserRole.DOCTOR,
        UserRole.OCCUPATIONAL_DOCTOR,
        UserRole.NEUROLOGIST,
        UserRole.OPHTHALMOLOGIST,
    )),
):
    """
    Возвращает список пациентов, которые должны прийти к этому врачу сегодня.
    """
    today = date.today()

    # Находим шаги маршрута, которые назначены на роль этого врача
    result = await db.execute(
        select(PmoRouteStep)
        .options(
            selectinload(PmoRouteStep.case).selectinload(PmoCase.employee).selectinload(Employee.patient),
        )
        .where(
            PmoRouteStep.specialist_role == current_user.role.value,
            PmoRouteStep.status.in_([RouteStepStatus.PENDING, RouteStepStatus.IN_PROGRESS]),
            func.date(PmoRouteStep.created_at) == today,
        )
        .order_by(PmoRouteStep.created_at)
    )
    steps = result.scalars().all()

    queue_data = []
    for step in steps:
        case = step.case
        patient = case.employee.patient

        queue_data.append({
            "step_id": step.id,
            "case_id": case.id,
            "patient_id": patient.id,
            "patient_name": patient.full_name,
            "enterprise_name": case.employee.enterprise.name if case.employee.enterprise else None,
            "position": case.employee.position,
            "step_status": step.status.value,
            "cabinet": step.cabinet,
        })

    return queue_data


@router.get(
    "/patient/{patient_id}/full-card",
    summary="Полная медицинская карта пациента",
)
async def get_patient_full_card(
    patient_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """
    Возвращает полную карту пациента: история осмотров, лаборатория, ФД.
    """
    # История осмотров
    history = await get_patient_medical_history(db, patient_id)

    # Лабораторные результаты
    result = await db.execute(
        select(LabTestOrder)
        .where(LabTestOrder.patient_id == patient_id)
        .order_by(LabTestOrder.ordered_at.desc())
        .limit(10)
    )
    lab_orders = result.scalars().all()

    lab_results = []
    for order in lab_orders:
        lab_results.append({
            "order_id": order.id,
            "research_code": order.research_code,
            "ordered_at": order.ordered_at.isoformat(),
            "results": [
                {
                    "indicator_name": r.indicator_name,
                    "value_numeric": r.value_numeric,
                    "value_text": r.value_text,
                    "unit": r.unit,
                    "ref_min": r.ref_min,
                    "ref_max": r.ref_max,
                    "is_pathological": r.is_pathological,
                }
                for r in order.results
            ],
        })

    # Функциональные исследования
    result = await db.execute(
        select(FunctionalResearchResult)
        .where(FunctionalResearchResult.patient_id == patient_id)
        .order_by(FunctionalResearchResult.performed_at.desc())
        .limit(10)
    )
    fd_results = result.scalars().all()

    fd_data = [
        {
            "id": fd.id,
            "research_code": fd.research_code,
            "performed_at": fd.performed_at.isoformat(),
            "conclusion": fd.conclusion,
            "structured_data": fd.structured_data,
        }
        for fd in fd_results
    ]

    return {
        "patient_id": patient_id,
        "history": history,
        "lab_results": lab_results,
        "functional_results": fd_data,
    }


@router.get(
    "/form-template/{doctor_role}",
    summary="Шаблон формы для врача",
)
async def get_form_template(
    doctor_role: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Возвращает активный шаблон формы для указанной роли."""
    result = await db.execute(
        select(FormTemplate)
        .where(
            FormTemplate.doctor_role == doctor_role,
            FormTemplate.is_active == True,
        )
        .order_by(FormTemplate.created_at.desc())
        .limit(1)
    )
    template = result.scalar_one_or_none()

    if not template:
        raise HTTPException(status_code=404, detail="Шаблон не найден")

    return {
        "id": template.id,
        "name": template.name,
        "fields_schema": template.fields_schema,
    }


@router.post(
    "/examination",
    summary="Сохранить осмотр",
)
async def save_examination(
    patient_id: int,
    doctor_role: str,
    examination_data: dict,
    route_step_id: int | None = None,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """
    Сохраняет данные осмотра врача.
    """
    # Извлекаем жизненные показатели из examination_data
    vital_data = examination_data.pop("vital_signs", None)

    record_data = {
        "patient_id": patient_id,
        "doctor_role": doctor_role,
        "examination_date": date.today(),
        "route_step_id": route_step_id,
        "examination_data": examination_data,
        "complaints": examination_data.get("complaints"),
        "anamnesis": examination_data.get("anamnesis"),
        "diagnosis": examination_data.get("diagnosis"),
        "recommendations": examination_data.get("recommendations"),
    }

    if vital_data:
        record_data["vital_signs"] = {
            "patient_id": patient_id,
            "record_date": date.today(),
            **vital_data,
        }

    record = await create_medical_record(db, record_data, current_user)

    # Обновляем статус шага маршрута
    if route_step_id:
        result = await db.execute(
            select(PmoRouteStep).where(PmoRouteStep.id == route_step_id)
        )
        step = result.scalar_one_or_none()
        if step:
            step.status = RouteStepStatus.COMPLETED
            step.completed_at = func.now()
            step.doctor_user_id = current_user.id
            await db.commit()

    return {"message": "Осмотр сохранён", "record_id": record.id}