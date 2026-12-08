"""
Фабрика для создания адаптеров ЛИС.
"""
from app.integrations.lis.base import LISIntegrationBase
from app.integrations.lis.mock_adapter import MockLISAdapter
from app.integrations.lis.rest_adapter import RestLISAdapter
from app.integrations.lis.fhir_adapter import FHIRLISAdapter
from app.integrations.lis.file_adapter import FileLISAdapter


class LISAdapterFactory:
    """Фабрика адаптеров ЛИС."""

    @staticmethod
    def create(adapter_type: str, **kwargs) -> LISIntegrationBase:
        """
        Создаёт адаптер указанного типа.
        
        Args:
            adapter_type: "mock", "rest", "fhir", "file"
            **kwargs: параметры для конкретного адаптера
        
        Returns:
            экземпляр адаптера
        """
        if adapter_type == "mock":
            return MockLISAdapter()
        
        elif adapter_type == "rest":
            base_url = kwargs.get("base_url")
            api_key = kwargs.get("api_key")
            if not base_url or not api_key:
                raise ValueError("Для REST-адаптера требуются base_url и api_key")
            return RestLISAdapter(base_url, api_key)
        
        elif adapter_type == "fhir":
            fhir_server_url = kwargs.get("fhir_server_url")
            if not fhir_server_url:
                raise ValueError("Для FHIR-адаптера требуется fhir_server_url")
            return FHIRLISAdapter(fhir_server_url)
        
        elif adapter_type == "file":
            input_dir = kwargs.get("input_dir", "./lis_input")
            output_dir = kwargs.get("output_dir", "./lis_output")
            file_format = kwargs.get("file_format", "json")
            return FileLISAdapter(input_dir, output_dir, file_format)
        
        else:
            raise ValueError(f"Неизвестный тип адаптера: {adapter_type}")