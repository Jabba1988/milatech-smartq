"""
HL7 FHIR адаптер для интеграции с ЛИС (вариант B).
Использует стандарт FHIR R4 для обмена медицинскими данными.
"""
import httpx
from datetime import datetime, timezone
from typing import Optional
from app.integrations.lis.base import LISIntegrationBase


class FHIRLISAdapter(LISIntegrationBase):
    """HL7 FHIR адаптер для ЛИС."""

    def __init__(self, fhir_server_url: str):
        self.fhir_server_url = fhir_server_url.rstrip("/")
        self.client = httpx.AsyncClient(
            base_url=self.fhir_server_url,
            headers={"Content-Type": "application/fhir+json"},
            timeout=30.0,
        )

    async def send_order(self, order_data: dict) -> dict:
        """
        Отправляет заказ в FHIR-формате (ServiceRequest).
        """
        service_request = {
            "resourceType": "ServiceRequest",
            "status": "requested",
            "intent": "order",
            "subject": {
                "reference": f"Patient/{order_data['patient_id']}"
            },
            "code": {
                "coding": [{
                    "system": "http://loinc.org",
                    "code": order_data["research_code"],
                }]
            },
            "authoredOn": order_data["ordered_at"],
        }

        response = await self.client.post("/ServiceRequest", json=service_request)
        response.raise_for_status()
        return response.json()

    async def receive_results(self) -> list[dict]:
        """
        Получает результаты в FHIR-формате (Observation).
        """
        response = await self.client.get(
            "/Observation",
            params={"status": "final", "_sort": "-date"},
        )
        response.raise_for_status()
        bundle = response.json()

        results = []
        for entry in bundle.get("entry", []):
            observation = entry.get("resource", {})
            result = self._parse_fhir_observation(observation)
            if result:
                results.append(result)

        return results

    def _parse_fhir_observation(self, observation: dict) -> Optional[dict]:
        """Парсит FHIR Observation в наш формат."""
        try:
            code = observation.get("code", {}).get("coding", [{}])[0].get("code")
            display = observation.get("code", {}).get("coding", [{}])[0].get("display")
            
            value_quantity = observation.get("valueQuantity", {})
            value_string = observation.get("valueString")

            result = {
                "order_id": observation.get("basedOn", [{}])[0].get("reference", "").split("/")[-1],
                "indicator_code": code,
                "indicator_name": display,
                "performed_at": observation.get("effectiveDateTime"),
            }

            if value_quantity:
                result.update({
                    "value_type": "numeric",
                    "value_numeric": value_quantity.get("value"),
                    "unit": value_quantity.get("unit"),
                })

                # Референсные диапазоны
                ref_range = observation.get("referenceRange", [{}])[0]
                low = ref_range.get("low", {}).get("value")
                high = ref_range.get("high", {}).get("value")
                if low:
                    result["ref_min"] = low
                if high:
                    result["ref_max"] = high

            elif value_string:
                result.update({
                    "value_type": "text",
                    "value_text": value_string,
                })

            return result
        except Exception:
            return None

    async def get_order_status(self, order_id: str) -> dict:
        """Получает статус заказа (ServiceRequest)."""
        response = await self.client.get(f"/ServiceRequest/{order_id}")
        response.raise_for_status()
        service_request = response.json()
        return {"status": service_request.get("status")}

    async def health_check(self) -> bool:
        """Проверяет доступность FHIR-сервера."""
        try:
            response = await self.client.get("/metadata")
            return response.status_code == 200
        except Exception:
            return False

    async def close(self):
        """Закрывает HTTP-клиент."""
        await self.client.aclose()