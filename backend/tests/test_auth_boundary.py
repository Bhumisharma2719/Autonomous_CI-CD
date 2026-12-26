"""Focused tests for principal, development identity, and session boundaries."""

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from http.cookies import SimpleCookie
from http.server import ThreadingHTTPServer
import http.client
import json
import threading
from urllib.request import Request, urlopen

import pytest

import main
from config import AppConfig, ConfigurationError
from main import Handler, IPv6ThreadingHTTPServer
from services.auth_models import Principal, PrincipalValidationError
from services.auth_service import (
    AuthenticationConfigurationError,
    AuthenticationService,
    build_authentication_service,
)
from services.development_auth_provider import DEVELOPMENT_ISSUER
from services.session_store import SessionCapacityError, SessionStore


def principal(**overrides):
    values = {
        "issuer": "urn:test:issuer",
        "subject": "stable-subject-1",
        "display_name": "Test User",
        "email": "test@example.invalid",
        "auth_method": "oidc",
        "authenticated_at": datetime(2026, 1, 1, tzinfo=timezone.utc),
    }
    values.update(overrides)
    return Principal(**values)


def development_config(**overrides):
    values = {"AUTH_MODE": "development", "APP_ENV": "development", "HOST": "127.0.0.1"}
    values.update(overrides)
    return AppConfig.from_env(values)


def start_server(service=None, host="127.0.0.1", secure_cookies=False):
    server_class = IPv6ThreadingHTTPServer if ":" in host else ThreadingHTTPServer
    server = server_class((host, 0), Handler)
    server.authentication_service = service or AuthenticationService(None)
    server.secure_cookies = secure_cookies
    server.expected_host = host
    server.expected_port = server.server_address[1]
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    formatted_host = f"[{host}]" if ":" in host else host
    return server, worker, f"http://{formatted_host}:{server.server_address[1]}"


def stop_server(server, worker):
    server.shutdown()
    server.server_close()
    worker.join(timeout=2)


@pytest.mark.parametrize(
    "overrides",
    [
        {"issuer": ""},
        {"subject": " "},
        {"auth_method": "password"},
        {"auth_method": []},
        {"authenticated_at": datetime(2026, 1, 1)},
        {"email": "\nforged"},
    ],
)
def test_principal_validates_identity_fields(overrides):
    with pytest.raises(PrincipalValidationError):
        principal(**overrides)


def test_principal_is_immutable_and_identity_is_issuer_subject_pair():
    value = principal()
    assert value.identity_key == ("urn:test:issuer", "stable-subject-1")
    with pytest.raises((AttributeError, TypeError)):
        value.subject = "changed"


def test_missing_auth_mode_does_not_activate_development_identity():
    config = AppConfig.from_env({})
    service = build_authentication_service(config)
    assert config.auth_mode == "disabled"
    assert service.provider_id == "disabled"
    assert service.authenticate_session("anything") is None
    with pytest.raises(AuthenticationConfigurationError):
        service.create_development_session()


@pytest.mark.parametrize(
    "environment",
    [
        {"AUTH_MODE": "invalid"},
        {"AUTH_MODE": "oidc"},
        {"AUTH_MODE": "development", "APP_ENV": "production"},
        {"AUTH_MODE": "disabled", "APP_ENV": "production"},
        {"AUTH_MODE": "development", "HOST": "0.0.0.0"},
        {"AUTH_MODE": "disabled", "HOST": "192.0.2.20"},
        {"AUTH_MODE": "development", "HOST": ""},
    ],
)
def test_unsafe_or_unimplemented_auth_configuration_fails_closed(environment):
    with pytest.raises(ConfigurationError):
        AppConfig.from_env(environment)


@pytest.mark.parametrize(
    "values",
    [
        ("development", "staging", "127.0.0.1"),
        ("development", "production", "127.0.0.1"),
        ("development", "development", "0.0.0.0"),
        ("oidc", "development", "127.0.0.1"),
        ("disabled", "production", "127.0.0.1"),
    ],
)
def test_direct_app_config_construction_cannot_bypass_validation(values):
    with pytest.raises(ConfigurationError):
        AppConfig(*values)


def test_direct_app_config_normalizes_like_from_env():
    direct = AppConfig(" DEVELOPMENT ", "TEST", " 127.0.0.1 ")
    loaded = AppConfig.from_env(
        {"AUTH_MODE": " DEVELOPMENT ", "APP_ENV": "TEST", "HOST": " 127.0.0.1 "}
    )
    assert direct == loaded


@pytest.mark.parametrize("host", ["127.0.0.1", "localhost", "::1"])
def test_development_provider_accepts_only_explicit_loopback_config(host):
    config = development_config(HOST=host)
    service = build_authentication_service(config)
    grant = service.create_development_session()
    value = service.authenticate_session(grant.session_id)
    assert value is not None
    assert value.auth_method == "development"
    assert value.issuer == DEVELOPMENT_ISSUER


def test_development_provider_receives_only_validated_configuration():
    with pytest.raises(ConfigurationError, match="Production startup"):
        AppConfig(auth_mode="development", app_env="production", host="127.0.0.1")

    with pytest.raises(ConfigurationError, match="loopback HOST"):
        AppConfig(auth_mode="development", app_env="development", host="0.0.0.0")

    # Provider construction receives only a validated AppConfig instance.
    valid = AppConfig(auth_mode="development", app_env="development", host="127.0.0.1")
    assert build_authentication_service(valid).is_development


def test_session_creation_authentication_expiration_rotation_and_logout():
    now = [10.0]
    store = SessionStore(ttl_seconds=5, clock=lambda: now[0])
    value = principal()
    grant = store.create(value)
    assert len(grant.session_id) >= 40
    assert grant.session_id not in repr(grant)
    assert store.authenticate(grant.session_id) == value

    replacement = store.rotate(grant.session_id)
    assert replacement is not None
    assert replacement.session_id != grant.session_id
    assert store.authenticate(grant.session_id) is None
    assert store.authenticate(replacement.session_id) == value

    now[0] = 15.0
    assert store.authenticate(replacement.session_id) is None
    assert store.rotate(replacement.session_id) is None

    fresh = store.create(value)
    assert store.invalidate(fresh.session_id) is True
    assert store.authenticate(fresh.session_id) is None
    assert store.invalidate(fresh.session_id) is False


def test_session_capacity_rejects_creation_without_evicting_live_sessions():
    store = SessionStore(ttl_seconds=60, max_sessions=2)
    value = principal()
    first = store.create(value)
    second = store.create(value)

    with pytest.raises(SessionCapacityError):
        store.create(value)

    assert store.authenticate(first.session_id) == value
    assert store.authenticate(second.session_id) == value


def test_session_creation_cleans_expired_entries_before_capacity_check():
    now = [0.0]
    store = SessionStore(ttl_seconds=5, max_sessions=2, cleanup_batch_size=1, clock=lambda: now[0])
    value = principal()
    expired = store.create(value)
    now[0] = 1.0
    live = store.create(value)
    now[0] = 5.0

    replacement = store.create(value)
    assert store.authenticate(expired.session_id) is None
    assert store.authenticate(live.session_id) == value
    assert store.authenticate(replacement.session_id) == value


def test_concurrent_session_creation_never_exceeds_capacity():
    store = SessionStore(ttl_seconds=60, max_sessions=7)
    value = principal()

    start_barrier = threading.Barrier(50)

    def create_or_full(_):
        start_barrier.wait()
        try:
            return store.create(value)
        except SessionCapacityError:
            return None

    with ThreadPoolExecutor(max_workers=50) as pool:
        grants = list(pool.map(create_or_full, range(50)))
    created = [grant for grant in grants if grant is not None]
    assert len(created) == 7
    assert len({grant.session_id for grant in created}) == 7


def test_expired_sessions_are_removed_in_repeated_bounded_batches():
    now = [0.0]
    store = SessionStore(ttl_seconds=5, max_sessions=5, cleanup_batch_size=2, clock=lambda: now[0])
    value = principal()
    for _ in range(5):
        store.create(value)
    now[0] = 5.0

    first = store.create(value)
    assert len(store._sessions) == 4  # Two old entries removed, then one new entry added.
    rest = [store.create(value) for _ in range(4)]
    assert len(store._sessions) == 5
    assert all(store.authenticate(grant.session_id) == value for grant in [first, *rest])


def test_concurrent_session_store_operations_are_thread_safe():
    store = SessionStore(ttl_seconds=60)
    value = principal()

    with ThreadPoolExecutor(max_workers=12) as pool:
        grants = list(pool.map(lambda _: store.create(value), range(100)))
    identifiers = [grant.session_id for grant in grants]
    assert len(set(identifiers)) == len(identifiers)

    with ThreadPoolExecutor(max_workers=12) as pool:
        principals = list(pool.map(store.authenticate, identifiers))
    assert principals == [value] * 100

    barrier = threading.Barrier(2)

    def rotate_once():
        barrier.wait()
        return store.rotate(identifiers[0])

    with ThreadPoolExecutor(max_workers=2) as pool:
        rotated = list(pool.map(lambda _: rotate_once(), range(2)))
    assert sum(grant is not None for grant in rotated) == 1


def test_http_development_session_cookie_is_httponly_and_never_in_json():
    service = build_authentication_service(development_config())
    server, worker, base_url = start_server(service)
    try:
        request = Request(
            f"{base_url}/api/auth/development-session",
            method="POST",
            headers={"Origin": base_url},
            data=b"",
        )
        with urlopen(request) as response:
            payload = json.loads(response.read())
            cookie_header = response.headers["Set-Cookie"]
            assert response.headers["Cache-Control"] == "no-store"
            assert "Access-Control-Allow-Origin" not in response.headers
            assert response.status == 201
        assert payload == {"authenticated": True, "auth_method": "development"}

        cookie = SimpleCookie()
        cookie.load(cookie_header)
        morsel = cookie["ci_healer_session"]
        assert morsel["httponly"]
        assert morsel["samesite"].casefold() == "lax"
        assert morsel["path"] == "/"
        assert morsel.value not in json.dumps(payload)

        status_request = Request(
            f"{base_url}/api/auth/session",
            headers={"Cookie": f"ci_healer_session={morsel.value}"},
        )
        with urlopen(status_request) as response:
            authenticated = json.loads(response.read())
            assert response.headers["Cache-Control"] == "no-store"
            assert "Access-Control-Allow-Origin" not in response.headers
        assert authenticated["authenticated"] is True
        assert authenticated == {"authenticated": True, "auth_method": "development"}
        assert "session_id" not in authenticated
        assert "token" not in authenticated

        logout = Request(
            f"{base_url}/api/auth/logout",
            method="POST",
            headers={"Cookie": f"ci_healer_session={morsel.value}", "Origin": base_url},
            data=b"",
        )
        with urlopen(logout) as response:
            assert response.status == 204
            assert "Max-Age=0" in response.headers["Set-Cookie"]
            assert response.headers["Cache-Control"] == "no-store"
            assert "Access-Control-Allow-Origin" not in response.headers
    finally:
        stop_server(server, worker)


def test_development_session_ignores_caller_identity_and_session_values():
    service = build_authentication_service(development_config())
    server, worker, base_url = start_server(service)
    attacker_value = "chosen-session-id-and-principal"
    try:
        request = Request(
            f"{base_url}/api/auth/development-session",
            method="POST",
            headers={
                "Origin": base_url,
                "Cookie": f"ci_healer_session={attacker_value}",
                "Connection": "close",
            },
            data=json.dumps({
                "session_id": attacker_value,
                "issuer": "attacker",
                "subject": "attacker",
                "auth_method": "oidc",
            }).encode(),
        )
        with urlopen(request) as response:
            payload = json.loads(response.read())
            cookie = SimpleCookie()
            cookie.load(response.headers["Set-Cookie"])
        fresh_id = cookie["ci_healer_session"].value
        assert fresh_id != attacker_value
        assert payload == {"authenticated": True, "auth_method": "development"}
        assert fresh_id not in json.dumps(payload)
        assert attacker_value not in json.dumps(payload)
        assert service.authenticate_session(fresh_id).subject == "local-development-user"
        assert service.authenticate_session(attacker_value) is None
    finally:
        stop_server(server, worker)


@pytest.mark.parametrize(
    "path,method,headers",
    [
        ("/", "GET", {}),
        ("/", "OPTIONS", {}),
        ("/api/analyze", "POST", {"Content-Type": "application/json"}),
        ("/api/auth/session", "GET", {}),
        ("/api/auth/development-session", "POST", {"Origin": "http://attacker.invalid"}),
        ("/api/auth/logout", "POST", {"Origin": "http://attacker.invalid"}),
        ("/api/jobs/nonexistent", "GET", {}),
        ("/api/jobs/nonexistent/stream", "GET", {}),
    ],
)
def test_invalid_host_is_rejected_before_all_route_types(path, method, headers):
    server, worker, base_url = start_server()
    try:
        request_headers = dict(headers)
        request_headers["Host"] = "attacker.invalid:8000"
        request = Request(
            f"{base_url}{path}", method=method, headers=request_headers,
            data=b"{}" if method == "POST" else None,
        )
        with pytest.raises(Exception) as error:
            urlopen(request)
        assert getattr(error.value, "code", None) == 400
        if path.startswith("/api/auth/"):
            assert error.value.headers["Cache-Control"] == "no-store"
    finally:
        stop_server(server, worker)


def test_host_validation_rejects_wrong_port_and_missing_or_ambiguous_host():
    server, worker, base_url = start_server()
    try:
        wrong_port = Request(base_url + "/", headers={"Host": "127.0.0.1:1"})
        with pytest.raises(Exception) as error:
            urlopen(wrong_port)
        assert getattr(error.value, "code", None) == 400

        connection = http.client.HTTPConnection("127.0.0.1", server.server_address[1])
        connection.putrequest("GET", "/", skip_host=True)
        connection.endheaders()
        response = connection.getresponse()
        assert response.status == 400
        response.read()
        connection.close()

        connection = http.client.HTTPConnection("127.0.0.1", server.server_address[1])
        connection.putrequest("GET", "/", skip_host=True)
        connection.putheader("Host", f"127.0.0.1:{server.server_address[1]}")
        connection.putheader("Host", f"127.0.0.1:{server.server_address[1]}")
        connection.endheaders()
        response = connection.getresponse()
        assert response.status == 400
        response.read()
        connection.close()
    finally:
        stop_server(server, worker)


def test_host_validation_accepts_bracketed_ipv6_loopback_when_available():
    try:
        server, worker, base_url = start_server(host="::1")
    except OSError as exc:
        pytest.skip(f"IPv6 loopback is unavailable: {exc}")
    try:
        with urlopen(base_url + "/api/auth/session") as response:
            assert response.status == 200
            assert json.loads(response.read())["authenticated"] is False
    finally:
        stop_server(server, worker)


def test_host_validation_normalizes_hostname_case():
    try:
        server, worker, base_url = start_server(host="localhost")
    except OSError as exc:
        pytest.skip(f"localhost bind is unavailable: {exc}")
    try:
        request = Request(base_url + "/api/auth/session", headers={"Host": f"LOCALHOST:{server.server_address[1]}"})
        with urlopen(request) as response:
            assert response.status == 200
    finally:
        stop_server(server, worker)


def test_create_server_verifies_actual_bound_loopback_address(monkeypatch):
    config = AppConfig.from_env({"AUTH_MODE": "disabled", "APP_ENV": "development", "HOST": "localhost"})
    closed = []

    class MisboundServer:
        server_address = ("192.0.2.44", 8000)

        def __init__(self, address, handler):
            pass

        def server_close(self):
            closed.append(True)

    monkeypatch.setattr(main, "ThreadingHTTPServer", MisboundServer)
    with pytest.raises(ConfigurationError, match="non-loopback"):
        main.create_server(config)
    assert closed == [True]


def test_create_server_binds_numeric_ipv4_loopback():
    config = AppConfig.from_env({"AUTH_MODE": "disabled", "APP_ENV": "development", "HOST": "127.0.0.1"})
    server = main.create_server(config, port=0)
    try:
        assert server.server_address[0] == "127.0.0.1"
        assert server.expected_port == server.server_address[1]
    finally:
        server.server_close()


def test_create_server_binds_numeric_ipv6_loopback_when_available():
    config = AppConfig.from_env({"AUTH_MODE": "disabled", "APP_ENV": "development", "HOST": "::1"})
    try:
        server = main.create_server(config, port=0)
    except OSError as exc:
        pytest.skip(f"IPv6 loopback is unavailable: {exc}")
    try:
        assert server.server_address[0] == "::1"
        assert server.expected_port == server.server_address[1]
    finally:
        server.server_close()


@pytest.mark.parametrize("origin", [None, "http://attacker.invalid", "null"])
def test_development_session_rejects_missing_or_untrusted_origin(origin):
    service = build_authentication_service(development_config())
    server, worker, base_url = start_server(service)
    try:
        headers = {"Connection": "close"}
        if origin is not None:
            headers["Origin"] = origin
        request = Request(
            f"{base_url}/api/auth/development-session", method="POST", headers=headers, data=b""
        )
        with pytest.raises(Exception) as error:
            urlopen(request)
        assert getattr(error.value, "code", None) == 403
    finally:
        stop_server(server, worker)


@pytest.mark.parametrize(
    "origin",
    [
        "https://127.0.0.1:8000",
        "http://127.0.0.1:1",
        "http://attacker.invalid@127.0.0.1:8000",
        "http://127.0.0.1:8000.attacker.invalid",
        "http://127.0.0.1:8000/path",
        "http://127.0.0.1:8000/?q=1",
        "http://127.0.0.1:bad",
    ],
)
def test_adversarial_origin_values_are_rejected(origin):
    service = build_authentication_service(development_config())
    server, worker, base_url = start_server(service)
    try:
        request = Request(
            f"{base_url}/api/auth/development-session",
            method="POST",
            headers={"Origin": origin, "Connection": "close"},
            data=b"",
        )
        with pytest.raises(Exception) as error:
            urlopen(request)
        assert getattr(error.value, "code", None) == 403
        assert error.value.headers["Cache-Control"] == "no-store"
    finally:
        stop_server(server, worker)


def test_same_origin_referer_is_accepted_when_origin_header_is_missing():
    service = build_authentication_service(development_config())
    server, worker, base_url = start_server(service)
    try:
        request = Request(
            f"{base_url}/api/auth/development-session",
            method="POST",
            headers={"Referer": base_url + "/", "Connection": "close"},
            data=b"",
        )
        with urlopen(request) as response:
            assert response.status == 201
    finally:
        stop_server(server, worker)


@pytest.mark.parametrize(
    "referer",
    [
        "http://attacker.invalid/127.0.0.1:8000/",
        "http://attacker.invalid@127.0.0.1:8000/",
        "https://127.0.0.1:8000/",
        "http://127.0.0.1:1/",
        "http://127.0.0.1:8000/?q=1",
        "http://127.0.0.1:bad/",
    ],
)
def test_adversarial_referer_values_are_rejected(referer):
    service = build_authentication_service(development_config())
    server, worker, base_url = start_server(service)
    try:
        request = Request(
            f"{base_url}/api/auth/development-session",
            method="POST",
            headers={"Referer": referer, "Connection": "close"},
            data=b"",
        )
        with pytest.raises(Exception) as error:
            urlopen(request)
        assert getattr(error.value, "code", None) == 403
    finally:
        stop_server(server, worker)


def test_ambiguous_origin_headers_are_rejected():
    service = build_authentication_service(development_config())
    server, worker, base_url = start_server(service)
    try:
        connection = http.client.HTTPConnection("127.0.0.1", server.server_address[1])
        connection.putrequest("POST", "/api/auth/development-session")
        connection.putheader("Origin", base_url)
        connection.putheader("Origin", "http://attacker.invalid")
        connection.putheader("Content-Length", "0")
        connection.endheaders()
        response = connection.getresponse()
        assert response.status == 403
        assert response.headers["Cache-Control"] == "no-store"
        response.read()
        connection.close()
    finally:
        stop_server(server, worker)


def test_duplicate_referer_headers_are_rejected():
    service = build_authentication_service(development_config())
    server, worker, base_url = start_server(service)
    try:
        connection = http.client.HTTPConnection("127.0.0.1", server.server_address[1])
        connection.putrequest("POST", "/api/auth/development-session")
        connection.putheader("Referer", base_url + "/")
        connection.putheader("Referer", "http://attacker.invalid/")
        connection.putheader("Content-Length", "0")
        connection.endheaders()
        response = connection.getresponse()
        assert response.status == 403
        assert response.headers["Cache-Control"] == "no-store"
        response.read()
        connection.close()
    finally:
        stop_server(server, worker)


def test_untrusted_preflight_does_not_authorize_cors():
    server, worker, base_url = start_server()
    try:
        request = Request(
            f"{base_url}/api/analyze",
            method="OPTIONS",
            headers={
                "Origin": "http://attacker.invalid",
                "Access-Control-Request-Method": "POST",
                "Access-Control-Request-Headers": "content-type",
            },
        )
        with pytest.raises(Exception) as error:
            urlopen(request)
        assert getattr(error.value, "code", None) == 405
        assert "Access-Control-Allow-Origin" not in error.value.headers
        assert "Access-Control-Allow-Methods" not in error.value.headers
    finally:
        stop_server(server, worker)


def test_same_origin_frontend_analysis_and_job_requests_work_without_cors(monkeypatch):
    monkeypatch.setattr(main, "run_autonomous_agent", lambda: None)
    server, worker, base_url = start_server()
    job_id = None
    try:
        with urlopen(base_url + "/") as response:
            assert response.status == 200
            assert "Access-Control-Allow-Origin" not in response.headers

        request = Request(
            f"{base_url}/api/analyze",
            method="POST",
            headers={"Content-Type": "application/json", "Origin": base_url},
            data=json.dumps({"repo_url": "https://github.com/example/project"}).encode(),
        )
        with urlopen(request) as response:
            result = json.loads(response.read())
            assert response.status == 202
            assert "Access-Control-Allow-Origin" not in response.headers
        job_id = result["job_id"]

        with urlopen(f"{base_url}/api/jobs/{job_id}") as response:
            assert response.status == 200
            assert "Access-Control-Allow-Origin" not in response.headers
    finally:
        stop_server(server, worker)
        if job_id is not None:
            with main.JOBS_LOCK:
                main.JOBS.pop(job_id, None)


def test_disabled_http_provider_returns_403_and_auth_responses_are_not_cached():
    server, worker, base_url = start_server()
    try:
        request = Request(
            f"{base_url}/api/auth/development-session",
            method="POST",
            headers={"Origin": base_url},
            data=b"",
        )
        with pytest.raises(Exception) as error:
            urlopen(request)
        assert getattr(error.value, "code", None) == 403
        assert error.value.headers["Cache-Control"] == "no-store"

        with urlopen(base_url + "/api/auth/session") as response:
            assert response.headers["Cache-Control"] == "no-store"

        unknown = Request(base_url + "/api/auth/unknown", headers={"Host": f"127.0.0.1:{server.server_address[1]}"})
        with pytest.raises(Exception) as unknown_error:
            urlopen(unknown)
        assert getattr(unknown_error.value, "code", None) == 404
        assert unknown_error.value.headers["Cache-Control"] == "no-store"

        unsupported = Request(
            base_url + "/api/auth/session", method="PUT", data=b"", headers={"Content-Length": "0"}
        )
        with pytest.raises(Exception) as unsupported_error:
            urlopen(unsupported)
        assert getattr(unsupported_error.value, "code", None) == 501
        assert unsupported_error.value.headers["Cache-Control"] == "no-store"
    finally:
        stop_server(server, worker)


def test_secure_cookie_flag_is_set_when_server_requires_it():
    service = build_authentication_service(development_config())
    server, worker, base_url = start_server(service, secure_cookies=True)
    try:
        request = Request(
            f"{base_url}/api/auth/development-session",
            method="POST",
            headers={"Origin": base_url},
            data=b"",
        )
        with urlopen(request) as response:
            cookie = SimpleCookie()
            cookie.load(response.headers["Set-Cookie"])
            morsel = cookie["ci_healer_session"]
            assert morsel["secure"]
            assert morsel["max-age"] == str(service.session_ttl_seconds)
    finally:
        stop_server(server, worker)


def test_disabled_provider_rejects_development_session_creation():
    service = AuthenticationService(None)
    with pytest.raises(AuthenticationConfigurationError):
        service.create_development_session()
