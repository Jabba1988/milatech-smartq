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