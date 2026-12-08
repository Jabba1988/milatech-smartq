from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.dependencies import get_current_user, require_role
from app.db.session import get_db
from app.models.user import User, UserRole
from app.models.risk_assessment import RiskRuleSet, RiskRule, RiskCategory
from app.schemas.bi import (
    RiskRuleSetCreate, RiskRuleSetRead,
    RiskRuleCreate, RiskRuleRead,
    PatientRiskAssessmentRead,
)
from app.services.risk_assessment_service import (
    get_active_rule_set, evaluate_patient_risk, get_risk_registry,
)

router = APIRouter()


# === Управление наборами правил ===

@router.get(
    "/rule-sets",
    response_model=list[RiskRuleSetRead],
    summary="Список наборов правил",
)
async def list_rule_sets(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    result = await db.execute(
        select(RiskRuleSet).order_by(RiskRuleSet.created_at.desc())
    )
    return result.scalars().all()


@router.post(
    "/rule-sets",
    response_model=RiskRuleSetRead,
    status_code=status.HTTP_201_CREATED,
    summary="Создать набор правил (новая версия)",
)
async def create_rule_set(
    data: RiskRuleSetCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role(
        UserRole.SYSTEM_ADMIN,
        UserRole.CMT_HEAD,
    )),
):
    """
    Создаёт новую версию набора правил.
    Для активации нужно вызвать /rule-sets/{id}/activate.
    """
    rule_set = RiskRuleSet(
        name=data.name,
        version=data.version,
        description=data.description,
        is_active=False,
    )
    db.add(rule_set)
    await db.commit()
    await db.refresh(rule_set)
    return rule_set


@router.post(
    "/rule-sets/{rule_set_id}/activate",
    summary="Активировать набор правил",
)
async def activate_rule_set(
    rule_set_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role(
        UserRole.SYSTEM_ADMIN,
        UserRole.CMT_HEAD,
    )),
):
    """
    Активирует набор правил (деактивирует все остальные).
    """
    # Деактивируем все
    result = await db.execute(select(RiskRuleSet))
    for rs in result.scalars().all():
        rs.is_active = False

    # Активируем указанный
    result = await db.execute(
        select(RiskRuleSet).where(RiskRuleSet.id == rule_set_id)
    )
    rule_set = result.scalar_one_or_none()
    if not rule_set:
        raise HTTPException(status_code=404, detail="Набор правил не найден")

    rule_set.is_active = True
    rule_set.approved_by_user_id = current_user.id
    from datetime import datetime, timezone
    rule_set.approved_at = datetime.now(timezone.utc)

    await db.commit()
    return {"message": f"Активирован набор правил: {rule_set.name} v{rule_set.version}"}


# === Управление правилами ===

@router.post(
    "/rule-sets/{rule_set_id}/rules",
    response_model=RiskRuleRead,
    status_code=status.HTTP_201_CREATED,
    summary="Добавить правило в набор",
)
async def create_rule(
    rule_set_id: int,
    data: RiskRuleCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role(
        UserRole.SYSTEM_ADMIN,
        UserRole.CMT_HEAD,
    )),
):
    rule = RiskRule(
        rule_set_id=rule_set_id,
        name=data.name,
        description=data.description,
        risk_category=RiskCategory(data.risk_category),
        weight=data.weight,
        condition=data.condition,
    )
    db.add(rule)
    await db.commit()
    await db.refresh(rule)
    return rule


# === Оценка риска ===

@router.post(
    "/patients/{patient_id}/evaluate",
    summary="Оценить риск пациента",
)
async def evaluate_patient(
    patient_id: int,
    case_id: int | None = None,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """
    Оценивает риск пациента по активному набору правил.
    """
    rule_set = await get_active_rule_set(db)
    if not rule_set:
        raise HTTPException(status_code=400, detail="Нет активного набора правил")

    assessment = await evaluate_patient_risk(db, patient_id, rule_set, case_id)

    return {
        "patient_id": assessment.patient_id,
        "risk_category": assessment.risk_category.value,
        "triggered_rules_count": len(assessment.triggered_rules),
        "triggered_rules": assessment.triggered_rules,
        "assessed_at": assessment.assessed_at.isoformat(),
    }


@router.get(
    "/registry",
    response_model=list[PatientRiskAssessmentRead],
    summary="Реестр пациентов риска (п. 23 ТЗ)",
)
async def risk_registry(
    risk_category: str | None = None,
    skip: int = 0,
    limit: int = 50,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """
    Возвращает реестр пациентов с указанием категории риска.
    """
    category = RiskCategory(risk_category) if risk_category else None
    return await get_risk_registry(db, category, skip, limit)