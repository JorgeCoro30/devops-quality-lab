"""Preview and rotate the three existing demonstration accounts."""
import argparse
from getpass import GetPassWarning, getpass
import os
import sys
import warnings

from sqlalchemy import delete, select, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from .database import build_engine
from .models import DEMO_ACCOUNTS, LoginSession, User
from .security import PASSWORDS, password_matches


def demo_accounts(db: Session, *, lock: bool = False) -> dict:
    query = select(User).where(User.username.in_(DEMO_ACCOUNTS)).order_by(User.id)
    if lock:
        query = query.with_for_update()
    accounts = {user.username: user for user in db.scalars(query)}
    for username, (name, role) in DEMO_ACCOUNTS.items():
        user = accounts.get(username)
        if user is None or (user.name, user.role) != (name, role):
            raise ValueError(f"La cuenta {username} falta o tiene otra identidad. Operación cancelada.")
    return accounts


def snapshot(accounts: dict) -> dict:
    return {username: (user.id, user.password_hash) for username, user in accounts.items()}


def rotate(db: Session, expected: dict, replacements: dict[str, str]) -> None:
    accounts = demo_accounts(db, lock=True)
    if snapshot(accounts) != expected or replacements.keys() != accounts.keys():
        raise ValueError("Cambió el alcance de la operación. Ejecuta otra vista previa.")
    for username, user in accounts.items():
        user.password_hash = replacements[username]
    db.execute(delete(LoginSession).where(
        LoginSession.user_id.in_([user.id for user in accounts.values()])
    ))
    db.commit()


def ask_password(username: str) -> str:
    with warnings.catch_warnings():
        warnings.simplefilter("error", GetPassWarning)
        password = getpass(f"Nueva contraseña para {username}: ")
        confirmation = getpass("Confirma la contraseña: ")
    if password != confirmation or not 12 <= len(password) <= 128 or not password.strip():
        raise ValueError("Usa de 12 a 128 caracteres y confirma exactamente la contraseña.")
    return password


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true", help="Solicitar contraseñas y aplicar la rotación.")
    options = parser.parse_args()
    if not os.getenv("DATABASE_URL"):
        raise SystemExit("Configura DATABASE_URL en el entorno del proceso.")
    if options.apply and not sys.stdin.isatty():
        raise SystemExit("La rotación requiere una terminal interactiva.")

    engine = None
    try:
        engine = build_engine(production=True)
        with Session(engine) as db:
            database = db.scalar(text("SELECT current_database()"))
            if database != "neondb":
                raise ValueError("La base esperada es neondb. Operación cancelada.")
            accounts = demo_accounts(db)
            target = f"{engine.url.host}/{database}"
            print(f"Destino: {target}")
            for user in accounts.values():
                print(f"  {user.username} · {user.name} · {user.role} · ID {user.id}")
            expected = snapshot(accounts)
        if not options.apply:
            print("Vista previa completada. Usa --apply desde una terminal segura para continuar.")
            return
        if input("Escribe exactamente el destino anterior para confirmar: ").strip() != target:
            raise ValueError("El destino no coincide. Operación cancelada.")
        replacements = {}
        for username, (_, previous_hash) in expected.items():
            password = ask_password(username)
            if password_matches(password, previous_hash) or any(
                password_matches(password, password_hash) for password_hash in replacements.values()
            ):
                raise ValueError("Usa una contraseña nueva y distinta para cada cuenta.")
            replacements[username] = PASSWORDS.hash(password)
            del password
        with Session(engine) as db:
            rotate(db, expected, replacements)
        print("Se actualizaron las contraseñas de las tres cuentas y se cerraron sus sesiones anteriores.")
    except (EOFError, GetPassWarning, KeyboardInterrupt):
        raise SystemExit("Entrada segura cancelada. No se aplicó la rotación.") from None
    except SQLAlchemyError:
        raise SystemExit("No se confirmó la rotación. Comprueba el estado antes de reintentar.") from None
    except (RuntimeError, ValueError) as error:
        raise SystemExit(str(error)) from None
    finally:
        if engine is not None:
            engine.dispose()


if __name__ == "__main__":
    main()
