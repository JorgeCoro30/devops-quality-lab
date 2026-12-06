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
        endpoint = httpx.URL(url)
        production = os.getenv("HELPDESK_ENV") == "production" or os.getenv("RENDER") == "true"
        if not endpoint.host or endpoint.scheme not in {"http", "https"} or endpoint.userinfo:
            raise httpx.InvalidURL("Endpoint de n8n inválido.")
        if production and endpoint.scheme != "https":
            raise httpx.InvalidURL("El endpoint de n8n requiere HTTPS en producción.")
        response = httpx.post(url, json=payload, headers={"X-Helpdesk-Token": token}, timeout=3)
        response.raise_for_status()
    except (httpx.HTTPError, httpx.InvalidURL):
        LOGGER.warning("No se pudo notificar el ticket %s a n8n.", payload["ticket_id"])
