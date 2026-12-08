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