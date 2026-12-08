"""
Интеграционный шлюз «МилаТех ↔ ЕЦП» (п. 19 ТЗ).

Реализует:
- Отправку данных
- Обработку ответов (принято / отклонено)
- Логику повторных попыток (Exponential Backoff)
"""
import httpx
from datetime import datetime, timezone, timedelta
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.conclusion import EcpIntegrationLog, EcpLogStatus
from app.core.config import settings


# URL Mock-сервера ЕЦП (для разработки). В продакшене заменится на реальный URL.
ECP_MOCK_URL = "http://localhost:8000/mock-ecp/receive"
# ECP_REAL_URL = "https://ecp.region.ru/api/v1/documents"


async def process_ecp_queue(db: AsyncSession, limit: int = 10):
    """
    Обрабатывает очередь сообщений, ожидающих отправки или повторной отправки.
    Должен вызываться фоновой задачей (Celery) каждые N минут.
    """
    now = datetime.now(timezone.utc)

    # Ищем логи со статусом CREATED или REJECTED/FAILED, у которых наступило время retry
    result = await db.execute(
        select(EcpIntegrationLog).where(
            EcpIntegrationLog.status.in_([EcpLogStatus.CREATED, EcpLogStatus.FAILED, EcpLogStatus.REJECTED]),
            (EcpIntegrationLog.next_retry_at.is_(None)) | (EcpIntegrationLog.next_retry_at <= now)
        ).order_by(EcpIntegrationLog.created_at.asc()).limit(limit)
    )
    logs = result.scalars().all()

    for log in logs:
        await _send_single_log(db, log)


async def _send_single_log(db: AsyncSession, log: EcpIntegrationLog):
    """Отправляет конкретный лог в ЕЦП."""
    log.status = EcpLogStatus.SENT
    log.retry_count += 1
    await db.commit()

    try:
        # Используем httpx для асинхронного HTTP-запроса
        async with httpx.AsyncClient(timeout=15.0) as client:
            response = await client.post(ECP_MOCK_URL, json=log.payload)
            
            log.ecp_raw_response = response.json() if response.headers.get("content-type") == "application/json" else {"text": response.text}
            log.ecp_response_code = str(response.status_code)

            if response.status_code == 200:
                resp_data = log.ecp_raw_response
                if resp_data.get("status") == "accepted":
                    log.status = EcpLogStatus.ACCEPTED
                    log.ecp_response_message = "Документ успешно принят ЕЦП"
                else:
                    log.status = EcpLogStatus.REJECTED
                    log.ecp_response_message = resp_data.get("error", "Отклонено ЕЦП")
                    _schedule_retry(log)
            else:
                log.status = EcpLogStatus.FAILED
                log.ecp_response_message = f"HTTP ошибка: {response.status_code}"
                _schedule_retry(log)

    except httpx.RequestError as exc:
        log.status = EcpLogStatus.FAILED
        log.ecp_response_message = f"Сетевая ошибка: {str(exc)}"
        _schedule_retry(log)
    except Exception as exc:
        log.status = EcpLogStatus.FAILED
        log.ecp_response_message = f"Неизвестная ошибка: {str(exc)}"
        _schedule_retry(log)

    await db.commit()


def _schedule_retry(log: EcpIntegrationLog):
    """
    Рассчитывает время следующей попытки по алгоритму Exponential Backoff.
    1-я попытка: через 5 мин, 2-я: через 15 мин, 3-я: через 1 час, далее: через 24 часа.
    Максимум 5 попыток.
    """
    if log.retry_count >= 5:
        log.ecp_response_message += " [ДОСТИГНУТ ЛИМИТ ПОПЫТОК. ТРЕБУЕТСЯ РУЧНОЕ ВМЕШАТЕЛЬСТВО]"
        return

    delays = [5, 15, 60, 1440, 1440]  # в минутах
    delay_minutes = delays[min(log.retry_count, len(delays) - 1)]
    
    log.next_retry_at = datetime.now(timezone.utc) + timedelta(minutes=delay_minutes)