import enum
from datetime import datetime, date
from typing import Optional
from sqlalchemy import (
    String, Integer, DateTime, Date, Text, Boolean, Enum,
    ForeignKey, JSON,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship
from app.models.base import Base, TimestampMixin


class FitnessCategory(str, enum.Enum):
    FIT = "fit"                           # Годен
    FIT_WITH_RESTRICTIONS = "fit_restrictions"  # Годен с ограничениями
    TEMPORARILY_UNFIT = "temp_unfit"      # Временно не годен
    UNFIT = "unfit"                       # Не годен


class EcpLogStatus(str, enum.Enum):
    CREATED = "created"       # Создано, ожидает отправки
    SENT = "sent"             # Отправлено, ждём ответа
    ACCEPTED = "accepted"     # Принято ЕЦП
    REJECTED = "rejected"     # Отклонено ЕЦП (ошибка валидации)
    FAILED = "failed"         # Техническая ошибка (таймаут, сеть)


class PmoConclusion(Base, TimestampMixin):
    """
    Итоговое заключение по результатам ПМО (п. 16 ТЗ).
    Формируется врачом-профпатологом.
    """
    __tablename__ = "pmo_conclusions"

    id: Mapped[int] = mapped_column(primary_key=True)
    case_id: Mapped[int] = mapped_column(
        ForeignKey("pmo_cases.id"), unique=True, nullable=False, index=True
    )

    # Данные заключения
    fitness_category: Mapped[FitnessCategory] = mapped_column(
        Enum(FitnessCategory, name="fitness_category", native_enum=False),
        nullable=False,
    )
    recommendations: Mapped[Optional[str]] = mapped_column(Text)
    restrictions: Mapped[Optional[str]] = mapped_column(Text)  # Ограничения по работе

    # Кто сформировал
    doctor_user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    signed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)

    # Проверка качества (п. 17 ТЗ)
    is_complete: Mapped[bool] = mapped_column(Boolean, default=False)
    completeness_check_details: Mapped[Optional[dict]] = mapped_column(JSON)  # Детали проверки

    # Связи
    case = relationship("PmoCase", back_populates="conclusion", lazy="selectin")
    doctor_user = relationship("User", lazy="selectin")
    ecp_logs = relationship("EcpIntegrationLog", back_populates="conclusion", lazy="selectin")

    def __repr__(self) -> str:
        return f"<PmoConclusion case={self.case_id} category={self.fitness_category.value}>"


class EcpIntegrationLog(Base, TimestampMixin):
    """
    Журнал обмена данными с ЕЦП (п. 19 ТЗ).
    Фиксирует каждое сообщение и его статус.
    """
    __tablename__ = "ecp_integration_logs"

    id: Mapped[int] = mapped_column(primary_key=True)
    conclusion_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("pmo_conclusions.id"), index=True
    )

    document_type: Mapped[str] = mapped_column(String(50), nullable=False)  # "pmo_conclusion", "patient_data"
    
    # Исходные данные, которые мы отправили
    payload: Mapped[dict] = mapped_column(JSON, nullable=False)

    status: Mapped[EcpLogStatus] = mapped_column(
        Enum(EcpLogStatus, name="ecp_log_status", native_enum=False),
        nullable=False,
        default=EcpLogStatus.CREATED,
        index=True,
    )

    # Ответ от ЕЦП
    ecp_response_code: Mapped[Optional[str]] = mapped_column(String(50))
    ecp_response_message: Mapped[Optional[str]] = mapped_column(Text)
    ecp_raw_response: Mapped[Optional[dict]] = mapped_column(JSON)

    # Механизм повторных попыток
    retry_count: Mapped[int] = mapped_column(Integer, default=0)
    next_retry_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), index=True)

    # Связи
    conclusion = relationship("PmoConclusion", back_populates="ecp_logs", lazy="selectin")

    def __repr__(self) -> str:
        return f"<EcpIntegrationLog {self.id} status={self.status.value}>"