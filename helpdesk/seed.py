"""Provision demo accounts without printing or storing plaintext passwords."""
import argparse
from getpass import getpass
import sys

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from .database import initialize_schema
from .main import app
from .models import Category, LoginSession, Priority, Role, Status, Ticket, TicketEvent, User
from .security import PASSWORDS

ACCOUNTS = {
    "admin": ("Jorge Coro", Role.ADMIN),
    "tecnico": ("Diego Ruiz", Role.TECH),
    "solicitante": ("María López", Role.REQUESTER),
}


def prompt_password(username):
    if not sys.stdin.isatty():
        raise SystemExit("Ejecuta el comando en una terminal interactiva para introducir contraseñas.")
    password = getpass(f"Nueva contraseña temporal para {username}: ")
    if password != getpass("Confirma la contraseña: "):
        raise SystemExit("Las contraseñas no coinciden. No se guardaron cambios.")
    return password


def seed(reset_passwords=(), read_password=prompt_password, *, demo_tickets=True):
    engine = app.state.engine
    initialize_schema(engine)
    with Session(engine) as db:
        users = {
            user.username: user for user in db.scalars(select(User).where(User.username.in_(ACCOUNTS)))
        }
    password_hashes = {}
    for username, (_, role) in ACCOUNTS.items():
        user = users.get(username)
        if user is not None and user.role != role:
            raise SystemExit(f"La cuenta {username} tiene otro rol. No se guardaron cambios.")
        if user is None or username in reset_passwords:
            password = read_password(username)
            if not 12 <= len(password) <= 128 or not password.strip():
                raise SystemExit("Usa una contraseña de 12 a 128 caracteres. No se guardaron cambios.")
            password_hashes[username] = PASSWORDS.hash(password)

    with Session(engine) as db:
        for username, (name, role) in ACCOUNTS.items():
            user = db.scalar(select(User).where(User.username == username).with_for_update())
            if user is None:
                if username not in password_hashes:
                    raise SystemExit("Las cuentas cambiaron durante el proceso. Vuelve a ejecutar el comando.")
                user = User(username=username, role=role, name=name, password_hash=password_hashes[username])
                db.add(user)
            elif user.role != role:
                raise SystemExit(f"La cuenta {username} tiene otro rol. No se guardaron cambios.")
            else:
                user.name = name
                if username in reset_passwords:
                    user.password_hash = password_hashes[username]
                    db.execute(delete(LoginSession).where(LoginSession.user_id == user.id))
            users[username] = user
        db.flush()
        if demo_tickets and len(password_hashes) == len(ACCOUNTS) and db.scalar(select(Ticket.id).limit(1)) is None:
            add_demo_tickets(db, users)
        db.commit()
    print("Cuentas de demostración listas.")


def add_demo_tickets(db, users):
    requester = users["solicitante"]
    technician = users["tecnico"]
    for title, description, category, priority, assigned in (
        ("Intermitencia en la red de oficina", "La conexión se pierde al iniciar videollamadas.",
         Category.NETWORK, Priority.HIGH, False),
        ("Instalación de software de diseño", "Se requiere instalar el software en el equipo de trabajo.",
         Category.SOFTWARE, Priority.NORMAL, True),
    ):
        ticket = Ticket(title=title, description=description, category=category, priority=priority,
                        requester_id=requester.id, technician_id=technician.id if assigned else None,
                        status=Status.ASSIGNED if assigned else Status.OPEN)
        db.add(ticket)
        db.flush()
        db.add(TicketEvent(ticket_id=ticket.id, author_id=requester.id, summary="Solicitud registrada."))
        if assigned:
            db.add(TicketEvent(ticket_id=ticket.id, author_id=users["admin"].id,
                               summary=f"Solicitud asignada a {technician.name}."))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--reset-password", action="append", choices=ACCOUNTS, default=[])
    parser.add_argument("--users-only", action="store_true", help="No cargar solicitudes de demostración.")
    args = parser.parse_args()
    seed(args.reset_password, demo_tickets=not args.users_only)
