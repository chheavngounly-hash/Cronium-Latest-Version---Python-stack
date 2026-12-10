import os
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from app.gemini import get_gemini_client
from app.main import create_app

INDEX_HTML = "<!doctype html><html><body><div id=root></div></body></html>"


@pytest.fixture(autouse=True)
def clean_env(monkeypatch, tmp_path):
    for key in ("GEMINI_API_KEY", "GEMINI_MODEL", "FEEDBACK_WEBHOOK_URL", "VITE_FEEDBACK_WEBHOOK_URL"):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv("CRONIUM_DATA_DIR", str(tmp_path / "data"))


@pytest.fixture
def dist(tmp_path, monkeypatch):
    d = tmp_path / "dist"
    (d / "assets").mkdir(parents=True)
    (d / "index.html").write_text(INDEX_HTML)
    (d / "assets" / "app-abc123.js").write_text("console.log('hi');\n" * 200)  # > 1 KiB, compressible
    (d / "assets" / "tiny.js").write_text("x=1")                                  # < 1 KiB
    (d / "assets" / "pic.jpg").write_bytes(b"\xff\xd8\xff" + b"0" * 4000)           # not compressible
    (d / "tokens.json").write_text('{"a": "%s"}' % ("x" * 2000))
    (d / ".secret").write_text("nope")
    (tmp_path / "outside.txt").write_text("outside")
    monkeypatch.setenv("CRONIUM_DIST_DIR", str(d))
    return d


class FakeModels:
    def __init__(self, outcome):
        self.outcome, self.calls = outcome, []

    async def generate_content(self, **kwargs):
        self.calls.append(kwargs)
        if isinstance(self.outcome, BaseException):
            raise self.outcome
        return SimpleNamespace(text=self.outcome)


class FakeGemini:
    def __init__(self, outcome=""):
        self.models = FakeModels(outcome)
        self.aio = SimpleNamespace(models=self.models)


@pytest.fixture
def app(dist):
    return create_app()


@pytest.fixture
def client(app):
    return TestClient(app)


@pytest.fixture
def gemini(app, monkeypatch):
    """Install a fake Gemini client; returns a setter ``use(outcome) -> FakeGemini``."""
    def use(outcome):
        fake = FakeGemini(outcome)
        app.dependency_overrides[get_gemini_client] = lambda: fake
        return fake
    return use


