import base64
import json
import logging
import secrets
import time
from datetime import datetime, timezone

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from app.config import config
from app.simulator import start_trip_simulation, stop_trip_simulation
from app.store import create_trip, get_estimates, get_trip
from app.webhooks import send_webhook

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s %(message)s",
)
logger = logging.getLogger("little-cab-dummy")

app = FastAPI(title="Little Cab Dummy Server", version="1.0.0")


@app.middleware("http")
async def log_requests(request: Request, call_next):
    start = time.perf_counter()
    body = await _read_body(request)
    response = await call_next(request)
    duration_ms = round((time.perf_counter() - start) * 1000, 1)
    logger.info(
        json.dumps(
            {
                "time": datetime.now(timezone.utc).isoformat(),
                "method": request.method,
                "path": request.url.path,
                "query": dict(request.query_params),
                "body": body,
                "status": response.status_code,
                "duration_ms": duration_ms,
            },
            default=str,
        )
    )
    return response


async def _read_body(request: Request) -> object:
    raw = await request.body()
    # Make sure route handlers can still read the body after we logged it.
    request._body = raw  # type: ignore[attr-defined]
    if not raw:
        return None
    try:
        return json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return raw.decode("utf-8", errors="replace")


def _error(status_code: int, message: str) -> JSONResponse:
    return JSONResponse(status_code=status_code, content={"message": message})


def _check_basic_credentials(request: Request) -> bool:
    auth = request.headers.get("Authorization", "")
    if not auth.startswith("Basic "):
        return False
    try:
        decoded = base64.b64decode(auth[len("Basic "):]).decode("utf-8")
    except Exception:
        return False
    username, _, password = decoded.partition(":")
    return secrets.compare_digest(username, config.username) and secrets.compare_digest(
        password, config.password
    )


def _check_bearer_token(request: Request) -> bool:
    return secrets.compare_digest(
        request.headers.get("Authorization", ""), f"Bearer {config.dummy_token}"
    )


@app.get("/")
def root() -> dict:
    return {
        "service": "little-cab-dummy-server",
        "simulate_status": config.simulate_status,
        "routes": [
            "GET|POST /app/token (Basic Auth)",
            "GET /service/ride/estimate",
            "POST /service/ride/request-ride",
            "GET /service/ride/{trip_id}/status",
            "POST /service/ride/{trip_id}/cancel",
            "GET /trip/track?trip_id=...",
            "POST /_debug/advance/{trip_id}",
        ],
    }


@app.api_route("/app/token", methods=["GET", "POST"])
async def auth(request: Request):
    """Token endpoint. Odoo calls it with Basic Auth (GET) and accepts either
    'token' or 'access_token' in the JSON response."""
    if not _check_basic_credentials(request):
        return _error(401, "Invalid username or password")
    return {
        "token": config.dummy_token,
        "access_token": config.dummy_token,
        "expires_in": 86400,
        "token_type": "Bearer",
    }


@app.get("/service/ride/estimate")
async def estimate(
    request: Request,
    from_latlng: str = "",
    to_latlng: str = "",
    mobile: str = "",
):
    if not _check_bearer_token(request):
        return _error(401, "Unauthorized")
    if not from_latlng or not to_latlng:
        return _error(400, "from_latlng and to_latlng are required")
    return {"estimates": get_estimates(from_latlng, to_latlng)}


@app.post("/service/ride/request-ride")
async def request_ride(request: Request):
    if not _check_bearer_token(request):
        return _error(401, "Unauthorized")
    try:
        body = await request.json()
    except Exception:
        return _error(400, "Invalid JSON body")
    if not isinstance(body, dict):
        return _error(400, "Request body must be a JSON object")

    callback_url = request.headers.get("x-callback", "")
    trip = create_trip(body, callback_url)
    start_trip_simulation(trip)
    logger.info(
        "trip=%s created (vehicle=%s, callback=%s)",
        trip.id,
        trip.vehicle_type,
        callback_url or "none",
    )
    return {
        "tripId": trip.id,
        "tripStatus": trip.status,
        "driver": trip.driver,
        "car": trip.car,
        "trackingUrl": trip.tracking_url,
        "tripCost": trip.trip_cost,
    }


@app.get("/service/ride/{trip_id}/status")
async def trip_status(trip_id: str, request: Request):
    if not _check_bearer_token(request):
        return _error(401, "Unauthorized")
    trip = get_trip(trip_id)
    if not trip:
        return _error(404, "Trip not found")
    return trip.to_details()


@app.post("/service/ride/{trip_id}/cancel")
async def cancel_trip(trip_id: str, request: Request):
    if not _check_bearer_token(request):
        return _error(401, "Unauthorized")
    trip = get_trip(trip_id)
    if not trip:
        return _error(404, "Trip not found")
    if trip.status == "ENDED":
        return _error(400, "Trip has already ended")

    try:
        body = await request.json()
    except Exception:
        body = {}
    reason = body.get("reason", "") if isinstance(body, dict) else ""

    if trip.cancel(reason):
        stop_trip_simulation(trip)
        send_webhook(trip)
        logger.info("trip=%s -> CANCELLED (reason=%s)", trip.id, reason or "none")

    return {
        "tripId": trip.id,
        "tripStatus": "CANCELLED",
        "status": "CANCELLED",
        "message": "",
    }


@app.get("/trip/track")
async def track_trip(request: Request, trip_id: str = ""):
    if not _check_bearer_token(request):
        return _error(401, "Unauthorized")
    trip = get_trip(trip_id)
    if not trip:
        return _error(404, "Trip not found")
    return trip.to_details()


@app.post("/_debug/advance/{trip_id}")
async def debug_advance(trip_id: str, request: Request):
    """Manually move a trip to its next status (and send its webhook) without
    waiting for the simulation timers."""
    trip = get_trip(trip_id)
    if not trip:
        return _error(404, "Trip not found")
    next_status = {"ACCEPTED": "ARRIVED", "ARRIVED": "STARTED", "STARTED": "ENDED"}.get(
        trip.status
    )
    if not next_status:
        return JSONResponse(
            {
                "tripId": trip.id,
                "tripStatus": trip.status,
                "message": "No further status to advance to",
            }
        )
    if trip.advance(next_status):
        send_webhook(trip)
        logger.info("trip=%s advanced to %s (debug)", trip.id, trip.status)
    return {
        "tripId": trip.id,
        "tripStatus": trip.status,
        "message": f"Advanced to {trip.status}",
    }
