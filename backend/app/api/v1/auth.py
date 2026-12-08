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