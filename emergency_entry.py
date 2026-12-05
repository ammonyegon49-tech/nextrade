"""Maintenance-only ASGI entry point; the legacy application is not imported."""
import time
from fastapi import FastAPI
from emergency_lockdown import EmergencyLockdown

_health_app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)

@_health_app.get('/health')
async def health():
    return {'status': 'ok', 'service': 'nextrade', 'ts': int(time.time())}

app = EmergencyLockdown(_health_app)
