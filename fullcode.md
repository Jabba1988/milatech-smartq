### backend/alembic/env.py

```python
import asyncio
from logging.config import fileConfig
from sqlalchemy import pool
from sqlalchemy.ext.asyncio import create_async_engine
from alembic import context

from app.core.config import settings
from app.models import Base  # важно: импортируем все модели

config = context.config
if config.config_file_name is not None:
    fileConfig(config.config_file_name)

target_metadata = Base.metadata


def run_migrations_offline() -> None:
    context.configure(
        url=settings.DATABASE_URL,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
    )
    with context.begin_transaction():
        context.run_migrations()


def do_run_migrations(connection):
    context.configure(connection=connection, target_metadata=target_metadata)
    with context.begin_transaction():
        context.run_migrations()


async def run_async_migrations():
    connectable = create_async_engine(settings.DATABASE_URL, poolclass=pool.NullPool)
    async with connectable.connect() as connection:
        await connection.run_sync(do_run_migrations)
    await connectable.dispose()


def run_migrations_online() -> None:
    asyncio.run(run_async_migrations())


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
```
### backend/alembic.ini

```
[alembic]
script_location = alembic
sqlalchemy.url = postgresql+asyncpg://mila:mila_secret@localhost:5432/mila_mis

[loggers]
keys = root,sqlalchemy,alembic

[handlers]
keys = console

[formatters]
keys = generic

[logger_root]
level = WARN
handlers = console

[logger_sqlalchemy]
level = WARN
handlers =
qualname = sqlalchemy.engine

[logger_alembic]
level = INFO
handlers =
qualname = alembic

[handler_console]
class = StreamHandler
args = (sys.stderr,)
level = NOTSET
formatter = generic

[formatter_generic]
format = %(levelname)-5.5s [%(name)s] %(message)s
datefmt = %H:%M:%S
```
### backend/app/api/v1/auth.py

```python
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.security import verify_password, create_access_token
from app.db.session import get_db
from app.models.user import User
from app.schemas.auth import LoginRequest, TokenResponse

router = APIRouter()


@router.post(
    "/login",
    response_model=TokenResponse,
    summary="Получить JWT-токен",
)
async def login(
    data: LoginRequest,
    db: AsyncSession = Depends(get_db),
):
    """
    Аутентификация по логину и паролю.
    Возвращает JWT-токен для использования в заголовке Authorization: Bearer <token>.
    """
    result = await db.execute(select(User).where(User.login == data.login))
    user = result.scalar_one_or_none()

    if not user or not verify_password(data.password, user.hashed_password):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Неверный логин или пароль",
        )

    if not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Учётная запись заблокирована",
        )

    access_token = create_access_token(
        data={
            "sub": user.login,
            "role": user.role.value,
            "user_id": user.id,
        }
    )

    return TokenResponse(
        access_token=access_token,
        expires_in=480 * 60,  # 8 часов в секундах
    )


@router.get("/me", summary="Текущий пользователь")
async def get_me(user: User = Depends(get_current_user)):
    """Возвращает данные текущего авторизованного пользователя."""
    from app.schemas.user import UserRead
    return UserRead.model_validate(user)


# Чтобы избежать циклического импорта
from app.core.dependencies import get_current_user
```
### backend/app/api/v1/bi.py

```python
from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.dependencies import get_current_user, require_role
from app.db.session import get_db
from app.models.user import User, UserRole
from app.schemas.bi import (
    ExecutiveDashboardResponse,
    EnterpriseAnalyticsRequest,
    EnterpriseAnalyticsResponse,
)
from app.services.bi_service import get_executive_dashboard, get_enterprise_analytics

router = APIRouter()


@router.get(
    "/dashboard/executive",
    response_model=ExecutiveDashboardResponse,
    summary="Dashboard руководителя (п. 21 ТЗ)",
)
async def executive_dashboard(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role(
        UserRole.CHIEF_DOCTOR,
        UserRole.CMT_HEAD,
        UserRole.SYSTEM_ADMIN,
    )),
):
    """
    Возвращает сводку за сегодня:
    - Сколько пришло / прошло / проблемных
    - Среднее время ПМО и ожидания
    - Самая большая очередь
    """
    return await get_executive_dashboard(db)


@router.get(
    "/analytics/enterprise/{enterprise_id}",
    response_model=EnterpriseAnalyticsResponse,
    summary="Аналитика по предприятию (п. 22 ТЗ)",
)
async def enterprise_analytics(
    enterprise_id: int,
    start_date: str | None = Query(None, description="Начало периода (YYYY-MM-DD)"),
    end_date: str | None = Query(None, description="Конец периода (YYYY-MM-DD)"),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role(
        UserRole.CHIEF_DOCTOR,
        UserRole.CMT_HEAD,
        UserRole.STATISTICIAN,
    )),
):
    """
    Аналитика по предприятию с фильтрацией по периоду.
    """
    from datetime import date
    start = date.fromisoformat(start_date) if start_date else None
    end = date.fromisoformat(end_date) if end_date else None

    return await get_enterprise_analytics(db, enterprise_id, start, end)
```
### backend/app/api/v1/board.py

```python
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.session import get_db
from app.models.queue import QueueTicket, ServicePoint, TicketStatus
from app.schemas.queue import QueueStateResponse
from app.services.queue_service import get_queue_state

router = APIRouter()


@router.get(
    "/board/state",
    response_model=QueueStateResponse,
    summary="Состояние очереди для табло (REST fallback)",
)
async def board_state(
    service_point_id: int | None = None,
    db: AsyncSession = Depends(get_db),
):
    """
    REST-эндпоинт для табло (если WebSocket недоступен).
    Табло может опрашивать этот эндпоинт каждые 2-3 секунды.
    """
    return await get_queue_state(db, service_point_id)


@router.get(
    "/board/voice/{ticket_number}",
    summary="Текст для голосового оповещения",
)
async def get_voice_text(
    ticket_number: str,
    cabinet: str | None = None,
    db: AsyncSession = Depends(get_db),
):
    """
    Возвращает текст для синтеза речи (TTS).
    Пример: "А-001, 201 кабинет"
    """
    # Находим талон
    result = await db.execute(
        select(QueueTicket).where(QueueTicket.ticket_number == ticket_number)
    )
    ticket = result.scalar_one_or_none()
    
    if not ticket:
        raise HTTPException(status_code=404, detail="Талон не найден")
    
    # Формируем текст
    cabinet_text = f", {cabinet} кабинет" if cabinet else ""
    voice_text = f"{ticket_number}{cabinet_text}"
    
    return {
        "ticket_number": ticket_number,
        "voice_text": voice_text,
        "voice_text_en": f"Ticket {ticket_number}{cabinet_text}",  # Для английского TTS
    }


@router.get(
    "/board/announcements",
    summary="Последние вызовы для табло",
)
async def get_recent_announcements(
    limit: int = 10,
    db: AsyncSession = Depends(get_db),
):
    """
    Возвращает последние вызванные талоны (для отображения на табло).
    """
    result = await db.execute(
        select(QueueTicket)
        .where(QueueTicket.status.in_([TicketStatus.CALLED, TicketStatus.IN_SERVICE]))
        .order_by(QueueTicket.called_at.desc())
        .limit(limit)
    )
    tickets = result.scalars().all()
    
    return [
        {
            "ticket_number": t.ticket_number,
            "cabinet": t.service_point.cabinet_number if t.service_point else None,
            "floor": t.service_point.floor if t.service_point else None,
            "status": t.status.value,
            "called_at": t.called_at.isoformat() if t.called_at else None,
        }
        for t in tickets
    ]
```
### backend/app/api/v1/conclusions.py

```python
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.dependencies import get_current_user, require_role
from app.db.session import get_db
from app.models.user import User, UserRole
from app.models.conclusion import PmoConclusion, EcpIntegrationLog, FitnessCategory, EcpLogStatus
from app.services.conclusion_service import check_case_completeness, create_conclusion
from app.services.ecp_gateway import process_ecp_queue

router = APIRouter()


class ConclusionCreateRequest:
    # Для простоты используем dict, в продакшене лучше Pydantic BaseModel
    pass


@router.get(
    "/cases/{case_id}/completeness",
    summary="Проверка комплектности ПМО",
)
async def get_completeness(
    case_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """
    Возвращает статус готовности ПМО к формированию заключения.
    Показывает, какие кабинеты не пройдены (п. 16 ТЗ).
    """
    return await check_case_completeness(db, case_id)


@router.post(
    "/cases/{case_id}/conclusion",
    status_code=status.HTTP_201_CREATED,
    summary="Сформировать итоговое заключение",
)
async def create_case_conclusion(
    case_id: int,
    fitness_category: FitnessCategory,
    recommendations: str | None = None,
    restrictions: str | None = None,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role(UserRole.OCCUPATIONAL_DOCTOR)),
):
    """
    Формирует заключение профпатолога.
    Если ПМО не завершён, система сохранит заключение, но пометит его как is_complete=False
    и добавит предупреждение в лог ЕЦП.
    """
    conclusion = await create_conclusion(
        db=db,
        case_id=case_id,
        doctor_user=current_user,
        fitness_category=fitness_category,
        recommendations=recommendations,
        restrictions=restrictions,
    )
    return {
        "id": conclusion.id,
        "case_id": conclusion.case_id,
        "fitness_category": conclusion.fitness_category.value,
        "is_complete": conclusion.is_complete,
        "completeness_details": conclusion.completeness_check_details,
        "message": "Заключение сохранено и поставлено в очередь на отправку в ЕЦП"
    }


@router.get(
    "/ecp/logs",
    summary="Журнал интеграции с ЕЦП",
)
async def get_ecp_logs(
    status_filter: EcpLogStatus | None = None,
    skip: int = 0,
    limit: int = 50,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role(
        UserRole.SYSTEM_ADMIN,
        UserRole.INTEGRATION_ADMIN,
        UserRole.CHIEF_DOCTOR,
    )),
):
    """
    Журнал обмена данными с ЕЦП (п. 19 ТЗ).
    Позволяет увидеть ошибки и инициировать повторную отправку.
    """
    query = select(EcpIntegrationLog).order_by(EcpIntegrationLog.created_at.desc()).offset(skip).limit(limit)
    if status_filter:
        query = query.where(EcpIntegrationLog.status == status_filter)
    
    result = await db.execute(query)
    logs = result.scalars().all()
    
    return [
        {
            "id": log.id,
            "document_type": log.document_type,
            "status": log.status.value,
            "retry_count": log.retry_count,
            "next_retry_at": log.next_retry_at.isoformat() if log.next_retry_at else None,
            "ecp_response_code": log.ecp_response_code,
            "ecp_response_message": log.ecp_response_message,
            "created_at": log.created_at.isoformat(),
        }
        for log in logs
    ]


@router.post(
    "/ecp/process-queue",
    summary="Запустить обработку очереди ЕЦП (вручную)",
)
async def trigger_ecp_queue(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role(UserRole.INTEGRATION_ADMIN)),
):
    """
    Ручной запуск обработки очереди отправки в ЕЦП.
    В продакшене это делает Celery Beat по расписанию.
    """
    await process_ecp_queue(db, limit=20)
    return {"message": "Очередь обработана"}
```
### backend/app/api/v1/doctor.py

```python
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
```
### backend/app/api/v1/employees.py

```python
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select

from app.db.session import get_db
from app.models.employee import Employee

router = APIRouter()


@router.get("/", summary="Список работников")
async def list_employees(
    enterprise_id: int | None = None,
    skip: int = 0,
    limit: int = 50,
    db: AsyncSession = Depends(get_db),
):
    query = select(Employee)
    if enterprise_id:
        query = query.where(Employee.enterprise_id == enterprise_id)

    result = await db.execute(query.offset(skip).limit(limit))
    return result.scalars().all()
```
### backend/app/api/v1/enterprises.py

```python
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select

from app.core.dependencies import get_current_user, require_role
from app.db.session import get_db
from app.models.enterprise import Enterprise
from app.models.user import User, UserRole
from app.schemas.enterprise import EnterpriseCreate, EnterpriseRead

router = APIRouter()


@router.get("/", response_model=list[EnterpriseRead], summary="Список предприятий")
async def list_enterprises(
    skip: int = 0,
    limit: int = 50,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),  # Любой авторизованный
):
    result = await db.execute(
        select(Enterprise).offset(skip).limit(limit).order_by(Enterprise.name)
    )
    return result.scalars().all()


@router.post(
    "/",
    response_model=EnterpriseRead,
    status_code=status.HTTP_201_CREATED,
    summary="Создать предприятие",
)
async def create_enterprise(
    data: EnterpriseCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role(
        UserRole.SYSTEM_ADMIN,
        UserRole.REGISTRAR,
        UserRole.CMT_HEAD,
    )),
):
    existing = await db.execute(select(Enterprise).where(Enterprise.inn == data.inn))
    if existing.scalar_one_or_none():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Предприятие с таким ИНН уже существует",
        )

    enterprise = Enterprise(**data.model_dump())
    db.add(enterprise)
    await db.commit()
    await db.refresh(enterprise)
    return enterprise


@router.get("/{enterprise_id}", response_model=EnterpriseRead, summary="Карточка предприятия")
async def get_enterprise(
    enterprise_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    result = await db.execute(select(Enterprise).where(Enterprise.id == enterprise_id))
    enterprise = result.scalar_one_or_none()
    if not enterprise:
        raise HTTPException(status_code=404, detail="Предприятие не найдено")
    return enterprise
```
### backend/app/api/v1/form_templates.py

```python
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.dependencies import get_current_user, require_role
from app.db.session import get_db
from app.models.user import User, UserRole
from app.schemas.medical_record import (
    FormTemplateCreate, FormTemplateUpdate, FormTemplateRead,
)
from app.services.form_template_service import (
    create_form_template, update_form_template, list_form_templates,
    get_template_for_role,
)

router = APIRouter()


@router.get(
    "/",
    response_model=list[FormTemplateRead],
    summary="Список шаблонов форм",
)
async def list_templates(
    doctor_role: str | None = None,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Возвращает список всех шаблонов форм."""
    return await list_form_templates(db, doctor_role)


@router.get(
    "/for-role/{doctor_role}",
    response_model=FormTemplateRead,
    summary="Шаблон для роли врача",
)
async def get_template(
    doctor_role: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Возвращает активный шаблон для указанной роли врача."""
    template = await get_template_for_role(db, doctor_role)
    if not template:
        raise HTTPException(status_code=404, detail=f"Шаблон для роли {doctor_role} не найден")
    return template


@router.post(
    "/",
    response_model=FormTemplateRead,
    status_code=status.HTTP_201_CREATED,
    summary="Создать шаблон формы",
)
async def create_template(
    data: FormTemplateCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role(
        UserRole.SYSTEM_ADMIN,
        UserRole.CMT_HEAD,
    )),
):
    """
    Создаёт новый шаблон формы.
    Доступно только администраторам.
    """
    try:
        template = await create_form_template(db, data.model_dump())
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))
    return template


@router.patch(
    "/{template_id}",
    response_model=FormTemplateRead,
    summary="Обновить шаблон формы",
)
async def update_template(
    template_id: int,
    data: FormTemplateUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role(
        UserRole.SYSTEM_ADMIN,
        UserRole.CMT_HEAD,
    )),
):
    """Обновляет шаблон формы."""
    try:
        template = await update_form_template(
            db, template_id, data.model_dump(exclude_unset=True)
        )
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))
    return template
```
### backend/app/api/v1/import_api.py

```python
from fastapi import APIRouter, Depends, HTTPException, UploadFile, File, Form, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.dependencies import get_current_user, require_role
from app.db.session import get_db
from app.models.user import User, UserRole
from app.schemas.import_api import ImportResponse, ColumnMappingItem
from app.services.import_service import import_employees_from_file

router = APIRouter()


@router.post(
    "/enterprises/{enterprise_id}/employees",
    response_model=ImportResponse,
    summary="Импорт работников из XLSX/CSV",
)
async def import_employees(
    enterprise_id: int,
    file: UploadFile = File(...),
    column_mapping: str = Form(
        ...,
        description="JSON-строка с маппингом: [{'file_column':'ФИО','system_field':'last_name'}, ...]",
    ),
    on_duplicate: str = Form(default="skip"),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role(
        UserRole.SYSTEM_ADMIN,
        UserRole.REGISTRAR,
        UserRole.CMT_HEAD,
    )),
):
    """
    Загружает XLSX/CSV с работниками предприятия.

    Требует явного маппинга колонок — администратор указывает,
    какая колонка файла за что отвечает.
    """
    import json
    try:
        mapping_data = json.loads(column_mapping)
        mapping = {item["file_column"]: item["system_field"] for item in mapping_data}
    except (json.JSONDecodeError, KeyError, TypeError) as e:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Некорректный формат column_mapping: {e}",
        )

    if not file.filename:
        raise HTTPException(status_code=400, detail="Файл не выбран")

    content = await file.read()

    try:
        report = await import_employees_from_file(
            db=db,
            enterprise_id=enterprise_id,
            file_content=content,
            filename=file.filename,
            column_mapping=mapping,
            on_duplicate=on_duplicate,
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))

    return ImportResponse(**report.to_dict())


@router.get(
    "/import/mappable-fields",
    summary="Список полей, доступных для маппинга",
)
async def get_mappable_fields(
    current_user: User = Depends(get_current_user),
):
    """Возвращает список полей, которые можно маппить из файла."""
    from app.services.import_service import MAPPABLE_FIELDS, REQUIRED_FIELDS
    return {
        "available_fields": MAPPABLE_FIELDS,
        "required_fields": REQUIRED_FIELDS,
    }
```
### backend/app/api/v1/kiosk.py

```python
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.kiosk_auth import get_kiosk_device
from app.db.session import get_db
from app.models.device import KioskDevice
from app.models.patient import Patient
from app.models.queue import ServicePoint, QueueTicket
from app.schemas.queue import KioskTicketResponse
from app.services.queue_service import issue_ticket
from app.models.queue import TicketPriority

router = APIRouter()


@router.post(
    "/tickets",
    response_model=KioskTicketResponse,
    summary="Выдать талон через киоск",
)
async def kiosk_issue_ticket(
    snils: str | None = None,
    phone: str | None = None,
    service_point_id: int | None = None,
    priority: TicketPriority = TicketPriority.NORMAL,
    db: AsyncSession = Depends(get_db),
    device: KioskDevice = Depends(get_kiosk_auth),
):
    """
    Киоск выдаёт талон по СНИЛС или телефону.
    Если service_point_id не указан — определяется автоматически (регистратура).
    """
    if not snils and not phone:
        raise HTTPException(status_code=400, detail="Укажите СНИЛС или телефон")

    # Ищем пациента
    query = select(Patient)
    if snils:
        query = query.where(Patient.snils == snils)
    else:
        query = query.where(Patient.phone == phone)

    result = await db.execute(query)
    patient = result.scalar_one_or_none()
    if not patient:
        raise HTTPException(status_code=404, detail="Пациент не найден")

    # Если точка не указана — берём регистратуру
    if not service_point_id:
        result = await db.execute(
            select(ServicePoint).where(
                ServicePoint.point_type == "registration",
                ServicePoint.is_active == True,
            ).limit(1)
        )
        point = result.scalar_one_or_none()
        if not point:
            raise HTTPException(status_code=404, detail="Регистратура не найдена")
        service_point_id = point.id

    # Считаем позицию в очереди
    from app.models.queue import TicketStatus
    result = await db.execute(
        select(QueueTicket).where(
            QueueTicket.service_point_id == service_point_id,
            QueueTicket.status == TicketStatus.WAITING,
        )
    )
    waiting = result.scalars().all()
    position = len(waiting) + 1

    # Выдаём талон
    ticket = await issue_ticket(
        db=db,
        patient_id=patient.id,
        service_point_id=service_point_id,
        priority=priority,
    )

    # Получаем данные точки для ответа
    result = await db.execute(
        select(ServicePoint).where(ServicePoint.id == service_point_id)
    )
    point = result.scalar_one_or_none()

    return KioskTicketResponse(
        ticket_id=ticket.id,
        ticket_number=ticket.ticket_number,
        cabinet=point.cabinet_number,
        floor=point.floor,
        position_in_queue=position,
        qr_token=ticket.qr_token,
        estimated_wait_minutes=position * (point.avg_service_time_minutes or 10),
    )


@router.get(
    "/ticket/{qr_token}",
    summary="Получить информацию о талоне по QR",
)
async def get_ticket_by_qr(
    qr_token: str,
    db: AsyncSession = Depends(get_db),
    device: KioskDevice = Depends(get_kiosk_auth),
):
    """Киоск может проверить статус талона по QR-коду."""
    result = await db.execute(
        select(QueueTicket).where(QueueTicket.qr_token == qr_token)
    )
    ticket = result.scalar_one_or_none()
    if not ticket:
        raise HTTPException(status_code=404, detail="Талон не найден")

    return {
        "ticket_number": ticket.ticket_number,
        "status": ticket.status.value,
        "cabinet": ticket.service_point.cabinet_number if ticket.service_point else None,
        "floor": ticket.service_point.floor if ticket.service_point else None,
        "issued_at": ticket.issued_at.isoformat(),
    }
```
### backend/app/api/v1/medical_records.py

```python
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
```
### backend/app/api/v1/mock_ecp.py

```python
import random
from fastapi import APIRouter
from pydantic import BaseModel

router = APIRouter(prefix="/mock-ecp", tags=["Mock ЕЦП (для тестов)"])


class MockEcpRequest(BaseModel):
    document_type: str
    case_id: int
    patient_id: int
    fitness_category: str


@router.post("/receive")
async def mock_ecp_receive(data: MockEcpRequest):
    """
    Имитирует поведение региональной системы ЕЦП.
    С вероятностью 80% принимает документ, с 20% возвращает ошибку валидации.
    """
    # Имитация задержки сети
    import asyncio
    await asyncio.sleep(0.5)

    if random.random() < 0.8:
        return {
            "status": "accepted",
            "ecp_document_id": f"ECP-{random.randint(10000, 99999)}",
            "message": "Документ успешно зарегистрирован"
        }
    else:
        return {
            "status": "rejected",
            "error": "VALIDATION_ERROR",
            "message": "Ошибка валидации: Отсутствует обязательное поле 'snils' в данных пациента"
        }
```
### backend/app/api/v1/patients.py

```python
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
```
### backend/app/api/v1/pmo.py

```python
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
```
### backend/app/api/v1/queue.py

```python
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.dependencies import get_current_user, require_role
from app.db.session import get_db
from app.models.queue import ServicePoint, QueueTicket
from app.models.user import User, UserRole
from app.schemas.queue import (
    ServicePointCreate, ServicePointRead,
    TicketIssueRequest, QueueTicketRead,
    QueueStateResponse, KioskTicketResponse,
)
from app.services.queue_service import (
    issue_ticket, call_next_ticket, start_service,
    complete_service, get_queue_state,
)

router = APIRouter()


# === Точки обслуживания ===

@router.get(
    "/service-points",
    response_model=list[ServicePointRead],
    summary="Список точек обслуживания",
)
async def list_service_points(
    point_type: str | None = None,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    query = select(ServicePoint).where(ServicePoint.is_active == True)
    if point_type:
        query = query.where(ServicePoint.point_type == point_type)
    result = await db.execute(query.order_by(ServicePoint.name))
    return result.scalars().all()


@router.post(
    "/service-points",
    response_model=ServicePointRead,
    status_code=status.HTTP_201_CREATED,
    summary="Создать точку обслуживания",
)
async def create_service_point(
    data: ServicePointCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role(
        UserRole.SYSTEM_ADMIN,
        UserRole.CMT_HEAD,
    )),
):
    point = ServicePoint(**data.model_dump())
    db.add(point)
    await db.commit()
    await db.refresh(point)
    return point


# === Управление талонами ===

@router.post(
    "/tickets",
    response_model=QueueTicketRead,
    status_code=status.HTTP_201_CREATED,
    summary="Выдать талон",
)
async def create_ticket(
    data: TicketIssueRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role(
        UserRole.SYSTEM_ADMIN,
        UserRole.REGISTRAR,
        UserRole.QUEUE_OPERATOR,
    )),
):
    try:
        ticket = await issue_ticket(
            db=db,
            patient_id=data.patient_id,
            service_point_id=data.service_point_id,
            priority=data.priority,
            route_step_id=data.route_step_id,
            metadata=data.metadata,
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    return ticket


@router.post(
    "/tickets/call-next/{service_point_id}",
    response_model=QueueTicketRead,
    summary="Вызвать следующего пациента",
)
async def call_next(
    service_point_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """
    Вызывает следующего пациента из очереди точки обслуживания.
    Используется врачом/оператором на рабочем месте.
    """
    ticket = await call_next_ticket(
        db=db,
        service_point_id=service_point_id,
        user_id=current_user.id,
    )
    if not ticket:
        raise HTTPException(status_code=404, detail="Очередь пуста")
    return ticket


@router.post(
    "/tickets/{ticket_id}/start",
    response_model=QueueTicketRead,
    summary="Начать обслуживание",
)
async def start_ticket_service(
    ticket_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    try:
        ticket = await start_service(db, ticket_id, current_user.id)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    return ticket


@router.post(
    "/tickets/{ticket_id}/complete",
    response_model=QueueTicketRead,
    summary="Завершить обслуживание",
)
async def complete_ticket_service(
    ticket_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    try:
        ticket = await complete_service(db, ticket_id)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    return ticket


# === Состояние очереди (для табло) ===

@router.get(
    "/queue/state",
    response_model=QueueStateResponse,
    summary="Состояние очереди (для табло)",
)
async def queue_state(
    service_point_id: int | None = None,
    db: AsyncSession = Depends(get_db),
    # Публичный эндпоинт — табло в холле не авторизуется
):
    return await get_queue_state(db, service_point_id)
```
### backend/app/api/v1/registrar.py

```python
from fastapi import APIRouter, Depends, HTTPException
from datetime import date, datetime
from sqlalchemy import select, func, and_, or_
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.dependencies import get_current_user, require_role
from app.db.session import get_db
from app.models.user import User, UserRole
from app.models.pmo import PmoCase, PmoCaseStatus, PmoRouteStep, RouteStepStatus
from app.models.employee import Employee
from app.models.patient import Patient
from app.models.queue import QueueTicket, TicketStatus
from app.services.routing_service import calculate_route_progress

router = APIRouter()


@router.get(
    "/today-cases",
    summary="Случаи ПМО на сегодня",
)
async def get_today_cases(
    status_filter: str | None = None,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role(
        UserRole.REGISTRAR,
        UserRole.SYSTEM_ADMIN,
        UserRole.CMT_HEAD,
    )),
):
    """
    Возвращает все случаи ПМО на сегодня с прогрессом и цветовой индикацией.
    """
    today = date.today()

    query = (
        select(PmoCase)
        .options(
            selectinload(PmoCase.employee).selectinload(Employee.patient),
            selectinload(PmoCase.route_steps),
        )
        .where(func.date(PmoCase.planned_date) == today)
    )

    if status_filter:
        query = query.where(PmoCase.status == PmoCaseStatus(status_filter))

    result = await db.execute(query.order_by(PmoCase.planned_date))
    cases = result.scalars().all()

    cases_data = []
    for case in cases:
        # Рассчитываем прогресс
        progress = await calculate_route_progress(db, case.id)

        # Определяем статус
        if case.status == PmoCaseStatus.COMPLETED:
            status_color = "🟢"
            status_text = "Завершён"
        elif case.status == PmoCaseStatus.CANCELLED:
            status_color = "⚫"
            status_text = "Отменён"
        elif progress["status_color"] == "🔴":
            status_color = "🔴"
            status_text = "Проблема"
        elif progress["status_color"] == "🟡":
            status_color = "🟡"
            status_text = "Задержка"
        else:
            status_color = "🟢"
            status_text = "Штатно"

        cases_data.append({
            "id": case.id,
            "patient_id": case.employee.patient.id,
            "patient_name": case.employee.patient.full_name,
            "enterprise_name": case.employee.enterprise.name if case.employee.enterprise else None,
            "position": case.employee.position,
            "planned_date": case.planned_date.isoformat() if case.planned_date else None,
            "status": case.status.value,
            "status_color": status_color,
            "status_text": status_text,
            "progress": progress,
            "started_at": case.started_at.isoformat() if case.started_at else None,
            "completed_at": case.completed_at.isoformat() if case.completed_at else None,
        })

    return cases_data


@router.get(
    "/cases/{case_id}/route",
    summary="Маршрут пациента",
)
async def get_case_route(
    case_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role(
        UserRole.REGISTRAR,
        UserRole.SYSTEM_ADMIN,
    )),
):
    """
    Возвращает детальный маршрут пациента с шагами.
    """
    result = await db.execute(
        select(PmoCase)
        .options(
            selectinload(PmoCase.employee).selectinload(Employee.patient),
            selectinload(PmoCase.route_steps),
        )
        .where(PmoCase.id == case_id)
    )
    case = result.scalar_one_or_none()

    if not case:
        raise HTTPException(status_code=404, detail="Случай не найден")

    steps_data = []
    for step in case.route_steps:
        steps_data.append({
            "id": step.id,
            "step_order": step.step_order,
            "step_type": step.step_type,
            "specialist_role": step.specialist_role,
            "cabinet": step.cabinet,
            "status": step.status.value,
            "started_at": step.started_at.isoformat() if step.started_at else None,
            "completed_at": step.completed_at.isoformat() if step.completed_at else None,
        })

    return {
        "case_id": case.id,
        "patient_name": case.employee.patient.full_name,
        "steps": steps_data,
    }


@router.post(
    "/cases/{case_id}/start",
    summary="Начать ПМО",
)
async def start_case(
    case_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role(UserRole.REGISTRAR)),
):
    """
    Регистрирует приход пациента и начинает ПМО.
    """
    result = await db.execute(
        select(PmoCase).where(PmoCase.id == case_id)
    )
    case = result.scalar_one_or_none()

    if not case:
        raise HTTPException(status_code=404, detail="Случай не найден")

    if case.status != PmoCaseStatus.PLANNED:
        raise HTTPException(status_code=400, detail="ПМО уже начато или завершено")

    case.status = PmoCaseStatus.IN_PROGRESS
    case.started_at = datetime.now()
    await db.commit()

    return {"message": "ПМО начато", "case_id": case.id}
```
### backend/app/api/v1/research.py

```python
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.dependencies import get_current_user, require_role
from app.db.session import get_db
from app.models.user import User, UserRole
from app.schemas.research import (
    LabTestOrderCreate, LabTestOrderRead,
    FunctionalResearchResultCreate, FunctionalResearchResultRead,
)
from app.services.research_service import (
    create_lab_test_order, process_lis_results,
    get_patient_lab_results, create_functional_research_result,
)

router = APIRouter()


@router.post(
    "/lab/orders",
    response_model=LabTestOrderRead,
    status_code=status.HTTP_201_CREATED,
    summary="Создать заказ на лабораторное исследование",
)
async def create_order(
    data: LabTestOrderCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role(
        UserRole.DOCTOR,
        UserRole.OCCUPATIONAL_DOCTOR,
        UserRole.NURSE,
    )),
):
    """Создаёт заказ на лабораторное исследование."""
    try:
        order = await create_lab_test_order(
            db=db,
            patient_id=data.patient_id,
            research_code=data.research_code,
            ordered_by_user_id=current_user.id,
            route_step_id=data.route_step_id,
            metadata=data.metadata,
        )
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))

    return {
        "id": order.id,
        "research_code": order.research_code,
        "status": order.status.value,
        "ordered_at": order.ordered_at.isoformat(),
        "completed_at": None,
        "barcode": order.barcode,
        "results": [],
    }


@router.post(
    "/lab/process-results",
    summary="Обработать результаты из ЛИС",
)
async def process_results(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role(
        UserRole.SYSTEM_ADMIN,
        UserRole.LAB_SPECIALIST,
    )),
):
    """
    Получает новые результаты из ЛИС и сохраняет их в БД.
    Может вызываться вручную или по расписанию (Celery).
    """
    processed_count = await process_lis_results(db)
    return {"processed_count": processed_count}


@router.get(
    "/lab/patient/{patient_id}/results",
    response_model=list[LabTestOrderRead],
    summary="Результаты лабораторных исследований пациента",
)
async def get_lab_results(
    patient_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Возвращает все лабораторные результаты пациента."""
    return await get_patient_lab_results(db, patient_id)


@router.post(
    "/functional/results",
    response_model=FunctionalResearchResultRead,
    status_code=status.HTTP_201_CREATED,
    summary="Создать результат функционального исследования",
)
async def create_functional_result(
    data: FunctionalResearchResultCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role(
        UserRole.FD_SPECIALIST,
        UserRole.DOCTOR,
    )),
):
    """Создаёт результат функционального исследования (ЭКГ, спирометрия и т.д.)."""
    try:
        result = await create_functional_research_result(
            db=db,
            patient_id=data.patient_id,
            research_code=data.research_code,
            performed_by_user_id=current_user.id,
            structured_data=data.structured_data,
            conclusion=data.conclusion,
            route_step_id=data.route_step_id,
        )
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))

    return result
```
### backend/app/api/v1/risk_assessment.py

```python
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
```
### backend/app/api/v1/routing.py

```python
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.dependencies import get_current_user, require_role
from app.db.session import get_db
from app.models.reference import ResearchType, DoctorRole
from app.models.user import User, UserRole
from app.schemas.routing import (
    ResearchTypeCreate, ResearchTypeRead,
    DoctorRoleCreate, DoctorRoleRead,
    NextStepRecommendation, RouteProgress,
)
from app.services.routing_service import (
    recommend_next_step, calculate_route_progress,
)

router = APIRouter()


# === Справочники ===

@router.get(
    "/research-types",
    response_model=list[ResearchTypeRead],
    summary="Список типов исследований",
)
async def list_research_types(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    result = await db.execute(
        select(ResearchType).where(ResearchType.is_active == True)
    )
    return result.scalars().all()


@router.post(
    "/research-types",
    response_model=ResearchTypeRead,
    summary="Создать тип исследования",
)
async def create_research_type(
    data: ResearchTypeCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role(
        UserRole.SYSTEM_ADMIN,
        UserRole.CMT_HEAD,
    )),
):
    research = ResearchType(**data.model_dump())
    db.add(research)
    await db.commit()
    await db.refresh(research)
    return research


@router.get(
    "/doctor-roles",
    response_model=list[DoctorRoleRead],
    summary="Список ролей врачей",
)
async def list_doctor_roles(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    result = await db.execute(
        select(DoctorRole).where(DoctorRole.is_active == True)
    )
    return result.scalars().all()


@router.post(
    "/doctor-roles",
    response_model=DoctorRoleRead,
    summary="Создать роль врача",
)
async def create_doctor_role(
    data: DoctorRoleCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role(
        UserRole.SYSTEM_ADMIN,
        UserRole.CMT_HEAD,
    )),
):
    doctor = DoctorRole(**data.model_dump())
    db.add(doctor)
    await db.commit()
    await db.refresh(doctor)
    return doctor


# === Маршрутизация ===

@router.get(
    "/cases/{case_id}/next-step",
    response_model=NextStepRecommendation,
    summary="Рекомендация следующего шага маршрута",
)
async def get_next_step(
    case_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """
    Возвращает рекомендацию: куда направить пациента дальше.
    Учитывает загрузку кабинетов, приоритеты, зависимости.
    """
    recommendation = await recommend_next_step(db, case_id)
    if not recommendation:
        raise HTTPException(status_code=404, detail="Нет доступных шагов")
    return recommendation


@router.get(
    "/cases/{case_id}/progress",
    response_model=RouteProgress,
    summary="Прогресс маршрута пациента",
)
async def get_route_progress(
    case_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """
    Возвращает прогресс прохождения маршрута с цветовой индикацией.
    """
    return await calculate_route_progress(db, case_id)
```
### backend/app/api/v1/users.py

```python
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.dependencies import get_current_user, require_role
from app.core.security import hash_password
from app.db.session import get_db
from app.models.user import User, UserRole
from app.schemas.user import UserCreate, UserRead, UserUpdate

router = APIRouter()


@router.get(
    "/",
    response_model=list[UserRead],
    summary="Список пользователей",
)
async def list_users(
    skip: int = 0,
    limit: int = 50,
    role: UserRole | None = None,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role(
        UserRole.SYSTEM_ADMIN,
        UserRole.CHIEF_DOCTOR,
        UserRole.CMT_HEAD,
    )),
):
    """Доступно только администраторам и руководителям."""
    query = select(User).offset(skip).limit(limit)
    if role:
        query = query.where(User.role == role)

    result = await db.execute(query.order_by(User.login))
    return result.scalars().all()


@router.post(
    "/",
    response_model=UserRead,
    status_code=status.HTTP_201_CREATED,
    summary="Создать пользователя",
)
async def create_user(
    data: UserCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role(UserRole.SYSTEM_ADMIN)),
):
    """Создание пользователя — только для системного администратора."""
    # Проверка уникальности логина
    existing = await db.execute(select(User).where(User.login == data.login))
    if existing.scalar_one_or_none():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Пользователь с таким логином уже существует",
        )

    # Проверка уникальности email
    if data.email:
        existing_email = await db.execute(select(User).where(User.email == data.email))
        if existing_email.scalar_one_or_none():
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Пользователь с таким email уже существует",
            )

    user = User(
        login=data.login,
        email=data.email,
        display_name=data.display_name,
        hashed_password=hash_password(data.password),
        role=data.role,
        is_active=data.is_active,
        employee_position=data.employee_position,
        employee_department=data.employee_department,
    )
    db.add(user)
    await db.commit()
    await db.refresh(user)
    return user


@router.get(
    "/{user_id}",
    response_model=UserRead,
    summary="Получить пользователя",
)
async def get_user(
    user_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role(
        UserRole.SYSTEM_ADMIN,
        UserRole.CHIEF_DOCTOR,
        UserRole.CMT_HEAD,
    )),
):
    result = await db.execute(select(User).where(User.id == user_id))
    user = result.scalar_one_or_none()
    if not user:
        raise HTTPException(status_code=404, detail="Пользователь не найден")
    return user


@router.patch(
    "/{user_id}",
    response_model=UserRead,
    summary="Обновить пользователя",
)
async def update_user(
    user_id: int,
    data: UserUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role(UserRole.SYSTEM_ADMIN)),
):
    result = await db.execute(select(User).where(User.id == user_id))
    user = result.scalar_one_or_none()
    if not user:
        raise HTTPException(status_code=404, detail="Пользователь не найден")

    update_data = data.model_dump(exclude_unset=True)
    if "password" in update_data and update_data["password"] is not None:
        user.hashed_password = hash_password(update_data.pop("password"))

    for field, value in update_data.items():
        setattr(user, field, value)

    await db.commit()
    await db.refresh(user)
    return user
```
### backend/app/api/v1/__init__.py

```python
from fastapi import APIRouter
from app.api.v1 import (
    auth, users, enterprises, patients, employees,
    import_api, pmo, queue, kiosk, routing,
    medical_records, form_templates, research,
    conclusions, mock_ecp, bi, risk_assessment,
    board, registrar, doctor,
)

router = APIRouter()
router.include_router(auth.router, prefix="/auth", tags=["Авторизация"])
router.include_router(users.router, prefix="/users", tags=["Пользователи"])
router.include_router(enterprises.router, prefix="/enterprises", tags=["Предприятия"])
router.include_router(patients.router, prefix="/patients", tags=["Пациенты"])
router.include_router(employees.router, prefix="/employees", tags=["Работники"])
router.include_router(import_api.router, prefix="/import", tags=["Импорт"])
router.include_router(pmo.router, prefix="/pmo", tags=["ПМО"])
router.include_router(queue.router, prefix="/queue", tags=["Электронная очередь"])
router.include_router(kiosk.router, prefix="/kiosk", tags=["Киоск"])
router.include_router(routing.router, prefix="/routing", tags=["Маршрутизация"])
router.include_router(medical_records.router, prefix="/medical-records", tags=["Медицинская карта"])
router.include_router(form_templates.router, prefix="/form-templates", tags=["Шаблоны форм"])
router.include_router(research.router, prefix="/research", tags=["Исследования"])
router.include_router(conclusions.router, prefix="/conclusions", tags=["Заключения ПМО и ЕЦП"])
router.include_router(mock_ecp.router)
router.include_router(bi.router, prefix="/bi", tags=["BI-аналитика"])
router.include_router(risk_assessment.router, prefix="/risk", tags=["Оценка риска"])
router.include_router(board.router, prefix="/board", tags=["Табло вызова"])
router.include_router(registrar.router, prefix="/registrar", tags=["Рабочее место регистратора"])
router.include_router(doctor.router, prefix="/doctor", tags=["Рабочее место врача"])
```
### backend/app/api/ws/board.py

```python
from fastapi import APIRouter, WebSocket, WebSocketDisconnect
from app.core.websocket_manager import manager

router = APIRouter()


@router.websocket("/ws/board")
async def board_websocket(websocket: WebSocket):
    """
    WebSocket для табло вызова.
    Табло подключается и получает обновления в реальном времени:
    - ticket_called: вызван новый пациент
    - service_started: начато обслуживание
    - service_completed: завершено обслуживание
    - queue_update: обновлено состояние очереди
    """
    await manager.connect(websocket, channel="board", connection_type="board")
    
    # Отправляем начальное состояние
    from app.db.session import AsyncSessionLocal
    from app.services.queue_service import get_queue_state
    
    async with AsyncSessionLocal() as db:
        state = await get_queue_state(db)
        await websocket.send_json({
            "type": "initial_state",
            "data": state,
        })
    
    try:
        while True:
            # Держим соединение открытым
            # Клиент может отправлять ping для проверки связи
            data = await websocket.receive_text()
            if data == "ping":
                await websocket.send_json({"type": "pong"})
    except WebSocketDisconnect:
        manager.disconnect(websocket, channel="board", connection_type="board")
```
### backend/app/api/ws/__init__.py

```python

```
### backend/app/core/config.py

```python
from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    PROJECT_NAME: str = "МилаТех МИС"
    VERSION: str = "0.1.0"
    API_V1_PREFIX: str = "/api/v1"

    DATABASE_URL: str
    REDIS_URL: str
    SECRET_KEY: str

    # Производительность (п. 29 ТЗ)
    SLOW_QUERY_THRESHOLD_MS: int = 2000

    class Config:
        env_file = ".env"
        case_sensitive = True


settings = Settings()
```
### backend/app/core/dependencies.py

```python
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import decode_access_token
from app.db.session import get_db
from app.models.user import User, UserRole

# Bearer-схема для Swagger
bearer_scheme = HTTPBearer()


async def get_current_user(
    credentials: HTTPAuthorizationCredentials = Depends(bearer_scheme),
    db: AsyncSession = Depends(get_db),
) -> User:
    """
    Извлекает пользователя из JWT-токена.
    Используется как зависимость в защищённых эндпоинтах.
    """
    token = credentials.credentials
    payload = decode_access_token(token)

    if payload is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Недействительный или просроченный токен",
            headers={"WWW-Authenticate": "Bearer"},
        )

    login: str = payload.get("sub")
    if login is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Некорректный payload токена",
        )

    result = await db.execute(select(User).where(User.login == login))
    user = result.scalar_one_or_none()

    if user is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Пользователь не найден",
        )

    if not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Учётная запись заблокирована",
        )

    return user


def require_role(*allowed_roles: UserRole):
    """
    Декоратор-зависимость для проверки роли пользователя.

    Пример использования:
        @router.get("/admin-only")
        async def admin_only(user: User = Depends(require_role(UserRole.SYSTEM_ADMIN))):
            ...
    """
    async def role_checker(current_user: User = Depends(get_current_user)) -> User:
        if current_user.role not in allowed_roles:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Доступ запрещён. Требуются роли: {[r.value for r in allowed_roles]}",
            )
        return current_user

    return role_checker
```
### backend/app/core/kiosk_auth.py

```python
from fastapi import Depends, HTTPException, status, Header
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.session import get_db
from app.models.device import KioskDevice


async def get_kiosk_device(
    x_kiosk_api_key: str = Header(..., alias="X-Kiosk-API-Key"),
    db: AsyncSession = Depends(get_db),
) -> KioskDevice:
    """Аутентификация киоска по API-ключу в заголовке."""
    result = await db.execute(
        select(KioskDevice).where(KioskDevice.api_key == x_kiosk_api_key)
    )
    device = result.scalar_one_or_none()

    if not device or not device.is_active:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Недействительный API-ключ киоска",
        )

    # Обновляем last_seen
    from datetime import datetime, timezone
    device.last_seen_at = datetime.now(timezone.utc)
    await db.commit()

    return device
```
### backend/app/core/security.py

```python
from datetime import datetime, timedelta, timezone
from typing import Optional

from jose import JWTError, jwt
from passlib.context import CryptContext

from app.core.config import settings

# Хеширование паролей (bcrypt)
pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")

# Алгоритм JWT
ALGORITHM = "HS256"
ACCESS_TOKEN_EXPIRE_MINUTES = 480  # 8 часов — рабочая смена


def hash_password(password: str) -> str:
    return pwd_context.hash(password)


def verify_password(plain_password: str, hashed_password: str) -> bool:
    return pwd_context.verify(plain_password, hashed_password)


def create_access_token(
    data: dict,
    expires_delta: Optional[timedelta] = None,
) -> str:
    """Создаёт JWT-токен с payload."""
    to_encode = data.copy()
    expire = datetime.now(timezone.utc) + (
        expires_delta or timedelta(minutes=ACCESS_TOKEN_EXPIRE_MINUTES)
    )
    to_encode.update({"exp": expire})
    return jwt.encode(to_encode, settings.SECRET_KEY, algorithm=ALGORITHM)


def decode_access_token(token: str) -> Optional[dict]:
    """Декодирует JWT. Возвращает payload или None при ошибке."""
    try:
        payload = jwt.decode(token, settings.SECRET_KEY, algorithms=[ALGORITHM])
        return payload
    except JWTError:
        return None
```
### backend/app/core/websocket_manager.py

```python
"""
Менеджер WebSocket-подключений для табло и рабочих мест.
"""
import json
from typing import Dict, List, Set
from fastapi import WebSocket
from datetime import datetime, timezone


class ConnectionManager:
    def __init__(self):
        # channel -> список подключений
        self.active_connections: Dict[str, List[WebSocket]] = {}
        # Подключения по типу: "board", "doctor", "registrar"
        self.connections_by_type: Dict[str, Set[WebSocket]] = {
            "board": set(),
            "doctor": set(),
            "registrar": set(),
        }

    async def connect(self, websocket: WebSocket, channel: str, connection_type: str = "board"):
        """Подключает клиента к каналу."""
        await websocket.accept()
        
        if channel not in self.active_connections:
            self.active_connections[channel] = []
        self.active_connections[channel].append(websocket)
        
        if connection_type in self.connections_by_type:
            self.connections_by_type[connection_type].add(websocket)

    def disconnect(self, websocket: WebSocket, channel: str, connection_type: str = "board"):
        """Отключает клиента."""
        if channel in self.active_connections:
            self.active_connections[channel] = [
                c for c in self.active_connections[channel] if c != websocket
            ]
        
        if connection_type in self.connections_by_type:
            self.connections_by_type[connection_type].discard(websocket)

    async def broadcast(self, channel: str, message: dict):
        """Рассылает сообщение всем подключённым в канале."""
        if channel not in self.active_connections:
            return
        
        disconnected = []
        for connection in self.active_connections[channel]:
            try:
                await connection.send_json(message)
            except Exception:
                disconnected.append(connection)
        
        # Удаляем отключённые соединения
        for conn in disconnected:
            self.disconnect(conn, channel)

    async def broadcast_to_type(self, connection_type: str, message: dict):
        """Рассылает сообщение всем подключённым указанного типа."""
        if connection_type not in self.connections_by_type:
            return
        
        disconnected = []
        for connection in self.connections_by_type[connection_type]:
            try:
                await connection.send_json(message)
            except Exception:
                disconnected.append(connection)
        
        for conn in disconnected:
            for channel, connections in self.active_connections.items():
                if conn in connections:
                    self.disconnect(conn, channel, connection_type)


manager = ConnectionManager()
```
### backend/app/db/seed.py

```python
"""
Создание начальных данных при первом запуске системы.
Вызывается из main.py при старте приложения.
"""
import asyncio
from sqlalchemy import select

from app.core.security import hash_password
from app.db.session import AsyncSessionLocal
from app.models.user import User, UserRole


async def seed_initial_admin():
    """Создаёт системного администратора, если его нет."""
    async with AsyncSessionLocal() as session:
        result = await session.execute(
            select(User).where(User.role == UserRole.SYSTEM_ADMIN)
        )
        if result.scalar_one_or_none():
            print("✅ Системный администратор уже существует")
            return

        admin = User(
            login="admin",
            email="admin@milatech.local",
            display_name="Системный администратор",
            hashed_password=hash_password("admin123"),  # ⚠️ Сменить после первого входа!
            role=UserRole.SYSTEM_ADMIN,
            is_active=True,
        )
        session.add(admin)
        await session.commit()
        print("🔑 Создан системный администратор: login=admin, password=admin123")


async def seed_demo_users():
    """Создаёт демо-пользователей для тестирования всех ролей."""
    async with AsyncSessionLocal() as session:
        demo_users = [
            {
                "login": "registrar",
                "display_name": "Иванова Мария (регистратура)",
                "role": UserRole.REGISTRAR,
                "password": "registrar123",
            },
            {
                "login": "doctor",
                "display_name": "Петров А.В. (терапевт)",
                "role": UserRole.DOCTOR,
                "password": "doctor123",
                "employee_position": "Врач-терапевт",
                "employee_department": "Терапевтическое отделение",
            },
            {
                "login": "profpath",
                "display_name": "Сидорова Е.Н. (профпатолог)",
                "role": UserRole.OCCUPATIONAL_DOCTOR,
                "password": "profpath123",
                "employee_position": "Врач-профпатолог",
                "employee_department": "Центр медицины труда",
            },
            {
                "login": "lab",
                "display_name": "Козлов Д.С. (лаборант)",
                "role": UserRole.LAB_SPECIALIST,
                "password": "lab123",
            },
            {
                "login": "chief",
                "display_name": "Главный врач",
                "role": UserRole.CHIEF_DOCTOR,
                "password": "chief123",
            },
        ]

        for user_data in demo_users:
            result = await session.execute(
                select(User).where(User.login == user_data["login"])
            )
            if result.scalar_one_or_none():
                continue

            user = User(
                login=user_data["login"],
                display_name=user_data["display_name"],
                hashed_password=hash_password(user_data["password"]),
                role=user_data["role"],
                is_active=True,
                employee_position=user_data.get("employee_position"),
                employee_department=user_data.get("employee_department"),
            )
            session.add(user)

        await session.commit()
        print(f"✅ Создано {len(demo_users)} демо-пользователей")
        
async def seed_pmo_demo_data():
    """Создаёт демо-предприятие, программу ПМО и работников."""
    from app.models.enterprise import Enterprise
    from app.models.pmo import PmoProgram, PmoProgramRule
    from app.models.reference import Profession, HarmfulFactor

    async with AsyncSessionLocal() as session:
        # 1. Создаём вредные факторы (пример из Приказа 29н)
        factors_data = [
            ("1.1", "Шум"),
            ("1.2", "Вибрация"),
            ("2.1", "Пыль"),
            ("3.1", "Химические вещества"),
        ]
        for code, name in factors_data:
            existing = await session.execute(
                select(HarmfulFactor).where(HarmfulFactor.code == code)
            )
            if not existing.scalar_one_or_none():
                session.add(HarmfulFactor(code=code, name=name))

        # 2. Создаём профессии
        professions_data = [
            ("P001", "Электрогазосварщик"),
            ("P002", "Оператор станков с ЧПУ"),
            ("P003", "Инженер-конструктор"),
        ]
        for code, name in professions_data:
            existing = await session.execute(
                select(Profession).where(Profession.code == code)
            )
            if not existing.scalar_one_or_none():
                session.add(Profession(code=code, name=name))

        await session.commit()

        # 3. Создаём демо-предприятие
        result = await session.execute(select(Enterprise).where(Enterprise.inn == "7701234567"))
        enterprise = result.scalar_one_or_none()
        if not enterprise:
            enterprise = Enterprise(
                name='ООО "Демо Предприятие"',
                short_name="Демо",
                inn="7701234567",
                kpp="770101001",
                legal_address="г. Москва, ул. Примерная, д. 1",
                employees_count=100,
            )
            session.add(enterprise)
            await session.commit()
            await session.refresh(enterprise)

        # 4. Создаём программу ПМО на 2026 год
        result = await session.execute(
            select(PmoProgram).where(
                PmoProgram.enterprise_id == enterprise.id,
                PmoProgram.year == 2026,
            )
        )
        program = result.scalar_one_or_none()
        if not program:
            program = PmoProgram(
                enterprise_id=enterprise.id,
                name="ПМО 2026 — основное производство",
                year=2026,
                is_active=True,
            )
            session.add(program)
            await session.commit()
            await session.refresh(program)

            # 5. Добавляем правило для электрогазосварщика
            prof_result = await session.execute(
                select(Profession).where(Profession.code == "P001")
            )
            profession = prof_result.scalar_one_or_none()
            if profession:
                rule = PmoProgramRule(
                    program_id=program.id,
                    profession_id=profession.id,
                    doctors_required=["doctor", "neurologist", "ophthalmologist",
                                      "otolaryngologist", "occupational_doctor"],
                    researches_required=["blood_general", "blood_biochemistry",
                                         "urine_general", "ekg", "spirometry"],
                )
                session.add(rule)
                await session.commit()

        print("✅ Демо-данные ПМО созданы")

async def seed_service_points():
    """Создаёт демо-точки обслуживания."""
    from app.models.queue import ServicePoint, ServicePointType

    async with AsyncSessionLocal() as session:
        points_data = [
            {"name": "Регистратура", "cabinet_number": "101", "point_type": ServicePointType.REGISTRATION, "specialist_role": "registration", "floor": "1"},
            {"name": "Терапевт", "cabinet_number": "201", "point_type": ServicePointType.DOCTOR_CABINET, "specialist_role": "doctor", "floor": "2"},
            {"name": "Невролог", "cabinet_number": "202", "point_type": ServicePointType.DOCTOR_CABINET, "specialist_role": "neurologist", "floor": "2"},
            {"name": "Офтальмолог", "cabinet_number": "203", "point_type": ServicePointType.DOCTOR_CABINET, "specialist_role": "ophthalmologist", "floor": "2"},
            {"name": "ЛОР", "cabinet_number": "204", "point_type": ServicePointType.DOCTOR_CABINET, "specialist_role": "otolaryngologist", "floor": "2"},
            {"name": "Профпатолог", "cabinet_number": "205", "point_type": ServicePointType.DOCTOR_CABINET, "specialist_role": "occupational_doctor", "floor": "2"},
            {"name": "Забор крови", "cabinet_number": "105", "point_type": ServicePointType.LAB, "specialist_role": "blood_general", "floor": "1"},
            {"name": "ЭКГ", "cabinet_number": "110", "point_type": ServicePointType.FD, "specialist_role": "ekg", "floor": "1"},
            {"name": "Спирометрия", "cabinet_number": "111", "point_type": ServicePointType.FD, "specialist_role": "spirometry", "floor": "1"},
        ]

        for data in points_data:
            existing = await session.execute(
                select(ServicePoint).where(ServicePoint.name == data["name"])
            )
            if not existing.scalar_one_or_none():
                session.add(ServicePoint(**data))

        await session.commit()
        print(f"✅ Создано {len(points_data)} точек обслуживания")


async def seed_kiosk_device():
    """Создаёт демо-киоск."""
    from app.models.device import KioskDevice

    async with AsyncSessionLocal() as session:
        existing = await session.execute(select(KioskDevice).limit(1))
        if existing.scalar_one_or_none():
            return

        kiosk = KioskDevice(
            name="Киоск в холле (главный вход)",
            location="Холл, 1 этаж, главный вход",
            api_key=KioskDevice.generate_api_key(),
            is_active=True,
        )
        session.add(kiosk)
        await session.commit()
        await session.refresh(kiosk)
        print(f"🖥 Создан киоск. API-ключ: {kiosk.api_key}")

async def seed_research_and_doctor_types():
    """Создаёт справочники типов исследований и ролей врачей."""
    from app.models.reference import ResearchType, DoctorRole

    async with AsyncSessionLocal() as session:
        # Типы исследований
        research_data = [
            {
                "code": "blood_general",
                "name": "Общий анализ крови",
                "category": "lab",
                "order_priority": 1,
                "avg_duration_minutes": 5,
                "requires_fasting": True,
                "dependencies": [],
                "service_point_role": "blood_general",
            },
            {
                "code": "blood_biochemistry",
                "name": "Биохимия крови",
                "category": "lab",
                "order_priority": 1,
                "avg_duration_minutes": 5,
                "requires_fasting": True,
                "dependencies": [],
                "service_point_role": "blood_biochemistry",
            },
            {
                "code": "urine_general",
                "name": "Общий анализ мочи",
                "category": "lab",
                "order_priority": 2,
                "avg_duration_minutes": 5,
                "requires_fasting": False,
                "dependencies": [],
                "service_point_role": "urine_general",
            },
            {
                "code": "ekg",
                "name": "ЭКГ",
                "category": "fd",
                "order_priority": 50,
                "avg_duration_minutes": 10,
                "requires_fasting": False,
                "dependencies": ["blood_general", "blood_biochemistry"],
                "service_point_role": "ekg",
            },
            {
                "code": "spirometry",
                "name": "Спирометрия",
                "category": "fd",
                "order_priority": 60,
                "avg_duration_minutes": 15,
                "requires_fasting": False,
                "dependencies": [],
                "service_point_role": "spirometry",
            },
            {
                "code": "audiometry",
                "name": "Аудиометрия",
                "category": "fd",
                "order_priority": 70,
                "avg_duration_minutes": 20,
                "requires_fasting": False,
                "dependencies": [],
                "service_point_role": "audiometry",
            },
        ]

        for data in research_data:
            existing = await session.execute(
                select(ResearchType).where(ResearchType.code == data["code"])
            )
            if not existing.scalar_one_or_none():
                session.add(ResearchType(**data))

        # Роли врачей
        doctor_data = [
            {
                "code": "doctor",
                "name": "Терапевт",
                "order_priority": 10,
                "avg_duration_minutes": 15,
                "dependencies": ["blood_general", "blood_biochemistry", "urine_general", "ekg"],
                "service_point_role": "doctor",
            },
            {
                "code": "neurologist",
                "name": "Невролог",
                "order_priority": 20,
                "avg_duration_minutes": 10,
                "dependencies": [],
                "service_point_role": "neurologist",
            },
            {
                "code": "ophthalmologist",
                "name": "Офтальмолог",
                "order_priority": 30,
                "avg_duration_minutes": 10,
                "dependencies": [],
                "service_point_role": "ophthalmologist",
            },
            {
                "code": "otolaryngologist",
                "name": "Оториноларинголог",
                "order_priority": 40,
                "avg_duration_minutes": 10,
                "dependencies": [],
                "service_point_role": "otolaryngologist",
            },
            {
                "code": "occupational_doctor",
                "name": "Профпатолог",
                "order_priority": 100,
                "avg_duration_minutes": 20,
                "dependencies": ["doctor", "neurologist", "ophthalmologist", "otolaryngologist", "ekg", "spirometry"],
                "service_point_role": "occupational_doctor",
            },
        ]

        for data in doctor_data:
            existing = await session.execute(
                select(DoctorRole).where(DoctorRole.code == data["code"])
            )
            if not existing.scalar_one_or_none():
                session.add(DoctorRole(**data))

        await session.commit()
        print(f"✅ Создано {len(research_data)} типов исследований и {len(doctor_data)} ролей врачей")

async def seed_form_templates():
    """Создаёт демо-шаблоны форм для разных специалистов."""
    from app.models.medical_record import FormTemplate

    async with AsyncSessionLocal() as session:
        templates_data = [
            {
                "name": "Осмотр терапевта (ПМО)",
                "description": "Стандартный шаблон для терапевта при профосмотре",
                "doctor_role": "doctor",
                "fields_schema": [
                    {
                        "id": "complaints",
                        "type": "textarea",
                        "label": "Жалобы",
                        "required": True,
                        "placeholder": "Опишите жалобы пациента или 'Жалоб нет'",
                    },
                    {
                        "id": "anamnesis",
                        "type": "textarea",
                        "label": "Анамнез заболевания",
                        "required": False,
                        "placeholder": "Перенесённые заболевания, операции, аллергии",
                    },
                    {
                        "id": "vital_signs",
                        "type": "group",
                        "label": "Жизненные показатели",
                        "fields": [
                            {"id": "height_cm", "type": "number", "label": "Рост", "unit": "см"},
                            {"id": "weight_kg", "type": "number", "label": "Масса тела", "unit": "кг"},
                            {"id": "waist_cm", "type": "number", "label": "Окружность талии", "unit": "см"},
                            {"id": "systolic_bp", "type": "number", "label": "АД систолическое", "unit": "мм рт.ст."},
                            {"id": "diastolic_bp", "type": "number", "label": "АД диастолическое", "unit": "мм рт.ст."},
                            {"id": "heart_rate", "type": "number", "label": "ЧСС", "unit": "уд/мин"},
                            {"id": "spo2", "type": "number", "label": "SpO2", "unit": "%"},
                        ],
                    },
                    {
                        "id": "physical_exam",
                        "type": "textarea",
                        "label": "Физикальный осмотр",
                        "required": False,
                        "placeholder": "Кожа, лимфоузлы, органы дыхания, сердечно-сосудистая система, ЖКТ",
                    },
                    {
                        "id": "diagnosis",
                        "type": "textarea",
                        "label": "Диагноз",
                        "required": True,
                        "placeholder": "Код по МКБ-10 и название заболевания",
                    },
                    {
                        "id": "recommendations",
                        "type": "textarea",
                        "label": "Рекомендации",
                        "required": False,
                        "placeholder": "Дополнительные обследования, консультации, лечение",
                    },
                    {
                        "id": "fitness_conclusion",
                        "type": "select",
                        "label": "Заключение о годности",
                        "required": True,
                        "options": [
                            "Годен",
                            "Годен с ограничениями",
                            "Временно не годен",
                            "Не годен",
                        ],
                    },
                ],
            },
            {
                "name": "Осмотр невролога",
                "description": "Шаблон для невролога при профосмотре",
                "doctor_role": "neurologist",
                "fields_schema": [
                    {
                        "id": "complaints",
                        "type": "textarea",
                        "label": "Жалобы",
                        "required": True,
                    },
                    {
                        "id": "neurological_status",
                        "type": "textarea",
                        "label": "Неврологический статус",
                        "required": True,
                        "placeholder": "Черепные нервы, рефлексы, координация, чувствительность",
                    },
                    {
                        "id": "diagnosis",
                        "type": "textarea",
                        "label": "Диагноз",
                        "required": True,
                    },
                    {
                        "id": "fitness_conclusion",
                        "type": "select",
                        "label": "Заключение о годности",
                        "required": True,
                        "options": [
                            "Годен",
                            "Годен с ограничениями",
                            "Временно не годен",
                            "Не годен",
                        ],
                    },
                ],
            },
            {
                "name": "Осмотр офтальмолога",
                "description": "Шаблон для офтальмолога при профосмотре",
                "doctor_role": "ophthalmologist",
                "fields_schema": [
                    {
                        "id": "complaints",
                        "type": "textarea",
                        "label": "Жалобы",
                        "required": True,
                    },
                    {
                        "id": "visual_acuity_right",
                        "type": "number",
                        "label": "Острота зрения (правый глаз)",
                        "required": True,
                    },
                    {
                        "id": "visual_acuity_left",
                        "type": "number",
                        "label": "Острота зрения (левый глаз)",
                        "required": True,
                    },
                    {
                        "id": "intraocular_pressure",
                        "type": "textarea",
                        "label": "Внутриглазное давление",
                        "required": False,
                    },
                    {
                        "id": "diagnosis",
                        "type": "textarea",
                        "label": "Диагноз",
                        "required": True,
                    },
                    {
                        "id": "fitness_conclusion",
                        "type": "select",
                        "label": "Заключение о годности",
                        "required": True,
                        "options": [
                            "Годен",
                            "Годен с ограничениями",
                            "Временно не годен",
                            "Не годен",
                        ],
                    },
                ],
            },
        ]

        for data in templates_data:
            existing = await session.execute(
                select(FormTemplate).where(
                    FormTemplate.name == data["name"],
                    FormTemplate.doctor_role == data["doctor_role"],
                )
            )
            if not existing.scalar_one_or_none():
                session.add(FormTemplate(**data))

        await session.commit()
        print(f"✅ Создано {len(templates_data)} шаблонов форм")

async def seed_risk_rules():
    """Создаёт демо-набор правил стратификации риска."""
    from app.models.risk_assessment import RiskRuleSet, RiskRule, RiskCategory

    async with AsyncSessionLocal() as session:
        # Проверяем, есть ли уже активный набор
        result = await session.execute(
            select(RiskRuleSet).where(RiskRuleSet.is_active == True)
        )
        if result.scalar_one_or_none():
            return

        # Создаём набор правил v1.0
        rule_set = RiskRuleSet(
            name="Стратификация сердечно-сосудистого риска",
            version="1.0",
            description="Базовые правила для оценки риска ССЗ",
            is_active=True,
        )
        session.add(rule_set)
        await session.commit()
        await session.refresh(rule_set)

        # Добавляем правила
        rules_data = [
            {
                "name": "Артериальная гипертензия 2 степени",
                "description": "АД >= 160/100",
                "risk_category": RiskCategory.HIGH,
                "weight": 10,
                "condition": {
                    "logic": "AND",
                    "conditions": [
                        {"field": "vital_signs.systolic_bp", "operator": ">=", "value": 160},
                        {"field": "vital_signs.diastolic_bp", "operator": ">=", "value": 100},
                    ],
                },
            },
            {
                "name": "Артериальная гипертензия 1 степени",
                "description": "АД >= 140/90",
                "risk_category": RiskCategory.MEDIUM,
                "weight": 5,
                "condition": {
                    "logic": "AND",
                    "conditions": [
                        {"field": "vital_signs.systolic_bp", "operator": ">=", "value": 140},
                        {"field": "vital_signs.diastolic_bp", "operator": ">=", "value": 90},
                    ],
                },
            },
            {
                "name": "Ожирение",
                "description": "ИМТ >= 30",
                "risk_category": RiskCategory.MEDIUM,
                "weight": 3,
                "condition": {
                    "field": "vital_signs.bmi",
                    "operator": ">=",
                    "value": 30,
                },
            },
            {
                "name": "Избыточный вес",
                "description": "ИМТ 25-29.9",
                "risk_category": RiskCategory.LOW,
                "weight": 1,
                "condition": {
                    "field": "vital_signs.bmi",
                    "operator": "in_range",
                    "value": {"min": 25, "max": 29.9},
                },
            },
            {
                "name": "Гипергликемия",
                "description": "Глюкоза > 6.1 ммоль/л",
                "risk_category": RiskCategory.HIGH,
                "weight": 8,
                "condition": {
                    "field": "lab_results.glucose.value",
                    "operator": ">",
                    "value": 6.1,
                },
            },
            {
                "name": "Дислипидемия",
                "description": "Холестерин > 5.2 ммоль/л",
                "risk_category": RiskCategory.MEDIUM,
                "weight": 4,
                "condition": {
                    "field": "lab_results.cholesterol.value",
                    "operator": ">",
                    "value": 5.2,
                },
            },
        ]

        for rule_data in rules_data:
            rule = RiskRule(
                rule_set_id=rule_set.id,
                name=rule_data["name"],
                description=rule_data["description"],
                risk_category=rule_data["risk_category"],
                weight=rule_data["weight"],
                condition=rule_data["condition"],
            )
            session.add(rule)

        await session.commit()
        print(f"✅ Создан набор правил стратификации риска v1.0 ({len(rules_data)} правил)")
```
### backend/app/db/session.py

```python
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine, async_sessionmaker
from app.core.config import settings

engine = create_async_engine(
    settings.DATABASE_URL,
    echo=False,
    pool_size=20,
    max_overflow=10,
    pool_pre_ping=True,
)

AsyncSessionLocal = async_sessionmaker(
    engine,
    class_=AsyncSession,
    expire_on_commit=False,
)


async def get_db() -> AsyncSession:
    async with AsyncSessionLocal() as session:
        try:
            yield session
        finally:
            await session.close()
```
### backend/app/integrations/lis/base.py

```python
"""
Абстрактный интерфейс интеграции с ЛИС.
Все адаптеры должны реализовывать этот интерфейс.
"""
from abc import ABC, abstractmethod
from typing import Optional
from datetime import datetime


class LISIntegrationBase(ABC):
    """Базовый класс для всех интеграций с ЛИС."""

    @abstractmethod
    async def send_order(self, order_data: dict) -> dict:
        """
        Отправляет заказ на исследование в ЛИС.
        
        Args:
            order_data: данные заказа (patient_id, research_code, barcode и т.д.)
        
        Returns:
            ответ от ЛИС (например, номер заказа в ЛИС)
        """
        pass

    @abstractmethod
    async def receive_results(self) -> list[dict]:
        """
        Получает новые результаты из ЛИС.
        
        Returns:
            список результатов в унифицированном формате
        """
        pass

    @abstractmethod
    async def get_order_status(self, order_id: str) -> dict:
        """
        Получает статус заказа из ЛИС.
        
        Args:
            order_id: идентификатор заказа в нашей системе
        
        Returns:
            статус заказа
        """
        pass

    @abstractmethod
    async def health_check(self) -> bool:
        """Проверяет доступность ЛИС."""
        pass
```
### backend/app/integrations/lis/factory.py

```python
"""
Фабрика для создания адаптеров ЛИС.
"""
from app.integrations.lis.base import LISIntegrationBase
from app.integrations.lis.mock_adapter import MockLISAdapter
from app.integrations.lis.rest_adapter import RestLISAdapter
from app.integrations.lis.fhir_adapter import FHIRLISAdapter
from app.integrations.lis.file_adapter import FileLISAdapter


class LISAdapterFactory:
    """Фабрика адаптеров ЛИС."""

    @staticmethod
    def create(adapter_type: str, **kwargs) -> LISIntegrationBase:
        """
        Создаёт адаптер указанного типа.
        
        Args:
            adapter_type: "mock", "rest", "fhir", "file"
            **kwargs: параметры для конкретного адаптера
        
        Returns:
            экземпляр адаптера
        """
        if adapter_type == "mock":
            return MockLISAdapter()
        
        elif adapter_type == "rest":
            base_url = kwargs.get("base_url")
            api_key = kwargs.get("api_key")
            if not base_url or not api_key:
                raise ValueError("Для REST-адаптера требуются base_url и api_key")
            return RestLISAdapter(base_url, api_key)
        
        elif adapter_type == "fhir":
            fhir_server_url = kwargs.get("fhir_server_url")
            if not fhir_server_url:
                raise ValueError("Для FHIR-адаптера требуется fhir_server_url")
            return FHIRLISAdapter(fhir_server_url)
        
        elif adapter_type == "file":
            input_dir = kwargs.get("input_dir", "./lis_input")
            output_dir = kwargs.get("output_dir", "./lis_output")
            file_format = kwargs.get("file_format", "json")
            return FileLISAdapter(input_dir, output_dir, file_format)
        
        else:
            raise ValueError(f"Неизвестный тип адаптера: {adapter_type}")
```
### backend/app/integrations/lis/fhir_adapter.py

```python
"""
HL7 FHIR адаптер для интеграции с ЛИС (вариант B).
Использует стандарт FHIR R4 для обмена медицинскими данными.
"""
import httpx
from datetime import datetime, timezone
from typing import Optional
from app.integrations.lis.base import LISIntegrationBase


class FHIRLISAdapter(LISIntegrationBase):
    """HL7 FHIR адаптер для ЛИС."""

    def __init__(self, fhir_server_url: str):
        self.fhir_server_url = fhir_server_url.rstrip("/")
        self.client = httpx.AsyncClient(
            base_url=self.fhir_server_url,
            headers={"Content-Type": "application/fhir+json"},
            timeout=30.0,
        )

    async def send_order(self, order_data: dict) -> dict:
        """
        Отправляет заказ в FHIR-формате (ServiceRequest).
        """
        service_request = {
            "resourceType": "ServiceRequest",
            "status": "requested",
            "intent": "order",
            "subject": {
                "reference": f"Patient/{order_data['patient_id']}"
            },
            "code": {
                "coding": [{
                    "system": "http://loinc.org",
                    "code": order_data["research_code"],
                }]
            },
            "authoredOn": order_data["ordered_at"],
        }

        response = await self.client.post("/ServiceRequest", json=service_request)
        response.raise_for_status()
        return response.json()

    async def receive_results(self) -> list[dict]:
        """
        Получает результаты в FHIR-формате (Observation).
        """
        response = await self.client.get(
            "/Observation",
            params={"status": "final", "_sort": "-date"},
        )
        response.raise_for_status()
        bundle = response.json()

        results = []
        for entry in bundle.get("entry", []):
            observation = entry.get("resource", {})
            result = self._parse_fhir_observation(observation)
            if result:
                results.append(result)

        return results

    def _parse_fhir_observation(self, observation: dict) -> Optional[dict]:
        """Парсит FHIR Observation в наш формат."""
        try:
            code = observation.get("code", {}).get("coding", [{}])[0].get("code")
            display = observation.get("code", {}).get("coding", [{}])[0].get("display")
            
            value_quantity = observation.get("valueQuantity", {})
            value_string = observation.get("valueString")

            result = {
                "order_id": observation.get("basedOn", [{}])[0].get("reference", "").split("/")[-1],
                "indicator_code": code,
                "indicator_name": display,
                "performed_at": observation.get("effectiveDateTime"),
            }

            if value_quantity:
                result.update({
                    "value_type": "numeric",
                    "value_numeric": value_quantity.get("value"),
                    "unit": value_quantity.get("unit"),
                })

                # Референсные диапазоны
                ref_range = observation.get("referenceRange", [{}])[0]
                low = ref_range.get("low", {}).get("value")
                high = ref_range.get("high", {}).get("value")
                if low:
                    result["ref_min"] = low
                if high:
                    result["ref_max"] = high

            elif value_string:
                result.update({
                    "value_type": "text",
                    "value_text": value_string,
                })

            return result
        except Exception:
            return None

    async def get_order_status(self, order_id: str) -> dict:
        """Получает статус заказа (ServiceRequest)."""
        response = await self.client.get(f"/ServiceRequest/{order_id}")
        response.raise_for_status()
        service_request = response.json()
        return {"status": service_request.get("status")}

    async def health_check(self) -> bool:
        """Проверяет доступность FHIR-сервера."""
        try:
            response = await self.client.get("/metadata")
            return response.status_code == 200
        except Exception:
            return False

    async def close(self):
        """Закрывает HTTP-клиент."""
        await self.client.aclose()
```
### backend/app/integrations/lis/file_adapter.py

```python
"""
Файловый адаптер для интеграции с ЛИС (вариант C).
Мониторит папку на наличие новых файлов с результатами.
"""
import json
import csv
import xml.etree.ElementTree as ET
from pathlib import Path
from datetime import datetime, timezone
from typing import Optional
from watchdog.observers import Observer
from watchdog.events import FileSystemEventHandler
from app.integrations.lis.base import LISIntegrationBase


class FileLISAdapter(LISIntegrationBase):
    """Файловый адаптер для ЛИС."""

    def __init__(self, input_dir: str, output_dir: str, file_format: str = "json"):
        """
        Args:
            input_dir: папка для входящих файлов с результатами
            output_dir: папка для исходящих файлов с заказами
            file_format: формат файлов ("json", "csv", "xml")
        """
        self.input_dir = Path(input_dir)
        self.output_dir = Path(output_dir)
        self.file_format = file_format

        # Создаём папки, если их нет
        self.input_dir.mkdir(parents=True, exist_ok=True)
        self.output_dir.mkdir(parents=True, exist_ok=True)

        # Обработчик новых файлов
        self.observer = None
        self.new_files = []

    async def start_monitoring(self):
        """Запускает мониторинг папки с результатами."""
        event_handler = FileHandler(self.new_files, self.file_format)
        self.observer = Observer()
        self.observer.schedule(event_handler, str(self.input_dir), recursive=False)
        self.observer.start()

    async def stop_monitoring(self):
        """Останавливает мониторинг."""
        if self.observer:
            self.observer.stop()
            self.observer.join()

    async def send_order(self, order_data: dict) -> dict:
        """Сохраняет заказ в файл."""
        timestamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
        filename = f"order_{order_data['order_id']}_{timestamp}.{self.file_format}"
        filepath = self.output_dir / filename

        if self.file_format == "json":
            with open(filepath, "w", encoding="utf-8") as f:
                json.dump(order_data, f, ensure_ascii=False, indent=2)
        elif self.file_format == "csv":
            with open(filepath, "w", newline="", encoding="utf-8") as f:
                writer = csv.DictWriter(f, fieldnames=order_data.keys())
                writer.writeheader()
                writer.writerow(order_data)
        elif self.file_format == "xml":
            root = ET.Element("order")
            for key, value in order_data.items():
                child = ET.SubElement(root, key)
                child.text = str(value)
            tree = ET.ElementTree(root)
            tree.write(filepath, encoding="utf-8", xml_declaration=True)

        return {"file_path": str(filepath), "status": "success"}

    async def receive_results(self) -> list[dict]:
        """Читает новые файлы с результатами."""
        results = []

        for filepath in self.new_files:
            try:
                file_results = self._parse_result_file(filepath)
                results.extend(file_results)

                # Перемещаем обработанный файл в архив
                archive_dir = self.input_dir / "archive"
                archive_dir.mkdir(exist_ok=True)
                filepath.rename(archive_dir / filepath.name)
            except Exception as e:
                print(f"Ошибка обработки файла {filepath}: {e}")

        self.new_files.clear()
        return results

    def _parse_result_file(self, filepath: Path) -> list[dict]:
        """Парсит файл с результатами."""
        if self.file_format == "json":
            with open(filepath, "r", encoding="utf-8") as f:
                data = json.load(f)
                return data if isinstance(data, list) else [data]

        elif self.file_format == "csv":
            results = []
            with open(filepath, "r", encoding="utf-8") as f:
                reader = csv.DictReader(f)
                for row in reader:
                    results.append(row)
            return results

        elif self.file_format == "xml":
            tree = ET.parse(filepath)
            root = tree.getroot()
            results = []
            for result_elem in root.findall("result"):
                result = {}
                for child in result_elem:
                    result[child.tag] = child.text
                results.append(result)
            return results

        return []

    async def get_order_status(self, order_id: str) -> dict:
        """Проверяет наличие файла с результатами для заказа."""
        for filepath in self.input_dir.glob(f"*{order_id}*"):
            return {"status": "completed", "file_path": str(filepath)}
        return {"status": "ordered"}

    async def health_check(self) -> bool:
        """Проверяет доступность папок."""
        return self.input_dir.exists() and self.output_dir.exists()


class FileHandler(FileSystemEventHandler):
    """Обработчик событий файловой системы."""

    def __init__(self, new_files: list, file_format: str):
        self.new_files = new_files
        self.file_format = file_format

    def on_created(self, event):
        """Срабатывает при создании нового файла."""
        if not event.is_directory and event.src_path.endswith(f".{self.file_format}"):
            self.new_files.append(Path(event.src_path))
```
### backend/app/integrations/lis/mock_adapter.py

```python
"""
Mock-адаптер для тестирования (вариант D).
Генерирует случайные результаты исследований.
"""
import random
from datetime import datetime, timezone
from typing import Optional
from app.integrations.lis.base import LISIntegrationBase


class MockLISAdapter(LISIntegrationBase):
    """Mock-адаптер для разработки и тестирования."""

    def __init__(self):
        self.orders = {}  # Хранилище заказов
        self.results = []  # Хранилище результатов

    async def send_order(self, order_data: dict) -> dict:
        """Имитирует отправку заказа в ЛИС."""
        order_id = f"MOCK-{order_data['order_id']}"
        self.orders[order_id] = {
            "lis_order_id": order_id,
            "status": "ordered",
            "created_at": datetime.now(timezone.utc).isoformat(),
        }
        return {"lis_order_id": order_id, "status": "success"}

    async def receive_results(self) -> list[dict]:
        """
        Генерирует случайные результаты для всех активных заказов.
        """
        results = []

        for order_id, order in self.orders.items():
            if order["status"] != "ordered":
                continue

            # Генерируем результаты в зависимости от типа исследования
            research_code = order.get("research_code", "blood_general")
            
            if research_code == "blood_general":
                results.extend(self._generate_blood_general_results(order_id))
            elif research_code == "blood_biochemistry":
                results.extend(self._generate_biochemistry_results(order_id))
            elif research_code == "urine_general":
                results.extend(self._generate_urine_results(order_id))

            # Помечаем заказ как выполненный
            order["status"] = "completed"

        return results

    def _generate_blood_general_results(self, order_id: str) -> list[dict]:
        """Генерирует результаты общего анализа крови."""
        return [
            {
                "order_id": order_id,
                "indicator_code": "hemoglobin",
                "indicator_name": "Гемоглобин",
                "value_type": "numeric",
                "value_numeric": random.uniform(120, 160),
                "unit": "г/л",
                "ref_min": 120,
                "ref_max": 160,
                "performed_at": datetime.now(timezone.utc).isoformat(),
            },
            {
                "order_id": order_id,
                "indicator_code": "leukocytes",
                "indicator_name": "Лейкоциты",
                "value_type": "numeric",
                "value_numeric": random.uniform(4, 9),
                "unit": "10^9/л",
                "ref_min": 4,
                "ref_max": 9,
                "performed_at": datetime.now(timezone.utc).isoformat(),
            },
            {
                "order_id": order_id,
                "indicator_code": "erythrocytes",
                "indicator_name": "Эритроциты",
                "value_type": "numeric",
                "value_numeric": random.uniform(3.8, 5.5),
                "unit": "10^12/л",
                "ref_min": 3.8,
                "ref_max": 5.5,
                "performed_at": datetime.now(timezone.utc).isoformat(),
            },
        ]

    def _generate_biochemistry_results(self, order_id: str) -> list[dict]:
        """Генерирует результаты биохимии крови."""
        return [
            {
                "order_id": order_id,
                "indicator_code": "glucose",
                "indicator_name": "Глюкоза",
                "value_type": "numeric",
                "value_numeric": random.uniform(3.5, 7.5),  # Может быть патология
                "unit": "ммоль/л",
                "ref_min": 3.9,
                "ref_max": 5.9,
                "performed_at": datetime.now(timezone.utc).isoformat(),
            },
            {
                "order_id": order_id,
                "indicator_code": "cholesterol",
                "indicator_name": "Общий холестерин",
                "value_type": "numeric",
                "value_numeric": random.uniform(3.5, 7.0),
                "unit": "ммоль/л",
                "ref_min": 3.0,
                "ref_max": 5.2,
                "performed_at": datetime.now(timezone.utc).isoformat(),
            },
            {
                "order_id": order_id,
                "indicator_code": "creatinine",
                "indicator_name": "Креатинин",
                "value_type": "numeric",
                "value_numeric": random.uniform(60, 120),
                "unit": "мкмоль/л",
                "ref_min": 62,
                "ref_max": 106,
                "performed_at": datetime.now(timezone.utc).isoformat(),
            },
        ]

    def _generate_urine_results(self, order_id: str) -> list[dict]:
        """Генерирует результаты общего анализа мочи."""
        return [
            {
                "order_id": order_id,
                "indicator_code": "color",
                "indicator_name": "Цвет",
                "value_type": "text",
                "value_text": "Светло-жёлтый",
                "ref_text": "Соломенно-жёлтый",
                "performed_at": datetime.now(timezone.utc).isoformat(),
            },
            {
                "order_id": order_id,
                "indicator_code": "protein",
                "indicator_name": "Белок",
                "value_type": "text",
                "value_text": "Отсутствует",
                "ref_text": "Отсутствует",
                "performed_at": datetime.now(timezone.utc).isoformat(),
            },
        ]

    async def get_order_status(self, order_id: str) -> dict:
        """Возвращает статус заказа."""
        lis_order_id = f"MOCK-{order_id}"
        if lis_order_id in self.orders:
            return self.orders[lis_order_id]
        return {"status": "not_found"}

    async def health_check(self) -> bool:
        """Mock всегда доступен."""
        return True
```
### backend/app/integrations/lis/rest_adapter.py

```python
"""
REST API адаптер для интеграции с ЛИС (вариант A).
Предполагает, что ЛИС предоставляет REST API.
"""
import httpx
from datetime import datetime, timezone
from typing import Optional
from app.integrations.lis.base import LISIntegrationBase


class RestLISAdapter(LISIntegrationBase):
    """REST API адаптер для ЛИС."""

    def __init__(self, base_url: str, api_key: str):
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.client = httpx.AsyncClient(
            base_url=self.base_url,
            headers={"Authorization": f"Bearer {api_key}"},
            timeout=30.0,
        )

    async def send_order(self, order_data: dict) -> dict:
        """Отправляет заказ в ЛИС через REST API."""
        payload = {
            "patient_id": order_data["patient_id"],
            "research_code": order_data["research_code"],
            "barcode": order_data.get("barcode"),
            "ordered_at": order_data["ordered_at"],
        }

        response = await self.client.post("/orders", json=payload)
        response.raise_for_status()
        return response.json()

    async def receive_results(self) -> list[dict]:
        """Получает новые результаты из ЛИС."""
        response = await self.client.get("/results/new")
        response.raise_for_status()
        return response.json()

    async def get_order_status(self, order_id: str) -> dict:
        """Получает статус заказа."""
        response = await self.client.get(f"/orders/{order_id}/status")
        response.raise_for_status()
        return response.json()

    async def health_check(self) -> bool:
        """Проверяет доступность ЛИС."""
        try:
            response = await self.client.get("/health")
            return response.status_code == 200
        except Exception:
            return False

    async def close(self):
        """Закрывает HTTP-клиент."""
        await self.client.aclose()
```
### backend/app/main.py

```python
from contextlib import asynccontextmanager
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.core.config import settings
from app.api.v1 import router as api_v1_router
from app.db.seed import (
    seed_form_templates, seed_initial_admin, seed_demo_users, seed_pmo_demo_data,
    seed_service_points, seed_kiosk_device, seed_research_and_doctor_types, seed_risk_rules,
)
from app.api.ws import board as ws_board



@asynccontextmanager
async def lifespan(app: FastAPI):
    print(f"🚀 {settings.PROJECT_NAME} v{settings.VERSION} запускается...")
    # Сидирование при старте
    try:
        await seed_initial_admin()
        await seed_demo_users()
        await seed_pmo_demo_data()
        await seed_service_points()
        await seed_kiosk_device()
        await seed_research_and_doctor_types()
        await seed_form_templates()
        await seed_risk_rules()
    except Exception as e:
        print(f"⚠️ Ошибка сидирования: {e}")
    yield
    print("🛑 Завершение работы...")


app = FastAPI(
    title=settings.PROJECT_NAME,
    version=settings.VERSION,
    lifespan=lifespan,
    docs_url="/docs",
    redoc_url="/redoc",
    openapi_url="/openapi.json",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://localhost:3000"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(api_v1_router, prefix=settings.API_V1_PREFIX)
app.include_router(ws_board.router)


@app.get("/health")
async def health_check():
    return {"status": "ok", "version": settings.VERSION}


```
### backend/app/models/base.py

```python
from datetime import datetime
from sqlalchemy import DateTime, func
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    """Базовый класс для всех моделей. Добавляет поля (п. 27 ТЗ)."""
    pass


class TimestampMixin:
    """Автоматические created_at / updated_at."""
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )
```
### backend/app/models/conclusion.py

```python
import enum
from datetime import datetime, date
from typing import Optional
from sqlalchemy import (
    String, Integer, DateTime, Date, Text, Boolean, Enum,
    ForeignKey, JSON,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship
from app.models.base import Base, TimestampMixin


class FitnessCategory(str, enum.Enum):
    FIT = "fit"                           # Годен
    FIT_WITH_RESTRICTIONS = "fit_restrictions"  # Годен с ограничениями
    TEMPORARILY_UNFIT = "temp_unfit"      # Временно не годен
    UNFIT = "unfit"                       # Не годен


class EcpLogStatus(str, enum.Enum):
    CREATED = "created"       # Создано, ожидает отправки
    SENT = "sent"             # Отправлено, ждём ответа
    ACCEPTED = "accepted"     # Принято ЕЦП
    REJECTED = "rejected"     # Отклонено ЕЦП (ошибка валидации)
    FAILED = "failed"         # Техническая ошибка (таймаут, сеть)


class PmoConclusion(Base, TimestampMixin):
    """
    Итоговое заключение по результатам ПМО (п. 16 ТЗ).
    Формируется врачом-профпатологом.
    """
    __tablename__ = "pmo_conclusions"

    id: Mapped[int] = mapped_column(primary_key=True)
    case_id: Mapped[int] = mapped_column(
        ForeignKey("pmo_cases.id"), unique=True, nullable=False, index=True
    )

    # Данные заключения
    fitness_category: Mapped[FitnessCategory] = mapped_column(
        Enum(FitnessCategory, name="fitness_category", native_enum=False),
        nullable=False,
    )
    recommendations: Mapped[Optional[str]] = mapped_column(Text)
    restrictions: Mapped[Optional[str]] = mapped_column(Text)  # Ограничения по работе

    # Кто сформировал
    doctor_user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    signed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)

    # Проверка качества (п. 17 ТЗ)
    is_complete: Mapped[bool] = mapped_column(Boolean, default=False)
    completeness_check_details: Mapped[Optional[dict]] = mapped_column(JSON)  # Детали проверки

    # Связи
    case = relationship("PmoCase", back_populates="conclusion", lazy="selectin")
    doctor_user = relationship("User", lazy="selectin")
    ecp_logs = relationship("EcpIntegrationLog", back_populates="conclusion", lazy="selectin")

    def __repr__(self) -> str:
        return f"<PmoConclusion case={self.case_id} category={self.fitness_category.value}>"


class EcpIntegrationLog(Base, TimestampMixin):
    """
    Журнал обмена данными с ЕЦП (п. 19 ТЗ).
    Фиксирует каждое сообщение и его статус.
    """
    __tablename__ = "ecp_integration_logs"

    id: Mapped[int] = mapped_column(primary_key=True)
    conclusion_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("pmo_conclusions.id"), index=True
    )

    document_type: Mapped[str] = mapped_column(String(50), nullable=False)  # "pmo_conclusion", "patient_data"
    
    # Исходные данные, которые мы отправили
    payload: Mapped[dict] = mapped_column(JSON, nullable=False)

    status: Mapped[EcpLogStatus] = mapped_column(
        Enum(EcpLogStatus, name="ecp_log_status", native_enum=False),
        nullable=False,
        default=EcpLogStatus.CREATED,
        index=True,
    )

    # Ответ от ЕЦП
    ecp_response_code: Mapped[Optional[str]] = mapped_column(String(50))
    ecp_response_message: Mapped[Optional[str]] = mapped_column(Text)
    ecp_raw_response: Mapped[Optional[dict]] = mapped_column(JSON)

    # Механизм повторных попыток
    retry_count: Mapped[int] = mapped_column(Integer, default=0)
    next_retry_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), index=True)

    # Связи
    conclusion = relationship("PmoConclusion", back_populates="ecp_logs", lazy="selectin")

    def __repr__(self) -> str:
        return f"<EcpIntegrationLog {self.id} status={self.status.value}>"
```
### backend/app/models/device.py

```python
import secrets
from typing import Optional
from sqlalchemy import String, Boolean, DateTime, Text
from sqlalchemy.orm import Mapped, mapped_column
from app.models.base import Base, TimestampMixin


class KioskDevice(Base, TimestampMixin):
    """
    Киоск/терминал пациента.
    Аутентифицируется по API-ключу, а не по JWT пользователя.
    """
    __tablename__ = "kiosk_devices"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    location: Mapped[Optional[str]] = mapped_column(String(200))  # "Холл, 1 этаж"

    # Длинный секретный ключ (64 символа)
    api_key: Mapped[str] = mapped_column(String(64), unique=True, nullable=False, index=True)

    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    last_seen_at: Mapped[Optional[DateTime]] = mapped_column(DateTime(timezone=True))

    @staticmethod
    def generate_api_key() -> str:
        return secrets.token_urlsafe(48)

    def __repr__(self) -> str:
        return f"<KioskDevice {self.id} {self.name}>"
```
### backend/app/models/employee.py

```python
from typing import Optional
from sqlalchemy import String, Integer, ForeignKey
from sqlalchemy.orm import Mapped, mapped_column, relationship
from app.models.base import Base, TimestampMixin


class Employee(Base, TimestampMixin):
    """
    Работник предприятия (п. 5 ТЗ).
    Связывает Patient с Enterprise и содержит кадровые данные.
    """
    __tablename__ = "employees"

    id: Mapped[int] = mapped_column(primary_key=True)
    patient_id: Mapped[int] = mapped_column(ForeignKey("patients.id"), unique=True, index=True)
    enterprise_id: Mapped[int] = mapped_column(ForeignKey("enterprises.id"), index=True)

    # Кадровые данные
    tab_number: Mapped[Optional[str]] = mapped_column(String(50))  # табельный номер
    department: Mapped[Optional[str]] = mapped_column(String(200))  # подразделение
    position: Mapped[Optional[str]] = mapped_column(String(200))    # должность
    workshop: Mapped[Optional[str]] = mapped_column(String(200))    # цех
    work_site: Mapped[Optional[str]] = mapped_column(String(200))   # участок

    # Вредные факторы (JSON-подобное хранение через Text, парсим в сервисах)
    harmful_factors: Mapped[Optional[str]] = mapped_column(String(500))

    # Связи
    patient = relationship("Patient", lazy="selectin")
    enterprise = relationship("Enterprise", back_populates="employees", lazy="selectin")
    pmo_cases = relationship("PmoCase", back_populates="employee", lazy="selectin")

    def __repr__(self) -> str:
        return f"<Employee {self.tab_number} {self.patient_id}>"
```
### backend/app/models/enterprise.py

```python
from datetime import date
from typing import Optional
from sqlalchemy import String, Integer, Date, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship
from app.models.base import Base, TimestampMixin


class Enterprise(Base, TimestampMixin):
    """Карточка предприятия (п. 4 ТЗ)."""
    __tablename__ = "enterprises"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(255), nullable=False, index=True)
    short_name: Mapped[Optional[str]] = mapped_column(String(100))

    # Реквизиты
    inn: Mapped[str] = mapped_column(String(12), unique=True, nullable=False, index=True)
    kpp: Mapped[Optional[str]] = mapped_column(String(9))
    ogrn: Mapped[Optional[str]] = mapped_column(String(15))

    # Адреса
    legal_address: Mapped[Optional[str]] = mapped_column(Text)
    actual_address: Mapped[Optional[str]] = mapped_column(Text)

    # Контакты
    contact_person: Mapped[Optional[str]] = mapped_column(String(200))
    phone: Mapped[Optional[str]] = mapped_column(String(50))
    email: Mapped[Optional[str]] = mapped_column(String(100))

    # Договор
    contract_number: Mapped[Optional[str]] = mapped_column(String(100))
    contract_date_end: Mapped[Optional[date]] = mapped_column(Date)

    # Масштаб
    employees_count: Mapped[Optional[int]] = mapped_column(Integer)

    # Связи
    employees = relationship("Employee", back_populates="enterprise", lazy="selectin")
    pmo_programs = relationship("PmoProgram", back_populates="enterprise", lazy="selectin")

    def __repr__(self) -> str:
        return f"<Enterprise {self.inn} {self.name}>"
```
### backend/app/models/medical_record.py

```python
import enum
from datetime import datetime, date
from typing import Optional
from sqlalchemy import (
    String, Integer, DateTime, Date, Text, Boolean, Enum,
    ForeignKey, JSON, Float,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship
from app.models.base import Base, TimestampMixin


class VitalSigns(Base, TimestampMixin):
    """
    Жизненные показатели пациента (антропометрия, АД, ЧСС и т.д.).
    Хранятся отдельно для удобства анализа динамики.
    """
    __tablename__ = "vital_signs"

    id: Mapped[int] = mapped_column(primary_key=True)
    patient_id: Mapped[int] = mapped_column(
        ForeignKey("patients.id"), nullable=False, index=True
    )
    record_date: Mapped[date] = mapped_column(Date, nullable=False, index=True)

    # Антропометрия
    height_cm: Mapped[Optional[float]] = mapped_column(Float)
    weight_kg: Mapped[Optional[float]] = mapped_column(Float)
    waist_cm: Mapped[Optional[float]] = mapped_column(Float)

    # Гемодинамика
    systolic_bp: Mapped[Optional[int]] = mapped_column(Integer)  # АД систолическое
    diastolic_bp: Mapped[Optional[int]] = mapped_column(Integer)  # АД диастолическое
    heart_rate: Mapped[Optional[int]] = mapped_column(Integer)   # ЧСС
    spo2: Mapped[Optional[int]] = mapped_column(Integer)         # SpO2

    # Рассчитываемые поля
    @property
    def bmi(self) -> Optional[float]:
        """Индекс массы тела."""
        if self.height_cm and self.weight_kg:
            height_m = self.height_cm / 100
            return round(self.weight_kg / (height_m ** 2), 1)
        return None

    # Связь с записью осмотра (если показатели взяты из осмотра)
    medical_record_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("medical_records.id"), index=True
    )

    # Связи
    patient = relationship("Patient", lazy="selectin")
    medical_record = relationship("MedicalRecord", back_populates="vital_signs", lazy="selectin")

    def __repr__(self) -> str:
        return f"<VitalSigns patient={self.patient_id} date={self.record_date}>"


class MedicalRecord(Base, TimestampMixin):
    """
    Запись медицинского осмотра (п. 11 ТЗ).
    Одна запись = один визит к врачу.
    """
    __tablename__ = "medical_records"

    id: Mapped[int] = mapped_column(primary_key=True)
    patient_id: Mapped[int] = mapped_column(
        ForeignKey("patients.id"), nullable=False, index=True
    )

    # Кто провёл осмотр
    doctor_user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id"), nullable=False, index=True
    )
    doctor_role: Mapped[str] = mapped_column(String(50), nullable=False, index=True)

    # Дата осмотра
    examination_date: Mapped[date] = mapped_column(Date, nullable=False, index=True)

    # Связь с маршрутом ПМО (если осмотр в рамках ПМО)
    route_step_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("pmo_route_steps.id"), index=True
    )

    # Шаблон формы, использованный для осмотра
    form_template_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("form_templates.id"), index=True
    )

    # Структурированные данные осмотра (JSON)
    # Содержит все поля из шаблона формы
    examination_data: Mapped[Optional[dict]] = mapped_column(JSON)

    # Текстовые поля (дублируются для быстрого поиска)
    complaints: Mapped[Optional[str]] = mapped_column(Text)  # Жалобы
    anamnesis: Mapped[Optional[str]] = mapped_column(Text)   # Анамнез
    diagnosis: Mapped[Optional[str]] = mapped_column(Text)   # Диагноз
    recommendations: Mapped[Optional[str]] = mapped_column(Text)  # Рекомендации

    # Связи
    patient = relationship("Patient", lazy="selectin")
    doctor_user = relationship("User", lazy="selectin")
    form_template = relationship("FormTemplate", lazy="selectin")
    route_step = relationship("PmoRouteStep", lazy="selectin")
    vital_signs = relationship("VitalSigns", back_populates="medical_record", lazy="selectin")

    def __repr__(self) -> str:
        return f"<MedicalRecord {self.id} patient={self.patient_id} doctor={self.doctor_role}>"


class FormTemplate(Base, TimestampMixin):
    """
    Шаблон формы осмотра (п. 15 ТЗ).
    Администратор может создавать и редактировать шаблоны для разных специалистов.
    """
    __tablename__ = "form_templates"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    description: Mapped[Optional[str]] = mapped_column(Text)

    # Для какой роли врача предназначен шаблон
    doctor_role: Mapped[str] = mapped_column(String(50), nullable=False, index=True)

    # JSON-схема полей формы
    # Пример:
    # [
    #   {
    #     "id": "complaints",
    #     "type": "textarea",
    #     "label": "Жалобы",
    #     "required": true,
    #     "placeholder": "Опишите жалобы пациента"
    #   },
    #   {
    #     "id": "blood_pressure",
    #     "type": "group",
    #     "label": "Артериальное давление",
    #     "fields": [
    #       {"id": "systolic", "type": "number", "label": "Систолическое", "unit": "мм рт.ст."},
    #       {"id": "diastolic", "type": "number", "label": "Диастолическое", "unit": "мм рт.ст."}
    #     ]
    #   }
    # ]
    fields_schema: Mapped[list] = mapped_column(JSON, nullable=False, default=list)

    # Активен ли шаблон
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)

    # Связи
    medical_records = relationship("MedicalRecord", back_populates="form_template", lazy="selectin")

    def __repr__(self) -> str:
        return f"<FormTemplate {self.id} {self.name} for {self.doctor_role}>"
```
### backend/app/models/patient.py

```python
from datetime import date
from typing import Optional
from sqlalchemy import String, Date, Text, Boolean
from sqlalchemy.orm import Mapped, mapped_column, relationship
from app.models.base import Base, TimestampMixin


class Patient(Base, TimestampMixin):
    """
    Единая медицинская запись (п. 5 ТЗ).
    Один пациент = одна запись, независимо от количества осмотров.
    """
    __tablename__ = "patients"

    id: Mapped[int] = mapped_column(primary_key=True)

    # Персональные данные
    last_name: Mapped[str] = mapped_column(String(100), nullable=False, index=True)
    first_name: Mapped[str] = mapped_column(String(100), nullable=False)
    middle_name: Mapped[Optional[str]] = mapped_column(String(100))
    birth_date: Mapped[date] = mapped_column(Date, nullable=False)
    gender: Mapped[str] = mapped_column(String(10), nullable=False)  # M/F

    # Идентификаторы (уникальные индексы для поиска дублей)
    snils: Mapped[Optional[str]] = mapped_column(String(14), unique=True, index=True)
    oms_policy: Mapped[Optional[str]] = mapped_column(String(20), index=True)
    passport_number: Mapped[Optional[str]] = mapped_column(String(20))

    # Контакты
    phone: Mapped[Optional[str]] = mapped_column(String(20))
    address: Mapped[Optional[Text]] = mapped_column(Text)

    # Связь с предприятием (если пациент — работник)
    enterprise_id: Mapped[Optional[int]] = mapped_column(index=True)

    # Флаги
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)

    # Связи
    enterprise = relationship("Enterprise", lazy="selectin")
    medical_records = relationship("MedicalRecord", back_populates="patient", lazy="selectin")
    queue_tickets = relationship("QueueTicket", back_populates="patient", lazy="selectin")

    @property
    def full_name(self) -> str:
        parts = [self.last_name, self.first_name, self.middle_name]
        return " ".join(p for p in parts if p)

    def __repr__(self) -> str:
        return f"<Patient {self.id} {self.full_name}>"
```
### backend/app/models/pmo.py

```python
import enum
from datetime import date, datetime
from typing import Optional
from sqlalchemy import (
    String, Integer, Date, DateTime, Text, Boolean, Enum,
    ForeignKey, JSON,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship
from app.models.base import Base, TimestampMixin


class PmoCaseStatus(str, enum.Enum):
    PLANNED = "planned"              # Запланирован
    REGISTERED = "registered"        # Зарегистрирован в очереди
    IN_PROGRESS = "in_progress"      # В процессе
    COMPLETED = "completed"          # Завершён
    CANCELLED = "cancelled"          # Отменён


class RouteStepStatus(str, enum.Enum):
    PENDING = "pending"              # Ожидает
    IN_PROGRESS = "in_progress"      # На приёме
    COMPLETED = "completed"          # Пройден
    SKIPPED = "skipped"              # Пропущен (не требуется)
    CANCELLED = "cancelled"          # Отменён


class PmoProgram(Base, TimestampMixin):
    """
    Программа ПМО для предприятия на год (п. 6 ТЗ).
    Определяет, какие врачи и исследования нужны для каждой профессии.
    """
    __tablename__ = "pmo_programs"

    id: Mapped[int] = mapped_column(primary_key=True)
    enterprise_id: Mapped[int] = mapped_column(
        ForeignKey("enterprises.id"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    year: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    notes: Mapped[Optional[str]] = mapped_column(Text)

    # Связи
    enterprise = relationship("Enterprise", back_populates="pmo_programs", lazy="selectin")
    rules = relationship("PmoProgramRule", back_populates="program", lazy="selectin",
                         cascade="all, delete-orphan")
    cases = relationship("PmoCase", back_populates="program", lazy="selectin")

    def __repr__(self) -> str:
        return f"<PmoProgram {self.enterprise_id} {self.year}>"


class PmoProgramRule(Base, TimestampMixin):
    """
    Правило программы: для какой профессии + вредных факторов →
    какие врачи и исследования обязательны.
    """
    __tablename__ = "pmo_program_rules"

    id: Mapped[int] = mapped_column(primary_key=True)
    program_id: Mapped[int] = mapped_column(
        ForeignKey("pmo_programs.id"), nullable=False, index=True
    )
    profession_id: Mapped[int] = mapped_column(
        ForeignKey("professions.id"), nullable=False, index=True
    )

    # Список обязательных врачей (коды ролей из UserRole)
    # Пример: ["doctor", "neurologist", "ophthalmologist", "occupational_doctor"]
    doctors_required: Mapped[list] = mapped_column(JSON, nullable=False, default=list)

    # Список обязательных исследований
    # Пример: ["blood_general", "blood_biochemistry", "urine_general", "ekg", "spirometry"]
    researches_required: Mapped[list] = mapped_column(JSON, nullable=False, default=list)

    # Связи
    program = relationship("PmoProgram", back_populates="rules", lazy="selectin")
    profession = relationship("Profession", lazy="selectin")

    def __repr__(self) -> str:
        return f"<PmoProgramRule program={self.program_id} profession={self.profession_id}>"


class PmoCase(Base, TimestampMixin):
    """
    Конкретный случай ПМО для работника (п. 3, 6 ТЗ).
    Один работник может иметь несколько случаев (ежегодные осмотры).
    """
    __tablename__ = "pmo_cases"

    id: Mapped[int] = mapped_column(primary_key=True)
    employee_id: Mapped[int] = mapped_column(
        ForeignKey("employees.id"), nullable=False, index=True
    )
    program_id: Mapped[int] = mapped_column(
        ForeignKey("pmo_programs.id"), nullable=False, index=True
    )

    status: Mapped[PmoCaseStatus] = mapped_column(
        Enum(PmoCaseStatus, name="pmo_case_status", native_enum=False),
        nullable=False,
        default=PmoCaseStatus.PLANNED,
        index=True,
    )

    planned_date: Mapped[Optional[date]] = mapped_column(Date)
    started_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    completed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))

    # Итоговое заключение профпатолога (структурированное)
    # {"conclusion": "годен", "restrictions": [...], "diagnoses": [...]}
    final_conclusion: Mapped[Optional[dict]] = mapped_column(JSON)
    final_doctor_id: Mapped[Optional[int]] = mapped_column(ForeignKey("users.id"))

    # Связи
    employee = relationship("Employee", back_populates="pmo_cases", lazy="selectin")
    program = relationship("PmoProgram", back_populates="cases", lazy="selectin")
    route_steps = relationship(
        "PmoRouteStep",
        back_populates="case",
        lazy="selectin",
        cascade="all, delete-orphan",
        order_by="PmoRouteStep.step_order",
    )
    final_doctor = relationship("User", lazy="selectin")
    conclusion = relationship("PmoConclusion", back_populates="case", uselist=False, lazy="selectin")

    @property
    def progress(self) -> dict:
        """Возвращает прогресс прохождения маршрута."""
        total = len(self.route_steps)
        completed = sum(1 for s in self.route_steps if s.status == RouteStepStatus.COMPLETED)
        return {
            "total": total,
            "completed": completed,
            "pending": total - completed,
            "percent": int(completed / total * 100) if total > 0 else 0,
        }

    def __repr__(self) -> str:
        return f"<PmoCase {self.id} employee={self.employee_id} status={self.status.value}>"


class PmoRouteStep(Base, TimestampMixin):
    """
    Один шаг маршрута ПМО (п. 7 ТЗ).
    Например: "кабинет терапевта", "забор крови", "ЭКГ".
    """
    __tablename__ = "pmo_route_steps"

    id: Mapped[int] = mapped_column(primary_key=True)
    case_id: Mapped[int] = mapped_column(
        ForeignKey("pmo_cases.id"), nullable=False, index=True
    )

    step_order: Mapped[int] = mapped_column(Integer, nullable=False)
    step_type: Mapped[str] = mapped_column(String(50), nullable=False)  # "doctor" | "research"
    specialist_role: Mapped[str] = mapped_column(String(50), nullable=False)  # роль врача или тип исследования
    cabinet: Mapped[Optional[str]] = mapped_column(String(100))  # номер кабинета

    status: Mapped[RouteStepStatus] = mapped_column(
        Enum(RouteStepStatus, name="route_step_status", native_enum=False),
        nullable=False,
        default=RouteStepStatus.PENDING,
    )

    started_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    completed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    doctor_user_id: Mapped[Optional[int]] = mapped_column(ForeignKey("users.id"))

    # Результат шага (для исследований — ссылка на результат; для врачей — ссылка на заключение)
    result_id: Mapped[Optional[int]] = mapped_column(Integer)
    result_type: Mapped[Optional[str]] = mapped_column(String(50))  # "lab_result" | "doctor_conclusion"

    # Связи
    case = relationship("PmoCase", back_populates="route_steps", lazy="selectin")
    doctor_user = relationship("User", lazy="selectin")

    def __repr__(self) -> str:
        return f"<PmoRouteStep case={self.case_id} order={self.step_order} {self.specialist_role}>"

    # ... всё предыдущее ...

class PmoProgramRule(Base, TimestampMixin):
    """
    Правило программы: для какой профессии + вредных факторов →
    какие врачи и исследования обязательны, в каком порядке.
    """
    __tablename__ = "pmo_program_rules"

    id: Mapped[int] = mapped_column(primary_key=True)
    program_id: Mapped[int] = mapped_column(
        ForeignKey("pmo_programs.id"), nullable=False, index=True
    )
    profession_id: Mapped[int] = mapped_column(
        ForeignKey("professions.id"), nullable=False, index=True
    )

    # Список обязательных врачей с приоритетами
    # Пример: [
    #   {"role": "doctor", "priority": 10},
    #   {"role": "neurologist", "priority": 20},
    #   {"role": "occupational_doctor", "priority": 100}  # последний
    # ]
    doctors_required: Mapped[list] = mapped_column(JSON, nullable=False, default=list)

    # Список обязательных исследований с приоритетами
    # Пример: [
    #   {"code": "blood_general", "priority": 1},
    #   {"code": "blood_biochemistry", "priority": 1},
    #   {"code": "ekg", "priority": 50},
    #   {"code": "spirometry", "priority": 60}
    # ]
    researches_required: Mapped[list] = mapped_column(JSON, nullable=False, default=list)

    # Переопределение порядка для этой программы (опционально)
    # Если указано — используется вместо базовых приоритетов из справочников
    custom_order: Mapped[Optional[list]] = mapped_column(JSON, default=None)

    # Связи
    program = relationship("PmoProgram", back_populates="rules", lazy="selectin")
    profession = relationship("Profession", lazy="selectin")

    def __repr__(self) -> str:
        return f"<PmoProgramRule program={self.program_id} profession={self.profession_id}>"


class PmoRouteStep(Base, TimestampMixin):
    """
    Один шаг маршрута ПМО.
    """
    __tablename__ = "pmo_route_steps"

    id: Mapped[int] = mapped_column(primary_key=True)
    case_id: Mapped[int] = mapped_column(
        ForeignKey("pmo_cases.id"), nullable=False, index=True
    )

    step_order: Mapped[int] = mapped_column(Integer, nullable=False)
    step_type: Mapped[str] = mapped_column(String(50), nullable=False)  # "doctor" | "research"
    specialist_role: Mapped[str] = mapped_column(String(50), nullable=False)
    cabinet: Mapped[Optional[str]] = mapped_column(String(100))

    status: Mapped[RouteStepStatus] = mapped_column(
        Enum(RouteStepStatus, name="route_step_status", native_enum=False),
        nullable=False,
        default=RouteStepStatus.PENDING,
    )

    # Приоритет шага (для сортировки в умной очереди)
    priority: Mapped[int] = mapped_column(Integer, default=100)

    started_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    completed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    doctor_user_id: Mapped[Optional[int]] = mapped_column(ForeignKey("users.id"))

    # Результат шага
    result_id: Mapped[Optional[int]] = mapped_column(Integer)
    result_type: Mapped[Optional[str]] = mapped_column(String(50))

    # Связи
    case = relationship("PmoCase", back_populates="route_steps", lazy="selectin")
    doctor_user = relationship("User", lazy="selectin")

    def __repr__(self) -> str:
        return f"<PmoRouteStep case={self.case_id} order={self.step_order} {self.specialist_role}>"
```
### backend/app/models/queue.py

```python
import enum
from datetime import datetime, date
from typing import Optional
from sqlalchemy import (
    String, Integer, DateTime, Date, Text, Boolean, Enum,
    ForeignKey, JSON,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship
from app.models.base import Base, TimestampMixin


class TicketStatus(str, enum.Enum):
    WAITING = "waiting"           # Ожидает в очереди
    CALLED = "called"             # Вызван (идёт к кабинету)
    IN_SERVICE = "in_service"     # Обслуживается
    COMPLETED = "completed"       # Завершён на точке
    REDIRECTED = "redirected"     # Перенаправлен на другой шаг
    CANCELLED = "cancelled"       # Отменён
    NO_SHOW = "no_show"           # Не явился


class TicketPriority(str, enum.Enum):
    LOW = "low"
    NORMAL = "normal"
    HIGH = "high"               # Инвалиды, беременные, пожилые (п. 7 ТЗ)
    URGENT = "urgent"           # Экстренные случаи


class ServicePointType(str, enum.Enum):
    REGISTRATION = "registration"   # Регистратура
    DOCTOR_CABINET = "doctor"       # Кабинет врача
    LAB = "lab"                     # Лаборатория (забор крови)
    FD = "fd"                       # Функциональная диагностика (ЭКГ, спирометрия)
    IMAGING = "imaging"             # Рентген, УЗИ, маммография
    PROCEDURE = "procedure"         # Процедурный кабинет


class ServicePoint(Base, TimestampMixin):
    """
    Точка обслуживания — кабинет врача, лаборатория, регистратура.
    У каждой точки есть тип, номер кабинета и список обслуживаемых ролей.
    """
    __tablename__ = "service_points"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    cabinet_number: Mapped[Optional[str]] = mapped_column(String(50))
    point_type: Mapped[ServicePointType] = mapped_column(
        Enum(ServicePointType, name="service_point_type", native_enum=False),
        nullable=False,
    )
    # Какую роль врача/исследования обслуживает точка
    # Например: "doctor", "ekg", "blood_general"
    specialist_role: Mapped[str] = mapped_column(String(50), nullable=False, index=True)

    floor: Mapped[Optional[str]] = mapped_column(String(50))
    building: Mapped[Optional[str]] = mapped_column(String(100))

    is_active: Mapped[bool] = mapped_column(Boolean, default=True)

    # Среднее время обслуживания (в минутах) — для расчёта загрузки
    avg_service_time_minutes: Mapped[int] = mapped_column(Integer, default=10)

    # Связи
    queue_tickets = relationship("QueueTicket", back_populates="service_point", lazy="selectin")

    def __repr__(self) -> str:
        return f"<ServicePoint {self.id} {self.name} ({self.specialist_role})>"


class QueueSession(Base, TimestampMixin):
    """
    Рабочая смена точки обслуживания.
    Открывается оператором в начале дня, закрывается в конце.
    Нужна для статистики и учёта перерывов.
    """
    __tablename__ = "queue_sessions"

    id: Mapped[int] = mapped_column(primary_key=True)
    service_point_id: Mapped[int] = mapped_column(
        ForeignKey("service_points.id"), nullable=False, index=True
    )
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id"), nullable=False, index=True
    )
    session_date: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    ended_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))

    # Статистика сессии
    total_served: Mapped[int] = mapped_column(Integer, default=0)
    total_wait_time_minutes: Mapped[int] = mapped_column(Integer, default=0)
    total_service_time_minutes: Mapped[int] = mapped_column(Integer, default=0)

    # Связи
    service_point = relationship("ServicePoint", lazy="selectin")
    user = relationship("User", lazy="selectin")
    tickets = relationship("QueueTicket", back_populates="session", lazy="selectin")


class QueueTicket(Base, TimestampMixin):
    """
    Электронный талон (п. 7 ТЗ).
    Может быть:
    - обычным (живая очередь)
    - привязанным к шагу маршрута ПМО (умная очередь)
    """
    __tablename__ = "queue_tickets"

    id: Mapped[int] = mapped_column(primary_key=True)

    # Номер талона (отображается на табло): "А-001", "B-045"
    ticket_number: Mapped[str] = mapped_column(String(20), nullable=False, index=True)

    # Префикс для группы услуг: "A" — регистратура, "B" — врачи, "C" — лаборатория
    prefix: Mapped[str] = mapped_column(String(5), nullable=False)

    patient_id: Mapped[int] = mapped_column(
        ForeignKey("patients.id"), nullable=False, index=True
    )

    # Связь с маршрутом ПМО (если талон для умной очереди)
    route_step_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("pmo_route_steps.id"), index=True
    )

    # Целевая точка обслуживания
    service_point_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("service_points.id"), index=True
    )

    # Сессия точки (в какую смену попал талон)
    session_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("queue_sessions.id"), index=True
    )

    status: Mapped[TicketStatus] = mapped_column(
        Enum(TicketStatus, name="ticket_status", native_enum=False),
        nullable=False,
        default=TicketStatus.WAITING,
        index=True,
    )

    priority: Mapped[TicketPriority] = mapped_column(
        Enum(TicketPriority, name="ticket_priority", native_enum=False),
        nullable=False,
        default=TicketPriority.NORMAL,
    )

    # Временные метки
    issued_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    called_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    service_started_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    completed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))

    # Кто обслужил
    served_by_user_id: Mapped[Optional[int]] = mapped_column(ForeignKey("users.id"))

    # Для QR-кода (уникальный токен)
    qr_token: Mapped[str] = mapped_column(String(64), unique=True, nullable=False, index=True)

    # Дополнительные данные (например, цель визита)
    metadata: Mapped[Optional[dict]] = mapped_column(JSON)

    # Связи
    patient = relationship("Patient", back_populates="queue_tickets", lazy="selectin")
    service_point = relationship("ServicePoint", back_populates="queue_tickets", lazy="selectin")
    session = relationship("QueueSession", back_populates="tickets", lazy="selectin")
    served_by_user = relationship("User", lazy="selectin")
    route_step = relationship("PmoRouteStep", lazy="selectin")

    @property
    def wait_time_minutes(self) -> Optional[int]:
        """Время ожидания в очереди (от выдачи до вызова)."""
        if not self.called_at:
            return None
        delta = self.called_at - self.issued_at
        return int(delta.total_seconds() / 60)

    @property
    def service_time_minutes(self) -> Optional[int]:
        """Время обслуживания."""
        if not self.service_started_at or not self.completed_at:
            return None
        delta = self.completed_at - self.service_started_at
        return int(delta.total_seconds() / 60)

    def __repr__(self) -> str:
        return f"<QueueTicket {self.ticket_number} status={self.status.value}>"
```
### backend/app/models/reference.py

```python
from typing import Optional
from sqlalchemy import String, Text, Integer, Boolean, Table, Column, ForeignKey, JSON
from sqlalchemy.orm import Mapped, mapped_column, relationship
from app.models.base import Base, TimestampMixin


# Связь M2M: Профессия ↔ Вредный фактор
profession_harmful_factor = Table(
    "profession_harmful_factor",
    Base.metadata,
    Column("profession_id", ForeignKey("professions.id"), primary_key=True),
    Column("harmful_factor_id", ForeignKey("harmful_factors.id"), primary_key=True),
)


class HarmfulFactor(Base, TimestampMixin):
    """Вредный/опасный производственный фактор (по Приказу 29н)."""
    __tablename__ = "harmful_factors"

    id: Mapped[int] = mapped_column(primary_key=True)
    code: Mapped[str] = mapped_column(String(20), unique=True, nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(300), nullable=False)
    description: Mapped[Optional[str]] = mapped_column(Text)

    professions = relationship(
        "Profession",
        secondary=profession_harmful_factor,
        back_populates="harmful_factors",
        lazy="selectin",
    )

    def __repr__(self) -> str:
        return f"<HarmfulFactor {self.code} {self.name}>"


class Profession(Base, TimestampMixin):
    """Профессия/должность (по штатному расписанию предприятия)."""
    __tablename__ = "professions"

    id: Mapped[int] = mapped_column(primary_key=True)
    code: Mapped[str] = mapped_column(String(50), unique=True, nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(200), nullable=False)

    harmful_factors = relationship(
        "HarmfulFactor",
        secondary=profession_harmful_factor,
        back_populates="professions",
        lazy="selectin",
    )

    def __repr__(self) -> str:
        return f"<Profession {self.code} {self.name}>"


class ResearchType(Base, TimestampMixin):
    """
    Справочник типов исследований (лабораторных, функциональных, инструментальных).
    
    Содержит метаданные для умной очереди:
    - order_priority: базовый приоритет порядка (чем меньше, тем раньше)
    - avg_duration_minutes: средняя длительность
    - requires_fasting: требует натощак
    - dependencies: какие исследования должны быть выполнены ДО этого
    """
    __tablename__ = "research_types"

    id: Mapped[int] = mapped_column(primary_key=True)
    code: Mapped[str] = mapped_column(String(50), unique=True, nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    category: Mapped[str] = mapped_column(String(50), nullable=False)  # "lab", "fd", "imaging"

    # Для умной очереди
    order_priority: Mapped[int] = mapped_column(Integer, default=100)  # 1-100, меньше = раньше
    avg_duration_minutes: Mapped[int] = mapped_column(Integer, default=15)
    requires_fasting: Mapped[bool] = mapped_column(Boolean, default=False)

    # Зависимости: какие исследования должны быть выполнены ДО этого
    # Пример: ["blood_general", "blood_biochemistry"] для "ekg"
    dependencies: Mapped[Optional[list]] = mapped_column(JSON, default=list)

    # Связь с точкой обслуживания (какая точка обслуживает этот тип)
    service_point_role: Mapped[str] = mapped_column(String(50), nullable=False)

    is_active: Mapped[bool] = mapped_column(Boolean, default=True)

    def __repr__(self) -> str:
        return f"<ResearchType {self.code} {self.name}>"


class DoctorRole(Base, TimestampMixin):
    """
    Справочник ролей врачей (специалистов).
    
    Содержит метаданные для умной очереди:
    - order_priority: базовый приоритет порядка
    - avg_duration_minutes: средняя длительность приёма
    - dependencies: какие исследования/врачи должны быть ДО этого
    """
    __tablename__ = "doctor_roles"

    id: Mapped[int] = mapped_column(primary_key=True)
    code: Mapped[str] = mapped_column(String(50), unique=True, nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(200), nullable=False)

    # Для умной очереди
    order_priority: Mapped[int] = mapped_column(Integer, default=100)
    avg_duration_minutes: Mapped[int] = mapped_column(Integer, default=10)

    # Зависимости: какие исследования/врачи должны быть ДО этого
    # Пример: ["blood_general", "ekg"] для "occupational_doctor"
    dependencies: Mapped[Optional[list]] = mapped_column(JSON, default=list)

    # Связь с точкой обслуживания
    service_point_role: Mapped[str] = mapped_column(String(50), nullable=False)

    is_active: Mapped[bool] = mapped_column(Boolean, default=True)

    def __repr__(self) -> str:
        return f"<DoctorRole {self.code} {self.name}>"
```
### backend/app/models/research_result.py

```python
import enum
from datetime import datetime, date
from typing import Optional
from sqlalchemy import (
    String, Integer, DateTime, Date, Text, Boolean, Enum,
    ForeignKey, JSON, Float,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship
from app.models.base import Base, TimestampMixin


class ResearchStatus(str, enum.Enum):
    ORDERED = "ordered"           # Назначено
    COLLECTED = "collected"       # Биоматериал собран
    IN_PROGRESS = "in_progress"   # В процессе исследования
    COMPLETED = "completed"       # Результат получен
    CANCELLED = "cancelled"       # Отменено


class ResultValueType(str, enum.Enum):
    NUMERIC = "numeric"           # Числовое значение
    TEXT = "text"                 # Текстовое значение
    CODED = "coded"               # Кодированное значение (из справочника)
    FILE = "file"                 # Файл (например, ЭКГ в формате PDF)


class LabTestOrder(Base, TimestampMixin):
    """
    Заказ на лабораторное исследование (п. 13 ТЗ).
    """
    __tablename__ = "lab_test_orders"

    id: Mapped[int] = mapped_column(primary_key=True)
    patient_id: Mapped[int] = mapped_column(
        ForeignKey("patients.id"), nullable=False, index=True
    )
    research_code: Mapped[str] = mapped_column(String(50), nullable=False, index=True)
    
    # Связь с маршрутом ПМО (если заказ в рамках ПМО)
    route_step_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("pmo_route_steps.id"), index=True
    )

    # Кто назначил
    ordered_by_user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id"), nullable=False
    )

    status: Mapped[ResearchStatus] = mapped_column(
        Enum(ResearchStatus, name="research_status", native_enum=False),
        nullable=False,
        default=ResearchStatus.ORDERED,
    )

    ordered_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    collected_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    completed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))

    # Штрих-код биоматериала
    barcode: Mapped[Optional[str]] = mapped_column(String(100), unique=True, index=True)

    # Дополнительные данные (например, требования к подготовке)
    metadata: Mapped[Optional[dict]] = mapped_column(JSON)

    # Связи
    patient = relationship("Patient", lazy="selectin")
    ordered_by_user = relationship("User", lazy="selectin")
    route_step = relationship("PmoRouteStep", lazy="selectin")
    results = relationship("LabTestResult", back_populates="order", lazy="selectin")

    def __repr__(self) -> str:
        return f"<LabTestOrder {self.id} {self.research_code} status={self.status.value}>"


class LabTestResult(Base, TimestampMixin):
    """
    Результат лабораторного исследования (п. 13 ТЗ).
    Один заказ может иметь несколько результатов (например, биохимия: глюкоза, холестерин и т.д.).
    """
    __tablename__ = "lab_test_results"

    id: Mapped[int] = mapped_column(primary_key=True)
    order_id: Mapped[int] = mapped_column(
        ForeignKey("lab_test_orders.id"), nullable=False, index=True
    )

    # Код показателя (например, "glucose", "cholesterol")
    indicator_code: Mapped[str] = mapped_column(String(50), nullable=False)
    indicator_name: Mapped[str] = mapped_column(String(200), nullable=False)

    # Тип значения
    value_type: Mapped[ResultValueType] = mapped_column(
        Enum(ResultValueType, name="result_value_type", native_enum=False),
        nullable=False,
        default=ResultValueType.NUMERIC,
    )

    # Значение
    value_numeric: Mapped[Optional[float]] = mapped_column(Float)
    value_text: Mapped[Optional[str]] = mapped_column(Text)
    value_coded: Mapped[Optional[str]] = mapped_column(String(100))

    # Единицы измерения
    unit: Mapped[Optional[str]] = mapped_column(String(50))

    # Референсные значения
    ref_min: Mapped[Optional[float]] = mapped_column(Float)
    ref_max: Mapped[Optional[float]] = mapped_column(Float)
    ref_text: Mapped[Optional[str]] = mapped_column(Text)  # Для нечисловых референсов

    # Патология
    is_pathological: Mapped[bool] = mapped_column(Boolean, default=False, index=True)
    pathological_flag: Mapped[Optional[str]] = mapped_column(String(20))  # "H" (high), "L" (low), "A" (abnormal)

    # Дата выполнения
    performed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)

    # Кто выполнил
    performed_by: Mapped[Optional[str]] = mapped_column(String(200))

    # Связи
    order = relationship("LabTestOrder", back_populates="results", lazy="selectin")

    @property
    def is_normal(self) -> bool:
        """Проверяет, находится ли значение в норме."""
        if self.value_type != ResultValueType.NUMERIC:
            return True
        if self.value_numeric is None:
            return True
        if self.ref_min is not None and self.value_numeric < self.ref_min:
            return False
        if self.ref_max is not None and self.value_numeric > self.ref_max:
            return False
        return True

    def __repr__(self) -> str:
        return f"<LabTestResult {self.indicator_code}={self.value_numeric} {self.unit}>"


class FunctionalResearchResult(Base, TimestampMixin):
    """
    Результат функционального исследования (ЭКГ, спирометрия, аудиометрия).
    """
    __tablename__ = "functional_research_results"

    id: Mapped[int] = mapped_column(primary_key=True)
    patient_id: Mapped[int] = mapped_column(
        ForeignKey("patients.id"), nullable=False, index=True
    )
    research_code: Mapped[str] = mapped_column(String(50), nullable=False, index=True)

    # Связь с маршрутом ПМО
    route_step_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("pmo_route_steps.id"), index=True
    )

    # Кто провёл исследование
    performed_by_user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id"), nullable=False
    )

    # Дата исследования
    performed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)

    # Структурированные данные (например, параметры ЭКГ: ЧСС, интервалы)
    structured_data: Mapped[Optional[dict]] = mapped_column(JSON)

    # Текстовое заключение
    conclusion: Mapped[Optional[str]] = mapped_column(Text)

    # Файл исследования (например, PDF с ЭКГ)
    file_path: Mapped[Optional[str]] = mapped_column(String(500))
    file_type: Mapped[Optional[str]] = mapped_column(String(50))  # "pdf", "dicom", "xml"

    # Связи
    patient = relationship("Patient", lazy="selectin")
    performed_by_user = relationship("User", lazy="selectin")
    route_step = relationship("PmoRouteStep", lazy="selectin")

    def __repr__(self) -> str:
        return f"<FunctionalResearchResult {self.id} {self.research_code}>"
```
### backend/app/models/risk_assessment.py

```python
import enum
from datetime import datetime, date
from typing import Optional
from sqlalchemy import (
    String, Integer, DateTime, Date, Text, Boolean, Enum,
    ForeignKey, JSON, Float, Index,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship
from app.models.base import Base, TimestampMixin


class RiskCategory(str, enum.Enum):
    LOW = "low"           # 🟢 Низкий риск
    MEDIUM = "medium"     # 🟡 Средний риск
    HIGH = "high"         # 🔴 Высокий риск


class RiskRuleSet(Base, TimestampMixin):
    """
    Набор правил стратификации риска (п. 23 ТЗ).
    Версионируемый: при изменении правил создаётся новая версия.
    """
    __tablename__ = "risk_rule_sets"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    version: Mapped[str] = mapped_column(String(50), nullable=False)  # "1.0", "2.1"
    description: Mapped[Optional[str]] = mapped_column(Text)
    
    is_active: Mapped[bool] = mapped_column(Boolean, default=False, index=True)
    
    # Кто утвердил
    approved_by_user_id: Mapped[Optional[int]] = mapped_column(ForeignKey("users.id"))
    approved_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))

    # Связи
    rules = relationship("RiskRule", back_populates="rule_set", lazy="selectin", cascade="all, delete-orphan")
    approved_by_user = relationship("User", lazy="selectin")

    __table_args__ = (
        Index("idx_rule_set_version", "name", "version", unique=True),
    )

    def __repr__(self) -> str:
        return f"<RiskRuleSet {self.name} v{self.version}>"


class RiskRule(Base, TimestampMixin):
    """
    Отдельное правило стратификации.
    Условие хранится в JSON-формате для гибкости.
    
    Пример условия:
    {
      "field": "vital_signs.systolic_bp",
      "operator": ">",
      "value": 140,
      "logic": "OR"
    }
    
    Пример сложного условия:
    {
      "logic": "AND",
      "conditions": [
        {"field": "vital_signs.systolic_bp", "operator": ">", "value": 140},
        {"field": "vital_signs.diastolic_bp", "operator": ">", "value": 90}
      ]
    }
    """
    __tablename__ = "risk_rules"

    id: Mapped[int] = mapped_column(primary_key=True)
    rule_set_id: Mapped[int] = mapped_column(
        ForeignKey("risk_rule_sets.id"), nullable=False, index=True
    )

    name: Mapped[str] = mapped_column(String(200), nullable=False)
    description: Mapped[Optional[str]] = mapped_column(Text)

    # Категория риска, которую присваивает это правило
    risk_category: Mapped[RiskCategory] = mapped_column(
        Enum(RiskCategory, name="risk_category", native_enum=False),
        nullable=False,
    )

    # Вес правила (для приоритизации, если сработало несколько правил)
    weight: Mapped[int] = mapped_column(Integer, default=1)

    # JSON-условие
    condition: Mapped[dict] = mapped_column(JSON, nullable=False)

    is_active: Mapped[bool] = mapped_column(Boolean, default=True)

    # Связи
    rule_set = relationship("RiskRuleSet", back_populates="rules", lazy="selectin")

    def __repr__(self) -> str:
        return f"<RiskRule {self.id} {self.name} → {self.risk_category.value}>"


class PatientRiskAssessment(Base, TimestampMixin):
    """
    Результат оценки риска для пациента.
    Обновляется при каждом ПМО или по расписанию.
    """
    __tablename__ = "patient_risk_assessments"

    id: Mapped[int] = mapped_column(primary_key=True)
    patient_id: Mapped[int] = mapped_column(
        ForeignKey("patients.id"), nullable=False, index=True
    )

    # Используемый набор правил
    rule_set_id: Mapped[int] = mapped_column(
        ForeignKey("risk_rule_sets.id"), nullable=False
    )

    # Итоговая категория риска (максимальная из сработавших правил)
    risk_category: Mapped[RiskCategory] = mapped_column(
        Enum(RiskCategory, name="patient_risk_category", native_enum=False),
        nullable=False,
        index=True,
    )

    # Детали: какие правила сработали
    triggered_rules: Mapped[list] = mapped_column(JSON, default=list)
    # Пример: [
    #   {"rule_id": 1, "rule_name": "АГ 2 степени", "category": "high", "reason": "АД 160/95"},
    #   {"rule_id": 3, "rule_name": "Ожирение", "category": "medium", "reason": "ИМТ 32"}
    # ]

    # Дата оценки
    assessed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)

    # Связь с ПМО (если оценка сделана в рамках ПМО)
    case_id: Mapped[Optional[int]] = mapped_column(ForeignKey("pmo_cases.id"), index=True)

    # Связи
    patient = relationship("Patient", lazy="selectin")
    rule_set = relationship("RiskRuleSet", lazy="selectin")
    case = relationship("PmoCase", lazy="selectin")

    __table_args__ = (
        Index("idx_patient_risk_date", "patient_id", "assessed_at"),
    )

    def __repr__(self) -> str:
        return f"<PatientRiskAssessment patient={self.patient_id} risk={self.risk_category.value}>"
```
### backend/app/models/user.py

```python
import enum
from typing import Optional
from sqlalchemy import String, Boolean, Enum, ForeignKey
from sqlalchemy.orm import Mapped, mapped_column, relationship
from app.models.base import Base, TimestampMixin


class UserRole(str, enum.Enum):
    """
    Роли пользователей (п. 28 ТЗ).
    Строковые значения — для удобства в БД и API.
    """
    SYSTEM_ADMIN = "system_admin"                 # Системный администратор
    REGISTRAR = "registrar"                       # Регистратор
    QUEUE_OPERATOR = "queue_operator"             # Оператор электронной очереди
    NURSE = "nurse"                               # Медицинская сестра
    DOCTOR = "doctor"                             # Врач
    OCCUPATIONAL_DOCTOR = "occupational_doctor"   # Врач-профпатолог
    DEPARTMENT_HEAD = "department_head"           # Заведующий подразделением
    LAB_SPECIALIST = "lab_specialist"             # Лаборатория
    FD_SPECIALIST = "fd_specialist"               # Функциональная диагностика
    OKK = "okk"                                   # Отдел контроля качества
    STATISTICIAN = "statistician"                 # Статистик
    CMT_HEAD = "cmt_head"                         # Руководитель ЦМТ
    INTEGRATION_ADMIN = "integration_admin"       # Администратор интеграции
    CHIEF_DOCTOR = "chief_doctor"                 # Главный врач


class User(Base, TimestampMixin):
    """
    Учётная запись пользователя системы (п. 27-28 ТЗ).
    Связана с Patient, если пользователь — медработник, который сам является пациентом.
    """
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(primary_key=True)
    login: Mapped[str] = mapped_column(String(50), unique=True, nullable=False, index=True)
    email: Mapped[Optional[str]] = mapped_column(String(100), unique=True, index=True)

    # Имя для отображения в интерфейсе
    display_name: Mapped[str] = mapped_column(String(200), nullable=False)

    # Безопасность
    hashed_password: Mapped[str] = mapped_column(String(200), nullable=False)
    role: Mapped[UserRole] = mapped_column(
        Enum(UserRole, name="user_role", native_enum=False),
        nullable=False,
        index=True,
    )
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)

    # Опциональная связь с медработником (ФИО, должность, подразделение)
    # Для журналирования: кто именно подписал документ
    employee_position: Mapped[Optional[str]] = mapped_column(String(200))
    employee_department: Mapped[Optional[str]] = mapped_column(String(200))

    # Опциональная связь с пациентом (если пользователь — пациент с ЛК)
    patient_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("patients.id"), unique=True, index=True
    )

    # Связи
    patient = relationship("Patient", lazy="selectin")

    def __repr__(self) -> str:
        return f"<User {self.login} role={self.role.value}>"
```
### backend/app/models/__init__.py

```python
from app.models.base import Base
from app.models.enterprise import Enterprise
from app.models.patient import Patient
from app.models.employee import Employee
from app.models.user import User, UserRole
from app.models.reference import HarmfulFactor, Profession, ResearchType, DoctorRole
from app.models.pmo import (
    PmoProgram, PmoProgramRule, PmoCase, PmoRouteStep,
    PmoCaseStatus, RouteStepStatus,
)
from app.models.queue import (
    ServicePoint, QueueSession, QueueTicket,
    ServicePointType, TicketStatus, TicketPriority,
)
from app.models.device import KioskDevice
from app.models.medical_record import MedicalRecord, VitalSigns, FormTemplate
from app.models.research_result import (
    LabTestOrder, LabTestResult, FunctionalResearchResult,
    ResearchStatus, ResultValueType,
)
from app.models.conclusion import PmoConclusion, EcpIntegrationLog, FitnessCategory, EcpLogStatus
from app.models.risk_assessment import (
    RiskRuleSet, RiskRule, PatientRiskAssessment, RiskCategory,
)

__all__ = [
    "Base", "Enterprise", "Patient", "Employee", "User", "UserRole",
    "HarmfulFactor", "Profession", "ResearchType", "DoctorRole",
    "PmoProgram", "PmoProgramRule", "PmoCase", "PmoRouteStep",
    "PmoCaseStatus", "RouteStepStatus",
    "ServicePoint", "QueueSession", "QueueTicket",
    "ServicePointType", "TicketStatus", "TicketPriority",
    "KioskDevice",
    "MedicalRecord", "VitalSigns", "FormTemplate",
    "LabTestOrder", "LabTestResult", "FunctionalResearchResult",
    "ResearchStatus", "ResultValueType", "PmoConclusion", "EcpIntegrationLog",
    "FitnessCategory", "EcpLogStatus","RiskRuleSet", "RiskRule", 
    "PatientRiskAssessment", "RiskCategory",
]
```
### backend/app/schemas/auth.py

```python
from pydantic import BaseModel, Field


class LoginRequest(BaseModel):
    login: str = Field(..., min_length=3, max_length=50)
    password: str = Field(..., min_length=6)


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_in: int = Field(description="Срок жизни токена в секундах")


class TokenPayload(BaseModel):
    sub: str          # login
    role: str
    user_id: int
```
### backend/app/schemas/bi.py

```python
from datetime import date
from typing import Optional
from pydantic import BaseModel


class ExecutiveDashboardResponse(BaseModel):
    date: str
    pmo: dict
    queue: dict
    avg_wait_minutes: int
    avg_pmo_minutes: int
    max_queue: dict


class EnterpriseAnalyticsRequest(BaseModel):
    start_date: Optional[date] = None
    end_date: Optional[date] = None


class EnterpriseAnalyticsResponse(BaseModel):
    enterprise_id: int
    period: dict
    total_examined: int
    completed_pmo: int
    diseases_detected: int
    risk_distribution: dict


class RiskRuleCreate(BaseModel):
    name: str
    description: Optional[str] = None
    risk_category: str
    weight: int = 1
    condition: dict


class RiskRuleRead(BaseModel):
    model_config = {"from_attributes": True}

    id: int
    name: str
    description: Optional[str]
    risk_category: str
    weight: int
    condition: dict
    is_active: bool


class RiskRuleSetCreate(BaseModel):
    name: str
    version: str
    description: Optional[str] = None


class RiskRuleSetRead(BaseModel):
    model_config = {"from_attributes": True}

    id: int
    name: str
    version: str
    description: Optional[str]
    is_active: bool
    rules: list[RiskRuleRead] = []


class PatientRiskAssessmentRead(BaseModel):
    model_config = {"from_attributes": True}

    patient_id: int
    patient_name: str
    risk_category: str
    triggered_rules_count: int
    assessed_at: str
    triggered_rules: list[dict]
```
### backend/app/schemas/enterprise.py

```python
from datetime import date, datetime
from typing import Optional
from pydantic import BaseModel, Field, ConfigDict


class EnterpriseBase(BaseModel):
    name: str = Field(..., min_length=1, max_length=255)
    short_name: Optional[str] = Field(None, max_length=100)
    inn: str = Field(..., min_length=10, max_length=12)
    kpp: Optional[str] = Field(None, max_length=9)
    ogrn: Optional[str] = Field(None, max_length=15)
    legal_address: Optional[str] = None
    actual_address: Optional[str] = None
    contact_person: Optional[str] = Field(None, max_length=200)
    phone: Optional[str] = Field(None, max_length=50)
    email: Optional[str] = Field(None, max_length=100)
    contract_number: Optional[str] = Field(None, max_length=100)
    contract_date_end: Optional[date] = None
    employees_count: Optional[int] = Field(None, ge=0)


class EnterpriseCreate(EnterpriseBase):
    pass


class EnterpriseRead(EnterpriseBase):
    model_config = ConfigDict(from_attributes=True)

    id: int
    created_at: datetime
    updated_at: datetime
```
### backend/app/schemas/import_api.py

```python
from typing import Optional
from pydantic import BaseModel, Field


class ColumnMappingItem(BaseModel):
    file_column: str = Field(..., description="Имя колонки в файле")
    system_field: str = Field(..., description="Имя поля системы")


class ImportRequest(BaseModel):
    column_mapping: list[ColumnMappingItem] = Field(
        ...,
        description="Маппинг колонок файла к полям системы",
        min_length=1,
    )
    on_duplicate: str = Field(
        default="skip",
        description="Действие при дубле: 'skip' | 'flag' | 'update'",
    )


class ImportResponse(BaseModel):
    total_rows: int
    created: int
    updated: int
    duplicates: int
    errors: int
    rows: list[dict]
```
### backend/app/schemas/medical_record.py

```python
from datetime import date, datetime
from typing import Optional, Any
from pydantic import BaseModel, ConfigDict, Field


class VitalSignsCreate(BaseModel):
    patient_id: int
    record_date: date
    height_cm: Optional[float] = None
    weight_kg: Optional[float] = None
    waist_cm: Optional[float] = None
    systolic_bp: Optional[int] = None
    diastolic_bp: Optional[int] = None
    heart_rate: Optional[int] = None
    spo2: Optional[int] = None


class VitalSignsRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    patient_id: int
    record_date: date
    height_cm: Optional[float]
    weight_kg: Optional[float]
    waist_cm: Optional[float]
    systolic_bp: Optional[int]
    diastolic_bp: Optional[int]
    heart_rate: Optional[int]
    spo2: Optional[int]
    bmi: Optional[float]
    created_at: datetime


class FormFieldSchema(BaseModel):
    """Схема одного поля формы."""
    id: str
    type: str  # "text", "textarea", "number", "select", "checkbox", "group", "date"
    label: str
    required: bool = False
    placeholder: Optional[str] = None
    unit: Optional[str] = None
    options: Optional[list[str]] = None  # Для select
    fields: Optional[list["FormFieldSchema"]] = None  # Для group (рекурсивно)


class FormTemplateCreate(BaseModel):
    name: str = Field(..., max_length=200)
    description: Optional[str] = None
    doctor_role: str = Field(..., max_length=50)
    fields_schema: list[dict] = Field(..., min_length=1)
    is_active: bool = True


class FormTemplateUpdate(BaseModel):
    name: Optional[str] = None
    description: Optional[str] = None
    fields_schema: Optional[list[dict]] = None
    is_active: Optional[bool] = None


class FormTemplateRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    description: Optional[str]
    doctor_role: str
    fields_schema: list[dict]
    is_active: bool
    created_at: datetime
    updated_at: datetime


class MedicalRecordCreate(BaseModel):
    patient_id: int
    doctor_role: str
    examination_date: date
    route_step_id: Optional[int] = None
    form_template_id: Optional[int] = None
    examination_data: Optional[dict] = None
    complaints: Optional[str] = None
    anamnesis: Optional[str] = None
    diagnosis: Optional[str] = None
    recommendations: Optional[str] = None
    vital_signs: Optional[VitalSignsCreate] = None


class MedicalRecordRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    patient_id: int
    doctor_user_id: int
    doctor_role: str
    examination_date: date
    route_step_id: Optional[int]
    form_template_id: Optional[int]
    examination_data: Optional[dict]
    complaints: Optional[str]
    anamnesis: Optional[str]
    diagnosis: Optional[str]
    recommendations: Optional[str]
    created_at: datetime
    updated_at: datetime

    # Вложенные данные
    doctor_name: Optional[str] = None
    vital_signs: list[VitalSignsRead] = []


class MedicalHistoryResponse(BaseModel):
    """История осмотров пациента с динамикой показателей."""
    patient_id: int
    records: list[MedicalRecordRead]
    vital_signs_history: list[VitalSignsRead]
    
    # Динамика основных показателей
    dynamics: dict = Field(default_factory=dict)
    # Пример:
    # {
    #   "systolic_bp": [132, 148, 156],
    #   "diastolic_bp": [80, 92, 94],
    #   "weight_kg": [91, 96, 101],
    #   "bmi": [27.5, 29.0, 30.5]
    # }
```
### backend/app/schemas/pmo.py

```python
from datetime import date, datetime
from typing import Optional
from pydantic import BaseModel, ConfigDict, Field

from app.models.pmo import PmoCaseStatus, RouteStepStatus


class PmoProgramCreate(BaseModel):
    enterprise_id: int
    name: str = Field(..., max_length=200)
    year: int
    is_active: bool = True
    notes: Optional[str] = None


class PmoProgramRuleCreate(BaseModel):
    profession_id: int
    doctors_required: list[str]
    researches_required: list[str]


class PmoProgramRuleRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    profession_id: int
    doctors_required: list
    researches_required: list


class PmoProgramRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    enterprise_id: int
    name: str
    year: int
    is_active: bool
    notes: Optional[str]
    rules: list[PmoProgramRuleRead] = []
    created_at: datetime


class PmoRouteStepRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    step_order: int
    step_type: str
    specialist_role: str
    cabinet: Optional[str]
    status: RouteStepStatus
    started_at: Optional[datetime]
    completed_at: Optional[datetime]


class PmoCaseRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    employee_id: int
    program_id: int
    status: PmoCaseStatus
    planned_date: Optional[date]
    started_at: Optional[datetime]
    completed_at: Optional[datetime]
    route_steps: list[PmoRouteStepRead] = []
    progress: dict = Field(default_factory=dict)


class PmoCaseCreate(BaseModel):
    employee_id: int
    program_id: int
    planned_date: Optional[date] = None
```
### backend/app/schemas/queue.py

```python
from datetime import datetime
from typing import Optional
from pydantic import BaseModel, ConfigDict, Field

from app.models.queue import (
    TicketStatus, TicketPriority, ServicePointType,
)


class ServicePointCreate(BaseModel):
    name: str = Field(..., max_length=200)
    cabinet_number: Optional[str] = Field(None, max_length=50)
    point_type: ServicePointType
    specialist_role: str = Field(..., max_length=50)
    floor: Optional[str] = None
    building: Optional[str] = None
    avg_service_time_minutes: int = 10


class ServicePointRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    cabinet_number: Optional[str]
    point_type: ServicePointType
    specialist_role: str
    floor: Optional[str]
    building: Optional[str]
    is_active: bool
    avg_service_time_minutes: int


class TicketIssueRequest(BaseModel):
    patient_id: int
    service_point_id: int
    priority: TicketPriority = TicketPriority.NORMAL
    route_step_id: Optional[int] = None
    metadata: Optional[dict] = None


class QueueTicketRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    ticket_number: str
    prefix: str
    patient_id: int
    service_point_id: Optional[int]
    status: TicketStatus
    priority: TicketPriority
    issued_at: datetime
    called_at: Optional[datetime]
    service_started_at: Optional[datetime]
    completed_at: Optional[datetime]
    wait_time_minutes: Optional[int]
    service_time_minutes: Optional[int]
    qr_token: str


class QueueTicketShort(BaseModel):
    """Для табло — минимум полей."""
    ticket_number: str
    cabinet: Optional[str] = None
    priority: str


class QueueStateResponse(BaseModel):
    waiting_count: int
    called_count: int
    waiting_tickets: list[QueueTicketShort]
    called_tickets: list[QueueTicketShort]
    avg_wait_minutes: int


class KioskTicketResponse(BaseModel):
    """Ответ киоску после выдачи талона."""
    ticket_id: int
    ticket_number: str
    cabinet: Optional[str]
    floor: Optional[str]
    position_in_queue: int
    qr_token: str
    estimated_wait_minutes: int
```
### backend/app/schemas/research.py

```python
from datetime import datetime
from typing import Optional
from pydantic import BaseModel, ConfigDict


class LabTestOrderCreate(BaseModel):
    patient_id: int
    research_code: str
    route_step_id: Optional[int] = None
    metadata: Optional[dict] = None


class LabTestResultRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    indicator_code: str
    indicator_name: str
    value_type: str
    value_numeric: Optional[float]
    value_text: Optional[str]
    unit: Optional[str]
    ref_min: Optional[float]
    ref_max: Optional[float]
    is_pathological: bool
    pathological_flag: Optional[str]
    performed_at: datetime


class LabTestOrderRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    research_code: str
    status: str
    ordered_at: datetime
    completed_at: Optional[datetime]
    barcode: Optional[str]
    results: list[LabTestResultRead] = []


class FunctionalResearchResultCreate(BaseModel):
    patient_id: int
    research_code: str
    structured_data: Optional[dict] = None
    conclusion: Optional[str] = None
    route_step_id: Optional[int] = None


class FunctionalResearchResultRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    research_code: str
    performed_at: datetime
    structured_data: Optional[dict]
    conclusion: Optional[str]
    file_path: Optional[str]
```
### backend/app/schemas/routing.py

```python
from typing import Optional
from pydantic import BaseModel


class ResearchTypeCreate(BaseModel):
    code: str
    name: str
    category: str
    order_priority: int = 100
    avg_duration_minutes: int = 15
    requires_fasting: bool = False
    dependencies: list[str] = []
    service_point_role: str


class ResearchTypeRead(BaseModel):
    model_config = {"from_attributes": True}

    id: int
    code: str
    name: str
    category: str
    order_priority: int
    avg_duration_minutes: int
    requires_fasting: bool
    dependencies: list[str]
    service_point_role: str
    is_active: bool


class DoctorRoleCreate(BaseModel):
    code: str
    name: str
    order_priority: int = 100
    avg_duration_minutes: int = 10
    dependencies: list[str] = []
    service_point_role: str


class DoctorRoleRead(BaseModel):
    model_config = {"from_attributes": True}

    id: int
    code: str
    name: str
    order_priority: int
    avg_duration_minutes: int
    dependencies: list[str]
    service_point_role: str
    is_active: bool


class NextStepRecommendation(BaseModel):
    step_id: int
    step_type: str
    specialist_role: str
    cabinet: Optional[str]
    floor: Optional[str]
    waiting_count: int
    estimated_wait_minutes: int
    priority: int


class RouteProgress(BaseModel):
    total_steps: int
    completed_steps: int
    pending_steps: int
    status_color: str
    estimated_completion_minutes: int
    issues: list[dict]
```
### backend/app/schemas/user.py

```python
from datetime import datetime
from typing import Optional
from pydantic import BaseModel, EmailStr, Field, ConfigDict

from app.models.user import UserRole


class UserBase(BaseModel):
    login: str = Field(..., min_length=3, max_length=50)
    email: Optional[EmailStr] = None
    display_name: str = Field(..., min_length=1, max_length=200)
    role: UserRole
    is_active: bool = True
    employee_position: Optional[str] = None
    employee_department: Optional[str] = None


class UserCreate(UserBase):
    """Схема для создания пользователя (с паролем)."""
    password: str = Field(..., min_length=6, max_length=100)


class UserUpdate(BaseModel):
    """Схема для обновления (все поля опциональны)."""
    email: Optional[EmailStr] = None
    display_name: Optional[str] = None
    role: Optional[UserRole] = None
    is_active: Optional[bool] = None
    employee_position: Optional[str] = None
    employee_department: Optional[str] = None
    password: Optional[str] = Field(None, min_length=6, max_length=100)


class UserRead(UserBase):
    """Схема для чтения (без пароля)."""
    model_config = ConfigDict(from_attributes=True)

    id: int
    created_at: datetime
    updated_at: datetime
```
### backend/app/services/bi_service.py

```python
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
```
### backend/app/services/conclusion_service.py

```python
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
```
### backend/app/services/duplicate_detector.py

```python
"""
Алгоритм поиска дублей пациентов (п. 5 ТЗ).

Логика:
1. Точное совпадение СНИЛС → 100% дубль
2. Совпадение ФИО (fuzzy > 90%) + дата рождения → вероятный дубль
3. Совпадение телефона + ФИО → возможный дубль
"""
from dataclasses import dataclass
from typing import Optional
from rapidfuzz import fuzz


@dataclass
class DuplicateMatch:
    patient_id: int
    full_name: str
    score: float  # 0-100
    reason: str   # причина совпадения


def normalize_name(name: Optional[str]) -> str:
    """Приводит ФИО к единому виду для сравнения."""
    if not name:
        return ""
    return " ".join(name.strip().lower().split())


def normalize_snils(snils: Optional[str]) -> Optional[str]:
    """Убирает пробелы и дефисы из СНИЛС."""
    if not snils:
        return None
    return "".join(c for c in snils if c.isdigit())


def calculate_name_similarity(name1: str, name2: str) -> float:
    """
    Рассчитывает коэффициент похожести ФИО (0-100).
    Использует token_sort_ratio — не чувствителен к порядку слов.
    """
    n1 = normalize_name(name1)
    n2 = normalize_name(name2)
    if not n1 or not n2:
        return 0.0
    return float(fuzz.token_sort_ratio(n1, n2))


def detect_duplicates(
    last_name: str,
    first_name: str,
    middle_name: Optional[str],
    birth_date,
    snils: Optional[str],
    phone: Optional[str],
    existing_patients: list,
) -> list[DuplicateMatch]:
    """
    Ищет потенциальные дубли среди существующих пациентов.

    Args:
        existing_patients: список объектов Patient из БД

    Returns:
        список DuplicateMatch, отсортированный по score (убывание)
    """
    matches: list[DuplicateMatch] = []
    norm_snils = normalize_snils(snils)
    new_full_name = " ".join(filter(None, [last_name, first_name, middle_name]))

    for patient in existing_patients:
        # 1. Точное совпадение СНИЛС — 100% дубль
        if norm_snils and normalize_snils(patient.snils) == norm_snils:
            matches.append(DuplicateMatch(
                patient_id=patient.id,
                full_name=patient.full_name,
                score=100.0,
                reason="Совпадение СНИЛС",
            ))
            continue

        # 2. ФИО + дата рождения
        existing_full_name = patient.full_name
        name_score = calculate_name_similarity(new_full_name, existing_full_name)

        if name_score >= 90 and patient.birth_date == birth_date:
            matches.append(DuplicateMatch(
                patient_id=patient.id,
                full_name=existing_full_name,
                score=name_score,
                reason=f"Похожее ФИО ({name_score:.0f}%) + совпадение ДР",
            ))
            continue

        # 3. ФИО + телефон
        if name_score >= 85 and phone and patient.phone and phone == patient.phone:
            matches.append(DuplicateMatch(
                patient_id=patient.id,
                full_name=existing_full_name,
                score=name_score,
                reason=f"Похожее ФИО ({name_score:.0f}%) + совпадение телефона",
            ))

    # Сортируем по уверенности
    matches.sort(key=lambda m: m.score, reverse=True)
    return matches
```
### backend/app/services/ecp_gateway.py

```python
"""
Интеграционный шлюз «МилаТех ↔ ЕЦП» (п. 19 ТЗ).

Реализует:
- Отправку данных
- Обработку ответов (принято / отклонено)
- Логику повторных попыток (Exponential Backoff)
"""
import httpx
from datetime import datetime, timezone, timedelta
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.conclusion import EcpIntegrationLog, EcpLogStatus
from app.core.config import settings


# URL Mock-сервера ЕЦП (для разработки). В продакшене заменится на реальный URL.
ECP_MOCK_URL = "http://localhost:8000/mock-ecp/receive"
# ECP_REAL_URL = "https://ecp.region.ru/api/v1/documents"


async def process_ecp_queue(db: AsyncSession, limit: int = 10):
    """
    Обрабатывает очередь сообщений, ожидающих отправки или повторной отправки.
    Должен вызываться фоновой задачей (Celery) каждые N минут.
    """
    now = datetime.now(timezone.utc)

    # Ищем логи со статусом CREATED или REJECTED/FAILED, у которых наступило время retry
    result = await db.execute(
        select(EcpIntegrationLog).where(
            EcpIntegrationLog.status.in_([EcpLogStatus.CREATED, EcpLogStatus.FAILED, EcpLogStatus.REJECTED]),
            (EcpIntegrationLog.next_retry_at.is_(None)) | (EcpIntegrationLog.next_retry_at <= now)
        ).order_by(EcpIntegrationLog.created_at.asc()).limit(limit)
    )
    logs = result.scalars().all()

    for log in logs:
        await _send_single_log(db, log)


async def _send_single_log(db: AsyncSession, log: EcpIntegrationLog):
    """Отправляет конкретный лог в ЕЦП."""
    log.status = EcpLogStatus.SENT
    log.retry_count += 1
    await db.commit()

    try:
        # Используем httpx для асинхронного HTTP-запроса
        async with httpx.AsyncClient(timeout=15.0) as client:
            response = await client.post(ECP_MOCK_URL, json=log.payload)
            
            log.ecp_raw_response = response.json() if response.headers.get("content-type") == "application/json" else {"text": response.text}
            log.ecp_response_code = str(response.status_code)

            if response.status_code == 200:
                resp_data = log.ecp_raw_response
                if resp_data.get("status") == "accepted":
                    log.status = EcpLogStatus.ACCEPTED
                    log.ecp_response_message = "Документ успешно принят ЕЦП"
                else:
                    log.status = EcpLogStatus.REJECTED
                    log.ecp_response_message = resp_data.get("error", "Отклонено ЕЦП")
                    _schedule_retry(log)
            else:
                log.status = EcpLogStatus.FAILED
                log.ecp_response_message = f"HTTP ошибка: {response.status_code}"
                _schedule_retry(log)

    except httpx.RequestError as exc:
        log.status = EcpLogStatus.FAILED
        log.ecp_response_message = f"Сетевая ошибка: {str(exc)}"
        _schedule_retry(log)
    except Exception as exc:
        log.status = EcpLogStatus.FAILED
        log.ecp_response_message = f"Неизвестная ошибка: {str(exc)}"
        _schedule_retry(log)

    await db.commit()


def _schedule_retry(log: EcpIntegrationLog):
    """
    Рассчитывает время следующей попытки по алгоритму Exponential Backoff.
    1-я попытка: через 5 мин, 2-я: через 15 мин, 3-я: через 1 час, далее: через 24 часа.
    Максимум 5 попыток.
    """
    if log.retry_count >= 5:
        log.ecp_response_message += " [ДОСТИГНУТ ЛИМИТ ПОПЫТОК. ТРЕБУЕТСЯ РУЧНОЕ ВМЕШАТЕЛЬСТВО]"
        return

    delays = [5, 15, 60, 1440, 1440]  # в минутах
    delay_minutes = delays[min(log.retry_count, len(delays) - 1)]
    
    log.next_retry_at = datetime.now(timezone.utc) + timedelta(minutes=delay_minutes)
```
### backend/app/services/form_template_service.py

```python
"""
Сервис управления шаблонами форм.

Позволяет администратору создавать и редактировать шаблоны
для разных специалистов (п. 15 ТЗ).
"""
from typing import Optional
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.medical_record import FormTemplate


async def get_template_for_role(
    db: AsyncSession,
    doctor_role: str,
) -> Optional[FormTemplate]:
    """
    Возвращает активный шаблон для указанной роли врача.
    Если шаблонов несколько — возвращает последний созданный.
    """
    result = await db.execute(
        select(FormTemplate)
        .where(
            FormTemplate.doctor_role == doctor_role,
            FormTemplate.is_active == True,
        )
        .order_by(FormTemplate.created_at.desc())
        .limit(1)
    )
    return result.scalar_one_or_none()


async def create_form_template(
    db: AsyncSession,
    data: dict,
) -> FormTemplate:
    """Создаёт новый шаблон формы."""
    template = FormTemplate(**data)
    db.add(template)
    await db.commit()
    await db.refresh(template)
    return template


async def update_form_template(
    db: AsyncSession,
    template_id: int,
    data: dict,
) -> FormTemplate:
    """Обновляет шаблон формы."""
    result = await db.execute(
        select(FormTemplate).where(FormTemplate.id == template_id)
    )
    template = result.scalar_one_or_none()
    if not template:
        raise ValueError(f"Шаблон {template_id} не найден")

    for field, value in data.items():
        setattr(template, field, value)

    await db.commit()
    await db.refresh(template)
    return template


async def list_form_templates(
    db: AsyncSession,
    doctor_role: Optional[str] = None,
) -> list[FormTemplate]:
    """Возвращает список шаблонов форм."""
    query = select(FormTemplate)
    if doctor_role:
        query = query.where(FormTemplate.doctor_role == doctor_role)
    
    result = await db.execute(query.order_by(FormTemplate.doctor_role, FormTemplate.name))
    return result.scalars().all()
```
### backend/app/services/import_service.py

```python
"""
Сервис импорта работников из XLSX/CSV (п. 4 ТЗ).

Поддерживает настраиваемый маппинг колонок:
администратор указывает, какая колонка файла соответствует какому полю системы.
"""
import io
from dataclasses import dataclass, field
from datetime import datetime, date
from typing import Optional
import pandas as pd
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.patient import Patient
from app.models.employee import Employee
from app.models.enterprise import Enterprise
from app.services.duplicate_detector import detect_duplicates


# Поля, которые можно маппить из файла
MAPPABLE_FIELDS = [
    "last_name", "first_name", "middle_name", "birth_date",
    "gender", "snils", "oms_policy", "phone",
    "tab_number", "department", "position", "workshop", "work_site",
]

REQUIRED_FIELDS = ["last_name", "first_name", "birth_date"]


@dataclass
class ImportRowResult:
    row_number: int
    status: str  # "created" | "updated" | "duplicate" | "error"
    patient_id: Optional[int] = None
    employee_id: Optional[int] = None
    message: str = ""
    duplicates: list = field(default_factory=list)


@dataclass
class ImportReport:
    total_rows: int
    created: int = 0
    updated: int = 0
    duplicates: int = 0
    errors: int = 0
    rows: list[ImportRowResult] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "total_rows": self.total_rows,
            "created": self.created,
            "updated": self.updated,
            "duplicates": self.duplicates,
            "errors": self.errors,
            "rows": [
                {
                    "row_number": r.row_number,
                    "status": r.status,
                    "patient_id": r.patient_id,
                    "employee_id": r.employee_id,
                    "message": r.message,
                    "duplicates": r.duplicates,
                }
                for r in self.rows
            ],
        }


def parse_date(value) -> Optional[date]:
    """Парсит дату из разных форматов."""
    if value is None or (isinstance(value, float) and pd.isna(value)):
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if isinstance(value, str):
        for fmt in ("%Y-%m-%d", "%d.%m.%Y", "%d/%m/%Y", "%d-%m-%Y"):
            try:
                return datetime.strptime(value.strip(), fmt).date()
            except ValueError:
                continue
    return None


def normalize_gender(value) -> str:
    """Приводит пол к единому виду M/F."""
    if not value:
        return ""
    v = str(value).strip().lower()
    if v in ("м", "m", "male", "муж", "мужской", "1"):
        return "M"
    if v in ("ж", "f", "female", "жен", "женский", "2"):
        return "F"
    return ""


async def import_employees_from_file(
    db: AsyncSession,
    enterprise_id: int,
    file_content: bytes,
    filename: str,
    column_mapping: dict[str, str],  # {"A": "last_name", "B": "first_name", ...}
    on_duplicate: str = "skip",  # "skip" | "flag" | "update"
) -> ImportReport:
    """
    Импортирует работников из XLSX/CSV.

    Args:
        column_mapping: маппинг колонок. Ключ — имя/индекс колонки в файле,
                       значение — имя поля системы из MAPPABLE_FIELDS.
                       Пример: {"ФИО": "last_name", "СНИЛС": "snils"}
                       (для ФИО предполагается, что это одна колонка — парсим)
        on_duplicate: что делать при обнаружении дубля
    """
    report = ImportReport(total_rows=0)

    # Проверяем предприятие
    result = await db.execute(select(Enterprise).where(Enterprise.id == enterprise_id))
    enterprise = result.scalar_one_or_none()
    if not enterprise:
        raise ValueError(f"Предприятие {enterprise_id} не найдено")

    # Читаем файл
    try:
        if filename.lower().endswith(".csv"):
            df = pd.read_csv(io.BytesIO(file_content))
        else:
            df = pd.read_excel(io.BytesIO(file_content))
    except Exception as e:
        raise ValueError(f"Не удалось прочитать файл: {e}")

    if df.empty:
        raise ValueError("Файл пустой")

    # Применяем маппинг: переименовываем колонки
    rename_map = {}
    for file_col, system_field in column_mapping.items():
        if file_col in df.columns:
            rename_map[file_col] = system_field
    df = df.rename(columns=rename_map)

    # Проверяем обязательные поля
    missing_required = [f for f in REQUIRED_FIELDS if f not in df.columns]
    if missing_required:
        raise ValueError(f"В файле отсутствуют обязательные колонки: {missing_required}")

    report.total_rows = len(df)

    # Обрабатываем каждую строку
    for idx, row in df.iterrows():
        row_number = idx + 2  # +1 за 0-based, +1 за заголовок
        row_result = ImportRowResult(row_number=row_number, status="")

        try:
            # Извлекаем данные
            last_name = str(row.get("last_name", "")).strip()
            first_name = str(row.get("first_name", "")).strip()
            middle_name = str(row.get("middle_name", "")).strip() or None
            birth_date = parse_date(row.get("birth_date"))
            gender = normalize_gender(row.get("gender"))
            snils = str(row.get("snils", "")).strip() or None
            oms_policy = str(row.get("oms_policy", "")).strip() or None
            phone = str(row.get("phone", "")).strip() or None
            tab_number = str(row.get("tab_number", "")).strip() or None
            department = str(row.get("department", "")).strip() or None
            position = str(row.get("position", "")).strip() or None
            workshop = str(row.get("workshop", "")).strip() or None
            work_site = str(row.get("work_site", "")).strip() or None

            # Валидация
            if not last_name or not first_name:
                raise ValueError("Не указаны ФИО")
            if not birth_date:
                raise ValueError("Не указана или не распознана дата рождения")

            # Если ФИО в одной колонке — парсим
            if "full_name" in row.index and not last_name:
                parts = str(row["full_name"]).split()
                if len(parts) >= 1:
                    last_name = parts[0]
                if len(parts) >= 2:
                    first_name = parts[1]
                if len(parts) >= 3:
                    middle_name = " ".join(parts[2:])

            # Поиск пациента
            query = select(Patient)
            if snils:
                query = query.where(Patient.snils == snils)
            else:
                query = query.where(
                    (Patient.last_name == last_name)
                    & (Patient.first_name == first_name)
                    & (Patient.birth_date == birth_date)
                )
                if middle_name:
                    query = query.where(Patient.middle_name == middle_name)

            result = await db.execute(query)
            patient = result.scalar_one_or_none()

            if patient:
                # Найден — проверяем дубли
                all_patients_result = await db.execute(select(Patient))
                all_patients = all_patients_result.scalars().all()
                duplicates = detect_duplicates(
                    last_name, first_name, middle_name, birth_date, snils, phone, all_patients
                )
                # Исключаем самого пациента
                duplicates = [d for d in duplicates if d.patient_id != patient.id]

                if duplicates:
                    row_result.status = "duplicate"
                    row_result.patient_id = patient.id
                    row_result.duplicates = [
                        {"id": d.patient_id, "name": d.full_name, "score": d.score, "reason": d.reason}
                        for d in duplicates[:3]
                    ]
                    row_result.message = f"Найдены потенциальные дубли: {len(duplicates)}"
                    report.duplicates += 1

                    if on_duplicate == "skip":
                        report.rows.append(row_result)
                        continue
                    # on_duplicate == "flag" — продолжаем, но помечаем
                    # on_duplicate == "update" — обновим ниже
                else:
                    row_result.patient_id = patient.id
                    row_result.message = "Пациент найден, обновляем работника"

                # Обновляем пациента (если есть новые данные)
                updated = False
                if snils and not patient.snils:
                    patient.snils = snils
                    updated = True
                if phone and not patient.phone:
                    patient.phone = phone
                    updated = True
                if updated:
                    await db.flush()

            else:
                # Создаём нового пациента
                patient = Patient(
                    last_name=last_name,
                    first_name=first_name,
                    middle_name=middle_name,
                    birth_date=birth_date,
                    gender=gender,
                    snils=snils,
                    oms_policy=oms_policy,
                    phone=phone,
                    enterprise_id=enterprise_id,
                )
                db.add(patient)
                await db.flush()  # чтобы получить patient.id
                row_result.patient_id = patient.id
                row_result.message = "Создан новый пациент"

            # Проверяем, есть ли уже работник для этого предприятия
            emp_result = await db.execute(
                select(Employee).where(
                    Employee.patient_id == patient.id,
                    Employee.enterprise_id == enterprise_id,
                )
            )
            employee = emp_result.scalar_one_or_none()

            if employee:
                # Обновляем кадровые данные
                employee.tab_number = tab_number or employee.tab_number
                employee.department = department or employee.department
                employee.position = position or employee.position
                employee.workshop = workshop or employee.workshop
                employee.work_site = work_site or employee.work_site
                row_result.status = row_result.status or "updated"
                row_result.message += "; работник обновлён"
                report.updated += 1
            else:
                # Создаём работника
                employee = Employee(
                    patient_id=patient.id,
                    enterprise_id=enterprise_id,
                    tab_number=tab_number,
                    department=department,
                    position=position,
                    workshop=workshop,
                    work_site=work_site,
                )
                db.add(employee)
                await db.flush()
                row_result.status = row_result.status or "created"
                row_result.message += "; работник создан"
                report.created += 1

            row_result.employee_id = employee.id

        except Exception as e:
            row_result.status = "error"
            row_result.message = str(e)
            report.errors += 1

        report.rows.append(row_result)

    await db.commit()
    return report
```
### backend/app/services/medical_record_service.py

```python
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
```
### backend/app/services/queue_service.py

```python
"""
Сервис управления электронной очередью.

Реализует:
- Выдачу талонов (обычных и для ПМО)
- Вызов следующего пациента с учётом приоритетов
- Перенаправление между кабинетами (умная очередь)
- Статистику ожидания и обслуживания
"""
import secrets
import uuid
from datetime import datetime, timezone, date
from typing import Optional
from sqlalchemy import select, func, and_
from sqlalchemy.ext.asyncio import AsyncSession
from app.core.websocket_manager import manager
from app.services.queue_service import get_queue_state

from app.models.queue import (
    QueueTicket, QueueSession, ServicePoint,
    TicketStatus, TicketPriority, ServicePointType,
)
from app.models.patient import Patient
from app.models.pmo import PmoRouteStep, RouteStepStatus


def generate_ticket_number(prefix: str, counter: int) -> str:
    """Генерирует номер талона: A-001, B-045."""
    return f"{prefix}-{counter:03d}"


def generate_qr_token() -> str:
    """Уникальный токен для QR-кода талона."""
    return uuid.uuid4().hex


async def get_next_ticket_number(db: AsyncSession, prefix: str) -> str:
    """Считает следующий номер талона для префикса на сегодня."""
    today = date.today()
    result = await db.execute(
        select(func.count(QueueTicket.id)).where(
            QueueTicket.prefix == prefix,
            func.date(QueueTicket.issued_at) == today,
        )
    )
    count = result.scalar() or 0
    return generate_ticket_number(prefix, count + 1)


PREFIX_MAP = {
    ServicePointType.REGISTRATION: "A",
    ServicePointType.DOCTOR_CABINET: "B",
    ServicePointType.LAB: "C",
    ServicePointType.FD: "D",
    ServicePointType.IMAGING: "E",
    ServicePointType.PROCEDURE: "F",
}


async def issue_ticket(
    db: AsyncSession,
    patient_id: int,
    service_point_id: int,
    priority: TicketPriority = TicketPriority.NORMAL,
    route_step_id: Optional[int] = None,
    metadata: Optional[dict] = None,
) -> QueueTicket:
    """
    Выдаёт новый талон.

    Если указан route_step_id — это талон умной очереди (часть маршрута ПМО).
    """
    # Проверяем точку обслуживания
    result = await db.execute(
        select(ServicePoint).where(ServicePoint.id == service_point_id)
    )
    point = result.scalar_one_or_none()
    if not point:
        raise ValueError(f"Точка обслуживания {service_point_id} не найдена")

    prefix = PREFIX_MAP.get(point.point_type, "X")
    ticket_number = await get_next_ticket_number(db, prefix)

    ticket = QueueTicket(
        ticket_number=ticket_number,
        prefix=prefix,
        patient_id=patient_id,
        service_point_id=service_point_id,
        route_step_id=route_step_id,
        status=TicketStatus.WAITING,
        priority=priority,
        issued_at=datetime.now(timezone.utc),
        qr_token=generate_qr_token(),
        metadata=metadata or {},
    )
    db.add(ticket)
    await db.commit()
    await db.refresh(ticket)
    return ticket


async def call_next_ticket(
    db: AsyncSession,
    service_point_id: int,
    user_id: int,
) -> Optional[QueueTicket]:
    """
    Вызывает следующего пациента из очереди точки обслуживания.

    Алгоритм:
    1. Сначала — URGENT (по времени выдачи)
    2. Затем — HIGH
    3. Затем — NORMAL
    4. Затем — LOW
    """
    result = await db.execute(
        select(ServicePoint).where(ServicePoint.id == service_point_id)
    )
    point = result.scalar_one_or_none()
    if not point:
        raise ValueError("Точка обслуживания не найдена")

    # Находим активную сессию
    today = date.today()
    session_result = await db.execute(
        select(QueueSession).where(
            QueueSession.service_point_id == service_point_id,
            QueueSession.session_date == today,
            QueueSession.ended_at.is_(None),
        )
    )
    session = session_result.scalar_one_or_none()

    # Ищем следующий талон с учётом приоритета
    priorities = [
        TicketPriority.URGENT,
        TicketPriority.HIGH,
        TicketPriority.NORMAL,
        TicketPriority.LOW,
    ]

    next_ticket = None
    for priority in priorities:
        result = await db.execute(
            select(QueueTicket).where(
                QueueTicket.service_point_id == service_point_id,
                QueueTicket.status == TicketStatus.WAITING,
                QueueTicket.priority == priority,
            ).order_by(QueueTicket.issued_at.asc()).limit(1)
        )
        next_ticket = result.scalar_one_or_none()
        if next_ticket:
            break

    if not next_ticket:
        return None

    # Вызываем
    now = datetime.now(timezone.utc)
    next_ticket.status = TicketStatus.CALLED
    next_ticket.called_at = now
    next_ticket.session_id = session.id if session else None

    await db.commit()
    await db.refresh(next_ticket)

    # 🔔 Уведомляем табло о вызове
    from app.core.websocket_manager import manager
    from app.services.queue_service import get_queue_state
    
    state = await get_queue_state(db, service_point_id)
    
    # Получаем данные пациента для голосового оповещения
    patient_name = next_ticket.patient.full_name if next_ticket.patient else "Пациент"
    cabinet = next_ticket.service_point.cabinet_number if next_ticket.service_point else ""
    
    await manager.broadcast("board", {
        "type": "ticket_called",
        "data": {
            "ticket_number": next_ticket.ticket_number,
            "patient_name": patient_name,
            "cabinet": cabinet,
            "floor": next_ticket.service_point.floor if next_ticket.service_point else None,
            "voice_message": f"{next_ticket.ticket_number}, {cabinet} кабинет",
        },
        "queue_state": state,
    })

    return next_ticket


async def start_service(
    db: AsyncSession,
    ticket_id: int,
    user_id: int,
) -> QueueTicket:
    """Начало обслуживания."""
    # ... существующий код ...

    await db.commit()
    await db.refresh(ticket)

    # 🔔 Уведомляем табло
    from app.core.websocket_manager import manager
    await manager.broadcast("board", {
        "type": "service_started",
        "data": {
            "ticket_number": ticket.ticket_number,
            "status": "in_service",
        },
    })

    return ticket


async def start_service(
    db: AsyncSession,
    ticket_id: int,
    user_id: int,
) -> QueueTicket:
    """Начало обслуживания (пациент зашёл в кабинет)."""
    result = await db.execute(select(QueueTicket).where(QueueTicket.id == ticket_id))
    ticket = result.scalar_one_or_none()
    if not ticket:
        raise ValueError("Талон не найден")
    if ticket.status != TicketStatus.CALLED:
        raise ValueError(f"Талон в статусе {ticket.status.value}, ожидался CALLED")

    ticket.status = TicketStatus.IN_SERVICE
    ticket.service_started_at = datetime.now(timezone.utc)
    ticket.served_by_user_id = user_id
    await db.commit()
    await db.refresh(ticket)
    return ticket


async def complete_service(
    db: AsyncSession,
    ticket_id: int,
) -> QueueTicket:
    """Завершение обслуживания."""
    result = await db.execute(select(QueueTicket).where(QueueTicket.id == ticket_id))
    ticket = result.scalar_one_or_none()
    if not ticket:
        raise ValueError("Талон не найден")

    ticket.status = TicketStatus.COMPLETED
    ticket.completed_at = datetime.now(timezone.utc)

    # Обновляем шаг маршрута, если это умная очередь
    if ticket.route_step_id:
        step_result = await db.execute(
            select(PmoRouteStep).where(PmoRouteStep.id == ticket.route_step_id)
        )
        step = step_result.scalar_one_or_none()
        if step:
            step.status = RouteStepStatus.COMPLETED
            step.completed_at = datetime.now(timezone.utc)
            step.doctor_user_id = ticket.served_by_user_id

    await db.commit()
    await db.refresh(ticket)
    from app.core.websocket_manager import manager
    from app.services.queue_service import get_queue_state
    
    if ticket.service_point_id:
        state = await get_queue_state(db, ticket.service_point_id)
        await manager.broadcast("board", {
            "type": "service_completed",
            "data": {
                "ticket_number": ticket.ticket_number,
                "status": "completed",
            },
            "queue_state": state,
        })
    return ticket


async def get_queue_state(
    db: AsyncSession,
    service_point_id: Optional[int] = None,
) -> dict:
    """
    Возвращает состояние очереди для табло.
    """
    query = select(QueueTicket).where(
        QueueTicket.status.in_([TicketStatus.WAITING, TicketStatus.CALLED])
    )
    if service_point_id:
        query = query.where(QueueTicket.service_point_id == service_point_id)

    result = await db.execute(query.order_by(QueueTicket.issued_at.asc()))
    tickets = result.scalars().all()

    waiting = [t for t in tickets if t.status == TicketStatus.WAITING]
    called = [t for t in tickets if t.status == TicketStatus.CALLED]

    # Статистика
    today = date.today()
    stats_result = await db.execute(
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
    avg_wait_seconds = stats_result.scalar() or 0

    return {
        "waiting_count": len(waiting),
        "called_count": len(called),
        "waiting_tickets": [
            {"number": t.ticket_number, "priority": t.priority.value}
            for t in waiting[:20]
        ],
        "called_tickets": [
            {"number": t.ticket_number, "cabinet": t.service_point.cabinet_number if t.service_point else None}
            for t in called
        ],
        "avg_wait_minutes": int(avg_wait_seconds / 60),
    }
```
### backend/app/services/research_service.py

```python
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
```
### backend/app/services/risk_assessment_service.py

```python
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
```
### backend/app/services/routing_service.py

```python
"""
Сервис динамической маршрутизации для умной очереди (п. 7 ТЗ).

Алгоритм выбора следующего кабинета:
1. Определяет все доступные шаги (зависимости выполнены)
2. Для каждого доступного шага рассчитывает:
   - Загрузку точки обслуживания (количество человек в очереди)
   - Ожидаемое время ожидания
   - Приоритет шага
3. Выбирает оптимальный: минимум ожидания + максимальный приоритет
"""
from datetime import datetime, timezone
from typing import Optional
import networkx as nx
from sqlalchemy import select, func
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.pmo import PmoCase, PmoRouteStep, RouteStepStatus
from app.models.queue import ServicePoint, QueueTicket, TicketStatus
from app.models.reference import ResearchType, DoctorRole


async def get_available_steps(
    db: AsyncSession,
    case_id: int,
) -> list[PmoRouteStep]:
    """
    Возвращает список шагов, которые можно пройти прямо сейчас.
    
    Шаги доступны, если:
    - Они в статусе PENDING
    - Все их зависимости выполнены (или отсутствуют)
    """
    # Получаем все шаги маршрута
    result = await db.execute(
        select(PmoRouteStep).where(PmoRouteStep.case_id == case_id)
    )
    all_steps = result.scalars().all()

    # Сортируем по порядку
    all_steps.sort(key=lambda s: s.step_order)

    # Определяем выполненные шаги
    completed_roles = {
        step.specialist_role
        for step in all_steps
        if step.status == RouteStepStatus.COMPLETED
    }

    # Строим граф зависимостей
    G = nx.DiGraph()
    for step in all_steps:
        G.add_node(step.specialist_role)

    # Добавляем рёбра зависимостей
    for step in all_steps:
        if step.step_type == "research":
            # Ищем тип исследования
            result = await db.execute(
                select(ResearchType).where(ResearchType.code == step.specialist_role)
            )
            research = result.scalar_one_or_none()
            if research and research.dependencies:
                for dep in research.dependencies:
                    G.add_edge(dep, step.specialist_role)
        elif step.step_type == "doctor":
            # Ищем роль врача
            result = await db.execute(
                select(DoctorRole).where(DoctorRole.code == step.specialist_role)
            )
            doctor = result.scalar_one_or_none()
            if doctor and doctor.dependencies:
                for dep in doctor.dependencies:
                    G.add_edge(dep, step.specialist_role)

    # Находим доступные шаги (все зависимости выполнены)
    available = []
    for step in all_steps:
        if step.status != RouteStepStatus.PENDING:
            continue

        # Проверяем зависимости
        predecessors = list(G.predecessors(step.specialist_role))
        if all(pred in completed_roles for pred in predecessors):
            available.append(step)

    return available


async def calculate_queue_load(
    db: AsyncSession,
    service_point_role: str,
) -> dict:
    """
    Рассчитывает загрузку точки обслуживания.
    
    Возвращает:
    - waiting_count: количество человек в очереди
    - estimated_wait_minutes: ожидаемое время ожидания
    """
    # Находим точку обслуживания
    result = await db.execute(
        select(ServicePoint).where(
            ServicePoint.specialist_role == service_point_role,
            ServicePoint.is_active == True,
        )
    )
    point = result.scalar_one_or_none()

    if not point:
        return {
            "waiting_count": 0,
            "estimated_wait_minutes": 0,
            "service_point": None,
        }

    # Считаем количество ожидающих
    result = await db.execute(
        select(func.count(QueueTicket.id)).where(
            QueueTicket.service_point_id == point.id,
            QueueTicket.status == TicketStatus.WAITING,
        )
    )
    waiting_count = result.scalar() or 0

    # Ожидаемое время = количество * среднее время обслуживания
    estimated_wait = waiting_count * point.avg_service_time_minutes

    return {
        "waiting_count": waiting_count,
        "estimated_wait_minutes": estimated_wait,
        "service_point": point,
    }


async def recommend_next_step(
    db: AsyncSession,
    case_id: int,
) -> Optional[dict]:
    """
    Рекомендует следующий шаг маршрута для пациента.
    
    Алгоритм:
    1. Получает доступные шаги
    2. Для каждого рассчитывает загрузку точки
    3. Выбирает оптимальный: минимум ожидания + максимум приоритета
    
    Формула оценки: score = priority * 10 - estimated_wait_minutes
    (чем больше, тем лучше)
    """
    available_steps = await get_available_steps(db, case_id)

    if not available_steps:
        return None

    recommendations = []

    for step in available_steps:
        # Определяем роль точки обслуживания
        if step.step_type == "research":
            result = await db.execute(
                select(ResearchType).where(ResearchType.code == step.specialist_role)
            )
            research = result.scalar_one_or_none()
            service_point_role = research.service_point_role if research else step.specialist_role
        else:
            result = await db.execute(
                select(DoctorRole).where(DoctorRole.code == step.specialist_role)
            )
            doctor = result.scalar_one_or_none()
            service_point_role = doctor.service_point_role if doctor else step.specialist_role

        # Рассчитываем загрузку
        load = await calculate_queue_load(db, service_point_role)

        # Рассчитываем оценку
        # priority: меньше = важнее (1-100)
        # estimated_wait: меньше = лучше
        score = (100 - step.priority) * 10 - load["estimated_wait_minutes"]

        recommendations.append({
            "step": step,
            "service_point": load["service_point"],
            "waiting_count": load["waiting_count"],
            "estimated_wait_minutes": load["estimated_wait_minutes"],
            "priority": step.priority,
            "score": score,
        })

    # Сортируем по оценке (убывание)
    recommendations.sort(key=lambda r: r["score"], reverse=True)

    # Возвращаем лучший вариант
    best = recommendations[0]
    return {
        "step_id": best["step"].id,
        "step_type": best["step"].step_type,
        "specialist_role": best["step"].specialist_role,
        "cabinet": best["service_point"].cabinet_number if best["service_point"] else None,
        "floor": best["service_point"].floor if best["service_point"] else None,
        "waiting_count": best["waiting_count"],
        "estimated_wait_minutes": best["estimated_wait_minutes"],
        "priority": best["priority"],
    }


async def calculate_route_progress(
    db: AsyncSession,
    case_id: int,
) -> dict:
    """
    Рассчитывает прогресс маршрута с цветовой индикацией.
    
    Возвращает:
    - total_steps: всего шагов
    - completed_steps: пройдено
    - pending_steps: осталось
    - status_color: 🟢 / 🟡 / 🔴
    - estimated_completion_minutes: ожидаемое время завершения
    - issues: список проблем (если есть)
    """
    result = await db.execute(
        select(PmoRouteStep).where(PmoRouteStep.case_id == case_id)
    )
    steps = result.scalars().all()

    total = len(steps)
    completed = sum(1 for s in steps if s.status == RouteStepStatus.COMPLETED)
    pending = total - completed

    # Рассчитываем ожидаемое время завершения
    estimated_minutes = 0
    issues = []

    for step in steps:
        if step.status == RouteStepStatus.COMPLETED:
            continue

        # Определяем среднее время
        if step.step_type == "research":
            result = await db.execute(
                select(ResearchType).where(ResearchType.code == step.specialist_role)
            )
            research = result.scalar_one_or_none()
            avg_time = research.avg_duration_minutes if research else 15
        else:
            result = await db.execute(
                select(DoctorRole).where(DoctorRole.code == step.specialist_role)
            )
            doctor = result.scalar_one_or_none()
            avg_time = doctor.avg_duration_minutes if doctor else 10

        # Добавляем время ожидания
        load = await calculate_queue_load(db, step.specialist_role)
        estimated_minutes += load["estimated_wait_minutes"] + avg_time

        # Проверяем проблемы
        if load["waiting_count"] > 10:
            issues.append({
                "step": step.specialist_role,
                "issue": "Большая очередь",
                "waiting_count": load["waiting_count"],
            })

    # Определяем цветовой статус
    if pending == 0:
        status_color = "🟢"  # Завершён
    elif estimated_minutes > 60:
        status_color = "🔴"  # Проблемный (>1 часа осталось)
    elif estimated_minutes > 30:
        status_color = "🟡"  # Задержка (>30 мин)
    else:
        status_color = "🟢"  # Штатно

    return {
        "total_steps": total,
        "completed_steps": completed,
        "pending_steps": pending,
        "status_color": status_color,
        "estimated_completion_minutes": estimated_minutes,
        "issues": issues,
    }
```
### backend/requirements.txt

```
# === Core ===
fastapi==0.115.0
uvicorn[standard]==0.30.6
pydantic==2.9.2
pydantic-settings==2.5.2
python-multipart==0.0.12

# === Database ===
sqlalchemy[asyncio]==2.0.35
asyncpg==0.29.0
alembic==1.13.2

# === Auth & Security ===
python-jose[cryptography]==3.3.0
passlib[bcrypt]==1.7.4
bcrypt==4.0.1

# === Cache & Queue ===
redis==5.1.1
celery==5.4.0

# === Data Processing ===
openpyxl==3.1.5
pandas==2.2.3
rapidfuzz==3.10.1
networkx==3.3

# === Integrations ===
httpx==0.27.2
fhir.resources==7.0.2
watchdog==4.0.2

# === Files & QR ===
qrcode[pil]==7.4.2
minio==7.2.10

# === Utils ===
python-dotenv==1.0.1
```
### backend/_probe_imports.py

```python
import importlib, traceback, sys

targets = [
    'app.models', 'app.schemas.user', 'app.services.queue_service',
    'app.services.routing_service', 'app.api.v1', 'app.main',
]
for t in targets:
    try:
        importlib.import_module(t)
        print('OK  ', t)
    except Exception as e:
        print('FAIL', t, '->', type(e).__name__, ':', str(e)[:400])
try:
    from app.main import app
    print('ROUTES', len(app.routes))
    for r in app.routes:
        m = ','.join(sorted(getattr(r, 'methods', []) or []))
        print(' ', m.ljust(12), r.path)
except Exception as e:
    print('APP FAIL', type(e).__name__, ':', str(e)[:400])
```
### collect.sh

```bash
#!/usr/bin/env bash
set -euo pipefail

usage() {
    cat <<EOF
Использование: $0 -o output.md [-s source_dir] [-a] [-e "ext1,ext2,..."] [-x "dir1,dir2,..."]
  -s source_dir   Корневая папка для обхода (по умолчанию текущая)
  -o output.md    Выходной Markdown-файл (обязательно)
  -a              Добавить в существующий файл, а не перезаписать
  -e extensions   Список расширений через запятую (по умолчанию типичные текстовые)
  -x exclude_dirs Список исключаемых папок через запятую (по умолчанию .git, node_modules и др.)
  -h              Показать эту справку
EOF
    exit 1
}

# ---------------------------- Параметры по умолчанию ----------------------------
source_dir="."
output_file=""
append=false
extensions="txt,ps1,py,js,ts,tsx,cs,java,html,css,xml,json,yaml,yml,md,csv,log,ini,cfg,sql,sh,bat,cmd,go,rs,toml"
exclude_dirs=".git,.svn,node_modules,vendor,.idea,.vs,bin,obj,__pycache__"

# ---------------------------- Парсинг аргументов ----------------------------
while getopts "s:o:ae:x:h" opt; do
    case $opt in
        s) source_dir="$OPTARG" ;;
        o) output_file="$OPTARG" ;;
        a) append=true ;;
        e) extensions="$OPTARG" ;;
        x) exclude_dirs="$OPTARG" ;;
        h) usage ;;
        *) usage ;;
    esac
done

if [ -z "$output_file" ]; then
    echo "Ошибка: укажите выходной файл через -o" >&2
    usage
fi

# ---------------------------- Вспомогательные функции ----------------------------
# Получение абсолютного пути (без realpath, только встроенными средствами)
abs_path() {
    local p="$1"
    if [ -d "$p" ]; then
        (cd "$p" && pwd)
    else
        echo "$(cd "$(dirname "$p")" && pwd)/$(basename "$p")"
    fi
}

# Преобразование списков в массивы
IFS=',' read -ra ext_array <<< "$extensions"
IFS=',' read -ra exclude_array <<< "$exclude_dirs"

# Абсолютные пути
source_dir=$(abs_path "$source_dir")
output_file_abs=$(abs_path "$output_file")

# Убедимся, что source_dir заканчивается на / для корректного вычисления относительных путей
[[ "$source_dir" != */ ]] && source_dir="$source_dir/"

# Подготовка выходного файла
if [ "$append" = false ]; then
    > "$output_file_abs"
else
    touch "$output_file_abs"
fi

# ---------------------------- Сборка условий для find ----------------------------
# Исключаемые папки (через -path */dir/* -prune)
find_exclude=()
for dir in "${exclude_array[@]}"; do
    find_exclude+=( -path "*/$dir/*" -prune -o )
done

# ---------------------------- Основной обход ----------------------------
echo "Сбор содержимого из '$source_dir' в '$output_file_abs'..."
count=0

while IFS= read -r -d '' file; do
    # Пропускаем сам выходной файл
    if [ "$(abs_path "$file")" = "$output_file_abs" ]; then
        continue
    fi

    # Проверка расширения
    filename=$(basename "$file")
    ext="${filename##*.}"
    # Файл без расширения — пропускаем
    if [ "$ext" = "$filename" ]; then
        continue
    fi

    found=false
    for e in "${ext_array[@]}"; do
        # Поддержка как с точкой, так и без неё
        if [ ".$ext" = ".$e" ] || [ "$ext" = "$e" ]; then
            found=true
            break
        fi
    done
    if [ "$found" = false ]; then
        continue
    fi

    # Относительный путь
    rel_path="${file#$source_dir}"

    # Язык для блока кода
    case "$ext" in
        ps1|psm1|psd1) lang="powershell" ;;
        py) lang="python" ;;
        js) lang="javascript" ;;
        ts) lang="typescript" ;;
        cs) lang="csharp" ;;
        tsx) lang="typescriptx" ;;
        java) lang="java" ;;
        html|htm) lang="html" ;;
        css) lang="css" ;;
        xml) lang="xml" ;;
        json) lang="json" ;;
        yaml|yml) lang="yaml" ;;
        md) lang="markdown" ;;
        sql) lang="sql" ;;
        sh) lang="bash" ;;
        bat|cmd) lang="batch" ;;
        go) lang="go" ;;
        rs) lang="rust" ;;
        toml) lang="toml" ;;
        *) lang="" ;;
    esac

    # Чтение содержимого (пытаемся читать как UTF-8, fallback — системная локаль)
    if ! content=$(cat "$file" 2>/dev/null); then
        echo "Предупреждение: не удалось прочитать '$rel_path', пропускаем." >&2
        continue
    fi

    # Запись в Markdown
    {
        printf "### %s\n\n" "$rel_path"
        printf '```%s\n' "$lang"
        printf '%s\n' "$content"
        printf '```\n'
    } >> "$output_file_abs"

    count=$((count + 1))
    echo "Добавлен: $rel_path"
done < <(find "$source_dir" \( "${find_exclude[@]}" -false \) -o -type f -print0)

echo "Готово! Обработано файлов: $count"
```
### docker-compose.override.yml

```yaml
# Этот файл автоматически подхватывается в dev-режиме
# Для prod используйте: docker compose --profile prod up

version: '3.9'

services:
  backend:
    command: uvicorn app.main:app --host 0.0.0.0 --port 8000 --reload --reload-dir /app/app
    environment:
      DEBUG: "true"
      LOG_LEVEL: "debug"

  frontend:
    command: npm run dev -- --host 0.0.0.0 --port 3000
    environment:
      NODE_ENV: development
```
### docker-compose.yml

```yaml
version: '3.9'

# ============================================
# МилаТех МИС — Полная конфигурация
# ============================================

x-common-env: &common-env
  TZ: Europe/Moscow
  PROJECT_NAME: "МилаТех МИС"

x-backend-env: &backend-env
  <<: *common-env
  DATABASE_URL: postgresql+asyncpg://${POSTGRES_USER:-mila}:${POSTGRES_PASSWORD:-mila_secret}@postgres:5432/${POSTGRES_DB:-mila_mis}
  REDIS_URL: redis://redis:6379/0
  CELERY_BROKER_URL: redis://redis:6379/1
  CELERY_RESULT_BACKEND: redis://redis:6379/2
  SECRET_KEY: ${SECRET_KEY:-change-me-in-production-use-64-chars!}
  MINIO_ENDPOINT: minio:9000
  MINIO_ACCESS_KEY: ${MINIO_ACCESS_KEY:-mila_minio}
  MINIO_SECRET_KEY: ${MINIO_SECRET_KEY:-mila_minio_secret}
  ECP_GATEWAY_URL: ${ECP_GATEWAY_URL:-http://localhost:8000/mock-ecp/receive}
  LIS_ADAPTER_TYPE: ${LIS_ADAPTER_TYPE:-mock}

services:
  # ============================================
  # 1. PostgreSQL — основная БД
  # ============================================
  postgres:
    image: postgres:16-alpine
    container_name: mila_postgres
    restart: unless-stopped
    environment:
      POSTGRES_USER: ${POSTGRES_USER:-mila}
      POSTGRES_PASSWORD: ${POSTGRES_PASSWORD:-mila_secret}
      POSTGRES_DB: ${POSTGRES_DB:-mila_mis}
      TZ: Europe/Moscow
      PGTZ: Europe/Moscow
    ports:
      - "${POSTGRES_PORT:-5432}:5432"
    volumes:
      - pgdata:/var/lib/postgresql/data
      - ./scripts/init-db.sql:/docker-entrypoint-initdb.d/init-db.sql:ro
    healthcheck:
      test: ["CMD-SHELL", "pg_isready -U ${POSTGRES_USER:-mila} -d ${POSTGRES_DB:-mila_mis}"]
      interval: 5s
      timeout: 5s
      retries: 10
      start_period: 10s
    networks:
      - mila-network
    deploy:
      resources:
        limits:
          memory: 1G

  # ============================================
  # 2. Redis — кэш, сессии, брокер Celery
  # ============================================
  redis:
    image: redis:7-alpine
    container_name: mila_redis
    restart: unless-stopped
    command: redis-server --appendonly yes --maxmemory 256mb --maxmemory-policy allkeys-lru
    ports:
      - "${REDIS_PORT:-6379}:6379"
    volumes:
      - redisdata:/data
    healthcheck:
      test: ["CMD", "redis-cli", "ping"]
      interval: 5s
      timeout: 3s
      retries: 10
    networks:
      - mila-network
    deploy:
      resources:
        limits:
          memory: 512M

  # ============================================
  # 3. MinIO — S3-совместимое хранилище файлов
  #    (ЭКГ, DICOM, PDF-заключения, сканы)
  # ============================================
  minio:
    image: minio/minio:latest
    container_name: mila_minio
    restart: unless-stopped
    command: server /data --console-address ":9001"
    environment:
      MINIO_ROOT_USER: ${MINIO_ACCESS_KEY:-mila_minio}
      MINIO_ROOT_PASSWORD: ${MINIO_SECRET_KEY:-mila_minio_secret}
    ports:
      - "${MINIO_API_PORT:-9000}:9000"
      - "${MINIO_CONSOLE_PORT:-9001}:9001"
    volumes:
      - min
```
### frontend/.oxlintrc.json

```json
{
  "$schema": "./node_modules/oxlint/configuration_schema.json",
  "plugins": ["react", "typescript", "oxc"],
  "rules": {
    "react/rules-of-hooks": "error",
    "react/only-export-components": ["warn", { "allowConstantExport": true }]
  }
}
```
### frontend/index.html

```html
<!doctype html>
<html lang="en">
  <head>
    <meta charset="UTF-8" />
    <link rel="icon" type="image/svg+xml" href="/favicon.svg" />
    <meta name="viewport" content="width=device-width, initial-scale=1.0" />
    <title>frontend</title>
  </head>
  <body>
    <div id="root"></div>
    <script type="module" src="/src/main.tsx"></script>
  </body>
</html>
```
### frontend/package-lock.json

```json
{
  "name": "frontend",
  "version": "0.0.0",
  "lockfileVersion": 3,
  "requires": true,
  "packages": {
    "": {
      "name": "frontend",
      "version": "0.0.0",
      "dependencies": {
        "@ant-design/icons": "^6.3.4",
        "antd": "^6.7.0",
        "axios": "^1.21.0",
        "dayjs": "^1.11.23",
        "react": "^19.3.1",
        "react-dom": "^19.3.1",
        "react-router-dom": "^7.18.5",
        "zustand": "^5.0.16"
      },
      "devDependencies": {
        "@types/node": "^24.19.2",
        "@types/react": "^19.3.0",
        "@types/react-dom": "^19.3.0",
        "@vitejs/plugin-react": "^6.1.2",
        "oxlint": "^1.89.0",
        "typescript": "~7.0.2",
        "vite": "^8.3.5"
      }
    },
    "node_modules/@ant-design/colors": {
      "version": "8.0.1",
      "resolved": "https://registry.npmjs.org/@ant-design/colors/-/colors-8.0.1.tgz",
      "integrity": "sha512-foPVl0+SWIslGUtD/xBr1p9U4AKzPhNYEseXYRRo5QSzGACYZrQbe11AYJbYfAWnWSpGBx6JjBmSeugUsD9vqQ==",
      "license": "MIT",
      "dependencies": {
        "@ant-design/fast-color": "^3.0.0"
      }
    },
    "node_modules/@ant-design/cssinjs": {
      "version": "2.1.2",
      "resolved": "https://registry.npmjs.org/@ant-design/cssinjs/-/cssinjs-2.1.2.tgz",
      "integrity": "sha512-2Hy8BnCEH31xPeSLbhhB2ctCPXE2ZnASdi+KbSeS79BNbUhL9hAEe20SkUk+BR8aKTmqb6+FKFruk7w8z0VoRQ==",
      "license": "MIT",
      "dependencies": {
        "@babel/runtime": "^7.11.1",
        "@emotion/hash": "^0.8.0",
        "@emotion/unitless": "^0.7.5",
        "@rc-component/util": "^1.4.0",
        "clsx": "^2.1.1",
        "csstype": "^3.1.3",
        "stylis": "^4.3.4"
      },
      "peerDependencies": {
        "react": ">=16.0.0",
        "react-dom": ">=16.0.0"
      }
    },
    "node_modules/@ant-design/cssinjs-utils": {
      "version": "2.1.2",
      "resolved": "https://registry.npmjs.org/@ant-design/cssinjs-utils/-/cssinjs-utils-2.1.2.tgz",
      "integrity": "sha512-5fTHQ158jJJ5dC/ECeyIdZUzKxE/mpEMRZxthyG1sw/AKRHKgJBg00Yi6ACVXgycdje7KahRNvNET/uBccwCnA==",
      "license": "MIT",
      "dependencies": {
        "@ant-design/cssinjs": "^2.1.2",
        "@babel/runtime": "^7.23.2",
        "@rc-component/util": "^1.4.0"
      },
      "peerDependencies": {
        "react": ">=18",
        "react-dom": ">=18"
      }
    },
    "node_modules/@ant-design/fast-color": {
      "version": "3.0.1",
      "resolved": "https://registry.npmjs.org/@ant-design/fast-color/-/fast-color-3.0.1.tgz",
      "integrity": "sha512-esKJegpW4nckh0o6kV3Tkb7NPIZYbPnnFxmQDUmL08ukXZAvV85TZBr70eGuke/CIArLaP6aw8lt9KILjnWuOw==",
      "license": "MIT",
      "engines": {
        "node": ">=8.x"
      }
    },
    "node_modules/@ant-design/icons": {
      "version": "6.3.4",
      "resolved": "https://registry.npmjs.org/@ant-design/icons/-/icons-6.3.4.tgz",
      "integrity": "sha512-kDoUlppczVyCUTFthF6cHmPzMBYqNZQhu9j6EyIX/YIdM9j9CZNZoJUjzVw7/1v1VO8WwVMmPp15r/uwIAS0AQ==",
      "license": "MIT",
      "dependencies": {
        "@ant-design/colors": "^8.0.1",
        "@ant-design/icons-svg": "^4.6.0",
        "@rc-component/util": "^1.11.0",
        "clsx": "^2.1.1"
      },
      "engines": {
        "node": ">=8"
      },
      "peerDependencies": {
        "react": ">=16.0.0",
        "react-dom": ">=16.0.0"
      }
    },
    "node_modules/@ant-design/icons-svg": {
      "version": "4.6.0",
      "resolved": "https://registry.npmjs.org/@ant-design/icons-svg/-/icons-svg-4.6.0.tgz",
      "integrity": "sha512-PRomU725ABMf/lnQp5HiB7my1kjEbFY0D10N4lXYxK6TIB1gKjIVD5MRThpDaezLgw1D774J8eOeeDB0M6wHrQ==",
      "license": "MIT"
    },
    "node_modules/@ant-design/react-slick": {
      "version": "2.0.0",
      "resolved": "https://registry.npmjs.org/@ant-design/react-slick/-/react-slick-2.0.0.tgz",
      "integrity": "sha512-HMS9sRoEmZey8LsE/Yo6+klhlzU12PisjrVcydW3So7RdklyEd2qehyU6a7Yp+OYN72mgsYs3NFCyP2lCPFVqg==",
      "license": "MIT",
      "dependencies": {
        "@babel/runtime": "^7.28.4",
        "clsx": "^2.1.1",
        "json2mq": "^0.2.0",
        "throttle-debounce": "^5.0.0"
      },
      "peerDependencies": {
        "react": "^0.14.0 || ^15.0.1 || ^16.0.0 || ^17.0.0 || ^18.0.0 || ^19.0.0",
        "react-dom": "^0.14.0 || ^15.0.1 || ^16.0.0 || ^17.0.0 || ^18.0.0 || ^19.0.0"
      }
    },
    "node_modules/@babel/runtime": {
      "version": "7.29.10",
      "resolved": "https://registry.npmjs.org/@babel/runtime/-/runtime-7.29.10.tgz",
      "integrity": "sha512-NpugTzbKgGrNe45Ui32cN8vCFFMxVtP/9rtfwv0nP5FRDAjvYBxJcLVpYA9mr1jxP6cnIT7x9LUzuDTbWYYNRA==",
      "license": "MIT",
      "engines": {
        "node": ">=6.9.0"
      }
    },
    "node_modules/@emotion/hash": {
      "version": "0.8.0",
      "resolved": "https://registry.npmjs.org/@emotion/hash/-/hash-0.8.0.tgz",
      "integrity": "sha512-kBJtf7PH6aWwZ6fka3zQ0p6SBYzx4fl1LoZXE2RrnYST9Xljm7WfKJrU4g/Xr3Beg72MLrp1AWNUmuYJTL7Cow==",
      "license": "MIT"
    },
    "node_modules/@emotion/unitless": {
      "version": "0.7.5",
      "resolved": "https://registry.npmjs.org/@emotion/unitless/-/unitless-0.7.5.tgz",
      "integrity": "sha512-OWORNpfjMsSSUBVrRBVGECkhWcULOAJz9ZW8uK9qgxD+87M7jHRcvh/A96XXNhXTLmKcoYSQtBEX7lHMO7YRwg==",
      "license": "MIT"
    },
    "node_modules/@oxc-project/types": {
      "version": "0.156.0",
      "resolved": "https://registry.npmjs.org/@oxc-project/types/-/types-0.156.0.tgz",
      "integrity": "sha512-1Duyg48TdJNdyhEB8Xn1L36bT9Pv6GUtlKjHxOys8xkaF/rQq3XJE+bAurSK/AgIz5mGFsb77cn9Pb20+WCScw==",
      "dev": true,
      "license": "MIT",
      "funding": {
        "url": "https://github.com/sponsors/oxc-project"
      }
    },
    "node_modules/@oxlint/binding-android-arm-eabi": {
      "version": "1.91.0",
      "resolved": "https://registry.npmjs.org/@oxlint/binding-android-arm-eabi/-/binding-android-arm-eabi-1.91.0.tgz",
      "integrity": "sha512-eOqJUUS1MCqIoUUxMIkuwaqIdKaHr1SXYA0CQI95UUrF8jwQylQH33bBmnqhZfvWXKlRB2Ylx/+Sbk/ctEqzZQ==",
      "cpu": [
        "arm"
      ],
      "dev": true,
      "license": "MIT",
      "optional": true,
      "os": [
        "android"
      ],
      "engines": {
        "node": "^20.19.0 || >=22.12.0"
      }
    },
    "node_modules/@oxlint/binding-android-arm64": {
      "version": "1.91.0",
      "resolved": "https://registry.npmjs.org/@oxlint/binding-android-arm64/-/binding-android-arm64-1.91.0.tgz",
      "integrity": "sha512-vIJU4lRxK0EhbBt+iR3rkq3pio4I+V5Gshwjei3plNjN+CIq0WxWHzYVI06J9KN8Ar3hyNSFtzJAjVRLZOYpjg==",
      "cpu": [
        "arm64"
      ],
      "dev": true,
      "license": "MIT",
      "optional": true,
      "os": [
        "android"
      ],
      "engines": {
        "node": "^20.19.0 || >=22.12.0"
      }
    },
    "node_modules/@oxlint/binding-darwin-arm64": {
      "version": "1.91.0",
      "resolved": "https://registry.npmjs.org/@oxlint/binding-darwin-arm64/-/binding-darwin-arm64-1.91.0.tgz",
      "integrity": "sha512-tLy76MurwAOpQt5QVMkJUgexBSWhB7qdvAYb14bc0xntZS6f55aKicbZoxZ/QlmAbnrdlXeD5+IjwY8EZ9RWTg==",
      "cpu": [
        "arm64"
      ],
      "dev": true,
      "license": "MIT",
      "optional": true,
      "os": [
        "darwin"
      ],
      "engines": {
        "node": "^20.19.0 || >=22.12.0"
      }
    },
    "node_modules/@oxlint/binding-darwin-x64": {
      "version": "1.91.0",
      "resolved": "https://registry.npmjs.org/@oxlint/binding-darwin-x64/-/binding-darwin-x64-1.91.0.tgz",
      "integrity": "sha512-zPeMmjAqm5vXxbTp/JqYuc9gGSbUuEaeCAkFHB4TCRLTlfJGD//Fkx03YvZHCHZJ7ideLiiLcae+3f2I27qnaA==",
      "cpu": [
        "x64"
      ],
      "dev": true,
      "license": "MIT",
      "optional": true,
      "os": [
        "darwin"
      ],
      "engines": {
        "node": "^20.19.0 || >=22.12.0"
      }
    },
    "node_modules/@oxlint/binding-freebsd-x64": {
      "version": "1.91.0",
      "resolved": "https://registry.npmjs.org/@oxlint/binding-freebsd-x64/-/binding-freebsd-x64-1.91.0.tgz",
      "integrity": "sha512-psOR9+xGMXn0hj4KY5M2kjSQ1n0TCMdYbPOraoV0iQyl7mw2oBBYGUM2+ma40m1YLVrktTBOta4FjrmcOHDhrg==",
      "cpu": [
        "x64"
      ],
      "dev": true,
      "license": "MIT",
      "optional": true,
      "os": [
        "freebsd"
      ],
      "engines": {
        "node": "^20.19.0 || >=22.12.0"
      }
    },
    "node_modules/@oxlint/binding-linux-arm-gnueabihf": {
      "version": "1.91.0",
      "resolved": "https://registry.npmjs.org/@oxlint/binding-linux-arm-gnueabihf/-/binding-linux-arm-gnueabihf-1.91.0.tgz",
      "integrity": "sha512-1PNA1j4ETxawvxfz6ueDxWgQgWkXPbv44DWZmC7LR07GqojGFDOwWbosOT6/AYiJr7zMXEhn2dPWMkyFFOFpUQ==",
      "cpu": [
        "arm"
      ],
      "dev": true,
      "license": "MIT",
      "optional": true,
      "os": [
        "linux"
      ],
      "engines": {
        "node": "^20.19.0 || >=22.12.0"
      }
    },
    "node_modules/@oxlint/binding-linux-arm-musleabihf": {
      "version": "1.91.0",
      "resolved": "https://registry.npmjs.org/@oxlint/binding-linux-arm-musleabihf/-/binding-linux-arm-musleabihf-1.91.0.tgz",
      "integrity": "sha512-jcNePVpca37lTbHmiPMnVbPAAW0rH9kAoDjsDv6vESEX9pzazIR1q5SyYuc1rQzdjHtc2VVCDN9jDh6tHcOHyA==",
      "cpu": [
        "arm"
      ],
      "dev": true,
      "license": "MIT",
      "optional": true,
      "os": [
        "linux"
      ],
      "engines": {
        "node": "^20.19.0 || >=22.12.0"
      }
    },
    "node_modules/@oxlint/binding-linux-arm64-gnu": {
      "version": "1.91.0",
      "resolved": "https://registry.npmjs.org/@oxlint/binding-linux-arm64-gnu/-/binding-linux-arm64-gnu-1.91.0.tgz",
      "integrity": "sha512-TJi78UX6R+9qZ23ZKtzN6adfW83bjY0NXsCRMBRH6H7IizaMXmZbdRAtjedMkx77bT46YQH0csawsY9lwha8MA==",
      "cpu": [
        "arm64"
      ],
      "dev": true,
      "libc": [
        "glibc"
      ],
      "license": "MIT",
      "optional": true,
      "os": [
        "linux"
      ],
      "engines": {
        "node": "^20.19.0 || >=22.12.0"
      }
    },
    "node_modules/@oxlint/binding-linux-arm64-musl": {
      "version": "1.91.0",
      "resolved": "https://registry.npmjs.org/@oxlint/binding-linux-arm64-musl/-/binding-linux-arm64-musl-1.91.0.tgz",
      "integrity": "sha512-OowlLroUTzKq5OBvbu6iegch8SJ2DivXFCukzPWURwvcJhMj7/P0CUGH5qrDlxT1Kh48dcxqYqrvE8qK6xTLKQ==",
      "cpu": [
        "arm64"
      ],
      "dev": true,
      "libc": [
        "musl"
      ],
      "license": "MIT",
      "optional": true,
      "os": [
        "linux"
      ],
      "engines": {
        "node": "^20.19.0 || >=22.12.0"
      }
    },
    "node_modules/@oxlint/binding-linux-ppc64-gnu": {
      "version": "1.91.0",
      "resolved": "https://registry.npmjs.org/@oxlint/binding-linux-ppc64-gnu/-/binding-linux-ppc64-gnu-1.91.0.tgz",
      "integrity": "sha512-QF/5Ge8yGpWg5s4awMNHfVKh1WOmk591Qg082i6CHenXYBa+W1E5RwWZXaKUOw4Ko7CCjqg3TfBc0AzhnqblYg==",
      "cpu": [
        "ppc64"
      ],
      "dev": true,
      "libc": [
        "glibc"
      ],
      "license": "MIT",
      "optional": true,
      "os": [
        "linux"
      ],
      "engines": {
        "node": "^20.19.0 || >=22.12.0"
      }
    },
    "node_modules/@oxlint/binding-linux-riscv64-gnu": {
      "version": "1.91.0",
      "resolved": "https://registry.npmjs.org/@oxlint/binding-linux-riscv64-gnu/-/binding-linux-riscv64-gnu-1.91.0.tgz",
      "integrity": "sha512-dXlsKlNhzJQX1nageGKnvWe1D7uTng249hQM80CG/YPZ8F/VZHbxVLhImgurdWBOmu86XOemValLjrW6QIOM/Q==",
      "cpu": [
        "riscv64"
      ],
      "dev": true,
      "libc": [
        "glibc"
      ],
      "license": "MIT",
      "optional": true,
      "os": [
        "linux"
      ],
      "engines": {
        "node": "^20.19.0 || >=22.12.0"
      }
    },
    "node_modules/@oxlint/binding-linux-riscv64-musl": {
      "version": "1.91.0",
      "resolved": "https://registry.npmjs.org/@oxlint/binding-linux-riscv64-musl/-/binding-linux-riscv64-musl-1.91.0.tgz",
      "integrity": "sha512-tznkj5VrWNRUfymkaLcJetgMLbP9suL5ob/m7j0Fdbnm5u3Li/Ezo/YcBixiuwdL1sg0oGpyTe86It0J6T+Lxg==",
      "cpu": [
        "riscv64"
      ],
      "dev": true,
      "libc": [
        "musl"
      ],
      "license": "MIT",
      "optional": true,
      "os": [
        "linux"
      ],
      "engines": {
        "node": "^20.19.0 || >=22.12.0"
      }
    },
    "node_modules/@oxlint/binding-linux-s390x-gnu": {
      "version": "1.91.0",
      "resolved": "https://registry.npmjs.org/@oxlint/binding-linux-s390x-gnu/-/binding-linux-s390x-gnu-1.91.0.tgz",
      "integrity": "sha512-sNvfLiUYQkVsLNUgIW24AEYTHSd2zZ1vAxXssPdjuQHTtCpRvQihYri6d5z5FY7w/QrcnB5+g9E+/sqmZq8tfA==",
      "cpu": [
        "s390x"
      ],
      "dev": true,
      "libc": [
        "glibc"
      ],
      "license": "MIT",
      "optional": true,
      "os": [
        "linux"
      ],
      "engines": {
        "node": "^20.19.0 || >=22.12.0"
      }
    },
    "node_modules/@oxlint/binding-linux-x64-gnu": {
      "version": "1.91.0",
      "resolved": "https://registry.npmjs.org/@oxlint/binding-linux-x64-gnu/-/binding-linux-x64-gnu-1.91.0.tgz",
      "integrity": "sha512-eA25ETvimhUZ89y5BcunNY7yv7qwG2I7V7dFQAU+mIEqZ57gBCXdIERl0yXOEt43zjsw0yK2gRKTc+twF706wQ==",
      "cpu": [
        "x64"
      ],
      "dev": true,
      "libc": [
        "glibc"
      ],
      "license": "MIT",
      "optional": true,
      "os": [
        "linux"
      ],
      "engines": {
        "node": "^20.19.0 || >=22.12.0"
      }
    },
    "node_modules/@oxlint/binding-linux-x64-musl": {
      "version": "1.91.0",
      "resolved": "https://registry.npmjs.org/@oxlint/binding-linux-x64-musl/-/binding-linux-x64-musl-1.91.0.tgz",
      "integrity": "sha512-4hZ4Z9K+OkcTpAHDoUTMg/8MModbM0aocrl9KnGzp9h5iKqjrXraEUZorYoVCT7xoK93CAHXgTndxRBrOjH/fA==",
      "cpu": [
        "x64"
      ],
      "dev": true,
      "libc": [
        "musl"
      ],
      "license": "MIT",
      "optional": true,
      "os": [
        "linux"
      ],
      "engines": {
        "node": "^20.19.0 || >=22.12.0"
      }
    },
    "node_modules/@oxlint/binding-openharmony-arm64": {
      "version": "1.91.0",
      "resolved": "https://registry.npmjs.org/@oxlint/binding-openharmony-arm64/-/binding-openharmony-arm64-1.91.0.tgz",
      "integrity": "sha512-gtqn4b0kLpGe46Qh7NHiR86wZpd+TLaesO106s7V3RG33r63VB94LW5qPKEDJX64osh3xfjnPFn1M0484bC7wQ==",
      "cpu": [
        "arm64"
      ],
      "dev": true,
      "license": "MIT",
      "optional": true,
      "os": [
        "openharmony"
      ],
      "engines": {
        "node": "^20.19.0 || >=22.12.0"
      }
    },
    "node_modules/@oxlint/binding-win32-arm64-msvc": {
      "version": "1.91.0",
      "resolved": "https://registry.npmjs.org/@oxlint/binding-win32-arm64-msvc/-/binding-win32-arm64-msvc-1.91.0.tgz",
      "integrity": "sha512-KQItBdsyHN28U3z/bEek6h9pvG3Uqv564QYO8K1bE/V7YRZgpHlRnfNKVPHkk4sfYKyPzEjCgW80QkImOLvJog==",
      "cpu": [
        "arm64"
      ],
      "dev": true,
      "license": "MIT",
      "optional": true,
      "os": [
        "win32"
      ],
      "engines": {
        "node": "^20.19.0 || >=22.12.0"
      }
    },
    "node_modules/@oxlint/binding-win32-ia32-msvc": {
      "version": "1.91.0",
      "resolved": "https://registry.npmjs.org/@oxlint/binding-win32-ia32-msvc/-/binding-win32-ia32-msvc-1.91.0.tgz",
      "integrity": "sha512-XFKqbbsQVmTgw+CyBKuzSZtAa45viom1naFfulKmkTFdDyDaBQaBqEz5J61TI8iwBynU+F8q7qPD+9mplZRhEg==",
      "cpu": [
        "ia32"
      ],
      "dev": true,
      "license": "MIT",
      "optional": true,
      "os": [
        "win32"
      ],
      "engines": {
        "node": "^20.19.0 || >=22.12.0"
      }
    },
    "node_modules/@oxlint/binding-win32-x64-msvc": {
      "version": "1.91.0",
      "resolved": "https://registry.npmjs.org/@oxlint/binding-win32-x64-msvc/-/binding-win32-x64-msvc-1.91.0.tgz",
      "integrity": "sha512-DmpK0PthG66Bcz5Y4JqNbzXltzyLQtg3ofYpd25+ejm7kQYUM78VL1uIP/ZFct2781mwUyBX37LatFPCTVp35A==",
      "cpu": [
        "x64"
      ],
      "dev": true,
      "license": "MIT",
      "optional": true,
      "os": [
        "win32"
      ],
      "engines": {
        "node": "^20.19.0 || >=22.12.0"
      }
    },
    "node_modules/@rc-component/async-validator": {
      "version": "6.0.0",
      "resolved": "https://registry.npmjs.org/@rc-component/async-validator/-/async-validator-6.0.0.tgz",
      "integrity": "sha512-D3AGQwdyE58gmvx6waVSXJ80JGO+IY5L2O8HDnSOex7JNlzB3GuN/4hyHNTdhy2qtOhkpbIjmeAN3tL993wKbA==",
      "license": "MIT",
      "dependencies": {
        "@babel/runtime": "^7.24.4"
      },
      "engines": {
        "node": ">=14.x"
      }
    },
    "node_modules/@rc-component/cascader": {
      "version": "1.26.0",
      "resolved": "https://registry.npmjs.org/@rc-component/cascader/-/cascader-1.26.0.tgz",
      "integrity": "sha512-x8n7/LKzdOcuo0+rzmLlMI7mwo2bkOzXS0BST8/X0XyD7NVBdC3xbXvL3/ZH6wsLAWBQAmkmJVrK3DKeDgqDMQ==",
      "license": "MIT",
      "dependencies": {
        "@rc-component/select": "~1.12.0",
        "@rc-component/tree": "~1.5.3",
        "@rc-component/util": "^1.14.0",
        "clsx": "^2.1.1"
      },
      "peerDependencies": {
        "react": ">=18.0.0",
        "react-dom": ">=18.0.0"
      }
    },
    "node_modules/@rc-component/checkbox": {
      "version": "2.0.0",
      "resolved": "https://registry.npmjs.org/@rc-component/checkbox/-/checkbox-2.0.0.tgz",
      "integrity": "sha512-3CXGPpAR9gsPKeO2N78HAPOzU30UdemD6HGJoWVJOpa6WleaGB5kzZj3v6bdTZab31YuWgY/RxV3VKPctn0DwQ==",
      "license": "MIT",
      "dependencies": {
        "@rc-component/util": "^1.3.0",
        "clsx": "^2.1.1"
      },
      "peerDependencies": {
        "react": ">=16.9.0",
        "react-dom": ">=16.9.0"
      }
    },
    "node_modules/@rc-component/collapse": {
      "version": "1.3.0",
      "resolved": "https://registry.npmjs.org/@rc-component/collapse/-/collapse-1.3.0.tgz",
      "integrity": "sha512-1pFv7V080Y2ba+MlW6R5arBbxz4EipC7YZmbyHT9ecfWtb1FPCBz9aOKKuX5cBBqdpM+jGDSNORuW4OM/QWIcg==",
      "license": "MIT",
      "dependencies": {
        "@babel/runtime": "^8.0.0",
        "@rc-component/motion": "^1.1.4",
        "@rc-component/util": "^1.13.0",
        "clsx": "^2.1.1"
      },
      "peerDependencies": {
        "react": ">=18.0.0",
        "react-dom": ">=18.0.0"
      }
    },
    "node_modules/@rc-component/collapse/node_modules/@babel/runtime": {
      "version": "8.1.0",
      "resolved": "https://registry.npmjs.org/@babel/runtime/-/runtime-8.1.0.tgz",
      "integrity": "sha512-MQye/pU7gzXerMzlhScFNH1u4Je6rR8cqJWSgAfD+rIwbbtwG8tVDegoI7sWfcXkfVRW09G7vk2vjxGIuKFfwg==",
      "license": "MIT"
    },
    "node_modules/@rc-component/color-picker": {
      "version": "3.1.1",
      "resolved": "https://registry.npmjs.org/@rc-component/color-picker/-/color-picker-3.1.1.tgz",
      "integrity": "sha512-OHaCHLHszCegdXmIq2ZRIZBN/EtpT6Wm8SG/gpzLATHbVKc/avvuKi+zlOuk05FTWvgaMmpxAko44uRJ3M+2pg==",
      "license": "MIT",
      "dependencies": {
        "@ant-design/fast-color": "^3.0.1",
        "@rc-component/util": "^1.3.0",
        "clsx": "^2.1.1"
      },
      "peerDependencies": {
        "react": ">=16.9.0",
        "react-dom": ">=16.9.0"
      }
    },
    "node_modules/@rc-component/context": {
      "version": "2.0.2",
      "resolved": "https://registry.npmjs.org/@rc-component/context/-/context-2.0.2.tgz",
      "integrity": "sha512-uiGpAlblCNlziHPwj4S4Iy/oemeuz/hR03mbiEjTCXwsqOIN3BOzsRMyDwpyO5Fm0vIEEJRUf9ZtbRLbhksuTA==",
      "license": "MIT",
      "dependencies": {
        "@rc-component/util": "^1.11.0"
      },
      "peerDependencies": {
        "react": ">=18.0.0",
        "react-dom": ">=18.0.0"
      }
    },
    "node_modules/@rc-component/dialog": {
      "version": "1.10.0",
      "resolved": "https://registry.npmjs.org/@rc-component/dialog/-/dialog-1.10.0.tgz",
      "integrity": "sha512-eDukNlz9vNszAGv7i3zKXdxEd3wgVmNxuJijYt8zvTh17QwTu8KK/bdURRd/lU4qaMzhO1HKKmMrwOnkaw0BvQ==",
      "license": "MIT",
      "dependencies": {
        "@rc-component/motion": "^1.3.3",
        "@rc-component/portal": "^2.1.0",
        "@rc-component/util": "^1.9.0",
        "clsx": "^2.1.1"
      },
      "peerDependencies": {
        "react": ">=18.0.0",
        "react-dom": ">=18.0.0"
      }
    },
    "node_modules/@rc-component/drawer": {
      "version": "1.4.2",
      "resolved": "https://registry.npmjs.org/@rc-component/drawer/-/drawer-1.4.2.tgz",
      "integrity": "sha512-1ib+fZEp6FBu+YvcIktm+nCQ+Q+qIpwpoaJH6opGr4ofh2QMq+qdr5DLC4oCf5qf3pcWX9lUWPYX652k4ini8Q==",
      "license": "MIT",
      "dependencies": {
        "@rc-component/motion": "^1.1.4",
        "@rc-component/portal": "^2.1.3",
        "@rc-component/util": "^1.9.0",
        "clsx": "^2.1.1"
      },
      "peerDependencies": {
        "react": ">=18.0.0",
        "react-dom": ">=18.0.0"
      }
    },
    "node_modules/@rc-component/dropdown": {
      "version": "2.0.1",
      "resolved": "https://registry.npmjs.org/@rc-component/dropdown/-/dropdown-2.0.1.tgz",
      "integrity": "sha512-ZZncN8mWNbC5U+YAUQUNXT/R5gOF7HxplEnK979CGjVVLvfp/ULb8IqE8sLU8bKVk7oWqv8cAt4DL0iGoGvNrA==",
      "license": "MIT",
      "dependencies": {
        "@rc-component/trigger": "^3.0.0",
        "@rc-component/util": "^1.11.1",
        "clsx": "^2.1.1"
      },
      "peerDependencies": {
        "react": ">=16.11.0",
        "react-dom": ">=16.11.0"
      }
    },
    "node_modules/@rc-component/form": {
      "version": "1.8.6",
      "resolved": "https://registry.npmjs.org/@rc-component/form/-/form-1.8.6.tgz",
      "integrity": "sha512-1EXVsSKPZC6kGrIqxVck7kAWM6T65b6et/n5wIcyiaIa41VrDshD0nVLHoBDEIZr2ATQsOP6icb4XQkNFMLBAw==",
      "license": "MIT",
      "dependencies": {
        "@rc-component/async-validator": "^6.0.0",
        "@rc-component/util": "^1.11.1",
        "clsx": "^2.1.1"
      },
      "engines": {
        "node": ">=8.x"
      },
      "peerDependencies": {
        "react": ">=16.9.0",
        "react-dom": ">=16.9.0"
      }
    },
    "node_modules/@rc-component/image": {
      "version": "1.10.0",
      "resolved": "https://registry.npmjs.org/@rc-component/image/-/image-1.10.0.tgz",
      "integrity": "sha512-BjeZCRQ+hw+4WAhvrw8rJvy5fckA2xpf/X2XQEOABUHvLTNB9inB98X3Mp54jYQ7g10DfWERQWHXeC4ylxp1Uw==",
      "license": "MIT",
      "dependencies": {
        "@rc-component/motion": "^1.0.0",
        "@rc-component/portal": "^2.1.2",
        "@rc-component/util": "^1.11.1",
        "clsx": "^2.1.1"
      },
      "peerDependencies": {
        "react": ">=16.9.0",
        "react-dom": ">=16.9.0"
      }
    },
    "node_modules/@rc-component/input": {
      "version": "1.4.1",
      "resolved": "https://registry.npmjs.org/@rc-component/input/-/input-1.4.1.tgz",
      "integrity": "sha512-NZF402PNixm56G6793DSz0zgDLtUf1eFR6XMI0cBbsRr71odJ295B/aJD2p0hliYJnm6X5pYxEMLcatRCpTjUQ==",
      "license": "MIT",
      "dependencies": {
        "@rc-component/resize-observer": "^1.1.1",
        "@rc-component/util": "^1.14.0",
        "clsx": "^2.1.1"
      },
      "peerDependencies": {
        "react": ">=16.0.0",
        "react-dom": ">=16.0.0"
      }
    },
    "node_modules/@rc-component/input-number": {
      "version": "1.8.0",
      "resolved": "https://registry.npmjs.org/@rc-component/input-number/-/input-number-1.8.0.tgz",
      "integrity": "sha512-6hyI17JGZ/P3LXEqDZ3fRmcdNVTAS6aBbZ/cvKu0xCz3v3IF5t8OxCddjy/oSCSBcu+iLh878BbHEgeqKBHQ3A==",
      "license": "MIT",
      "dependencies": {
        "@rc-component/mini-decimal": "^1.1.1",
        "@rc-component/util": "^1.14.0",
        "clsx": "^2.1.1"
      },
      "peerDependencies": {
        "react": ">=16.9.0",
        "react-dom": ">=16.9.0"
      }
    },
    "node_modules/@rc-component/listy": {
      "version": "1.4.0",
      "resolved": "https://registry.npmjs.org/@rc-component/listy/-/listy-1.4.0.tgz",
      "integrity": "sha512-enNtH2D3nU00qqP+YFxG3V3rnaXpN6HecFUIc/Q5SjxFmg8Ab20os1odn90Bam5y+ZIiOh52HUqvu4HwZv8pkQ==",
      "license": "MIT",
      "dependencies": {
        "@rc-component/motion": "^1.1.4",
        "@rc-component/portal": "^2.0.0",
        "@rc-component/resize-observer": "^1.0.0",
        "@rc-component/util": "^1.3.1",
        "@rc-component/virtual-list": "^1.4.0",
        "clsx": "^2.1.1"
      },
      "peerDependencies": {
        "react": ">=18.0.0",
        "react-dom": ">=18.0.0"
      }
    },
    "node_modules/@rc-component/mentions": {
      "version": "1.14.1",
      "resolved": "https://registry.npmjs.org/@rc-component/mentions/-/mentions-1.14.1.tgz",
      "integrity": "sha512-Ra4462KKaiAkwRklJpYZPznWssCf0LjFKIhHaxuha1rwdrTY1UBeYSzfqj7ux7S2/AqjR9k60U5PijFToNma/Q==",
      "license": "MIT",
      "dependencies": {
        "@rc-component/input": "~1.4.1",
        "@rc-component/menu": "~1.6.0",
        "@rc-component/trigger": "^3.0.0",
        "@rc-component/util": "^1.14.0",
        "clsx": "^2.1.1"
      },
      "peerDependencies": {
        "react": ">=16.9.0",
        "react-dom": ">=16.9.0"
      }
    },
    "node_modules/@rc-component/menu": {
      "version": "1.6.1",
      "resolved": "https://registry.npmjs.org/@rc-component/menu/-/menu-1.6.1.tgz",
      "integrity": "sha512-lLSVm9BxDHgydKnbOX8L/dgVEMN4cJq/xTuD7YY7aBcP7LYQNm+cqx5YPDPTFPj9E50cMJTiTe7EqYaGuHsw9Q==",
      "license": "MIT",
      "dependencies": {
        "@rc-component/motion": "^1.1.4",
        "@rc-component/overflow": "^1.0.0",
        "@rc-component/trigger": "^3.0.0",
        "@rc-component/util": "^1.13.0",
        "clsx": "^2.1.1"
      },
      "peerDependencies": {
        "react": ">=18.0.0",
        "react-dom": ">=18.0.0"
      }
    },
    "node_modules/@rc-component/mini-decimal": {
      "version": "1.1.4",
      "resolved": "https://registry.npmjs.org/@rc-component/mini-decimal/-/mini-decimal-1.1.4.tgz",
      "integrity": "sha512-xiuXcaCwyOWpD8a8scdExFl+bntNphAW8XeenL1ig2en0AAZY0Pcp4pC0dI22qJ+NvxKn9RoNIoRdqYU3BLH4w==",
      "license": "MIT",
      "dependencies": {
        "@babel/runtime": "^7.18.0"
      },
      "engines": {
        "node": ">=8.x"
      }
    },
    "node_modules/@rc-component/motion": {
      "version": "1.3.3",
      "resolved": "https://registry.npmjs.org/@rc-component/motion/-/motion-1.3.3.tgz",
      "integrity": "sha512-Xh3IszxvlSv3/PLYFyC2UZi9LNB83yOnkB/LNmRzaypZLvkhqUIPS7MQpGZcCMWrNsXV2p6YTSWbSGvFpEle9A==",
      "license": "MIT",
      "dependencies": {
        "@rc-component/util": "^1.11.0",
        "clsx": "^2.1.1"
      },
      "peerDependencies": {
        "react": ">=16.9.0",
        "react-dom": ">=16.9.0"
      }
    },
    "node_modules/@rc-component/mutate-observer": {
      "version": "2.0.1",
      "resolved": "https://registry.npmjs.org/@rc-component/mutate-observer/-/mutate-observer-2.0.1.tgz",
      "integrity": "sha512-AyarjoLU5YlxuValRi+w8JRH2Z84TBbFO2RoGWz9d8bSu0FqT8DtugH3xC3BV7mUwlmROFauyWuXFuq4IFbH+w==",
      "license": "MIT",
      "dependencies": {
        "@rc-component/util": "^1.2.0"
      },
      "engines": {
        "node": ">=8.x"
      },
      "peerDependencies": {
        "react": ">=16.9.0",
        "react-dom": ">=16.9.0"
      }
    },
    "node_modules/@rc-component/notification": {
      "version": "2.1.1",
      "resolved": "https://registry.npmjs.org/@rc-component/notification/-/notification-2.1.1.tgz",
      "integrity": "sha512-HD+Gx/HUjivBI6GZtfPVLjvOJZybSEIoE2upnmoVg4w9vZQHMaIPWP6B52cHWOGg+u48HBbO+HnyVNN8AKQxgQ==",
      "license": "MIT",
      "dependencies": {
        "@rc-component/motion": "^1.1.4",
        "@rc-component/util": "^1.13.0",
        "clsx": "^2.1.1"
      },
      "engines": {
        "node": ">=8.x"
      },
      "peerDependencies": {
        "react": ">=18.0.0",
        "react-dom": ">=18.0.0"
      }
    },
    "node_modules/@rc-component/overflow": {
      "version": "1.0.1",
      "resolved": "https://registry.npmjs.org/@rc-component/overflow/-/overflow-1.0.1.tgz",
      "integrity": "sha512-syfmgAABaHCnCDzPwHZ/2tuvIcpOO3jefYZMmfkN+pmo8HKTzsfhS57vxo4ksPdN0By+uWVJhJWNFozNBxi2eA==",
      "license": "MIT",
      "dependencies": {
        "@babel/runtime": "^7.11.1",
        "@rc-component/resize-observer": "^1.0.1",
        "@rc-component/util": "^1.4.0",
        "clsx": "^2.1.1"
      },
      "peerDependencies": {
        "react": ">=16.9.0",
        "react-dom": ">=16.9.0"
      }
    },
    "node_modules/@rc-component/pagination": {
      "version": "1.7.0",
      "resolved": "https://registry.npmjs.org/@rc-component/pagination/-/pagination-1.7.0.tgz",
      "integrity": "sha512-bG3H6gNTABAX9wIRjonxld2SU8C4wvpq/8Xgg30oQWsunRTtUeIlM7J+9UvJAC0CXgG9ZFpoiQ+vbyOuXCcveA==",
      "license": "MIT",
      "dependencies": {
        "@rc-component/util": "^1.13.0",
        "clsx": "^2.1.1"
      },
      "peerDependencies": {
        "react": ">=16.9.0",
        "react-dom": ">=16.9.0"
      }
    },
    "node_modules/@rc-component/picker": {
      "version": "1.17.0",
      "resolved": "https://registry.npmjs.org/@rc-component/picker/-/picker-1.17.0.tgz",
      "integrity": "sha512-r+fJajCeT2gIVzuOSX+M2jjMglCYLa2b7ESZbD1IYrhOBhnHN3H0rSrbcThi/XRumlz1qWMncnC1WHQTzPolSg==",
      "license": "MIT",
      "dependencies": {
        "@rc-component/overflow": "^1.0.0",
        "@rc-component/resize-observer": "^1.0.0",
        "@rc-component/trigger": "^3.6.15",
        "@rc-component/util": "^1.14.0",
        "clsx": "^2.1.1"
      },
      "engines": {
        "node": ">=12.x"
      },
      "peerDependencies": {
        "date-fns": ">= 2.x",
        "dayjs": ">= 1.x",
        "luxon": ">= 3.x",
        "moment": ">= 2.x",
        "react": ">=16.9.0",
        "react-dom": ">=16.9.0"
      },
      "peerDependenciesMeta": {
        "date-fns": {
          "optional": true
        },
        "dayjs": {
          "optional": true
        },
        "luxon": {
          "optional": true
        },
        "moment": {
          "optional": true
        }
      }
    },
    "node_modules/@rc-component/portal": {
      "version": "2.2.1",
      "resolved": "https://registry.npmjs.org/@rc-component/portal/-/portal-2.2.1.tgz",
      "integrity": "sha512-ck+r1kW/JSv0wxPji3KN2ss9K6Z0qqwusw/mf/0JobXhZ8hC2ejZwCJObW/SvDi0uhA0VzmCnx0CaCci95tcmA==",
      "license": "MIT",
      "dependencies": {
        "@rc-component/util": "^1.11.0",
        "clsx": "^2.1.1"
      },
      "engines": {
        "node": ">=12.x"
      },
      "peerDependencies": {
        "react": ">=18.0.0",
        "react-dom": ">=18.0.0"
      }
    },
    "node_modules/@rc-component/progress": {
      "version": "1.1.0",
      "resolved": "https://registry.npmjs.org/@rc-component/progress/-/progress-1.1.0.tgz",
      "integrity": "sha512-4IjvlwckYBxp6kauIkjSGNNXKIpuU5PoBnAIME4fYoQABBt0HAzyM0Sz0EEnaJiifRu3wTOwE5GFy4hzJthBxA==",
      "license": "MIT",
      "dependencies": {
        "@rc-component/util": "^1.11.1",
        "clsx": "^2.1.1"
      },
      "peerDependencies": {
        "react": ">=16.9.0",
        "react-dom": ">=16.9.0"
      }
    },
    "node_modules/@rc-component/qrcode": {
      "version": "2.0.0",
      "resolved": "https://registry.npmjs.org/@rc-component/qrcode/-/qrcode-2.0.0.tgz",
      "integrity": "sha512-aAv3QhPP1xyafuTZOxub6a54pCeBnN3IwQkpETrBtthq4BL5IgxnCbuoBWPDpdLw1y1j6BgBUCAKV92+yX06Dw==",
      "license": "MIT",
      "dependencies": {
        "@babel/runtime": "^7.24.7"
      },
      "engines": {
        "node": ">=8.x"
      },
      "peerDependencies": {
        "react": ">=16.9.0",
        "react-dom": ">=16.9.0"
      }
    },
    "node_modules/@rc-component/rate": {
      "version": "1.0.1",
      "resolved": "https://registry.npmjs.org/@rc-component/rate/-/rate-1.0.1.tgz",
      "integrity": "sha512-bkXxeBqDpl5IOC7yL7GcSYjQx9G8H+6kLYQnNZWeBYq2OYIv1MONd6mqKTjnnJYpV0cQIU2z3atdW0j1kttpTw==",
      "license": "MIT",
      "dependencies": {
        "@rc-component/util": "^1.3.0",
        "clsx": "^2.1.1"
      },
      "engines": {
        "node": ">=8.x"
      },
      "peerDependencies": {
        "react": ">=16.9.0",
        "react-dom": ">=16.9.0"
      }
    },
    "node_modules/@rc-component/resize-observer": {
      "version": "1.1.2",
      "resolved": "https://registry.npmjs.org/@rc-component/resize-observer/-/resize-observer-1.1.2.tgz",
      "integrity": "sha512-t/Bb0W8uvL4PYKAB3YcChC+DlHh0Wt5kM7q/J+0qpVEUMLe7Hk5zuvc9km0hMnTFPSx5Z7Wu/fzCLN6erVLE8Q==",
      "license": "MIT",
      "dependencies": {
        "@rc-component/util": "^1.2.0"
      },
      "peerDependencies": {
        "react": ">=16.9.0",
        "react-dom": ">=16.9.0"
      }
    },
    "node_modules/@rc-component/segmented": {
      "version": "1.4.0",
      "resolved": "https://registry.npmjs.org/@rc-component/segmented/-/segmented-1.4.0.tgz",
      "integrity": "sha512-NZlpKGSplOYlmF5ukUF1fCLr0ns5WfjNoqMlMkf4AHP0iu90wyiP7hn2qZKRHEuRlG4CvEEz/lF9qRiYnLTofQ==",
      "license": "MIT",
      "dependencies": {
        "@babel/runtime": "^8.0.0",
        "@rc-component/motion": "^1.1.4",
        "@rc-component/util": "^1.11.1",
        "clsx": "^2.1.1"
      },
      "peerDependencies": {
        "react": ">=16.0.0",
        "react-dom": ">=16.0.0"
      }
    },
    "node_modules/@rc-component/segmented/node_modules/@babel/runtime": {
      "version": "8.1.0",
      "resolved": "https://registry.npmjs.org/@babel/runtime/-/runtime-8.1.0.tgz",
      "integrity": "sha512-MQye/pU7gzXerMzlhScFNH1u4Je6rR8cqJWSgAfD+rIwbbtwG8tVDegoI7sWfcXkfVRW09G7vk2vjxGIuKFfwg==",
      "license": "MIT"
    },
    "node_modules/@rc-component/select": {
      "version": "1.12.0",
      "resolved": "https://registry.npmjs.org/@rc-component/select/-/select-1.12.0.tgz",
      "integrity": "sha512-S3YCqh6GnXL47MkA7Jb1SQdiinfUeygBkCpWhWFVH3nrOzObOiNobkX8HPHomjhpiVRDa/9ESszhPnfyuubFFw==",
      "license": "MIT",
      "dependencies": {
        "@rc-component/overflow": "^1.0.0",
        "@rc-component/trigger": "^3.0.0",
        "@rc-component/util": "^1.14.0",
        "@rc-component/virtual-list": "^1.2.0",
        "clsx": "^2.1.1"
      },
      "engines": {
        "node": ">=8.x"
      },
      "peerDependencies": {
        "react": "*",
        "react-dom": "*"
      }
    },
    "node_modules/@rc-component/slider": {
      "version": "1.2.1",
      "resolved": "https://registry.npmjs.org/@rc-component/slider/-/slider-1.2.1.tgz",
      "integrity": "sha512-viYU/3Vy8dXfTOAB/5rNkNHIsHJQ7DwK+sdQ5L76qDHhL8RtLfwsR7pYTUFfmKUgSAhSzEQolmfuDeIx3/fBJQ==",
      "license": "MIT",
      "dependencies": {
        "@rc-component/util": "^1.13.0",
        "clsx": "^2.1.1"
      },
      "engines": {
        "node": ">=8.x"
      },
      "peerDependencies": {
        "react": ">=16.9.0",
        "react-dom": ">=16.9.0"
      }
    },
    "node_modules/@rc-component/steps": {
      "version": "1.2.3",
      "resolved": "https://registry.npmjs.org/@rc-component/steps/-/steps-1.2.3.tgz",
      "integrity": "sha512-/b9gHcvDGjTDWJZW7+1kKFvzs0jrEeQ8mFvvIgX+h7xNT0FsOYODJYKjyJR4fPbvMBCfCOEqaBK66HBxov5BQA==",
      "license": "MIT",
      "dependencies": {
        "@rc-component/util": "^1.11.1",
        "clsx": "^2.1.1"
      },
      "engines": {
        "node": ">=8.x"
      },
      "peerDependencies": {
        "react": ">=16.9.0",
        "react-dom": ">=16.9.0"
      }
    },
    "node_modules/@rc-component/switch": {
      "version": "1.0.3",
      "resolved": "https://registry.npmjs.org/@rc-component/switch/-/switch-1.0.3.tgz",
      "integrity": "sha512-Jgi+EbOBquje/XNdofr7xbJQZPYJP+BlPfR0h+WN4zFkdtB2EWqEfvkXJWeipflwjWip0/17rNbxEAqs8hVHfw==",
      "license": "MIT",
      "dependencies": {
        "@rc-component/util": "^1.3.0",
        "clsx": "^2.1.1"
      },
      "peerDependencies": {
        "react": ">=16.9.0",
        "react-dom": ">=16.9.0"
      }
    },
    "node_modules/@rc-component/table": {
      "version": "1.12.0",
      "resolved": "https://registry.npmjs.org/@rc-component/table/-/table-1.12.0.tgz",
      "integrity": "sha512-uyrnUDucOKR7BeXRtw3v2CM/LkuXjbvFhM1+HFdUc11Vkfc4aEXgHjPXvi6jKK8NuS3Yt4wMgBuLVIRTPJoqwQ==",
      "license": "MIT",
      "dependencies": {
        "@rc-component/context": "^2.0.1",
        "@rc-component/resize-observer": "^1.0.0",
        "@rc-component/util": "^1.11.1",
        "@rc-component/virtual-list": "^1.0.1",
        "clsx": "^2.1.1"
      },
      "engines": {
        "node": ">=8.x"
      },
      "peerDependencies": {
        "react": ">=18.0.0",
        "react-dom": ">=18.0.0"
      }
    },
    "node_modules/@rc-component/tabs": {
      "version": "2.0.0",
      "resolved": "https://registry.npmjs.org/@rc-component/tabs/-/tabs-2.0.0.tgz",
      "integrity": "sha512-gpknpprmgyPXdDJ4TJ2NIVNbHc+S43bb4G1iAESq5DYCQwT6zGURWE/1uGtCoyQBZ+ySk2Tx+fekpbw9GafvoQ==",
      "license": "MIT",
      "dependencies": {
        "@rc-component/dropdown": "~2.0.0",
        "@rc-component/menu": "~1.6.0",
        "@rc-component/motion": "^1.1.3",
        "@rc-component/resize-observer": "^1.0.0",
        "@rc-component/util": "^1.13.0",
        "clsx": "^2.1.1"
      },
      "engines": {
        "node": ">=8.x"
      },
      "peerDependencies": {
        "react": ">=16.9.0",
        "react-dom": ">=16.9.0"
      }
    },
    "node_modules/@rc-component/tooltip": {
      "version": "1.5.2",
      "resolved": "https://registry.npmjs.org/@rc-component/tooltip/-/tooltip-1.5.2.tgz",
      "integrity": "sha512-VLq4BclU3LgRe46g2hTr2bdsM8tFYs7dVwpuD88rPNNg4lCGe8mBSS4FiRzYzS+ffnZ46y4SI8KYKo9K7qBnhw==",
      "license": "MIT",
      "dependencies": {
        "@rc-component/trigger": "^3.10.0",
        "@rc-component/util": "^1.11.1",
        "clsx": "^2.1.1"
      },
      "peerDependencies": {
        "react": ">=18.0.0",
        "react-dom": ">=18.0.0"
      }
    },
    "node_modules/@rc-component/tour": {
      "version": "2.4.0",
      "resolved": "https://registry.npmjs.org/@rc-component/tour/-/tour-2.4.0.tgz",
      "integrity": "sha512-aui4r4TqmTzwaBgcQxHYep8kM8PTjZFufjokObpy35KfFeZ0k9ArquWFZqegQlH24P14t+F0qO0mGTgzlav1yg==",
      "license": "MIT",
      "dependencies": {
        "@rc-component/portal": "^2.2.0",
        "@rc-component/trigger": "^3.0.0",
        "@rc-component/util": "^1.7.0",
        "clsx": "^2.1.1"
      },
      "engines": {
        "node": ">=8.x"
      },
      "peerDependencies": {
        "react": ">=16.9.0",
        "react-dom": ">=16.9.0"
      }
    },
    "node_modules/@rc-component/tree": {
      "version": "1.5.3",
      "resolved": "https://registry.npmjs.org/@rc-component/tree/-/tree-1.5.3.tgz",
      "integrity": "sha512-Uk4AFu3FQg+WfeFa+KtfQtuQmgV6Wc+ZQdeJeOpsJyu65bcGAp43PiHlx9xhW06BS+OUyzUc0pvwM9PqFZvB+Q==",
      "license": "MIT",
      "dependencies": {
        "@rc-component/motion": "^1.0.0",
        "@rc-component/util": "^1.13.0",
        "@rc-component/virtual-list": "^1.2.0",
        "clsx": "^2.1.1"
      },
      "engines": {
        "node": ">=10.x"
      },
      "peerDependencies": {
        "react": "*",
        "react-dom": "*"
      }
    },
    "node_modules/@rc-component/tree-select": {
      "version": "1.19.0",
      "resolved": "https://registry.npmjs.org/@rc-component/tree-select/-/tree-select-1.19.0.tgz",
      "integrity": "sha512-LlZTsnShZkSJpOJ7XuLmhSNUqyaYl1OUbdRzdgaqcyZyYydOyWb8GC0wxHMeyL3qau3kNg/r3fo6gqASHQ2uog==",
      "license": "MIT",
      "dependencies": {
        "@rc-component/select": "~1.12.0",
        "@rc-component/tree": "~1.5.3",
        "@rc-component/util": "^1.14.0",
        "clsx": "^2.1.1"
      },
      "peerDependencies": {
        "react": "*",
        "react-dom": "*"
      }
    },
    "node_modules/@rc-component/trigger": {
      "version": "3.10.1",
      "resolved": "https://registry.npmjs.org/@rc-component/trigger/-/trigger-3.10.1.tgz",
      "integrity": "sha512-mXlDN0IXdtV8Yqqm8195ECCyrbmfvvfKvwVvSlH0+qvKD6BUF8gRhEjSy0FOcD1+CcDRHgTiX99LoxfQrmh3Cw==",
      "license": "MIT",
      "dependencies": {
        "@rc-component/motion": "^1.3.3",
        "@rc-component/portal": "^2.2.1",
        "@rc-component/resize-observer": "^1.1.2",
        "@rc-component/util": "^1.11.1",
        "clsx": "^2.1.1"
      },
      "engines": {
        "node": ">=8.x"
      },
      "peerDependencies": {
        "react": ">=18.0.0",
        "react-dom": ">=18.0.0"
      }
    },
    "node_modules/@rc-component/upload": {
      "version": "1.1.1",
      "resolved": "https://registry.npmjs.org/@rc-component/upload/-/upload-1.1.1.tgz",
      "integrity": "sha512-GvYWSKeaJTOxxC5p6+nOSadzfvXA1h8C/iHFPFZX+szH3JUXrvs+DLiW8YUTBgvMh8m63mJeHrlYlJzAlg+pDA==",
      "license": "MIT",
      "dependencies": {
        "@rc-component/util": "^1.11.1",
        "clsx": "^2.1.1"
      },
      "peerDependencies": {
        "react": ">=16.9.0",
        "react-dom": ">=16.9.0"
      }
    },
    "node_modules/@rc-component/util": {
      "version": "1.14.0",
      "resolved": "https://registry.npmjs.org/@rc-component/util/-/util-1.14.0.tgz",
      "integrity": "sha512-qFpkGBCiyN3NNAU+FOnZdcdz7A/rXCg3JdQk+bujUKAExZgRqzf2yy1f4YN63Lwctic5FcK9rgjQ6aWbykqwEw==",
      "license": "MIT",
      "dependencies": {
        "is-mobile": "^5.0.0",
        "react-is": "^19.2.7"
      },
      "peerDependencies": {
        "react": ">=18.0.0",
        "react-dom": ">=18.0.0"
      }
    },
    "node_modules/@rc-component/virtual-list": {
      "version": "1.6.0",
      "resolved": "https://registry.npmjs.org/@rc-component/virtual-list/-/virtual-list-1.6.0.tgz",
      "integrity": "sha512-aHPlTWVtfgDmzb4oJNrqBW1yeEdFeIS28EoJLQ/dGBgZPRlrQ84c2Rk/Il6JxDUV5P7FDtNFD0aXc7EB22kR3Q==",
      "license": "MIT",
      "dependencies": {
        "@babel/runtime": "^8.0.0",
        "@rc-component/resize-observer": "^1.0.1",
        "@rc-component/util": "^1.4.0",
        "clsx": "^2.1.1"
      },
      "engines": {
        "node": ">=8.x"
      },
      "peerDependencies": {
        "react": ">=18.0.0",
        "react-dom": ">=18.0.0"
      }
    },
    "node_modules/@rc-component/virtual-list/node_modules/@babel/runtime": {
      "version": "8.1.0",
      "resolved": "https://registry.npmjs.org/@babel/runtime/-/runtime-8.1.0.tgz",
      "integrity": "sha512-MQye/pU7gzXerMzlhScFNH1u4Je6rR8cqJWSgAfD+rIwbbtwG8tVDegoI7sWfcXkfVRW09G7vk2vjxGIuKFfwg==",
      "license": "MIT"
    },
    "node_modules/@rolldown/binding-android-arm-eabi": {
      "version": "1.2.16",
      "resolved": "https://registry.npmjs.org/@rolldown/binding-android-arm-eabi/-/binding-android-arm-eabi-1.2.16.tgz",
      "integrity": "sha512-ia3DwAs0OsMGS7+IConptSiyk9pEXkOx/AbJ2n/lAGxH3QkWQus1t8d7gnAT38FCU2sQu8lUbeR6AiZFv4JxaA==",
      "cpu": [
        "arm"
      ],
      "dev": true,
      "license": "MIT",
      "optional": true,
      "os": [
        "android"
      ],
      "engines": {
        "node": "^20.19.0 || >=22.12.0"
      }
    },
    "node_modules/@rolldown/binding-android-arm64": {
      "version": "1.2.16",
      "resolved": "https://registry.npmjs.org/@rolldown/binding-android-arm64/-/binding-android-arm64-1.2.16.tgz",
      "integrity": "sha512-kx5wBiMB6E7TEvpl2B9gjLU004BkvEm2Dr941BFjx/SontPwSzNuQUIoVKxHHoSjpFIfHMmcguyLOtyn0hObRg==",
      "cpu": [
        "arm64"
      ],
      "dev": true,
      "license": "MIT",
      "optional": true,
      "os": [
        "android"
      ],
      "engines": {
        "node": "^20.19.0 || >=22.12.0"
      }
    },
    "node_modules/@rolldown/binding-darwin-arm64": {
      "version": "1.2.16",
      "resolved": "https://registry.npmjs.org/@rolldown/binding-darwin-arm64/-/binding-darwin-arm64-1.2.16.tgz",
      "integrity": "sha512-qslZrXnKJU4cUpjoAmtAo/KQM9e2IRMlmpig6Zpwj+8KWxW8v+nkAf9216Bsek9lOC1jvg2yCjygCFo2f83msQ==",
      "cpu": [
        "arm64"
      ],
      "dev": true,
      "license": "MIT",
      "optional": true,
      "os": [
        "darwin"
      ],
      "engines": {
        "node": "^20.19.0 || >=22.12.0"
      }
    },
    "node_modules/@rolldown/binding-darwin-x64": {
      "version": "1.2.16",
      "resolved": "https://registry.npmjs.org/@rolldown/binding-darwin-x64/-/binding-darwin-x64-1.2.16.tgz",
      "integrity": "sha512-FdF+y48ND13eAyM2mQn+85kvAqNlvRWROy2rhgA463X/0Gv4vGtazZtfaF1mRBLscYvtOlh4QnLjOWiFzX69OQ==",
      "cpu": [
        "x64"
      ],
      "dev": true,
      "license": "MIT",
      "optional": true,
      "os": [
        "darwin"
      ],
      "engines": {
        "node": "^20.19.0 || >=22.12.0"
      }
    },
    "node_modules/@rolldown/binding-freebsd-x64": {
      "version": "1.2.16",
      "resolved": "https://registry.npmjs.org/@rolldown/binding-freebsd-x64/-/binding-freebsd-x64-1.2.16.tgz",
      "integrity": "sha512-ddjqFM5e95AgLbUPtKIS7V1KTVlA0RUgCVr5mn+/IEhsdy3pr+Vuj/HZ7nlMN2FyxIwUktOH1LEPIQXO1v9y1Q==",
      "cpu": [
        "x64"
      ],
      "dev": true,
      "license": "MIT",
      "optional": true,
      "os": [
        "freebsd"
      ],
      "engines": {
        "node": "^20.19.0 || >=22.12.0"
      }
    },
    "node_modules/@rolldown/binding-linux-arm-gnueabihf": {
      "version": "1.2.16",
      "resolved": "https://registry.npmjs.org/@rolldown/binding-linux-arm-gnueabihf/-/binding-linux-arm-gnueabihf-1.2.16.tgz",
      "integrity": "sha512-tHdKWbFkFBI687iim3LIyIvyL7j66VvQYkDPss5Stn/qyE2tWkR1YD0dXmXPFKKqT/o5ZEJVsaRsWS2meQwGOA==",
      "cpu": [
        "arm"
      ],
      "dev": true,
      "license": "MIT",
      "optional": true,
      "os": [
        "linux"
      ],
      "engines": {
        "node": "^20.19.0 || >=22.12.0"
      }
    },
    "node_modules/@rolldown/binding-linux-arm64-gnu": {
      "version": "1.2.16",
      "resolved": "https://registry.npmjs.org/@rolldown/binding-linux-arm64-gnu/-/binding-linux-arm64-gnu-1.2.16.tgz",
      "integrity": "sha512-FJiLGAblPBMlBEdbOqw6kW6QcXDWAf/oJu7gYs9ZJZwmg+K+/zjFLxPTIY9izJUzxzc24FHvmseyA0IvJSl17w==",
      "cpu": [
        "arm64"
      ],
      "dev": true,
      "libc": [
        "glibc"
      ],
      "license": "MIT",
      "optional": true,
      "os": [
        "linux"
      ],
      "engines": {
        "node": "^20.19.0 || >=22.12.0"
      }
    },
    "node_modules/@rolldown/binding-linux-arm64-musl": {
      "version": "1.2.16",
      "resolved": "https://registry.npmjs.org/@rolldown/binding-linux-arm64-musl/-/binding-linux-arm64-musl-1.2.16.tgz",
      "integrity": "sha512-hrJpblMsrQ58U9veWpbXzkhV5zStunds6HWLprqq1qauvgBr1E6P+24kLj6lSLI9vjRn/RYpjprhkHQPKGWpNg==",
      "cpu": [
        "arm64"
      ],
      "dev": true,
      "libc": [
        "musl"
      ],
      "license": "MIT",
      "optional": true,
      "os": [
        "linux"
      ],
      "engines": {
        "node": "^20.19.0 || >=22.12.0"
      }
    },
    "node_modules/@rolldown/binding-linux-ppc64-gnu": {
      "version": "1.2.16",
      "resolved": "https://registry.npmjs.org/@rolldown/binding-linux-ppc64-gnu/-/binding-linux-ppc64-gnu-1.2.16.tgz",
      "integrity": "sha512-qJd/dC6j6CwLG9/s/RP2nb1RZ0GIgj7Ioj7x/SYa3RzjVrlzrmH0fhIOpfvqQDeIsdP0loi+kHaMhJzY1PBIaA==",
      "cpu": [
        "ppc64"
      ],
      "dev": true,
      "libc": [
        "glibc"
      ],
      "license": "MIT",
      "optional": true,
      "os": [
        "linux"
      ],
      "engines": {
        "node": "^20.19.0 || >=22.12.0"
      }
    },
    "node_modules/@rolldown/binding-linux-s390x-gnu": {
      "version": "1.2.16",
      "resolved": "https://registry.npmjs.org/@rolldown/binding-linux-s390x-gnu/-/binding-linux-s390x-gnu-1.2.16.tgz",
      "integrity": "sha512-Vx7Xg5uUJuNcujJjI70OICaH0EYj80BtOLZTSN7uOYg8QOLlyKnaG0IW7Fn/J0IpJsaKzmDKMhOQv1JBM9m9vg==",
      "cpu": [
        "s390x"
      ],
      "dev": true,
      "libc": [
        "glibc"
      ],
      "license": "MIT",
      "optional": true,
      "os": [
        "linux"
      ],
      "engines": {
        "node": "^20.19.0 || >=22.12.0"
      }
    },
    "node_modules/@rolldown/binding-linux-x64-gnu": {
      "version": "1.2.16",
      "resolved": "https://registry.npmjs.org/@rolldown/binding-linux-x64-gnu/-/binding-linux-x64-gnu-1.2.16.tgz",
      "integrity": "sha512-TNKhgE3uJTsTzatUSSYt0Kgo+Oa2uSlSjz4r1aEIea7HX6ULBym4fAlYUhG1i6pjNf2njfCUAfKwr6C3E9Xg1w==",
      "cpu": [
        "x64"
      ],
      "dev": true,
      "libc": [
        "glibc"
      ],
      "license": "MIT",
      "optional": true,
      "os": [
        "linux"
      ],
      "engines": {
        "node": "^20.19.0 || >=22.12.0"
      }
    },
    "node_modules/@rolldown/binding-linux-x64-musl": {
      "version": "1.2.16",
      "resolved": "https://registry.npmjs.org/@rolldown/binding-linux-x64-musl/-/binding-linux-x64-musl-1.2.16.tgz",
      "integrity": "sha512-7chXdpjXZ8qG0+mIxECN3cT9kvhZ3/oZhMX6Pp876P7CDrIy8nJswva6Mq357JR7eYXfuskwZxMeV1SzoZdHrA==",
      "cpu": [
        "x64"
      ],
      "dev": true,
      "libc": [
        "musl"
      ],
      "license": "MIT",
      "optional": true,
      "os": [
        "linux"
      ],
      "engines": {
        "node": "^20.19.0 || >=22.12.0"
      }
    },
    "node_modules/@rolldown/binding-openharmony-arm64": {
      "version": "1.2.16",
      "resolved": "https://registry.npmjs.org/@rolldown/binding-openharmony-arm64/-/binding-openharmony-arm64-1.2.16.tgz",
      "integrity": "sha512-Kwjt+7uNTJK5/MDkGWGVO2KQPnj8yAV75dMpfwyHZrJSXWHrniOB0aUEWlVYf3H1hOqFLIStLdM5QXq6bnKmOQ==",
      "cpu": [
        "arm64"
      ],
      "dev": true,
      "license": "MIT",
      "optional": true,
      "os": [
        "openharmony"
      ],
      "engines": {
        "node": "^20.19.0 || >=22.12.0"
      }
    },
    "node_modules/@rolldown/binding-win32-arm64-msvc": {
      "version": "1.2.16",
      "resolved": "https://registry.npmjs.org/@rolldown/binding-win32-arm64-msvc/-/binding-win32-arm64-msvc-1.2.16.tgz",
      "integrity": "sha512-/LH6WfjDRXXJz/p5xl4TmU+jpcnwcxbKEQBW/GZE0JHfN0lGIyTtsUEGaQ/q/GikkGJ2yLKe6pwm7AnEWO8pdw==",
      "cpu": [
        "arm64"
      ],
      "dev": true,
      "license": "MIT",
      "optional": true,
      "os": [
        "win32"
      ],
      "engines": {
        "node": "^20.19.0 || >=22.12.0"
      }
    },
    "node_modules/@rolldown/binding-win32-x64-msvc": {
      "version": "1.2.16",
      "resolved": "https://registry.npmjs.org/@rolldown/binding-win32-x64-msvc/-/binding-win32-x64-msvc-1.2.16.tgz",
      "integrity": "sha512-1lv1KvX0Z871zfk7vw+dnXMMnHNyDwMzWG8Kv3HxDXMOhzCX4SHc7HK319fInP0i+0p9D8brkfzL7pJOaGl+tw==",
      "cpu": [
        "x64"
      ],
      "dev": true,
      "license": "MIT",
      "optional": true,
      "os": [
        "win32"
      ],
      "engines": {
        "node": "^20.19.0 || >=22.12.0"
      }
    },
    "node_modules/@rolldown/pluginutils": {
      "version": "1.0.1",
      "resolved": "https://registry.npmjs.org/@rolldown/pluginutils/-/pluginutils-1.0.1.tgz",
      "integrity": "sha512-2j9bGt5Jh8hj+vPtgzPtl72j0yRxHAyumoo6TNfAjsLB04UtpSvPbPcDcBMxz7n+9CYB0c1GxQFxYRg2jimqGw==",
      "dev": true,
      "license": "MIT"
    },
    "node_modules/@types/node": {
      "version": "24.19.2",
      "resolved": "https://registry.npmjs.org/@types/node/-/node-24.19.2.tgz",
      "integrity": "sha512-93d49wCWJkCyN87MxLpNN6KXPCwFw7bVUg79mGUV1OS40JGWwVCr8n61DXCSqz7CV6/VfPkb7xec7uP2M+QHWQ==",
      "dev": true,
      "license": "MIT",
      "dependencies": {
        "undici-types": ">=7.24.0 <7.24.7"
      }
    },
    "node_modules/@types/react": {
      "version": "19.3.0",
      "resolved": "https://registry.npmjs.org/@types/react/-/react-19.3.0.tgz",
      "integrity": "sha512-N0rFCuH9YoxG9/m61l9MfpJKfmLOVU0em7ipIz6TRgSSkvReLB9vL85GB+yr8Bs5leqpvg96JSwF4ZS1s4viQg==",
      "devOptional": true,
      "license": "MIT",
      "dependencies": {
        "csstype": "^3.2.2"
      }
    },
    "node_modules/@types/react-dom": {
      "version": "19.3.0",
      "resolved": "https://registry.npmjs.org/@types/react-dom/-/react-dom-19.3.0.tgz",
      "integrity": "sha512-ZI7bU42mZXXKHn/qNLEw2IrbiINU7X5+vfgdixBHkCNpYWXjKgfQ/P+uyGb5CjOLB9UcnTeg3rylQtV2hym44Q==",
      "dev": true,
      "license": "MIT",
      "peerDependencies": {
        "@types/react": "^19.3.0"
      }
    },
    "node_modules/@typescript/typescript-aix-ppc64": {
      "version": "7.0.2",
      "resolved": "https://registry.npmjs.org/@typescript/typescript-aix-ppc64/-/typescript-aix-ppc64-7.0.2.tgz",
      "integrity": "sha512-MTKKkWB7p/0E9xi1d1tHtZ5PiLkGEMIq88pK2CubZjOsLtYTLqhgIgi6zepFa+9GHZ6h05NMCkQxGKiPXMxXtQ==",
      "cpu": [
        "ppc64"
      ],
      "dev": true,
      "license": "Apache-2.0",
      "optional": true,
      "os": [
        "aix"
      ],
      "engines": {
        "node": ">=16.20.0"
      }
    },
    "node_modules/@typescript/typescript-darwin-arm64": {
      "version": "7.0.2",
      "resolved": "https://registry.npmjs.org/@typescript/typescript-darwin-arm64/-/typescript-darwin-arm64-7.0.2.tgz",
      "integrity": "sha512-gowzar9MwS/aRWp6f3a4KUqzRjAZjOsmGNCM6LcTgXum+dBfgsBVMN+AgvOCCbguXyick6LJhpBszxMebJ8syA==",
      "cpu": [
        "arm64"
      ],
      "dev": true,
      "license": "Apache-2.0",
      "optional": true,
      "os": [
        "darwin"
      ],
      "engines": {
        "node": ">=16.20.0"
      }
    },
    "node_modules/@typescript/typescript-darwin-x64": {
      "version": "7.0.2",
      "resolved": "https://registry.npmjs.org/@typescript/typescript-darwin-x64/-/typescript-darwin-x64-7.0.2.tgz",
      "integrity": "sha512-SZ9xZInqApNlNGc9s0W1VSsktYSOe9cFqNOIqmN1Gs8SmkjKZYFt017G4VwPxASInODuAdbTW7sXiFUf893RgA==",
      "cpu": [
        "x64"
      ],
      "dev": true,
      "license": "Apache-2.0",
      "optional": true,
      "os": [
        "darwin"
      ],
      "engines": {
        "node": ">=16.20.0"
      }
    },
    "node_modules/@typescript/typescript-freebsd-arm64": {
      "version": "7.0.2",
      "resolved": "https://registry.npmjs.org/@typescript/typescript-freebsd-arm64/-/typescript-freebsd-arm64-7.0.2.tgz",
      "integrity": "sha512-W5NH4y/J0plIIS5b2xvTEkU7JFxyqdMAOgf+Ilhl0vHQXKO5dZoxd+C/jEtq56c4F3wk71RB4BMRQ2XdI+bwYQ==",
      "cpu": [
        "arm64"
      ],
      "dev": true,
      "license": "Apache-2.0",
      "optional": true,
      "os": [
        "freebsd"
      ],
      "engines": {
        "node": ">=16.20.0"
      }
    },
    "node_modules/@typescript/typescript-freebsd-x64": {
      "version": "7.0.2",
      "resolved": "https://registry.npmjs.org/@typescript/typescript-freebsd-x64/-/typescript-freebsd-x64-7.0.2.tgz",
      "integrity": "sha512-UMGDx5sTpzNw3WiPebH7l90IWfJggEd+egHt/q6p7/Cm3zqoV7VxkGXt+3DxPIw8CcmvAB0j3sVVfbhX+M4Tpw==",
      "cpu": [
        "x64"
      ],
      "dev": true,
      "license": "Apache-2.0",
      "optional": true,
      "os": [
        "freebsd"
      ],
      "engines": {
        "node": ">=16.20.0"
      }
    },
    "node_modules/@typescript/typescript-linux-arm": {
      "version": "7.0.2",
      "resolved": "https://registry.npmjs.org/@typescript/typescript-linux-arm/-/typescript-linux-arm-7.0.2.tgz",
      "integrity": "sha512-gffT3xPz9sR7j/YJExkyPntrI0P2EP9XbOyWzth2/Gs0RstK+90RBcO0ncXoXy/beYll1SXw846Nf2zdnEz0QQ==",
      "cpu": [
        "arm"
      ],
      "dev": true,
      "license": "Apache-2.0",
      "optional": true,
      "os": [
        "linux"
      ],
      "engines": {
        "node": ">=16.20.0"
      }
    },
    "node_modules/@typescript/typescript-linux-arm64": {
      "version": "7.0.2",
      "resolved": "https://registry.npmjs.org/@typescript/typescript-linux-arm64/-/typescript-linux-arm64-7.0.2.tgz",
      "integrity": "sha512-Qh4eU4/y3yDjnfjjyPYihMj5/ODIlmt+Bzu17OI+fiSRDW57QmU5SiN63exPRNJPKUzcc1INa1NXdrJ+MqHjUQ==",
      "cpu": [
        "arm64"
      ],
      "dev": true,
      "license": "Apache-2.0",
      "optional": true,
      "os": [
        "linux"
      ],
      "engines": {
        "node": ">=16.20.0"
      }
    },
    "node_modules/@typescript/typescript-linux-loong64": {
      "version": "7.0.2",
      "resolved": "https://registry.npmjs.org/@typescript/typescript-linux-loong64/-/typescript-linux-loong64-7.0.2.tgz",
      "integrity": "sha512-uEHck9i8hoAzXPiYRib1O7miOnz23SxIeVl6F4LXox+qov1K35jHcEW6VHKvZI+pyvl7fZEP4MCU5LYvIq1GuQ==",
      "cpu": [
        "loong64"
      ],
      "dev": true,
      "license": "Apache-2.0",
      "optional": true,
      "os": [
        "linux"
      ],
      "engines": {
        "node": ">=16.20.0"
      }
    },
    "node_modules/@typescript/typescript-linux-mips64el": {
      "version": "7.0.2",
      "resolved": "https://registry.npmjs.org/@typescript/typescript-linux-mips64el/-/typescript-linux-mips64el-7.0.2.tgz",
      "integrity": "sha512-R4KvAMnE43W5Qeqb0Ly56O3mWMWIAgsMyz36DCaycd5nbg/9kzm0liw3JocfRqyJY0KPmzFjbswozXyW0DnIYA==",
      "cpu": [
        "mips64el"
      ],
      "dev": true,
      "license": "Apache-2.0",
      "optional": true,
      "os": [
        "linux"
      ],
      "engines": {
        "node": ">=16.20.0"
      }
    },
    "node_modules/@typescript/typescript-linux-ppc64": {
      "version": "7.0.2",
      "resolved": "https://registry.npmjs.org/@typescript/typescript-linux-ppc64/-/typescript-linux-ppc64-7.0.2.tgz",
      "integrity": "sha512-DORx5b3sd/4S7eayxm4FQv+A7CrkUIGRaHiwI8oiHTAI1fAPWhF4J0vAlkC8biAlHSVVwxMQ3tjZ2/DVbnQiiA==",
      "cpu": [
        "ppc64"
      ],
      "dev": true,
      "license": "Apache-2.0",
      "optional": true,
      "os": [
        "linux"
      ],
      "engines": {
        "node": ">=16.20.0"
      }
    },
    "node_modules/@typescript/typescript-linux-riscv64": {
      "version": "7.0.2",
      "resolved": "https://registry.npmjs.org/@typescript/typescript-linux-riscv64/-/typescript-linux-riscv64-7.0.2.tgz",
      "integrity": "sha512-wf0jqEDOjrPRnKwYRyyJDRo11KMbvMFrU+q4zqKyChODBzvlkbhNQfKvLxQCcwTpdDaXSHZTVuh0JoCrKCUMHQ==",
      "cpu": [
        "riscv64"
      ],
      "dev": true,
      "license": "Apache-2.0",
      "optional": true,
      "os": [
        "linux"
      ],
      "engines": {
        "node": ">=16.20.0"
      }
    },
    "node_modules/@typescript/typescript-linux-s390x": {
      "version": "7.0.2",
      "resolved": "https://registry.npmjs.org/@typescript/typescript-linux-s390x/-/typescript-linux-s390x-7.0.2.tgz",
      "integrity": "sha512-IkwJc3L7yhytWd/ewjyxNDfOmswCm9GWMJT/ue/dU4aZNbwZeYAetq42VyLmsmSjvoX7z74X6ZaYCtzAr0EuGw==",
      "cpu": [
        "s390x"
      ],
      "dev": true,
      "license": "Apache-2.0",
      "optional": true,
      "os": [
        "linux"
      ],
      "engines": {
        "node": ">=16.20.0"
      }
    },
    "node_modules/@typescript/typescript-linux-x64": {
      "version": "7.0.2",
      "resolved": "https://registry.npmjs.org/@typescript/typescript-linux-x64/-/typescript-linux-x64-7.0.2.tgz",
      "integrity": "sha512-EYdf2cNg7rgCWJnxCdJ+F3V39O8ihb37eHAu1LK8oAFizgTQbPOK7zHHXbPt8rX24COqODXeI3sIf0fCXG7H/A==",
      "cpu": [
        "x64"
      ],
      "dev": true,
      "license": "Apache-2.0",
      "optional": true,
      "os": [
        "linux"
      ],
      "engines": {
        "node": ">=16.20.0"
      }
    },
    "node_modules/@typescript/typescript-netbsd-arm64": {
      "version": "7.0.2",
      "resolved": "https://registry.npmjs.org/@typescript/typescript-netbsd-arm64/-/typescript-netbsd-arm64-7.0.2.tgz",
      "integrity": "sha512-+polYF4MF04aPpO5FTkHran9yUQDSXqy5GiSDKpsll5jy3l3+g9QLhpf39T+ePtefhXLOGrLl0QIjkQP6VnelA==",
      "cpu": [
        "arm64"
      ],
      "dev": true,
      "license": "Apache-2.0",
      "optional": true,
      "os": [
        "netbsd"
      ],
      "engines": {
        "node": ">=16.20.0"
      }
    },
    "node_modules/@typescript/typescript-netbsd-x64": {
      "version": "7.0.2",
      "resolved": "https://registry.npmjs.org/@typescript/typescript-netbsd-x64/-/typescript-netbsd-x64-7.0.2.tgz",
      "integrity": "sha512-8YIT0EHM/3dq10ZOVF/A7pc/YSMtbcecct4rWtexrnSCHOPcpC2KTLXfTCR6vDpnSiY12heNb1GiN/wu+T/FyA==",
      "cpu": [
        "x64"
      ],
      "dev": true,
      "license": "Apache-2.0",
      "optional": true,
      "os": [
        "netbsd"
      ],
      "engines": {
        "node": ">=16.20.0"
      }
    },
    "node_modules/@typescript/typescript-openbsd-arm64": {
      "version": "7.0.2",
      "resolved": "https://registry.npmjs.org/@typescript/typescript-openbsd-arm64/-/typescript-openbsd-arm64-7.0.2.tgz",
      "integrity": "sha512-APT8+ClYnuYm1u9+kgGXoMj2VzWzcymwh2gNSQVySHfkRDGOTVkoWLjCmOQSaO+PoqQ57B0flRp9SA+7GnnkzQ==",
      "cpu": [
        "arm64"
      ],
      "dev": true,
      "license": "Apache-2.0",
      "optional": true,
      "os": [
        "openbsd"
      ],
      "engines": {
        "node": ">=16.20.0"
      }
    },
    "node_modules/@typescript/typescript-openbsd-x64": {
      "version": "7.0.2",
      "resolved": "https://registry.npmjs.org/@typescript/typescript-openbsd-x64/-/typescript-openbsd-x64-7.0.2.tgz",
      "integrity": "sha512-yX7s+Q0Dln0Dt9tEzZsAjXXR/+ytBM7AlglaqyeMPxQszJ1JhlJdZ6jLA+IzldHtflX81em7lDao1xXu+aRRkg==",
      "cpu": [
        "x64"
      ],
      "dev": true,
      "license": "Apache-2.0",
      "optional": true,
      "os": [
        "openbsd"
      ],
      "engines": {
        "node": ">=16.20.0"
      }
    },
    "node_modules/@typescript/typescript-sunos-x64": {
      "version": "7.0.2",
      "resolved": "https://registry.npmjs.org/@typescript/typescript-sunos-x64/-/typescript-sunos-x64-7.0.2.tgz",
      "integrity": "sha512-dLJDGaLZ1D4HPQn62u1n8mBDkJREwMsAkCdkwd4Ieqw+x3TUyTsqY0YiBCtE6H6OzzgGk3iuZ3vFWRS+E8/d1g==",
      "cpu": [
        "x64"
      ],
      "dev": true,
      "license": "Apache-2.0",
      "optional": true,
      "os": [
        "sunos"
      ],
      "engines": {
        "node": ">=16.20.0"
      }
    },
    "node_modules/@typescript/typescript-win32-arm64": {
      "version": "7.0.2",
      "resolved": "https://registry.npmjs.org/@typescript/typescript-win32-arm64/-/typescript-win32-arm64-7.0.2.tgz",
      "integrity": "sha512-Gyl1Vy6OsWesLzmq+EP0Fb7b4Nid5232AvcA2SFcdYreldpNtYFFofPjnt62y9hQy7VTaZp65ICJjuAQRaVcIQ==",
      "cpu": [
        "arm64"
      ],
      "dev": true,
      "license": "Apache-2.0",
      "optional": true,
      "os": [
        "win32"
      ],
      "engines": {
        "node": ">=16.20.0"
      }
    },
    "node_modules/@typescript/typescript-win32-x64": {
      "version": "7.0.2",
      "resolved": "https://registry.npmjs.org/@typescript/typescript-win32-x64/-/typescript-win32-x64-7.0.2.tgz",
      "integrity": "sha512-0BQ3HkAHHlKLSp1qRvf3SUhGpGsDuhB/jgFw75guyqbxJqEaS0Cw/VFO8i2nHglJUzQCRtMMR/IBAKE3ETMC4g==",
      "cpu": [
        "x64"
      ],
      "dev": true,
      "license": "Apache-2.0",
      "optional": true,
      "os": [
        "win32"
      ],
      "engines": {
        "node": ">=16.20.0"
      }
    },
    "node_modules/@vitejs/plugin-react": {
      "version": "6.2.1",
      "resolved": "https://registry.npmjs.org/@vitejs/plugin-react/-/plugin-react-6.2.1.tgz",
      "integrity": "sha512-9KyWCij3r0+qLG3Q62vBmv0VyevmYibAtxaCIVK9o0k6CXgaajZRIe8tpfchQcdZArJ5b/7OrIz4W3b2uxVRDA==",
      "dev": true,
      "license": "MIT",
      "dependencies": {
        "@rolldown/pluginutils": "^1.0.1"
      },
      "engines": {
        "node": "^20.19.0 || >=22.12.0"
      },
      "peerDependencies": {
        "@rolldown/plugin-babel": "^0.1.7 || ^0.2.0 || ^0.3.0",
        "babel-plugin-react-compiler": "^1.0.0",
        "oxc-transform-react": ">=0.152.0 <0.157.0",
        "vite": "^8.0.0"
      },
      "peerDependenciesMeta": {
        "@rolldown/plugin-babel": {
          "optional": true
        },
        "babel-plugin-react-compiler": {
          "optional": true
        },
        "oxc-transform-react": {
          "optional": true
        }
      }
    },
    "node_modules/agent-base": {
      "version": "6.0.2",
      "resolved": "https://registry.npmjs.org/agent-base/-/agent-base-6.0.2.tgz",
      "integrity": "sha512-RZNwNclF7+MS/8bDg70amg32dyeZGZxiDuQmZxKLAlQjr3jGyLx+4Kkk58UO7D2QdgFIQCovuSuZESne6RG6XQ==",
      "license": "MIT",
      "dependencies": {
        "debug": "4"
      },
      "engines": {
        "node": ">= 6.0.0"
      }
    },
    "node_modules/antd": {
      "version": "6.7.0",
      "resolved": "https://registry.npmjs.org/antd/-/antd-6.7.0.tgz",
      "integrity": "sha512-QwFK+butqX4HA3xG2zWN9OOQVLdlV4S3WC5BETtDEXGypBlSZy0LPFFwQIGJl10UtGAQi3p6Z4WiDVf7nr4FcA==",
      "license": "MIT",
      "dependencies": {
        "@ant-design/colors": "^8.0.1",
        "@ant-design/cssinjs": "^2.1.2",
        "@ant-design/cssinjs-utils": "^2.1.2",
        "@ant-design/fast-color": "^3.0.1",
        "@ant-design/icons": "^6.3.4",
        "@ant-design/react-slick": "~2.0.0",
        "@babel/runtime": "^7.29.2",
        "@rc-component/cascader": "~1.26.0",
        "@rc-component/checkbox": "~2.0.0",
        "@rc-component/collapse": "~1.3.0",
        "@rc-component/color-picker": "~3.1.1",
        "@rc-component/dialog": "~1.10.0",
        "@rc-component/drawer": "~1.4.2",
        "@rc-component/dropdown": "~2.0.1",
        "@rc-component/form": "~1.8.6",
        "@rc-component/image": "~1.10.0",
        "@rc-component/input": "~1.4.1",
        "@rc-component/input-number": "~1.8.0",
        "@rc-component/listy": "~1.4.0",
        "@rc-component/mentions": "~1.14.1",
        "@rc-component/menu": "~1.6.1",
        "@rc-component/motion": "^1.3.3",
        "@rc-component/mutate-observer": "^2.0.1",
        "@rc-component/notification": "~2.1.1",
        "@rc-component/pagination": "~1.7.0",
        "@rc-component/picker": "~1.17.0",
        "@rc-component/progress": "~1.1.0",
        "@rc-component/qrcode": "~2.0.0",
        "@rc-component/rate": "~1.0.1",
        "@rc-component/resize-observer": "^1.1.2",
        "@rc-component/segmented": "~1.4.0",
        "@rc-component/select": "~1.12.0",
        "@rc-component/slider": "~1.2.1",
        "@rc-component/steps": "~1.2.3",
        "@rc-component/switch": "~1.0.3",
        "@rc-component/table": "~1.12.0",
        "@rc-component/tabs": "~2.0.0",
        "@rc-component/tooltip": "~1.5.2",
        "@rc-component/tour": "~2.4.0",
        "@rc-component/tree": "~1.5.3",
        "@rc-component/tree-select": "~1.19.0",
        "@rc-component/trigger": "^3.10.1",
        "@rc-component/upload": "~1.1.1",
        "@rc-component/util": "^1.14.0",
        "clsx": "^2.1.1",
        "dayjs": "^1.11.11",
        "scroll-into-view-if-needed": "^3.1.0",
        "throttle-debounce": "^5.0.2"
      },
      "funding": {
        "type": "opencollective",
        "url": "https://opencollective.com/ant-design"
      },
      "peerDependencies": {
        "react": ">=18.0.0",
        "react-dom": ">=18.0.0"
      }
    },
    "node_modules/asynckit": {
      "version": "0.4.0",
      "resolved": "https://registry.npmjs.org/asynckit/-/asynckit-0.4.0.tgz",
      "integrity": "sha512-Oei9OH4tRh0YqU3GxhX79dM/mwVgvbZJaSNaRk+bshkj0S5cfHcgYakreBjrHwatXKbz+IoIdYLxrKim2MjW0Q==",
      "license": "MIT"
    },
    "node_modules/axios": {
      "version": "1.21.0",
      "resolved": "https://registry.npmjs.org/axios/-/axios-1.21.0.tgz",
      "integrity": "sha512-YCzXMB53Q9PZBsh7yN7wtapit4WepwcHS2fP8QhGsBxSz5YtgYobV7GGlWlAJi+RxfU77GQTQi2DSLUma42EYA==",
      "license": "MIT",
      "dependencies": {
        "follow-redirects": "^1.16.0",
        "form-data": "^4.0.6",
        "https-proxy-agent": "^5.0.1",
        "proxy-from-env": "^2.1.0"
      }
    },
    "node_modules/call-bind-apply-helpers": {
      "version": "1.0.2",
      "resolved": "https://registry.npmjs.org/call-bind-apply-helpers/-/call-bind-apply-helpers-1.0.2.tgz",
      "integrity": "sha512-Sp1ablJ0ivDkSzjcaJdxEunN5/XvksFJ2sMBFfq6x0ryhQV/2b/KwFe21cMpmHtPOSij8K99/wSfoEuTObmuMQ==",
      "license": "MIT",
      "dependencies": {
        "es-errors": "^1.3.0",
        "function-bind": "^1.1.2"
      },
      "engines": {
        "node": ">= 0.4"
      }
    },
    "node_modules/clsx": {
      "version": "2.1.1",
      "resolved": "https://registry.npmjs.org/clsx/-/clsx-2.1.1.tgz",
      "integrity": "sha512-eYm0QWBtUrBWZWG0d386OGAw16Z995PiOVo2B7bjWSbHedGl5e0ZWaq65kOGgUSNesEIDkB9ISbTg/JK9dhCZA==",
      "license": "MIT",
      "engines": {
        "node": ">=6"
      }
    },
    "node_modules/combined-stream": {
      "version": "1.0.8",
      "resolved": "https://registry.npmjs.org/combined-stream/-/combined-stream-1.0.8.tgz",
      "integrity": "sha512-FQN4MRfuJeHf7cBbBMJFXhKSDq+2kAArBlmRBvcvFE5BB1HZKXtSFASDhdlz9zOYwxh8lDdnvmMOe/+5cdoEdg==",
      "license": "MIT",
      "dependencies": {
        "delayed-stream": "~1.0.0"
      },
      "engines": {
        "node": ">= 0.8"
      }
    },
    "node_modules/compute-scroll-into-view": {
      "version": "3.1.1",
      "resolved": "https://registry.npmjs.org/compute-scroll-into-view/-/compute-scroll-into-view-3.1.1.tgz",
      "integrity": "sha512-VRhuHOLoKYOy4UbilLbUzbYg93XLjv2PncJC50EuTWPA3gaja1UjBsUP/D/9/juV3vQFr6XBEzn9KCAHdUvOHw==",
      "license": "MIT"
    },
    "node_modules/cookie": {
      "version": "1.1.1",
      "resolved": "https://registry.npmjs.org/cookie/-/cookie-1.1.1.tgz",
      "integrity": "sha512-ei8Aos7ja0weRpFzJnEA9UHJ/7XQmqglbRwnf2ATjcB9Wq874VKH9kfjjirM6UhU2/E5fFYadylyhFldcqSidQ==",
      "license": "MIT",
      "engines": {
        "node": ">=18"
      },
      "funding": {
        "type": "opencollective",
        "url": "https://opencollective.com/express"
      }
    },
    "node_modules/csstype": {
      "version": "3.2.3",
      "resolved": "https://registry.npmjs.org/csstype/-/csstype-3.2.3.tgz",
      "integrity": "sha512-z1HGKcYy2xA8AGQfwrn0PAy+PB7X/GSj3UVJW9qKyn43xWa+gl5nXmU4qqLMRzWVLFC8KusUX8T/0kCiOYpAIQ==",
      "license": "MIT"
    },
    "node_modules/dayjs": {
      "version": "1.11.23",
      "resolved": "https://registry.npmjs.org/dayjs/-/dayjs-1.11.23.tgz",
      "integrity": "sha512-QDTCU0M0MxR3hQfnlDJfwekQiaanm1ubOD231u73WBckQ/fsamwRLiE2GBz6D3a/xF1NgfiDLJjXBa1hYOYTtQ==",
      "license": "MIT"
    },
    "node_modules/debug": {
      "version": "4.4.3",
      "resolved": "https://registry.npmjs.org/debug/-/debug-4.4.3.tgz",
      "integrity": "sha512-RGwwWnwQvkVfavKVt22FGLw+xYSdzARwm0ru6DhTVA3umU5hZc28V3kO4stgYryrTlLpuvgI9GiijltAjNbcqA==",
      "license": "MIT",
      "dependencies": {
        "ms": "^2.1.3"
      },
      "engines": {
        "node": ">=6.0"
      },
      "peerDependenciesMeta": {
        "supports-color": {
          "optional": true
        }
      }
    },
    "node_modules/delayed-stream": {
      "version": "1.0.0",
      "resolved": "https://registry.npmjs.org/delayed-stream/-/delayed-stream-1.0.0.tgz",
      "integrity": "sha512-ZySD7Nf91aLB0RxL4KGrKHBXl7Eds1DAmEdcoVawXnLD7SDhpNgtuII2aAkg7a7QS41jxPSZ17p4VdGnMHk3MQ==",
      "license": "MIT",
      "engines": {
        "node": ">=0.4.0"
      }
    },
    "node_modules/detect-libc": {
      "version": "2.1.2",
      "resolved": "https://registry.npmjs.org/detect-libc/-/detect-libc-2.1.2.tgz",
      "integrity": "sha512-Btj2BOOO83o3WyH59e8MgXsxEQVcarkUOpEYrubB0urwnN10yQ364rsiByU11nZlqWYZm05i/of7io4mzihBtQ==",
      "dev": true,
      "license": "Apache-2.0",
      "engines": {
        "node": ">=8"
      }
    },
    "node_modules/dunder-proto": {
      "version": "1.0.1",
      "resolved": "https://registry.npmjs.org/dunder-proto/-/dunder-proto-1.0.1.tgz",
      "integrity": "sha512-KIN/nDJBQRcXw0MLVhZE9iQHmG68qAVIBg9CqmUYjmQIhgij9U5MFvrqkUL5FbtyyzZuOeOt0zdeRe4UY7ct+A==",
      "license": "MIT",
      "dependencies": {
        "call-bind-apply-helpers": "^1.0.1",
        "es-errors": "^1.3.0",
        "gopd": "^1.2.0"
      },
      "engines": {
        "node": ">= 0.4"
      }
    },
    "node_modules/es-define-property": {
      "version": "1.0.1",
      "resolved": "https://registry.npmjs.org/es-define-property/-/es-define-property-1.0.1.tgz",
      "integrity": "sha512-e3nRfgfUZ4rNGL232gUgX06QNyyez04KdjFrF+LTRoOXmrOgFKDg4BCdsjW8EnT69eqdYGmRpJwiPVYNrCaW3g==",
      "license": "MIT",
      "engines": {
        "node": ">= 0.4"
      }
    },
    "node_modules/es-errors": {
      "version": "1.3.0",
      "resolved": "https://registry.npmjs.org/es-errors/-/es-errors-1.3.0.tgz",
      "integrity": "sha512-Zf5H2Kxt2xjTvbJvP2ZWLEICxA6j+hAmMzIlypy4xcBg1vKVnx89Wy0GbS+kf5cwCVFFzdCFh2XSCFNULS6csw==",
      "license": "MIT",
      "engines": {
        "node": ">= 0.4"
      }
    },
    "node_modules/es-object-atoms": {
      "version": "1.1.2",
      "resolved": "https://registry.npmjs.org/es-object-atoms/-/es-object-atoms-1.1.2.tgz",
      "integrity": "sha512-HWcBoN6NileqtSydK2FqHbS/LoDd2pqrnQHLyJzBj4kOp/ky2MWMN694xOfkK8/SnUsW2DH7EfyVlydKCsm1Zw==",
      "license": "MIT",
      "dependencies": {
        "es-errors": "^1.3.0"
      },
      "engines": {
        "node": ">= 0.4"
      }
    },
    "node_modules/es-set-tostringtag": {
      "version": "2.1.0",
      "resolved": "https://registry.npmjs.org/es-set-tostringtag/-/es-set-tostringtag-2.1.0.tgz",
      "integrity": "sha512-j6vWzfrGVfyXxge+O0x5sh6cvxAog0a/4Rdd2K36zCMV5eJ+/+tOAngRO8cODMNWbVRdVlmGZQL2YS3yR8bIUA==",
      "license": "MIT",
      "dependencies": {
        "es-errors": "^1.3.0",
        "get-intrinsic": "^1.2.6",
        "has-tostringtag": "^1.0.2",
        "hasown": "^2.0.2"
      },
      "engines": {
        "node": ">= 0.4"
      }
    },
    "node_modules/fdir": {
      "version": "6.5.0",
      "resolved": "https://registry.npmjs.org/fdir/-/fdir-6.5.0.tgz",
      "integrity": "sha512-tIbYtZbucOs0BRGqPJkshJUYdL+SDH7dVM8gjy+ERp3WAUjLEFJE+02kanyHtwjWOnwrKYBiwAmM0p4kLJAnXg==",
      "dev": true,
      "license": "MIT",
      "engines": {
        "node": ">=12.0.0"
      },
      "peerDependencies": {
        "picomatch": "^3 || ^4"
      },
      "peerDependenciesMeta": {
        "picomatch": {
          "optional": true
        }
      }
    },
    "node_modules/follow-redirects": {
      "version": "1.16.2",
      "resolved": "https://registry.npmjs.org/follow-redirects/-/follow-redirects-1.16.2.tgz",
      "integrity": "sha512-/kVP2U8z596Ia0gwFrwyIeo74ta5aVmSeU1FfAUMAmcEP5EP7zydmag3SLiN64NaRKef3lxsq7i/g7ltJQDGow==",
      "funding": [
        {
          "type": "individual",
          "url": "https://github.com/sponsors/RubenVerborgh"
        }
      ],
      "license": "MIT",
      "engines": {
        "node": ">=4.0"
      },
      "peerDependenciesMeta": {
        "debug": {
          "optional": true
        }
      }
    },
    "node_modules/form-data": {
      "version": "4.0.6",
      "resolved": "https://registry.npmjs.org/form-data/-/form-data-4.0.6.tgz",
      "integrity": "sha512-vKatAh4SlVfgbv+YtmhiRjhEMJsYpsG1Y2rMQtR+SVSbytsSD1YGzDIcrAJmdFec88u/+VoGmxnl+80gL1tRCQ==",
      "license": "MIT",
      "dependencies": {
        "asynckit": "^0.4.0",
        "combined-stream": "^1.0.8",
        "es-set-tostringtag": "^2.1.0",
        "hasown": "^2.0.4",
        "mime-types": "^2.1.35"
      },
      "engines": {
        "node": ">= 6"
      }
    },
    "node_modules/fsevents": {
      "version": "2.3.3",
      "resolved": "https://registry.npmjs.org/fsevents/-/fsevents-2.3.3.tgz",
      "integrity": "sha512-5xoDfX+fL7faATnagmWPpbFtwh/R77WmMMqqHGS65C3vvB0YHrgF+B1YmZ3441tMj5n63k0212XNoJwzlhffQw==",
      "dev": true,
      "hasInstallScript": true,
      "license": "MIT",
      "optional": true,
      "os": [
        "darwin"
      ],
      "engines": {
        "node": "^8.16.0 || ^10.6.0 || >=11.0.0"
      }
    },
    "node_modules/function-bind": {
      "version": "1.1.2",
      "resolved": "https://registry.npmjs.org/function-bind/-/function-bind-1.1.2.tgz",
      "integrity": "sha512-7XHNxH7qX9xG5mIwxkhumTox/MIRNcOgDrxWsMt2pAr23WHp6MrRlN7FBSFpCpr+oVO0F744iUgR82nJMfG2SA==",
      "license": "MIT",
      "funding": {
        "url": "https://github.com/sponsors/ljharb"
      }
    },
    "node_modules/get-intrinsic": {
      "version": "1.3.0",
      "resolved": "https://registry.npmjs.org/get-intrinsic/-/get-intrinsic-1.3.0.tgz",
      "integrity": "sha512-9fSjSaos/fRIVIp+xSJlE6lfwhES7LNtKaCBIamHsjr2na1BiABJPo0mOjjz8GJDURarmCPGqaiVg5mfjb98CQ==",
      "license": "MIT",
      "dependencies": {
        "call-bind-apply-helpers": "^1.0.2",
        "es-define-property": "^1.0.1",
        "es-errors": "^1.3.0",
        "es-object-atoms": "^1.1.1",
        "function-bind": "^1.1.2",
        "get-proto": "^1.0.1",
        "gopd": "^1.2.0",
        "has-symbols": "^1.1.0",
        "hasown": "^2.0.2",
        "math-intrinsics": "^1.1.0"
      },
      "engines": {
        "node": ">= 0.4"
      },
      "funding": {
        "url": "https://github.com/sponsors/ljharb"
      }
    },
    "node_modules/get-proto": {
      "version": "1.0.1",
      "resolved": "https://registry.npmjs.org/get-proto/-/get-proto-1.0.1.tgz",
      "integrity": "sha512-sTSfBjoXBp89JvIKIefqw7U2CCebsc74kiY6awiGogKtoSGbgjYE/G/+l9sF3MWFPNc9IcoOC4ODfKHfxFmp0g==",
      "license": "MIT",
      "dependencies": {
        "dunder-proto": "^1.0.1",
        "es-object-atoms": "^1.0.0"
      },
      "engines": {
        "node": ">= 0.4"
      }
    },
    "node_modules/gopd": {
      "version": "1.2.0",
      "resolved": "https://registry.npmjs.org/gopd/-/gopd-1.2.0.tgz",
      "integrity": "sha512-ZUKRh6/kUFoAiTAtTYPZJ3hw9wNxx+BIBOijnlG9PnrJsCcSjs1wyyD6vJpaYtgnzDrKYRSqf3OO6Rfa93xsRg==",
      "license": "MIT",
      "engines": {
        "node": ">= 0.4"
      },
      "funding": {
        "url": "https://github.com/sponsors/ljharb"
      }
    },
    "node_modules/has-symbols": {
      "version": "1.1.0",
      "resolved": "https://registry.npmjs.org/has-symbols/-/has-symbols-1.1.0.tgz",
      "integrity": "sha512-1cDNdwJ2Jaohmb3sg4OmKaMBwuC48sYni5HUw2DvsC8LjGTLK9h+eb1X6RyuOHe4hT0ULCW68iomhjUoKUqlPQ==",
      "license": "MIT",
      "engines": {
        "node": ">= 0.4"
      },
      "funding": {
        "url": "https://github.com/sponsors/ljharb"
      }
    },
    "node_modules/has-tostringtag": {
      "version": "1.0.2",
      "resolved": "https://registry.npmjs.org/has-tostringtag/-/has-tostringtag-1.0.2.tgz",
      "integrity": "sha512-NqADB8VjPFLM2V0VvHUewwwsw0ZWBaIdgo+ieHtK3hasLz4qeCRjYcqfB6AQrBggRKppKF8L52/VqdVsO47Dlw==",
      "license": "MIT",
      "dependencies": {
        "has-symbols": "^1.0.3"
      },
      "engines": {
        "node": ">= 0.4"
      },
      "funding": {
        "url": "https://github.com/sponsors/ljharb"
      }
    },
    "node_modules/hasown": {
      "version": "2.0.4",
      "resolved": "https://registry.npmjs.org/hasown/-/hasown-2.0.4.tgz",
      "integrity": "sha512-T2UbfbBEF32wiepXIsMlTW9+dDYC6wMh/t/vYA4tuOMKqWz/n3vr1NFSxQiyP+zk2mXsoMA/i/7qV6LKut1t1A==",
      "license": "MIT",
      "dependencies": {
        "function-bind": "^1.1.2"
      },
      "engines": {
        "node": ">= 0.4"
      }
    },
    "node_modules/https-proxy-agent": {
      "version": "5.0.1",
      "resolved": "https://registry.npmjs.org/https-proxy-agent/-/https-proxy-agent-5.0.1.tgz",
      "integrity": "sha512-dFcAjpTQFgoLMzC2VwU+C/CbS7uRL0lWmxDITmqm7C+7F0Odmj6s9l6alZc6AELXhrnggM2CeWSXHGOdX2YtwA==",
      "license": "MIT",
      "dependencies": {
        "agent-base": "6",
        "debug": "4"
      },
      "engines": {
        "node": ">= 6"
      }
    },
    "node_modules/is-mobile": {
      "version": "5.0.0",
      "resolved": "https://registry.npmjs.org/is-mobile/-/is-mobile-5.0.0.tgz",
      "integrity": "sha512-Tz/yndySvLAEXh+Uk8liFCxOwVH6YutuR74utvOcu7I9Di+DwM0mtdPVZNaVvvBUM2OXxne/NhOs1zAO7riusQ==",
      "license": "MIT"
    },
    "node_modules/json2mq": {
      "version": "0.2.0",
      "resolved": "https://registry.npmjs.org/json2mq/-/json2mq-0.2.0.tgz",
      "integrity": "sha512-SzoRg7ux5DWTII9J2qkrZrqV1gt+rTaoufMxEzXbS26Uid0NwaJd123HcoB80TgubEppxxIGdNxCx50fEoEWQA==",
      "license": "MIT",
      "dependencies": {
        "string-convert": "^0.2.0"
      }
    },
    "node_modules/lightningcss": {
      "version": "1.33.0",
      "resolved": "https://registry.npmjs.org/lightningcss/-/lightningcss-1.33.0.tgz",
      "integrity": "sha512-WkUDrojuJs0xkgGf2udWxa3yGBRxPtxUkB79i6aCZLRgc7PM8fZe9TosfPDcvEpQZbuFASnHYmRLBLUbmLOIIA==",
      "dev": true,
      "license": "MPL-2.0",
      "dependencies": {
        "detect-libc": "^2.0.3"
      },
      "engines": {
        "node": ">= 12.0.0"
      },
      "funding": {
        "type": "opencollective",
        "url": "https://opencollective.com/parcel"
      },
      "optionalDependencies": {
        "lightningcss-android-arm64": "1.33.0",
        "lightningcss-darwin-arm64": "1.33.0",
        "lightningcss-darwin-x64": "1.33.0",
        "lightningcss-freebsd-x64": "1.33.0",
        "lightningcss-linux-arm-gnueabihf": "1.33.0",
        "lightningcss-linux-arm64-gnu": "1.33.0",
        "lightningcss-linux-arm64-musl": "1.33.0",
        "lightningcss-linux-x64-gnu": "1.33.0",
        "lightningcss-linux-x64-musl": "1.33.0",
        "lightningcss-win32-arm64-msvc": "1.33.0",
        "lightningcss-win32-x64-msvc": "1.33.0"
      }
    },
    "node_modules/lightningcss-android-arm64": {
      "version": "1.33.0",
      "resolved": "https://registry.npmjs.org/lightningcss-android-arm64/-/lightningcss-android-arm64-1.33.0.tgz",
      "integrity": "sha512-gEpRTalKdosp4Bb8qWtc2iOgE5SeIHlpS1up9bFq2wAyYhl1UdTObYiHe98zEM9SQvSoqQZ1IQD0JNpg3Ml5pg==",
      "cpu": [
        "arm64"
      ],
      "dev": true,
      "license": "MPL-2.0",
      "optional": true,
      "os": [
        "android"
      ],
      "engines": {
        "node": ">= 12.0.0"
      },
      "funding": {
        "type": "opencollective",
        "url": "https://opencollective.com/parcel"
      }
    },
    "node_modules/lightningcss-darwin-arm64": {
      "version": "1.33.0",
      "resolved": "https://registry.npmjs.org/lightningcss-darwin-arm64/-/lightningcss-darwin-arm64-1.33.0.tgz",
      "integrity": "sha512-Sciaz8eenNTKn9b3t7+xr0ipTp9YxKQY4npwQ3mrRuL0BAVHBLyZxofhaKBAVtzmtRZ/zTyo0/to4B1uWG/Djg==",
      "cpu": [
        "arm64"
      ],
      "dev": true,
      "license": "MPL-2.0",
      "optional": true,
      "os": [
        "darwin"
      ],
      "engines": {
        "node": ">= 12.0.0"
      },
      "funding": {
        "type": "opencollective",
        "url": "https://opencollective.com/parcel"
      }
    },
    "node_modules/lightningcss-darwin-x64": {
      "version": "1.33.0",
      "resolved": "https://registry.npmjs.org/lightningcss-darwin-x64/-/lightningcss-darwin-x64-1.33.0.tgz",
      "integrity": "sha512-Z5UPAxzrjlWNNyGy6i65cJzzvgJ5D3T6wMvs+gWpY9d7qRhANrxqAp6LhxIgZhWEw18RfJTGcRxjuLIBr+m8XQ==",
      "cpu": [
        "x64"
      ],
      "dev": true,
      "license": "MPL-2.0",
      "optional": true,
      "os": [
        "darwin"
      ],
      "engines": {
        "node": ">= 12.0.0"
      },
      "funding": {
        "type": "opencollective",
        "url": "https://opencollective.com/parcel"
      }
    },
    "node_modules/lightningcss-freebsd-x64": {
      "version": "1.33.0",
      "resolved": "https://registry.npmjs.org/lightningcss-freebsd-x64/-/lightningcss-freebsd-x64-1.33.0.tgz",
      "integrity": "sha512-QQM/Ti/hQajJwCY+RiWuCZ9sdtI/XQk7nDK5vC8kkdwixezOlDgvDx7+RT+QjK6FcFT4MpsuoBnHIo/O3StRRg==",
      "cpu": [
        "x64"
      ],
      "dev": true,
      "license": "MPL-2.0",
      "optional": true,
      "os": [
        "freebsd"
      ],
      "engines": {
        "node": ">= 12.0.0"
      },
      "funding": {
        "type": "opencollective",
        "url": "https://opencollective.com/parcel"
      }
    },
    "node_modules/lightningcss-linux-arm-gnueabihf": {
      "version": "1.33.0",
      "resolved": "https://registry.npmjs.org/lightningcss-linux-arm-gnueabihf/-/lightningcss-linux-arm-gnueabihf-1.33.0.tgz",
      "integrity": "sha512-N7FVBe6iS24MlM6R/4RBTxGhQheZGs7tiQ9U32UtF75NzP5Q7xWPRqLBCKxlRQRk3rY1jCIPLzx7WzOhuUIRLQ==",
      "cpu": [
        "arm"
      ],
      "dev": true,
      "license": "MPL-2.0",
      "optional": true,
      "os": [
        "linux"
      ],
      "engines": {
        "node": ">= 12.0.0"
      },
      "funding": {
        "type": "opencollective",
        "url": "https://opencollective.com/parcel"
      }
    },
    "node_modules/lightningcss-linux-arm64-gnu": {
      "version": "1.33.0",
      "resolved": "https://registry.npmjs.org/lightningcss-linux-arm64-gnu/-/lightningcss-linux-arm64-gnu-1.33.0.tgz",
      "integrity": "sha512-j2v/itmy4HlNxlc6voKXYgBqNi0Ng2LShg4z7GufpEgs05P+2suBVyi9I6YHq5uoVFx9ETin3eCEhLVyXGQnKg==",
      "cpu": [
        "arm64"
      ],
      "dev": true,
      "libc": [
        "glibc"
      ],
      "license": "MPL-2.0",
      "optional": true,
      "os": [
        "linux"
      ],
      "engines": {
        "node": ">= 12.0.0"
      },
      "funding": {
        "type": "opencollective",
        "url": "https://opencollective.com/parcel"
      }
    },
    "node_modules/lightningcss-linux-arm64-musl": {
      "version": "1.33.0",
      "resolved": "https://registry.npmjs.org/lightningcss-linux-arm64-musl/-/lightningcss-linux-arm64-musl-1.33.0.tgz",
      "integrity": "sha512-yiO5ROMuYQgXbC60yjZU5CYSFZGKXL0HFATXt9mHJn1+zW55oCtMI9NfcVhYLMFDL7gV7oBPon/EmMMGg2OvtQ==",
      "cpu": [
        "arm64"
      ],
      "dev": true,
      "libc": [
        "musl"
      ],
      "license": "MPL-2.0",
      "optional": true,
      "os": [
        "linux"
      ],
      "engines": {
        "node": ">= 12.0.0"
      },
      "funding": {
        "type": "opencollective",
        "url": "https://opencollective.com/parcel"
      }
    },
    "node_modules/lightningcss-linux-x64-gnu": {
      "version": "1.33.0",
      "resolved": "https://registry.npmjs.org/lightningcss-linux-x64-gnu/-/lightningcss-linux-x64-gnu-1.33.0.tgz",
      "integrity": "sha512-ar+Ju7LmcN0Jo4FpL4hpFybwNG9/3A/Br5KW2n2jyODg3MEZXaDYADdemoNS+BDNfMgKvylJLj4S5tyRActuAg==",
      "cpu": [
        "x64"
      ],
      "dev": true,
      "libc": [
        "glibc"
      ],
      "license": "MPL-2.0",
      "optional": true,
      "os": [
        "linux"
      ],
      "engines": {
        "node": ">= 12.0.0"
      },
      "funding": {
        "type": "opencollective",
        "url": "https://opencollective.com/parcel"
      }
    },
    "node_modules/lightningcss-linux-x64-musl": {
      "version": "1.33.0",
      "resolved": "https://registry.npmjs.org/lightningcss-linux-x64-musl/-/lightningcss-linux-x64-musl-1.33.0.tgz",
      "integrity": "sha512-RYiYbkokw0trfKqqzfF55lginwEPrD3OJDfTuJzFs1MK6iFnDenaz1fqLLtX4ITG3OktJQXOeTaw1awrBAlZPw==",
      "cpu": [
        "x64"
      ],
      "dev": true,
      "libc": [
        "musl"
      ],
      "license": "MPL-2.0",
      "optional": true,
      "os": [
        "linux"
      ],
      "engines": {
        "node": ">= 12.0.0"
      },
      "funding": {
        "type": "opencollective",
        "url": "https://opencollective.com/parcel"
      }
    },
    "node_modules/lightningcss-win32-arm64-msvc": {
      "version": "1.33.0",
      "resolved": "https://registry.npmjs.org/lightningcss-win32-arm64-msvc/-/lightningcss-win32-arm64-msvc-1.33.0.tgz",
      "integrity": "sha512-1K+MPfLSFVpphzpdbfkhlWk6wBrTObBzS2T6db10PNOZgR9GoVsAWzwNyuhUYYbTp23j+4RrncfujZ4uAzXvwA==",
      "cpu": [
        "arm64"
      ],
      "dev": true,
      "license": "MPL-2.0",
      "optional": true,
      "os": [
        "win32"
      ],
      "engines": {
        "node": ">= 12.0.0"
      },
      "funding": {
        "type": "opencollective",
        "url": "https://opencollective.com/parcel"
      }
    },
    "node_modules/lightningcss-win32-x64-msvc": {
      "version": "1.33.0",
      "resolved": "https://registry.npmjs.org/lightningcss-win32-x64-msvc/-/lightningcss-win32-x64-msvc-1.33.0.tgz",
      "integrity": "sha512-OlEICDx/Xl0FqSp4bry8zFnCvGpig3Gl4gCquvYwHuqJKEC1+n9NgDniFvqHGmMv1ZkqDJrDqKKSykTDX+ehuA==",
      "cpu": [
        "x64"
      ],
      "dev": true,
      "license": "MPL-2.0",
      "optional": true,
      "os": [
        "win32"
      ],
      "engines": {
        "node": ">= 12.0.0"
      },
      "funding": {
        "type": "opencollective",
        "url": "https://opencollective.com/parcel"
      }
    },
    "node_modules/math-intrinsics": {
      "version": "1.1.0",
      "resolved": "https://registry.npmjs.org/math-intrinsics/-/math-intrinsics-1.1.0.tgz",
      "integrity": "sha512-/IXtbwEk5HTPyEwyKX6hGkYXxM9nbj64B+ilVJnC/R6B0pH5G4V3b0pVbL7DBj4tkhBAppbQUlf6F6Xl9LHu1g==",
      "license": "MIT",
      "engines": {
        "node": ">= 0.4"
      }
    },
    "node_modules/mime-db": {
      "version": "1.52.0",
      "resolved": "https://registry.npmjs.org/mime-db/-/mime-db-1.52.0.tgz",
      "integrity": "sha512-sPU4uV7dYlvtWJxwwxHD0PuihVNiE7TyAbQ5SWxDCB9mUYvOgroQOwYQQOKPJ8CIbE+1ETVlOoK1UC2nU3gYvg==",
      "license": "MIT",
      "engines": {
        "node": ">= 0.6"
      }
    },
    "node_modules/mime-types": {
      "version": "2.1.35",
      "resolved": "https://registry.npmjs.org/mime-types/-/mime-types-2.1.35.tgz",
      "integrity": "sha512-ZDY+bPm5zTTF+YpCrAU9nK0UgICYPT0QtT1NZWFv4s++TNkcgVaT0g6+4R2uI4MjQjzysHB1zxuWL50hzaeXiw==",
      "license": "MIT",
      "dependencies": {
        "mime-db": "1.52.0"
      },
      "engines": {
        "node": ">= 0.6"
      }
    },
    "node_modules/ms": {
      "version": "2.1.3",
      "resolved": "https://registry.npmjs.org/ms/-/ms-2.1.3.tgz",
      "integrity": "sha512-6FlzubTLZG3J2a/NVCAleEhjzq5oxgHyaCU9yYXvcLsvoVaHJq/s5xXI6/XXP6tz7R9xAOtHnSO/tXtF3WRTlA==",
      "license": "MIT"
    },
    "node_modules/nanoid": {
      "version": "3.3.20",
      "resolved": "https://registry.npmjs.org/nanoid/-/nanoid-3.3.20.tgz",
      "integrity": "sha512-uKdg2G3GNCKQn9byYOpxbGqrT2fGO5KRt5J/8b3pok8rT6qxGWF6hxMyJiEYtAf+FVyYuD9hRaDqX5uPFYJ4ZQ==",
      "dev": true,
      "funding": [
        {
          "type": "github",
          "url": "https://github.com/sponsors/ai"
        }
      ],
      "license": "MIT",
      "bin": {
        "nanoid": "bin/nanoid.cjs"
      },
      "engines": {
        "node": "^10 || ^12 || ^13.7 || ^14 || >=15.0.1"
      }
    },
    "node_modules/oxlint": {
      "version": "1.91.0",
      "resolved": "https://registry.npmjs.org/oxlint/-/oxlint-1.91.0.tgz",
      "integrity": "sha512-vjy/cBZcEFcYh3dbxUoQK+bjc+QaY3ZWo86aJkZ5YAwp/HyiqP7dTdNgbvcIVJafhAH5sZbTqBp4sZcicEZngA==",
      "dev": true,
      "license": "MIT",
      "bin": {
        "oxlint": "bin/oxlint"
      },
      "engines": {
        "node": "^20.19.0 || >=22.12.0"
      },
      "funding": {
        "url": "https://github.com/sponsors/oxc-project"
      },
      "optionalDependencies": {
        "@oxlint/binding-android-arm-eabi": "1.91.0",
        "@oxlint/binding-android-arm64": "1.91.0",
        "@oxlint/binding-darwin-arm64": "1.91.0",
        "@oxlint/binding-darwin-x64": "1.91.0",
        "@oxlint/binding-freebsd-x64": "1.91.0",
        "@oxlint/binding-linux-arm-gnueabihf": "1.91.0",
        "@oxlint/binding-linux-arm-musleabihf": "1.91.0",
        "@oxlint/binding-linux-arm64-gnu": "1.91.0",
        "@oxlint/binding-linux-arm64-musl": "1.91.0",
        "@oxlint/binding-linux-ppc64-gnu": "1.91.0",
        "@oxlint/binding-linux-riscv64-gnu": "1.91.0",
        "@oxlint/binding-linux-riscv64-musl": "1.91.0",
        "@oxlint/binding-linux-s390x-gnu": "1.91.0",
        "@oxlint/binding-linux-x64-gnu": "1.91.0",
        "@oxlint/binding-linux-x64-musl": "1.91.0",
        "@oxlint/binding-openharmony-arm64": "1.91.0",
        "@oxlint/binding-win32-arm64-msvc": "1.91.0",
        "@oxlint/binding-win32-ia32-msvc": "1.91.0",
        "@oxlint/binding-win32-x64-msvc": "1.91.0"
      },
      "peerDependencies": {
        "oxlint-tsgolint": ">=7.0.2005",
        "vite-plus": "*"
      },
      "peerDependenciesMeta": {
        "oxlint-tsgolint": {
          "optional": true
        },
        "vite-plus": {
          "optional": true
        }
      }
    },
    "node_modules/picocolors": {
      "version": "1.1.1",
      "resolved": "https://registry.npmjs.org/picocolors/-/picocolors-1.1.1.tgz",
      "integrity": "sha512-xceH2snhtb5M9liqDsmEw56le376mTZkEX/jEb/RxNFyegNul7eNslCXP9FDj/Lcu0X8KEyMceP2ntpaHrDEVA==",
      "dev": true,
      "license": "ISC"
    },
    "node_modules/picomatch": {
      "version": "4.0.7",
      "resolved": "https://registry.npmjs.org/picomatch/-/picomatch-4.0.7.tgz",
      "integrity": "sha512-qcJu88Q2IWqJsDD529JKMdwGm/dvInW4HvQnRwiH9JtihJvzGOscDtHE3x1pBKeUOTysQ8kVmLnJ2kJu7yhcGA==",
      "dev": true,
      "license": "MIT",
      "engines": {
        "node": ">=12"
      },
      "funding": {
        "url": "https://github.com/sponsors/jonschlinkert"
      }
    },
    "node_modules/postcss": {
      "version": "8.5.32",
      "resolved": "https://registry.npmjs.org/postcss/-/postcss-8.5.32.tgz",
      "integrity": "sha512-LJlKCCAUFKOuZxipUdYw1NzIITEsPcgyOG9LkvRJvuKj/bRzbuRY0ARXvL0pWGpsZvn8jku+LMep2eU0seHp8g==",
      "dev": true,
      "funding": [
        {
          "type": "opencollective",
          "url": "https://opencollective.com/postcss/"
        },
        {
          "type": "tidelift",
          "url": "https://tidelift.com/funding/github/npm/postcss"
        },
        {
          "type": "github",
          "url": "https://github.com/sponsors/ai"
        }
      ],
      "license": "MIT",
      "dependencies": {
        "nanoid": "^3.3.20",
        "picocolors": "^1.1.1",
        "source-map-js": "^1.2.2"
      },
      "engines": {
        "node": "^10 || ^12 || >=14"
      }
    },
    "node_modules/proxy-from-env": {
      "version": "2.1.0",
      "resolved": "https://registry.npmjs.org/proxy-from-env/-/proxy-from-env-2.1.0.tgz",
      "integrity": "sha512-cJ+oHTW1VAEa8cJslgmUZrc+sjRKgAKl3Zyse6+PV38hZe/V6Z14TbCuXcan9F9ghlz4QrFr2c92TNF82UkYHA==",
      "license": "MIT",
      "engines": {
        "node": ">=10"
      }
    },
    "node_modules/react": {
      "version": "19.3.1",
      "resolved": "https://registry.npmjs.org/react/-/react-19.3.1.tgz",
      "integrity": "sha512-QNhWdt7nrgVWWQG58QuGsAR3jv3Hbe4mb4vz7w2csnHavciZJgda1CPNaldF6eVxv90ud3jUXpKlHL69gO38yw==",
      "license": "MIT",
      "engines": {
        "node": ">=0.10.0"
      }
    },
    "node_modules/react-dom": {
      "version": "19.3.1",
      "resolved": "https://registry.npmjs.org/react-dom/-/react-dom-19.3.1.tgz",
      "integrity": "sha512-Y0bARz53lhEC1NMCASs0/j+faB/zqt3R8hpvg1e8+61ZVJ4UL0UdC4cBbXfZMcIuhrfgeILTLe+ZeBCavQPtKQ==",
      "license": "MIT",
      "dependencies": {
        "scheduler": "^0.28.0"
      },
      "peerDependencies": {
        "react": "^19.3.1"
      }
    },
    "node_modules/react-is": {
      "version": "19.3.1",
      "resolved": "https://registry.npmjs.org/react-is/-/react-is-19.3.1.tgz",
      "integrity": "sha512-RRieF6IyxQBkcK6pP8xOHprLTPW6QjRkbGdImtqNme+/hYVwCZkLQLdlZGOhUqXwkS9IEynaGvPJtv6XB/cz0Q==",
      "license": "MIT"
    },
    "node_modules/react-router": {
      "version": "7.18.5",
      "resolved": "https://registry.npmjs.org/react-router/-/react-router-7.18.5.tgz",
      "integrity": "sha512-dTgvcXDOrLPrlLHrcZAqWveiK1hMSqN+rGAJzegP8HtmNkfRxOoshGWBNX3ZJ0cZjOHkRdlUJtaIhZMLLyGyPw==",
      "license": "MIT",
      "dependencies": {
        "cookie": "^1.0.1",
        "set-cookie-parser": "^2.6.0"
      },
      "engines": {
        "node": ">=20.0.0"
      },
      "peerDependencies": {
        "react": ">=18",
        "react-dom": ">=18"
      },
      "peerDependenciesMeta": {
        "react-dom": {
          "optional": true
        }
      }
    },
    "node_modules/react-router-dom": {
      "version": "7.18.5",
      "resolved": "https://registry.npmjs.org/react-router-dom/-/react-router-dom-7.18.5.tgz",
      "integrity": "sha512-9HcfDMU6JJ/fp6gJZYGwNE6RknVGS4kBjH1HkNw959mCJi70TVwdipQWv2FEol9uGpi+SZTFtVpJPtEQfayeOw==",
      "license": "MIT",
      "dependencies": {
        "react-router": "7.18.5"
      },
      "engines": {
        "node": ">=20.0.0"
      },
      "peerDependencies": {
        "react": ">=18",
        "react-dom": ">=18"
      }
    },
    "node_modules/rolldown": {
      "version": "1.2.16",
      "resolved": "https://registry.npmjs.org/rolldown/-/rolldown-1.2.16.tgz",
      "integrity": "sha512-bWvlMpFKiTfDKfnK7FC2MPgPeWCf/Kpwsq49ApdW+FQaBZb6O6dZ4MAPbPUjp7hYQrw/RobqCzn64BRrQecGHw==",
      "dev": true,
      "license": "MIT",
      "dependencies": {
        "@oxc-project/types": "=0.156.0",
        "@rolldown/pluginutils": "^1.0.0"
      },
      "bin": {
        "rolldown": "bin/cli.mjs"
      },
      "engines": {
        "node": "^20.19.0 || >=22.12.0"
      },
      "optionalDependencies": {
        "@rolldown/binding-android-arm-eabi": "1.2.16",
        "@rolldown/binding-android-arm64": "1.2.16",
        "@rolldown/binding-darwin-arm64": "1.2.16",
        "@rolldown/binding-darwin-x64": "1.2.16",
        "@rolldown/binding-freebsd-x64": "1.2.16",
        "@rolldown/binding-linux-arm-gnueabihf": "1.2.16",
        "@rolldown/binding-linux-arm64-gnu": "1.2.16",
        "@rolldown/binding-linux-arm64-musl": "1.2.16",
        "@rolldown/binding-linux-ppc64-gnu": "1.2.16",
        "@rolldown/binding-linux-s390x-gnu": "1.2.16",
        "@rolldown/binding-linux-x64-gnu": "1.2.16",
        "@rolldown/binding-linux-x64-musl": "1.2.16",
        "@rolldown/binding-openharmony-arm64": "1.2.16",
        "@rolldown/binding-win32-arm64-msvc": "1.2.16",
        "@rolldown/binding-win32-x64-msvc": "1.2.16"
      }
    },
    "node_modules/scheduler": {
      "version": "0.28.0",
      "resolved": "https://registry.npmjs.org/scheduler/-/scheduler-0.28.0.tgz",
      "integrity": "sha512-juorfCmIkIw8tT+p5BXSm6PJjQF/ycEYmKyzURCIt/RaZIhL+PulbQ9Yu2z1HdOJDdqDTlxA1+xKBmHXJsczAw==",
      "license": "MIT"
    },
    "node_modules/scroll-into-view-if-needed": {
      "version": "3.1.0",
      "resolved": "https://registry.npmjs.org/scroll-into-view-if-needed/-/scroll-into-view-if-needed-3.1.0.tgz",
      "integrity": "sha512-49oNpRjWRvnU8NyGVmUaYG4jtTkNonFZI86MmGRDqBphEK2EXT9gdEUoQPZhuBM8yWHxCWbobltqYO5M4XrUvQ==",
      "license": "MIT",
      "dependencies": {
        "compute-scroll-into-view": "^3.0.2"
      }
    },
    "node_modules/set-cookie-parser": {
      "version": "2.7.3",
      "resolved": "https://registry.npmjs.org/set-cookie-parser/-/set-cookie-parser-2.7.3.tgz",
      "integrity": "sha512-irZHtTqurLna57KQG/s+fzOwv/J6XSH4cs8M/vsrY3uCaQ3S6+QJguAH0WdN47SXlk82voMZ4naWMQf8fdEoIg==",
      "license": "MIT"
    },
    "node_modules/source-map-js": {
      "version": "1.2.2",
      "resolved": "https://registry.npmjs.org/source-map-js/-/source-map-js-1.2.2.tgz",
      "integrity": "sha512-KGj/8Y43x35aZVDtt+J4mK1hoLGHULMYfSkODJNQjNDC3oW1PqPoxMwo0pLUsWM/UEGzON/NxeHywEfNXNP3Vw==",
      "dev": true,
      "license": "BSD-3-Clause",
      "engines": {
        "node": ">=0.10.0"
      }
    },
    "node_modules/string-convert": {
      "version": "0.2.1",
      "resolved": "https://registry.npmjs.org/string-convert/-/string-convert-0.2.1.tgz",
      "integrity": "sha512-u/1tdPl4yQnPBjnVrmdLo9gtuLvELKsAoRapekWggdiQNvvvum+jYF329d84NAa660KQw7pB2n36KrIKVoXa3A==",
      "license": "MIT"
    },
    "node_modules/stylis": {
      "version": "4.4.0",
      "resolved": "https://registry.npmjs.org/stylis/-/stylis-4.4.0.tgz",
      "integrity": "sha512-5Z9ZpRzfuH6l/UAvCPAPUo3665Nk2wLaZU3x+TLHKVzIz33+sbJqbtrYoC3KD4/uVOr2Zp+L0LySezP9OHV9yA==",
      "license": "MIT"
    },
    "node_modules/throttle-debounce": {
      "version": "5.0.2",
      "resolved": "https://registry.npmjs.org/throttle-debounce/-/throttle-debounce-5.0.2.tgz",
      "integrity": "sha512-B71/4oyj61iNH0KeCamLuE2rmKuTO5byTOSVwECM5FA7TiAiAW+UqTKZ9ERueC4qvgSttUhdmq1mXC3kJqGX7A==",
      "license": "MIT",
      "engines": {
        "node": ">=12.22"
      }
    },
    "node_modules/tinyglobby": {
      "version": "0.2.17",
      "resolved": "https://registry.npmjs.org/tinyglobby/-/tinyglobby-0.2.17.tgz",
      "integrity": "sha512-wXR/dYpcqKmfWpEdZjiKJOwCNFndD0DMnrW/cYjVGttEkBfVgcLFHoNrlj47mjOVic9yyNu65alsgF4NQyTa2g==",
      "dev": true,
      "license": "MIT",
      "dependencies": {
        "fdir": "^6.5.0",
        "picomatch": "^4.0.4"
      },
      "engines": {
        "node": ">=12.0.0"
      },
      "funding": {
        "url": "https://github.com/sponsors/SuperchupuDev"
      }
    },
    "node_modules/typescript": {
      "version": "7.0.2",
      "resolved": "https://registry.npmjs.org/typescript/-/typescript-7.0.2.tgz",
      "integrity": "sha512-8FYau96o3NKOhbjKi/qNvG/W5jhzxkbdm5sj9AbZ/5T5sWqn3hJgLfGx27sRKZWTvyzCP8dLRBTf5tBTSRVUNA==",
      "dev": true,
      "license": "Apache-2.0",
      "bin": {
        "tsc": "bin/tsc"
      },
      "engines": {
        "node": ">=16.20.0"
      },
      "optionalDependencies": {
        "@typescript/typescript-aix-ppc64": "7.0.2",
        "@typescript/typescript-darwin-arm64": "7.0.2",
        "@typescript/typescript-darwin-x64": "7.0.2",
        "@typescript/typescript-freebsd-arm64": "7.0.2",
        "@typescript/typescript-freebsd-x64": "7.0.2",
        "@typescript/typescript-linux-arm": "7.0.2",
        "@typescript/typescript-linux-arm64": "7.0.2",
        "@typescript/typescript-linux-loong64": "7.0.2",
        "@typescript/typescript-linux-mips64el": "7.0.2",
        "@typescript/typescript-linux-ppc64": "7.0.2",
        "@typescript/typescript-linux-riscv64": "7.0.2",
        "@typescript/typescript-linux-s390x": "7.0.2",
        "@typescript/typescript-linux-x64": "7.0.2",
        "@typescript/typescript-netbsd-arm64": "7.0.2",
        "@typescript/typescript-netbsd-x64": "7.0.2",
        "@typescript/typescript-openbsd-arm64": "7.0.2",
        "@typescript/typescript-openbsd-x64": "7.0.2",
        "@typescript/typescript-sunos-x64": "7.0.2",
        "@typescript/typescript-win32-arm64": "7.0.2",
        "@typescript/typescript-win32-x64": "7.0.2"
      }
    },
    "node_modules/undici-types": {
      "version": "7.24.6",
      "resolved": "https://registry.npmjs.org/undici-types/-/undici-types-7.24.6.tgz",
      "integrity": "sha512-WRNW+sJgj5OBN4/0JpHFqtqzhpbnV0GuB+OozA9gCL7a993SmU+1JBZCzLNxYsbMfIeDL+lTsphD5jN5N+n0zg==",
      "dev": true,
      "license": "MIT"
    },
    "node_modules/vite": {
      "version": "8.3.5",
      "resolved": "https://registry.npmjs.org/vite/-/vite-8.3.5.tgz",
      "integrity": "sha512-z1YpjieJ9g0ebTmQpLBv/oq9E3F9EIlOe+7LahW8SrE3LTiG3udBRUXQOlYXP9b+IC2q2phHeVxj9xGlw34OEQ==",
      "dev": true,
      "license": "MIT",
      "dependencies": {
        "lightningcss": "^1.33.0",
        "picomatch": "^4.0.7",
        "postcss": "^8.5.30",
        "rolldown": "~1.2.14",
        "tinyglobby": "^0.2.17"
      },
      "bin": {
        "vite": "bin/vite.js"
      },
      "engines": {
        "node": "^20.19.0 || >=22.12.0"
      },
      "funding": {
        "url": "https://github.com/vitejs/vite?sponsor=1"
      },
      "optionalDependencies": {
        "fsevents": "~2.3.3"
      },
      "peerDependencies": {
        "@types/node": "^20.19.0 || >=22.12.0",
        "@vitejs/devtools": "^0.7.1 || ^0.8.0",
        "esbuild": "^0.27.0 || ^0.28.0",
        "jiti": ">=1.21.0",
        "less": "^4.0.0",
        "sass": "^1.70.0",
        "sass-embedded": "^1.70.0",
        "stylus": ">=0.54.8",
        "sugarss": "^5.0.0",
        "terser": "^5.16.0",
        "tsx": "^4.8.1",
        "yaml": "^2.4.2"
      },
      "peerDependenciesMeta": {
        "@types/node": {
          "optional": true
        },
        "@vitejs/devtools": {
          "optional": true
        },
        "esbuild": {
          "optional": true
        },
        "jiti": {
          "optional": true
        },
        "less": {
          "optional": true
        },
        "sass": {
          "optional": true
        },
        "sass-embedded": {
          "optional": true
        },
        "stylus": {
          "optional": true
        },
        "sugarss": {
          "optional": true
        },
        "terser": {
          "optional": true
        },
        "tsx": {
          "optional": true
        },
        "yaml": {
          "optional": true
        }
      }
    },
    "node_modules/zustand": {
      "version": "5.0.16",
      "resolved": "https://registry.npmjs.org/zustand/-/zustand-5.0.16.tgz",
      "integrity": "sha512-Uv7e327ihlCfayfja3hDc0M64Upev1LWBKpRobdK4NyovDDPeeX4imWXc/wzC1yc6fkYPoAY/ncKVPAs2jrtQw==",
      "license": "MIT",
      "engines": {
        "node": ">=12.20.0"
      },
      "peerDependencies": {
        "@types/react": ">=18.0.0",
        "immer": ">=9.0.6",
        "react": ">=18.0.0",
        "use-sync-external-store": ">=1.2.0"
      },
      "peerDependenciesMeta": {
        "@types/react": {
          "optional": true
        },
        "immer": {
          "optional": true
        },
        "react": {
          "optional": true
        },
        "use-sync-external-store": {
          "optional": true
        }
      }
    }
  }
}
```
### frontend/package.json

```json
{
  "name": "frontend",
  "private": true,
  "version": "0.0.0",
  "type": "module",
  "scripts": {
    "dev": "vite",
    "build": "tsc -b && vite build",
    "lint": "oxlint",
    "preview": "vite preview"
  },
  "dependencies": {
    "@ant-design/icons": "^6.3.4",
    "antd": "^6.7.0",
    "axios": "^1.21.0",
    "dayjs": "^1.11.23",
    "react": "^19.3.1",
    "react-dom": "^19.3.1",
    "react-router-dom": "^7.18.5",
    "zustand": "^5.0.16"
  },
  "devDependencies": {
    "@types/node": "^24.19.2",
    "@types/react": "^19.3.0",
    "@types/react-dom": "^19.3.0",
    "@vitejs/plugin-react": "^6.1.2",
    "oxlint": "^1.89.0",
    "typescript": "~7.0.2",
    "vite": "^8.3.5"
  }
}
```
### frontend/README.md

```markdown
# React + TypeScript + Vite

This template provides a minimal setup to get React working in Vite with HMR and some Oxlint rules.

Currently, two official plugins are available:

- [@vitejs/plugin-react](https://github.com/vitejs/vite-plugin-react/blob/main/packages/plugin-react) uses [Oxc](https://oxc.rs)
- [@vitejs/plugin-react-swc](https://github.com/vitejs/vite-plugin-react/blob/main/packages/plugin-react-swc) uses [SWC](https://swc.rs/)

## React Compiler

The React Compiler is not enabled on this template because of its impact on dev & build performances. To add it, see [this documentation](https://react.dev/learn/react-compiler/installation).

## Expanding the Oxlint configuration

If you are developing a production application, we recommend enabling type-aware lint rules by installing `oxlint-tsgolint` and editing `.oxlintrc.json`:

```json
{
  "$schema": "./node_modules/oxlint/configuration_schema.json",
  "plugins": ["react", "typescript", "oxc"],
  "options": {
    "typeAware": true
  },
  "rules": {
    "react/rules-of-hooks": "error",
    "react/only-export-components": ["warn", { "allowConstantExport": true }]
  }
}
```

See the [Oxlint rules documentation](https://oxc.rs/docs/guide/usage/linter/rules) for the full list of rules and categories.
```
### frontend/src/api/auth.ts

```typescript
import apiClient from './client'

export interface LoginRequest {
  login: string
  password: string
}

export interface TokenResponse {
  access_token: string
  token_type: string
  expires_in: number
}

export interface User {
  id: number
  login: string
  email: string | null
  display_name: string
  role: string
  is_active: boolean
}

export const authApi = {
  login: async (data: LoginRequest): Promise<TokenResponse> => {
    const response = await apiClient.post<TokenResponse>('/auth/login', data)
    return response.data
  },

  getMe: async (): Promise<User> => {
    const response = await apiClient.get<User>('/auth/me')
    return response.data
  },
}
```
### frontend/src/api/client.ts

```typescript
import axios from 'axios'

const apiClient = axios.create({
  baseURL: '/api/v1',
  headers: {
    'Content-Type': 'application/json',
  },
})

// Интерцептор для добавления токена
apiClient.interceptors.request.use((config) => {
  const token = localStorage.getItem('access_token')
  if (token) {
    config.headers.Authorization = `Bearer ${token}`
  }
  return config
})

// Интерцептор для обработки ошибок
apiClient.interceptors.response.use(
  (response) => response,
  (error) => {
    if (error.response?.status === 401) {
      localStorage.removeItem('access_token')
      window.location.href = '/login'
    }
    return Promise.reject(error)
  }
)

export default apiClient
```
### frontend/src/api/doctor.ts

```typescript
import apiClient from './client'

export interface QueueItem {
  step_id: number
  case_id: number
  patient_id: number
  patient_name: string
  enterprise_name: string | null
  position: string | null
  step_status: string
  cabinet: string | null
}

export interface FormField {
  id: string
  type: string
  label: string
  required?: boolean
  placeholder?: string
  unit?: string
  options?: string[]
  fields?: FormField[]
}

export const doctorApi = {
  getMyQueue: async (): Promise<QueueItem[]> => {
    const response = await apiClient.get<QueueItem[]>('/doctor/my-queue')
    return response.data
  },

  getPatientFullCard: async (patientId: number): Promise<any> => {
    const response = await apiClient.get(`/doctor/patient/${patientId}/full-card`)
    return response.data
  },

  getFormTemplate: async (doctorRole: string): Promise<{ id: number; name: string; fields_schema: FormField[] }> => {
    const response = await apiClient.get(`/doctor/form-template/${doctorRole}`)
    return response.data
  },

  saveExamination: async (
    patientId: number,
    doctorRole: string,
    examinationData: any,
    routeStepId?: number
  ): Promise<{ message: string; record_id: number }> => {
    const response = await apiClient.post('/doctor/examination', {
      patient_id: patientId,
      doctor_role: doctorRole,
      examination_data: examinationData,
      route_step_id: routeStepId,
    })
    return response.data
  },
}
```
### frontend/src/api/registrar.ts

```typescript
import apiClient from './client'

export interface CaseProgress {
  total_steps: number
  completed_steps: number
  pending_steps: number
  status_color: string
  estimated_completion_minutes: number
  issues: Array<{ step: string; issue: string; waiting_count: number }>
}

export interface TodayCase {
  id: number
  patient_id: number
  patient_name: string
  enterprise_name: string | null
  position: string | null
  planned_date: string | null
  status: string
  status_color: string
  status_text: string
  progress: CaseProgress
  started_at: string | null
  completed_at: string | null
}

export interface RouteStep {
  id: number
  step_order: number
  step_type: string
  specialist_role: string
  cabinet: string | null
  status: string
  started_at: string | null
  completed_at: string | null
}

export const registrarApi = {
  getTodayCases: async (statusFilter?: string): Promise<TodayCase[]> => {
    const params = statusFilter ? { status_filter: statusFilter } : {}
    const response = await apiClient.get<TodayCase[]>('/registrar/today-cases', { params })
    return response.data
  },

  getCaseRoute: async (caseId: number): Promise<{ case_id: number; patient_name: string; steps: RouteStep[] }> => {
    const response = await apiClient.get(`/registrar/cases/${caseId}/route`)
    return response.data
  },

  startCase: async (caseId: number): Promise<{ message: string; case_id: number }> => {
    const response = await apiClient.post(`/registrar/cases/${caseId}/start`)
    return response.data
  },
}
```
### frontend/src/App.css

```css
.counter {
  font-size: 16px;
  padding: 5px 10px;
  border-radius: 5px;
  color: var(--accent);
  background: var(--accent-bg);
  border: 2px solid transparent;
  transition: border-color 0.3s;
  margin-bottom: 24px;

  &:hover {
    border-color: var(--accent-border);
  }
  &:focus-visible {
    outline: 2px solid var(--accent);
    outline-offset: 2px;
  }
}

.hero {
  position: relative;

  .base,
  .framework,
  .vite {
    inset-inline: 0;
    margin: 0 auto;
  }

  .base {
    width: 170px;
    position: relative;
    z-index: 0;
  }

  .framework,
  .vite {
    position: absolute;
  }

  .framework {
    z-index: 1;
    top: 34px;
    height: 28px;
    transform: perspective(2000px) rotateZ(300deg) rotateX(44deg) rotateY(39deg)
      scale(1.4);
  }

  .vite {
    z-index: 0;
    top: 107px;
    height: 26px;
    width: auto;
    transform: perspective(2000px) rotateZ(300deg) rotateX(40deg) rotateY(39deg)
      scale(0.8);
  }
}

#center {
  display: flex;
  flex-direction: column;
  gap: 25px;
  place-content: center;
  place-items: center;
  flex-grow: 1;

  @media (max-width: 1024px) {
    padding: 32px 20px 24px;
    gap: 18px;
  }
}

#next-steps {
  display: flex;
  border-top: 1px solid var(--border);
  text-align: left;

  & > div {
    flex: 1 1 0;
    padding: 32px;
    @media (max-width: 1024px) {
      padding: 24px 20px;
    }
  }

  .icon {
    margin-bottom: 16px;
    width: 22px;
    height: 22px;
  }

  @media (max-width: 1024px) {
    flex-direction: column;
    text-align: center;
  }
}

#docs {
  border-right: 1px solid var(--border);

  @media (max-width: 1024px) {
    border-right: none;
    border-bottom: 1px solid var(--border);
  }
}

#next-steps ul {
  list-style: none;
  padding: 0;
  display: flex;
  gap: 8px;
  margin: 32px 0 0;

  .logo {
    height: 18px;
  }

  a {
    color: var(--text-h);
    font-size: 16px;
    border-radius: 6px;
    background: var(--social-bg);
    display: flex;
    padding: 6px 12px;
    align-items: center;
    gap: 8px;
    text-decoration: none;
    transition: box-shadow 0.3s;

    &:hover {
      box-shadow: var(--shadow);
    }
    .button-icon {
      height: 18px;
      width: 18px;
    }
  }

  @media (max-width: 1024px) {
    margin-top: 20px;
    flex-wrap: wrap;
    justify-content: center;

    li {
      flex: 1 1 calc(50% - 8px);
    }

    a {
      width: 100%;
      justify-content: center;
      box-sizing: border-box;
    }
  }
}

#spacer {
  height: 88px;
  border-top: 1px solid var(--border);
  @media (max-width: 1024px) {
    height: 48px;
  }
}

.ticks {
  position: relative;
  width: 100%;

  &::before,
  &::after {
    content: '';
    position: absolute;
    top: -4.5px;
    border: 5px solid transparent;
  }

  &::before {
    left: 0;
    border-left-color: var(--border);
  }
  &::after {
    right: 0;
    border-right-color: var(--border);
  }
}
```
### frontend/src/App.tsx

```typescriptx
import React, { useEffect } from 'react'
import { BrowserRouter, Routes, Route, Navigate } from 'react-router-dom'
import { ConfigProvider } from 'antd'
import ruRU from 'antd/locale/ru_RU'
import { useAuthStore } from './store/authStore'
import Layout from './components/Layout'
import Login from './pages/Login'
import Dashboard from './pages/Dashboard'
import Registrar from './pages/Registrar'
import Doctor from './pages/Doctor'
import Board from './pages/Board'
import Kiosk from './pages/Kiosk'

const ProtectedRoute: React.FC<{ children: React.ReactNode }> = ({ children }) => {
  const { isAuthenticated, isLoading } = useAuthStore()

  if (isLoading) {
    return <div style={{ display: 'flex', justifyContent: 'center', alignItems: 'center', height: '100vh' }}>
      Загрузка...
    </div>
  }

  if (!isAuthenticated) {
    return <Navigate to="/login" replace />
  }

  return <Layout>{children}</Layout>
}

const App: React.FC = () => {
  const { loadUser } = useAuthStore()

  useEffect(() => {
    loadUser()
  }, [])

  return (
    <ConfigProvider locale={ruRU}>
      <BrowserRouter>
        <Routes>
          <Route path="/login" element={<Login />} />
          
          <Route 
            path="/dashboard" 
            element={
              <ProtectedRoute>
                <Dashboard />
              </ProtectedRoute>
            } 
          />

          <Route 
            path="/registrar" 
            element={
              <ProtectedRoute>
                <Registrar />
              </ProtectedRoute>
            } 
          />

          <Route 
            path="/doctor" 
            element={
              <ProtectedRoute>
                <Doctor />
              </ProtectedRoute>
            } 
          />
          
          <Route path="/" element={<Navigate to="/dashboard" replace />} />
          <Route path="*" element={<Navigate to="/dashboard" replace />} />
          <Route path="/board" element={<Board />} />
          <Route path="/kiosk" element={<Kiosk />} />
        </Routes>
      </BrowserRouter>
    </ConfigProvider>
  )
}

export default App
```
### frontend/src/components/Layout.tsx

```typescriptx
import React from 'react'
import { Layout as AntLayout, Menu, Button, Typography } from 'antd'
import { 
  DashboardOutlined, 
  TeamOutlined, 
  MedicineBoxOutlined,
  LogoutOutlined,
  UserOutlined,
} from '@ant-design/icons'
import { useNavigate, useLocation } from 'react-router-dom'
import { useAuthStore } from '../store/authStore'

const { Header, Sider, Content } = AntLayout
const { Text } = Typography

interface LayoutProps {
  children: React.ReactNode
}

const Layout: React.FC<LayoutProps> = ({ children }) => {
  const navigate = useNavigate()
  const location = useLocation()
  const { user, logout } = useAuthStore()

  const menuItems = [
    {
      key: '/dashboard',
      icon: <DashboardOutlined />,
      label: 'Dashboard',
      roles: ['chief_doctor', 'cmt_head', 'system_admin'],
    },
    {
      key: '/registrar',
      icon: <TeamOutlined />,
      label: 'Регистратура',
      roles: ['registrar', 'system_admin'],
    },
    {
      key: '/doctor',
      icon: <MedicineBoxOutlined />,
      label: 'Рабочее место врача',
      roles: ['doctor', 'occupational_doctor', 'system_admin'],
    },
  ]

  const filteredMenuItems = menuItems.filter(item => 
    !item.roles || item.roles.includes(user?.role || '')
  )

  const handleMenuClick = (e: { key: string }) => {
    navigate(e.key)
  }

  const handleLogout = () => {
    logout()
    navigate('/login')
  }

  return (
    <AntLayout style={{ minHeight: '100vh' }}>
      <Sider theme="light" width={250}>
        <div style={{ padding: '20px', textAlign: 'center', borderBottom: '1px solid #f0f0f0' }}>
          <Text strong style={{ fontSize: '18px' }}>МилаТех МИС</Text>
        </div>
        <Menu
          mode="inline"
          selectedKeys={[location.pathname]}
          items={filteredMenuItems}
          onClick={handleMenuClick}
          style={{ borderRight: 0 }}
        />
      </Sider>
      <AntLayout>
        <Header style={{ background: '#fff', padding: '0 24px', display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
          <div>
            <UserOutlined style={{ marginRight: 8 }} />
            <Text>{user?.display_name}</Text>
            <Text type="secondary" style={{ marginLeft: 8 }}>({user?.role})</Text>
          </div>
          <Button icon={<LogoutOutlined />} onClick={handleLogout}>
            Выйти
          </Button>
        </Header>
        <Content style={{ margin: '24px', padding: '24px', background: '#fff', borderRadius: '8px' }}>
          {children}
        </Content>
      </AntLayout>
    </AntLayout>
  )
}

export default Layout
```
### frontend/src/hooks/useWebSocket.ts

```typescript
import { useEffect, useRef, useState } from 'react'

interface WebSocketMessage {
  type: string
  data: any
  queue_state?: any
}

export const useWebSocket = (url: string) => {
  const [lastMessage, setLastMessage] = useState<WebSocketMessage | null>(null)
  const [isConnected, setIsConnected] = useState(false)
  const ws = useRef<WebSocket | null>(null)

  useEffect(() => {
    const connect = () => {
      ws.current = new WebSocket(url)

      ws.current.onopen = () => {
        console.log('WebSocket connected')
        setIsConnected(true)
      }

      ws.current.onmessage = (event) => {
        const message = JSON.parse(event.data)
        setLastMessage(message)
      }

      ws.current.onclose = () => {
        console.log('WebSocket disconnected')
        setIsConnected(false)
        // Переподключение через 3 секунды
        setTimeout(connect, 3000)
      }

      ws.current.onerror = (error) => {
        console.error('WebSocket error:', error)
      }
    }

    connect()

    return () => {
      ws.current?.close()
    }
  }, [url])

  return { lastMessage, isConnected }
}
```
### frontend/src/index.css

```css
:root {
  --text: #6b6375;
  --text-h: #08060d;
  --bg: #fff;
  --border: #e5e4e7;
  --code-bg: #f4f3ec;
  --accent: #aa3bff;
  --accent-bg: rgba(170, 59, 255, 0.1);
  --accent-border: rgba(170, 59, 255, 0.5);
  --social-bg: rgba(244, 243, 236, 0.5);
  --shadow:
    rgba(0, 0, 0, 0.1) 0 10px 15px -3px, rgba(0, 0, 0, 0.05) 0 4px 6px -2px;

  --sans: system-ui, 'Segoe UI', Roboto, sans-serif;
  --heading: system-ui, 'Segoe UI', Roboto, sans-serif;
  --mono: ui-monospace, Consolas, monospace;

  font: 18px/145% var(--sans);
  letter-spacing: 0.18px;
  color-scheme: light dark;
  color: var(--text);
  background: var(--bg);
  font-synthesis: none;
  text-rendering: optimizeLegibility;
  -webkit-font-smoothing: antialiased;
  -moz-osx-font-smoothing: grayscale;

  @media (max-width: 1024px) {
    font-size: 16px;
  }
}

@media (prefers-color-scheme: dark) {
  :root {
    --text: #9ca3af;
    --text-h: #f3f4f6;
    --bg: #16171d;
    --border: #2e303a;
    --code-bg: #1f2028;
    --accent: #c084fc;
    --accent-bg: rgba(192, 132, 252, 0.15);
    --accent-border: rgba(192, 132, 252, 0.5);
    --social-bg: rgba(47, 48, 58, 0.5);
    --shadow:
      rgba(0, 0, 0, 0.4) 0 10px 15px -3px, rgba(0, 0, 0, 0.25) 0 4px 6px -2px;
  }

  #social .button-icon {
    filter: invert(1) brightness(2);
  }
}

#root {
  width: 1126px;
  max-width: 100%;
  margin: 0 auto;
  text-align: center;
  border-inline: 1px solid var(--border);
  min-height: 100svh;
  display: flex;
  flex-direction: column;
  box-sizing: border-box;
}

body {
  margin: 0;
}

h1,
h2 {
  font-family: var(--heading);
  font-weight: 500;
  color: var(--text-h);
}

h1 {
  font-size: 56px;
  letter-spacing: -1.68px;
  margin: 32px 0;
  @media (max-width: 1024px) {
    font-size: 36px;
    margin: 20px 0;
  }
}
h2 {
  font-size: 24px;
  line-height: 118%;
  letter-spacing: -0.24px;
  margin: 0 0 8px;
  @media (max-width: 1024px) {
    font-size: 20px;
  }
}
p {
  margin: 0;
}

code,
.counter {
  font-family: var(--mono);
  display: inline-flex;
  border-radius: 4px;
  color: var(--text-h);
}

code {
  font-size: 15px;
  line-height: 135%;
  padding: 4px 8px;
  background: var(--code-bg);
}
```
### frontend/src/main.tsx

```typescriptx
import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import './index.css'
import App from './App.tsx'

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <App />
  </StrictMode>,
)
```
### frontend/src/pages/Board.tsx

```typescriptx
import React, { useEffect, useState } from 'react'
import { Typography, Card, List, Tag } from 'antd'
import { useWebSocket } from '../hooks/useWebSocket'
import apiClient from '../api/client'

const { Title, Text } = Typography

interface QueueState {
  waiting_count: number
  called_count: number
  waiting_tickets: Array<{ number: string; priority: string }>
  called_tickets: Array<{ number: string; cabinet: string | null }>
  avg_wait_minutes: number
}

const Board: React.FC = () => {
  const [queueState, setQueueState] = useState<QueueState | null>(null)
  const [currentCall, setCurrentCall] = useState<{ ticket_number: string; cabinet: string | null; voice_message: string } | null>(null)
  const { lastMessage, isConnected } = useWebSocket('ws://localhost:8000/ws/board')

  useEffect(() => {
    loadInitialState()
  }, [])

  useEffect(() => {
    if (lastMessage) {
      if (lastMessage.type === 'initial_state' || lastMessage.type === 'queue_update') {
        setQueueState(lastMessage.data)
      } else if (lastMessage.type === 'ticket_called') {
        setCurrentCall(lastMessage.data)
        setQueueState(lastMessage.queue_state)
        
        // Голосовое оповещение
        speak(lastMessage.data.voice_message)
        
        // Скрываем вызов через 10 секунд
        setTimeout(() => setCurrentCall(null), 10000)
      }
    }
  }, [lastMessage])

  const loadInitialState = async () => {
    try {
      const response = await apiClient.get<QueueState>('/board/state')
      setQueueState(response.data)
    } catch (error) {
      console.error('Ошибка загрузки состояния очереди')
    }
  }

  const speak = (text: string) => {
    if ('speechSynthesis' in window) {
      const utterance = new SpeechSynthesisUtterance(text)
      utterance.lang = 'ru-RU'
      utterance.rate = 0.9
      window.speechSynthesis.speak(utterance)
    }
  }

  return (
    <div style={{ 
      minHeight: '100vh', 
      background: '#001529', 
      padding: '40px',
      color: '#fff',
    }}>
      <div style={{ textAlign: 'center', marginBottom: 40 }}>
        <Title level={1} style={{ color: '#fff', marginBottom: 8 }}>
          МилаТех МИС
        </Title>
        <Text style={{ color: '#1890ff', fontSize: 18 }}>
          Электронная очередь
        </Text>
        {!isConnected && (
          <Tag color="red" style={{ marginLeft: 16 }}>Нет соединения</Tag>
        )}
      </div>

      {currentCall && (
        <Card 
          style={{ 
            marginBottom: 40, 
            background: '#52c41a',
            border: 'none',
          }}
          bodyStyle={{ padding: 40, textAlign: 'center' }}
        >
          <Title style={{ color: '#fff', fontSize: 72, margin: 0 }}>
            {currentCall.ticket_number}
          </Title>
          <Text style={{ color: '#fff', fontSize: 36 }}>
            Кабинет {currentCall.cabinet}
          </Text>
        </Card>
      )}

      <div style={{ display: 'flex', gap: 24 }}>
        <Card 
          title={<Text style={{ color: '#fff', fontSize: 24 }}>Ожидают</Text>}
          style={{ flex: 1, background: '#002140', border: 'none' }}
          headStyle={{ borderBottom: '1px solid #1890ff' }}
          bodyStyle={{ padding: 24 }}
        >
          <List
            dataSource={queueState?.waiting_tickets || []}
            renderItem={(ticket) => (
              <List.Item style={{ border: 'none', padding: '12px 0' }}>
                <Text style={{ color: '#fff', fontSize: 32 }}>
                  {ticket.number}
                </Text>
                {ticket.priority === 'high' && (
                  <Tag color="orange" style={{ marginLeft: 16 }}>Приоритет</Tag>
                )}
              </List.Item>
            )}
          />
          <Text style={{ color: '#1890ff', fontSize: 18 }}>
            Всего: {queueState?.waiting_count || 0}
          </Text>
        </Card>

        <Card 
          title={<Text style={{ color: '#fff', fontSize: 24 }}>Вызваны</Text>}
          style={{ flex: 1, background: '#002140', border: 'none' }}
          headStyle={{ borderBottom: '1px solid #52c41a' }}
          bodyStyle={{ padding: 24 }}
        >
          <List
            dataSource={queueState?.called_tickets || []}
            renderItem={(ticket) => (
              <List.Item style={{ border: 'none', padding: '12px 0' }}>
                <Text style={{ color: '#52c41a', fontSize: 32 }}>
                  {ticket.number}
                </Text>
                <Text style={{ color: '#fff', fontSize: 24, marginLeft: 16 }}>
                  → Каб. {ticket.cabinet}
                </Text>
              </List.Item>
            )}
          />
          <Text style={{ color: '#52c41a', fontSize: 18 }}>
            Среднее ожидание: {queueState?.avg_wait_minutes || 0} мин
          </Text>
        </Card>
      </div>
    </div>
  )
}

export default Board
```
### frontend/src/pages/Dashboard.tsx

```typescriptx
import React, { useEffect, useState } from 'react'
import { Card, Row, Col, Statistic, Typography, Spin, message } from 'antd'
import { 
  TeamOutlined, 
  CheckCircleOutlined, 
  ClockCircleOutlined,
  WarningOutlined,
} from '@ant-design/icons'
import apiClient from '../api/client'

const { Title } = Typography

interface DashboardData {
  date: string
  pmo: {
    total: number
    completed: number
    in_progress: number
    problems: number
  }
  queue: {
    total: number
    completed: number
    waiting: number
  }
  avg_wait_minutes: number
  avg_pmo_minutes: number
  max_queue: {
    service_point_id: number | null
    waiting_count: number
  }
}

const Dashboard: React.FC = () => {
  const [data, setData] = useState<DashboardData | null>(null)
  const [loading, setLoading] = useState(true)

  useEffect(() => {
    loadDashboard()
  }, [])

  const loadDashboard = async () => {
    try {
      const response = await apiClient.get<DashboardData>('/bi/dashboard/executive')
      setData(response.data)
    } catch (error) {
      message.error('Ошибка загрузки данных')
    } finally {
      setLoading(false)
    }
  }

  if (loading) {
    return <Spin size="large" style={{ display: 'block', margin: '100px auto' }} />
  }

  if (!data) {
    return <div>Нет данных</div>
  }

  return (
    <div>
      <Title level={2}>Dashboard руководителя</Title>
      <Text type="secondary">Данные за {data.date}</Text>

      <Row gutter={[16, 16]} style={{ marginTop: 24 }}>
        <Col xs={24} sm={12} lg={6}>
          <Card>
            <Statistic
              title="Всего ПМО сегодня"
              value={data.pmo.total}
              prefix={<TeamOutlined />}
              valueStyle={{ color: '#1890ff' }}
            />
          </Card>
        </Col>

        <Col xs={24} sm={12} lg={6}>
          <Card>
            <Statistic
              title="Завершено"
              value={data.pmo.completed}
              prefix={<CheckCircleOutlined />}
              valueStyle={{ color: '#52c41a' }}
            />
          </Card>
        </Col>

        <Col xs={24} sm={12} lg={6}>
          <Card>
            <Statistic
              title="В процессе"
              value={data.pmo.in_progress}
              prefix={<ClockCircleOutlined />}
              valueStyle={{ color: '#faad14' }}
            />
          </Card>
        </Col>

        <Col xs={24} sm={12} lg={6}>
          <Card>
            <Statistic
              title="Проблемные"
              value={data.pmo.problems}
              prefix={<WarningOutlined />}
              valueStyle={{ color: '#ff4d4f' }}
            />
          </Card>
        </Col>
      </Row>

      <Row gutter={[16, 16]} style={{ marginTop: 24 }}>
        <Col xs={24} sm={12}>
          <Card title="Электронная очередь">
            <Row gutter={16}>
              <Col span={12}>
                <Statistic title="Всего талонов" value={data.queue.total} />
              </Col>
              <Col span={12}>
                <Statistic title="Завершено" value={data.queue.completed} valueStyle={{ color: '#52c41a' }} />
              </Col>
              <Col span={12}>
                <Statistic title="Ожидают" value={data.queue.waiting} valueStyle={{ color: '#faad14' }} />
              </Col>
              <Col span={12}>
                <Statistic 
                  title="Среднее ожидание" 
                  value={data.avg_wait_minutes} 
                  suffix="мин"
                />
              </Col>
            </Row>
          </Card>
        </Col>

        <Col xs={24} sm={12}>
          <Card title="Производительность">
            <Row gutter={16}>
              <Col span={12}>
                <Statistic 
                  title="Среднее время ПМО" 
                  value={data.avg_pmo_minutes} 
                  suffix="мин"
                />
              </Col>
              <Col span={12}>
                <Statistic 
                  title="Макс. очередь" 
                  value={data.max_queue.waiting_count}
                  suffix="чел."
                  valueStyle={{ color: data.max_queue.waiting_count > 10 ? '#ff4d4f' : '#52c41a' }}
                />
              </Col>
            </Row>
          </Card>
        </Col>
      </Row>
    </div>
  )
}

export default Dashboard
```
### frontend/src/pages/Doctor.tsx

```typescriptx
import React, { useEffect, useState } from 'react'
import { Card, List, Typography, Button, Modal, Form, Input, InputNumber, Select, message, Tabs, Descriptions, Tag } from 'antd'
import { UserOutlined, FileTextOutlined } from '@ant-design/icons'
import { doctorApi, QueueItem, FormField } from '../api/doctor'
import { useAuthStore } from '../store/authStore'

const { Title, Text } = Typography
const { TextArea } = Input

const Doctor: React.FC = () => {
  const { user } = useAuthStore()
  const [queue, setQueue] = useState<QueueItem[]>([])
  const [loading, setLoading] = useState(true)
  const [selectedPatient, setSelectedPatient] = useState<QueueItem | null>(null)
  const [patientCard, setPatientCard] = useState<any>(null)
  const [formTemplate, setFormTemplate] = useState<{ id: number; name: string; fields_schema: FormField[] } | null>(null)
  const [examinationModalVisible, setExaminationModalVisible] = useState(false)
  const [form] = Form.useForm()

  useEffect(() => {
    loadQueue()
  }, [])

  const loadQueue = async () => {
    setLoading(true)
    try {
      const data = await doctorApi.getMyQueue()
      setQueue(data)
    } catch (error) {
      message.error('Ошибка загрузки очереди')
    } finally {
      setLoading(false)
    }
  }

  const handleSelectPatient = async (item: QueueItem) => {
    setSelectedPatient(item)
    
    try {
      const [card, template] = await Promise.all([
        doctorApi.getPatientFullCard(item.patient_id),
        doctorApi.getFormTemplate(user?.role || ''),
      ])
      setPatientCard(card)
      setFormTemplate(template)
      setExaminationModalVisible(true)
    } catch (error) {
      message.error('Ошибка загрузки данных пациента')
    }
  }

  const handleSaveExamination = async (values: any) => {
    if (!selectedPatient) return

    try {
      await doctorApi.saveExamination(
        selectedPatient.patient_id,
        user?.role || '',
        values,
        selectedPatient.step_id
      )
      message.success('Осмотр сохранён')
      setExaminationModalVisible(false)
      form.resetFields()
      loadQueue()
    } catch (error) {
      message.error('Ошибка сохранения осмотра')
    }
  }

  const renderFormField = (field: FormField) => {
    switch (field.type) {
      case 'textarea':
        return (
          <Form.Item
            key={field.id}
            name={field.id}
            label={field.label}
            rules={field.required ? [{ required: true, message: `Введите ${field.label}` }] : []}
          >
            <TextArea rows={4} placeholder={field.placeholder} />
          </Form.Item>
        )
      
      case 'number':
        return (
          <Form.Item
            key={field.id}
            name={field.id}
            label={`${field.label}${field.unit ? `, ${field.unit}` : ''}`}
            rules={field.required ? [{ required: true, message: `Введите ${field.label}` }] : []}
          >
            <InputNumber style={{ width: '100%' }} placeholder={field.placeholder} />
          </Form.Item>
        )
      
      case 'select':
        return (
          <Form.Item
            key={field.id}
            name={field.id}
            label={field.label}
            rules={field.required ? [{ required: true, message: `Выберите ${field.label}` }] : []}
          >
            <Select placeholder={field.placeholder}>
              {field.options?.map((opt) => (
                <Select.Option key={opt} value={opt}>{opt}</Select.Option>
              ))}
            </Select>
          </Form.Item>
        )
      
      case 'group':
        return (
          <Card key={field.id} title={field.label} size="small" style={{ marginBottom: 16 }}>
            {field.fields?.map((subField) => renderFormField(subField))}
          </Card>
        )
      
      default:
        return (
          <Form.Item
            key={field.id}
            name={field.id}
            label={field.label}
            rules={field.required ? [{ required: true, message: `Введите ${field.label}` }] : []}
          >
            <Input placeholder={field.placeholder} />
          </Form.Item>
        )
    }
  }

  return (
    <div>
      <Title level={2}>Рабочее место врача</Title>

      <Card title="Очередь пациентов" loading={loading}>
        <List
          dataSource={queue}
          renderItem={(item) => (
            <List.Item
              actions={[
                <Button 
                  type="primary" 
                  icon={<FileTextOutlined />}
                  onClick={() => handleSelectPatient(item)}
                >
                  Начать приём
                </Button>,
              ]}
            >
              <List.Item.Meta
                avatar={<UserOutlined style={{ fontSize: 24 }} />}
                title={item.patient_name}
                description={
                  <Space direction="vertical" size={0}>
                    <Text>{item.enterprise_name}</Text>
                    <Text type="secondary">{item.position}</Text>
                    {item.cabinet && <Text type="secondary">Кабинет: {item.cabinet}</Text>}
                  </Space>
                }
              />
            </List.Item>
          )}
        />
      </Card>

      <Modal
        title={`Осмотр: ${selectedPatient?.patient_name}`}
        open={examinationModalVisible}
        onCancel={() => setExaminationModalVisible(false)}
        footer={null}
        width={1000}
      >
        <Tabs
          items={[
            {
              key: 'form',
              label: 'Осмотр',
              children: formTemplate && (
                <Form
                  form={form}
                  layout="vertical"
                  onFinish={handleSaveExamination}
                >
                  {formTemplate.fields_schema.map((field) => renderFormField(field))}
                  
                  <Form.Item>
                    <Button type="primary" htmlType="submit" block>
                      Сохранить осмотр
                    </Button>
                  </Form.Item>
                </Form>
              ),
            },
            {
              key: 'history',
              label: 'История',
              children: patientCard && (
                <div>
                  <Title level={4}>Жизненные показатели (динамика)</Title>
                  {patientCard.history.dynamics && (
                    <Descriptions bordered column={2} size="small">
                      {patientCard.history.dynamics.systolic_bp && (
                        <Descriptions.Item label="АД систолическое">
                          {patientCard.history.dynamics.systolic_bp.join(' → ')} мм рт.ст.
                        </Descriptions.Item>
                      )}
                      {patientCard.history.dynamics.weight_kg && (
                        <Descriptions.Item label="Масса тела">
                          {patientCard.history.dynamics.weight_kg.join(' → ')} кг
                        </Descriptions.Item>
                      )}
                    </Descriptions>
                  )}

                  <Title level={4} style={{ marginTop: 24 }}>Лабораторные результаты</Title>
                  {patientCard.lab_results.map((order: any) => (
                    <Card key={order.order_id} size="small" title={order.research_code} style={{ marginBottom: 8 }}>
                      {order.results.map((result: any) => (
                        <div key={result.indicator_name} style={{ marginBottom: 8 }}>
                          <Text>{result.indicator_name}: </Text>
                          <Text strong>{result.value_numeric || result.value_text} {result.unit}</Text>
                          {result.is_pathological && (
                            <Tag color="red" style={{ marginLeft: 8 }}>Патология</Tag>
                          )}
                          {result.ref_min && result.ref_max && (
                            <Text type="secondary" style={{ marginLeft: 8 }}>
                              (норма: {result.ref_min} - {result.ref_max})
                            </Text>
                          )}
                        </div>
                      ))}
                    </Card>
                  ))}
                </div>
              ),
            },
          ]}
        />
      </Modal>
    </div>
  )
}

export default Doctor
```
### frontend/src/pages/Kiosk.tsx

```typescriptx
import React, { useState } from 'react'
import { Card, Typography, Input, Button, Result, Space, message } from 'antd'
import { UserOutlined, PhoneOutlined, CheckCircleOutlined } from '@ant-design/icons'
import apiClient from '../api/client'

const { Title, Text } = Typography

const Kiosk: React.FC = () => {
  const [step, setStep] = useState<'input' | 'result'>('input')
  const [snils, setSnils] = useState('')
  const [phone, setPhone] = useState('')
  const [ticketInfo, setTicketInfo] = useState<any>(null)
  const [loading, setLoading] = useState(false)

  const handleGetTicket = async () => {
    if (!snils && !phone) {
      message.error('Введите СНИЛС или телефон')
      return
    }

    setLoading(true)
    try {
      const KIOSK_API_KEY = 'demo-kiosk-key' // В реальности берётся из env
      const response = await apiClient.post('/kiosk/tickets', null, {
        params: {
          snils: snils || undefined,
          phone: phone || undefined,
        },
        headers: {
          'X-Kiosk-API-Key': KIOSK_API_KEY,
        },
      })
      setTicketInfo(response.data)
      setStep('result')
    } catch (error: any) {
      message.error(error.response?.data?.detail || 'Ошибка получения талона')
    } finally {
      setLoading(false)
    }
  }

  const handleReset = () => {
    setStep('input')
    setSnils('')
    setPhone('')
    setTicketInfo(null)
  }

  return (
    <div style={{ 
      minHeight: '100vh', 
      background: 'linear-gradient(135deg, #667eea 0%, #764ba2 100%)',
      display: 'flex',
      justifyContent: 'center',
      alignItems: 'center',
      padding: 40,
    }}>
      <Card style={{ width: 600, borderRadius: 16 }} bodyStyle={{ padding: 48 }}>
        {step === 'input' ? (
          <>
            <div style={{ textAlign: 'center', marginBottom: 40 }}>
              <Title level={1}>Добро пожаловать!</Title>
              <Text style={{ fontSize: 18 }}>
                Пожалуйста, введите СНИЛС или номер телефона
              </Text>
            </div>

            <Space direction="vertical" size="large" style={{ width: '100%' }}>
              <Input
                size="large"
                prefix={<UserOutlined />}
                placeholder="СНИЛС (123-456-789 00)"
                value={snils}
                onChange={(e) => setSnils(e.target.value)}
              />
              
              <Input
                size="large"
                prefix={<PhoneOutlined />}
                placeholder="+7 (999) 123-45-67"
                value={phone}
                onChange={(e) => setPhone(e.target.value)}
              />

              <Button
                type="primary"
                size="large"
                block
                onClick={handleGetTicket}
                loading={loading}
                style={{ height: 60, fontSize: 18 }}
              >
                Получить талон
              </Button>
            </Space>
          </>
        ) : (
          <Result
            icon={<CheckCircleOutlined style={{ color: '#52c41a' }} />}
            title={<Text style={{ fontSize: 48 }}>{ticketInfo?.ticket_number}</Text>}
            subTitle={
              <Space direction="vertical" size="middle" style={{ marginTop: 24 }}>
                <Text style={{ fontSize: 24 }}>
                  Кабинет: {ticketInfo?.cabinet}
                </Text>
                <Text style={{ fontSize: 20 }}>
                  Этаж: {ticketInfo?.floor}
                </Text>
                <Text style={{ fontSize: 20 }}>
                  Позиция в очереди: {ticketInfo?.position_in_queue}
                </Text>
                <Text style={{ fontSize: 18 }} type="secondary">
                  Ожидаемое время: ~{ticketInfo?.estimated_wait_minutes} мин
                </Text>
              </Space>
            }
            extra={
              <Button size="large" onClick={handleReset}>
                Новый талон
              </Button>
            }
          />
        )}
      </Card>
    </div>
  )
}

export default Kiosk
```
### frontend/src/pages/Login.tsx

```typescriptx
import React, { useState } from 'react'
import { Form, Input, Button, Card, Typography, message } from 'antd'
import { UserOutlined, LockOutlined } from '@ant-design/icons'
import { useNavigate } from 'react-router-dom'
import { useAuthStore } from '../store/authStore'

const { Title, Text } = Typography

const Login: React.FC = () => {
  const navigate = useNavigate()
  const { login, isLoading } = useAuthStore()
  const [error, setError] = useState<string | null>(null)

  const handleSubmit = async (values: { login: string; password: string }) => {
    setError(null)
    try {
      await login(values.login, values.password)
      message.success('Вход выполнен успешно')
      navigate('/dashboard')
    } catch (err: any) {
      setError(err.response?.data?.detail || 'Ошибка входа')
    }
  }

  return (
    <div style={{ 
      display: 'flex', 
      justifyContent: 'center', 
      alignItems: 'center', 
      minHeight: '100vh',
      background: '#f0f2f5',
    }}>
      <Card style={{ width: 400 }}>
        <Title level={2} style={{ textAlign: 'center', marginBottom: 32 }}>
          МилаТех МИС
        </Title>
        
        <Form
          name="login"
          onFinish={handleSubmit}
          layout="vertical"
          size="large"
        >
          <Form.Item
            name="login"
            rules={[{ required: true, message: 'Введите логин' }]}
          >
            <Input 
              prefix={<UserOutlined />} 
              placeholder="Логин"
            />
          </Form.Item>

          <Form.Item
            name="password"
            rules={[{ required: true, message: 'Введите пароль' }]}
          >
            <Input.Password
              prefix={<LockOutlined />}
              placeholder="Пароль"
            />
          </Form.Item>

          {error && (
            <Text type="danger" style={{ display: 'block', marginBottom: 16 }}>
              {error}
            </Text>
          )}

          <Form.Item>
            <Button 
              type="primary" 
              htmlType="submit" 
              block 
              loading={isLoading}
            >
              Войти
            </Button>
          </Form.Item>
        </Form>

        <Text type="secondary" style={{ display: 'block', textAlign: 'center', fontSize: '12px' }}>
          Демо-пользователи:<br />
          admin / admin123 (администратор)<br />
          doctor / doctor123 (врач)<br />
          registrar / registrar123 (регистратор)
        </Text>
      </Card>
    </div>
  )
}

export default Login
```
### frontend/src/pages/Registrar.tsx

```typescriptx
import React, { useEffect, useState } from 'react'
import { Table, Card, Tag, Typography, Button, Space, Modal, Steps, message, Select } from 'antd'
import { EyeOutlined, PlayCircleOutlined, ReloadOutlined } from '@ant-design/icons'
import { registrarApi, TodayCase, RouteStep } from '../api/registrar'

const { Title, Text } = Typography

const Registrar: React.FC = () => {
  const [cases, setCases] = useState<TodayCase[]>([])
  const [loading, setLoading] = useState(true)
  const [selectedCase, setSelectedCase] = useState<TodayCase | null>(null)
  const [routeModalVisible, setRouteModalVisible] = useState(false)
  const [routeSteps, setRouteSteps] = useState<RouteStep[]>([])
  const [statusFilter, setStatusFilter] = useState<string | undefined>(undefined)

  useEffect(() => {
    loadCases()
  }, [statusFilter])

  const loadCases = async () => {
    setLoading(true)
    try {
      const data = await registrarApi.getTodayCases(statusFilter)
      setCases(data)
    } catch (error) {
      message.error('Ошибка загрузки данных')
    } finally {
      setLoading(false)
    }
  }

  const handleViewRoute = async (caseId: number) => {
    try {
      const data = await registrarApi.getCaseRoute(caseId)
      setRouteSteps(data.steps)
      setRouteModalVisible(true)
    } catch (error) {
      message.error('Ошибка загрузки маршрута')
    }
  }

  const handleStartCase = async (caseId: number) => {
    try {
      await registrarApi.startCase(caseId)
      message.success('ПМО начато')
      loadCases()
    } catch (error: any) {
      message.error(error.response?.data?.detail || 'Ошибка')
    }
  }

  const columns = [
    {
      title: 'Статус',
      dataIndex: 'status_color',
      key: 'status_color',
      width: 80,
      render: (color: string, record: TodayCase) => (
        <Tag color={color === '🟢' ? 'green' : color === '🟡' ? 'orange' : color === '🔴' ? 'red' : 'default'}>
          {record.status_text}
        </Tag>
      ),
    },
    {
      title: 'Пациент',
      dataIndex: 'patient_name',
      key: 'patient_name',
    },
    {
      title: 'Предприятие',
      dataIndex: 'enterprise_name',
      key: 'enterprise_name',
    },
    {
      title: 'Должность',
      dataIndex: 'position',
      key: 'position',
    },
    {
      title: 'Прогресс',
      key: 'progress',
      render: (_: any, record: TodayCase) => (
        <Text>
          {record.progress.completed_steps} / {record.progress.total_steps}
        </Text>
      ),
    },
    {
      title: 'Ожидание',
      key: 'estimated_time',
      render: (_: any, record: TodayCase) => (
        <Text type={record.progress.estimated_completion_minutes > 60 ? 'danger' : undefined}>
          {record.progress.estimated_completion_minutes} мин
        </Text>
      ),
    },
    {
      title: 'Действия',
      key: 'actions',
      render: (_: any, record: TodayCase) => (
        <Space>
          <Button 
            icon={<EyeOutlined />} 
            size="small"
            onClick={() => handleViewRoute(record.id)}
          >
            Маршрут
          </Button>
          {record.status === 'planned' && (
            <Button 
              type="primary"
              icon={<PlayCircleOutlined />} 
              size="small"
              onClick={() => handleStartCase(record.id)}
            >
              Начать
            </Button>
          )}
        </Space>
      ),
    },
  ]

  return (
    <div>
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 24 }}>
        <Title level={2}>Рабочее место регистратора</Title>
        <Space>
          <Select
            placeholder="Фильтр по статусу"
            allowClear
            style={{ width: 200 }}
            onChange={(value) => setStatusFilter(value)}
            options={[
              { value: 'planned', label: 'Запланированные' },
              { value: 'in_progress', label: 'В процессе' },
              { value: 'completed', label: 'Завершённые' },
            ]}
          />
          <Button icon={<ReloadOutlined />} onClick={loadCases}>
            Обновить
          </Button>
        </Space>
      </div>

      <Card>
        <Table
          dataSource={cases}
          columns={columns}
          rowKey="id"
          loading={loading}
          pagination={{ pageSize: 20 }}
          rowClassName={(record) => {
            if (record.status_color === '🔴') return 'row-danger'
            if (record.status_color === '🟡') return 'row-warning'
            return ''
          }}
        />
      </Card>

      <Modal
        title={`Маршрут пациента`}
        open={routeModalVisible}
        onCancel={() => setRouteModalVisible(false)}
        footer={null}
        width={800}
      >
        <Steps
          direction="vertical"
          current={routeSteps.filter(s => s.status === 'completed').length}
          items={routeSteps.map((step) => ({
            title: `${step.step_order}. ${step.specialist_role}`,
            description: (
              <Space direction="vertical" size={0}>
                <Text type="secondary">
                  Кабинет: {step.cabinet || 'Не указан'}
                </Text>
                <Tag color={
                  step.status === 'completed' ? 'green' :
                  step.status === 'in_progress' ? 'blue' :
                  'default'
                }>
                  {step.status === 'completed' ? 'Пройден' :
                   step.status === 'in_progress' ? 'В процессе' :
                   'Ожидает'}
                </Tag>
              </Space>
            ),
            status: step.status === 'completed' ? 'finish' :
                    step.status === 'in_progress' ? 'process' : 'wait',
          }))}
        />
      </Modal>

      <style>{`
        .row-danger {
          background-color: #fff2f0;
        }
        .row-warning {
          background-color: #fffbe6;
        }
      `}</style>
    </div>
  )
}

export default Registrar
```
### frontend/src/store/authStore.ts

```typescript
import { create } from 'zustand'
import { authApi, User } from '../api/auth'

interface AuthState {
  user: User | null
  token: string | null
  isAuthenticated: boolean
  isLoading: boolean
  
  login: (login: string, password: string) => Promise<void>
  logout: () => void
  loadUser: () => Promise<void>
}

export const useAuthStore = create<AuthState>((set) => ({
  user: null,
  token: localStorage.getItem('access_token'),
  isAuthenticated: !!localStorage.getItem('access_token'),
  isLoading: false,

  login: async (login: string, password: string) => {
    set({ isLoading: true })
    try {
      const response = await authApi.login({ login, password })
      localStorage.setItem('access_token', response.access_token)
      
      const user = await authApi.getMe()
      
      set({
        user,
        token: response.access_token,
        isAuthenticated: true,
        isLoading: false,
      })
    } catch (error) {
      set({ isLoading: false })
      throw error
    }
  },

  logout: () => {
    localStorage.removeItem('access_token')
    set({
      user: null,
      token: null,
      isAuthenticated: false,
    })
  },

  loadUser: async () => {
    if (!localStorage.getItem('access_token')) return
    
    set({ isLoading: true })
    try {
      const user = await authApi.getMe()
      set({ user, isAuthenticated: true, isLoading: false })
    } catch (error) {
      localStorage.removeItem('access_token')
      set({ user: null, token: null, isAuthenticated: false, isLoading: false })
    }
  },
}))
```
### frontend/tsconfig.app.json

```json
{
  "compilerOptions": {
    "tsBuildInfoFile": "./node_modules/.tmp/tsconfig.app.tsbuildinfo",
    "target": "es2023",
    "lib": ["ES2023", "DOM"],
    "module": "esnext",
    "types": ["vite/client"],
    "allowArbitraryExtensions": true,
    "skipLibCheck": true,

    /* Bundler mode */
    "moduleResolution": "bundler",
    "allowImportingTsExtensions": true,
    "verbatimModuleSyntax": true,
    "moduleDetection": "force",
    "noEmit": true,
    "jsx": "react-jsx",

    /* Linting */
    "noUnusedLocals": true,
    "noUnusedParameters": true,
    "erasableSyntaxOnly": true,
    "noFallthroughCasesInSwitch": true
  },
  "include": ["src"]
}
```
### frontend/tsconfig.json

```json
{
  "files": [],
  "references": [
    { "path": "./tsconfig.app.json" },
    { "path": "./tsconfig.node.json" }
  ]
}
```
### frontend/tsconfig.node.json

```json
{
  "compilerOptions": {
    "tsBuildInfoFile": "./node_modules/.tmp/tsconfig.node.tsbuildinfo",
    "target": "es2023",
    "lib": ["ES2023"],
    "types": ["node"],
    "skipLibCheck": true,

    /* Bundler mode */
    "module": "nodenext",
    "allowImportingTsExtensions": true,
    "verbatimModuleSyntax": true,
    "moduleDetection": "force",
    "noEmit": true,

    /* Linting */
    "noUnusedLocals": true,
    "noUnusedParameters": true,
    "erasableSyntaxOnly": true,
    "noFallthroughCasesInSwitch": true
  },
  "include": ["vite.config.ts"]
}
```
### frontend/vite.config.ts

```typescript
import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'
import path from 'path'

export default defineConfig({
  plugins: [react()],
  resolve: {
    alias: {
      '@': path.resolve(__dirname, './src'),
    },
  },
  server: {
    port: 3000,
    proxy: {
      '/api': {
        target: 'http://localhost:8000',
        changeOrigin: true,
      },
      '/ws': {
        target: 'ws://localhost:8000',
        ws: true,
      },
    },
  },
})
```
### presentation.md

```markdown
---
marp: true
theme: default
paginate: true
header: 'МилаТех МИС · Презентация'
footer: '© 2026 МилаТех'
style: |
  section { font-family: 'Inter', 'Segoe UI', sans-serif; }
  section.lead h1 { color: #667eea; font-size: 3em; }
  section.lead p { color: #666; font-size: 1.3em; }
  h1 { color: #667eea; }
  h2 { color: #764ba2; }
  .columns { display: grid; grid-template-columns: 1fr 1fr; gap: 2em; }
  .highlight { background: linear-gradient(135deg, #667eea 0%, #764ba2 100%);
               color: white; padding: 1.5em; border-radius: 12px; }
  .metric { font-size: 3em; font-weight: bold; color: #667eea; }
  .tag { display: inline-block; background: #f0f0ff; color: #667eea;
         padding: 0.3em 0.8em; border-radius: 20px; margin: 0.2em; font-size: 0.9em; }
---

<!-- _class: lead -->
# МилаТех МИС
### Единая цифровая система сопровождения пациента

**Умная очередь · ПМО · Медицинская карта · Аналитика**

---

## Проблема

<div class="columns">
<div>

### 🏥 В поликлиниках
- Живые очереди по 2-3 часа
- Пациенты теряются между кабинетами
- Нет прозрачности процесса
- Ручной учёт и бумажные журналы

</div>
<div>

### 🏭 На предприятиях
- ПМО по Приказу 29н — хаос
- Сложно отследить, кто где
- Долгое оформление заключений
- Нет аналитики по здоровью коллектива

</div>
</div>

---

## Решение

<div class="highlight">

### 🚀 МилаТех МИС — единая экосистема

Умная электронная очередь + автоматизация ПМО + медицинская карта + BI-аналитика

**Для пациентов** — комфорт и прозрачность  
**Для врачей** — удобные рабочие места  
**Для руководителей** — полная аналитика в реальном времени  
**Для предприятий** — быстрый ПМО коллектива

</div>

---

## Ключевые модули

| Модуль | Назначение |
|--------|-----------|
| 🎟 **Умная очередь** | Динамическая маршрутизация, приоритеты, табло |
| 📋 **ПМО** | Программы, маршруты, заключения, ЕЦП |
| 🗂 **Медицинская карта** | Осмотры, лаборатория, ФД, динамика |
| 📊 **BI-аналитика** | Dashboard руководителя, отчёты по предприятиям |
| 🔬 **Интеграции** | ЛИС (FHIR/REST), ЕЦП, киоски |
| 🛡 **Стратификация риска** | Автоматическая оценка рисков пациентов |

---

## 🎟 Умная очередь

<div class="columns">
<div>

### Алгоритм работы
1. Пациент получает талон (киоск / регистратура)
2. Система определяет **оптимальный следующий кабинет**
3. Учитывается:
   - Приоритет (льготники, экстренные)
   - Загрузка кабинетов в реальном времени
   - Зависимости между исследованиями
   - Время ожидания

</div>
<div>

### Результат
- ⏱ **-40%** среднего времени ожидания
- 📉 **-60%** жалоб на очереди
- 🎯 **100%** прозрачность процесса
- 🔊 Голосовые вызовы + табло
- 📱 QR-код талона

</div>
</div>

---

## 📋 Автоматизация ПМО

<div class="highlight">

### По Приказу Минздрава №29н

**Программа ПМО** → **Правила для профессий** → **Маршрут пациента**

- Автоматическое формирование маршрута по профессии и вредным факторам
- Контроль прохождения всех кабинетов
- Проверка комплектности перед заключением
- Интеграция с региональной ЕЦП
- Exponential Backoff при ошибках отправки

</div>

---

## 🗂 Единая медицинская карта

### Структурированные данные пациента
- 📝 Осмотры всех специалистов (шаблоны форм)
- 🔬 Лабораторные результаты (с референсами и патологиями)
- 💓 Функциональные исследования (ЭКГ, спирометрия)
- 📈 **Динамика показателей** с автоматическим анализом трендов
- 🎯 **Стратификация риска** по настраиваемым правилам

> 💡 Система сама подсвечивает ухудшения: рост АД, ИМТ, глюкозы

---

## 🔬 Интеграции

<div class="columns">
<div>

### ЛИС (лаборатория)
- ✅ REST API
- ✅ HL7 FHIR R4
- ✅ Файловый обмен (JSON/CSV/XML)
- ✅ Mock для разработки

### ЕЦП (заключения)
- ✅ Автоматическая отправка
- ✅ Повторные попытки (5 мин → 24 ч)
- ✅ Журнал всех операций

</div>
<div>

### Оборудование
- 🖥 Киоски выдачи талонов
- 📺 Табло вызова (WebSocket)
- 🔊 Голосовое оповещение (TTS)
- 📱 QR-сканеры

### Импорт данных
- 📊 XLSX / CSV с маппингом колонок
- 🔍 Автоматический поиск дублей (fuzzy)
- 🔄 Обновление существующих записей

</div>
</div>

---

## 📊 BI-аналитика

### Dashboard руководителя (в реальном времени)

<div class="columns">
<div>

- 📈 Всего ПМО сегодня
- ✅ Завершено / в процессе
- ⚠️ Проблемные случаи
- ⏱ Среднее время ожидания
- 🏆 Самая загруженная точка

</div>
<div>

### Аналитика по предприятиям
- Количество обследованных
- Процент завершивших ПМО
- Выявленные заболевания
- Распределение по рискам
- Период: день / месяц / год

</div>
</div>

---

## 🛡 Стратификация риска

### Автоматическая оценка по правилам

**Примеры правил:**
- АД ≥ 160/100 → 🔴 Высокий риск
- ИМТ ≥ 30 → 🟡 Средний риск
- Глюкоза > 6.1 → 🔴 Высокий риск

### Преимущества
- ⚙️ Настраиваемые правила (JSON-условия)
- 📚 Версионирование наборов правил
- 📋 Реестр пациентов риска
- 🔔 Автоматические рекомендации

---

## 🏗 Архитектура
┌─────────────────────────────────────────────────────┐
│ Frontend: React + TypeScript + Ant Design + Vite │
└─────────────────────────────────────────────────────┘
↕ REST / WebSocket
┌─────────────────────────────────────────────────────┐
│ Backend: FastAPI (Python 3.11+) │
│ ├── Auth (JWT) ├── Queue Service ├── Routing │
│ ├── PMO Module ├── Medical Records ├── BI │
│ └── ECP Gateway ├── LIS Adapters ├── Risk │
└─────────────────────────────────────────────────────┘
↕ ↕ ↕ ↕
┌────────┐ ┌──────────┐ ┌──────────┐ ┌──────────┐
│Postgres│ │ Redis │ │ MinIO │ │ Celery │
│ 16 │ │ (кэш) │ │ (файлы) │ │ (фон) │
└────────┘ └──────────┘ └──────────┘ └────────┘


---

## 💻 Технологии

<div class="columns">
<div>

### Backend
- **FastAPI** — современный async-фреймворк
- **SQLAlchemy 2.0** — ORM с async
- **PostgreSQL 16** — основная БД
- **Redis** — кэш, брокер Celery
- **Alembic** — миграции
- **Pydantic v2** — валидация

</div>
<div>

### Frontend
- **React 19** + **TypeScript**
- **Ant Design 6** — UI-компоненты
- **Zustand** — state management
- **Vite** — сборка
- **WebSocket** — real-time

### DevOps
- **Docker Compose**
- **MinIO** — S3-хранилище
- **Celery** — фоновые задачи

</div>
</div>

---

## 💰 Эффект для клиники

<div class="columns">
<div>

### 📈 Количественные показатели

<div class="metric">-40%</div>
время ожидания пациента

<div class="metric">+30%</div>
пропускная способность

<div class="metric">-50%</div>
бумажного документооборота

</div>
<div>

### 🎯 Качественные показатели

- ✅ Прозрачность процесса для пациента
- ✅ Снижение нагрузки на регистратуру
- ✅ Автоматический контроль качества
- ✅ Готовность к проверкам (Приказ 29н)
- ✅ Аналитика для управленческих решений
- ✅ Масштабируемость на сеть клиник

</div>
</div>

---

## 🗺 Дорожная карта

<div class="columns">
<div>

### ✅ Q1 2026 (сделано)
- Ядро системы
- Умная очередь
- ПМО базовое
- Медицинская карта
- BI dashboard
- Интеграция ЛИС (mock)

</div>
<div>

### 🚀 Q2 2026
- Реальная интеграция с ЕЦП
- Мобильное приложение пациента
- Расписание врачей
- Телемедицина
- Выгрузка в ЕГИСЗ

### 🌟 Q3-Q4 2026
- Сеть клиник (multi-tenant)
- AI-ассистент врача
- Предиктивная аналитика
- Интеграция с ОМС

</div>
</div>

---

## 🎯 Почему мы?

<div class="highlight">

### 🏆 Уникальные преимущества

1. **Умная очередь** — не просто "талончики", а динамическая маршрутизация с учётом зависимостей между кабинетами

2. **ПМО "из коробки"** — полное соответствие Приказу 29н, автоматическое формирование маршрутов

3. **Гибкие интеграции** — ЛИС через FHIR/REST/файлы, ЕЦП с повторными попытками

4. **Стратификация риска** — настраиваемые правила, версионирование, реестр

5. **Современный стек** — FastAPI, React 19, async, Docker — легко развивать

</div>

---

<!-- _class: lead -->
# Спасибо за внимание!

### Готовы к пилотному внедрению

📧 **hello@milatech.ru**  
🌐 **milatech.ru**  
📱 **+7 (495) 000-00-00**

---
```
### README.md

```markdown
# МилаТех МИС

Единая цифровая система сопровождения пациента/работника предприятия.

## Быстрый старт

```bash
# 1. Поднять инфраструктуру
docker-compose up -d postgres redis

# 2. Подождать инициализации БД (~10 сек)
docker-compose logs -f postgres

# 3. Поднять бэкенд
docker-compose up -d backend

# 4. Применить миграции (первый раз)
docker-compose exec backend alembic upgrade head
```
### scripts/init-db.sql

```sql
-- Начальная инициализация PostgreSQL
-- Выполняется только при первом запуске

-- Расширения
CREATE EXTENSION IF NOT EXISTS "uuid-ossp";
CREATE EXTENSION IF NOT EXISTS "pg_trgm";  -- Для fuzzy search

-- Функция для автоматического updated_at
CREATE OR REPLACE FUNCTION update_updated_at_column()
RETURNS TRIGGER AS $$
BEGIN
    NEW.updated_at = NOW();
    RETURN NEW;
END;
$$ language 'plpgsql';

-- Роль для приложения (опционально)
DO $$
BEGIN
    IF NOT EXISTS (SELECT FROM pg_catalog.pg_roles WHERE rolname = 'mila_app') THEN
        CREATE ROLE mila_app WITH LOGIN PASSWORD 'mila_app_secret';
    END IF;
END
$$;

-- Grant privileges
GRANT ALL PRIVILEGES ON DATABASE mila_mis TO mila;
```
### scripts/wait-for-it.sh

```bash
#!/usr/bin/env bash
# Use this script to test if a given TCP host/port are available

WAITFORIT_cmdname=${0##*/}

echoerr() { if [[ $WAITFORIT_QUIET -ne 1 ]]; then echo "$@" 1>&2; fi }

usage()
{
    cat << USAGE >&2
Usage:
    $WAITFORIT_cmdname host:port [-s] [-t timeout] [-- command args]
    -h HOST | --host=HOST       Host or IP under test
    -p PORT | --port=PORT       TCP port under test
                                Alternatively, you specify the host and port as host:port
    -s | --strict               Only execute subcommand if the test succeeds
    -q | --quiet                Don't output any status messages
    -t TIMEOUT | --timeout=TIMEOUT
                                Timeout in seconds, zero for no timeout
    -- COMMAND ARGS             Execute command with args after the test finishes
USAGE
    exit 1
}

wait_for()
{
    if [[ $WAITFORIT_TIMEOUT -gt 0 ]]; then
        echoerr "$WAITFORIT_cmdname: waiting $WAITFORIT_TIMEOUT seconds for $WAITFORIT_HOST:$WAITFORIT_PORT"
    else
        echoerr "$WAITFORIT_cmdname: waiting for $WAITFORIT_HOST:$WAITFORIT_PORT without a timeout"
    fi
    WAITFORIT_start_ts=$(date +%s)
    while :
    do
        if [[ $WAITFORIT_ISBUSY -eq 1 ]]; then
            nc -z $WAITFORIT_HOST $WAITFORIT_PORT
            WAITFORIT_result=$?
        else
            (echo -n > /dev/tcp/$WAITFORIT_HOST/$WAITFORIT_PORT) >/dev/null 2>&1
            WAITFORIT_result=$?
        fi
        if [[ $WAITFORIT_result -eq 0 ]]; then
            WAITFORIT_end_ts=$(date +%s)
            echoerr "$WAITFORIT_cmdname: $WAITFORIT_HOST:$WAITFORIT_PORT is available after $((WAITFORIT_end_ts - WAITFORIT_start_ts)) seconds"
            break
        fi
        sleep 1
    done
    return $WAITFORIT_result
}

wait_for_wrapper()
{
    # In order to support SIGINT during timeout: http://unix.stackexchange.com/a/57692
    if [[ $WAITFORIT_QUIET -eq 1 ]]; then
        timeout $WAITFORIT_BUSYTIMEFLAG $WAITFORIT_TIMEOUT $0 --quiet --child --host=$WAITFORIT_HOST --port=$WAITFORIT_PORT --timeout=$WAITFORIT_TIMEOUT &
    else
        timeout $WAITFORIT_BUSYTIMEFLAG $WAITFORIT_TIMEOUT $0 --child --host=$WAITFORIT_HOST --port=$WAITFORIT_PORT --timeout=$WAITFORIT_TIMEOUT &
    fi
    WAITFORIT_PID=$!
    trap "kill -INT -$WAITFORIT_PID" INT
    wait $WAITFORIT_PID
    WAITFORIT_RESULT=$?
    if [[ $WAITFORIT_RESULT -ne 0 ]]; then
        echoerr "$WAITFORIT_cmdname: timeout occurred after waiting $WAITFORIT_TIMEOUT seconds for $WAITFORIT_HOST:$WAITFORIT_PORT"
    fi
    return $WAITFORIT_RESULT
}

# process arguments
while [[ $# -gt 0 ]]
do
    case "$1" in
        *:* )
        WAITFORIT_hostport=(${1//:/ })
        WAITFORIT_HOST=${WAITFORIT_hostport[0]}
        WAITFORIT_PORT=${WAITFORIT_hostport[1]}
        shift 1
        ;;
        --child)
        WAITFORIT_CHILD=1
        shift 1
        ;;
        -q | --quiet)
        WAITFORIT_QUIET=1
        shift 1
        ;;
        -s | --strict)
        WAITFORIT_STRICT=1
        shift 1
        ;;
        -h)
        WAITFORIT_HOST="$2"
        if [[ $WAITFORIT_HOST == "" ]]; then break; fi
        shift 2
        ;;
        --host=*)
        WAITFORIT_HOST="${1#*=}"
        shift 1
        ;;
        -p)
        WAITFORIT_PORT="$2"
        if [[ $WAITFORIT_PORT == "" ]]; then break; fi
        shift 2
        ;;
        --port=*)
        WAITFORIT_PORT="${1#*=}"
        shift 1
        ;;
        -t)
        WAITFORIT_TIMEOUT="$2"
        if [[ $WAITFORIT_TIMEOUT == "" ]]; then break; fi
        shift 2
        ;;
        --timeout=*)
        WAITFORIT_TIMEOUT="${1#*=}"
        shift 1
        ;;
        --)
        shift
        WAITFORIT_CLI=("$@")
        break
        ;;
        --help)
        usage
        ;;
        *)
        echoerr "Unknown argument: $1"
        usage
        ;;
    esac
done

if [[ "$WAITFORIT_HOST" == "" || "$WAITFORIT_PORT" == "" ]]; then
    echoerr "Error: you need to provide a host and port to test."
    usage
fi

WAITFORIT_TIMEOUT=${WAITFORIT_TIMEOUT:-15}
WAITFORIT_STRICT=${WAITFORIT_STRICT:-0}
WAITFORIT_CHILD=${WAITFORIT_CHILD:-0}
WAITFORIT_QUIET=${WAITFORIT_QUIET:-0}

# Check to see if timeout is from busybox?
WAITFORIT_TIMEOUT_PATH=$(type -p timeout)
WAITFORIT_TIMEOUT_PATH=$(realpath $WAITFORIT_TIMEOUT_PATH 2>/dev/null || readlink -f $WAITFORIT_TIMEOUT_PATH)

WAITFORIT_BUSYTIMEFLAG=""
if [[ $WAITFORIT_TIMEOUT_PATH =~ "busybox" ]]; then
    WAITFORIT_ISBUSY=1
    # Check if busybox timeout uses -t flag
    # (recent Alpine versions don't support -t anymore)
    if timeout &>/dev/stdout | grep -q -e '-t '; then
        WAITFORIT_BUSYTIMEFLAG="-t"
    fi
else
    WAITFORIT_ISBUSY=0
fi

if [[ $WAITFORIT_CHILD -gt 0 ]]; then
    wait_for
    WAITFORIT_RESULT=$?
    exit $WAITFORIT_RESULT
else
    if [[ $WAITFORIT_TIMEOUT -gt 0 ]]; then
        wait_for_wrapper
        WAITFORIT_RESULT=$?
    else
        wait_for
        WAITFORIT_RESULT=$?
    fi
fi

if [[ $WAITFORIT_CLI != "" ]]; then
    if [[ $WAITFORIT_RESULT -ne 0 && $WAITFORIT_STRICT -eq 1 ]]; then
        echoerr "$WAITFORIT_cmdname: strict mode, refusing to execute subprocess"
        exit $WAITFORIT_RESULT
    fi
    exec "${WAITFORIT_CLI[@]}"
else
    exit $WAITFORIT_RESULT
fi
```
### _bugcheck.py

```python
import pathlib, py_compile, traceback

ok = True
for p in sorted(pathlib.Path("backend").rglob("*.py")):
    try:
        py_compile.compile(str(p), doraise=True, cfile=None)
    except Exception as e:
        ok = False
        print("SYNTAX FAIL", p, e)
print("== syntax ok ==" if ok else "== syntax failures ==")

# duplicate top-level class/function definitions in a module (real bug markers)
import ast
for p in sorted(pathlib.Path("backend/app").rglob("*.py")):
    tree = ast.parse(p.read_text(encoding="utf-8"))
    seen = {}
    for node in tree.body:
        if isinstance(node, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            seen.setdefault(node.name, []).append(node.lineno)
    for name, lines in seen.items():
        if len(lines) > 1:
            print(f"DUPLICATE DEF {p}: {name} at lines {lines}")
```
### _enumcheck.py

```python
"""Сверяет все обращения UserRole.X / TicketStatus.X / ... со списком членов Enum."""
import ast, pathlib

# члены перечислений, как они объявлены в моделях
members = {
    "UserRole": [],
    "TicketStatus": [],
    "TicketPriority": [],
    "ServicePointType": [],
    "PmoCaseStatus": [],
    "RouteStepStatus": [],
}
model_files = list(pathlib.Path("backend/app/models").glob("*.py"))
for f in model_files:
    tree = ast.parse(f.read_text(encoding="utf-8"))
    for node in tree.body:
        if isinstance(node, ast.ClassDef) and node.name in members:
            for sub in node.body:
                if isinstance(sub, ast.Assign):
                    for t in sub.targets:
                        if isinstance(t, ast.Name):
                            members[node.name].append(t.id)

print("Члены перечислений:")
for k, v in members.items():
    print(f"  {k} ({len(v)}): {', '.join(v)}")

print("\nНевалидные обращения (Enum.ЧЛЕН, которого нет):")
bad = 0
for f in pathlib.Path("backend").rglob("*.py"):
    if "__pycache__" in str(f):
        continue
    src = f.read_text(encoding="utf-8", errors="replace")
    tree = ast.parse(src)
    for node in ast.walk(tree):
        if (isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name)
                and node.value.id in members and members[node.value.id]):
            if node.attr not in members[node.value.id]:
                bad += 1
                print(f"  {f}:{node.lineno}  {node.value.id}.{node.attr}")
print(f"  всего: {bad}")
```
### _enumprobe.py

```python
import os, sys, traceback
os.environ.update(
    DATABASE_URL="postgresql+asyncpg://mila:x@localhost:5432/x",
    REDIS_URL="redis://localhost:6379/0",
    SECRET_KEY="x" * 32,
)
sys.path.insert(0, os.path.abspath("backend"))

print("=== 1. каждый модуль моделей по отдельности ===")
import importlib
for m in ["app.models.base", "app.models.enterprise", "app.models.patient",
          "app.models.employee", "app.models.user", "app.models.reference",
          "app.models.queue", "app.models.device", "app.models.medical_record",
          "app.models.research_result", "app.models.conclusion",
          "app.models.risk_assessment"]:
    try:
        importlib.import_module(m)
        print("OK  ", m)
    except Exception as e:
        print("FAIL", m, "->", type(e).__name__, ":", str(e).splitlines()[0][:300])

print("\n=== 2. Enum: что реально пишется в БД (name vs value) ===")
from sqlalchemy import Enum as SAEnum
from sqlalchemy.dialects import postgresql
from app.models.queue import ServicePointType, TicketStatus

col_type = SAEnum(ServicePointType, name="service_point_type", native_enum=False)
d = postgresql.dialect()
print("compile(ServicePointType.LAB)          ->", col_type.dialect_impl(d).bind_processor(d)(ServicePointType.LAB))
try:
    print("compile(raw string 'registration')    ->", col_type.bind_processor(d)("registration"))
except Exception as e:
    print("compile(raw string 'registration')    -> FAIL", type(e).__name__, str(e)[:200])
try:
    print("compile(raw string 'REGISTRATION')    ->", col_type.bind_processor(d)("REGISTRATION"))
except Exception as e:
    print("compile(raw string 'REGISTRATION')    -> FAIL", type(e).__name__, str(e)[:200])

print("\n=== 3. падает ли фильтр по строке-value на компиляции запроса ===")
from sqlalchemy import select
from app.models.queue import ServicePoint
from sqlalchemy.dialects import postgresql as pg
for val in ["registration", "REGISTRATION", ServicePointType.REGISTRATION]:
    try:
        q = select(ServicePoint.id).where(ServicePoint.point_type == val)
        compiled = q.compile(dialect=pg.dialect(), compile_kwargs={"literal_binds": True})
        print(f"  {val!r:40} -> {str(compiled).split('WHERE')[1].strip()[:60]}")
    except Exception as e:
        print(f"  {val!r:40} -> FAIL {type(e).__name__}: {str(e).splitlines()[0][:160]}")

print("\n=== 4. зарезервированное имя metadata в QueueTicket ===")
from app.models.queue import QueueTicket
print("  has attr 'metadata' on class:", hasattr(QueueTicket, "metadata"),
      "| is Mapper attr:", "metadata" in QueueTicket.__mapper__.columns)
```
### _importcheck.py

```python
import importlib, os, sys, traceback

os.environ.setdefault("DATABASE_URL", "postgresql+asyncpg://mila:x@localhost:5432/x")
os.environ.setdefault("REDIS_URL", "redis://localhost:6379/0")
os.environ.setdefault("SECRET_KEY", "x" * 32)
sys.path.insert(0, os.path.abspath("backend"))

for mod in [
    "pydantic_settings", "asyncpg", "pandas", "rapidfuzz", "jose", "passlib",
    "networkx", "openpyxl", "email_validator", "qrcode", "httpx", "celery",
]:
    try:
        importlib.import_module(mod)
        print(f"ok   {mod}")
    except Exception as e:
        print(f"MISS {mod}: {type(e).__name__}: {e}")

print("\n== import steps ==")
for target in ["app.models", "app.schemas.user", "app.services.queue_service",
               "app.services.routing_service", "app.api.v1", "app.main"]:
    try:
        importlib.import_module(target)
        print(f"OK   {target}")
    except Exception as e:
        print(f"FAIL {target}: {type(e).__name__}: {e}")
        tb = traceback.format_exc().strip().splitlines()
        for line in tb[-8:]:
            print("     " + line)
```
### _probe2.py

```python
"""Проверка двух гипотез на изолированных моделях (без импорта app.models)."""
from datetime import datetime, timezone
from enum import Enum as PyEnum
from typing import Optional

from sqlalchemy import JSON, DateTime, Integer, String, select
from sqlalchemy import Enum as SAEnum
from sqlalchemy.dialects import postgresql
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

print("=== A. атрибут с именем 'metadata' в декларативной модели ===")


class B(DeclarativeBase):
    pass


try:
    class WithMetadata(B):
        __tablename__ = "with_metadata"
        id: Mapped[int] = mapped_column(primary_key=True)
        metadata: Mapped[Optional[dict]] = mapped_column(JSON)

    print("  результат: НЕ упало (SQLAlchemy разрешил)")
    print("  колонки:", list(WithMetadata.__mapper__.columns.keys()))
except Exception as e:
    print("  результат: FAIL", type(e).__name__, ":", str(e).splitlines()[0][:300])


print("\n=== B. Enum в БД: имя или значение ===")


class ServicePointType(str, PyEnum):
    REGISTRATION = "registration"
    LAB = "lab"


class C(DeclarativeBase):
    pass


class Point(C):
    __tablename__ = "points"
    id: Mapped[int] = mapped_column(primary_key=True)
    point_type: Mapped[ServicePointType] = mapped_column(
        SAEnum(ServicePointType, name="service_point_type", native_enum=False),
        nullable=False,
    )


d = postgresql.dialect()
col = Point.__table__.c.point_type
bp = col.type.bind_processor(d)

print("  что пишется для ServicePointType.LAB ->", repr(bp(ServicePointType.LAB)))
for raw in ["registration", "REGISTRATION", ServicePointType.REGISTRATION]:
    try:
        q = select(Point.id).where(Point.point_type == raw)
        sql = str(q.compile(dialect=d, compile_kwargs={"literal_binds": True})).split("WHERE")[1].strip()
        print(f"  фильтр {raw!r:32} -> OK  {sql}")
    except Exception as e:
        print(f"  фильтр {raw!r:32} -> FAIL {type(e).__name__}: {str(e).splitlines()[0][:180]}")

print("\n=== C. сравнение aware/naive datetime в async-сессии (логика, не БД) ===")
naive = datetime.now()
aware = datetime.now(timezone.utc)
try:
    print("  naive - aware ->", naive - aware)
except TypeError as e:
    print("  naive - aware -> TypeError:", e)
```
### _probe_patched.py

```python
"""Копирует backend в temp, минимально правит 4 блокера и импортирует приложение.

Цель: увидеть СЛЕДУЮЩИЙ слой ошибок, не изменяя файлы проекта.
"""
import os, re, shutil, subprocess, sys, tempfile, pathlib

SRC = pathlib.Path(r"D:\dev\milatech-smartq\backend")
DST = pathlib.Path(tempfile.gettempdir()) / "mila-probe" / "backend"


def copy_tree():
    if DST.exists():
        shutil.rmtree(DST)
    shutil.copytree(SRC, DST, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))


def patch(rel, subs, label):
    p = DST / rel
    text = p.read_text(encoding="utf-8")
    orig = text
    for old, new in subs:
        if old not in text:
            print(f"  !! патч не применился ({label}): не найдено {old[:60]!r}")
        text = text.replace(old, new)
    p.write_text(text, encoding="utf-8")
    print(f"  patched {rel} ({label}): {'изменён' if text != orig else 'БЕЗ ИЗМЕНЕНИЙ'}")


copy_tree()
print("=== ПАТЧИ (только в temp-копии) ===")

# 1. pmo.py: удалить ТОЛЬКО первые (устаревшие) копии двух классов, оставив PmoCase
import ast

p = DST / "app/models/pmo.py"
text = p.read_text(encoding="utf-8")
tree = ast.parse(text)
by_name = {}
for node in tree.body:
    if isinstance(node, ast.ClassDef):
        by_name.setdefault(node.name, []).append(node)
drop_ranges = []
for name, nodes in by_name.items():
    if len(nodes) > 1:
        first = nodes[0]
        drop_ranges.append((first.lineno, first.end_lineno, name))
lines = text.splitlines(keepends=True)
for start, end, name in sorted(drop_ranges, reverse=True):
    print(f"  удаляю первую копию {name}: строки {start}-{end}")
    del lines[start - 1:end]
p.write_text("".join(lines), encoding="utf-8")

# 2. queue_service.py: убрать self-import на уровне модуля
patch("app/services/queue_service.py", [(
    "from app.core.websocket_manager import manager\nfrom app.services.queue_service import get_queue_state\n",
    "from app.core.websocket_manager import manager\n",
)], "module self-import")

# 3. queue_service.py: убрать мёртвый первый start_service (undefined ticket)
p = DST / "app/services/queue_service.py"
text = p.read_text(encoding="utf-8")
dead = re.search(r"async def start_service\(.*?# 🔔 Уведомляем табло.*?return ticket\n\n\n", text, re.S)
if not dead:
    dead = re.search(r"async def start_service\(.*?return ticket\n\n\n", text, re.S)
if dead:
    text = text.replace(dead.group(0), "", 1)
    p.write_text(text, encoding="utf-8")
    print("  patched app/services/queue_service.py: удалён мёртвый первый start_service")
else:
    print("  !! не удалось вырезать мёртвый start_service")

# 4. auth.py: импорт get_current_user наверх
patch("app/api/v1/auth.py", [(
    "from app.schemas.auth import LoginRequest, TokenResponse",
    "from app.schemas.auth import LoginRequest, TokenResponse\nfrom app.core.dependencies import get_current_user",
)], "get_current_user import")
p = DST / "app/api/v1/auth.py"
p.write_text(p.read_text(encoding="utf-8").replace(
    "\n\n# Чтобы избежать циклического импорта\nfrom app.core.dependencies import get_current_user\n", "\n"),
    encoding="utf-8")

# 5. kiosk.py: get_kiosk_auth -> get_kiosk_device
patch("app/api/v1/kiosk.py", [("get_kiosk_auth", "get_kiosk_device")], "kiosk auth name")

# 6. models: зарезервированное имя metadata
for rel in ("app/models/queue.py", "app/models/research_result.py"):
    patch(rel, [('metadata: Mapped[Optional[dict]] = mapped_column(JSON)',
                 'extra_metadata: Mapped[Optional[dict]] = mapped_column("metadata", JSON)')],
          "reserved metadata attr")

# 7. doctor.py: несуществующие члены UserRole
patch("app/api/v1/doctor.py", [("UserRole.NEUROLOGIST", "UserRole.DOCTOR"),
                               ("UserRole.OPHTHALMOLOGIST", "UserRole.DOCTOR")],
      "invalid UserRole members")

# 8. patient.py: relationship("Enterprise") без ForeignKey -> маппер не конфигурируется
patch("app/models/patient.py", [
    ("from sqlalchemy import String, Date, Text, Boolean",
     "from sqlalchemy import String, Date, Text, Boolean, ForeignKey"),
    ('enterprise_id: Mapped[Optional[int]] = mapped_column(index=True)',
     'enterprise_id: Mapped[Optional[int]] = mapped_column(ForeignKey("enterprises.id"), index=True)'),
], "patient.enterprise FK")

env = dict(os.environ)
env.update(DATABASE_URL="postgresql+asyncpg://mila:x@localhost:5432/x",
           REDIS_URL="redis://localhost:6379/0", SECRET_KEY="x" * 32,
           PYTHONPATH=str(DST), PYTHONIOENCODING="utf-8")

probe = DST / "_probe.py"
probe.write_text('''
import importlib, traceback
for t in ["app.models", "app.api.v1", "app.main"]:
    try:
        importlib.import_module(t); print("OK  ", t)
    except Exception as e:
        print("FAIL", t, "->", type(e).__name__, ":", str(e).splitlines()[0][:300])
        tb = traceback.format_exc().strip().splitlines()
        print("\\n".join("     " + l for l in tb[-6:]))
try:
    from app.main import app
    print("\\n=== OpenAPI ===")
    spec = app.openapi()
    print("путей в схеме:", len(spec["paths"]))
    for path in sorted(spec["paths"]):
        methods = ",".join(sorted(m.upper() for m in spec["paths"][path]))
        print(f"  {methods:20} {path}")
except Exception as e:
    print("APP FAIL", type(e).__name__, ":", str(e)[:400])

''', encoding="utf-8")

print("\n=== ИМПОРТ ПАТЧЕННОЙ КОПИИ ===")
venv_py = pathlib.Path(tempfile.gettempdir()) / "mila-audit-venv" / "Scripts" / "python.exe"
r = subprocess.run([str(venv_py), str(probe)], cwd=str(DST), env=env,
                   capture_output=True, text=True, encoding="utf-8", errors="replace")
print(r.stdout[-14000:])
if r.stderr.strip():
    print("--- stderr (первые 3000) ---")
    print(r.stderr[:3000])
```
### _tree.py

```python
import pathlib

for p in sorted(pathlib.Path(".").rglob("*")):
    s = str(p)
    if any(x in s for x in ("__pycache__", ".pyc", "node_modules", ".git\\")):
        continue
    if p.is_file():
        print(f"{p.stat().st_size:>8}  {s}")
```
### _verify.py

```python
"""Bootability + static analysis probe. Runs in a throwaway venv."""
import os, subprocess, sys, tempfile, pathlib, importlib, traceback

BACKEND = pathlib.Path(r"D:\dev\milatech-smartq\backend")
VENV = pathlib.Path(tempfile.gettempdir()) / "mila-audit-venv"


def run(cmd, **kw):
    print("$ " + " ".join(str(c) for c in cmd), flush=True)
    p = subprocess.run(cmd, capture_output=True, text=True, **kw)
    out = (p.stdout or "") + (p.stderr or "")
    print(out.strip()[:8000], flush=True)
    print(f"[exit {p.returncode}]\n", flush=True)
    return p.returncode


if not VENV.exists():
    run([sys.executable, "-m", "venv", "--system-site-packages", str(VENV)])

py = VENV / "Scripts" / "python.exe"
run([str(py), "-m", "pip", "install", "-q", "--disable-pip-version-check",
     "pydantic-settings", "python-jose[cryptography]", "email-validator",
     "openpyxl", "rapidfuzz", "qrcode[pil]", "pyflakes"])

env = dict(os.environ)
env.update({
    "DATABASE_URL": "postgresql+asyncpg://mila:x@localhost:5432/x",
    "REDIS_URL": "redis://localhost:6379/0",
    "SECRET_KEY": "x" * 32,
    "PYTHONPATH": str(BACKEND),
})

print("=== pyflakes (undefined names / unused / redefinitions) ===", flush=True)
run([str(py), "-m", "pyflakes", "app"], cwd=str(BACKEND), env=env)

print("=== import chain ===", flush=True)
probe = BACKEND / "_probe_imports.py"
probe.write_text(
    "import importlib, traceback, sys\n"
    "\n"
    "targets = [\n"
    "    'app.models', 'app.schemas.user', 'app.services.queue_service',\n"
    "    'app.services.routing_service', 'app.api.v1', 'app.main',\n"
    "]\n"
    "for t in targets:\n"
    "    try:\n"
    "        importlib.import_module(t)\n"
    "        print('OK  ', t)\n"
    "    except Exception as e:\n"
    "        print('FAIL', t, '->', type(e).__name__, ':', str(e)[:400])\n"
    "try:\n"
    "    from app.main import app\n"
    "    print('ROUTES', len(app.routes))\n"
    "    for r in app.routes:\n"
    "        m = ','.join(sorted(getattr(r, 'methods', []) or []))\n"
    "        print(' ', m.ljust(12), r.path)\n"
    "except Exception as e:\n"
    "    print('APP FAIL', type(e).__name__, ':', str(e)[:400])\n",
    encoding="utf-8",
)
run([str(py), str(probe)], cwd=str(BACKEND), env=env)
```
