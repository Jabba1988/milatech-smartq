from typing import Optional
from pydantic import BaseModel, Field


class ColumnMappingItem(BaseModel):
    file_column: str = Field(..., description="Имя колонки в файле")
    system_field: str = Field(..., description="Имя поля системы")


class ImportRequest(BaseModel):
    column_mapping: list[ColumnMappingItem] = Field(
        ...,
        description="Маппинг колонок файла к полям системы",
        min_length=1,
    )
    on_duplicate: str = Field(
        default="skip",
        description="Действие при дубле: 'skip' | 'flag' | 'update'",
    )


class ImportResponse(BaseModel):
    total_rows: int
    created: int
    updated: int
    duplicates: int
    errors: int
    rows: list[dict]