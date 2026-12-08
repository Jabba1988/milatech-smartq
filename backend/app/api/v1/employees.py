from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select

from app.db.session import get_db
from app.models.employee import Employee

router = APIRouter()


@router.get("/", summary="Список работников")
async def list_employees(
    enterprise_id: int | None = None,
    skip: int = 0,
    limit: int = 50,
    db: AsyncSession = Depends(get_db),
):
    query = select(Employee)
    if enterprise_id:
        query = query.where(Employee.enterprise_id == enterprise_id)

    result = await db.execute(query.offset(skip).limit(limit))
    return result.scalars().all()