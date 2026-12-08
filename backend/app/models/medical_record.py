import enum
from datetime import datetime, date
from typing import Optional
from sqlalchemy import (
    String, Integer, DateTime, Date, Text, Boolean, Enum,
    ForeignKey, JSON, Float,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship
from app.models.base import Base, TimestampMixin


class VitalSigns(Base, TimestampMixin):
    """
    Жизненные показатели пациента (антропометрия, АД, ЧСС и т.д.).
    Хранятся отдельно для удобства анализа динамики.
    """
    __tablename__ = "vital_signs"

    id: Mapped[int] = mapped_column(primary_key=True)
    patient_id: Mapped[int] = mapped_column(
        ForeignKey("patients.id"), nullable=False, index=True
    )
    record_date: Mapped[date] = mapped_column(Date, nullable=False, index=True)

    # Антропометрия
    height_cm: Mapped[Optional[float]] = mapped_column(Float)
    weight_kg: Mapped[Optional[float]] = mapped_column(Float)
    waist_cm: Mapped[Optional[float]] = mapped_column(Float)

    # Гемодинамика
    systolic_bp: Mapped[Optional[int]] = mapped_column(Integer)  # АД систолическое
    diastolic_bp: Mapped[Optional[int]] = mapped_column(Integer)  # АД диастолическое
    heart_rate: Mapped[Optional[int]] = mapped_column(Integer)   # ЧСС
    spo2: Mapped[Optional[int]] = mapped_column(Integer)         # SpO2

    # Рассчитываемые поля
    @property
    def bmi(self) -> Optional[float]:
        """Индекс массы тела."""
        if self.height_cm and self.weight_kg:
            height_m = self.height_cm / 100
            return round(self.weight_kg / (height_m ** 2), 1)
        return None

    # Связь с записью осмотра (если показатели взяты из осмотра)
    medical_record_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("medical_records.id"), index=True
    )

    # Связи
    patient = relationship("Patient", lazy="selectin")
    medical_record = relationship("MedicalRecord", back_populates="vital_signs", lazy="selectin")

    def __repr__(self) -> str:
        return f"<VitalSigns patient={self.patient_id} date={self.record_date}>"


class MedicalRecord(Base, TimestampMixin):
    """
    Запись медицинского осмотра (п. 11 ТЗ).
    Одна запись = один визит к врачу.
    """
    __tablename__ = "medical_records"

    id: Mapped[int] = mapped_column(primary_key=True)
    patient_id: Mapped[int] = mapped_column(
        ForeignKey("patients.id"), nullable=False, index=True
    )

    # Кто провёл осмотр
    doctor_user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id"), nullable=False, index=True
    )
    doctor_role: Mapped[str] = mapped_column(String(50), nullable=False, index=True)

    # Дата осмотра
    examination_date: Mapped[date] = mapped_column(Date, nullable=False, index=True)

    # Связь с маршрутом ПМО (если осмотр в рамках ПМО)
    route_step_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("pmo_route_steps.id"), index=True
    )

    # Шаблон формы, использованный для осмотра
    form_template_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("form_templates.id"), index=True
    )

    # Структурированные данные осмотра (JSON)
    # Содержит все поля из шаблона формы
    examination_data: Mapped[Optional[dict]] = mapped_column(JSON)

    # Текстовые поля (дублируются для быстрого поиска)
    complaints: Mapped[Optional[str]] = mapped_column(Text)  # Жалобы
    anamnesis: Mapped[Optional[str]] = mapped_column(Text)   # Анамнез
    diagnosis: Mapped[Optional[str]] = mapped_column(Text)   # Диагноз
    recommendations: Mapped[Optional[str]] = mapped_column(Text)  # Рекомендации

    # Связи
    patient = relationship("Patient", lazy="selectin")
    doctor_user = relationship("User", lazy="selectin")
    form_template = relationship("FormTemplate", lazy="selectin")
    route_step = relationship("PmoRouteStep", lazy="selectin")
    vital_signs = relationship("VitalSigns", back_populates="medical_record", lazy="selectin")

    def __repr__(self) -> str:
        return f"<MedicalRecord {self.id} patient={self.patient_id} doctor={self.doctor_role}>"


class FormTemplate(Base, TimestampMixin):
    """
    Шаблон формы осмотра (п. 15 ТЗ).
    Администратор может создавать и редактировать шаблоны для разных специалистов.
    """
    __tablename__ = "form_templates"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    description: Mapped[Optional[str]] = mapped_column(Text)

    # Для какой роли врача предназначен шаблон
    doctor_role: Mapped[str] = mapped_column(String(50), nullable=False, index=True)

    # JSON-схема полей формы
    # Пример:
    # [
    #   {
    #     "id": "complaints",
    #     "type": "textarea",
    #     "label": "Жалобы",
    #     "required": true,
    #     "placeholder": "Опишите жалобы пациента"
    #   },
    #   {
    #     "id": "blood_pressure",
    #     "type": "group",
    #     "label": "Артериальное давление",
    #     "fields": [
    #       {"id": "systolic", "type": "number", "label": "Систолическое", "unit": "мм рт.ст."},
    #       {"id": "diastolic", "type": "number", "label": "Диастолическое", "unit": "мм рт.ст."}
    #     ]
    #   }
    # ]
    fields_schema: Mapped[list] = mapped_column(JSON, nullable=False, default=list)

    # Активен ли шаблон
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)

    # Связи
    medical_records = relationship("MedicalRecord", back_populates="form_template", lazy="selectin")

    def __repr__(self) -> str:
        return f"<FormTemplate {self.id} {self.name} for {self.doctor_role}>"