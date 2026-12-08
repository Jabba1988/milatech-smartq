"""
Mock-адаптер для тестирования (вариант D).
Генерирует случайные результаты исследований.
"""
import random
from datetime import datetime, timezone
from typing import Optional
from app.integrations.lis.base import LISIntegrationBase


class MockLISAdapter(LISIntegrationBase):
    """Mock-адаптер для разработки и тестирования."""

    def __init__(self):
        self.orders = {}  # Хранилище заказов
        self.results = []  # Хранилище результатов

    async def send_order(self, order_data: dict) -> dict:
        """Имитирует отправку заказа в ЛИС."""
        order_id = f"MOCK-{order_data['order_id']}"
        self.orders[order_id] = {
            "lis_order_id": order_id,
            "status": "ordered",
            "created_at": datetime.now(timezone.utc).isoformat(),
        }
        return {"lis_order_id": order_id, "status": "success"}

    async def receive_results(self) -> list[dict]:
        """
        Генерирует случайные результаты для всех активных заказов.
        """
        results = []

        for order_id, order in self.orders.items():
            if order["status"] != "ordered":
                continue

            # Генерируем результаты в зависимости от типа исследования
            research_code = order.get("research_code", "blood_general")
            
            if research_code == "blood_general":
                results.extend(self._generate_blood_general_results(order_id))
            elif research_code == "blood_biochemistry":
                results.extend(self._generate_biochemistry_results(order_id))
            elif research_code == "urine_general":
                results.extend(self._generate_urine_results(order_id))

            # Помечаем заказ как выполненный
            order["status"] = "completed"

        return results

    def _generate_blood_general_results(self, order_id: str) -> list[dict]:
        """Генерирует результаты общего анализа крови."""
        return [
            {
                "order_id": order_id,
                "indicator_code": "hemoglobin",
                "indicator_name": "Гемоглобин",
                "value_type": "numeric",
                "value_numeric": random.uniform(120, 160),
                "unit": "г/л",
                "ref_min": 120,
                "ref_max": 160,
                "performed_at": datetime.now(timezone.utc).isoformat(),
            },
            {
                "order_id": order_id,
                "indicator_code": "leukocytes",
                "indicator_name": "Лейкоциты",
                "value_type": "numeric",
                "value_numeric": random.uniform(4, 9),
                "unit": "10^9/л",
                "ref_min": 4,
                "ref_max": 9,
                "performed_at": datetime.now(timezone.utc).isoformat(),
            },
            {
                "order_id": order_id,
                "indicator_code": "erythrocytes",
                "indicator_name": "Эритроциты",
                "value_type": "numeric",
                "value_numeric": random.uniform(3.8, 5.5),
                "unit": "10^12/л",
                "ref_min": 3.8,
                "ref_max": 5.5,
                "performed_at": datetime.now(timezone.utc).isoformat(),
            },
        ]

    def _generate_biochemistry_results(self, order_id: str) -> list[dict]:
        """Генерирует результаты биохимии крови."""
        return [
            {
                "order_id": order_id,
                "indicator_code": "glucose",
                "indicator_name": "Глюкоза",
                "value_type": "numeric",
                "value_numeric": random.uniform(3.5, 7.5),  # Может быть патология
                "unit": "ммоль/л",
                "ref_min": 3.9,
                "ref_max": 5.9,
                "performed_at": datetime.now(timezone.utc).isoformat(),
            },
            {
                "order_id": order_id,
                "indicator_code": "cholesterol",
                "indicator_name": "Общий холестерин",
                "value_type": "numeric",
                "value_numeric": random.uniform(3.5, 7.0),
                "unit": "ммоль/л",
                "ref_min": 3.0,
                "ref_max": 5.2,
                "performed_at": datetime.now(timezone.utc).isoformat(),
            },
            {
                "order_id": order_id,
                "indicator_code": "creatinine",
                "indicator_name": "Креатинин",
                "value_type": "numeric",
                "value_numeric": random.uniform(60, 120),
                "unit": "мкмоль/л",
                "ref_min": 62,
                "ref_max": 106,
                "performed_at": datetime.now(timezone.utc).isoformat(),
            },
        ]

    def _generate_urine_results(self, order_id: str) -> list[dict]:
        """Генерирует результаты общего анализа мочи."""
        return [
            {
                "order_id": order_id,
                "indicator_code": "color",
                "indicator_name": "Цвет",
                "value_type": "text",
                "value_text": "Светло-жёлтый",
                "ref_text": "Соломенно-жёлтый",
                "performed_at": datetime.now(timezone.utc).isoformat(),
            },
            {
                "order_id": order_id,
                "indicator_code": "protein",
                "indicator_name": "Белок",
                "value_type": "text",
                "value_text": "Отсутствует",
                "ref_text": "Отсутствует",
                "performed_at": datetime.now(timezone.utc).isoformat(),
            },
        ]

    async def get_order_status(self, order_id: str) -> dict:
        """Возвращает статус заказа."""
        lis_order_id = f"MOCK-{order_id}"
        if lis_order_id in self.orders:
            return self.orders[lis_order_id]
        return {"status": "not_found"}

    async def health_check(self) -> bool:
        """Mock всегда доступен."""
        return True