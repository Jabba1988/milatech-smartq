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