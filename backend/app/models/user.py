import enum
from typing import Optional
from sqlalchemy import String, Boolean, Enum, ForeignKey
from sqlalchemy.orm import Mapped, mapped_column, relationship
from app.models.base import Base, TimestampMixin


class UserRole(str, enum.Enum):
    """
    Роли пользователей (п. 28 ТЗ).
    Строковые значения — для удобства в БД и API.
    """
    SYSTEM_ADMIN = "system_admin"                 # Системный администратор
    REGISTRAR = "registrar"                       # Регистратор
    QUEUE_OPERATOR = "queue_operator"             # Оператор электронной очереди
    NURSE = "nurse"                               # Медицинская сестра
    DOCTOR = "doctor"                             # Врач
    OCCUPATIONAL_DOCTOR = "occupational_doctor"   # Врач-профпатолог
    DEPARTMENT_HEAD = "department_head"           # Заведующий подразделением
    LAB_SPECIALIST = "lab_specialist"             # Лаборатория
    FD_SPECIALIST = "fd_specialist"               # Функциональная диагностика
    OKK = "okk"                                   # Отдел контроля качества
    STATISTICIAN = "statistician"                 # Статистик
    CMT_HEAD = "cmt_head"                         # Руководитель ЦМТ
    INTEGRATION_ADMIN = "integration_admin"       # Администратор интеграции
    CHIEF_DOCTOR = "chief_doctor"                 # Главный врач


class User(Base, TimestampMixin):
    """
    Учётная запись пользователя системы (п. 27-28 ТЗ).
    Связана с Patient, если пользователь — медработник, который сам является пациентом.
    """
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(primary_key=True)
    login: Mapped[str] = mapped_column(String(50), unique=True, nullable=False, index=True)
    email: Mapped[Optional[str]] = mapped_column(String(100), unique=True, index=True)

    # Имя для отображения в интерфейсе
    display_name: Mapped[str] = mapped_column(String(200), nullable=False)

    # Безопасность
    hashed_password: Mapped[str] = mapped_column(String(200), nullable=False)
    role: Mapped[UserRole] = mapped_column(
        Enum(UserRole, name="user_role", native_enum=False),
        nullable=False,
        index=True,
    )
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)

    # Опциональная связь с медработником (ФИО, должность, подразделение)
    # Для журналирования: кто именно подписал документ
    employee_position: Mapped[Optional[str]] = mapped_column(String(200))
    employee_department: Mapped[Optional[str]] = mapped_column(String(200))

    # Опциональная связь с пациентом (если пользователь — пациент с ЛК)
    patient_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("patients.id"), unique=True, index=True
    )

    # Связи
    patient = relationship("Patient", lazy="selectin")

    def __repr__(self) -> str:
        return f"<User {self.login} role={self.role.value}>"