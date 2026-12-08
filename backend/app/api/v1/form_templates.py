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