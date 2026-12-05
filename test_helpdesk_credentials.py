from secrets import token_urlsafe

import pytest
from sqlalchemy import event, select
from sqlalchemy.orm import Session

from helpdesk import credentials
from helpdesk.database import build_engine, initialize_schema
from helpdesk.models import (
    DEMO_ACCOUNTS, Category, LoginSession, Priority, Role, Ticket, TicketEvent, User,
)
from helpdesk.security import PASSWORDS, password_matches


@pytest.fixture
def store(tmp_path):
    engine = build_engine(f"sqlite:///{(tmp_path / 'credentials.sqlite3').as_posix()}")

    @event.listens_for(engine, "connect")
    def add_database_function(connection, _):
        connection.create_function("current_database", 0, lambda: "neondb")

    initialize_schema(engine)
    initial = PASSWORDS.hash(token_urlsafe(18))
    with Session(engine) as db:
        for username, (name, role) in DEMO_ACCOUNTS.items():
            db.add(User(username=username, name=name, role=role, password_hash=initial))
        db.add(User(username="other", name="Otra persona", role=Role.REQUESTER, password_hash=initial))
        db.flush()
        for user in db.scalars(select(User)):
            db.add(LoginSession(token_hash=user.username, user_id=user.id, expires_at=1))
        requester = db.scalar(select(User).where(User.username == "solicitante"))
        ticket = Ticket(title="Ticket original", description="Datos que se conservan.",
                        category=Category.ACCESS, priority=Priority.NORMAL, requester_id=requester.id)
        db.add(ticket)
        db.flush()
        db.add(TicketEvent(ticket_id=ticket.id, author_id=requester.id, summary="Historial original"))
        db.commit()
    yield engine, initial
    engine.dispose()


def test_preview_has_no_writes(store, monkeypatch, capsys):
    engine, initial = store
    monkeypatch.setenv("DATABASE_URL", "postgresql://example.invalid/neondb")
    monkeypatch.setattr(credentials, "build_engine", lambda **_: engine)
    monkeypatch.setattr(credentials.sys, "argv", ["credentials"])
    monkeypatch.setattr(credentials, "ask_password", lambda _: pytest.fail("No debe pedir contraseña."))
    credentials.main()
    output = capsys.readouterr().out
    assert all(name in output for name, _ in DEMO_ACCOUNTS.values())
    assert initial not in output
    with Session(engine) as db:
        assert all(user.password_hash == initial for user in db.scalars(select(User)))
        assert len(list(db.scalars(select(LoginSession)))) == 4


def test_interactive_rotation_affects_only_demo_accounts(store, monkeypatch, capsys):
    engine, initial = store
    values = {username: token_urlsafe(18) for username in DEMO_ACCOUNTS}
    ordered = iter(value for username in DEMO_ACCOUNTS for value in (values[username], values[username]))
    monkeypatch.setenv("DATABASE_URL", "postgresql://example.invalid/neondb")
    monkeypatch.setattr(credentials, "build_engine", lambda **_: engine)
    monkeypatch.setattr(credentials.sys, "argv", ["credentials", "--apply"])
    monkeypatch.setattr(credentials.sys.stdin, "isatty", lambda: True)
    monkeypatch.setattr("builtins.input", lambda _: "None/neondb")
    monkeypatch.setattr(credentials, "getpass", lambda _: next(ordered))
    credentials.main()
    output = capsys.readouterr().out
    assert all(value not in output for value in values.values())

    with Session(engine) as db:
        for user in credentials.demo_accounts(db).values():
            assert user.password_hash.startswith("$argon2id$")
            assert password_matches(values[user.username], user.password_hash)
        assert db.scalar(select(User).where(User.username == "other")).password_hash == initial
        assert list(db.scalars(select(LoginSession.token_hash))) == ["other"]
        assert db.scalar(select(Ticket.title)) == "Ticket original"
        assert db.scalar(select(TicketEvent.summary)) == "Historial original"


def test_stale_snapshot_or_wrong_role_aborts(store):
    engine, initial = store
    with Session(engine) as db:
        expected = credentials.snapshot(credentials.demo_accounts(db))
        replacements = {username: initial for username in DEMO_ACCOUNTS}
        first = db.scalar(select(User).where(User.username == "admin"))
        first.password_hash = PASSWORDS.hash(token_urlsafe(18))
        db.commit()
        with pytest.raises(ValueError, match="Cambió el alcance"):
            credentials.rotate(db, expected, replacements)
        first.role = Role.REQUESTER
        db.commit()
        with pytest.raises(ValueError, match="otra identidad"):
            credentials.rotate(db, expected, replacements)
        assert len(list(db.scalars(select(LoginSession)))) == 4
        assert db.scalar(select(TicketEvent.summary)) == "Historial original"


def test_password_confirmation_is_required(monkeypatch):
    values = iter((token_urlsafe(18), token_urlsafe(18)))
    monkeypatch.setattr(credentials, "getpass", lambda _: next(values))
    with pytest.raises(ValueError, match="confirma exactamente"):
        credentials.ask_password("admin")
