"""Копирует backend в temp, минимально правит 4 блокера и импортирует приложение.

Цель: увидеть СЛЕДУЮЩИЙ слой ошибок, не изменяя файлы проекта.
"""
import os, re, shutil, subprocess, sys, tempfile, pathlib

SRC = pathlib.Path(r"D:\dev\milatech-smartq\backend")
DST = pathlib.Path(tempfile.gettempdir()) / "mila-probe" / "backend"


def copy_tree():
    if DST.exists():
        shutil.rmtree(DST)
    shutil.copytree(SRC, DST, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))


def patch(rel, subs, label):
    p = DST / rel
    text = p.read_text(encoding="utf-8")
    orig = text
    for old, new in subs:
        if old not in text:
            print(f"  !! патч не применился ({label}): не найдено {old[:60]!r}")
        text = text.replace(old, new)
    p.write_text(text, encoding="utf-8")
    print(f"  patched {rel} ({label}): {'изменён' if text != orig else 'БЕЗ ИЗМЕНЕНИЙ'}")


copy_tree()
print("=== ПАТЧИ (только в temp-копии) ===")

# 1. pmo.py: удалить ТОЛЬКО первые (устаревшие) копии двух классов, оставив PmoCase
import ast

p = DST / "app/models/pmo.py"
text = p.read_text(encoding="utf-8")
tree = ast.parse(text)
by_name = {}
for node in tree.body:
    if isinstance(node, ast.ClassDef):
        by_name.setdefault(node.name, []).append(node)
drop_ranges = []
for name, nodes in by_name.items():
    if len(nodes) > 1:
        first = nodes[0]
        drop_ranges.append((first.lineno, first.end_lineno, name))
lines = text.splitlines(keepends=True)
for start, end, name in sorted(drop_ranges, reverse=True):
    print(f"  удаляю первую копию {name}: строки {start}-{end}")
    del lines[start - 1:end]
p.write_text("".join(lines), encoding="utf-8")

# 2. queue_service.py: убрать self-import на уровне модуля
patch("app/services/queue_service.py", [(
    "from app.core.websocket_manager import manager\nfrom app.services.queue_service import get_queue_state\n",
    "from app.core.websocket_manager import manager\n",
)], "module self-import")

# 3. queue_service.py: убрать мёртвый первый start_service (undefined ticket)
p = DST / "app/services/queue_service.py"
text = p.read_text(encoding="utf-8")
dead = re.search(r"async def start_service\(.*?# 🔔 Уведомляем табло.*?return ticket\n\n\n", text, re.S)
if not dead:
    dead = re.search(r"async def start_service\(.*?return ticket\n\n\n", text, re.S)
if dead:
    text = text.replace(dead.group(0), "", 1)
    p.write_text(text, encoding="utf-8")
    print("  patched app/services/queue_service.py: удалён мёртвый первый start_service")
else:
    print("  !! не удалось вырезать мёртвый start_service")

# 4. auth.py: импорт get_current_user наверх
patch("app/api/v1/auth.py", [(
    "from app.schemas.auth import LoginRequest, TokenResponse",
    "from app.schemas.auth import LoginRequest, TokenResponse\nfrom app.core.dependencies import get_current_user",
)], "get_current_user import")
p = DST / "app/api/v1/auth.py"
p.write_text(p.read_text(encoding="utf-8").replace(
    "\n\n# Чтобы избежать циклического импорта\nfrom app.core.dependencies import get_current_user\n", "\n"),
    encoding="utf-8")

# 5. kiosk.py: get_kiosk_auth -> get_kiosk_device
patch("app/api/v1/kiosk.py", [("get_kiosk_auth", "get_kiosk_device")], "kiosk auth name")

# 6. models: зарезервированное имя metadata
for rel in ("app/models/queue.py", "app/models/research_result.py"):
    patch(rel, [('metadata: Mapped[Optional[dict]] = mapped_column(JSON)',
                 'extra_metadata: Mapped[Optional[dict]] = mapped_column("metadata", JSON)')],
          "reserved metadata attr")

# 7. doctor.py: несуществующие члены UserRole
patch("app/api/v1/doctor.py", [("UserRole.NEUROLOGIST", "UserRole.DOCTOR"),
                               ("UserRole.OPHTHALMOLOGIST", "UserRole.DOCTOR")],
      "invalid UserRole members")

# 8. patient.py: relationship("Enterprise") без ForeignKey -> маппер не конфигурируется
patch("app/models/patient.py", [
    ("from sqlalchemy import String, Date, Text, Boolean",
     "from sqlalchemy import String, Date, Text, Boolean, ForeignKey"),
    ('enterprise_id: Mapped[Optional[int]] = mapped_column(index=True)',
     'enterprise_id: Mapped[Optional[int]] = mapped_column(ForeignKey("enterprises.id"), index=True)'),
], "patient.enterprise FK")

env = dict(os.environ)
env.update(DATABASE_URL="postgresql+asyncpg://mila:x@localhost:5432/x",
           REDIS_URL="redis://localhost:6379/0", SECRET_KEY="x" * 32,
           PYTHONPATH=str(DST), PYTHONIOENCODING="utf-8")

probe = DST / "_probe.py"
probe.write_text('''
import importlib, traceback
for t in ["app.models", "app.api.v1", "app.main"]:
    try:
        importlib.import_module(t); print("OK  ", t)
    except Exception as e:
        print("FAIL", t, "->", type(e).__name__, ":", str(e).splitlines()[0][:300])
        tb = traceback.format_exc().strip().splitlines()
        print("\\n".join("     " + l for l in tb[-6:]))
try:
    from app.main import app
    print("\\n=== OpenAPI ===")
    spec = app.openapi()
    print("путей в схеме:", len(spec["paths"]))
    for path in sorted(spec["paths"]):
        methods = ",".join(sorted(m.upper() for m in spec["paths"][path]))
        print(f"  {methods:20} {path}")
except Exception as e:
    print("APP FAIL", type(e).__name__, ":", str(e)[:400])

''', encoding="utf-8")

print("\n=== ИМПОРТ ПАТЧЕННОЙ КОПИИ ===")
venv_py = pathlib.Path(tempfile.gettempdir()) / "mila-audit-venv" / "Scripts" / "python.exe"
r = subprocess.run([str(venv_py), str(probe)], cwd=str(DST), env=env,
                   capture_output=True, text=True, encoding="utf-8", errors="replace")
print(r.stdout[-14000:])
if r.stderr.strip():
    print("--- stderr (первые 3000) ---")
    print(r.stderr[:3000])
