from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.dependencies import get_current_user, require_role
from app.db.session import get_db
from app.models.pmo import (
    PmoProgram, PmoProgramRule, PmoCase, PmoRouteStep,
    PmoCaseStatus, RouteStepStatus,
)
from app.models.user import User, UserRole
from app.schemas.pmo import (
    PmoProgramCreate, PmoProgramRead,
    PmoProgramRuleCreate, PmoProgramRuleRead,
    PmoCaseCreate, PmoCaseRead,
)

router = APIRouter()


# === Программы ПМО ===

@router.get(
    "/programs",
    response_model=list[PmoProgramRead],
    summary="Список программ ПМО",
)
async def list_programs(
    enterprise_id: int | None = None,
    year: int | None = None,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    query = select(PmoProgram).options(selectinload(PmoProgram.rules))
    if enterprise_id:
        query = query.where(PmoProgram.enterprise_id == enterprise_id)
    if year:
        query = query.where(PmoProgram.year == year)
    result = await db.execute(query.order_by(PmoProgram.year.desc()))
    return result.scalars().all()


@router.post(
    "/programs",
    response_model=PmoProgramRead,
    status_code=status.HTTP_201_CREATED,
    summary="Создать программу ПМО",
)
async def create_program(
    data: PmoProgramCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role(
        UserRole.SYSTEM_ADMIN,
        UserRole.CMT_HEAD,
        UserRole.OCCUPATIONAL_DOCTOR,
    )),
):
    program = PmoProgram(**data.model_dump())
    db.add(program)
    await db.commit()
    await db.refresh(program)
    return program


@router.post(
    "/programs/{program_id}/rules",
    response_model=PmoProgramRuleRead,
    status_code=status.HTTP_201_CREATED,
    summary="Добавить правило в программу",
)
async def create_rule(
    program_id: int,
    data: PmoProgramRuleCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role(
        UserRole.SYSTEM_ADMIN,
        UserRole.CMT_HEAD,
        UserRole.OCCUPATIONAL_DOCTOR,
    )),
):
    # Проверяем существование программы
    result = await db.execute(select(PmoProgram).where(PmoProgram.id == program_id))
    if not result.scalar_one_or_none():
        raise HTTPException(status_code=404, detail="Программа не найдена")

    rule = PmoProgramRule(program_id=program_id, **data.model_dump())
    db.add(rule)
    await db.commit()
    await db.refresh(rule)
    return rule


# === Случаи ПМО ===

@router.get(
    "/cases",
    response_model=list[PmoCaseRead],
    summary="Список случаев ПМО",
)
async def list_cases(
    employee_id: int | None = None,
    status_filter: PmoCaseStatus | None = None,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    query = select(PmoCase).options(selectinload(PmoCase.route_steps))
    if employee_id:
        query = query.where(PmoCase.employee_id == employee_id)
    if status_filter:
        query = query.where(PmoCase.status == status_filter)
    result = await db.execute(query.order_by(PmoCase.created_at.desc()))
    return result.scalars().all()


@router.post(
    "/cases",
    response_model=PmoCaseRead,
    status_code=status.HTTP_201_CREATED,
    summary="Создать случай ПМО",
)
async def create_case(
    data: PmoCaseCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role(
        UserRole.SYSTEM_ADMIN,
        UserRole.REGISTRAR,
        UserRole.CMT_HEAD,
    )),
):
    # Проверяем программу и работника
    prog_result = await db.execute(select(PmoProgram).where(PmoProgram.id == data.program_id))
    program = prog_result.scalar_one_or_none()
    if not program:
        raise HTTPException(status_code=404, detail="Программа не найдена")

    # Находим правило для работника (по должности)
    from app.models.employee import Employee
    emp_result = await db.execute(
        select(Employee).where(Employee.id == data.employee_id)
    )
    employee = emp_result.scalar_one_or_none()
    if not employee:
        raise HTTPException(status_code=404, detail="Работник не найден")

    # Создаём случай
    case = PmoCase(
        employee_id=data.employee_id,
        program_id=data.program_id,
        planned_date=data.planned_date,
        status=PmoCaseStatus.PLANNED,
    )
    db.add(case)
    await db.flush()

    # Формируем маршрут из правил программы
    # (упрощённо: ищем правило по должности работника)
    rule_result = await db.execute(
        select(PmoProgramRule).where(
            PmoProgramRule.program_id == data.program_id,
        )
    )
    rules = rule_result.scalars().all()

    # TODO: здесь должна быть сложная логика сопоставления должности с правилом
    # Пока просто берём первое правило для примера
    if rules:
        rule = rules[0]
        step_order = 1

        # Добавляем врачей
        for doctor_role in rule.doctors_required:
            step = PmoRouteStep(
                case_id=case.id,
                step_order=step_order,
                step_type="doctor",
                specialist_role=doctor_role,
                status=RouteStepStatus.PENDING,
            )
            db.add(step)
            step_order += 1

        # Добавляем исследования
        for research in rule.researches_required:
            step = PmoRouteStep(
                case_id=case.id,
                step_order=step_order,
                step_type="research",
                specialist_role=research,
                status=RouteStepStatus.PENDING,
            )
            db.add(step)
            step_order += 1

    await db.commit()
    await db.refresh(case)
    return case