import random
from fastapi import APIRouter
from pydantic import BaseModel

router = APIRouter(prefix="/mock-ecp", tags=["Mock ЕЦП (для тестов)"])


class MockEcpRequest(BaseModel):
    document_type: str
    case_id: int
    patient_id: int
    fitness_category: str


@router.post("/receive")
async def mock_ecp_receive(data: MockEcpRequest):
    """
    Имитирует поведение региональной системы ЕЦП.
    С вероятностью 80% принимает документ, с 20% возвращает ошибку валидации.
    """
    # Имитация задержки сети
    import asyncio
    await asyncio.sleep(0.5)

    if random.random() < 0.8:
        return {
            "status": "accepted",
            "ecp_document_id": f"ECP-{random.randint(10000, 99999)}",
            "message": "Документ успешно зарегистрирован"
        }
    else:
        return {
            "status": "rejected",
            "error": "VALIDATION_ERROR",
            "message": "Ошибка валидации: Отсутствует обязательное поле 'snils' в данных пациента"
        }