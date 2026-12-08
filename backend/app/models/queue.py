import enum
from datetime import datetime, date
from typing import Optional
from sqlalchemy import (
    String, Integer, DateTime, Date, Text, Boolean, Enum,
    ForeignKey, JSON,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship
from app.models.base import Base, TimestampMixin


class TicketStatus(str, enum.Enum):
    WAITING = "waiting"           # Ожидает в очереди
    CALLED = "called"             # Вызван (идёт к кабинету)
    IN_SERVICE = "in_service"     # Обслуживается
    COMPLETED = "completed"       # Завершён на точке
    REDIRECTED = "redirected"     # Перенаправлен на другой шаг
    CANCELLED = "cancelled"       # Отменён
    NO_SHOW = "no_show"           # Не явился


class TicketPriority(str, enum.Enum):
    LOW = "low"
    NORMAL = "normal"
    HIGH = "high"               # Инвалиды, беременные, пожилые (п. 7 ТЗ)
    URGENT = "urgent"           # Экстренные случаи


class ServicePointType(str, enum.Enum):
    REGISTRATION = "registration"   # Регистратура
    DOCTOR_CABINET = "doctor"       # Кабинет врача
    LAB = "lab"                     # Лаборатория (забор крови)
    FD = "fd"                       # Функциональная диагностика (ЭКГ, спирометрия)
    IMAGING = "imaging"             # Рентген, УЗИ, маммография
    PROCEDURE = "procedure"         # Процедурный кабинет


class ServicePoint(Base, TimestampMixin):
    """
    Точка обслуживания — кабинет врача, лаборатория, регистратура.
    У каждой точки есть тип, номер кабинета и список обслуживаемых ролей.
    """
    __tablename__ = "service_points"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    cabinet_number: Mapped[Optional[str]] = mapped_column(String(50))
    point_type: Mapped[ServicePointType] = mapped_column(
        Enum(ServicePointType, name="service_point_type", native_enum=False),
        nullable=False,
    )
    # Какую роль врача/исследования обслуживает точка
    # Например: "doctor", "ekg", "blood_general"
    specialist_role: Mapped[str] = mapped_column(String(50), nullable=False, index=True)

    floor: Mapped[Optional[str]] = mapped_column(String(50))
    building: Mapped[Optional[str]] = mapped_column(String(100))

    is_active: Mapped[bool] = mapped_column(Boolean, default=True)

    # Среднее время обслуживания (в минутах) — для расчёта загрузки
    avg_service_time_minutes: Mapped[int] = mapped_column(Integer, default=10)

    # Связи
    queue_tickets = relationship("QueueTicket", back_populates="service_point", lazy="selectin")

    def __repr__(self) -> str:
        return f"<ServicePoint {self.id} {self.name} ({self.specialist_role})>"


class QueueSession(Base, TimestampMixin):
    """
    Рабочая смена точки обслуживания.
    Открывается оператором в начале дня, закрывается в конце.
    Нужна для статистики и учёта перерывов.
    """
    __tablename__ = "queue_sessions"

    id: Mapped[int] = mapped_column(primary_key=True)
    service_point_id: Mapped[int] = mapped_column(
        ForeignKey("service_points.id"), nullable=False, index=True
    )
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id"), nullable=False, index=True
    )
    session_date: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    ended_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))

    # Статистика сессии
    total_served: Mapped[int] = mapped_column(Integer, default=0)
    total_wait_time_minutes: Mapped[int] = mapped_column(Integer, default=0)
    total_service_time_minutes: Mapped[int] = mapped_column(Integer, default=0)

    # Связи
    service_point = relationship("ServicePoint", lazy="selectin")
    user = relationship("User", lazy="selectin")
    tickets = relationship("QueueTicket", back_populates="session", lazy="selectin")


class QueueTicket(Base, TimestampMixin):
    """
    Электронный талон (п. 7 ТЗ).
    Может быть:
    - обычным (живая очередь)
    - привязанным к шагу маршрута ПМО (умная очередь)
    """
    __tablename__ = "queue_tickets"

    id: Mapped[int] = mapped_column(primary_key=True)

    # Номер талона (отображается на табло): "А-001", "B-045"
    ticket_number: Mapped[str] = mapped_column(String(20), nullable=False, index=True)

    # Префикс для группы услуг: "A" — регистратура, "B" — врачи, "C" — лаборатория
    prefix: Mapped[str] = mapped_column(String(5), nullable=False)

    patient_id: Mapped[int] = mapped_column(
        ForeignKey("patients.id"), nullable=False, index=True
    )

    # Связь с маршрутом ПМО (если талон для умной очереди)
    route_step_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("pmo_route_steps.id"), index=True
    )

    # Целевая точка обслуживания
    service_point_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("service_points.id"), index=True
    )

    # Сессия точки (в какую смену попал талон)
    session_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("queue_sessions.id"), index=True
    )

    status: Mapped[TicketStatus] = mapped_column(
        Enum(TicketStatus, name="ticket_status", native_enum=False),
        nullable=False,
        default=TicketStatus.WAITING,
        index=True,
    )

    priority: Mapped[TicketPriority] = mapped_column(
        Enum(TicketPriority, name="ticket_priority", native_enum=False),
        nullable=False,
        default=TicketPriority.NORMAL,
    )

    # Временные метки
    issued_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    called_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    service_started_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    completed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))

    # Кто обслужил
    served_by_user_id: Mapped[Optional[int]] = mapped_column(ForeignKey("users.id"))

    # Для QR-кода (уникальный токен)
    qr_token: Mapped[str] = mapped_column(String(64), unique=True, nullable=False, index=True)

    # Дополнительные данные (например, цель визита)
    metadata: Mapped[Optional[dict]] = mapped_column(JSON)

    # Связи
    patient = relationship("Patient", back_populates="queue_tickets", lazy="selectin")
    service_point = relationship("ServicePoint", back_populates="queue_tickets", lazy="selectin")
    session = relationship("QueueSession", back_populates="tickets", lazy="selectin")
    served_by_user = relationship("User", lazy="selectin")
    route_step = relationship("PmoRouteStep", lazy="selectin")

    @property
    def wait_time_minutes(self) -> Optional[int]:
        """Время ожидания в очереди (от выдачи до вызова)."""
        if not self.called_at:
            return None
        delta = self.called_at - self.issued_at
        return int(delta.total_seconds() / 60)

    @property
    def service_time_minutes(self) -> Optional[int]:
        """Время обслуживания."""
        if not self.service_started_at or not self.completed_at:
            return None
        delta = self.completed_at - self.service_started_at
        return int(delta.total_seconds() / 60)

    def __repr__(self) -> str:
        return f"<QueueTicket {self.ticket_number} status={self.status.value}>"