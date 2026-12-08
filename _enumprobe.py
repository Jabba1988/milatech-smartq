import os, sys, traceback
os.environ.update(
    DATABASE_URL="postgresql+asyncpg://mila:x@localhost:5432/x",
    REDIS_URL="redis://localhost:6379/0",
    SECRET_KEY="x" * 32,
)
sys.path.insert(0, os.path.abspath("backend"))

print("=== 1. каждый модуль моделей по отдельности ===")
import importlib
for m in ["app.models.base", "app.models.enterprise", "app.models.patient",
          "app.models.employee", "app.models.user", "app.models.reference",
          "app.models.queue", "app.models.device", "app.models.medical_record",
          "app.models.research_result", "app.models.conclusion",
          "app.models.risk_assessment"]:
    try:
        importlib.import_module(m)
        print("OK  ", m)
    except Exception as e:
        print("FAIL", m, "->", type(e).__name__, ":", str(e).splitlines()[0][:300])

print("\n=== 2. Enum: что реально пишется в БД (name vs value) ===")
from sqlalchemy import Enum as SAEnum
from sqlalchemy.dialects import postgresql
from app.models.queue import ServicePointType, TicketStatus

col_type = SAEnum(ServicePointType, name="service_point_type", native_enum=False)
d = postgresql.dialect()
print("compile(ServicePointType.LAB)          ->", col_type.dialect_impl(d).bind_processor(d)(ServicePointType.LAB))
try:
    print("compile(raw string 'registration')    ->", col_type.bind_processor(d)("registration"))
except Exception as e:
    print("compile(raw string 'registration')    -> FAIL", type(e).__name__, str(e)[:200])
try:
    print("compile(raw string 'REGISTRATION')    ->", col_type.bind_processor(d)("REGISTRATION"))
except Exception as e:
    print("compile(raw string 'REGISTRATION')    -> FAIL", type(e).__name__, str(e)[:200])

print("\n=== 3. падает ли фильтр по строке-value на компиляции запроса ===")
from sqlalchemy import select
from app.models.queue import ServicePoint
from sqlalchemy.dialects import postgresql as pg
for val in ["registration", "REGISTRATION", ServicePointType.REGISTRATION]:
    try:
        q = select(ServicePoint.id).where(ServicePoint.point_type == val)
        compiled = q.compile(dialect=pg.dialect(), compile_kwargs={"literal_binds": True})
        print(f"  {val!r:40} -> {str(compiled).split('WHERE')[1].strip()[:60]}")
    except Exception as e:
        print(f"  {val!r:40} -> FAIL {type(e).__name__}: {str(e).splitlines()[0][:160]}")

print("\n=== 4. зарезервированное имя metadata в QueueTicket ===")
from app.models.queue import QueueTicket
print("  has attr 'metadata' on class:", hasattr(QueueTicket, "metadata"),
      "| is Mapper attr:", "metadata" in QueueTicket.__mapper__.columns)
