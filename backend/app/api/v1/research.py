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