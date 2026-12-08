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