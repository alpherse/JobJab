"""Use the public origin for URL generation, redirects and CSRF validation."""
import os
import re
from ipaddress import ip_address, ip_network
from urllib.parse import urlsplit

from starlette.datastructures import MutableHeaders
from starlette.responses import PlainTextResponse
from starlette.types import ASGIApp, Receive, Scope, Send


def _valid_host(value: str) -> bool:
    # Accept a single hostname or IP with an optional port, never a URL or list.
    if not re.fullmatch(r"(?:[a-zA-Z0-9.-]+|\[[0-9a-fA-F:.]+\])(?::[0-9]{1,5})?", value):
        return False
    try:
        parsed = urlsplit("//" + value)
        return bool(parsed.hostname) and parsed.port != 0
    except ValueError:
        return False


class ForwardedOriginMiddleware:
    def __init__(self, app: ASGIApp):
        self.app = app
        cidrs = os.getenv("TRUSTED_PROXY_CIDRS", "127.0.0.1,::1,172.17.0.0/16")
        self.networks = [ip_network(item.strip()) for item in cidrs.split(",") if item.strip()]

    def _trusted(self, peer: str) -> bool:
        try:
            address = ip_address(peer)
        except ValueError:
            return False
        return any(address in network for network in self.networks)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        client = scope.get("client")
        if scope["type"] != "http" or not client or not self._trusted(client[0]):
            return await self.app(scope, receive, send)

        scope = scope.copy()
        headers = MutableHeaders(scope=scope)
        schemes = headers.getlist("x-forwarded-proto")
        hosts = headers.getlist("x-forwarded-host")
        if (
            len(schemes) > 1
            or (schemes and schemes[0] not in {"http", "https"})
            or len(hosts) > 1
            or (hosts and not _valid_host(hosts[0]))
        ):
            response = PlainTextResponse("Invalid forwarded origin", status_code=400)
            return await response(scope, receive, send)

        if schemes:
            scope["scheme"] = schemes[0]
        if hosts:
            headers["host"] = hosts[0]
        await self.app(scope, receive, send)
