"""Polls prices and device plans every quarter hour; contract, consumption, invoices, §14a and devices hourly."""

from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field, replace
from datetime import date, datetime, timedelta
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_CLIENT_ID, CONF_CLIENT_SECRET
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util

from .api import NomosAuthError, NomosClient, NomosConnectionError, NomosError, NomosForbiddenError
from .const import ASSET_TYPES, CONF_FIXED_COSTS, CONF_SUBSCRIPTION, DOMAIN, PRICE_INTERVAL, SLOW_INTERVAL
from .statistics import MonthTotals, async_import_invoices, async_import_usage, async_month_totals

_LOGGER = logging.getLogger(__name__)

type NomosConfigEntry = ConfigEntry[NomosCoordinator]


@dataclass(frozen=True)
class Price:
    """One price interval in EUR/kWh including VAT."""

    start: datetime
    end: datetime
    total: float | None
    electricity: float | None
    grid: float | None
    levies: float | None


def parse_prices(data: dict[str, Any]) -> list[Price]:
    """API prices (ct/kWh) as intervals in EUR/kWh."""
    step = timedelta(minutes=15) if data.get("resolution") == "15min" else timedelta(hours=1)
    prices = []
    for item in data.get("items", []):
        start = dt_util.parse_datetime(item["timestamp"])
        if start is None:
            continue
        parts = {c["type"]: c.get("amount") for c in item.get("components", [])}

        def eur(ct: float | None) -> float | None:
            return None if ct is None else round(ct / 100, 5)

        prices.append(Price(
            start, start + step, eur(item.get("amount")),
            eur(parts.get("electricity")), eur(parts.get("grid")), eur(parts.get("levies")),
        ))
    return sorted(prices, key=lambda p: p.start)


@dataclass
class NomosData:
    """Everything the entities show."""

    subscription: dict[str, Any]
    prices: list[Price] = field(default_factory=list)
    invoices: list[dict[str, Any]] = field(default_factory=list)
    grid_fee_reductions: list[dict[str, Any]] = field(default_factory=list)
    usage_yesterday: float | None = None
    usage_updated: datetime | None = None
    months: MonthTotals | None = None
    plan: dict[str, Any] = field(default_factory=dict)
    # Nomos's forecast, for the intervals without a day-ahead price yet
    forecast: list[Price] = field(default_factory=list)
    fixed_costs_setting: float | None = None
    meter_readings: list[dict[str, Any]] = field(default_factory=list)
    meter_orders: list[dict[str, Any]] = field(default_factory=list)
    assets: list[dict[str, Any]] = field(default_factory=list)
    # asset id -> quarter-hour slots (timestamp parsed) and newest snapshot
    schedules: dict[str, list[dict[str, Any]]] = field(default_factory=dict)
    snapshots: dict[str, dict[str, Any]] = field(default_factory=dict)

    def price_at(self, when: datetime) -> Price | None:
        return next((p for p in self.prices if p.start <= when < p.end), None)

    def prices_on(self, day: date) -> list[Price]:
        return [p for p in self.prices if dt_util.as_local(p.start).date() == day]

    @property
    def forecast_ahead(self) -> list[Price]:
        """Forecast intervals after the last known price."""
        known = max((p.end for p in self.prices), default=None)
        return [p for p in self.forecast if known is None or p.start >= known]

    @property
    def household(self) -> str | None:
        hh = self.subscription.get("household")
        return hh.get("id") if isinstance(hh, dict) else hh

    @property
    def billed_invoices(self) -> list[dict[str, Any]]:
        """Invoices that count, newest first."""
        issued = [i for i in self.invoices if i.get("status") != "voided" and i.get("type") != "void"]
        return sorted(issued, key=lambda i: (i.get("period_end") or "", i.get("issued_at") or ""), reverse=True)

    @property
    def latest_invoice(self) -> dict[str, Any] | None:
        return next(iter(self.billed_invoices), None)

    @property
    def fixed_costs_from_invoice(self) -> float | None:
        """Invoice minus the consumption at the kWh price, for last month: the base fees on the invoice."""
        inv, months = self.latest_invoice, self.months
        if not inv or not months or months.last_month_eur is None or inv.get("type") != "usage":
            return None
        last = (dt_util.now().date().replace(day=1) - timedelta(days=1))
        if (inv.get("month"), inv.get("year")) != (last.month, last.year):
            return None
        return round(float(inv["total"]) - months.last_month_eur, 2)

    @property
    def fixed_costs(self) -> float | None:
        """Monthly costs beyond the kWh price: as configured, else from the last invoice."""
        if self.fixed_costs_setting is not None:
            return self.fixed_costs_setting
        return self.fixed_costs_from_invoice

    @property
    def invoice_forecast(self) -> float | None:
        if not self.months or self.fixed_costs is None:
            return None
        energy = self.months.forecast(self.months.this_month_eur)
        return None if energy is None else round(energy + self.fixed_costs, 2)

    @property
    def latest_meter_reading(self) -> dict[str, Any] | None:
        return max(self.meter_readings, key=lambda r: (r.get("timestamp") or "", r.get("created_at") or ""),
                   default=None)

    @property
    def meter_order(self) -> dict[str, Any] | None:
        return max(self.meter_orders, key=lambda o: o.get("created_at") or "", default=None)

    def grid_fee_status(self, module: str) -> str:
        """Status of the newest §14a request for a module, or 'none'."""
        rows = [r for r in self.grid_fee_reductions if r.get("type") == module]
        if not rows:
            return "none"
        return max(rows, key=lambda r: r.get("updated_at") or r.get("created_at") or "")["status"]

    def slot_at(self, asset_id: str, when: datetime) -> dict[str, Any] | None:
        """The planned quarter hour of an asset, None when the device runs on its own."""
        for slot in self.schedules.get(asset_id, []):
            if slot["start"] <= when < slot["start"] + timedelta(minutes=15):
                return slot
        return None


class NomosCoordinator(DataUpdateCoordinator[NomosData]):
    config_entry: NomosConfigEntry

    def __init__(self, hass: HomeAssistant, entry: NomosConfigEntry) -> None:
        super().__init__(
            hass, _LOGGER, config_entry=entry, name=DOMAIN, update_interval=PRICE_INTERVAL
        )
        self.client = NomosClient(
            async_get_clientsession(hass), entry.data[CONF_CLIENT_ID], entry.data[CONF_CLIENT_SECRET]
        )
        self.subscription_id: str = entry.data[CONF_SUBSCRIPTION]
        self._slow_at: datetime | None = None
        self.missing: set[str] = set()

    async def _async_update_data(self) -> NomosData:
        now = dt_util.utcnow()
        today = dt_util.now().date()
        data = self.data or NomosData(subscription={})
        try:
            if self._slow_at is None or now - self._slow_at >= SLOW_INTERVAL:
                try:
                    await self._update_slow(data, today)
                    self._slow_at = now
                except NomosError as err:
                    if not data.subscription or isinstance(err, NomosAuthError):
                        raise
                    _LOGGER.warning("Could not update consumption, invoices or §14a: %s", err)
            yesterday, tomorrow = today - timedelta(days=1), today + timedelta(days=1)
            prices = await self.client.prices(self.subscription_id, yesterday, tomorrow)
            schedules, snapshots = await self._update_assets(data, today)
        except NomosAuthError as err:
            raise ConfigEntryAuthFailed(str(err)) from err
        except NomosError as err:
            raise UpdateFailed(str(err)) from err
        months = data.months
        if (data.subscription.get("meter") or {}).get("type") != "analog":
            # Read every run: the import of the slow update is written by the recorder in the background.
            months = await async_month_totals(self.hass, self.subscription_id, today)
        setting = self.config_entry.options.get(CONF_FIXED_COSTS)
        return replace(
            data, prices=parse_prices(prices), schedules=schedules, snapshots=snapshots, months=months,
            fixed_costs_setting=float(setting) if setting not in (None, "") else None,
        )

    async def _optional(self, what: str, call: Callable[[], Awaitable[Any]], default: Any) -> Any:
        """Data a key may not see or a tariff may not have: missing is not an error."""
        try:
            return await call()
        except (NomosForbiddenError, NomosConnectionError) as err:
            if what not in self.missing:
                self.missing.add(what)
                _LOGGER.info("No %s from Nomos (%s); the related entities stay empty", what, err)
            return default

    async def _update_assets(
        self, data: NomosData, today: date
    ) -> tuple[dict[str, list[dict[str, Any]]], dict[str, dict[str, Any]]]:
        """Plans and newest values of the devices, every quarter hour."""
        if not data.assets or not data.household:
            return {}, {}
        schedules: dict[str, list[dict[str, Any]]] = {}
        for asset in data.assets:
            raw = await self._optional(
                "device plans", lambda a=asset: self.client.asset_schedule(a["id"], today, today + timedelta(days=1)),
                None,
            )
            if raw is None:
                schedules[asset["id"]] = data.schedules.get(asset["id"], [])
                continue
            slots = []
            for item in raw.get("items") or []:
                start = dt_util.parse_datetime(item.get("timestamp") or "")
                if start is not None:
                    slots.append({**item, "start": start})
            schedules[asset["id"]] = sorted(slots, key=lambda s: s["start"])
        snapshots = await self._optional("device values", lambda: self.client.asset_snapshots(data.household), None)
        latest = data.snapshots if snapshots is None else {s["asset"]: s for s in snapshots if s.get("asset")}
        return schedules, latest

    async def _update_slow(self, data: NomosData, today: date) -> None:
        data.subscription = await self.client.subscription(self.subscription_id)
        data.invoices = await self.client.invoices(self.subscription_id)
        data.grid_fee_reductions = await self.client.grid_fee_reductions(self.subscription_id)
        sub = self.subscription_id
        plan_id = data.subscription.get("plan")
        plan_id = plan_id.get("id") if isinstance(plan_id, dict) else plan_id
        if plan_id:
            data.plan = await self._optional("tariff details", lambda: self.client.plan(plan_id), data.plan)
        forecast = await self._optional(
            "price forecast",
            lambda: self.client.prices(sub, today, today + timedelta(days=7), forecast=True), None,
        )
        if forecast is not None:
            data.forecast = parse_prices(forecast)
        async_import_invoices(self.hass, sub, data.billed_invoices, self.config_entry.title)
        data.meter_readings = await self._optional(
            "meter readings", lambda: self.client.meter_readings(sub), data.meter_readings)
        data.meter_orders = await self._optional(
            "smart meter orders", lambda: self.client.meter_orders(sub), data.meter_orders)
        if data.household:
            assets = await self._optional("devices", lambda: self.client.assets(data.household), None)
            if assets is not None:
                data.assets = [
                    a for a in assets if a.get("type") in ASSET_TYPES and a.get("status") != "decommissioned"
                ]
        if (data.subscription.get("meter") or {}).get("type") == "analog":
            return
        yesterday = await self.client.usage(self.subscription_id, today - timedelta(days=1), today, "day")
        rows = yesterday.get("data") or []
        data.usage_yesterday = round(sum(r["usage"] for r in rows), 3) if rows else None
        data.usage_updated = dt_util.utcnow()
        await async_import_usage(
            self.hass, self.client, self.subscription_id, today, self.config_entry.title,
            feed_in=data.subscription.get("type") == "feed_in",
        )
