import re
from time import time

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import update
from sqlalchemy.orm import Session

from helpdesk.main import create_app
from helpdesk.models import LoginSession, Role, User
from helpdesk.security import PASSWORDS, SESSION_COOKIE

PASSWORD = "isolated-test-password"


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
        return httpx.Response(202, request=httpx.Request("POST", url))

    monkeypatch.setattr(notifications.httpx, "post", receive)
    assert login(client, "requester").status_code == 303
    assert client.post("/tickets", data=ticket_form(client)).status_code == 303
    assert captured == [(
        "http://127.0.0.1:5678/webhook/helpdesk-ticket",
        {"event": "ticket.created", "ticket_id": 1, "status": "abierto", "version": 1},
        {"X-Helpdesk-Token": "local-test-token"},
        3,
    )]


def test_demo_seed_is_idempotent(tmp_path, monkeypatch, capsys):
    from sqlalchemy import func, select

    from helpdesk import seed
    from helpdesk.models import Ticket

    demo = create_app(f"sqlite:///{(tmp_path / 'demo.sqlite3').as_posix()}")
    monkeypatch.setattr(seed, "app", demo)
    seed.seed()
    credentials = dict(line.split(": ", 1) for line in capsys.readouterr().out.splitlines())
    assert set(credentials) == {"admin", "tecnico", "solicitante"}
    with TestClient(demo, follow_redirects=False) as client:
        assert login(client, "admin", credentials["admin"]).status_code == 303
        seed.seed()
        assert "ya existen" in capsys.readouterr().out
        with Session(demo.state.engine) as db:
            assert db.scalar(select(func.count()).select_from(Ticket)) == 2
