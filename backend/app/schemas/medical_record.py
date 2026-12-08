from datetime import date, datetime
from typing import Optional, Any
from pydantic import BaseModel, ConfigDict, Field


class VitalSignsCreate(BaseModel):
    patient_id: int
    record_date: date
    height_cm: Optional[float] = None
    weight_kg: Optional[float] = None
    waist_cm: Optional[float] = None
    systolic_bp: Optional[int] = None
    diastolic_bp: Optional[int] = None
    heart_rate: Optional[int] = None
    spo2: Optional[int] = None


class VitalSignsRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    patient_id: int
    record_date: date
    height_cm: Optional[float]
    weight_kg: Optional[float]
    waist_cm: Optional[float]
    systolic_bp: Optional[int]
    diastolic_bp: Optional[int]
    heart_rate: Optional[int]
    spo2: Optional[int]
    bmi: Optional[float]
    created_at: datetime


class FormFieldSchema(BaseModel):
    """Схема одного поля формы."""
    id: str
    type: str  # "text", "textarea", "number", "select", "checkbox", "group", "date"
    label: str
    required: bool = False
    placeholder: Optional[str] = None
    unit: Optional[str] = None
    options: Optional[list[str]] = None  # Для select
    fields: Optional[list["FormFieldSchema"]] = None  # Для group (рекурсивно)


class FormTemplateCreate(BaseModel):
    name: str = Field(..., max_length=200)
    description: Optional[str] = None
    doctor_role: str = Field(..., max_length=50)
    fields_schema: list[dict] = Field(..., min_length=1)
    is_active: bool = True


class FormTemplateUpdate(BaseModel):
    name: Optional[str] = None
    description: Optional[str] = None
    fields_schema: Optional[list[dict]] = None
    is_active: Optional[bool] = None


class FormTemplateRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    description: Optional[str]
    doctor_role: str
    fields_schema: list[dict]
    is_active: bool
    created_at: datetime
    updated_at: datetime


class MedicalRecordCreate(BaseModel):
    patient_id: int
    doctor_role: str
    examination_date: date
    route_step_id: Optional[int] = None
    form_template_id: Optional[int] = None
    examination_data: Optional[dict] = None
    complaints: Optional[str] = None
    anamnesis: Optional[str] = None
    diagnosis: Optional[str] = None
    recommendations: Optional[str] = None
    vital_signs: Optional[VitalSignsCreate] = None


class MedicalRecordRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    patient_id: int
    doctor_user_id: int
    doctor_role: str
    examination_date: date
    route_step_id: Optional[int]
    form_template_id: Optional[int]
    examination_data: Optional[dict]
    complaints: Optional[str]
    anamnesis: Optional[str]
    diagnosis: Optional[str]
    recommendations: Optional[str]
    created_at: datetime
    updated_at: datetime

    # Вложенные данные
    doctor_name: Optional[str] = None
    vital_signs: list[VitalSignsRead] = []


class MedicalHistoryResponse(BaseModel):
    """История осмотров пациента с динамикой показателей."""
    patient_id: int
    records: list[MedicalRecordRead]
    vital_signs_history: list[VitalSignsRead]
    
    # Динамика основных показателей
    dynamics: dict = Field(default_factory=dict)
    # Пример:
    # {
    #   "systolic_bp": [132, 148, 156],
    #   "diastolic_bp": [80, 92, 94],
    #   "weight_kg": [91, 96, 101],
    #   "bmi": [27.5, 29.0, 30.5]
    # }