from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.dependencies import get_current_user, require_role
from app.db.session import get_db
from app.models.medical_record import MedicalRecord, FormTemplate
from app.models.user import User, UserRole
from app.schemas.medical_record import (
    MedicalRecordCreate, MedicalRecordRead,
    MedicalHistoryResponse, VitalSignsRead,
)
from app.services.medical_record_service import (
    create_medical_record, get_patient_medical_history,
)

router = APIRouter()


@router.post(
    "/",
    response_model=MedicalRecordRead,
    status_code=status.HTTP_201_CREATED,
    summary="Создать запись осмотра",
)
async def create_record(
    data: MedicalRecordCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role(
        UserRole.DOCTOR,
        UserRole.OCCUPATIONAL_DOCTOR,
        UserRole.NURSE,
    )),
):
    """
    Создаёт запись медицинского осмотра.
    Доступно врачам и медсёстрам.
    """
    try:
        record = await create_medical_record(
            db=db,
            data=data.model_dump(),
            doctor_user=current_user,
        )
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))

    # Формируем ответ с именем врача
    record_dict = {
        "id": record.id,
        "patient_id": record.patient_id,
        "doctor_user_id": record.doctor_user_id,
        "doctor_role": record.doctor_role,
        "examination_date": record.examination_date,
        "route_step_id": record.route_step_id,
        "form_template_id": record.form_template_id,
        "examination_data": record.examination_data,
        "complaints": record.complaints,
        "anamnesis": record.anamnesis,
        "diagnosis": record.diagnosis,
        "recommendations": record.recommendations,
        "created_at": record.created_at,
        "updated_at": record.updated_at,
        "doctor_name": current_user.display_name,
        "vital_signs": [],
    }

    return record_dict


@router.get(
    "/patient/{patient_id}/history",
    response_model=MedicalHistoryResponse,
    summary="История осмотров пациента",
)
async def get_history(
    patient_id: int,
    limit: int = 50,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """
    Возвращает полную историю осмотров пациента с динамикой показателей.
    """
    return await get_patient_medical_history(db, patient_id, limit)


@router.get(
    "/{record_id}",
    response_model=MedicalRecordRead,
    summary="Получить запись осмотра",
)
async def get_record(
    record_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Возвращает конкретную запись осмотра."""
    result = await db.execute(
        select(MedicalRecord).where(MedicalRecord.id == record_id)
    )
    record = result.scalar_one_or_none()
    if not record:
        raise HTTPException(status_code=404, detail="Запись не найдена")

    return {
        "id": record.id,
        "patient_id": record.patient_id,
        "doctor_user_id": record.doctor_user_id,
        "doctor_role": record.doctor_role,
        "examination_date": record.examination_date,
        "route_step_id": record.route_step_id,
        "form_template_id": record.form_template_id,
        "examination_data": record.examination_data,
        "complaints": record.complaints,
        "anamnesis": record.anamnesis,
        "diagnosis": record.diagnosis,
        "recommendations": record.recommendations,
        "created_at": record.created_at,
        "updated_at": record.updated_at,
        "doctor_name": record.doctor_user.display_name if record.doctor_user else None,
        "vital_signs": [
            {
                "id": v.id,
                "patient_id": v.patient_id,
                "record_date": v.record_date,
                "height_cm": v.height_cm,
                "weight_kg": v.weight_kg,
                "waist_cm": v.waist_cm,
                "systolic_bp": v.systolic_bp,
                "diastolic_bp": v.diastolic_bp,
                "heart_rate": v.heart_rate,
                "spo2": v.spo2,
                "bmi": v.bmi,
                "created_at": v.created_at,
            }
            for v in record.vital_signs
        ],
    }