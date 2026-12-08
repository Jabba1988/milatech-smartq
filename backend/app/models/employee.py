from typing import Optional
from sqlalchemy import String, Integer, ForeignKey
from sqlalchemy.orm import Mapped, mapped_column, relationship
from app.models.base import Base, TimestampMixin


class Employee(Base, TimestampMixin):
    """
    Работник предприятия (п. 5 ТЗ).
    Связывает Patient с Enterprise и содержит кадровые данные.
    """
    __tablename__ = "employees"

    id: Mapped[int] = mapped_column(primary_key=True)
    patient_id: Mapped[int] = mapped_column(ForeignKey("patients.id"), unique=True, index=True)
    enterprise_id: Mapped[int] = mapped_column(ForeignKey("enterprises.id"), index=True)

    # Кадровые данные
    tab_number: Mapped[Optional[str]] = mapped_column(String(50))  # табельный номер
    department: Mapped[Optional[str]] = mapped_column(String(200))  # подразделение
    position: Mapped[Optional[str]] = mapped_column(String(200))    # должность
    workshop: Mapped[Optional[str]] = mapped_column(String(200))    # цех
    work_site: Mapped[Optional[str]] = mapped_column(String(200))   # участок

    # Вредные факторы (JSON-подобное хранение через Text, парсим в сервисах)
    harmful_factors: Mapped[Optional[str]] = mapped_column(String(500))

    # Связи
    patient = relationship("Patient", lazy="selectin")
    enterprise = relationship("Enterprise", back_populates="employees", lazy="selectin")
    pmo_cases = relationship("PmoCase", back_populates="employee", lazy="selectin")

    def __repr__(self) -> str:
        return f"<Employee {self.tab_number} {self.patient_id}>"