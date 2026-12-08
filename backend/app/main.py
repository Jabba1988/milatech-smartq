from contextlib import asynccontextmanager
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.core.config import settings
from app.api.v1 import router as api_v1_router
from app.db.seed import (
    seed_form_templates, seed_initial_admin, seed_demo_users, seed_pmo_demo_data,
    seed_service_points, seed_kiosk_device, seed_research_and_doctor_types, seed_risk_rules,
)
from app.api.ws import board as ws_board



@asynccontextmanager
async def lifespan(app: FastAPI):
    print(f"🚀 {settings.PROJECT_NAME} v{settings.VERSION} запускается...")
    # Сидирование при старте
    try:
        await seed_initial_admin()
        await seed_demo_users()
        await seed_pmo_demo_data()
        await seed_service_points()
        await seed_kiosk_device()
        await seed_research_and_doctor_types()
        await seed_form_templates()
        await seed_risk_rules()
    except Exception as e:
        print(f"⚠️ Ошибка сидирования: {e}")
    yield
    print("🛑 Завершение работы...")


app = FastAPI(
    title=settings.PROJECT_NAME,
    version=settings.VERSION,
    lifespan=lifespan,
    docs_url="/docs",
    redoc_url="/redoc",
    openapi_url="/openapi.json",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://localhost:3000"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(api_v1_router, prefix=settings.API_V1_PREFIX)
app.include_router(ws_board.router)


@app.get("/health")
async def health_check():
    return {"status": "ok", "version": settings.VERSION}


