"""Regression tests for HTTP 416/200/206 resume handling in setup_env._FIXTURE_DOWNLOAD_SCRIPT."""

from __future__ import annotations

import importlib.util
import subprocess
import sys
import threading
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Callable, Iterator

SETUP_ENV_PATH = Path(__file__).resolve().parents[1] / "scripts" / "setup_env.py"


def _load_download_template() -> str:
    spec = importlib.util.spec_from_file_location("claweval_setup_env_under_test", SETUP_ENV_PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module._FIXTURE_DOWNLOAD_SCRIPT


@contextmanager
def _serve(handler_fn: Callable[[BaseHTTPRequestHandler], None]) -> Iterator[str]:
    class _Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:  # noqa: N802
            handler_fn(self)

        def log_message(self, format: str, *args: object) -> None:  # noqa: A002
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        host, port = server.server_address
        yield f"http://{host}:{port}/fixtures.tar.gz"
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def _run_download(url: str, archive: Path) -> subprocess.CompletedProcess[str]:
    script = _load_download_template().format(
        url=url,
        archive=str(archive),
        hf_dataset="example/fixtures",
    )
    return subprocess.run(
        [sys.executable, "-c", script],
        capture_output=True,
        text=True,
        check=False,
    )


def test_http_416_matching_complete_length_does_not_append_error_body(tmp_path: Path) -> None:
    payload = b"0123456789"
    archive = tmp_path / "fixtures.tar.gz"
    part = tmp_path / "fixtures.tar.gz.part"
    part.write_bytes(payload)

    def handle(req: BaseHTTPRequestHandler) -> None:
        assert req.headers.get("Range") == f"bytes={len(payload)}-"
        body = b"<html>416 Range Not Satisfiable</html>"
        req.send_response(416)
        req.send_header("Content-Range", f"bytes */{len(payload)}")
        req.send_header("Content-Length", str(len(body)))
        req.end_headers()
        req.wfile.write(body)

    with _serve(handle) as url:
        proc = _run_download(url, archive)

    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert archive.read_bytes() == payload
    assert not part.exists()


def test_http_416_with_oversized_stale_part_restarts_cleanly(tmp_path: Path) -> None:
    payload = b"FRESH-ARCHIVE-BYTES"
    archive = tmp_path / "fixtures.tar.gz"
    part = tmp_path / "fixtures.tar.gz.part"
    part.write_bytes(b"STALE-PART-LONGER-THAN-REMOTE-ARCHIVE")
    seen_ranges: list[str | None] = []

    def handle(req: BaseHTTPRequestHandler) -> None:
        range_hdr = req.headers.get("Range")
        seen_ranges.append(range_hdr)
        if range_hdr is not None:
            body = b"range error body"
            req.send_response(416)
            req.send_header("Content-Range", f"bytes */{len(payload)}")
            req.send_header("Content-Length", str(len(body)))
            req.end_headers()
            req.wfile.write(body)
            return
        req.send_response(200)
        req.send_header("Content-Length", str(len(payload)))
        req.end_headers()
        req.wfile.write(payload)

    with _serve(handle) as url:
        proc = _run_download(url, archive)

    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert len(seen_ranges) == 2
    assert seen_ranges[0] is not None and seen_ranges[1] is None
    assert archive.read_bytes() == payload
    assert not part.exists()


def test_http_200_ignoring_range_overwrites_instead_of_appending(tmp_path: Path) -> None:
    payload = b"ABCDEFGHIJ"
    archive = tmp_path / "fixtures.tar.gz"
    part = tmp_path / "fixtures.tar.gz.part"
    part.write_bytes(payload[:4])

    def handle(req: BaseHTTPRequestHandler) -> None:
        assert req.headers.get("Range") == "bytes=4-"
        # Server ignores Range and sends the entire resource with HTTP 200.
        req.send_response(200)
        req.send_header("Content-Length", str(len(payload)))
        req.end_headers()
        req.wfile.write(payload)

    with _serve(handle) as url:
        proc = _run_download(url, archive)

    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert archive.read_bytes() == payload
    assert not part.exists()


def test_http_206_resumes_from_partial_offset(tmp_path: Path) -> None:
    payload = b"ABCDEFGHIJ"
    archive = tmp_path / "fixtures.tar.gz"
    part = tmp_path / "fixtures.tar.gz.part"
    part.write_bytes(payload[:4])

    def handle(req: BaseHTTPRequestHandler) -> None:
        assert req.headers.get("Range") == "bytes=4-"
        rest = payload[4:]
        req.send_response(206)
        req.send_header("Content-Range", f"bytes 4-{len(payload) - 1}/{len(payload)}")
        req.send_header("Content-Length", str(len(rest)))
        req.end_headers()
        req.wfile.write(rest)

    with _serve(handle) as url:
        proc = _run_download(url, archive)

    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert archive.read_bytes() == payload
    assert not part.exists()
