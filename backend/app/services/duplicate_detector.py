"""
Алгоритм поиска дублей пациентов (п. 5 ТЗ).

Логика:
1. Точное совпадение СНИЛС → 100% дубль
2. Совпадение ФИО (fuzzy > 90%) + дата рождения → вероятный дубль
3. Совпадение телефона + ФИО → возможный дубль
"""
from dataclasses import dataclass
from typing import Optional
from rapidfuzz import fuzz


@dataclass
class DuplicateMatch:
    patient_id: int
    full_name: str
    score: float  # 0-100
    reason: str   # причина совпадения


def normalize_name(name: Optional[str]) -> str:
    """Приводит ФИО к единому виду для сравнения."""
    if not name:
        return ""
    return " ".join(name.strip().lower().split())


def normalize_snils(snils: Optional[str]) -> Optional[str]:
    """Убирает пробелы и дефисы из СНИЛС."""
    if not snils:
        return None
    return "".join(c for c in snils if c.isdigit())


def calculate_name_similarity(name1: str, name2: str) -> float:
    """
    Рассчитывает коэффициент похожести ФИО (0-100).
    Использует token_sort_ratio — не чувствителен к порядку слов.
    """
    n1 = normalize_name(name1)
    n2 = normalize_name(name2)
    if not n1 or not n2:
        return 0.0
    return float(fuzz.token_sort_ratio(n1, n2))


def detect_duplicates(
    last_name: str,
    first_name: str,
    middle_name: Optional[str],
    birth_date,
    snils: Optional[str],
    phone: Optional[str],
    existing_patients: list,
) -> list[DuplicateMatch]:
    """
    Ищет потенциальные дубли среди существующих пациентов.

    Args:
        existing_patients: список объектов Patient из БД

    Returns:
        список DuplicateMatch, отсортированный по score (убывание)
    """
    matches: list[DuplicateMatch] = []
    norm_snils = normalize_snils(snils)
    new_full_name = " ".join(filter(None, [last_name, first_name, middle_name]))

    for patient in existing_patients:
        # 1. Точное совпадение СНИЛС — 100% дубль
        if norm_snils and normalize_snils(patient.snils) == norm_snils:
            matches.append(DuplicateMatch(
                patient_id=patient.id,
                full_name=patient.full_name,
                score=100.0,
                reason="Совпадение СНИЛС",
            ))
            continue

        # 2. ФИО + дата рождения
        existing_full_name = patient.full_name
        name_score = calculate_name_similarity(new_full_name, existing_full_name)

        if name_score >= 90 and patient.birth_date == birth_date:
            matches.append(DuplicateMatch(
                patient_id=patient.id,
                full_name=existing_full_name,
                score=name_score,
                reason=f"Похожее ФИО ({name_score:.0f}%) + совпадение ДР",
            ))
            continue

        # 3. ФИО + телефон
        if name_score >= 85 and phone and patient.phone and phone == patient.phone:
            matches.append(DuplicateMatch(
                patient_id=patient.id,
                full_name=existing_full_name,
                score=name_score,
                reason=f"Похожее ФИО ({name_score:.0f}%) + совпадение телефона",
            ))

    # Сортируем по уверенности
    matches.sort(key=lambda m: m.score, reverse=True)
    return matches