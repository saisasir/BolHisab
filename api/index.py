import os
import sys
from urllib.parse import parse_qsl, urlencode

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "backend"))

from app.main import app


class VercelPathRewriteMiddleware:
    """Restore original request path from Vercel rewrite query parameter."""

    def __init__(self, asgi_app):
        self.asgi_app = asgi_app

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http":
            raw_qs = scope.get("query_string", b"").decode("latin-1")
            params = parse_qsl(raw_qs, keep_blank_values=True)
            target_path = None
            remaining = []
            for k, v in params:
                if k == "__path" and target_path is None:
                    target_path = v
                else:
                    remaining.append((k, v))
            if target_path:
                scope["path"] = target_path
                scope["raw_path"] = target_path.encode("utf-8")
                scope["query_string"] = urlencode(remaining).encode("latin-1")
        await self.asgi_app(scope, receive, send)


app.add_middleware(VercelPathRewriteMiddleware)
