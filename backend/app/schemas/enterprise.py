from datetime import date, datetime
from typing import Optional
from pydantic import BaseModel, Field, ConfigDict


class EnterpriseBase(BaseModel):
    name: str = Field(..., min_length=1, max_length=255)
    short_name: Optional[str] = Field(None, max_length=100)
    inn: str = Field(..., min_length=10, max_length=12)
    kpp: Optional[str] = Field(None, max_length=9)
    ogrn: Optional[str] = Field(None, max_length=15)
    legal_address: Optional[str] = None
    actual_address: Optional[str] = None
    contact_person: Optional[str] = Field(None, max_length=200)
    phone: Optional[str] = Field(None, max_length=50)
    email: Optional[str] = Field(None, max_length=100)
    contract_number: Optional[str] = Field(None, max_length=100)
    contract_date_end: Optional[date] = None
    employees_count: Optional[int] = Field(None, ge=0)


class EnterpriseCreate(EnterpriseBase):
    pass


class EnterpriseRead(EnterpriseBase):
    model_config = ConfigDict(from_attributes=True)

    id: int
    created_at: datetime
    updated_at: datetime