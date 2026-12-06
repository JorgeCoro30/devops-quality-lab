from asyncio import Event, to_thread, wait_for
import json
import logging
import os
from time import time

import httpx
from sqlalchemy import select, update
from sqlalchemy.engine import Engine
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from .models import NotificationDelivery, Ticket

LOGGER = logging.getLogger(__name__)


def ticket_payload(event: str, ticket: Ticket) -> dict:
    return {"event": event, "ticket_id": ticket.id, "status": ticket.status, "version": ticket.version}


def notify_ticket(payload: dict) -> bool:
    url = os.getenv("HELPDESK_N8N_WEBHOOK")
    token = os.getenv("HELPDESK_N8N_TOKEN")
    if not url or not token:
        return False
    try:
        endpoint = httpx.URL(url)
        production = os.getenv("HELPDESK_ENV") == "production" or os.getenv("RENDER") == "true"
        if not endpoint.host or endpoint.scheme not in {"http", "https"} or endpoint.userinfo:
            raise httpx.InvalidURL("Endpoint de n8n inválido.")
        if production and endpoint.scheme != "https":
            raise httpx.InvalidURL("El endpoint de n8n requiere HTTPS en producción.")
        response = httpx.post(url, json=payload, headers={"X-Helpdesk-Token": token}, timeout=3)
        response.raise_for_status()
        event_id = f"{payload['ticket_id']}:{payload['version']}:{payload['event']}"
        acknowledgment = response.json()
        return response.status_code == 202 and isinstance(acknowledgment, dict) and acknowledgment.get("event_id") == event_id
    except (httpx.HTTPError, httpx.InvalidURL, ValueError):
        LOGGER.warning("No se pudo notificar el ticket %s a n8n.", payload["ticket_id"])
        return False


def queue_notification(db: Session, event: str, ticket: Ticket) -> NotificationDelivery:
    delivery = NotificationDelivery(payload=json.dumps(ticket_payload(event, ticket)), available_at=int(time()))
    db.add(delivery)
    return delivery


def dispatch(engine: Engine, delivery_id: int | None = None) -> None:
    if not os.getenv("HELPDESK_N8N_WEBHOOK") or not os.getenv("HELPDESK_N8N_TOKEN"):
        return
    now = int(time())
    due = NotificationDelivery.delivered.is_(False), NotificationDelivery.available_at <= now
    with Session(engine) as db:
        query = select(NotificationDelivery).where(*due)
        if delivery_id is not None:
            query = query.where(NotificationDelivery.id == delivery_id)
        delivery = db.scalar(query.order_by(NotificationDelivery.available_at, NotificationDelivery.id).limit(1))
        if delivery is None:
            return
        delivery_id = delivery.id
        attempt = delivery.attempts + 1
        payload = json.loads(delivery.payload)
        lease = now + 60
        locked = db.execute(
            update(NotificationDelivery).where(NotificationDelivery.id == delivery_id, *due)
            .values(available_at=lease, attempts=attempt)
        )
        db.commit()
        if locked.rowcount != 1:
            return

    delivered = notify_ticket(payload)
    retry_at = int(time()) + min(300, 5 * (2 ** min(attempt - 1, 6)))
    with Session(engine) as db:
        db.execute(
            update(NotificationDelivery)
            .where(NotificationDelivery.id == delivery_id, NotificationDelivery.available_at == lease)
            .values(delivered=delivered, available_at=retry_at)
        )
        db.commit()


def deliver_pending(engine: Engine, delivery_id: int | None = None) -> None:
    try:
        dispatch(engine, delivery_id)
    except SQLAlchemyError:
        LOGGER.warning("No se pudo acceder a la cola de notificaciones de n8n.")


async def delivery_loop(engine: Engine, stop: Event) -> None:
    while not stop.is_set():
        await to_thread(deliver_pending, engine)
        try:
            await wait_for(stop.wait(), timeout=5)
        except TimeoutError:
            continue
