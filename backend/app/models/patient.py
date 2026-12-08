from datetime import date
from typing import Optional
from sqlalchemy import String, Date, Text, Boolean
from sqlalchemy.orm import Mapped, mapped_column, relationship
from app.models.base import Base, TimestampMixin


class Patient(Base, TimestampMixin):
    """
    Единая медицинская запись (п. 5 ТЗ).
    Один пациент = одна запись, независимо от количества осмотров.
    """
    __tablename__ = "patients"

    id: Mapped[int] = mapped_column(primary_key=True)

    # Персональные данные
    last_name: Mapped[str] = mapped_column(String(100), nullable=False, index=True)
    first_name: Mapped[str] = mapped_column(String(100), nullable=False)
    middle_name: Mapped[Optional[str]] = mapped_column(String(100))
    birth_date: Mapped[date] = mapped_column(Date, nullable=False)
    gender: Mapped[str] = mapped_column(String(10), nullable=False)  # M/F

    # Идентификаторы (уникальные индексы для поиска дублей)
    snils: Mapped[Optional[str]] = mapped_column(String(14), unique=True, index=True)
    oms_policy: Mapped[Optional[str]] = mapped_column(String(20), index=True)
    passport_number: Mapped[Optional[str]] = mapped_column(String(20))

    # Контакты
    phone: Mapped[Optional[str]] = mapped_column(String(20))
    address: Mapped[Optional[Text]] = mapped_column(Text)

    # Связь с предприятием (если пациент — работник)
    enterprise_id: Mapped[Optional[int]] = mapped_column(index=True)

    # Флаги
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)

    # Связи
    enterprise = relationship("Enterprise", lazy="selectin")
    medical_records = relationship("MedicalRecord", back_populates="patient", lazy="selectin")
    queue_tickets = relationship("QueueTicket", back_populates="patient", lazy="selectin")

    @property
    def full_name(self) -> str:
        parts = [self.last_name, self.first_name, self.middle_name]
        return " ".join(p for p in parts if p)

    def __repr__(self) -> str:
        return f"<Patient {self.id} {self.full_name}>"