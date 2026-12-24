from __future__ import annotations

import http.server
import threading
from functools import partial
from pathlib import Path

import pytest

from omnitrace_toolkit.extractors.web.fetch import FetchError, decode_html_bytes, fetch_url, validate_public_url


class LocalHTTPHandler(http.server.SimpleHTTPRequestHandler):
    def log_message(self, format, *args):  # noqa: A002
        pass

    def do_GET(self):
        if self.path.startswith("/forbidden"):
            body = b"<html><body>Forbidden</body></html>"
            self.send_response(403)
            self.send_header("Content-Type", "text/html")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        if self.path.startswith("/nocl"):
            body = b"<html><body>" + b"x" * 5000 + b"</body></html>"
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write(body)
            return
        super().do_GET()


@pytest.fixture()
def local_server(examples_dir):
    handler = partial(LocalHTTPHandler, directory=str(examples_dir))
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_address[1]}"
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=3)


FAST_LOCAL = {"web_allow_private_addresses": True, "web_requests_per_minute": 6000, "web_timeout_seconds": 5}


def test_local_html_page_intelligence(engine, examples_dir):
    result = engine.analyze(examples_dir / "sample_page.html", workflow="web_intel")
    assert result.file_type.kind == "html"
    assert result.metadata["title"] == "OmniTrace Sample Page"
    assert result.metadata["description"].startswith("A synthetic HTML page")
    assert result.metadata["author"] == "OmniTrace Sample"
    assert result.metadata["og_title"] == "OmniTrace Sample Page"
    assert result.metadata["og_type"] == "website"
    assert result.metadata["twitter_card"] == "summary_large_image"
    assert result.metadata["canonical_url"] == "https://example.com/sample"
    assert result.metadata["keywords"] == ["omnitrace", "sample", "html", "metadata"]
    section = result.sections["web"]
    assert section["encoding"] == "utf-8"
    assert [h["text"] for h in section["headings"]] == ["OmniTrace Sample Page"]
    assert section["counts"]["tables"] == 1
    assert section["counts"]["forms"] == 1
    assert section["counts"]["json_ld_blocks"] == 1
    assert section["json_ld"][0]["@type"] == "WebPage"
    assert section["forms"][0]["action"] == "/subscribe"
    assert section["forms"][0]["method"] == "post"
    assert section["forms"][0]["has_password_field"] is False
    assert len(section["images"]) == 1
    assert section["images"][0]["alt"] == "Sample image"
    assert len(section["tables"]) == 1
    table = section["tables"][0]
    assert table["caption"] == "Sample metrics"
    assert table["headers"] == ["Metric", "Value"]
    assert table["rows"] == [["Extractors", "30+"], ["Reports", "4"]]
    link_types = {link["type"] for link in section["links"]}
    assert {"contact", "external", "relative", "fragment"} <= link_types
    assert "This page contains headings" in result.text
    assert "function" not in result.text.lower() or "OmniTrace" in result.text
    # Visible text must not include script JSON-LD source.
    assert "@context" not in result.text


def test_fetch_url_requires_private_opt_in(local_server):
    with pytest.raises(FetchError, match="non-public address"):
        fetch_url(f"{local_server}/sample_page.html", {"web_allow_private_addresses": False})
    resource = fetch_url(f"{local_server}/sample_page.html", {**FAST_LOCAL})
    assert resource.status_code == 200
    assert resource.content_type == "text/html"
    assert b"OmniTrace Sample Page" in resource.content
    assert resource.truncated is False
    assert resource.final_url.endswith("/sample_page.html")
    assert "Set-Cookie" not in resource.headers


def test_fetch_url_rejects_bad_inputs(local_server):
    with pytest.raises(FetchError, match="http"):
        validate_public_url("ftp://example.com/file")
    with pytest.raises(FetchError, match="credentials"):
        validate_public_url(f"http://user:secret@127.0.0.1:1/x", allow_private=True)
    with pytest.raises(FetchError, match="hostname"):
        validate_public_url("http:///nohost")
    with pytest.raises(FetchError, match="403"):
        fetch_url(f"{local_server}/forbidden", {**FAST_LOCAL})
    with pytest.raises(FetchError, match="Unsupported content type"):
        fetch_url(f"{local_server}/sample_image.jpg", {**FAST_LOCAL})


def test_fetch_url_truncates_oversize_without_content_length(local_server):
    resource = fetch_url(f"{local_server}/nocl", {**FAST_LOCAL, "web_max_response_mb": 0.001})
    assert resource.truncated is True
    assert len(resource.content) == int(0.001 * 1024 * 1024)
    assert any("truncated" in w.lower() for w in resource.warnings)


def test_analyze_url_html_and_json(engine, local_server):
    opts = {**FAST_LOCAL}
    result = engine.analyze_url(f"{local_server}/sample_page.html", options=opts)
    assert result.file_type.kind == "html"
    assert result.artifact.path == f"{local_server}/sample_page.html"
    assert result.engine["source_url"] == f"{local_server}/sample_page.html"
    assert result.metadata["title"] == "OmniTrace Sample Page"
    assert result.sections["web"]["fetch"]["status_code"] == 200
    assert any("private/loopback" in w for w in result.warnings)
    web_report = next(r for r in result.extractors if r.name == "web")
    assert web_report.provenance == "external"
    json_result = engine.analyze_url(f"{local_server}/sample_data.json", options=opts)
    assert json_result.file_type.kind == "json"
    assert json_result.metadata["title"] == "OmniTrace Sample JSON"
    assert json_result.artifact.path.endswith("/sample_data.json")
    assert json_result.sections["json"]["tables"][0]["name"] == "records"


def test_decode_html_bytes_encodings():
    text, encoding, lossy = decode_html_bytes("<html><body>café</body></html>".encode("utf-8"))
    assert "café" in text and encoding == "utf-8" and lossy is False
    html_latin = '<html><head><meta charset="iso-8859-1"></head><body>caf\xe9</body></html>'.encode("latin-1")
    text2, encoding2, _ = decode_html_bytes(html_latin)
    assert "café" in text2
    assert encoding2.lower() in {"iso-8859-1", "cp1252", "latin-1"}
    text3, encoding3, lossy3 = decode_html_bytes("<html>café</html>".encode("utf-8"), declared_charset="utf-8")
    assert "café" in text3 and not lossy3
