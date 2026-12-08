from fastapi import APIRouter, Depends, HTTPException, UploadFile, File, Form, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.dependencies import get_current_user, require_role
from app.db.session import get_db
from app.models.user import User, UserRole
from app.schemas.import_api import ImportResponse, ColumnMappingItem
from app.services.import_service import import_employees_from_file

router = APIRouter()


@router.post(
    "/enterprises/{enterprise_id}/employees",
    response_model=ImportResponse,
    summary="Импорт работников из XLSX/CSV",
)
async def import_employees(
    enterprise_id: int,
    file: UploadFile = File(...),
    column_mapping: str = Form(
        ...,
        description="JSON-строка с маппингом: [{'file_column':'ФИО','system_field':'last_name'}, ...]",
    ),
    on_duplicate: str = Form(default="skip"),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role(
        UserRole.SYSTEM_ADMIN,
        UserRole.REGISTRAR,
        UserRole.CMT_HEAD,
    )),
):
    """
    Загружает XLSX/CSV с работниками предприятия.

    Требует явного маппинга колонок — администратор указывает,
    какая колонка файла за что отвечает.
    """
    import json
    try:
        mapping_data = json.loads(column_mapping)
        mapping = {item["file_column"]: item["system_field"] for item in mapping_data}
    except (json.JSONDecodeError, KeyError, TypeError) as e:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Некорректный формат column_mapping: {e}",
        )

    if not file.filename:
        raise HTTPException(status_code=400, detail="Файл не выбран")

    content = await file.read()

    try:
        report = await import_employees_from_file(
            db=db,
            enterprise_id=enterprise_id,
            file_content=content,
            filename=file.filename,
            column_mapping=mapping,
            on_duplicate=on_duplicate,
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))

    return ImportResponse(**report.to_dict())


@router.get(
    "/import/mappable-fields",
    summary="Список полей, доступных для маппинга",
)
async def get_mappable_fields(
    current_user: User = Depends(get_current_user),
):
    """Возвращает список полей, которые можно маппить из файла."""
    from app.services.import_service import MAPPABLE_FIELDS, REQUIRED_FIELDS
    return {
        "available_fields": MAPPABLE_FIELDS,
        "required_fields": REQUIRED_FIELDS,
    }