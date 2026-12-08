from typing import Optional
from pydantic import BaseModel


class ResearchTypeCreate(BaseModel):
    code: str
    name: str
    category: str
    order_priority: int = 100
    avg_duration_minutes: int = 15
    requires_fasting: bool = False
    dependencies: list[str] = []
    service_point_role: str


class ResearchTypeRead(BaseModel):
    model_config = {"from_attributes": True}

    id: int
    code: str
    name: str
    category: str
    order_priority: int
    avg_duration_minutes: int
    requires_fasting: bool
    dependencies: list[str]
    service_point_role: str
    is_active: bool


class DoctorRoleCreate(BaseModel):
    code: str
    name: str
    order_priority: int = 100
    avg_duration_minutes: int = 10
    dependencies: list[str] = []
    service_point_role: str


class DoctorRoleRead(BaseModel):
    model_config = {"from_attributes": True}

    id: int
    code: str
    name: str
    order_priority: int
    avg_duration_minutes: int
    dependencies: list[str]
    service_point_role: str
    is_active: bool


class NextStepRecommendation(BaseModel):
    step_id: int
    step_type: str
    specialist_role: str
    cabinet: Optional[str]
    floor: Optional[str]
    waiting_count: int
    estimated_wait_minutes: int
    priority: int


class RouteProgress(BaseModel):
    total_steps: int
    completed_steps: int
    pending_steps: int
    status_color: str
    estimated_completion_minutes: int
    issues: list[dict]