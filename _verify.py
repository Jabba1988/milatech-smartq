"""Bootability + static analysis probe. Runs in a throwaway venv."""
import os, subprocess, sys, tempfile, pathlib, importlib, traceback

BACKEND = pathlib.Path(r"D:\dev\milatech-smartq\backend")
VENV = pathlib.Path(tempfile.gettempdir()) / "mila-audit-venv"


def run(cmd, **kw):
    print("$ " + " ".join(str(c) for c in cmd), flush=True)
    p = subprocess.run(cmd, capture_output=True, text=True, **kw)
    out = (p.stdout or "") + (p.stderr or "")
    print(out.strip()[:8000], flush=True)
    print(f"[exit {p.returncode}]\n", flush=True)
    return p.returncode


if not VENV.exists():
    run([sys.executable, "-m", "venv", "--system-site-packages", str(VENV)])

py = VENV / "Scripts" / "python.exe"
run([str(py), "-m", "pip", "install", "-q", "--disable-pip-version-check",
     "pydantic-settings", "python-jose[cryptography]", "email-validator",
     "openpyxl", "rapidfuzz", "qrcode[pil]", "pyflakes"])

env = dict(os.environ)
env.update({
    "DATABASE_URL": "postgresql+asyncpg://mila:x@localhost:5432/x",
    "REDIS_URL": "redis://localhost:6379/0",
    "SECRET_KEY": "x" * 32,
    "PYTHONPATH": str(BACKEND),
})

print("=== pyflakes (undefined names / unused / redefinitions) ===", flush=True)
run([str(py), "-m", "pyflakes", "app"], cwd=str(BACKEND), env=env)

print("=== import chain ===", flush=True)
probe = BACKEND / "_probe_imports.py"
probe.write_text(
    "import importlib, traceback, sys\n"
    "\n"
    "targets = [\n"
    "    'app.models', 'app.schemas.user', 'app.services.queue_service',\n"
    "    'app.services.routing_service', 'app.api.v1', 'app.main',\n"
    "]\n"
    "for t in targets:\n"
    "    try:\n"
    "        importlib.import_module(t)\n"
    "        print('OK  ', t)\n"
    "    except Exception as e:\n"
    "        print('FAIL', t, '->', type(e).__name__, ':', str(e)[:400])\n"
    "try:\n"
    "    from app.main import app\n"
    "    print('ROUTES', len(app.routes))\n"
    "    for r in app.routes:\n"
    "        m = ','.join(sorted(getattr(r, 'methods', []) or []))\n"
    "        print(' ', m.ljust(12), r.path)\n"
    "except Exception as e:\n"
    "    print('APP FAIL', type(e).__name__, ':', str(e)[:400])\n",
    encoding="utf-8",
)
run([str(py), str(probe)], cwd=str(BACKEND), env=env)
