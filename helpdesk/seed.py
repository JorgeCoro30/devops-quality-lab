"""Create local demo accounts. Run with python -m helpdesk.seed."""
from secrets import token_urlsafe

from sqlalchemy import select
from sqlalchemy.orm import Session

from .main import app
from .models import Base, Category, Priority, Role, Status, Ticket, TicketEvent, User
from .security import PASSWORDS

ACCOUNTS = {
    "admin": ("Ana Rivera", Role.ADMIN),
    "tecnico": ("Diego Ruiz", Role.TECH),
    "solicitante": ("Lucía Torres", Role.REQUESTER),
}


def seed():
    engine = app.state.engine
    Base.metadata.create_all(engine)
    credentials = {}
    with Session(engine) as db:
        users = {}
        for username, (name, role) in ACCOUNTS.items():
            user = db.scalar(select(User).where(User.username == username))
            if user is not None and user.role != role:
                raise SystemExit(f"El usuario {username} ya existe con otro rol.")
            if user is None:
                password = token_urlsafe(12)
                credentials[username] = password
                user = User(username=username, name=name, role=role, password_hash=PASSWORDS.hash(password))
                db.add(user)
            users[username] = user
        db.flush()
        if credentials and db.scalar(select(Ticket.id).limit(1)) is None:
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
        db.commit()
    for username, password in credentials.items():
        print(f"{username}: {password}")
    if not credentials:
        print("Las cuentas de demostración ya existen.")


if __name__ == "__main__":
    seed()
