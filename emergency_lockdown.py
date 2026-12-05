"""ASGI containment boundary for the temporary maintenance-only deployment."""


MAINTENANCE_HTML = b"""<!doctype html>
<html lang=\"en\"><head><meta charset=\"utf-8\"><meta name=\"viewport\" content=\"width=device-width,initial-scale=1\">
<title>NexTrade - Maintenance</title><style>body{font:16px system-ui,sans-serif;max-width:42rem;margin:12vh auto;padding:0 1.25rem;color:#172033;background:#f5f7fb}main{background:white;border:1px solid #dbe2ee;border-radius:12px;padding:2rem}h1{font-size:1.6rem}p{line-height:1.6;color:#3d4b62}.tag{font-weight:700;color:#8a4b00}</style></head>
<body><main><p class=\"tag\">SERVICE PAUSED</p><h1>NexTrade is in maintenance mode</h1><p>Trading, deposits, withdrawals, accounts, identity checks, and customer data are unavailable while the service is secured. No actions can be submitted through this site.</p><p>This is a temporary containment measure, not a production-ready exchange. Please try again later.</p></main></body></html>"""


class EmergencyLockdown:
    """Fail closed before routing, static files, docs, or legacy middleware run.

    Only the byte-for-byte GET /health request (without a query string) is
    passed to FastAPI. The site root gets an inline, data-free maintenance page;
    every other HTTP request gets the same 503 page. This deliberately avoids
    path-prefix matching and never normalizes or decodes an incoming path.
    """

    def __init__(self, application):
        self.application = application

    async def __call__(self, scope, receive, send):
        scope_type = scope.get("type")
        if scope_type == "lifespan":
            await self.application(scope, receive, send)
            return
        if scope_type == "websocket":
            await send({"type": "websocket.close", "code": 4403, "reason": "Maintenance mode"})
            return
        if scope_type != "http":
            return

        raw_path = scope.get("raw_path", b"")
        path = scope.get("path", "")
        exact_health = (
            scope.get("method") == "GET"
            and path == "/health"
            and raw_path == b"/health"
            and scope.get("query_string", b"") == b""
        )
        if exact_health:
            await self.application(scope, receive, send)
            return

        body = MAINTENANCE_HTML
        headers = [
            (b"content-type", b"text/html; charset=utf-8"),
            (b"content-length", str(len(body)).encode("ascii")),
            (b"cache-control", b"no-store, max-age=0"),
            (b"pragma", b"no-cache"),
            (b"x-content-type-options", b"nosniff"),
            (b"x-frame-options", b"DENY"),
            (b"referrer-policy", b"no-referrer"),
            (b"content-security-policy", b"default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'"),
        ]
        await send({"type": "http.response.start", "status": 503, "headers": headers})
        await send({"type": "http.response.body", "body": body, "more_body": False})
