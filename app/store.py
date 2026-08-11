import random
import threading
import uuid
from datetime import datetime, timezone

from app.config import config


# (code, base price in KES, duration string) - mirrors the vehicle types Odoo
# exposes on the delivery carrier.
VEHICLES = [
    ("BASIC", 250, "15-20 Mins"),
    ("LITTLEBODA", 150, "10-15 Mins"),
    ("PARCELS", 300, "20-30 Mins"),
    ("DELIVERIES", 350, "20-30 Mins"),
    ("COMFORT", 500, "15-20 Mins"),
    ("LADYBUG", 600, "15-20 Mins"),
    ("COMFORT+", 700, "15-20 Mins"),
    ("GOODS", 800, "30-45 Mins"),
    ("TESTING", 270, "15-20 Mins"),
]
VEHICLE_PRICES = {code: base for code, base, _ in VEHICLES}

STATUS_DESCRIPTIONS = {
    "ACCEPTED": "Trip accepted, waiting for driver",
    "ARRIVED": "Driver has arrived at pickup",
    "STARTED": "In transit to dropoff",
    "ENDED": "Delivered",
    "CANCELLED": "Cancelled",
}

TERMINAL_STATUSES = {"ENDED", "CANCELLED", "CANCELED"}


def get_estimates(from_latlng: str, to_latlng: str) -> list[dict]:
    """Return a deterministic (per-route) list of dummy vehicle estimates.

    Odoo expects each item to have 'vehicle', 'estimate' (a "270 - 285" style
    string) and 'duration'.
    """
    rng = random.Random(f"{from_latlng}|{to_latlng}")
    estimates = []
    for code, base, duration in VEHICLES:
        low = base + rng.randint(0, 40)
        high = low + 15
        estimates.append({
            "vehicle": code,
            "estimate": f"{low} - {high}",
            "duration": duration,
        })
    return estimates


class Trip:
    """In-memory dummy trip. All data lives only in this process."""

    def __init__(self, body: dict, callback_url: str = ""):
        self.id = str(uuid.uuid4()).upper()
        self.body = body
        self.callback_url = callback_url
        self.status = "ACCEPTED"
        self.cancellation_reason = None
        self.created_at = datetime.now(timezone.utc)
        self.updated_at = self.created_at
        self.started_on = None
        self.ended_on = None
        self._lock = threading.Lock()

        rider = body.get("rider") or {}
        vehicle = body.get("vehicle") or {}
        details = vehicle.get("details") or {}
        pick_up = body.get("pickUp") or {}
        drop_off = body.get("dropOff") or {}

        self.vehicle_type = vehicle.get("type") or "TESTING"
        self.trip_cost = float(VEHICLE_PRICES.get(self.vehicle_type, 300))

        self.pickup = {
            "name": rider.get("name") or "Dummy Rider",
            "phone": rider.get("mobileNumber") or "0712345678",
            "address": pick_up.get("address") or "Dummy Pickup Address",
        }
        self.dropoff = {
            "name": details.get("recipientName") or "Dummy Recipient",
            "phone": details.get("recipientMobile") or "0722345678",
            "address": (
                details.get("recipientAddress")
                or drop_off.get("address")
                or "Dummy Dropoff Address"
            ),
        }

        # Fixed dummy driver/car, matching the shape Odoo parses after booking.
        self.driver = {"name": "Dummy Driver", "mobile": "0712345678", "time": "5"}
        self.car = {"model": "Toyota Vitz", "plate": "KAA 123A", "color": "White"}

        # OTP codes surfaced on the Odoo delivery details wizard.
        otp_rng = random.Random(self.id)
        self.otp = {
            "parking": f"{otp_rng.randint(0, 9999):04d}",
            "startTrip": f"{otp_rng.randint(0, 9999):04d}",
            "endTrip": f"{otp_rng.randint(0, 9999):04d}",
        }

    def advance(self, status: str) -> bool:
        """Move to the next status; returns True if the status changed."""
        with self._lock:
            if self.status in TERMINAL_STATUSES or status == self.status:
                return False
            self.status = status
            self.updated_at = datetime.now(timezone.utc)
            if status == "STARTED" and not self.started_on:
                self.started_on = self.updated_at
            if status == "ENDED":
                self.ended_on = self.updated_at
            return True

    def cancel(self, reason: str = "") -> bool:
        with self._lock:
            if self.status in TERMINAL_STATUSES:
                return False
            self.status = "CANCELLED"
            self.cancellation_reason = reason or "Cancelled"
            self.updated_at = datetime.now(timezone.utc)
            return True

    @property
    def tracking_url(self) -> str:
        return f"http://localhost:{config.port}/tracking/{self.id}"

    def to_details(self) -> dict:
        """Full trip details in the shape Odoo's _populate_from_little_details
        expects (tripStatus, driver, vehicle, pickup/dropoff locations,
        payment, metrics.otp, ...)."""
        return {
            "tripId": self.id,
            "tripStatus": self.status,
            "status_description": STATUS_DESCRIPTIONS.get(self.status, self.status),
            "tripCost": self.trip_cost,
            "payment": {"amount": self.trip_cost, "currency": "KES"},
            "currency": "KES",
            "created_at": _iso(self.created_at),
            "startedOn": _iso(self.started_on),
            "updated_at": _iso(self.updated_at),
            "endedOn": _iso(self.ended_on),
            "driver": {"name": self.driver["name"], "mobile": self.driver["mobile"]},
            "vehicle": {
                "type": self.vehicle_type,
                "meta": {
                    "make": "Toyota",
                    "model": "Vitz",
                    "color": "White",
                    "licensePlate": "KAA 123A",
                },
            },
            "pickup_location": {"initial": self.pickup, "actual": self.pickup},
            "dropoff_location": {"initial": self.dropoff, "actual": self.dropoff},
            "metrics": {"otp": self.otp},
            "trackingUrl": self.tracking_url,
            "cancellation_reason": self.cancellation_reason,
        }


def _iso(dt: datetime | None) -> str | None:
    if not dt:
        return None
    return dt.isoformat().replace("+00:00", "Z")


_trips: dict[str, Trip] = {}
_lock = threading.Lock()


def create_trip(body: dict, callback_url: str = "") -> Trip:
    with _lock:
        trip = Trip(body, callback_url)
        _trips[trip.id] = trip
        return trip


def get_trip(trip_id: str) -> Trip | None:
    trip_id = (trip_id or "").upper()
    with _lock:
        for key, trip in _trips.items():
            if key.upper() == trip_id:
                return trip
    return None
