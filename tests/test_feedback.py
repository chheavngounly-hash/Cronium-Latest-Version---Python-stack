import httpx
import pytest

from app import config
from app.routes.feedback import escape_csv_cell, is_sharepoint_viewer_url


def test_escape_csv_cell():
    assert escape_csv_cell("plain") == '"plain"'
    assert escape_csv_cell('say "hi"') == '"say ""hi"""'
    for dangerous in ("=1+1", "+1", "-1", "@SUM(A1)", "\tx", "\rx"):
        assert escape_csv_cell(dangerous) == f'"\'{dangerous}"'


def test_validation(client):
    assert client.post("/api/feedback", json={"comment": "   "}).status_code == 400
    assert client.post("/api/feedback", json={"comment": 3}).json()["error"].startswith("Write your feedback")
    assert not config.feedback_csv_path().exists()


def test_server_mode_writes_csv_once_with_header(client):
    for text in ("first", "=HYPERLINK(\"x\")"):
        r = client.post("/api/feedback", json={"comment": f"  {text}  "})
        assert r.status_code == 200 and r.json() == {"ok": True, "mode": "server"}
    lines = config.feedback_csv_path().read_text().splitlines()
    assert lines[0] == "Submitted At,Comment"
    assert len(lines) == 3
    assert lines[1].endswith(',"first"') and lines[1].startswith('"20')
    assert lines[2].endswith(',"\'=HYPERLINK(""x"")"')


def test_readonly_data_dir_is_ignored(client, monkeypatch, tmp_path):
    blocker = tmp_path / "file"
    blocker.write_text("")
    monkeypatch.setenv("CRONIUM_DATA_DIR", str(blocker / "sub"))  # mkdir fails -> OSError swallowed
    assert client.post("/api/feedback", json={"comment": "hi"}).json() == {"ok": True, "mode": "server"}


def test_sharepoint_detection():
    assert is_sharepoint_viewer_url("https://contoso.sharepoint.com/:x:/r/sites/a/b.xlsx")
    assert is_sharepoint_viewer_url("https://1drv.ms/x/s!abc")
    assert is_sharepoint_viewer_url("https://onedrive.live.com/edit?id=1")
    assert not is_sharepoint_viewer_url("https://contoso.sharepoint.com/sites/plain")
    assert not is_sharepoint_viewer_url("https://prod-12.westus.logic.azure.com/workflows/abc")


def webhook_app(app, monkeypatch, url, handler):
    monkeypatch.setenv("FEEDBACK_WEBHOOK_URL", url)
    app.state.webhook_transport = httpx.MockTransport(handler)


def test_webhook_success_and_payload(app, client, monkeypatch):
    seen = []

    def handler(request):
        seen.append(request)
        return httpx.Response(200, json={})

    # quoted + &amp; the way people paste it into env settings
    webhook_app(app, monkeypatch, '  "https://hooks.example.com/run?a=1&amp;b=2"  ', handler)
    r = client.post("/api/feedback", json={"comment": "great"})
    assert r.json() == {"ok": True, "mode": "webhook"}
    request = seen[0]
    assert str(request.url) == "https://hooks.example.com/run?a=1&b=2"
    import json
    payload = json.loads(request.content)
    assert payload["comment"] == payload["feedback"] == payload["message"] == "great"
    assert payload["submittedAt"].endswith("Z")
    assert request.headers["accept"] == "application/json, text/plain, */*"


def test_vite_env_name_is_also_honoured(app, client, monkeypatch):
    monkeypatch.delenv("FEEDBACK_WEBHOOK_URL", raising=False)
    monkeypatch.setenv("VITE_FEEDBACK_WEBHOOK_URL", "https://hooks.example.com/x")
    app.state.webhook_transport = httpx.MockTransport(lambda r: httpx.Response(202))
    assert client.post("/api/feedback", json={"comment": "x"}).json()["mode"] == "webhook"


def test_webhook_upstream_failure_and_unreachable(app, client, monkeypatch):
    webhook_app(app, monkeypatch, "https://hooks.example.com/x", lambda r: httpx.Response(500))
    r = client.post("/api/feedback", json={"comment": "x"})
    assert r.status_code == 502 and r.json()["error"].startswith("Spreadsheet webhook returned HTTP 500.")

    def boom(request):
        raise httpx.ConnectError("down")

    webhook_app(app, monkeypatch, "https://hooks.example.com/x", boom)
    r = client.post("/api/feedback", json={"comment": "x"})
    assert r.status_code == 502 and r.json()["error"].startswith("Could not reach the spreadsheet webhook")


def test_sharepoint_webhook_is_rejected(client, monkeypatch):
    monkeypatch.setenv("FEEDBACK_WEBHOOK_URL", "https://contoso.sharepoint.com/:x:/r/sites/a/b.xlsx")
    r = client.post("/api/feedback", json={"comment": "x"})
    assert r.status_code == 400 and "Power Automate" in r.json()["error"]


def test_apps_script_redirect_counts_as_success(app, client, monkeypatch):
    calls = []

    def handler(request):
        calls.append(request.url.host)
        return httpx.Response(302, headers={"location": "https://script.googleusercontent.com/echo"})

    webhook_app(app, monkeypatch, "https://script.google.com/macros/s/abc/exec", handler)
    assert client.post("/api/feedback", json={"comment": "x"}).json() == {"ok": True, "mode": "webhook"}
    assert calls == ["script.google.com"]  # redirect not followed


@pytest.mark.parametrize("junk", ["", "not a url", "ftp://example.com/x"])
def test_unusable_webhook_values_fall_back_to_server_mode(client, monkeypatch, junk):
    monkeypatch.setenv("FEEDBACK_WEBHOOK_URL", junk)
    assert client.post("/api/feedback", json={"comment": "x"}).json() == {"ok": True, "mode": "server"}
