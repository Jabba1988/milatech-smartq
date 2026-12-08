"""Проверка двух гипотез на изолированных моделях (без импорта app.models)."""
from datetime import datetime, timezone
from enum import Enum as PyEnum
from typing import Optional

from sqlalchemy import JSON, DateTime, Integer, String, select
from sqlalchemy import Enum as SAEnum
from sqlalchemy.dialects import postgresql
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

print("=== A. атрибут с именем 'metadata' в декларативной модели ===")


class B(DeclarativeBase):
    pass


try:
    class WithMetadata(B):
        __tablename__ = "with_metadata"
        id: Mapped[int] = mapped_column(primary_key=True)
        metadata: Mapped[Optional[dict]] = mapped_column(JSON)

    print("  результат: НЕ упало (SQLAlchemy разрешил)")
    print("  колонки:", list(WithMetadata.__mapper__.columns.keys()))
except Exception as e:
    print("  результат: FAIL", type(e).__name__, ":", str(e).splitlines()[0][:300])


print("\n=== B. Enum в БД: имя или значение ===")


class ServicePointType(str, PyEnum):
    REGISTRATION = "registration"
    LAB = "lab"


class C(DeclarativeBase):
    pass


class Point(C):
    __tablename__ = "points"
    id: Mapped[int] = mapped_column(primary_key=True)
    point_type: Mapped[ServicePointType] = mapped_column(
        SAEnum(ServicePointType, name="service_point_type", native_enum=False),
        nullable=False,
    )


d = postgresql.dialect()
col = Point.__table__.c.point_type
bp = col.type.bind_processor(d)

print("  что пишется для ServicePointType.LAB ->", repr(bp(ServicePointType.LAB)))
for raw in ["registration", "REGISTRATION", ServicePointType.REGISTRATION]:
    try:
        q = select(Point.id).where(Point.point_type == raw)
        sql = str(q.compile(dialect=d, compile_kwargs={"literal_binds": True})).split("WHERE")[1].strip()
        print(f"  фильтр {raw!r:32} -> OK  {sql}")
    except Exception as e:
        print(f"  фильтр {raw!r:32} -> FAIL {type(e).__name__}: {str(e).splitlines()[0][:180]}")

print("\n=== C. сравнение aware/naive datetime в async-сессии (логика, не БД) ===")
naive = datetime.now()
aware = datetime.now(timezone.utc)
try:
    print("  naive - aware ->", naive - aware)
except TypeError as e:
    print("  naive - aware -> TypeError:", e)
