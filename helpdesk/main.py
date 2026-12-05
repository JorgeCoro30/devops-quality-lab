from collections import Counter
from contextlib import asynccontextmanager
from pathlib import Path
from secrets import token_urlsafe
from typing import Annotated
import os

from fastapi import BackgroundTasks, Depends, FastAPI, Form, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from sqlalchemy import create_engine, event, or_, select
from sqlalchemy.orm import Session, joinedload
from sqlalchemy.orm.exc import StaleDataError

from .models import Base, Category, LoginSession, Priority, Role, Status, Ticket, TicketEvent, User
from .notifications import notify_ticket, ticket_payload
from .security import (
    DUMMY_HASH, LOGIN_COOKIE, PASSWORDS, SESSION_COOKIE, SESSION_SECONDS,
    csrf_token, current_session, start_session, valid_csrf,
)

ROOT = Path(__file__).resolve().parent
TEMPLATES = Jinja2Templates(directory=ROOT / "templates")
TRANSITIONS = {
    Status.OPEN: (),
    Status.ASSIGNED: (Status.IN_PROGRESS,),
    Status.IN_PROGRESS: (Status.RESOLVED,),
    Status.RESOLVED: (Status.CLOSED,),
    Status.CLOSED: (),
}


def create_app(database_url: str | None = None, secure_cookies: bool | None = None) -> FastAPI:
    engine = create_engine(database_url or os.getenv("HELPDESK_DB_URL", "sqlite:///helpdesk.sqlite3"))
    if engine.dialect.name == "sqlite":
        @event.listens_for(engine, "connect")
        def enable_foreign_keys(connection, _):
            connection.execute("PRAGMA foreign_keys=ON")

    @asynccontextmanager
    async def lifespan(_):
        Base.metadata.create_all(engine)
        try:
            yield
        finally:
            engine.dispose()

    app = FastAPI(title="Mesa de Ayuda TIC", lifespan=lifespan)
    app.state.engine = engine
    app.mount("/static", StaticFiles(directory=ROOT / "static"), name="static")
    secure = secure_cookies if secure_cookies is not None else os.getenv("HELPDESK_SECURE_COOKIES") == "1"

    @app.exception_handler(RequestValidationError)
    async def invalid_form(_, __):
        return JSONResponse({"detail": "Revisa los campos de la solicitud."}, status_code=422)

    def render(request, page, status_code=200, **context):
        response = TEMPLATES.TemplateResponse(request, page, context, status_code=status_code)
        response.headers["Cache-Control"] = "no-store"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        return response

    def database():
        with Session(engine, expire_on_commit=False) as db:
            yield db

    Db = Annotated[Session, Depends(database)]

    def signed_in(request: Request, db: Db):
        session = current_session(db, request.cookies.get(SESSION_COOKIE))
        if session is None:
            raise HTTPException(303, headers={"Location": "/login"})
        return session

    def check_csrf(request, submitted, cookie=SESSION_COOKIE):
        if not valid_csrf(request.cookies.get(cookie), submitted):
            raise HTTPException(403, "La solicitud no es válida. Recarga la página.")

    def session_context(request, login):
        return {"user": login.user, "csrf": csrf_token(request.cookies[SESSION_COOKIE])}

    def visible_tickets(user):
        query = select(Ticket).options(joinedload(Ticket.requester), joinedload(Ticket.technician))
        if user.role == Role.REQUESTER:
            return query.where(Ticket.requester_id == user.id)
        if user.role == Role.TECH:
            return query.where(or_(Ticket.technician_id == user.id, Ticket.requester_id == user.id))
        return query

    def get_ticket(db, user, ticket_id):
        ticket = db.scalar(visible_tickets(user).where(Ticket.id == ticket_id))
        if ticket is None:
            raise HTTPException(404, "Solicitud no encontrada.")
        return ticket

    def record(db, ticket, user, summary):
        db.add(TicketEvent(ticket_id=ticket.id, author_id=user.id, summary=summary))

    def commit_update(db):
        try:
            db.commit()
        except StaleDataError:
            db.rollback()
            raise HTTPException(409, "La solicitud cambió. Recarga la página y vuelve a intentarlo.") from None

    def allowed_states(ticket, user):
        if user.role == Role.ADMIN:
            return TRANSITIONS[ticket.status]
        if user.role == Role.TECH and ticket.technician_id == user.id and ticket.status != Status.RESOLVED:
            return TRANSITIONS[ticket.status]
        return ()

    def login_page(request, error=None, status_code=200):
        nonce = request.cookies.get(LOGIN_COOKIE) or token_urlsafe(32)
        response = render(request, "login.html", status_code, error=error, csrf=csrf_token(nonce))
        response.set_cookie(LOGIN_COOKIE, nonce, max_age=600, httponly=True, secure=secure, samesite="strict")
        return response

    @app.get("/login")
    def login_form(request: Request, db: Db):
        if current_session(db, request.cookies.get(SESSION_COOKIE)):
            return RedirectResponse("/", 303)
        return login_page(request)

    @app.post("/login")
    def login(request: Request, db: Db, username: Annotated[str, Form(max_length=64)],
              password: Annotated[str, Form(max_length=256)], csrf: Annotated[str, Form()]):
        check_csrf(request, csrf, LOGIN_COOKIE)
        user = db.scalar(select(User).where(User.username == username.strip().lower()))
        if not PASSWORDS.verify(password, user.password_hash if user else DUMMY_HASH) or not user:
            return login_page(request, "Usuario o contraseña incorrectos.", 401)
        token = start_session(db, user.id, request.cookies.get(SESSION_COOKIE))
        response = RedirectResponse("/", 303)
        response.delete_cookie(LOGIN_COOKIE, secure=secure, httponly=True, samesite="strict")
        response.set_cookie(SESSION_COOKIE, token, max_age=SESSION_SECONDS, httponly=True,
                            secure=secure, samesite="strict")
        return response

    Active = Annotated[LoginSession, Depends(signed_in)]

    @app.post("/logout")
    def logout(request: Request, db: Db, active: Active, csrf: Annotated[str, Form()]):
        check_csrf(request, csrf)
        db.delete(active)
        db.commit()
        response = RedirectResponse("/login", 303)
        response.delete_cookie(SESSION_COOKIE, secure=secure, httponly=True, samesite="strict")
        return response

    @app.get("/")
    def dashboard(request: Request, db: Db, active: Active, status: Status | None = None):
        tickets = db.scalars(visible_tickets(active.user).order_by(Ticket.id.desc())).all()
        counts = Counter(ticket.status for ticket in tickets)
        filtered = [ticket for ticket in tickets if status is None or ticket.status == status]
        return render(request, "dashboard.html", **session_context(request, active),
                      tickets=filtered, counts=counts, statuses=Status, selected=status)

    @app.get("/tickets/new")
    def new_ticket(request: Request, active: Active):
        return render(request, "new.html", **session_context(request, active),
                      categories=Category, priorities=Priority, fields={}, error=None)

    @app.post("/tickets")
    def create_ticket(request: Request, db: Db, active: Active, tasks: BackgroundTasks, csrf: Annotated[str, Form()],
                      title: Annotated[str, Form(max_length=120)],
                      description: Annotated[str, Form(max_length=4000)],
                      category: Annotated[Category, Form()], priority: Annotated[Priority, Form()]):
        check_csrf(request, csrf)
        title, description = title.strip(), description.strip()
        if len(title) < 5 or len(description) < 10:
            return render(request, "new.html", 422, **session_context(request, active),
                          categories=Category, priorities=Priority,
                          fields=dict(title=title, description=description, category=category, priority=priority),
                          error="Escribe al menos 5 caracteres en el asunto y 10 en la descripción.")
        ticket = Ticket(title=title, description=description, category=category, priority=priority,
                        status=Status.OPEN, requester_id=active.user_id)
        db.add(ticket)
        db.flush()
        record(db, ticket, active.user, "Solicitud registrada.")
        db.commit()
        tasks.add_task(notify_ticket, ticket_payload("ticket.created", ticket))
        return RedirectResponse(f"/tickets/{ticket.id}", 303)

    @app.get("/tickets/{ticket_id}")
    def ticket_detail(request: Request, db: Db, active: Active, ticket_id: int):
        ticket = get_ticket(db, active.user, ticket_id)
        can_assign = active.user.role == Role.ADMIN and ticket.status in (Status.OPEN, Status.ASSIGNED)
        technicians = db.scalars(select(User).where(User.role == Role.TECH).order_by(User.name)).all() if can_assign else []
        return render(request, "detail.html", **session_context(request, active), ticket=ticket,
                      can_assign=can_assign, technicians=technicians, states=allowed_states(ticket, active.user))

    @app.post("/tickets/{ticket_id}/assign")
    def assign(request: Request, db: Db, active: Active, tasks: BackgroundTasks, ticket_id: int,
               csrf: Annotated[str, Form()], technician_id: Annotated[int, Form()]):
        check_csrf(request, csrf)
        if active.user.role != Role.ADMIN:
            raise HTTPException(403, "Solo administración puede asignar solicitudes.")
        ticket = get_ticket(db, active.user, ticket_id)
        if ticket.status not in (Status.OPEN, Status.ASSIGNED):
            raise HTTPException(409, "Solo se pueden asignar solicitudes abiertas o asignadas.")
        technician = db.get(User, technician_id)
        if technician is None or technician.role != Role.TECH:
            raise HTTPException(422, "Selecciona un técnico válido.")
        if ticket.technician_id != technician.id:
            ticket.technician_id = technician.id
            ticket.status = Status.ASSIGNED
            record(db, ticket, active.user, f"Solicitud asignada a {technician.name}.")
            commit_update(db)
            tasks.add_task(notify_ticket, ticket_payload("ticket.assigned", ticket))
        return RedirectResponse(f"/tickets/{ticket.id}", 303)

    @app.post("/tickets/{ticket_id}/status")
    def update_status(request: Request, db: Db, active: Active, tasks: BackgroundTasks, ticket_id: int,
                      csrf: Annotated[str, Form()], status: Annotated[Status, Form()],
                      note: Annotated[str, Form(max_length=1000)] = ""):
        check_csrf(request, csrf)
        ticket = get_ticket(db, active.user, ticket_id)
        if active.user.role != Role.ADMIN and (
            active.user.role != Role.TECH or ticket.technician_id != active.user_id
        ):
            raise HTTPException(403, "Tu rol no puede cambiar este estado.")
        if status not in allowed_states(ticket, active.user):
            raise HTTPException(409, "El cambio de estado no está permitido.")
        summary = f"Estado: {ticket.status} → {status}."
        if note.strip():
            summary += f" {note.strip()}"
        ticket.status = status
        record(db, ticket, active.user, summary)
        commit_update(db)
        tasks.add_task(notify_ticket, ticket_payload("ticket.status_changed", ticket))
        return RedirectResponse(f"/tickets/{ticket.id}", 303)

    return app


app = create_app()
