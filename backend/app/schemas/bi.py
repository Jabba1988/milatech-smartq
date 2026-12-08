from datetime import date
from typing import Optional
from pydantic import BaseModel


class ExecutiveDashboardResponse(BaseModel):
    date: str
    pmo: dict
    queue: dict
    avg_wait_minutes: int
    avg_pmo_minutes: int
    max_queue: dict


class EnterpriseAnalyticsRequest(BaseModel):
    start_date: Optional[date] = None
    end_date: Optional[date] = None


class EnterpriseAnalyticsResponse(BaseModel):
    enterprise_id: int
    period: dict
    total_examined: int
    completed_pmo: int
    diseases_detected: int
    risk_distribution: dict


class RiskRuleCreate(BaseModel):
    name: str
    description: Optional[str] = None
    risk_category: str
    weight: int = 1
    condition: dict


class RiskRuleRead(BaseModel):
    model_config = {"from_attributes": True}

    id: int
    name: str
    description: Optional[str]
    risk_category: str
    weight: int
    condition: dict
    is_active: bool


class RiskRuleSetCreate(BaseModel):
    name: str
    version: str
    description: Optional[str] = None


class RiskRuleSetRead(BaseModel):
    model_config = {"from_attributes": True}

    id: int
    name: str
    version: str
    description: Optional[str]
    is_active: bool
    rules: list[RiskRuleRead] = []


class PatientRiskAssessmentRead(BaseModel):
    model_config = {"from_attributes": True}

    patient_id: int
    patient_name: str
    risk_category: str
    triggered_rules_count: int
    assessed_at: str
    triggered_rules: list[dict]