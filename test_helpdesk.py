import re
from secrets import token_urlsafe
from time import time

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import update
from sqlalchemy.orm import Session

from helpdesk.main import create_app
from helpdesk.models import LoginSession, Role, User
from helpdesk.security import PASSWORDS, SESSION_COOKIE

PASSWORD = token_urlsafe(16)


@pytest.fixture
def lab(tmp_path):
    app = create_app(f"sqlite:///{(tmp_path / 'test.sqlite3').as_posix()}", secure_cookies=False)
    with TestClient(app, follow_redirects=False) as client:
        with Session(app.state.engine) as db:
            password_hash = PASSWORDS.hash(PASSWORD)
            for username, role in (
                ("admin", Role.ADMIN), ("tech", Role.TECH), ("othertech", Role.TECH),
                ("requester", Role.REQUESTER), ("other", Role.REQUESTER),
            ):
                db.add(User(username=username, name=username, role=role, password_hash=password_hash))
            db.commit()
        yield client, app.state.engine


def csrf(response):
    assert response.status_code == 200, response.text
    return re.search(r'name="csrf" value="([^"]+)"', response.text)[1]


def login(client, username, password=PASSWORD):
    return client.post("/login", data={
        "username": username, "password": password, "csrf": csrf(client.get("/login")),
    })


def logout(client):
    assert client.post("/logout", data={"csrf": csrf(client.get("/"))}).status_code == 303


def ticket_form(client, **overrides):
    return {
        "csrf": csrf(client.get("/tickets/new")), "title": "Problema de red",
        "description": "La conexión se pierde durante una llamada.",
        "category": "Conectividad", "priority": "Alta",
    } | overrides


def post_ticket_action(client, path, action, **fields):
    return client.post(f"{path}/{action}", data=fields | {"csrf": csrf(client.get(path))})


def test_authentication_logout_and_expiry(lab):
    client, engine = lab
    assert client.get("/").headers["location"] == "/login"
    assert client.post("/login", data={"csrf": "bad", "username": "admin", "password": PASSWORD}).status_code == 403
    assert login(client, "unknown").status_code == 401
    assert login(client, "admin", "wrong").status_code == 401
    result = login(client, "admin")
    assert result.status_code == 303
    assert "HttpOnly" in result.headers["set-cookie"]
    assert "SameSite=strict" in result.headers["set-cookie"]
    token = client.cookies[SESSION_COOKIE]
    logout(client)
    client.cookies.set(SESSION_COOKIE, token)
    assert client.get("/").status_code == 303
    client.cookies.clear()
    assert login(client, "admin").status_code == 303
    with Session(engine) as db:
        db.execute(update(LoginSession).values(expires_at=int(time()) - 1))
        db.commit()
    assert client.get("/").status_code == 303


def test_ticket_lifecycle_and_dashboard(lab):
    client, _ = lab
    assert login(client, "requester").status_code == 303
    result = client.post("/tickets", data=ticket_form(client))
    assert result.status_code == 303
    path = result.headers["location"]
    assert "Solicitud registrada." in client.get(path).text
    assert "Problema de red" in client.get("/?status=abierto").text
    assert "Problema de red" not in client.get("/?status=cerrado").text
    assert post_ticket_action(client, path, "assign", technician_id=2).status_code == 403
    assert post_ticket_action(client, path, "status", status="cerrado").status_code == 403
    logout(client)
    assert login(client, "admin").status_code == 303
    assert post_ticket_action(client, path, "assign", technician_id=4).status_code == 422
    assert post_ticket_action(client, path, "status", status="resuelto").status_code == 409
    assert post_ticket_action(client, path, "assign", technician_id=2).status_code == 303
    logout(client)
    assert login(client, "tech").status_code == 303
    assert post_ticket_action(client, path, "status", status="en proceso").status_code == 303
    assert post_ticket_action(client, path, "status", status="resuelto", note="Se cambió el cable.").status_code == 303
    assert post_ticket_action(client, path, "status", status="cerrado").status_code == 409
    logout(client)
    assert login(client, "admin").status_code == 303
    assert post_ticket_action(client, path, "status", status="cerrado").status_code == 303
    assert post_ticket_action(client, path, "assign", technician_id=3).status_code == 409
    history = client.get(path).text
    for entry in ("asignada a tech", "asignado → en proceso", "Se cambió el cable.", "resuelto → cerrado"):
        assert entry in history
    assert "Problema de red" in client.get("/?status=cerrado").text


def test_ticket_visibility_and_validation(lab):
    client, _ = lab
    assert login(client, "requester").status_code == 303
    assert client.post("/tickets", data=ticket_form(client, title="     ")).status_code == 422
    assert client.post("/tickets", data=ticket_form(client, priority="Inválida")).status_code == 422
    assert client.post("/tickets", data=ticket_form(client, csrf="bad")).status_code == 403
    result = client.post("/tickets", data=ticket_form(client, title="<script>alert(1)</script>"))
    path = result.headers["location"]
    assert "&lt;script&gt;" in client.get(path).text
    logout(client)
    for username in ("other", "othertech"):
        assert login(client, username).status_code == 303
        assert client.get(path).status_code == 404
        assert path not in client.get("/").text
        logout(client)


def test_n8n_notification_after_creation(lab, monkeypatch):
    import httpx
    from helpdesk import notifications

    client, engine = lab
    captured = []
    monkeypatch.setenv("HELPDESK_N8N_WEBHOOK", "http://127.0.0.1:5678/webhook/helpdesk-ticket")
    monkeypatch.setenv("HELPDESK_N8N_TOKEN", "local-test-token")

    def receive(url, *, json, headers, timeout):
        from helpdesk.models import Ticket

        with Session(engine) as db:
            assert db.get(Ticket, json["ticket_id"]).status == "abierto"
        captured.append((url, json, headers, timeout))
        return httpx.Response(202, json={"event_id": "1:1:ticket.created"}, request=httpx.Request("POST", url))

    monkeypatch.setattr(notifications.httpx, "post", receive)
    assert login(client, "requester").status_code == 303
    assert client.post("/tickets", data=ticket_form(client)).status_code == 303
    assert captured == [(
        "http://127.0.0.1:5678/webhook/helpdesk-ticket",
        {"event": "ticket.created", "ticket_id": 1, "status": "abierto", "version": 1},
        {"X-Helpdesk-Token": "local-test-token"},
        3,
    )]


def test_demo_seed_repairs_requester_without_losing_data(tmp_path, monkeypatch, capsys):
    from sqlalchemy import func, select

    from helpdesk import seed
    from helpdesk.models import Ticket, TicketEvent

    demo = create_app(f"sqlite:///{(tmp_path / 'demo.sqlite3').as_posix()}")
    monkeypatch.setattr(seed, "app", demo)
    previous = token_urlsafe(12)
    replacement = token_urlsafe(12)
    seed.seed(read_password=lambda _: previous)
    assert previous not in capsys.readouterr().out
    with TestClient(demo, follow_redirects=False) as client:
        for account, displayed_name in seed.ACCOUNTS.items():
            assert login(client, account, previous).status_code == 303
            assert displayed_name[0] in client.get("/").text
            logout(client)
        assert login(client, "solicitante", previous).status_code == 303
        assert client.post("/tickets", data=ticket_form(client)).status_code == 303

        with Session(demo.state.engine) as db:
            requester = db.scalar(select(User).where(User.username == "solicitante"))
            requester_id = requester.id
            requester.name = "Nombre anterior"
            db.commit()

        seed.seed(("solicitante",), lambda _: replacement)
        assert replacement not in capsys.readouterr().out
        assert client.get("/").status_code == 303
        assert login(client, "solicitante", previous).status_code == 401
        assert login(client, "  SOLICITANTE  ", replacement).status_code == 303
        assert "María López" in client.get("/").text
        seed.seed(read_password=lambda _: pytest.fail("No debe solicitar otra contraseña."))

        with Session(demo.state.engine) as db:
            requester = db.get(User, requester_id)
            assert requester.name == "María López"
            assert requester.password_hash.startswith("$argon2id$")
            assert db.scalar(select(func.count()).select_from(Ticket)) == 3
            assert db.scalar(select(func.count()).select_from(TicketEvent)) == 4


def test_registration_grants_requester_access_only(lab):
    from sqlalchemy import select

    client, engine = lab
    data = {
        "username": "nueva.cuenta", "name": "Nueva Persona", "password": PASSWORD,
        "role": "administrador", "is_admin": "true",
    }
    assert client.post("/register", data=data | {"csrf": "invalid"}).status_code == 403
    for reserved in ("ADMIN", "tecnico", "solicitante"):
        assert client.post("/register", data=data | {
            "username": reserved, "csrf": csrf(client.get("/register")),
        }).status_code == 409
    assert client.post("/register", data=data | {"csrf": csrf(client.get("/register"))}).status_code == 303
    assert client.post("/register", data=data | {"csrf": csrf(client.get("/register"))}).status_code == 409
    with Session(engine) as db:
        user = db.scalar(select(User).where(User.username == "nueva.cuenta"))
        assert user.role == Role.REQUESTER
        assert user.password_hash.startswith("$argon2id$")
    assert login(client, "nueva.cuenta").status_code == 303
    path = client.post("/tickets", data=ticket_form(client)).headers["location"]
    assert post_ticket_action(client, path, "assign", technician_id=2).status_code == 403


def test_health_static_and_database_failure(lab):
    from sqlalchemy.exc import OperationalError

    client, engine = lab
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}
    assert response.headers["cache-control"] == "no-store"
    assert client.get("/static/helpdesk.css").status_code == 200

    with pytest.MonkeyPatch.context() as patch:
        def unavailable():
            raise OperationalError("private configuration", {}, Exception("connection unavailable"))
        patch.setattr(engine, "connect", unavailable)
        response = client.get("/health")
        assert response.status_code == 503
        assert response.json() == {"status": "unavailable"}


def test_production_requires_secret_and_postgres(monkeypatch):
    from helpdesk.database import build_engine

    monkeypatch.setenv("HELPDESK_ENV", "production")
    monkeypatch.delenv("HELPDESK_SECRET_KEY", raising=False)
    with pytest.raises(RuntimeError, match="HELPDESK_SECRET_KEY"):
        create_app()
    monkeypatch.setenv("HELPDESK_SECRET_KEY", token_urlsafe(32))
    monkeypatch.delenv("DATABASE_URL", raising=False)
    with pytest.raises(RuntimeError, match="DATABASE_URL"):
        create_app()
    with pytest.raises(RuntimeError, match="PostgreSQL"):
        create_app("sqlite:///discard.sqlite3")

    monkeypatch.setenv("DATABASE_URL", "postgres://demo@local-pooler.example.invalid/db?sslmode=require&channel_binding=require")
    production = create_app(secure_cookies=False)
    engine = production.state.engine
    assert engine.dialect.driver == "psycopg"
    assert engine.url.query["sslmode"] == "require"
    assert engine.url.query["channel_binding"] == "require"
    assert engine.pool.size() == 3
    assert production.openapi_url is None
    with pytest.raises(RuntimeError, match="TLS"):
        build_engine("postgresql://demo@local.example.invalid/db?sslmode=disable", production=True)


def test_production_cookies_and_headers(tmp_path, monkeypatch):
    from helpdesk import main

    engine = main.build_engine(f"sqlite:///{(tmp_path / 'cookies.sqlite3').as_posix()}")
    monkeypatch.setenv("HELPDESK_ENV", "production")
    monkeypatch.setenv("HELPDESK_SECRET_KEY", token_urlsafe(32))
    monkeypatch.setattr(main, "build_engine", lambda *_, **__: engine)
    with TestClient(main.create_app(secure_cookies=False), base_url="https://testserver",
                    follow_redirects=False) as client:
        with Session(engine) as db:
            db.add(User(username="demo", name="Demo", role=Role.REQUESTER,
                        password_hash=PASSWORDS.hash(PASSWORD)))
            db.commit()
        response = client.get("/login")
        assert "Secure" in response.headers["set-cookie"]
        assert response.headers["strict-transport-security"] == "max-age=31536000"
        result = login(client, "demo")
        assert result.status_code == 303
        assert any(header.startswith(f"{SESSION_COOKIE}=") and "Secure" in header
                   for header in result.headers.get_list("set-cookie"))
        assert client.get("/").status_code == 200
        assert client.get("/docs").status_code == 404


@pytest.mark.parametrize("backend", ["sqlite", "postgresql"])
def test_data_persists_after_app_restart(backend, tmp_path, monkeypatch):
    import os
    from secrets import token_hex

    from sqlalchemy.engine import make_url

    if backend == "sqlite":
        url = f"sqlite:///{(tmp_path / 'persistent.sqlite3').as_posix()}"
    else:
        url = os.getenv("TEST_POSTGRES_URL")
        if not url:
            pytest.skip("TEST_POSTGRES_URL requiere PostgreSQL local de pruebas.")
        assert make_url(url).host in {"127.0.0.1", "localhost", "::1"}
    monkeypatch.setenv("HELPDESK_SECRET_KEY", token_urlsafe(32))
    username = f"persist-{token_hex(6)}"
    with TestClient(create_app(url), follow_redirects=False) as client:
        assert client.get("/health").status_code == 200
        assert client.post("/register", data={
            "username": username, "name": "Persona de prueba", "password": PASSWORD,
            "csrf": csrf(client.get("/register")),
        }).status_code == 303
        assert login(client, username).status_code == 303
        path = client.post("/tickets", data=ticket_form(client)).headers["location"]
        session_token = client.cookies[SESSION_COOKIE]
    with TestClient(create_app(url), follow_redirects=False) as client:
        client.cookies.set(SESSION_COOKIE, session_token)
        response = client.get(path)
        assert response.status_code == 200
        assert "Problema de red" in response.text
        assert "Solicitud registrada." in response.text


@pytest.mark.parametrize(("url", "environment", "allowed"), [
    ("http://127.0.0.1:5678/webhook/helpdesk-ticket", "development", True),
    ("http://127.0.0.1:5678/webhook/helpdesk-ticket", "production", False),
    ("https://n8n.example.invalid/webhook/helpdesk-ticket", "production", True),
    ("https://user@n8n.example.invalid/webhook/helpdesk-ticket", "production", False),
])
def test_n8n_webhook_transport_policy(monkeypatch, url, environment, allowed):
    from unittest.mock import Mock

    from helpdesk import notifications

    monkeypatch.setenv("HELPDESK_ENV", environment)
    monkeypatch.delenv("RENDER", raising=False)
    monkeypatch.setenv("HELPDESK_N8N_WEBHOOK", url)
    monkeypatch.setenv("HELPDESK_N8N_TOKEN", "test-only")
    post = Mock()
    monkeypatch.setattr(notifications.httpx, "post", post)

    notifications.notify_ticket({"ticket_id": 1, "version": 1, "event": "ticket.created"})
    assert post.called is allowed


def test_n8n_retry_survives_restart(tmp_path, monkeypatch):
    from httpx import ConnectError, Response
    from sqlalchemy import select

    from helpdesk.database import build_engine
    from helpdesk.models import NotificationDelivery, Ticket
    from helpdesk import notifications

    db_url = f"sqlite:///{(tmp_path / 'retry.sqlite3').as_posix()}"
    application = create_app(db_url)
    monkeypatch.setenv("HELPDESK_N8N_WEBHOOK", "http://127.0.0.1:5678/webhook/helpdesk-ticket")
    monkeypatch.setenv("HELPDESK_N8N_TOKEN", "fixture")
    monkeypatch.setattr(notifications, "time", lambda: 100)
    attempts = []

    def post(url, **kwargs):
        attempts.append(kwargs["json"])
        if len(attempts) == 1:
            raise ConnectError("temporary outage")
        return Response(202, json={"event_id": "1:1:ticket.created"}, request=notifications.httpx.Request("POST", url))

    monkeypatch.setattr(notifications.httpx, "post", post)
    with TestClient(application, follow_redirects=False) as client:
        with Session(application.state.engine) as db:
            db.add(User(username="retry-user", name="Retry", role=Role.REQUESTER,
                        password_hash=PASSWORDS.hash(PASSWORD)))
            db.commit()
        assert login(client, "retry-user").status_code == 303
        assert client.post("/tickets", data=ticket_form(client)).status_code == 303
        with Session(application.state.engine) as db:
            assert db.scalar(select(Ticket.id)) is not None
            delivery = db.scalar(select(NotificationDelivery))
            assert not delivery.delivered and delivery.attempts == 1
            assert delivery.available_at > 100

    monkeypatch.setattr(notifications, "time", lambda: 120)
    restarted = build_engine(db_url)
    notifications.deliver_pending(restarted)
    notifications.deliver_pending(restarted)
    with Session(restarted) as db:
        delivery = db.scalar(select(NotificationDelivery))
        assert delivery.delivered and delivery.attempts == 2
    restarted.dispose()
    assert len(attempts) == 2 and attempts[0] == attempts[1]
