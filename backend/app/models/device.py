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