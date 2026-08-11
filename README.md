# Little Cab Dummy Server

A small dummy Little Cab delivery API built with FastAPI for testing the
[`little_carrier`](C:\Odoo\janibeauty\custom\little_carrier) Odoo integration.
All data lives in memory, so the server resets on restart. It calls no real
Little Cab APIs and only mimics the endpoints Odoo uses.

## Requirements

- Python 3.10+

Install dependencies:

```bash
pip install -r requirements.txt
```

## Quick start

```bash
python run.py
```

The server listens on `http://localhost:3001` by default (change `PORT` in
`.env`). For auto-reload during development:

```bash
uvicorn app.main:app --reload
```

## Configuring the Odoo carrier

On the Little Cab delivery carrier in Odoo, point the URL fields at the dummy
server:

| Odoo field | Value |
| --- | --- |
| `little_auth_url` | `http://localhost:3001/app/token` |
| `little_cab_base_url` | `http://localhost:3001` |
| `little_cab_username` | `test_user` (or `LITTLE_USERNAME` in `.env`) |
| `little_cab_password` | `test_pass` (or `LITTLE_PASSWORD` in `.env`) |
| `little_cab_x_callback_url` | your Odoo webhook, e.g. `http://<odoo>/api/little_carrier/webhook?db=<db>` |

The dummy server reads the `x-callback` header Odoo sends on
`request-ride` and posts trip status webhooks back to that URL.

## Endpoints

| Method | Path | Behavior |
| --- | --- | --- |
| GET/POST | `/app/token` | Basic Auth check; returns `{token, access_token, expires_in, token_type}` or `401`. |
| GET | `/service/ride/estimate` | Query params `from_latlng`, `to_latlng`, `mobile`; returns `{estimates: [{vehicle, estimate, duration}]}` for all vehicle types. |
| POST | `/service/ride/request-ride` | Accepts the Book Ride V2 JSON payload plus the `x-callback` header; returns `{tripId, tripStatus, driver, car, trackingUrl, tripCost}`. |
| GET | `/service/ride/{trip_id}/status` | Returns full trip details (`tripStatus`, driver, vehicle, pickup/dropoff, payment, OTP codes) or `404 {"message": "Trip not found"}`. |
| POST | `/service/ride/{trip_id}/cancel` | JSON `{reason}`; cancels the trip, returns `{tripId, tripStatus, status, message}`. |
| GET | `/trip/track` | Query param `trip_id`; same trip details as status (legacy endpoint). |
| POST | `/_debug/advance/{trip_id}` | Instantly moves a trip to its next status and sends the webhook (handy for testing without waiting). |

All endpoints except `/app/token` require `Authorization: Bearer
dummy_access_token` (or `DUMMY_TOKEN` in `.env`). All request bodies are JSON.

Example flow:

```bash
# 1. Get a token
curl http://localhost:3001/app/token -u test_user:test_pass

# 2. Get a price estimate
curl "http://localhost:3001/service/ride/estimate?from_latlng=-1.25228,36.803294&to_latlng=-1.286389,36.817223&mobile=254712345678" \
  -H "Authorization: Bearer dummy_access_token"

# 3. Book a ride
curl -X POST http://localhost:3001/service/ride/request-ride \
  -H "Authorization: Bearer dummy_access_token" \
  -H "Content-Type: application/json" \
  -H "x-callback: http://localhost:8069/api/little_carrier/webhook?db=janibeauty" \
  -d '{"type":"CORPORATE","rider":{"mobileNumber":"254712345678","name":"Test Rider","email":"rider@test.com"},"vehicle":{"type":"TESTING","details":{"recipientName":"Recipient","recipientMobile":"254723456789","recipientAddress":"Nairobi"}},"pickUp":{"latlng":"-1.25228,36.803294","address":"Village Market"},"dropOff":{"latlng":"-1.286389,36.817223","address":"Westlands"},"dropOffs":[],"corporate":{"corporateId":"1234567890123"}}'
```

## Trip simulation & webhooks

Every booked trip starts in `ACCEPTED` and auto-advances on a background
thread:

`ACCEPTED -> ARRIVED -> STARTED -> ENDED`

Each change (except the initial `ACCEPTED`) posts a Little Cab style webhook to
the `x-callback` URL, e.g.:

```json
{
  "tripId": "0A9EE12B-...",
  "tripStatus": "ARRIVED",
  "time": "11 Aug 2026 09:00:00",
  "departmentID": "dummy-dept-id",
  "departmentName": "Dummy Department"
}
```

`CANCELLED` webhooks include `"Message": ";reason;"` (Odoo strips the
surrounding semicolons). Cancelling a trip stops its simulation.

Timing is controlled in `.env`:

| Variable | Default | Purpose |
| --- | --- | --- |
| `PORT` | `3001` | Listen port |
| `LITTLE_USERNAME` / `LITTLE_PASSWORD` | `test_user` / `test_pass` | Basic Auth credentials for `/app/token` |
| `DUMMY_TOKEN` | `dummy_access_token` | Bearer token required on API endpoints |
| `SIMULATE_STATUS` | `true` | Set `false` to keep trips in `ACCEPTED` (use `/_debug/advance` to move them) |
| `ACCEPTED_MS` / `ARRIVED_MS` / `STARTED_MS` | `10000` / `10000` / `20000` | Time each status lasts before the next webhook |
| `DEPARTMENT_ID` / `DEPARTMENT_NAME` | dummy values | Included in webhook payloads |

## Logging

Every incoming request is logged to the console as one JSON line with method,
path, query params, body, response status and duration.

## Notes

- Trips exist only in memory; restarting the server loses them.
- No delivery/cab logic is implemented: statuses, drivers, cars, prices and
  OTPs are all fixed dummy values.
- The `estimate` price range is deterministic per route (seeded from the two
  latlng pairs), so the same route always returns the same price.
