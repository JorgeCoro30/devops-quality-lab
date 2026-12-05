import logging
import os

import httpx

from .models import Ticket

LOGGER = logging.getLogger(__name__)


def ticket_payload(event: str, ticket: Ticket) -> dict:
    return {"event": event, "ticket_id": ticket.id, "status": ticket.status, "version": ticket.version}


def notify_ticket(payload: dict) -> None:
    url = os.getenv("HELPDESK_N8N_WEBHOOK")
    token = os.getenv("HELPDESK_N8N_TOKEN")
    if not url or not token:
        return
    try:
        response = httpx.post(url, json=payload, headers={"X-Helpdesk-Token": token}, timeout=3)
        response.raise_for_status()
    except (httpx.HTTPError, httpx.InvalidURL):
        LOGGER.warning("No se pudo notificar el ticket %s a n8n.", payload["ticket_id"])
