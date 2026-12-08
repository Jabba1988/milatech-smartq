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