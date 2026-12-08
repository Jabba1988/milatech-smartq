import enum
from datetime import date, datetime
from typing import Optional
from sqlalchemy import (
    String, Integer, Date, DateTime, Text, Boolean, Enum,
    ForeignKey, JSON,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship
from app.models.base import Base, TimestampMixin


class PmoCaseStatus(str, enum.Enum):
    PLANNED = "planned"              # Запланирован
    REGISTERED = "registered"        # Зарегистрирован в очереди
    IN_PROGRESS = "in_progress"      # В процессе
    COMPLETED = "completed"          # Завершён
    CANCELLED = "cancelled"          # Отменён


class RouteStepStatus(str, enum.Enum):
    PENDING = "pending"              # Ожидает
    IN_PROGRESS = "in_progress"      # На приёме
    COMPLETED = "completed"          # Пройден
    SKIPPED = "skipped"              # Пропущен (не требуется)
    CANCELLED = "cancelled"          # Отменён


class PmoProgram(Base, TimestampMixin):
    """
    Программа ПМО для предприятия на год (п. 6 ТЗ).
    Определяет, какие врачи и исследования нужны для каждой профессии.
    """
    __tablename__ = "pmo_programs"

    id: Mapped[int] = mapped_column(primary_key=True)
    enterprise_id: Mapped[int] = mapped_column(
        ForeignKey("enterprises.id"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    year: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    notes: Mapped[Optional[str]] = mapped_column(Text)

    # Связи
    enterprise = relationship("Enterprise", back_populates="pmo_programs", lazy="selectin")
    rules = relationship("PmoProgramRule", back_populates="program", lazy="selectin",
                         cascade="all, delete-orphan")
    cases = relationship("PmoCase", back_populates="program", lazy="selectin")

    def __repr__(self) -> str:
        return f"<PmoProgram {self.enterprise_id} {self.year}>"


class PmoProgramRule(Base, TimestampMixin):
    """
    Правило программы: для какой профессии + вредных факторов →
    какие врачи и исследования обязательны.
    """
    __tablename__ = "pmo_program_rules"

    id: Mapped[int] = mapped_column(primary_key=True)
    program_id: Mapped[int] = mapped_column(
        ForeignKey("pmo_programs.id"), nullable=False, index=True
    )
    profession_id: Mapped[int] = mapped_column(
        ForeignKey("professions.id"), nullable=False, index=True
    )

    # Список обязательных врачей (коды ролей из UserRole)
    # Пример: ["doctor", "neurologist", "ophthalmologist", "occupational_doctor"]
    doctors_required: Mapped[list] = mapped_column(JSON, nullable=False, default=list)

    # Список обязательных исследований
    # Пример: ["blood_general", "blood_biochemistry", "urine_general", "ekg", "spirometry"]
    researches_required: Mapped[list] = mapped_column(JSON, nullable=False, default=list)

    # Связи
    program = relationship("PmoProgram", back_populates="rules", lazy="selectin")
    profession = relationship("Profession", lazy="selectin")

    def __repr__(self) -> str:
        return f"<PmoProgramRule program={self.program_id} profession={self.profession_id}>"


class PmoCase(Base, TimestampMixin):
    """
    Конкретный случай ПМО для работника (п. 3, 6 ТЗ).
    Один работник может иметь несколько случаев (ежегодные осмотры).
    """
    __tablename__ = "pmo_cases"

    id: Mapped[int] = mapped_column(primary_key=True)
    employee_id: Mapped[int] = mapped_column(
        ForeignKey("employees.id"), nullable=False, index=True
    )
    program_id: Mapped[int] = mapped_column(
        ForeignKey("pmo_programs.id"), nullable=False, index=True
    )

    status: Mapped[PmoCaseStatus] = mapped_column(
        Enum(PmoCaseStatus, name="pmo_case_status", native_enum=False),
        nullable=False,
        default=PmoCaseStatus.PLANNED,
        index=True,
    )

    planned_date: Mapped[Optional[date]] = mapped_column(Date)
    started_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    completed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))

    # Итоговое заключение профпатолога (структурированное)
    # {"conclusion": "годен", "restrictions": [...], "diagnoses": [...]}
    final_conclusion: Mapped[Optional[dict]] = mapped_column(JSON)
    final_doctor_id: Mapped[Optional[int]] = mapped_column(ForeignKey("users.id"))

    # Связи
    employee = relationship("Employee", back_populates="pmo_cases", lazy="selectin")
    program = relationship("PmoProgram", back_populates="cases", lazy="selectin")
    route_steps = relationship(
        "PmoRouteStep",
        back_populates="case",
        lazy="selectin",
        cascade="all, delete-orphan",
        order_by="PmoRouteStep.step_order",
    )
    final_doctor = relationship("User", lazy="selectin")
    conclusion = relationship("PmoConclusion", back_populates="case", uselist=False, lazy="selectin")

    @property
    def progress(self) -> dict:
        """Возвращает прогресс прохождения маршрута."""
        total = len(self.route_steps)
        completed = sum(1 for s in self.route_steps if s.status == RouteStepStatus.COMPLETED)
        return {
            "total": total,
            "completed": completed,
            "pending": total - completed,
            "percent": int(completed / total * 100) if total > 0 else 0,
        }

    def __repr__(self) -> str:
        return f"<PmoCase {self.id} employee={self.employee_id} status={self.status.value}>"


class PmoRouteStep(Base, TimestampMixin):
    """
    Один шаг маршрута ПМО (п. 7 ТЗ).
    Например: "кабинет терапевта", "забор крови", "ЭКГ".
    """
    __tablename__ = "pmo_route_steps"

    id: Mapped[int] = mapped_column(primary_key=True)
    case_id: Mapped[int] = mapped_column(
        ForeignKey("pmo_cases.id"), nullable=False, index=True
    )

    step_order: Mapped[int] = mapped_column(Integer, nullable=False)
    step_type: Mapped[str] = mapped_column(String(50), nullable=False)  # "doctor" | "research"
    specialist_role: Mapped[str] = mapped_column(String(50), nullable=False)  # роль врача или тип исследования
    cabinet: Mapped[Optional[str]] = mapped_column(String(100))  # номер кабинета

    status: Mapped[RouteStepStatus] = mapped_column(
        Enum(RouteStepStatus, name="route_step_status", native_enum=False),
        nullable=False,
        default=RouteStepStatus.PENDING,
    )

    started_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    completed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    doctor_user_id: Mapped[Optional[int]] = mapped_column(ForeignKey("users.id"))

    # Результат шага (для исследований — ссылка на результат; для врачей — ссылка на заключение)
    result_id: Mapped[Optional[int]] = mapped_column(Integer)
    result_type: Mapped[Optional[str]] = mapped_column(String(50))  # "lab_result" | "doctor_conclusion"

    # Связи
    case = relationship("PmoCase", back_populates="route_steps", lazy="selectin")
    doctor_user = relationship("User", lazy="selectin")

    def __repr__(self) -> str:
        return f"<PmoRouteStep case={self.case_id} order={self.step_order} {self.specialist_role}>"

    # ... всё предыдущее ...

class PmoProgramRule(Base, TimestampMixin):
    """
    Правило программы: для какой профессии + вредных факторов →
    какие врачи и исследования обязательны, в каком порядке.
    """
    __tablename__ = "pmo_program_rules"

    id: Mapped[int] = mapped_column(primary_key=True)
    program_id: Mapped[int] = mapped_column(
        ForeignKey("pmo_programs.id"), nullable=False, index=True
    )
    profession_id: Mapped[int] = mapped_column(
        ForeignKey("professions.id"), nullable=False, index=True
    )

    # Список обязательных врачей с приоритетами
    # Пример: [
    #   {"role": "doctor", "priority": 10},
    #   {"role": "neurologist", "priority": 20},
    #   {"role": "occupational_doctor", "priority": 100}  # последний
    # ]
    doctors_required: Mapped[list] = mapped_column(JSON, nullable=False, default=list)

    # Список обязательных исследований с приоритетами
    # Пример: [
    #   {"code": "blood_general", "priority": 1},
    #   {"code": "blood_biochemistry", "priority": 1},
    #   {"code": "ekg", "priority": 50},
    #   {"code": "spirometry", "priority": 60}
    # ]
    researches_required: Mapped[list] = mapped_column(JSON, nullable=False, default=list)

    # Переопределение порядка для этой программы (опционально)
    # Если указано — используется вместо базовых приоритетов из справочников
    custom_order: Mapped[Optional[list]] = mapped_column(JSON, default=None)

    # Связи
    program = relationship("PmoProgram", back_populates="rules", lazy="selectin")
    profession = relationship("Profession", lazy="selectin")

    def __repr__(self) -> str:
        return f"<PmoProgramRule program={self.program_id} profession={self.profession_id}>"


class PmoRouteStep(Base, TimestampMixin):
    """
    Один шаг маршрута ПМО.
    """
    __tablename__ = "pmo_route_steps"

    id: Mapped[int] = mapped_column(primary_key=True)
    case_id: Mapped[int] = mapped_column(
        ForeignKey("pmo_cases.id"), nullable=False, index=True
    )

    step_order: Mapped[int] = mapped_column(Integer, nullable=False)
    step_type: Mapped[str] = mapped_column(String(50), nullable=False)  # "doctor" | "research"
    specialist_role: Mapped[str] = mapped_column(String(50), nullable=False)
    cabinet: Mapped[Optional[str]] = mapped_column(String(100))

    status: Mapped[RouteStepStatus] = mapped_column(
        Enum(RouteStepStatus, name="route_step_status", native_enum=False),
        nullable=False,
        default=RouteStepStatus.PENDING,
    )

    # Приоритет шага (для сортировки в умной очереди)
    priority: Mapped[int] = mapped_column(Integer, default=100)

    started_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    completed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    doctor_user_id: Mapped[Optional[int]] = mapped_column(ForeignKey("users.id"))

    # Результат шага
    result_id: Mapped[Optional[int]] = mapped_column(Integer)
    result_type: Mapped[Optional[str]] = mapped_column(String(50))

    # Связи
    case = relationship("PmoCase", back_populates="route_steps", lazy="selectin")
    doctor_user = relationship("User", lazy="selectin")

    def __repr__(self) -> str:
        return f"<PmoRouteStep case={self.case_id} order={self.step_order} {self.specialist_role}>"