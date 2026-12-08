"""
REST API адаптер для интеграции с ЛИС (вариант A).
Предполагает, что ЛИС предоставляет REST API.
"""
import httpx
from datetime import datetime, timezone
from typing import Optional
from app.integrations.lis.base import LISIntegrationBase


class RestLISAdapter(LISIntegrationBase):
    """REST API адаптер для ЛИС."""

    def __init__(self, base_url: str, api_key: str):
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.client = httpx.AsyncClient(
            base_url=self.base_url,
            headers={"Authorization": f"Bearer {api_key}"},
            timeout=30.0,
        )

    async def send_order(self, order_data: dict) -> dict:
        """Отправляет заказ в ЛИС через REST API."""
        payload = {
            "patient_id": order_data["patient_id"],
            "research_code": order_data["research_code"],
            "barcode": order_data.get("barcode"),
            "ordered_at": order_data["ordered_at"],
        }

        response = await self.client.post("/orders", json=payload)
        response.raise_for_status()
        return response.json()

    async def receive_results(self) -> list[dict]:
        """Получает новые результаты из ЛИС."""
        response = await self.client.get("/results/new")
        response.raise_for_status()
        return response.json()

    async def get_order_status(self, order_id: str) -> dict:
        """Получает статус заказа."""
        response = await self.client.get(f"/orders/{order_id}/status")
        response.raise_for_status()
        return response.json()

    async def health_check(self) -> bool:
        """Проверяет доступность ЛИС."""
        try:
            response = await self.client.get("/health")
            return response.status_code == 200
        except Exception:
            return False

    async def close(self):
        """Закрывает HTTP-клиент."""
        await self.client.aclose()