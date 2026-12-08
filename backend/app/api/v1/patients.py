from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select

from app.db.session import get_db
from app.models.patient import Patient

router = APIRouter()


@router.get("/", summary="Список пациентов")
async def list_patients(
    skip: int = 0,
    limit: int = 50,
    search: str | None = None,
    db: AsyncSession = Depends(get_db),
):
    query = select(Patient).offset(skip).limit(limit)

    if search:
        # Простой поиск по ФИО (позже добавим fuzzy matching)
        pattern = f"%{search}%"
        query = query.where(
            (Patient.last_name.ilike(pattern))
            | (Patient.first_name.ilike(pattern))
            | (Patient.middle_name.ilike(pattern))
        )

    result = await db.execute(query.order_by(Patient.last_name))
    return result.scalars().all()


@router.get("/{patient_id}", summary="Карточка пациента")
async def get_patient(patient_id: int, db: AsyncSession = Depends(get_db)):
    result = await db.execute(select(Patient).where(Patient.id == patient_id))
    patient = result.scalar_one_or_none()
    if not patient:
        raise HTTPException(status_code=404, detail="Пациент не найден")
    return patient