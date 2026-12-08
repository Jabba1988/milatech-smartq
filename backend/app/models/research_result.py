import enum
from datetime import datetime, date
from typing import Optional
from sqlalchemy import (
    String, Integer, DateTime, Date, Text, Boolean, Enum,
    ForeignKey, JSON, Float,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship
from app.models.base import Base, TimestampMixin


class ResearchStatus(str, enum.Enum):
    ORDERED = "ordered"           # Назначено
    COLLECTED = "collected"       # Биоматериал собран
    IN_PROGRESS = "in_progress"   # В процессе исследования
    COMPLETED = "completed"       # Результат получен
    CANCELLED = "cancelled"       # Отменено


class ResultValueType(str, enum.Enum):
    NUMERIC = "numeric"           # Числовое значение
    TEXT = "text"                 # Текстовое значение
    CODED = "coded"               # Кодированное значение (из справочника)
    FILE = "file"                 # Файл (например, ЭКГ в формате PDF)


class LabTestOrder(Base, TimestampMixin):
    """
    Заказ на лабораторное исследование (п. 13 ТЗ).
    """
    __tablename__ = "lab_test_orders"

    id: Mapped[int] = mapped_column(primary_key=True)
    patient_id: Mapped[int] = mapped_column(
        ForeignKey("patients.id"), nullable=False, index=True
    )
    research_code: Mapped[str] = mapped_column(String(50), nullable=False, index=True)
    
    # Связь с маршрутом ПМО (если заказ в рамках ПМО)
    route_step_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("pmo_route_steps.id"), index=True
    )

    # Кто назначил
    ordered_by_user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id"), nullable=False
    )

    status: Mapped[ResearchStatus] = mapped_column(
        Enum(ResearchStatus, name="research_status", native_enum=False),
        nullable=False,
        default=ResearchStatus.ORDERED,
    )

    ordered_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    collected_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    completed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))

    # Штрих-код биоматериала
    barcode: Mapped[Optional[str]] = mapped_column(String(100), unique=True, index=True)

    # Дополнительные данные (например, требования к подготовке)
    metadata: Mapped[Optional[dict]] = mapped_column(JSON)

    # Связи
    patient = relationship("Patient", lazy="selectin")
    ordered_by_user = relationship("User", lazy="selectin")
    route_step = relationship("PmoRouteStep", lazy="selectin")
    results = relationship("LabTestResult", back_populates="order", lazy="selectin")

    def __repr__(self) -> str:
        return f"<LabTestOrder {self.id} {self.research_code} status={self.status.value}>"


class LabTestResult(Base, TimestampMixin):
    """
    Результат лабораторного исследования (п. 13 ТЗ).
    Один заказ может иметь несколько результатов (например, биохимия: глюкоза, холестерин и т.д.).
    """
    __tablename__ = "lab_test_results"

    id: Mapped[int] = mapped_column(primary_key=True)
    order_id: Mapped[int] = mapped_column(
        ForeignKey("lab_test_orders.id"), nullable=False, index=True
    )

    # Код показателя (например, "glucose", "cholesterol")
    indicator_code: Mapped[str] = mapped_column(String(50), nullable=False)
    indicator_name: Mapped[str] = mapped_column(String(200), nullable=False)

    # Тип значения
    value_type: Mapped[ResultValueType] = mapped_column(
        Enum(ResultValueType, name="result_value_type", native_enum=False),
        nullable=False,
        default=ResultValueType.NUMERIC,
    )

    # Значение
    value_numeric: Mapped[Optional[float]] = mapped_column(Float)
    value_text: Mapped[Optional[str]] = mapped_column(Text)
    value_coded: Mapped[Optional[str]] = mapped_column(String(100))

    # Единицы измерения
    unit: Mapped[Optional[str]] = mapped_column(String(50))

    # Референсные значения
    ref_min: Mapped[Optional[float]] = mapped_column(Float)
    ref_max: Mapped[Optional[float]] = mapped_column(Float)
    ref_text: Mapped[Optional[str]] = mapped_column(Text)  # Для нечисловых референсов

    # Патология
    is_pathological: Mapped[bool] = mapped_column(Boolean, default=False, index=True)
    pathological_flag: Mapped[Optional[str]] = mapped_column(String(20))  # "H" (high), "L" (low), "A" (abnormal)

    # Дата выполнения
    performed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)

    # Кто выполнил
    performed_by: Mapped[Optional[str]] = mapped_column(String(200))

    # Связи
    order = relationship("LabTestOrder", back_populates="results", lazy="selectin")

    @property
    def is_normal(self) -> bool:
        """Проверяет, находится ли значение в норме."""
        if self.value_type != ResultValueType.NUMERIC:
            return True
        if self.value_numeric is None:
            return True
        if self.ref_min is not None and self.value_numeric < self.ref_min:
            return False
        if self.ref_max is not None and self.value_numeric > self.ref_max:
            return False
        return True

    def __repr__(self) -> str:
        return f"<LabTestResult {self.indicator_code}={self.value_numeric} {self.unit}>"


class FunctionalResearchResult(Base, TimestampMixin):
    """
    Результат функционального исследования (ЭКГ, спирометрия, аудиометрия).
    """
    __tablename__ = "functional_research_results"

    id: Mapped[int] = mapped_column(primary_key=True)
    patient_id: Mapped[int] = mapped_column(
        ForeignKey("patients.id"), nullable=False, index=True
    )
    research_code: Mapped[str] = mapped_column(String(50), nullable=False, index=True)

    # Связь с маршрутом ПМО
    route_step_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("pmo_route_steps.id"), index=True
    )

    # Кто провёл исследование
    performed_by_user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id"), nullable=False
    )

    # Дата исследования
    performed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)

    # Структурированные данные (например, параметры ЭКГ: ЧСС, интервалы)
    structured_data: Mapped[Optional[dict]] = mapped_column(JSON)

    # Текстовое заключение
    conclusion: Mapped[Optional[str]] = mapped_column(Text)

    # Файл исследования (например, PDF с ЭКГ)
    file_path: Mapped[Optional[str]] = mapped_column(String(500))
    file_type: Mapped[Optional[str]] = mapped_column(String(50))  # "pdf", "dicom", "xml"

    # Связи
    patient = relationship("Patient", lazy="selectin")
    performed_by_user = relationship("User", lazy="selectin")
    route_step = relationship("PmoRouteStep", lazy="selectin")

    def __repr__(self) -> str:
        return f"<FunctionalResearchResult {self.id} {self.research_code}>"