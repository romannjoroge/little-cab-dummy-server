import os
from pathlib import Path

try:
    from dotenv import load_dotenv
except ImportError:
    # python-dotenv is optional: the server still works with plain
    # environment variables when it is not installed.
    load_dotenv = None

# Load .env from the project root regardless of the current working directory.
_BASE_DIR = Path(__file__).resolve().parent.parent
if load_dotenv is not None:
    load_dotenv(_BASE_DIR / ".env")


def _positive_int(name: str, fallback: int) -> int:
    try:
        value = int(os.getenv(name, ""))
    except (TypeError, ValueError):
        return fallback
    return value if value > 0 else fallback


class Config:
    port: int = _positive_int("PORT", 3001)

    # Credentials Odoo uses on the Basic Auth token step.
    username: str = os.getenv("LITTLE_USERNAME", "test_user")
    password: str = os.getenv("LITTLE_PASSWORD", "test_pass")

    # Token issued by /app/token and required on every other endpoint.
    dummy_token: str = os.getenv("DUMMY_TOKEN", "dummy_access_token")

    # Whether trips auto-advance and POST webhooks to the x-callback URL.
    simulate_status: bool = (
        os.getenv("SIMULATE_STATUS", "true").strip().lower()
        in ("1", "true", "yes", "on")
    )

    # Status timing in milliseconds: ACCEPTED -> ARRIVED -> STARTED -> ENDED.
    accepted_ms: int = _positive_int("ACCEPTED_MS", 10_000)
    arrived_ms: int = _positive_int("ARRIVED_MS", 10_000)
    started_ms: int = _positive_int("STARTED_MS", 20_000)

    # Values included in webhook payloads.
    department_id: str = os.getenv("DEPARTMENT_ID", "dummy-dept-id")
    department_name: str = os.getenv("DEPARTMENT_NAME", "Dummy Department")


config = Config()
