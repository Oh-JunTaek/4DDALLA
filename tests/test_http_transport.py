"""Transport-level tests for the allow-listed HTTP fetcher.

Every test uses a loopback server owned by the test process. No external
website, DNS zone, or real collection endpoint is contacted.
"""

from __future__ import annotations

import gzip
import threading
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

import pytest

from app.discovery.http_budget import HttpBudget
from app.discovery.http_transport import HttpContentFetcher, TransportError
from app.discovery.source_monitor import ContentFetchRequest


class _Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *_args: Any) -> None:
        return

    def do_GET(self) -> None:
        if self.path == "/redirect":
            self.send_response(302)
            self.send_header("Location", "/ok")
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        if self.path == "/outside":
            self.send_response(302)
            self.send_header("Location", "http://example.invalid/outside")
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        if self.path == "/too-large":
            body = b"x" * 32
            self.send_response(200)
            self.send_header("Content-Type", "text/plain")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        if self.path == "/document":
            body = b"%PDF-1.4 synthetic document"
            self.send_response(200)
            self.send_header("Content-Type", "application/pdf")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        if self.path == "/gzip":
            body = gzip.compress(b"compressed synthetic body")
            self.send_response(200)
            self.send_header("Content-Type", "text/plain")
            self.send_header("Content-Encoding", "gzip")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        if self.path.startswith("/query?"):
            body = b"query preserved"
            self.send_response(200)
            self.send_header("Content-Type", "text/plain")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        body = b"<main><h1>Synthetic offer</h1></main>"
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


@pytest.fixture
def local_server() -> Iterator[tuple[str, int]]:
    server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        host, port = server.server_address[:2]
        yield str(host), int(port)
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def _fetcher(host: str, port: int, **kwargs: Any) -> HttpContentFetcher:
    return HttpContentFetcher(
        allowed_hosts={host},
        allowed_ports={port},
        allow_private_hosts=True,
        **kwargs,
    )


def test_fetches_html_with_content_type_and_body(local_server: tuple[str, int]) -> None:
    host, port = local_server
    content = _fetcher(host, port).fetch(
        ContentFetchRequest(url=f"http://{host}:{port}/ok", method="HTML")
    )
    assert content.http_status == 200
    assert content.content_type == "text/html"
    assert "Synthetic offer" in (content.body or "")
    assert content.content_length is not None


def test_query_string_is_forwarded(local_server: tuple[str, int]) -> None:
    host, port = local_server
    content = _fetcher(host, port).fetch(
        ContentFetchRequest(
            url=f"http://{host}:{port}/query?value=ok",
            method="HTML",
        )
    )
    assert content.body == "query preserved"


def test_redirect_is_followed_after_target_validation(
    local_server: tuple[str, int],
) -> None:
    host, port = local_server
    content = _fetcher(host, port).fetch(
        ContentFetchRequest(
            url=f"http://{host}:{port}/redirect",
            method="GET",
            request_budget=2,
        )
    )
    assert content.http_status == 200
    assert "Synthetic offer" in (content.body or "")


def test_connection_address_is_pinned_after_resolution(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import app.discovery.http_transport as transport

    calls: list[tuple[str, int]] = []

    class FakeSocket:
        def setsockopt(self, *_args: object) -> None:
            return None

    def fake_create_connection(
        address: tuple[str, int],
        timeout: float | None = None,
        source_address: tuple[str, int] | None = None,
    ) -> FakeSocket:
        calls.append((address[0], address[1]))
        return FakeSocket()

    monkeypatch.setattr(transport.socket, "create_connection", fake_create_connection)
    connection = transport._PinnedHTTPConnection(
        "example.test", 443, address="203.0.113.10", timeout=1.0
    )
    connection.connect()
    assert calls == [("203.0.113.10", 443)]


def test_redirect_to_disallowed_host_is_rejected(local_server: tuple[str, int]) -> None:
    host, port = local_server
    fetcher = HttpContentFetcher(
        allowed_hosts={host},
        allowed_ports={port},
        allow_private_hosts=True,
        resolver=lambda _host, _port: ("127.0.0.1",),
    )
    with pytest.raises(TransportError) as excinfo:
        fetcher.fetch(
            ContentFetchRequest(
                url=f"http://{host}:{port}/outside",
                method="GET",
                request_budget=2,
            )
        )
    assert excinfo.value.error_code == "transport.host_not_allowed"


def test_response_size_ceiling_is_enforced(local_server: tuple[str, int]) -> None:
    host, port = local_server
    with pytest.raises(TransportError) as excinfo:
        _fetcher(host, port).fetch(
            ContentFetchRequest(
                url=f"http://{host}:{port}/too-large",
                method="GET",
                max_bytes=8,
            )
        )
    assert excinfo.value.error_code == "transport.response_size"


def test_dns_rebinding_to_loopback_is_rejected_without_private_opt_in() -> None:
    fetcher = HttpContentFetcher(
        allowed_hosts={"example.test"},
        allowed_ports={80},
        resolver=lambda _host, _port: ("127.0.0.1",),
    )
    with pytest.raises(TransportError) as excinfo:
        fetcher.fetch(
            ContentFetchRequest(url="http://example.test/offer", method="GET")
        )
    assert excinfo.value.error_code == "transport.dns_unsafe"


def test_https_policy_rejects_non_https_reads(local_server: tuple[str, int]) -> None:
    host, port = local_server
    fetcher = _fetcher(host, port, require_https=True)
    with pytest.raises(TransportError) as excinfo:
        fetcher.fetch(
            ContentFetchRequest(
                url=f"http://{host}:{port}/redirect",
                method="GET",
                request_budget=2,
            )
        )
    assert excinfo.value.error_code == "transport.url_unsafe"


def test_allowed_content_types_are_enforced_before_read(local_server: tuple[str, int]) -> None:
    host, port = local_server
    fetcher = _fetcher(host, port, allowed_content_types=("text/html",))
    with pytest.raises(TransportError) as excinfo:
        fetcher.fetch(
            ContentFetchRequest(
                url=f"http://{host}:{port}/document",
                method="GET",
            )
        )
    assert excinfo.value.error_code == "transport.content_type"


def test_gzip_response_is_transparently_decoded(local_server: tuple[str, int]) -> None:
    host, port = local_server
    content = _fetcher(host, port).fetch(
        ContentFetchRequest(url=f"http://{host}:{port}/gzip", method="GET")
    )
    assert content.body == "compressed synthetic body"
    assert content.content_length == len("compressed synthetic body")


def test_transport_size_cap_applies_to_body_and_decompression(local_server: tuple[str, int]) -> None:
    host, port = local_server
    fetcher = _fetcher(host, port, max_decompressed_bytes=8)
    with pytest.raises(TransportError) as excinfo:
        fetcher.fetch(
            ContentFetchRequest(
                url=f"http://{host}:{port}/gzip",
                method="GET",
                max_bytes=1_000,
            )
        )
    assert excinfo.value.error_code == "transport.response_size"


def test_transport_max_bytes_cannot_be_widened_by_request(local_server: tuple[str, int]) -> None:
    host, port = local_server
    fetcher = _fetcher(host, port, max_bytes=8)
    with pytest.raises(TransportError) as excinfo:
        fetcher.fetch(
            ContentFetchRequest(
                url=f"http://{host}:{port}/ok",
                method="GET",
                max_bytes=1_000,
            )
        )
    assert excinfo.value.error_code == "transport.response_size"


def test_budget_counts_every_redirect_attempt(local_server: tuple[str, int]) -> None:
    host, port = local_server
    budget = HttpBudget(total_calls=2, max_calls_per_second=100.0)
    fetcher = HttpContentFetcher(
        allowed_hosts={host},
        allowed_ports={port},
        allow_private_hosts=True,
        max_redirects=3,
        budget=budget,
    )
    fetcher.fetch(
        ContentFetchRequest(
            url=f"http://{host}:{port}/redirect",
            method="HTML",
            request_budget=3,
        )
    )
    assert budget.used == 2
    with pytest.raises(TransportError) as excinfo:
        fetcher.fetch(
            ContentFetchRequest(
                url=f"http://{host}:{port}/ok",
                method="HTML",
                request_budget=3,
            )
        )
    assert excinfo.value.error_code == "transport.request_budget"
