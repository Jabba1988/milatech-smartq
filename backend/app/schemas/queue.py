from datetime import datetime
from typing import Optional
from pydantic import BaseModel, ConfigDict, Field

from app.models.queue import (
    TicketStatus, TicketPriority, ServicePointType,
)


class ServicePointCreate(BaseModel):
    name: str = Field(..., max_length=200)
    cabinet_number: Optional[str] = Field(None, max_length=50)
    point_type: ServicePointType
    specialist_role: str = Field(..., max_length=50)
    floor: Optional[str] = None
    building: Optional[str] = None
    avg_service_time_minutes: int = 10


class ServicePointRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    cabinet_number: Optional[str]
    point_type: ServicePointType
    specialist_role: str
    floor: Optional[str]
    building: Optional[str]
    is_active: bool
    avg_service_time_minutes: int


class TicketIssueRequest(BaseModel):
    patient_id: int
    service_point_id: int
    priority: TicketPriority = TicketPriority.NORMAL
    route_step_id: Optional[int] = None
    metadata: Optional[dict] = None


class QueueTicketRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    ticket_number: str
    prefix: str
    patient_id: int
    service_point_id: Optional[int]
    status: TicketStatus
    priority: TicketPriority
    issued_at: datetime
    called_at: Optional[datetime]
    service_started_at: Optional[datetime]
    completed_at: Optional[datetime]
    wait_time_minutes: Optional[int]
    service_time_minutes: Optional[int]
    qr_token: str


class QueueTicketShort(BaseModel):
    """Для табло — минимум полей."""
    ticket_number: str
    cabinet: Optional[str] = None
    priority: str


class QueueStateResponse(BaseModel):
    waiting_count: int
    called_count: int
    waiting_tickets: list[QueueTicketShort]
    called_tickets: list[QueueTicketShort]
    avg_wait_minutes: int


class KioskTicketResponse(BaseModel):
    """Ответ киоску после выдачи талона."""
    ticket_id: int
    ticket_number: str
    cabinet: Optional[str]
    floor: Optional[str]
    position_in_queue: int
    qr_token: str
    estimated_wait_minutes: int