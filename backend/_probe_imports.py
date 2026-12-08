import importlib, traceback, sys

targets = [
    'app.models', 'app.schemas.user', 'app.services.queue_service',
    'app.services.routing_service', 'app.api.v1', 'app.main',
]
for t in targets:
    try:
        importlib.import_module(t)
        print('OK  ', t)
    except Exception as e:
        print('FAIL', t, '->', type(e).__name__, ':', str(e)[:400])
try:
    from app.main import app
    print('ROUTES', len(app.routes))
    for r in app.routes:
        m = ','.join(sorted(getattr(r, 'methods', []) or []))
        print(' ', m.ljust(12), r.path)
except Exception as e:
    print('APP FAIL', type(e).__name__, ':', str(e)[:400])
