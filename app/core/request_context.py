"""Request-scoped metadata used by application services."""

from contextvars import ContextVar


request_ip_address: ContextVar[str | None] = ContextVar(
    "request_ip_address",
    default=None,
)


class RequestContextMiddleware:
    """Expose the direct client address to service code for each HTTP request."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        client = scope.get("client")
        address = client[0] if client else None
        token = request_ip_address.set(address)
        try:
            await self.app(scope, receive, send)
        finally:
            request_ip_address.reset(token)
