"""
Сервис динамической маршрутизации для умной очереди (п. 7 ТЗ).

Алгоритм выбора следующего кабинета:
1. Определяет все доступные шаги (зависимости выполнены)
2. Для каждого доступного шага рассчитывает:
   - Загрузку точки обслуживания (количество человек в очереди)
   - Ожидаемое время ожидания
   - Приоритет шага
3. Выбирает оптимальный: минимум ожидания + максимальный приоритет
"""
from datetime import datetime, timezone
from typing import Optional
import networkx as nx
from sqlalchemy import select, func
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.pmo import PmoCase, PmoRouteStep, RouteStepStatus
from app.models.queue import ServicePoint, QueueTicket, TicketStatus
from app.models.reference import ResearchType, DoctorRole


async def get_available_steps(
    db: AsyncSession,
    case_id: int,
) -> list[PmoRouteStep]:
    """
    Возвращает список шагов, которые можно пройти прямо сейчас.
    
    Шаги доступны, если:
    - Они в статусе PENDING
    - Все их зависимости выполнены (или отсутствуют)
    """
    # Получаем все шаги маршрута
    result = await db.execute(
        select(PmoRouteStep).where(PmoRouteStep.case_id == case_id)
    )
    all_steps = result.scalars().all()

    # Сортируем по порядку
    all_steps.sort(key=lambda s: s.step_order)

    # Определяем выполненные шаги
    completed_roles = {
        step.specialist_role
        for step in all_steps
        if step.status == RouteStepStatus.COMPLETED
    }

    # Строим граф зависимостей
    G = nx.DiGraph()
    for step in all_steps:
        G.add_node(step.specialist_role)

    # Добавляем рёбра зависимостей
    for step in all_steps:
        if step.step_type == "research":
            # Ищем тип исследования
            result = await db.execute(
                select(ResearchType).where(ResearchType.code == step.specialist_role)
            )
            research = result.scalar_one_or_none()
            if research and research.dependencies:
                for dep in research.dependencies:
                    G.add_edge(dep, step.specialist_role)
        elif step.step_type == "doctor":
            # Ищем роль врача
            result = await db.execute(
                select(DoctorRole).where(DoctorRole.code == step.specialist_role)
            )
            doctor = result.scalar_one_or_none()
            if doctor and doctor.dependencies:
                for dep in doctor.dependencies:
                    G.add_edge(dep, step.specialist_role)

    # Находим доступные шаги (все зависимости выполнены)
    available = []
    for step in all_steps:
        if step.status != RouteStepStatus.PENDING:
            continue

        # Проверяем зависимости
        predecessors = list(G.predecessors(step.specialist_role))
        if all(pred in completed_roles for pred in predecessors):
            available.append(step)

    return available


async def calculate_queue_load(
    db: AsyncSession,
    service_point_role: str,
) -> dict:
    """
    Рассчитывает загрузку точки обслуживания.
    
    Возвращает:
    - waiting_count: количество человек в очереди
    - estimated_wait_minutes: ожидаемое время ожидания
    """
    # Находим точку обслуживания
    result = await db.execute(
        select(ServicePoint).where(
            ServicePoint.specialist_role == service_point_role,
            ServicePoint.is_active == True,
        )
    )
    point = result.scalar_one_or_none()

    if not point:
        return {
            "waiting_count": 0,
            "estimated_wait_minutes": 0,
            "service_point": None,
        }

    # Считаем количество ожидающих
    result = await db.execute(
        select(func.count(QueueTicket.id)).where(
            QueueTicket.service_point_id == point.id,
            QueueTicket.status == TicketStatus.WAITING,
        )
    )
    waiting_count = result.scalar() or 0

    # Ожидаемое время = количество * среднее время обслуживания
    estimated_wait = waiting_count * point.avg_service_time_minutes

    return {
        "waiting_count": waiting_count,
        "estimated_wait_minutes": estimated_wait,
        "service_point": point,
    }


async def recommend_next_step(
    db: AsyncSession,
    case_id: int,
) -> Optional[dict]:
    """
    Рекомендует следующий шаг маршрута для пациента.
    
    Алгоритм:
    1. Получает доступные шаги
    2. Для каждого рассчитывает загрузку точки
    3. Выбирает оптимальный: минимум ожидания + максимум приоритета
    
    Формула оценки: score = priority * 10 - estimated_wait_minutes
    (чем больше, тем лучше)
    """
    available_steps = await get_available_steps(db, case_id)

    if not available_steps:
        return None

    recommendations = []

    for step in available_steps:
        # Определяем роль точки обслуживания
        if step.step_type == "research":
            result = await db.execute(
                select(ResearchType).where(ResearchType.code == step.specialist_role)
            )
            research = result.scalar_one_or_none()
            service_point_role = research.service_point_role if research else step.specialist_role
        else:
            result = await db.execute(
                select(DoctorRole).where(DoctorRole.code == step.specialist_role)
            )
            doctor = result.scalar_one_or_none()
            service_point_role = doctor.service_point_role if doctor else step.specialist_role

        # Рассчитываем загрузку
        load = await calculate_queue_load(db, service_point_role)

        # Рассчитываем оценку
        # priority: меньше = важнее (1-100)
        # estimated_wait: меньше = лучше
        score = (100 - step.priority) * 10 - load["estimated_wait_minutes"]

        recommendations.append({
            "step": step,
            "service_point": load["service_point"],
            "waiting_count": load["waiting_count"],
            "estimated_wait_minutes": load["estimated_wait_minutes"],
            "priority": step.priority,
            "score": score,
        })

    # Сортируем по оценке (убывание)
    recommendations.sort(key=lambda r: r["score"], reverse=True)

    # Возвращаем лучший вариант
    best = recommendations[0]
    return {
        "step_id": best["step"].id,
        "step_type": best["step"].step_type,
        "specialist_role": best["step"].specialist_role,
        "cabinet": best["service_point"].cabinet_number if best["service_point"] else None,
        "floor": best["service_point"].floor if best["service_point"] else None,
        "waiting_count": best["waiting_count"],
        "estimated_wait_minutes": best["estimated_wait_minutes"],
        "priority": best["priority"],
    }


async def calculate_route_progress(
    db: AsyncSession,
    case_id: int,
) -> dict:
    """
    Рассчитывает прогресс маршрута с цветовой индикацией.
    
    Возвращает:
    - total_steps: всего шагов
    - completed_steps: пройдено
    - pending_steps: осталось
    - status_color: 🟢 / 🟡 / 🔴
    - estimated_completion_minutes: ожидаемое время завершения
    - issues: список проблем (если есть)
    """
    result = await db.execute(
        select(PmoRouteStep).where(PmoRouteStep.case_id == case_id)
    )
    steps = result.scalars().all()

    total = len(steps)
    completed = sum(1 for s in steps if s.status == RouteStepStatus.COMPLETED)
    pending = total - completed

    # Рассчитываем ожидаемое время завершения
    estimated_minutes = 0
    issues = []

    for step in steps:
        if step.status == RouteStepStatus.COMPLETED:
            continue

        # Определяем среднее время
        if step.step_type == "research":
            result = await db.execute(
                select(ResearchType).where(ResearchType.code == step.specialist_role)
            )
            research = result.scalar_one_or_none()
            avg_time = research.avg_duration_minutes if research else 15
        else:
            result = await db.execute(
                select(DoctorRole).where(DoctorRole.code == step.specialist_role)
            )
            doctor = result.scalar_one_or_none()
            avg_time = doctor.avg_duration_minutes if doctor else 10

        # Добавляем время ожидания
        load = await calculate_queue_load(db, step.specialist_role)
        estimated_minutes += load["estimated_wait_minutes"] + avg_time

        # Проверяем проблемы
        if load["waiting_count"] > 10:
            issues.append({
                "step": step.specialist_role,
                "issue": "Большая очередь",
                "waiting_count": load["waiting_count"],
            })

    # Определяем цветовой статус
    if pending == 0:
        status_color = "🟢"  # Завершён
    elif estimated_minutes > 60:
        status_color = "🔴"  # Проблемный (>1 часа осталось)
    elif estimated_minutes > 30:
        status_color = "🟡"  # Задержка (>30 мин)
    else:
        status_color = "🟢"  # Штатно

    return {
        "total_steps": total,
        "completed_steps": completed,
        "pending_steps": pending,
        "status_color": status_color,
        "estimated_completion_minutes": estimated_minutes,
        "issues": issues,
    }