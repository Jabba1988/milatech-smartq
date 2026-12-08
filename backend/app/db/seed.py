"""
Создание начальных данных при первом запуске системы.
Вызывается из main.py при старте приложения.
"""
import asyncio
from sqlalchemy import select

from app.core.security import hash_password
from app.db.session import AsyncSessionLocal
from app.models.user import User, UserRole


async def seed_initial_admin():
    """Создаёт системного администратора, если его нет."""
    async with AsyncSessionLocal() as session:
        result = await session.execute(
            select(User).where(User.role == UserRole.SYSTEM_ADMIN)
        )
        if result.scalar_one_or_none():
            print("✅ Системный администратор уже существует")
            return

        admin = User(
            login="admin",
            email="admin@milatech.local",
            display_name="Системный администратор",
            hashed_password=hash_password("admin123"),  # ⚠️ Сменить после первого входа!
            role=UserRole.SYSTEM_ADMIN,
            is_active=True,
        )
        session.add(admin)
        await session.commit()
        print("🔑 Создан системный администратор: login=admin, password=admin123")


async def seed_demo_users():
    """Создаёт демо-пользователей для тестирования всех ролей."""
    async with AsyncSessionLocal() as session:
        demo_users = [
            {
                "login": "registrar",
                "display_name": "Иванова Мария (регистратура)",
                "role": UserRole.REGISTRAR,
                "password": "registrar123",
            },
            {
                "login": "doctor",
                "display_name": "Петров А.В. (терапевт)",
                "role": UserRole.DOCTOR,
                "password": "doctor123",
                "employee_position": "Врач-терапевт",
                "employee_department": "Терапевтическое отделение",
            },
            {
                "login": "profpath",
                "display_name": "Сидорова Е.Н. (профпатолог)",
                "role": UserRole.OCCUPATIONAL_DOCTOR,
                "password": "profpath123",
                "employee_position": "Врач-профпатолог",
                "employee_department": "Центр медицины труда",
            },
            {
                "login": "lab",
                "display_name": "Козлов Д.С. (лаборант)",
                "role": UserRole.LAB_SPECIALIST,
                "password": "lab123",
            },
            {
                "login": "chief",
                "display_name": "Главный врач",
                "role": UserRole.CHIEF_DOCTOR,
                "password": "chief123",
            },
        ]

        for user_data in demo_users:
            result = await session.execute(
                select(User).where(User.login == user_data["login"])
            )
            if result.scalar_one_or_none():
                continue

            user = User(
                login=user_data["login"],
                display_name=user_data["display_name"],
                hashed_password=hash_password(user_data["password"]),
                role=user_data["role"],
                is_active=True,
                employee_position=user_data.get("employee_position"),
                employee_department=user_data.get("employee_department"),
            )
            session.add(user)

        await session.commit()
        print(f"✅ Создано {len(demo_users)} демо-пользователей")
        
async def seed_pmo_demo_data():
    """Создаёт демо-предприятие, программу ПМО и работников."""
    from app.models.enterprise import Enterprise
    from app.models.pmo import PmoProgram, PmoProgramRule
    from app.models.reference import Profession, HarmfulFactor

    async with AsyncSessionLocal() as session:
        # 1. Создаём вредные факторы (пример из Приказа 29н)
        factors_data = [
            ("1.1", "Шум"),
            ("1.2", "Вибрация"),
            ("2.1", "Пыль"),
            ("3.1", "Химические вещества"),
        ]
        for code, name in factors_data:
            existing = await session.execute(
                select(HarmfulFactor).where(HarmfulFactor.code == code)
            )
            if not existing.scalar_one_or_none():
                session.add(HarmfulFactor(code=code, name=name))

        # 2. Создаём профессии
        professions_data = [
            ("P001", "Электрогазосварщик"),
            ("P002", "Оператор станков с ЧПУ"),
            ("P003", "Инженер-конструктор"),
        ]
        for code, name in professions_data:
            existing = await session.execute(
                select(Profession).where(Profession.code == code)
            )
            if not existing.scalar_one_or_none():
                session.add(Profession(code=code, name=name))

        await session.commit()

        # 3. Создаём демо-предприятие
        result = await session.execute(select(Enterprise).where(Enterprise.inn == "7701234567"))
        enterprise = result.scalar_one_or_none()
        if not enterprise:
            enterprise = Enterprise(
                name='ООО "Демо Предприятие"',
                short_name="Демо",
                inn="7701234567",
                kpp="770101001",
                legal_address="г. Москва, ул. Примерная, д. 1",
                employees_count=100,
            )
            session.add(enterprise)
            await session.commit()
            await session.refresh(enterprise)

        # 4. Создаём программу ПМО на 2026 год
        result = await session.execute(
            select(PmoProgram).where(
                PmoProgram.enterprise_id == enterprise.id,
                PmoProgram.year == 2026,
            )
        )
        program = result.scalar_one_or_none()
        if not program:
            program = PmoProgram(
                enterprise_id=enterprise.id,
                name="ПМО 2026 — основное производство",
                year=2026,
                is_active=True,
            )
            session.add(program)
            await session.commit()
            await session.refresh(program)

            # 5. Добавляем правило для электрогазосварщика
            prof_result = await session.execute(
                select(Profession).where(Profession.code == "P001")
            )
            profession = prof_result.scalar_one_or_none()
            if profession:
                rule = PmoProgramRule(
                    program_id=program.id,
                    profession_id=profession.id,
                    doctors_required=["doctor", "neurologist", "ophthalmologist",
                                      "otolaryngologist", "occupational_doctor"],
                    researches_required=["blood_general", "blood_biochemistry",
                                         "urine_general", "ekg", "spirometry"],
                )
                session.add(rule)
                await session.commit()

        print("✅ Демо-данные ПМО созданы")

async def seed_service_points():
    """Создаёт демо-точки обслуживания."""
    from app.models.queue import ServicePoint, ServicePointType

    async with AsyncSessionLocal() as session:
        points_data = [
            {"name": "Регистратура", "cabinet_number": "101", "point_type": ServicePointType.REGISTRATION, "specialist_role": "registration", "floor": "1"},
            {"name": "Терапевт", "cabinet_number": "201", "point_type": ServicePointType.DOCTOR_CABINET, "specialist_role": "doctor", "floor": "2"},
            {"name": "Невролог", "cabinet_number": "202", "point_type": ServicePointType.DOCTOR_CABINET, "specialist_role": "neurologist", "floor": "2"},
            {"name": "Офтальмолог", "cabinet_number": "203", "point_type": ServicePointType.DOCTOR_CABINET, "specialist_role": "ophthalmologist", "floor": "2"},
            {"name": "ЛОР", "cabinet_number": "204", "point_type": ServicePointType.DOCTOR_CABINET, "specialist_role": "otolaryngologist", "floor": "2"},
            {"name": "Профпатолог", "cabinet_number": "205", "point_type": ServicePointType.DOCTOR_CABINET, "specialist_role": "occupational_doctor", "floor": "2"},
            {"name": "Забор крови", "cabinet_number": "105", "point_type": ServicePointType.LAB, "specialist_role": "blood_general", "floor": "1"},
            {"name": "ЭКГ", "cabinet_number": "110", "point_type": ServicePointType.FD, "specialist_role": "ekg", "floor": "1"},
            {"name": "Спирометрия", "cabinet_number": "111", "point_type": ServicePointType.FD, "specialist_role": "spirometry", "floor": "1"},
        ]

        for data in points_data:
            existing = await session.execute(
                select(ServicePoint).where(ServicePoint.name == data["name"])
            )
            if not existing.scalar_one_or_none():
                session.add(ServicePoint(**data))

        await session.commit()
        print(f"✅ Создано {len(points_data)} точек обслуживания")


async def seed_kiosk_device():
    """Создаёт демо-киоск."""
    from app.models.device import KioskDevice

    async with AsyncSessionLocal() as session:
        existing = await session.execute(select(KioskDevice).limit(1))
        if existing.scalar_one_or_none():
            return

        kiosk = KioskDevice(
            name="Киоск в холле (главный вход)",
            location="Холл, 1 этаж, главный вход",
            api_key=KioskDevice.generate_api_key(),
            is_active=True,
        )
        session.add(kiosk)
        await session.commit()
        await session.refresh(kiosk)
        print(f"🖥 Создан киоск. API-ключ: {kiosk.api_key}")

async def seed_research_and_doctor_types():
    """Создаёт справочники типов исследований и ролей врачей."""
    from app.models.reference import ResearchType, DoctorRole

    async with AsyncSessionLocal() as session:
        # Типы исследований
        research_data = [
            {
                "code": "blood_general",
                "name": "Общий анализ крови",
                "category": "lab",
                "order_priority": 1,
                "avg_duration_minutes": 5,
                "requires_fasting": True,
                "dependencies": [],
                "service_point_role": "blood_general",
            },
            {
                "code": "blood_biochemistry",
                "name": "Биохимия крови",
                "category": "lab",
                "order_priority": 1,
                "avg_duration_minutes": 5,
                "requires_fasting": True,
                "dependencies": [],
                "service_point_role": "blood_biochemistry",
            },
            {
                "code": "urine_general",
                "name": "Общий анализ мочи",
                "category": "lab",
                "order_priority": 2,
                "avg_duration_minutes": 5,
                "requires_fasting": False,
                "dependencies": [],
                "service_point_role": "urine_general",
            },
            {
                "code": "ekg",
                "name": "ЭКГ",
                "category": "fd",
                "order_priority": 50,
                "avg_duration_minutes": 10,
                "requires_fasting": False,
                "dependencies": ["blood_general", "blood_biochemistry"],
                "service_point_role": "ekg",
            },
            {
                "code": "spirometry",
                "name": "Спирометрия",
                "category": "fd",
                "order_priority": 60,
                "avg_duration_minutes": 15,
                "requires_fasting": False,
                "dependencies": [],
                "service_point_role": "spirometry",
            },
            {
                "code": "audiometry",
                "name": "Аудиометрия",
                "category": "fd",
                "order_priority": 70,
                "avg_duration_minutes": 20,
                "requires_fasting": False,
                "dependencies": [],
                "service_point_role": "audiometry",
            },
        ]

        for data in research_data:
            existing = await session.execute(
                select(ResearchType).where(ResearchType.code == data["code"])
            )
            if not existing.scalar_one_or_none():
                session.add(ResearchType(**data))

        # Роли врачей
        doctor_data = [
            {
                "code": "doctor",
                "name": "Терапевт",
                "order_priority": 10,
                "avg_duration_minutes": 15,
                "dependencies": ["blood_general", "blood_biochemistry", "urine_general", "ekg"],
                "service_point_role": "doctor",
            },
            {
                "code": "neurologist",
                "name": "Невролог",
                "order_priority": 20,
                "avg_duration_minutes": 10,
                "dependencies": [],
                "service_point_role": "neurologist",
            },
            {
                "code": "ophthalmologist",
                "name": "Офтальмолог",
                "order_priority": 30,
                "avg_duration_minutes": 10,
                "dependencies": [],
                "service_point_role": "ophthalmologist",
            },
            {
                "code": "otolaryngologist",
                "name": "Оториноларинголог",
                "order_priority": 40,
                "avg_duration_minutes": 10,
                "dependencies": [],
                "service_point_role": "otolaryngologist",
            },
            {
                "code": "occupational_doctor",
                "name": "Профпатолог",
                "order_priority": 100,
                "avg_duration_minutes": 20,
                "dependencies": ["doctor", "neurologist", "ophthalmologist", "otolaryngologist", "ekg", "spirometry"],
                "service_point_role": "occupational_doctor",
            },
        ]

        for data in doctor_data:
            existing = await session.execute(
                select(DoctorRole).where(DoctorRole.code == data["code"])
            )
            if not existing.scalar_one_or_none():
                session.add(DoctorRole(**data))

        await session.commit()
        print(f"✅ Создано {len(research_data)} типов исследований и {len(doctor_data)} ролей врачей")

async def seed_form_templates():
    """Создаёт демо-шаблоны форм для разных специалистов."""
    from app.models.medical_record import FormTemplate

    async with AsyncSessionLocal() as session:
        templates_data = [
            {
                "name": "Осмотр терапевта (ПМО)",
                "description": "Стандартный шаблон для терапевта при профосмотре",
                "doctor_role": "doctor",
                "fields_schema": [
                    {
                        "id": "complaints",
                        "type": "textarea",
                        "label": "Жалобы",
                        "required": True,
                        "placeholder": "Опишите жалобы пациента или 'Жалоб нет'",
                    },
                    {
                        "id": "anamnesis",
                        "type": "textarea",
                        "label": "Анамнез заболевания",
                        "required": False,
                        "placeholder": "Перенесённые заболевания, операции, аллергии",
                    },
                    {
                        "id": "vital_signs",
                        "type": "group",
                        "label": "Жизненные показатели",
                        "fields": [
                            {"id": "height_cm", "type": "number", "label": "Рост", "unit": "см"},
                            {"id": "weight_kg", "type": "number", "label": "Масса тела", "unit": "кг"},
                            {"id": "waist_cm", "type": "number", "label": "Окружность талии", "unit": "см"},
                            {"id": "systolic_bp", "type": "number", "label": "АД систолическое", "unit": "мм рт.ст."},
                            {"id": "diastolic_bp", "type": "number", "label": "АД диастолическое", "unit": "мм рт.ст."},
                            {"id": "heart_rate", "type": "number", "label": "ЧСС", "unit": "уд/мин"},
                            {"id": "spo2", "type": "number", "label": "SpO2", "unit": "%"},
                        ],
                    },
                    {
                        "id": "physical_exam",
                        "type": "textarea",
                        "label": "Физикальный осмотр",
                        "required": False,
                        "placeholder": "Кожа, лимфоузлы, органы дыхания, сердечно-сосудистая система, ЖКТ",
                    },
                    {
                        "id": "diagnosis",
                        "type": "textarea",
                        "label": "Диагноз",
                        "required": True,
                        "placeholder": "Код по МКБ-10 и название заболевания",
                    },
                    {
                        "id": "recommendations",
                        "type": "textarea",
                        "label": "Рекомендации",
                        "required": False,
                        "placeholder": "Дополнительные обследования, консультации, лечение",
                    },
                    {
                        "id": "fitness_conclusion",
                        "type": "select",
                        "label": "Заключение о годности",
                        "required": True,
                        "options": [
                            "Годен",
                            "Годен с ограничениями",
                            "Временно не годен",
                            "Не годен",
                        ],
                    },
                ],
            },
            {
                "name": "Осмотр невролога",
                "description": "Шаблон для невролога при профосмотре",
                "doctor_role": "neurologist",
                "fields_schema": [
                    {
                        "id": "complaints",
                        "type": "textarea",
                        "label": "Жалобы",
                        "required": True,
                    },
                    {
                        "id": "neurological_status",
                        "type": "textarea",
                        "label": "Неврологический статус",
                        "required": True,
                        "placeholder": "Черепные нервы, рефлексы, координация, чувствительность",
                    },
                    {
                        "id": "diagnosis",
                        "type": "textarea",
                        "label": "Диагноз",
                        "required": True,
                    },
                    {
                        "id": "fitness_conclusion",
                        "type": "select",
                        "label": "Заключение о годности",
                        "required": True,
                        "options": [
                            "Годен",
                            "Годен с ограничениями",
                            "Временно не годен",
                            "Не годен",
                        ],
                    },
                ],
            },
            {
                "name": "Осмотр офтальмолога",
                "description": "Шаблон для офтальмолога при профосмотре",
                "doctor_role": "ophthalmologist",
                "fields_schema": [
                    {
                        "id": "complaints",
                        "type": "textarea",
                        "label": "Жалобы",
                        "required": True,
                    },
                    {
                        "id": "visual_acuity_right",
                        "type": "number",
                        "label": "Острота зрения (правый глаз)",
                        "required": True,
                    },
                    {
                        "id": "visual_acuity_left",
                        "type": "number",
                        "label": "Острота зрения (левый глаз)",
                        "required": True,
                    },
                    {
                        "id": "intraocular_pressure",
                        "type": "textarea",
                        "label": "Внутриглазное давление",
                        "required": False,
                    },
                    {
                        "id": "diagnosis",
                        "type": "textarea",
                        "label": "Диагноз",
                        "required": True,
                    },
                    {
                        "id": "fitness_conclusion",
                        "type": "select",
                        "label": "Заключение о годности",
                        "required": True,
                        "options": [
                            "Годен",
                            "Годен с ограничениями",
                            "Временно не годен",
                            "Не годен",
                        ],
                    },
                ],
            },
        ]

        for data in templates_data:
            existing = await session.execute(
                select(FormTemplate).where(
                    FormTemplate.name == data["name"],
                    FormTemplate.doctor_role == data["doctor_role"],
                )
            )
            if not existing.scalar_one_or_none():
                session.add(FormTemplate(**data))

        await session.commit()
        print(f"✅ Создано {len(templates_data)} шаблонов форм")

async def seed_risk_rules():
    """Создаёт демо-набор правил стратификации риска."""
    from app.models.risk_assessment import RiskRuleSet, RiskRule, RiskCategory

    async with AsyncSessionLocal() as session:
        # Проверяем, есть ли уже активный набор
        result = await session.execute(
            select(RiskRuleSet).where(RiskRuleSet.is_active == True)
        )
        if result.scalar_one_or_none():
            return

        # Создаём набор правил v1.0
        rule_set = RiskRuleSet(
            name="Стратификация сердечно-сосудистого риска",
            version="1.0",
            description="Базовые правила для оценки риска ССЗ",
            is_active=True,
        )
        session.add(rule_set)
        await session.commit()
        await session.refresh(rule_set)

        # Добавляем правила
        rules_data = [
            {
                "name": "Артериальная гипертензия 2 степени",
                "description": "АД >= 160/100",
                "risk_category": RiskCategory.HIGH,
                "weight": 10,
                "condition": {
                    "logic": "AND",
                    "conditions": [
                        {"field": "vital_signs.systolic_bp", "operator": ">=", "value": 160},
                        {"field": "vital_signs.diastolic_bp", "operator": ">=", "value": 100},
                    ],
                },
            },
            {
                "name": "Артериальная гипертензия 1 степени",
                "description": "АД >= 140/90",
                "risk_category": RiskCategory.MEDIUM,
                "weight": 5,
                "condition": {
                    "logic": "AND",
                    "conditions": [
                        {"field": "vital_signs.systolic_bp", "operator": ">=", "value": 140},
                        {"field": "vital_signs.diastolic_bp", "operator": ">=", "value": 90},
                    ],
                },
            },
            {
                "name": "Ожирение",
                "description": "ИМТ >= 30",
                "risk_category": RiskCategory.MEDIUM,
                "weight": 3,
                "condition": {
                    "field": "vital_signs.bmi",
                    "operator": ">=",
                    "value": 30,
                },
            },
            {
                "name": "Избыточный вес",
                "description": "ИМТ 25-29.9",
                "risk_category": RiskCategory.LOW,
                "weight": 1,
                "condition": {
                    "field": "vital_signs.bmi",
                    "operator": "in_range",
                    "value": {"min": 25, "max": 29.9},
                },
            },
            {
                "name": "Гипергликемия",
                "description": "Глюкоза > 6.1 ммоль/л",
                "risk_category": RiskCategory.HIGH,
                "weight": 8,
                "condition": {
                    "field": "lab_results.glucose.value",
                    "operator": ">",
                    "value": 6.1,
                },
            },
            {
                "name": "Дислипидемия",
                "description": "Холестерин > 5.2 ммоль/л",
                "risk_category": RiskCategory.MEDIUM,
                "weight": 4,
                "condition": {
                    "field": "lab_results.cholesterol.value",
                    "operator": ">",
                    "value": 5.2,
                },
            },
        ]

        for rule_data in rules_data:
            rule = RiskRule(
                rule_set_id=rule_set.id,
                name=rule_data["name"],
                description=rule_data["description"],
                risk_category=rule_data["risk_category"],
                weight=rule_data["weight"],
                condition=rule_data["condition"],
            )
            session.add(rule)

        await session.commit()
        print(f"✅ Создан набор правил стратификации риска v1.0 ({len(rules_data)} правил)")