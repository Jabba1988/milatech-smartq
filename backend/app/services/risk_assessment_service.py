"""
Сервис оценки риска пациентов (п. 23 ТЗ).

Реализует:
- Загрузку активного набора правил
- Оценку пациента по правилам
- Формирование реестра риска
"""
from datetime import datetime, timezone
from typing import Optional
from sqlalchemy import select, func, and_, or_
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.risk_assessment import (
    RiskRuleSet, RiskRule, PatientRiskAssessment, RiskCategory,
)
from app.models.patient import Patient
from app.models.medical_record import VitalSigns, MedicalRecord
from app.models.research_result import LabTestResult, LabTestOrder


async def get_active_rule_set(db: AsyncSession) -> Optional[RiskRuleSet]:
    """Возвращает активный набор правил стратификации."""
    result = await db.execute(
        select(RiskRuleSet).where(RiskRuleSet.is_active == True)
    )
    return result.scalar_one_or_none()


async def evaluate_patient_risk(
    db: AsyncSession,
    patient_id: int,
    rule_set: RiskRuleSet,
    case_id: Optional[int] = None,
) -> PatientRiskAssessment:
    """
    Оценивает риск пациента по активному набору правил.
    
    Алгоритм:
    1. Загружает последние данные пациента (жизненные показатели, лаборатория)
    2. Применяет каждое правило
    3. Определяет максимальную категорию риска из сработавших правил
    4. Сохраняет результат
    """
    # Загружаем данные пациента
    patient_data = await _load_patient_data(db, patient_id)

    # Применяем правила
    triggered_rules = []
    max_risk_category = RiskCategory.LOW

    for rule in rule_set.rules:
        if not rule.is_active:
            continue

        if _evaluate_condition(rule.condition, patient_data):
            triggered_rules.append({
                "rule_id": rule.id,
                "rule_name": rule.name,
                "category": rule.risk_category.value,
                "weight": rule.weight,
                "reason": _generate_reason(rule.condition, patient_data),
            })

            # Обновляем максимальную категорию
            if _risk_category_priority(rule.risk_category) > _risk_category_priority(max_risk_category):
                max_risk_category = rule.risk_category

    # Сохраняем результат
    assessment = PatientRiskAssessment(
        patient_id=patient_id,
        rule_set_id=rule_set.id,
        risk_category=max_risk_category,
        triggered_rules=triggered_rules,
        assessed_at=datetime.now(timezone.utc),
        case_id=case_id,
    )
    db.add(assessment)
    await db.commit()
    await db.refresh(assessment)

    return assessment


async def _load_patient_data(db: AsyncSession, patient_id: int) -> dict:
    """Загружает последние данные пациента для оценки риска."""
    data = {}

    # Последние жизненные показатели
    result = await db.execute(
        select(VitalSigns)
        .where(VitalSigns.patient_id == patient_id)
        .order_by(VitalSigns.record_date.desc())
        .limit(1)
    )
    vital = result.scalar_one_or_none()
    if vital:
        data["vital_signs"] = {
            "systolic_bp": vital.systolic_bp,
            "diastolic_bp": vital.diastolic_bp,
            "heart_rate": vital.heart_rate,
            "weight_kg": vital.weight_kg,
            "height_cm": vital.height_cm,
            "bmi": vital.bmi,
        }

    # Последние лабораторные результаты
    result = await db.execute(
        select(LabTestOrder)
        .where(LabTestOrder.patient_id == patient_id)
        .order_by(LabTestOrder.ordered_at.desc())
        .limit(5)
    )
    orders = result.scalars().all()

    lab_results = {}
    for order in orders:
        for lab_result in order.results:
            lab_results[lab_result.indicator_code] = {
                "value": lab_result.value_numeric,
                "unit": lab_result.unit,
                "ref_min": lab_result.ref_min,
                "ref_max": lab_result.ref_max,
                "is_pathological": lab_result.is_pathological,
            }
    data["lab_results"] = lab_results

    return data


def _evaluate_condition(condition: dict, patient_data: dict) -> bool:
    """
    Рекурсивно оценивает JSON-условие.
    
    Поддерживает:
    - Простые условия: {"field": "...", "operator": "...", "value": ...}
    - Логические операторы: {"logic": "AND"|"OR", "conditions": [...]}
    """
    if "logic" in condition:
        # Логический оператор
        logic = condition["logic"].upper()
        sub_conditions = condition.get("conditions", [])

        if logic == "AND":
            return all(_evaluate_condition(c, patient_data) for c in sub_conditions)
        elif logic == "OR":
            return any(_evaluate_condition(c, patient_data) for c in sub_conditions)
        return False

    # Простое условие
    field_path = condition.get("field", "")
    operator = condition.get("operator", "==")
    expected_value = condition.get("value")

    # Извлекаем значение из данных пациента
    actual_value = _get_nested_value(patient_data, field_path)

    if actual_value is None:
        return False

    # Применяем оператор
    if operator == ">":
        return actual_value > expected_value
    elif operator == ">=":
        return actual_value >= expected_value
    elif operator == "<":
        return actual_value < expected_value
    elif operator == "<=":
        return actual_value <= expected_value
    elif operator == "==":
        return actual_value == expected_value
    elif operator == "!=":
        return actual_value != expected_value
    elif operator == "in_range":
        # expected_value = {"min": ..., "max": ...}
        min_val = expected_value.get("min")
        max_val = expected_value.get("max")
        return (min_val is None or actual_value >= min_val) and (max_val is None or actual_value <= max_val)

    return False


def _get_nested_value(data: dict, path: str):
    """Извлекает значение по пути: 'vital_signs.systolic_bp'."""
    keys = path.split(".")
    value = data
    for key in keys:
        if isinstance(value, dict):
            value = value.get(key)
        else:
            return None
    return value


def _generate_reason(condition: dict, patient_data: dict) -> str:
    """Генерирует текстовое описание причины срабатывания правила."""
    field_path = condition.get("field", "")
    operator = condition.get("operator", "")
    expected_value = condition.get("value")

    actual_value = _get_nested_value(patient_data, field_path)

    if operator == ">":
        return f"{field_path} = {actual_value} > {expected_value}"
    elif operator == "<":
        return f"{field_path} = {actual_value} < {expected_value}"
    elif operator == "in_range":
        return f"{field_path} = {actual_value} вне диапазона {expected_value}"
    else:
        return f"{field_path} = {actual_value} {operator} {expected_value}"


def _risk_category_priority(category: RiskCategory) -> int:
    """Возвращает приоритет категории риска (больше = опаснее)."""
    priorities = {
        RiskCategory.LOW: 1,
        RiskCategory.MEDIUM: 2,
        RiskCategory.HIGH: 3,
    }
    return priorities.get(category, 0)


async def get_risk_registry(
    db: AsyncSession,
    risk_category: Optional[RiskCategory] = None,
    skip: int = 0,
    limit: int = 50,
) -> list[dict]:
    """
    Возвращает реестр пациентов риска (п. 23 ТЗ).
    """
    query = select(PatientRiskAssessment).order_by(
        PatientRiskAssessment.risk_category.desc(),
        PatientRiskAssessment.assessed_at.desc(),
    )

    if risk_category:
        query = query.where(PatientRiskAssessment.risk_category == risk_category)

    query = query.offset(skip).limit(limit)

    result = await db.execute(query)
    assessments = result.scalars().all()

    return [
        {
            "patient_id": a.patient_id,
            "patient_name": a.patient.full_name,
            "risk_category": a.risk_category.value,
            "triggered_rules_count": len(a.triggered_rules),
            "assessed_at": a.assessed_at.isoformat(),
            "triggered_rules": a.triggered_rules,
        }
        for a in assessments
    ]