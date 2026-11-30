"""A fake Nomos API on localhost, shaped like api.nomos.energy (version 2026-09-08.gauss)."""

from __future__ import annotations

import base64
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest
from aiohttp import web
from homeassistant.const import CONF_CLIENT_ID, CONF_CLIENT_SECRET
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.nomos_energy import api
from custom_components.nomos_energy.const import CONF_SUBSCRIPTION, DOMAIN

CLIENT_ID = "cli_test"
SECRET = "s3cr3t-value"
SUB = "sub_hq0j1p2k3l4m5n6o7p8q9r0s"
BERLIN = ZoneInfo("Europe/Berlin")

SUBSCRIPTION = {
    "object": "subscription", "id": SUB, "plan": "plan_dyn", "household": "hh_1", "status": "active",
    "estimated_usage": 9000, "type": "consumption", "number": "NO-1234",
    "created_at": "2026-08-01T10:00:00Z", "updated_at": "2026-08-20T10:00:00Z",
    "customer": {"object": "customer", "id": "cus_1", "first_name": "Max", "last_name": "Mustermann",
                 "email": "max@example.com", "created_at": "2026-08-01T10:00:00Z"},
    "address": {"object": "address", "id": "adr_1", "street": "Musterstraße", "house_number": "1",
                "zip": "10115", "city": "Berlin", "created_at": "2026-08-01T10:00:00Z"},
    "billing_address": {"object": "address", "id": "adr_1", "street": "Musterstraße", "house_number": "1",
                        "zip": "10115", "city": "Berlin", "created_at": "2026-08-01T10:00:00Z"},
    "meter": {"object": "meter", "id": "met_1", "number": "1ABC0000000001", "type": "smart",
              "malo": "50000000001", "created_at": "2026-08-01T10:00:00Z"},
    "payment_method": {"object": "payment_method", "id": "pm_1", "type": "sepa_debit",
                       "sepa_debit": {"iban": "DE00123", "account_holder": "Max Mustermann"},
                       "created_at": "2026-08-01T10:00:00Z"},
    "supplier": {"object": "supplier", "id": "sup_1", "name": "thermondo", "country": "DE",
                 "created_at": "2025-01-01T00:00:00Z"},
}


def _utc(day: date) -> datetime:
    """Local midnight of a day, in UTC (stepping in UTC keeps the 23/25-hour days right)."""
    return datetime(day.year, day.month, day.day, tzinfo=BERLIN).astimezone(ZoneInfo("UTC"))


def price_ct(start: datetime) -> float:
    """Deterministic price: 30 ct + local hour, so the cheapest hour is 0:00, dearest 23:00."""
    return 30.0 + start.astimezone(BERLIN).hour


def usage_kwh(start: datetime) -> float:
    return 0.25  # per quarter hour = 1 kWh per hour


class FakeNomos:
    def __init__(self) -> None:
        self.subscriptions = [{**SUBSCRIPTION, "customer": "cus_1", "address": "adr_1", "meter": "met_1",
                               "supplier": "sup_1", "payment_method": "pm_1", "billing_address": "adr_1"}]
        self.details = {SUB: SUBSCRIPTION}
        self.secret = SECRET
        self.read_only = True
        self.preliminary_from: date | None = None  # usage from this local day on is preliminary
        self.preliminary_days: set[date] = set()  # single days that stay preliminary
        self.readings: list[dict] = []
        self.calls: list[str] = []
        self.assets_forbidden = False
        self.forecast_enabled = True
        self.assets = [
            {"object": "asset", "id": "ha_hp", "household": "hh_1", "type": "heat_pump", "status": "active",
             "is_steerable": True, "steered_by_nomos": True, "manufacturer": "LG", "model": "Therma V",
             "metadata": {"serial_number": "SN-1"}, "heat_pump": {"control_interface": "sg_ready", "max_in_kw": 5}},
            {"object": "asset", "id": "ha_wb", "household": "hh_1", "type": "wallbox", "status": "active",
             "is_steerable": True, "steered_by_nomos": False, "manufacturer": "Elli", "model": "Charger 2",
             "metadata": None, "wallbox": {"max_in_kw": 11, "min_in_kw": 4.2, "phases": 3}},
            {"object": "asset", "id": "ha_net", "household": "hh_1", "type": "household_net", "status": "active"},
            {"object": "asset", "id": "ha_old", "household": "hh_1", "type": "battery", "status": "decommissioned"},
        ]

    def _check_basic(self, request: web.Request) -> None:
        raw = request.headers.get("Authorization", "")
        if not raw.startswith("Basic ") or base64.b64decode(raw[6:]).decode() != f"{CLIENT_ID}:{self.secret}":
            raise web.HTTPUnauthorized()

    def _check_bearer(self, request: web.Request) -> None:
        if request.headers.get("Authorization") != f"Bearer tok-{self.secret}":
            raise web.HTTPUnauthorized()
        assert request.headers.get("X-API-Version") == "2026-09-08.gauss"
        self.calls.append(request.path)

    async def token(self, request: web.Request) -> web.Response:
        self._check_basic(request)
        form = await request.post()
        assert form["grant_type"] == "client_credentials"
        return web.json_response({"access_token": f"tok-{self.secret}", "token_type": "Bearer",
                                  "expires_in": 3600, "refresh_token": "r", "scope": "read:*"})

    async def list_subscriptions(self, request: web.Request) -> web.Response:
        self._check_bearer(request)
        return web.json_response({"object": "list", "items": self.subscriptions, "has_more": False})

    async def get_subscription(self, request: web.Request) -> web.Response:
        self._check_bearer(request)
        return web.json_response(self.details[request.match_info["id"]])

    async def prices(self, request: web.Request) -> web.Response:
        self._check_bearer(request)
        if request.query.get("type") == "day_ahead_forecast" and not self.forecast_enabled:
            return web.json_response({"error": {"code": "FORBIDDEN"}}, status=403)
        forecast = request.query.get("type") == "day_ahead_forecast"
        start = date.fromisoformat(request.query["start"])
        end = date.fromisoformat(request.query["end"])
        t = _utc(start)
        stop = _utc(end + timedelta(days=1))
        items = []
        while t < stop:
            ct = price_ct(t) + (5 if forecast else 0)
            items.append({"timestamp": t.astimezone(ZoneInfo("UTC")).strftime("%Y-%m-%dT%H:%M:%S.000Z"),
                          "amount": ct, "components": [{"type": "electricity", "amount": ct - 20},
                                                       {"type": "grid", "amount": 12.0},
                                                       {"type": "levies", "amount": 8.0}]})
            t += timedelta(minutes=15)
        return web.json_response({"object": "price", "subscription": SUB, "unit": "ct/kWh", "currency": "EUR",
                                  "resolution": "15min", "reference": "EPEX Day-Ahead", "type": "day_ahead",
                                  "period": {"start": str(start), "end": str(end)}, "items": items})

    async def usage(self, request: web.Request) -> web.Response:
        self._check_bearer(request)
        start = date.fromisoformat(request.query["start"])
        end = date.fromisoformat(request.query["end"])
        resolution = request.query.get("resolution", "auto")
        t = _utc(start)
        stop = _utc(end)
        rows = []
        while t < stop:
            local_day = t.astimezone(BERLIN).date()
            final = (self.preliminary_from is None or local_day < self.preliminary_from) \
                and local_day not in self.preliminary_days
            rows.append({"start": t.astimezone(ZoneInfo("UTC")).strftime("%Y-%m-%dT%H:%M:%S.000Z"),
                         "usage": usage_kwh(t) if final else 0.2, "type": "final" if final else "preliminary"})
            t += timedelta(minutes=15)
        if resolution == "day":
            days: dict[str, dict] = {}
            for r in rows:
                local = datetime.fromisoformat(r["start"].replace("Z", "+00:00")).astimezone(BERLIN).date()
                d = days.setdefault(str(local), {"start": r["start"], "usage": 0.0, "type": r["type"]})
                d["usage"] += r["usage"]
            rows = list(days.values())
        return web.json_response({"object": "usage", "meter_type": "smart",
                                  "resolution": "day" if resolution == "day" else "15min", "data": rows})

    async def invoices(self, request: web.Request) -> web.Response:
        self._check_bearer(request)
        assert request.query["filter[subscription][eq]"] == SUB
        base = {"object": "invoice", "customer": "cus_1", "subscription": SUB, "status": "paid", "type": "usage"}
        return web.json_response({"object": "list", "has_more": False, "items": [
            {**base, "id": "inv_1", "invoice_number": "A-001", "month": 9, "year": 2026, "period_number": 1,
             "period_start": "2026-08-31T22:00:00Z", "period_end": "2026-09-30T22:00:00Z", "usage": 450,
             "total": 160.2},
            {**base, "id": "inv_2", "invoice_number": "A-002", "month": 10, "year": 2026, "period_number": 2,
             "period_start": "2026-09-30T22:00:00Z", "period_end": "2026-10-31T23:00:00Z", "usage": 610,
             "total": 325.08, "status": "open"},
        ]})

    async def grid_fee_reductions(self, request: web.Request) -> web.Response:
        self._check_bearer(request)
        return web.json_response({"object": "list", "has_more": False, "items": [
            {"object": "grid_fee_reduction", "id": "gfr_1", "subscription": SUB, "customer": "cus_1",
             "type": "enwg-14a-module-1", "status": "rejected", "valid_from": "2026-08-20T00:00:00Z",
             "valid_until": None, "created_at": "2026-08-20T10:00:00Z", "updated_at": "2026-11-01T10:00:00Z"},
            {"object": "grid_fee_reduction", "id": "gfr_2", "subscription": SUB, "customer": "cus_1",
             "type": "enwg-14a-module-1", "status": "ordered", "valid_from": "2026-11-20T00:00:00Z",
             "valid_until": None, "created_at": "2026-11-20T10:00:00Z", "updated_at": "2026-11-20T10:00:00Z"},
        ]})

    async def plan(self, request: web.Request) -> web.Response:
        self._check_bearer(request)
        return web.json_response({"object": "plan", "id": request.match_info["id"], "name": "thermondo dynamic",
                                  "slug": "thermondo", "description": "", "price": 10.99, "currency": "EUR",
                                  "created_at": "2025-01-01T00:00:00Z", "type": "consumption", "status": "active"})

    async def meter_readings(self, request: web.Request) -> web.Response:
        self._check_bearer(request)
        assert request.query["filter[subscription][eq]"] == SUB
        base = {"object": "meter_reading", "customer": "cus_1", "subscription": SUB, "meter": "met_1"}
        return web.json_response({"object": "list", "has_more": False, "items": [
            {**base, "id": "read_1", "value": 1000.0, "timestamp": "2026-08-31T22:00:00.000Z", "type": "grid_reading",
             "created_at": "2026-09-01T08:00:00Z"},
            {**base, "id": "read_2", "value": 3120.5, "timestamp": "2026-10-31T23:00:00.000Z",
             "type": "grid_estimation", "created_at": "2026-11-01T08:00:00Z"},
        ]})

    async def meter_orders(self, request: web.Request) -> web.Response:
        self._check_bearer(request)
        return web.json_response({"object": "list", "has_more": False, "items": [
            {"object": "meter_order", "id": "smo_1", "subscription": SUB, "customer": "cus_1",
             "provider": "energy-metering", "status": "activated", "created_at": "2026-07-01T10:00:00Z",
             "installed_at": "2026-08-20T10:00:00Z", "activated_at": "2026-08-25T10:00:00Z", "cancelled_at": None,
             "cancelled_reason": None, "blocked_at": None, "blocked_reason": None, "appointment_at": None},
        ]})

    async def list_assets(self, request: web.Request) -> web.Response:
        self._check_bearer(request)
        if self.assets_forbidden:
            return web.json_response({"error": {"code": "FORBIDDEN"}}, status=403)
        assert request.query["filter[household][eq]"] == "hh_1"
        return web.json_response({"object": "list", "has_more": False, "items": self.assets})

    async def schedule(self, request: web.Request) -> web.Response:
        self._check_bearer(request)
        asset = request.match_info["id"]
        start = _utc(date.fromisoformat(request.query["start"]))
        ten = start + timedelta(hours=10)  # 10:00 local
        items = []
        if asset == "ha_hp":
            items = [{"timestamp": (ten + timedelta(minutes=15 * i)).strftime("%Y-%m-%dT%H:%M:%S.000Z"),
                      "mode": "local", "power_kw": None, "max_in_kw": 4.2, "max_out_kw": None, "min_soc": None,
                      "max_soc": None, "expected_power_kw": 2.5, "author": "nomos"} for i in range(8)]
        elif asset == "ha_wb":
            items = [{"timestamp": ten.strftime("%Y-%m-%dT%H:%M:%S.000Z"), "mode": "setpoint", "power_kw": 11,
                      "max_in_kw": None, "max_out_kw": None, "min_soc": None, "max_soc": None,
                      "expected_power_kw": 7, "author": "nomos"}]
        return web.json_response({"object": "asset_schedule", "asset": asset, "resolution": "15min", "items": items})

    async def snapshots(self, request: web.Request) -> web.Response:
        self._check_bearer(request)
        return web.json_response({"object": "list", "has_more": False, "items": [
            {"object": "asset_snapshot", "asset": "ha_hp", "timestamp": "2026-11-30T09:00:00.000Z",
             "is_online": True, "power_kw": 2.1, "soc": None, "is_car_connected": None,
             "controlled_by": "schedule", "curtailment": None, "max_out_kw": None},
            {"object": "asset_snapshot", "asset": "ha_wb", "timestamp": "2026-11-30T09:00:00.000Z",
             "is_online": True, "power_kw": 7.0, "soc": None, "is_car_connected": True,
             "controlled_by": "local", "curtailment": None, "max_out_kw": None},
        ]})

    async def invoice_file(self, request: web.Request) -> web.Response:
        self._check_bearer(request)
        raise web.HTTPFound(f"/storage/{request.match_info['id']}.pdf?signature=x")

    async def storage(self, request: web.Request) -> web.Response:
        assert "Authorization" not in request.headers
        return web.Response(body=b"%PDF-1.7 " + request.match_info["name"].encode(), content_type="application/pdf")

    async def add_reading(self, request: web.Request) -> web.Response:
        self._check_bearer(request)
        if self.read_only:
            return web.json_response({"error": {"code": "FORBIDDEN"}}, status=403)
        body = await request.json()
        self.readings.append(body)
        return web.json_response({"object": "meter_reading", "id": "mr_1", "customer": "cus_1", "meter": "met_1",
                                  "type": "customer_report", "created_at": body["timestamp"], **body})


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(recorder_mock, enable_custom_integrations):
    """The integration depends on the recorder (statistics), so every test gets one."""
    yield


@pytest.fixture
async def nomos(hass, socket_enabled, monkeypatch):
    await hass.config.async_set_time_zone("Europe/Berlin")
    fake = FakeNomos()
    app = web.Application()
    app.router.add_post("/oauth/token", fake.token)
    app.router.add_get("/subscriptions", fake.list_subscriptions)
    app.router.add_get("/subscriptions/{id}", fake.get_subscription)
    app.router.add_get("/subscriptions/{id}/prices", fake.prices)
    app.router.add_get("/subscriptions/{id}/usage", fake.usage)
    app.router.add_get("/invoices", fake.invoices)
    app.router.add_get("/grid-fee-reductions", fake.grid_fee_reductions)
    app.router.add_post("/meter-readings", fake.add_reading)
    app.router.add_get("/meter-readings", fake.meter_readings)
    app.router.add_get("/meter-orders", fake.meter_orders)
    app.router.add_get("/plans/{id}", fake.plan)
    app.router.add_get("/assets", fake.list_assets)
    app.router.add_get("/assets/{id}/schedule", fake.schedule)
    app.router.add_get("/asset-snapshots", fake.snapshots)
    app.router.add_get("/invoices/{id}/file", fake.invoice_file)
    app.router.add_get("/storage/{name}", fake.storage)
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, "127.0.0.1", 0)
    await site.start()
    port = site._server.sockets[0].getsockname()[1]
    monkeypatch.setattr(api, "API_BASE", f"http://127.0.0.1:{port}")
    monkeypatch.setattr(api, "_RETRIES", 0)
    yield fake
    await runner.cleanup()


@pytest.fixture
def entry(hass):
    e = MockConfigEntry(domain=DOMAIN, unique_id=SUB, title="thermondo · Musterstraße 1",
                        data={CONF_CLIENT_ID: CLIENT_ID, CONF_CLIENT_SECRET: SECRET, CONF_SUBSCRIPTION: SUB})
    e.add_to_hass(hass)
    return e
