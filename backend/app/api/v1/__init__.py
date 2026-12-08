from fastapi import APIRouter
from app.api.v1 import (
    auth, users, enterprises, patients, employees,
    import_api, pmo, queue, kiosk, routing,
    medical_records, form_templates, research,
    conclusions, mock_ecp, bi, risk_assessment,
    board, registrar, doctor,
)

router = APIRouter()
router.include_router(auth.router, prefix="/auth", tags=["Авторизация"])
router.include_router(users.router, prefix="/users", tags=["Пользователи"])
router.include_router(enterprises.router, prefix="/enterprises", tags=["Предприятия"])
router.include_router(patients.router, prefix="/patients", tags=["Пациенты"])
router.include_router(employees.router, prefix="/employees", tags=["Работники"])
router.include_router(import_api.router, prefix="/import", tags=["Импорт"])
router.include_router(pmo.router, prefix="/pmo", tags=["ПМО"])
router.include_router(queue.router, prefix="/queue", tags=["Электронная очередь"])
router.include_router(kiosk.router, prefix="/kiosk", tags=["Киоск"])
router.include_router(routing.router, prefix="/routing", tags=["Маршрутизация"])
router.include_router(medical_records.router, prefix="/medical-records", tags=["Медицинская карта"])
router.include_router(form_templates.router, prefix="/form-templates", tags=["Шаблоны форм"])
router.include_router(research.router, prefix="/research", tags=["Исследования"])
router.include_router(conclusions.router, prefix="/conclusions", tags=["Заключения ПМО и ЕЦП"])
router.include_router(mock_ecp.router)
router.include_router(bi.router, prefix="/bi", tags=["BI-аналитика"])
router.include_router(risk_assessment.router, prefix="/risk", tags=["Оценка риска"])
router.include_router(board.router, prefix="/board", tags=["Табло вызова"])
router.include_router(registrar.router, prefix="/registrar", tags=["Рабочее место регистратора"])
router.include_router(doctor.router, prefix="/doctor", tags=["Рабочее место врача"])