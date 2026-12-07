"""Bounded, allow-list HTTP transport for SourceMonitor.

This module is the real network adapter; the monitor engine remains
transport-agnostic.  Every connection and every redirect is gated by:

* an explicit HTTP/HTTPS host and port allow-list;
* literal-address and DNS-answer checks for loopback/private/link-local/
  reserved/multicast space (unless a test-only private switch is explicitly set);
* a redirect cap with revalidation of each redirect target;
* response and decompressed-size ceilings;
* credential-free URL handling and redacted failure paths.
"""

from __future__ import annotations

import http.client
import ipaddress
import socket
import ssl
import zlib
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from urllib.parse import urljoin, urlsplit

from app.discovery.http_budget import HttpBudget
from app.discovery.providers import ProviderExecutionError
from app.discovery.source_monitor import ContentFetchRequest, FetchedContent

Resolver = Callable[[str, int], tuple[str, ...]]


class TransportError(ProviderExecutionError):
    """A bounded transport failure; messages are not used for user display."""


def _default_resolver(host: str, port: int) -> tuple[str, ...]:
    try:
        infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except OSError:
        return ()
    return tuple(sorted({str(info[4][0]) for info in infos}))


def _address_allowed(address: str, *, allow_private: bool) -> bool:
    try:
        value = ipaddress.ip_address(address)
    except ValueError:
        return False
    if allow_private:
        return not value.is_multicast and value != ipaddress.ip_address("0.0.0.0")
    return not (
        value.is_private
        or value.is_loopback
        or value.is_link_local
        or value.is_unspecified
        or value.is_multicast
        or value.is_reserved
    )


@dataclass(frozen=True, slots=True)
class HttpTransportConfig:
    allowed_hosts: frozenset[str]
    allowed_ports: frozenset[int] = frozenset({80, 443})
    max_redirects: int = 3
    connect_timeout: float = 5.0
    read_timeout: float = 15.0
    max_bytes: int = 2_000_000
    max_decompressed_bytes: int = 5_000_000
    allow_private_hosts: bool = False
    resolver: Resolver = _default_resolver


class _PinnedHTTPConnection(http.client.HTTPConnection):
    """HTTPConnection that only connects to an address validated by the transport."""

    def __init__(self, host: str, port: int, *, address: str, **kwargs: object) -> None:
        super().__init__(host, port, **kwargs)
        self._pinned_address = address
        # http.client.HTTPConnection.__init__ installs ``socket.create_connection``
        # as the instance hook; re-point it at the validated address.
        self._create_connection = self._create_pinned_connection

    def _create_pinned_connection(
        self,
        address: tuple[str, int],
        timeout: float | None,
        source_address: tuple[str, int] | None,
    ) -> socket.socket:
        return socket.create_connection(
            (self._pinned_address, address[1]), timeout, source_address
        )


class _PinnedHTTPSConnection(http.client.HTTPSConnection):
    def __init__(self, host: str, port: int, *, address: str, **kwargs: object) -> None:
        super().__init__(host, port, **kwargs)
        self._pinned_address = address
        self._create_connection = self._create_pinned_connection

    def _create_pinned_connection(
        self,
        address: tuple[str, int],
        timeout: float | None,
        source_address: tuple[str, int] | None,
    ) -> socket.socket:
        # HTTPSConnection.connect() calls this hook and then wraps the socket;
        # resolving ``self.host`` here would reopen the DNS-rebinding window.
        return socket.create_connection(
            (self._pinned_address, address[1]), timeout, source_address
        )


class HttpContentFetcher:
    """The concrete network ``ContentFetcher`` used by a worker."""

    def __init__(
        self,
        *,
        allowed_hosts: Iterable[str],
        allowed_ports: Iterable[int] = (80, 443),
        max_redirects: int = 3,
        connect_timeout: float = 5.0,
        read_timeout: float = 15.0,
        max_bytes: int = 2_000_000,
        max_decompressed_bytes: int = 5_000_000,
        allow_private_hosts: bool = False,
        budget: HttpBudget | None = None,
        require_https: bool = False,
        allowed_content_types: Iterable[str] | None = None,
        resolver: Resolver = _default_resolver,
    ) -> None:
        if max_redirects < 0:
            raise ValueError("max_redirects must not be negative")
        if max_bytes <= 0 or max_decompressed_bytes <= 0:
            raise ValueError("response limits must be positive")
        if allowed_content_types is not None and not allowed_content_types:
            raise ValueError("content type allow-list must not be empty")
        self.allowed_hosts = frozenset(
            str(host).casefold().rstrip(".") for host in allowed_hosts
        )
        self.allowed_ports = frozenset(allowed_ports)
        self.max_redirects = max_redirects
        self.connect_timeout = float(connect_timeout)
        self.read_timeout = float(read_timeout)
        self.max_bytes = int(max_bytes)
        self.max_decompressed_bytes = int(max_decompressed_bytes)
        self.allow_private_hosts = bool(allow_private_hosts)
        self.budget = budget
        self.require_https = bool(require_https)
        self.allowed_content_types = (
            frozenset(
                str(media_type).casefold().split(";", 1)[0].strip()
                for media_type in allowed_content_types
            )
            if allowed_content_types is not None
            else None
        )
        self.resolver = resolver

    def fetch(self, request: ContentFetchRequest) -> FetchedContent:
        url = request.url
        capacity = min(request.max_bytes, self.max_bytes)
        remaining_redirects = self.max_redirects
        remaining_requests = request.request_budget
        for _ in range(self.max_redirects + 1):
            if remaining_requests < 1:
                raise TransportError(
                    "HTTP request budget exhausted",
                    provider_id="http-transport",
                    error_code="transport.request_budget",
                    retryable=False,
                )
            remaining_requests -= 1
            scheme, host, port, path = self._validated_target(url)
            addresses = self._resolve(host, port)
            if not addresses:
                raise TransportError(
                    "resolver returned no address",
                    provider_id="http-transport",
                    error_code="transport.dns_unavailable",
                )
            address = addresses[0]
            if not _address_allowed(address, allow_private=self.allow_private_hosts):
                raise TransportError(
                    "resolved address is not public",
                    provider_id="http-transport",
                    error_code="transport.dns_unsafe",
                )
            # Reserve before opening the socket so an exhausted budget never issues a request.
            budget_acquired = False
            if self.budget is not None:
                budget_acquired = self.budget.reserve()
                if not budget_acquired:
                    raise TransportError(
                        "HTTP request budget exhausted",
                        provider_id="http-transport",
                        error_code="transport.request_budget",
                        retryable=False,
                    )
            try:
                connection = self._open(scheme, host, port, address)
                try:
                    connection.request("GET", path, headers=self._request_headers())
                    response = connection.getresponse()
                    status = response.status
                    headers = response.getheaders()
                    if status in (301, 302, 303, 307, 308):
                        location = response.getheader("Location")
                        response.close()
                        if not location:
                            raise TransportError(
                                "redirect has no location",
                                provider_id="http-transport",
                                error_code="transport.redirect_invalid",
                            )
                        if remaining_redirects == 0:
                            raise TransportError(
                                "redirect budget exhausted",
                                provider_id="http-transport",
                                error_code="transport.redirect_limit",
                            )
                        url = urljoin(url, location)
                        remaining_redirects -= 1
                        continue
                    if not 200 <= status < 300:
                        response.close()
                        raise TransportError(
                            "non-success HTTP status",
                            provider_id="http-transport",
                            error_code="transport.http_status",
                            retryable=status == 429 or status >= 500,
                            http_status=status,
                        )
                    media_type = self._content_type(headers)
                    if (
                        media_type is not None
                        and self.allowed_content_types is not None
                        and media_type not in self.allowed_content_types
                    ):
                        response.close()
                        raise TransportError(
                            "response content type is not permitted",
                            provider_id="http-transport",
                            error_code="transport.content_type",
                            retryable=False,
                        )
                    declared = self._content_length(headers)
                    if declared is not None and declared > capacity:
                        response.close()
                        raise TransportError(
                            "declared response too large",
                            provider_id="http-transport",
                            error_code="transport.response_size",
                        )
                    payload = response.read(capacity + 1)
                    response.close()
                    if len(payload) > capacity:
                        raise TransportError(
                            "response exceeds byte ceiling",
                            provider_id="http-transport",
                            error_code="transport.response_size",
                        )
                    decoded = self._decode_payload(headers, payload)
                    if len(decoded) > self.max_decompressed_bytes:
                        raise TransportError(
                            "decompressed response too large",
                            provider_id="http-transport",
                            error_code="transport.response_size",
                        )
                    content_type = self._content_type(headers)
                    if content_type is None:
                        content_type = "text/plain"
                    body = decoded.decode("utf-8", errors="replace")
                    return FetchedContent(
                        url=url,
                        final_url=url,
                        http_status=status,
                        content_type=content_type,
                        body=body,
                        content_length=len(decoded),
                    )
                finally:
                    connection.close()
            finally:
                if budget_acquired and self.budget is not None:
                    self.budget.release()
        raise TransportError(
            "redirect loop",
            provider_id="http-transport",
            error_code="transport.redirect_limit",
        )

    def _validated_target(self, url: str) -> tuple[str, str, int, str]:
        try:
            parts = urlsplit(url)
            port = parts.port
        except (TypeError, ValueError) as exc:
            raise TransportError(
                "invalid URL",
                provider_id="http-transport",
                error_code="transport.url_invalid",
            ) from exc
        scheme = parts.scheme.lower()
        if scheme not in ("http", "https"):
            raise TransportError(
                "unsupported scheme",
                provider_id="http-transport",
                error_code="transport.url_unsafe",
            )
        if self.require_https and scheme != "https":
            raise TransportError(
                "this transport requires HTTPS for every request",
                provider_id="http-transport",
                error_code="transport.url_unsafe",
            )
        host = (parts.hostname or "").casefold().rstrip(".")
        if not host or host not in self.allowed_hosts:
            raise TransportError(
                "host is not allow-listed",
                provider_id="http-transport",
                error_code="transport.host_not_allowed",
            )
        if parts.username is not None or parts.password is not None:
            raise TransportError(
                "credentials in URL are not allowed",
                provider_id="http-transport",
                error_code="transport.url_unsafe",
            )
        if port is None:
            port = 443 if scheme == "https" else 80
        if port not in self.allowed_ports:
            raise TransportError(
                "port is not allow-listed",
                provider_id="http-transport",
                error_code="transport.port_denied",
            )
        path = parts.path or "/"
        if parts.query:
            path = f"{path}?{parts.query}"
        return scheme, host, port, path

    def _resolve(self, host: str, port: int) -> tuple[str, ...]:
        try:
            addresses = self.resolver(host, port)
        except Exception as exc:
            raise TransportError(
                "resolver failed",
                provider_id="http-transport",
                error_code="transport.dns_unavailable",
            ) from exc
        return tuple(sorted({str(address) for address in addresses}))

    def _open(
        self, scheme: str, host: str, port: int, address: str
    ) -> http.client.HTTPConnection:
        if scheme == "https":
            return _PinnedHTTPSConnection(
                host,
                port,
                address=address,
                timeout=self.read_timeout,
                context=ssl.create_default_context(),
            )
        return _PinnedHTTPConnection(
            host, port, address=address, timeout=self.read_timeout
        )

    def _request_headers(self) -> dict[str, str]:
        return {
            "Accept": (
                "text/html,application/xhtml+xml,application/json,application/xml,"
                "application/rss+xml,application/atom+xml,text/plain,*/*;q=0.8"
            ),
            "Accept-Encoding": "gzip",
            "User-Agent": "4DDALLA-SourceMonitor/1.0",
        }

    def _headers_map(self, headers: list[tuple[str, str]]) -> dict[str, str]:
        return {name.casefold(): value for name, value in headers}

    def _header_value(self, headers: list[tuple[str, str]], name: str) -> str | None:
        return self._headers_map(headers).get(name)

    def _header(self, headers: list[tuple[str, str]], name: str) -> str | None:
        return self._header_value(headers, name)

    def _content_type(self, headers: list[tuple[str, str]]) -> str | None:
        raw = self._header_value(headers, "content-type")
        if raw is None:
            return None
        return raw.split(";", 1)[0].strip().casefold() or None

    @staticmethod
    def _content_length(headers: list[tuple[str, str]]) -> int | None:
        raw = {name.casefold(): value for name, value in headers}.get("content-length")
        if raw is None:
            return None
        try:
            value = int(raw)
        except ValueError:
            return None
        return value if value >= 0 else None

    def _decode_payload(self, headers: list[tuple[str, str]], payload: bytes) -> bytes:
        encoding = (
            (self._header_value(headers, "content-encoding") or "").strip().lower()
        )
        if encoding not in ("gzip", "x-gzip"):
            return payload
        try:
            decompressor = zlib.decompressobj(16 + zlib.MAX_WBITS)
            produced = decompressor.decompress(payload, self.max_decompressed_bytes + 1)
            if len(produced) > self.max_decompressed_bytes:
                raise TransportError(
                    "decompressed response too large",
                    provider_id="http-transport",
                    error_code="transport.response_size",
                )
            tail = decompressor.flush()
            if tail:
                produced += tail
                if len(produced) > self.max_decompressed_bytes:
                    raise TransportError(
                        "decompressed response too large",
                        provider_id="http-transport",
                        error_code="transport.response_size",
                    )
            if not decompressor.eof:
                raise TransportError(
                    "incomplete gzip response",
                    provider_id="http-transport",
                    error_code="transport.compression",
                )
            return produced
        except TransportError:
            raise
        except zlib.error as exc:
            raise TransportError(
                "invalid gzip payload",
                provider_id="http-transport",
                error_code="transport.compression",
            ) from exc
