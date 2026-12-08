"""
Сервис работы с медицинской картой (п. 11-12 ТЗ).

Реализует:
- Создание записей осмотра
- Автоматическое сохранение жизненных показателей
- Получение истории осмотров с динамикой
- Анализ патологической динамики
"""
from datetime import date, datetime
from typing import Optional
from sqlalchemy import select, func
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.models.medical_record import MedicalRecord, VitalSigns, FormTemplate
from app.models.patient import Patient
from app.models.user import User


async def create_medical_record(
    db: AsyncSession,
    data: dict,
    doctor_user: User,
) -> MedicalRecord:
    """
    Создаёт запись медицинского осмотра.
    
    Автоматически:
    - Сохраняет жизненные показатели (если указаны)
    - Привязывает к маршруту ПМО (если указан route_step_id)
    """
    # Извлекаем vital_signs из данных
    vital_data = data.pop("vital_signs", None)

    # Создаём запись осмотра
    record = MedicalRecord(
        patient_id=data["patient_id"],
        doctor_user_id=doctor_user.id,
        doctor_role=data["doctor_role"],
        examination_date=data["examination_date"],
        route_step_id=data.get("route_step_id"),
        form_template_id=data.get("form_template_id"),
        examination_data=data.get("examination_data"),
        complaints=data.get("complaints"),
        anamnesis=data.get("anamnesis"),
        diagnosis=data.get("diagnosis"),
        recommendations=data.get("recommendations"),
    )
    db.add(record)
    await db.flush()  # Получаем record.id

    # Сохраняем жизненные показатели
    if vital_data:
        vital = VitalSigns(
            patient_id=data["patient_id"],
            record_date=data["examination_date"],
            height_cm=vital_data.get("height_cm"),
            weight_kg=vital_data.get("weight_kg"),
            waist_cm=vital_data.get("waist_cm"),
            systolic_bp=vital_data.get("systolic_bp"),
            diastolic_bp=vital_data.get("diastolic_bp"),
            heart_rate=vital_data.get("heart_rate"),
            spo2=vital_data.get("spo2"),
            medical_record_id=record.id,
        )
        db.add(vital)

    await db.commit()
    await db.refresh(record)
    return record


async def get_patient_medical_history(
    db: AsyncSession,
    patient_id: int,
    limit: int = 50,
) -> dict:
    """
    Возвращает историю осмотров пациента с динамикой показателей.
    
    Анализирует патологическую динамику (п. 12 ТЗ):
    - Рост АД
    - Рост веса/ИМТ
    - Изменения лабораторных показателей
    """
    # Получаем все записи осмотра
    result = await db.execute(
        select(MedicalRecord)
        .where(MedicalRecord.patient_id == patient_id)
        .options(selectinload(MedicalRecord.vital_signs))
        .order_by(MedicalRecord.examination_date.desc())
        .limit(limit)
    )
    records = result.scalars().all()

    # Получаем историю жизненных показателей
    result = await db.execute(
        select(VitalSigns)
        .where(VitalSigns.patient_id == patient_id)
        .order_by(VitalSigns.record_date.asc())
    )
    vital_signs = result.scalars().all()

    # Формируем динамику
    dynamics = {}
    
    if vital_signs:
        # Сортируем по дате
        vital_signs.sort(key=lambda v: v.record_date)
        
        # Собираем временные ряды
        dynamics["systolic_bp"] = [v.systolic_bp for v in vital_signs if v.systolic_bp]
        dynamics["diastolic_bp"] = [v.diastolic_bp for v in vital_signs if v.diastolic_bp]
        dynamics["heart_rate"] = [v.heart_rate for v in vital_signs if v.heart_rate]
        dynamics["weight_kg"] = [v.weight_kg for v in vital_signs if v.weight_kg]
        dynamics["bmi"] = [v.bmi for v in vital_signs if v.bmi]

        # Анализируем тренды
        dynamics["trends"] = analyze_trends(vital_signs)

    # Добавляем имена врачей
    records_data = []
    for record in records:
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
        records_data.append(record_dict)

    return {
        "patient_id": patient_id,
        "records": records_data,
        "vital_signs_history": [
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
            for v in vital_signs
        ],
        "dynamics": dynamics,
    }


def analyze_trends(vital_signs: list[VitalSigns]) -> dict:
    """
    Анализирует тренды жизненных показателей.
    
    Возвращает:
    - direction: "up" | "down" | "stable"
    - severity: "normal" | "warning" | "critical"
    - message: текстовое описание
    """
    trends = {}

    if len(vital_signs) < 2:
        return trends

    # Анализ АД
    systolic_values = [v.systolic_bp for v in vital_signs if v.systolic_bp]
    if len(systolic_values) >= 2:
        first = systolic_values[0]
        last = systolic_values[-1]
        diff = last - first

        if diff > 20:
            trends["systolic_bp"] = {
                "direction": "up",
                "severity": "critical" if last > 160 else "warning",
                "message": f"Систолическое АД выросло на {diff} мм рт.ст. ({first} → {last})",
            }
        elif diff < -20:
            trends["systolic_bp"] = {
                "direction": "down",
                "severity": "warning",
                "message": f"Систолическое АД снизилось на {abs(diff)} мм рт.ст. ({first} → {last})",
            }
        else:
            trends["systolic_bp"] = {
                "direction": "stable",
                "severity": "normal",
                "message": f"Систолическое АД стабильно ({last} мм рт.ст.)",
            }

    # Анализ веса/ИМТ
    weight_values = [v.weight_kg for v in vital_signs if v.weight_kg]
    if len(weight_values) >= 2:
        first = weight_values[0]
        last = weight_values[-1]
        diff = last - first

        if diff > 5:
            trends["weight_kg"] = {
                "direction": "up",
                "severity": "warning",
                "message": f"Масса тела выросла на {diff:.1f} кг ({first:.1f} → {last:.1f})",
            }
        elif diff < -5:
            trends["weight_kg"] = {
                "direction": "down",
                "severity": "warning",
                "message": f"Масса тела снизилась на {abs(diff):.1f} кг ({first:.1f} → {last:.1f})",
            }
        else:
            trends["weight_kg"] = {
                "direction": "stable",
                "severity": "normal",
                "message": f"Масса тела стабильна ({last:.1f} кг)",
            }

    # Анализ ИМТ
    bmi_values = [v.bmi for v in vital_signs if v.bmi]
    if len(bmi_values) >= 2:
        last_bmi = bmi_values[-1]
        if last_bmi >= 30:
            trends["bmi"] = {
                "direction": "up" if bmi_values[-1] > bmi_values[0] else "stable",
                "severity": "critical",
                "message": f"ИМТ {last_bmi} — ожирение",
            }
        elif last_bmi >= 25:
            trends["bmi"] = {
                "direction": "up" if bmi_values[-1] > bmi_values[0] else "stable",
                "severity": "warning",
                "message": f"ИМТ {last_bmi} — избыточный вес",
            }

    return trends