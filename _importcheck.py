import importlib, os, sys, traceback

os.environ.setdefault("DATABASE_URL", "postgresql+asyncpg://mila:x@localhost:5432/x")
os.environ.setdefault("REDIS_URL", "redis://localhost:6379/0")
os.environ.setdefault("SECRET_KEY", "x" * 32)
sys.path.insert(0, os.path.abspath("backend"))

for mod in [
    "pydantic_settings", "asyncpg", "pandas", "rapidfuzz", "jose", "passlib",
    "networkx", "openpyxl", "email_validator", "qrcode", "httpx", "celery",
]:
    try:
        importlib.import_module(mod)
        print(f"ok   {mod}")
    except Exception as e:
        print(f"MISS {mod}: {type(e).__name__}: {e}")

print("\n== import steps ==")
for target in ["app.models", "app.schemas.user", "app.services.queue_service",
               "app.services.routing_service", "app.api.v1", "app.main"]:
    try:
        importlib.import_module(target)
        print(f"OK   {target}")
    except Exception as e:
        print(f"FAIL {target}: {type(e).__name__}: {e}")
        tb = traceback.format_exc().strip().splitlines()
        for line in tb[-8:]:
            print("     " + line)
