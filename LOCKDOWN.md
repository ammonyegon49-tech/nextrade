# Emergency maintenance containment

This draft changes the Dockerfile default from `main:app` to `emergency_entry:app`. The standalone emergency entry point never imports the legacy app. It serves only exact GET /health and returns an inline maintenance page for all other HTTP routes; WebSockets are closed. This is temporary containment, not a repair of the legacy security issues.

**Critical deployment check:** this protection applies ONLY when the deployed service starts `emergency_entry:app`. Render's start-command override or a non-Docker deployment may still run `main:app` and remain exposed. Confirm the actual Render configuration and process before merging or deploying; do not assume this change overrides a configured custom start command. If an override exists, update it to `uvicorn emergency_entry:app --host 0.0.0.0 --port $PORT` as part of the approved deployment. Do not deploy other legacy entry points. Verify that the home page shows maintenance, GET /health is 200, and an empty POST /api/kyc is rejected, with no real financial or identity data sent.

Backup existing production data and identity files before deployment. This containment entry point does not import or migrate the application database, or delete any data. Health checks only show the web process is up, not database readiness. Payment callbacks and all other application routes are blocked during maintenance. Legacy code, identity documents and credentials must still be separately secured; real exchange functionality must not be re-enabled before an independent review.

Tests: `python -m pytest -q tests/test_emergency_lockdown.py` (requires project dependencies, pytest, httpx).
