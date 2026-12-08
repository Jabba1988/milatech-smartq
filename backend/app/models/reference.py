from typing import Optional
from sqlalchemy import String, Text, Integer, Boolean, Table, Column, ForeignKey, JSON
from sqlalchemy.orm import Mapped, mapped_column, relationship
from app.models.base import Base, TimestampMixin


# Связь M2M: Профессия ↔ Вредный фактор
profession_harmful_factor = Table(
    "profession_harmful_factor",
    Base.metadata,
    Column("profession_id", ForeignKey("professions.id"), primary_key=True),
    Column("harmful_factor_id", ForeignKey("harmful_factors.id"), primary_key=True),
)


class HarmfulFactor(Base, TimestampMixin):
    """Вредный/опасный производственный фактор (по Приказу 29н)."""
    __tablename__ = "harmful_factors"

    id: Mapped[int] = mapped_column(primary_key=True)
    code: Mapped[str] = mapped_column(String(20), unique=True, nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(300), nullable=False)
    description: Mapped[Optional[str]] = mapped_column(Text)

    professions = relationship(
        "Profession",
        secondary=profession_harmful_factor,
        back_populates="harmful_factors",
        lazy="selectin",
    )

    def __repr__(self) -> str:
        return f"<HarmfulFactor {self.code} {self.name}>"


class Profession(Base, TimestampMixin):
    """Профессия/должность (по штатному расписанию предприятия)."""
    __tablename__ = "professions"

    id: Mapped[int] = mapped_column(primary_key=True)
    code: Mapped[str] = mapped_column(String(50), unique=True, nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(200), nullable=False)

    harmful_factors = relationship(
        "HarmfulFactor",
        secondary=profession_harmful_factor,
        back_populates="professions",
        lazy="selectin",
    )

    def __repr__(self) -> str:
        return f"<Profession {self.code} {self.name}>"


class ResearchType(Base, TimestampMixin):
    """
    Справочник типов исследований (лабораторных, функциональных, инструментальных).
    
    Содержит метаданные для умной очереди:
    - order_priority: базовый приоритет порядка (чем меньше, тем раньше)
    - avg_duration_minutes: средняя длительность
    - requires_fasting: требует натощак
    - dependencies: какие исследования должны быть выполнены ДО этого
    """
    __tablename__ = "research_types"

    id: Mapped[int] = mapped_column(primary_key=True)
    code: Mapped[str] = mapped_column(String(50), unique=True, nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    category: Mapped[str] = mapped_column(String(50), nullable=False)  # "lab", "fd", "imaging"

    # Для умной очереди
    order_priority: Mapped[int] = mapped_column(Integer, default=100)  # 1-100, меньше = раньше
    avg_duration_minutes: Mapped[int] = mapped_column(Integer, default=15)
    requires_fasting: Mapped[bool] = mapped_column(Boolean, default=False)

    # Зависимости: какие исследования должны быть выполнены ДО этого
    # Пример: ["blood_general", "blood_biochemistry"] для "ekg"
    dependencies: Mapped[Optional[list]] = mapped_column(JSON, default=list)

    # Связь с точкой обслуживания (какая точка обслуживает этот тип)
    service_point_role: Mapped[str] = mapped_column(String(50), nullable=False)

    is_active: Mapped[bool] = mapped_column(Boolean, default=True)

    def __repr__(self) -> str:
        return f"<ResearchType {self.code} {self.name}>"


class DoctorRole(Base, TimestampMixin):
    """
    Справочник ролей врачей (специалистов).
    
    Содержит метаданные для умной очереди:
    - order_priority: базовый приоритет порядка
    - avg_duration_minutes: средняя длительность приёма
    - dependencies: какие исследования/врачи должны быть ДО этого
    """
    __tablename__ = "doctor_roles"

    id: Mapped[int] = mapped_column(primary_key=True)
    code: Mapped[str] = mapped_column(String(50), unique=True, nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(200), nullable=False)

    # Для умной очереди
    order_priority: Mapped[int] = mapped_column(Integer, default=100)
    avg_duration_minutes: Mapped[int] = mapped_column(Integer, default=10)

    # Зависимости: какие исследования/врачи должны быть ДО этого
    # Пример: ["blood_general", "ekg"] для "occupational_doctor"
    dependencies: Mapped[Optional[list]] = mapped_column(JSON, default=list)

    # Связь с точкой обслуживания
    service_point_role: Mapped[str] = mapped_column(String(50), nullable=False)

    is_active: Mapped[bool] = mapped_column(Boolean, default=True)

    def __repr__(self) -> str:
        return f"<DoctorRole {self.code} {self.name}>"