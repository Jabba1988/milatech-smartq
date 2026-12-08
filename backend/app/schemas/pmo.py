from datetime import date, datetime
from typing import Optional
from pydantic import BaseModel, ConfigDict, Field

from app.models.pmo import PmoCaseStatus, RouteStepStatus


class PmoProgramCreate(BaseModel):
    enterprise_id: int
    name: str = Field(..., max_length=200)
    year: int
    is_active: bool = True
    notes: Optional[str] = None


class PmoProgramRuleCreate(BaseModel):
    profession_id: int
    doctors_required: list[str]
    researches_required: list[str]


class PmoProgramRuleRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    profession_id: int
    doctors_required: list
    researches_required: list


class PmoProgramRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    enterprise_id: int
    name: str
    year: int
    is_active: bool
    notes: Optional[str]
    rules: list[PmoProgramRuleRead] = []
    created_at: datetime


class PmoRouteStepRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    step_order: int
    step_type: str
    specialist_role: str
    cabinet: Optional[str]
    status: RouteStepStatus
    started_at: Optional[datetime]
    completed_at: Optional[datetime]


class PmoCaseRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    employee_id: int
    program_id: int
    status: PmoCaseStatus
    planned_date: Optional[date]
    started_at: Optional[datetime]
    completed_at: Optional[datetime]
    route_steps: list[PmoRouteStepRead] = []
    progress: dict = Field(default_factory=dict)


class PmoCaseCreate(BaseModel):
    employee_id: int
    program_id: int
    planned_date: Optional[date] = None