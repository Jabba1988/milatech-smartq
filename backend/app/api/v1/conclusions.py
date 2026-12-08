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