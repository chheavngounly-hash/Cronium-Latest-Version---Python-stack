import gzip

from conftest import INDEX_HTML

GZ = {"Accept-Encoding": "gzip"}


def test_health(client):
    for path in ("/health", "/healthz"):
        r = client.get(path)
        assert r.status_code == 200 and r.json() == {"ok": True}
        assert r.headers["content-type"] == "application/json; charset=utf-8"
    assert client.head("/health").status_code == 200


def test_index_is_never_cached(client):
    for path in ("/", "/index.html", "/servers/abc/channels/general"):
        r = client.get(path)
        assert r.status_code == 200 and r.text == INDEX_HTML
        assert r.headers["cache-control"] == "no-store, no-cache, must-revalidate"
        assert r.headers["pragma"] == "no-cache" and r.headers["expires"] == "0"


def test_hashed_assets_are_immutable_and_gzipped_when_accepted(client):
    r = client.get("/assets/app-abc123.js", headers=GZ)
    assert r.headers["content-encoding"] == "gzip"
    assert r.headers["cache-control"] == "public, max-age=31536000, immutable"
    assert r.headers["vary"] == "Accept-Encoding"
    assert r.headers["content-type"].startswith("application/javascript")
    assert r.content == ("console.log('hi');\n" * 200).encode()  # httpx transparently gunzips


def test_no_gzip_without_accept_encoding(client):
    r = client.get("/assets/app-abc123.js", headers={"Accept-Encoding": "identity"})
    assert "content-encoding" not in r.headers
    assert r.headers["cache-control"] == "public, max-age=31536000, immutable"


def test_small_and_binary_files_are_not_gzipped(client):
    assert "content-encoding" not in client.get("/assets/tiny.js", headers=GZ).headers
    r = client.get("/assets/pic.jpg", headers=GZ)
    assert "content-encoding" not in r.headers and r.headers["content-type"] == "image/jpeg"


def test_other_files_cache_for_an_hour(client):
    r = client.get("/tokens.json", headers=GZ)
    assert r.headers["cache-control"] == "public, max-age=3600"


def test_json_static_file_has_utf8_charset(client):
    r = client.get("/tokens.json")
    assert r.headers["content-type"] == "application/json; charset=utf-8"


def test_missing_assets_are_404_text_not_the_spa(client):
    for path in ("/assets/nope.js", "/assets/", "/missing.png", "/x.json"):
        r = client.get(path)
        assert r.status_code == 404 and r.text == "Asset not found"
        assert r.headers["content-type"].startswith("text/plain")


def test_unknown_api_paths_are_json_404(client):
    for method in ("get", "post", "put", "delete"):
        r = getattr(client, method)("/api/nope")
        assert r.status_code == 404 and r.json() == {"error": "Not found"}
    assert client.get("/api").json() == {"error": "Not found"}
    # wrong method on a real endpoint also 404s (as Express did), not 405
    assert client.get("/api/ai/edit-profile").status_code == 404


def test_path_traversal_and_dotfiles_do_not_leak(client):
    for path in ("/../outside.txt", "/%2e%2e/outside.txt", "/assets/../../outside.txt",
                 "/assets/..%2f..%2foutside.txt", "/.secret"):
        r = client.get(path)
        assert "outside" not in r.text and "nope" not in r.text, path


def test_head_requests(client):
    r = client.head("/assets/app-abc123.js", headers=GZ)
    assert r.status_code == 200 and r.content == b""
    assert r.headers["content-encoding"] == "gzip"


def test_other_methods_on_unknown_paths_404(client):
    assert client.post("/whatever").status_code == 404


def test_prototype_html(client, tmp_path, monkeypatch):
    monkeypatch.setenv("CRONIUM_PROTOTYPE_HTML", str(tmp_path / "missing.html"))
    r = client.get("/cronium-prototype.html")
    assert r.status_code == 404 and r.text == "Standalone prototype HTML not found"
    proto = tmp_path / "proto.html"
    proto.write_text("<html>proto</html>")
    monkeypatch.setenv("CRONIUM_PROTOTYPE_HTML", str(proto))
    r = client.get("/cronium-prototype.html")
    assert r.status_code == 200 and r.headers["cache-control"] == "no-store"
    assert "content-disposition" not in r.headers
    r = client.get("/cronium-prototype.html?download=1")
    assert r.headers["content-disposition"] == 'attachment; filename="cronium-prototype.html"'


def test_missing_build_gives_helpful_503(client, monkeypatch, tmp_path):
    monkeypatch.setenv("CRONIUM_DIST_DIR", str(tmp_path / "empty"))
    r = client.get("/")
    assert r.status_code == 503 and "npm run build" in r.text
    assert client.get("/health").status_code == 200  # API still up
