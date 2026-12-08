"""
Файловый адаптер для интеграции с ЛИС (вариант C).
Мониторит папку на наличие новых файлов с результатами.
"""
import json
import csv
import xml.etree.ElementTree as ET
from pathlib import Path
from datetime import datetime, timezone
from typing import Optional
from watchdog.observers import Observer
from watchdog.events import FileSystemEventHandler
from app.integrations.lis.base import LISIntegrationBase


class FileLISAdapter(LISIntegrationBase):
    """Файловый адаптер для ЛИС."""

    def __init__(self, input_dir: str, output_dir: str, file_format: str = "json"):
        """
        Args:
            input_dir: папка для входящих файлов с результатами
            output_dir: папка для исходящих файлов с заказами
            file_format: формат файлов ("json", "csv", "xml")
        """
        self.input_dir = Path(input_dir)
        self.output_dir = Path(output_dir)
        self.file_format = file_format

        # Создаём папки, если их нет
        self.input_dir.mkdir(parents=True, exist_ok=True)
        self.output_dir.mkdir(parents=True, exist_ok=True)

        # Обработчик новых файлов
        self.observer = None
        self.new_files = []

    async def start_monitoring(self):
        """Запускает мониторинг папки с результатами."""
        event_handler = FileHandler(self.new_files, self.file_format)
        self.observer = Observer()
        self.observer.schedule(event_handler, str(self.input_dir), recursive=False)
        self.observer.start()

    async def stop_monitoring(self):
        """Останавливает мониторинг."""
        if self.observer:
            self.observer.stop()
            self.observer.join()

    async def send_order(self, order_data: dict) -> dict:
        """Сохраняет заказ в файл."""
        timestamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
        filename = f"order_{order_data['order_id']}_{timestamp}.{self.file_format}"
        filepath = self.output_dir / filename

        if self.file_format == "json":
            with open(filepath, "w", encoding="utf-8") as f:
                json.dump(order_data, f, ensure_ascii=False, indent=2)
        elif self.file_format == "csv":
            with open(filepath, "w", newline="", encoding="utf-8") as f:
                writer = csv.DictWriter(f, fieldnames=order_data.keys())
                writer.writeheader()
                writer.writerow(order_data)
        elif self.file_format == "xml":
            root = ET.Element("order")
            for key, value in order_data.items():
                child = ET.SubElement(root, key)
                child.text = str(value)
            tree = ET.ElementTree(root)
            tree.write(filepath, encoding="utf-8", xml_declaration=True)

        return {"file_path": str(filepath), "status": "success"}

    async def receive_results(self) -> list[dict]:
        """Читает новые файлы с результатами."""
        results = []

        for filepath in self.new_files:
            try:
                file_results = self._parse_result_file(filepath)
                results.extend(file_results)

                # Перемещаем обработанный файл в архив
                archive_dir = self.input_dir / "archive"
                archive_dir.mkdir(exist_ok=True)
                filepath.rename(archive_dir / filepath.name)
            except Exception as e:
                print(f"Ошибка обработки файла {filepath}: {e}")

        self.new_files.clear()
        return results

    def _parse_result_file(self, filepath: Path) -> list[dict]:
        """Парсит файл с результатами."""
        if self.file_format == "json":
            with open(filepath, "r", encoding="utf-8") as f:
                data = json.load(f)
                return data if isinstance(data, list) else [data]

        elif self.file_format == "csv":
            results = []
            with open(filepath, "r", encoding="utf-8") as f:
                reader = csv.DictReader(f)
                for row in reader:
                    results.append(row)
            return results

        elif self.file_format == "xml":
            tree = ET.parse(filepath)
            root = tree.getroot()
            results = []
            for result_elem in root.findall("result"):
                result = {}
                for child in result_elem:
                    result[child.tag] = child.text
                results.append(result)
            return results

        return []

    async def get_order_status(self, order_id: str) -> dict:
        """Проверяет наличие файла с результатами для заказа."""
        for filepath in self.input_dir.glob(f"*{order_id}*"):
            return {"status": "completed", "file_path": str(filepath)}
        return {"status": "ordered"}

    async def health_check(self) -> bool:
        """Проверяет доступность папок."""
        return self.input_dir.exists() and self.output_dir.exists()


class FileHandler(FileSystemEventHandler):
    """Обработчик событий файловой системы."""

    def __init__(self, new_files: list, file_format: str):
        self.new_files = new_files
        self.file_format = file_format

    def on_created(self, event):
        """Срабатывает при создании нового файла."""
        if not event.is_directory and event.src_path.endswith(f".{self.file_format}"):
            self.new_files.append(Path(event.src_path))