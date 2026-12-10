from app.config import resolve_port


def test_port_defaults_to_3000():
    assert resolve_port([], {}) == 3000


def test_cli_port_wins_over_env():
    assert resolve_port(["--port", "4100"], {"PORT": "9"}) == 4100
    assert resolve_port(["--port=4200"], {"PORT": "9"}) == 4200


def test_env_port_used_when_no_cli():
    assert resolve_port([], {"PORT": "8080"}) == 8080


def test_default_app_port_fallback():
    assert resolve_port([], {"DEFAULT_APP_PORT": "5000"}) == 5000


def test_port_equal_to_nginx_port_uses_fallback():
    assert resolve_port([], {"PORT": "8080", "NGINX_PORT": "8080"}) == 3000
    assert resolve_port([], {"PORT": "8080", "NGINX_PORT": "8080", "DEFAULT_APP_PORT": "3100"}) == 3100


def test_invalid_values_are_ignored():
    assert resolve_port(["--port", "abc"], {"PORT": "-5"}) == 3000
