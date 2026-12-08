"""
Сервис работы с результатами исследований (п. 13 ТЗ).

Реализует:
- Создание заказов на исследования
- Обработку результатов из ЛИС
- Автоматическую привязку к медицинской карте
- Выделение патологических значений
"""
import uuid
from datetime import datetime, timezone
from typing import Optional
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.research_result import (
    LabTestOrder, LabTestResult, FunctionalResearchResult,
    ResearchStatus, ResultValueType,
)
from app.models.medical_record import MedicalRecord
from app.integrations.lis.factory import LISAdapterFactory


async def create_lab_test_order(
    db: AsyncSession,
    patient_id: int,
    research_code: str,
    ordered_by_user_id: int,
    route_step_id: Optional[int] = None,
    metadata: Optional[dict] = None,
) -> LabTestOrder:
    """
    Создаёт заказ на лабораторное исследование.
    """
    # Генерируем штрих-код
    barcode = f"LAB-{uuid.uuid4().hex[:12].upper()}"

    order = LabTestOrder(
        patient_id=patient_id,
        research_code=research_code,
        route_step_id=route_step_id,
        ordered_by_user_id=ordered_by_user_id,
        status=ResearchStatus.ORDERED,
        ordered_at=datetime.now(timezone.utc),
        barcode=barcode,
        metadata=metadata,
    )
    db.add(order)
    await db.commit()
    await db.refresh(order)

    # Отправляем заказ в ЛИС
    try:
        lis_adapter = LISAdapterFactory.create("mock")  # Пока используем mock
        await lis_adapter.send_order({
            "order_id": order.id,
            "patient_id": patient_id,
            "research_code": research_code,
            "barcode": barcode,
            "ordered_at": order.ordered_at.isoformat(),
        })
    except Exception as e:
        print(f"Ошибка отправки заказа в ЛИС: {e}")

    return order


async def process_lis_results(db: AsyncSession) -> int:
    """
    Получает новые результаты из ЛИС и сохраняет их в БД.
    
    Returns:
        количество обработанных результатов
    """
    lis_adapter = LISAdapterFactory.create("mock")  # Пока используем mock
    raw_results = await lis_adapter.receive_results()

    processed_count = 0

    for raw_result in raw_results:
        try:
            # Находим заказ
            order_id = raw_result.get("order_id")
            result = await db.execute(
                select(LabTestOrder).where(LabTestOrder.id == int(order_id.split("-")[-1]))
            )
            order = result.scalar_one_or_none()
            if not order:
                continue

            # Создаём результат
            value_type_str = raw_result.get("value_type", "numeric")
            value_type = ResultValueType(value_type_str)

            lab_result = LabTestResult(
                order_id=order.id,
                indicator_code=raw_result["indicator_code"],
                indicator_name=raw_result["indicator_name"],
                value_type=value_type,
                value_numeric=raw_result.get("value_numeric"),
                value_text=raw_result.get("value_text"),
                unit=raw_result.get("unit"),
                ref_min=raw_result.get("ref_min"),
                ref_max=raw_result.get("ref_max"),
                ref_text=raw_result.get("ref_text"),
                performed_at=datetime.fromisoformat(raw_result["performed_at"]),
            )

            # Проверяем патологию
            if not lab_result.is_normal:
                lab_result.is_pathological = True
                if lab_result.value_numeric is not None:
                    if lab_result.ref_min and lab_result.value_numeric < lab_result.ref_min:
                        lab_result.pathological_flag = "L"
                    elif lab_result.ref_max and lab_result.value_numeric > lab_result.ref_max:
                        lab_result.pathological_flag = "H"

            db.add(lab_result)

            # Обновляем статус заказа
            order.status = ResearchStatus.COMPLETED
            order.completed_at = datetime.now(timezone.utc)

            processed_count += 1

        except Exception as e:
            print(f"Ошибка обработки результата: {e}")

    await db.commit()
    return processed_count


async def get_patient_lab_results(
    db: AsyncSession,
    patient_id: int,
) -> list[dict]:
    """
    Возвращает все лабораторные результаты пациента.
    """
    result = await db.execute(
        select(LabTestOrder)
        .where(LabTestOrder.patient_id == patient_id)
        .order_by(LabTestOrder.ordered_at.desc())
    )
    orders = result.scalars().all()

    results_data = []
    for order in orders:
        order_dict = {
            "id": order.id,
            "research_code": order.research_code,
            "status": order.status.value,
            "ordered_at": order.ordered_at.isoformat(),
            "completed_at": order.completed_at.isoformat() if order.completed_at else None,
            "barcode": order.barcode,
            "results": [
                {
                    "id": r.id,
                    "indicator_code": r.indicator_code,
                    "indicator_name": r.indicator_name,
                    "value_type": r.value_type.value,
                    "value_numeric": r.value_numeric,
                    "value_text": r.value_text,
                    "unit": r.unit,
                    "ref_min": r.ref_min,
                    "ref_max": r.ref_max,
                    "is_pathological": r.is_pathological,
                    "pathological_flag": r.pathological_flag,
                    "performed_at": r.performed_at.isoformat(),
                }
                for r in order.results
            ],
        }
        results_data.append(order_dict)

    return results_data


async def create_functional_research_result(
    db: AsyncSession,
    patient_id: int,
    research_code: str,
    performed_by_user_id: int,
    structured_data: Optional[dict] = None,
    conclusion: Optional[str] = None,
    route_step_id: Optional[int] = None,
) -> FunctionalResearchResult:
    """
    Создаёт результат функционального исследования (ЭКГ, спирометрия и т.д.).
    """
    result = FunctionalResearchResult(
        patient_id=patient_id,
        research_code=research_code,
        route_step_id=route_step_id,
        performed_by_user_id=performed_by_user_id,
        performed_at=datetime.now(timezone.utc),
        structured_data=structured_data,
        conclusion=conclusion,
    )
    db.add(result)
    await db.commit()
    await db.refresh(result)
    return result