"""
Абстрактный интерфейс интеграции с ЛИС.
Все адаптеры должны реализовывать этот интерфейс.
"""
from abc import ABC, abstractmethod
from typing import Optional
from datetime import datetime


class LISIntegrationBase(ABC):
    """Базовый класс для всех интеграций с ЛИС."""

    @abstractmethod
    async def send_order(self, order_data: dict) -> dict:
        """
        Отправляет заказ на исследование в ЛИС.
        
        Args:
            order_data: данные заказа (patient_id, research_code, barcode и т.д.)
        
        Returns:
            ответ от ЛИС (например, номер заказа в ЛИС)
        """
        pass

    @abstractmethod
    async def receive_results(self) -> list[dict]:
        """
        Получает новые результаты из ЛИС.
        
        Returns:
            список результатов в унифицированном формате
        """
        pass

    @abstractmethod
    async def get_order_status(self, order_id: str) -> dict:
        """
        Получает статус заказа из ЛИС.
        
        Args:
            order_id: идентификатор заказа в нашей системе
        
        Returns:
            статус заказа
        """
        pass

    @abstractmethod
    async def health_check(self) -> bool:
        """Проверяет доступность ЛИС."""
        pass