from datetime import datetime
from typing import Optional
from pydantic import BaseModel, ConfigDict


class LabTestOrderCreate(BaseModel):
    patient_id: int
    research_code: str
    route_step_id: Optional[int] = None
    metadata: Optional[dict] = None


class LabTestResultRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    indicator_code: str
    indicator_name: str
    value_type: str
    value_numeric: Optional[float]
    value_text: Optional[str]
    unit: Optional[str]
    ref_min: Optional[float]
    ref_max: Optional[float]
    is_pathological: bool
    pathological_flag: Optional[str]
    performed_at: datetime


class LabTestOrderRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    research_code: str
    status: str
    ordered_at: datetime
    completed_at: Optional[datetime]
    barcode: Optional[str]
    results: list[LabTestResultRead] = []


class FunctionalResearchResultCreate(BaseModel):
    patient_id: int
    research_code: str
    structured_data: Optional[dict] = None
    conclusion: Optional[str] = None
    route_step_id: Optional[int] = None


class FunctionalResearchResultRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    research_code: str
    performed_at: datetime
    structured_data: Optional[dict]
    conclusion: Optional[str]
    file_path: Optional[str]