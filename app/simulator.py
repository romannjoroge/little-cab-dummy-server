import logging
import threading

from app.config import config
from app.store import TERMINAL_STATUSES, Trip
from app.webhooks import send_webhook

logger = logging.getLogger("little-cab-dummy.simulator")

# ACCEPTED is the initial status (set at creation); each entry below is the
# next status and how long to wait before moving to it.
FLOW = [
    ("ARRIVED", config.accepted_ms),
    ("STARTED", config.arrived_ms),
    ("ENDED", config.started_ms),
]


class TripSimulation(threading.Thread):
    """Advances one trip through its lifecycle on a background daemon thread,
    posting a webhook on every status change."""

    def __init__(self, trip: Trip):
        super().__init__(name=f"sim-{trip.id}", daemon=True)
        self.trip = trip
        self.stop_event = threading.Event()

    def run(self) -> None:
        for status, delay_ms in FLOW:
            if self.stop_event.wait(delay_ms / 1000):
                return
            if self.trip.advance(status):
                logger.info("trip=%s -> %s", self.trip.id, status)
                send_webhook(self.trip)
            if self.trip.status in TERMINAL_STATUSES:
                return


_simulations: dict[str, TripSimulation] = {}
_registry_lock = threading.Lock()


def start_trip_simulation(trip: Trip) -> None:
    if not config.simulate_status:
        logger.info("trip=%s simulation disabled (SIMULATE_STATUS=false)", trip.id)
        return
    simulation = TripSimulation(trip)
    with _registry_lock:
        _simulations[trip.id] = simulation
    simulation.start()
    logger.info("trip=%s simulation started", trip.id)


def stop_trip_simulation(trip: Trip) -> None:
    with _registry_lock:
        simulation = _simulations.pop(trip.id, None)
    if simulation:
        simulation.stop_event.set()
