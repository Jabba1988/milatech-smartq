"""
Сервис импорта работников из XLSX/CSV (п. 4 ТЗ).

Поддерживает настраиваемый маппинг колонок:
администратор указывает, какая колонка файла соответствует какому полю системы.
"""
import io
from dataclasses import dataclass, field
from datetime import datetime, date
from typing import Optional
import pandas as pd
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.patient import Patient
from app.models.employee import Employee
from app.models.enterprise import Enterprise
from app.services.duplicate_detector import detect_duplicates


# Поля, которые можно маппить из файла
MAPPABLE_FIELDS = [
    "last_name", "first_name", "middle_name", "birth_date",
    "gender", "snils", "oms_policy", "phone",
    "tab_number", "department", "position", "workshop", "work_site",
]

REQUIRED_FIELDS = ["last_name", "first_name", "birth_date"]


@dataclass
class ImportRowResult:
    row_number: int
    status: str  # "created" | "updated" | "duplicate" | "error"
    patient_id: Optional[int] = None
    employee_id: Optional[int] = None
    message: str = ""
    duplicates: list = field(default_factory=list)


@dataclass
class ImportReport:
    total_rows: int
    created: int = 0
    updated: int = 0
    duplicates: int = 0
    errors: int = 0
    rows: list[ImportRowResult] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "total_rows": self.total_rows,
            "created": self.created,
            "updated": self.updated,
            "duplicates": self.duplicates,
            "errors": self.errors,
            "rows": [
                {
                    "row_number": r.row_number,
                    "status": r.status,
                    "patient_id": r.patient_id,
                    "employee_id": r.employee_id,
                    "message": r.message,
                    "duplicates": r.duplicates,
                }
                for r in self.rows
            ],
        }


def parse_date(value) -> Optional[date]:
    """Парсит дату из разных форматов."""
    if value is None or (isinstance(value, float) and pd.isna(value)):
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if isinstance(value, str):
        for fmt in ("%Y-%m-%d", "%d.%m.%Y", "%d/%m/%Y", "%d-%m-%Y"):
            try:
                return datetime.strptime(value.strip(), fmt).date()
            except ValueError:
                continue
    return None


def normalize_gender(value) -> str:
    """Приводит пол к единому виду M/F."""
    if not value:
        return ""
    v = str(value).strip().lower()
    if v in ("м", "m", "male", "муж", "мужской", "1"):
        return "M"
    if v in ("ж", "f", "female", "жен", "женский", "2"):
        return "F"
    return ""


async def import_employees_from_file(
    db: AsyncSession,
    enterprise_id: int,
    file_content: bytes,
    filename: str,
    column_mapping: dict[str, str],  # {"A": "last_name", "B": "first_name", ...}
    on_duplicate: str = "skip",  # "skip" | "flag" | "update"
) -> ImportReport:
    """
    Импортирует работников из XLSX/CSV.

    Args:
        column_mapping: маппинг колонок. Ключ — имя/индекс колонки в файле,
                       значение — имя поля системы из MAPPABLE_FIELDS.
                       Пример: {"ФИО": "last_name", "СНИЛС": "snils"}
                       (для ФИО предполагается, что это одна колонка — парсим)
        on_duplicate: что делать при обнаружении дубля
    """
    report = ImportReport(total_rows=0)

    # Проверяем предприятие
    result = await db.execute(select(Enterprise).where(Enterprise.id == enterprise_id))
    enterprise = result.scalar_one_or_none()
    if not enterprise:
        raise ValueError(f"Предприятие {enterprise_id} не найдено")

    # Читаем файл
    try:
        if filename.lower().endswith(".csv"):
            df = pd.read_csv(io.BytesIO(file_content))
        else:
            df = pd.read_excel(io.BytesIO(file_content))
    except Exception as e:
        raise ValueError(f"Не удалось прочитать файл: {e}")

    if df.empty:
        raise ValueError("Файл пустой")

    # Применяем маппинг: переименовываем колонки
    rename_map = {}
    for file_col, system_field in column_mapping.items():
        if file_col in df.columns:
            rename_map[file_col] = system_field
    df = df.rename(columns=rename_map)

    # Проверяем обязательные поля
    missing_required = [f for f in REQUIRED_FIELDS if f not in df.columns]
    if missing_required:
        raise ValueError(f"В файле отсутствуют обязательные колонки: {missing_required}")

    report.total_rows = len(df)

    # Обрабатываем каждую строку
    for idx, row in df.iterrows():
        row_number = idx + 2  # +1 за 0-based, +1 за заголовок
        row_result = ImportRowResult(row_number=row_number, status="")

        try:
            # Извлекаем данные
            last_name = str(row.get("last_name", "")).strip()
            first_name = str(row.get("first_name", "")).strip()
            middle_name = str(row.get("middle_name", "")).strip() or None
            birth_date = parse_date(row.get("birth_date"))
            gender = normalize_gender(row.get("gender"))
            snils = str(row.get("snils", "")).strip() or None
            oms_policy = str(row.get("oms_policy", "")).strip() or None
            phone = str(row.get("phone", "")).strip() or None
            tab_number = str(row.get("tab_number", "")).strip() or None
            department = str(row.get("department", "")).strip() or None
            position = str(row.get("position", "")).strip() or None
            workshop = str(row.get("workshop", "")).strip() or None
            work_site = str(row.get("work_site", "")).strip() or None

            # Валидация
            if not last_name or not first_name:
                raise ValueError("Не указаны ФИО")
            if not birth_date:
                raise ValueError("Не указана или не распознана дата рождения")

            # Если ФИО в одной колонке — парсим
            if "full_name" in row.index and not last_name:
                parts = str(row["full_name"]).split()
                if len(parts) >= 1:
                    last_name = parts[0]
                if len(parts) >= 2:
                    first_name = parts[1]
                if len(parts) >= 3:
                    middle_name = " ".join(parts[2:])

            # Поиск пациента
            query = select(Patient)
            if snils:
                query = query.where(Patient.snils == snils)
            else:
                query = query.where(
                    (Patient.last_name == last_name)
                    & (Patient.first_name == first_name)
                    & (Patient.birth_date == birth_date)
                )
                if middle_name:
                    query = query.where(Patient.middle_name == middle_name)

            result = await db.execute(query)
            patient = result.scalar_one_or_none()

            if patient:
                # Найден — проверяем дубли
                all_patients_result = await db.execute(select(Patient))
                all_patients = all_patients_result.scalars().all()
                duplicates = detect_duplicates(
                    last_name, first_name, middle_name, birth_date, snils, phone, all_patients
                )
                # Исключаем самого пациента
                duplicates = [d for d in duplicates if d.patient_id != patient.id]

                if duplicates:
                    row_result.status = "duplicate"
                    row_result.patient_id = patient.id
                    row_result.duplicates = [
                        {"id": d.patient_id, "name": d.full_name, "score": d.score, "reason": d.reason}
                        for d in duplicates[:3]
                    ]
                    row_result.message = f"Найдены потенциальные дубли: {len(duplicates)}"
                    report.duplicates += 1

                    if on_duplicate == "skip":
                        report.rows.append(row_result)
                        continue
                    # on_duplicate == "flag" — продолжаем, но помечаем
                    # on_duplicate == "update" — обновим ниже
                else:
                    row_result.patient_id = patient.id
                    row_result.message = "Пациент найден, обновляем работника"

                # Обновляем пациента (если есть новые данные)
                updated = False
                if snils and not patient.snils:
                    patient.snils = snils
                    updated = True
                if phone and not patient.phone:
                    patient.phone = phone
                    updated = True
                if updated:
                    await db.flush()

            else:
                # Создаём нового пациента
                patient = Patient(
                    last_name=last_name,
                    first_name=first_name,
                    middle_name=middle_name,
                    birth_date=birth_date,
                    gender=gender,
                    snils=snils,
                    oms_policy=oms_policy,
                    phone=phone,
                    enterprise_id=enterprise_id,
                )
                db.add(patient)
                await db.flush()  # чтобы получить patient.id
                row_result.patient_id = patient.id
                row_result.message = "Создан новый пациент"

            # Проверяем, есть ли уже работник для этого предприятия
            emp_result = await db.execute(
                select(Employee).where(
                    Employee.patient_id == patient.id,
                    Employee.enterprise_id == enterprise_id,
                )
            )
            employee = emp_result.scalar_one_or_none()

            if employee:
                # Обновляем кадровые данные
                employee.tab_number = tab_number or employee.tab_number
                employee.department = department or employee.department
                employee.position = position or employee.position
                employee.workshop = workshop or employee.workshop
                employee.work_site = work_site or employee.work_site
                row_result.status = row_result.status or "updated"
                row_result.message += "; работник обновлён"
                report.updated += 1
            else:
                # Создаём работника
                employee = Employee(
                    patient_id=patient.id,
                    enterprise_id=enterprise_id,
                    tab_number=tab_number,
                    department=department,
                    position=position,
                    workshop=workshop,
                    work_site=work_site,
                )
                db.add(employee)
                await db.flush()
                row_result.status = row_result.status or "created"
                row_result.message += "; работник создан"
                report.created += 1

            row_result.employee_id = employee.id

        except Exception as e:
            row_result.status = "error"
            row_result.message = str(e)
            report.errors += 1

        report.rows.append(row_result)

    await db.commit()
    return report