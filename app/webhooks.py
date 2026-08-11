import json
import logging
import urllib.request
from datetime import datetime, timezone

from app.config import config
from app.store import Trip

logger = logging.getLogger("little-cab-dummy.webhooks")


def build_webhook_payload(trip: Trip) -> dict:
    """Payload matching the structure Odoo's little_carrier webhook controller
    documents: tripId, tripStatus, time, departmentID, departmentName, and
    Message only for CANCELLED."""
    payload = {
        "tripId": trip.id,
        "tripStatus": trip.status,
        "time": datetime.now(timezone.utc).strftime("%d %b %Y %H:%M:%S"),
        "departmentID": config.department_id,
        "departmentName": config.department_name,
    }
    if trip.status == "CANCELLED":
        payload["Message"] = f";{trip.cancellation_reason or 'Cancelled'};"
    return payload


def send_webhook(trip: Trip) -> None:
    """POST a status webhook to the x-callback URL Odoo sent on request-ride.
    Webhook failures are logged but must never break the dummy server."""
    url = trip.callback_url
    if not url:
        logger.info(
            "trip=%s status=%s: no x-callback URL, skipping webhook",
            trip.id,
            trip.status,
        )
        return

    data = json.dumps(build_webhook_payload(trip)).encode("utf-8")
    request = urllib.request.Request(
        url,
        data=data,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=5) as response:
            logger.info(
                "trip=%s status=%s webhook -> HTTP %s (%s)",
                trip.id,
                trip.status,
                response.status,
                url,
            )
    except Exception as exc:
        logger.error(
            "trip=%s status=%s webhook to %s failed: %s",
            trip.id,
            trip.status,
            url,
            exc,
        )
