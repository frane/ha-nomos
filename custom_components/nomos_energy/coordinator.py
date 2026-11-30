"""Polls prices every quarter hour; subscription, consumption, invoices and §14a hourly."""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_CLIENT_ID, CONF_CLIENT_SECRET
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util

from .api import NomosAuthError, NomosClient, NomosError
from .const import CONF_SUBSCRIPTION, DOMAIN, PRICE_INTERVAL, SLOW_INTERVAL
from .statistics import async_import_usage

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

    def price_at(self, when: datetime) -> Price | None:
        return next((p for p in self.prices if p.start <= when < p.end), None)

    def prices_on(self, day: date) -> list[Price]:
        return [p for p in self.prices if dt_util.as_local(p.start).date() == day]

    @property
    def latest_invoice(self) -> dict[str, Any] | None:
        issued = [i for i in self.invoices if i.get("status") != "voided" and i.get("type") != "void"]
        return max(issued, key=lambda i: (i.get("period_end") or "", i.get("issued_at") or ""), default=None)

    def grid_fee_status(self, module: str) -> str:
        """Status of the newest §14a request for a module, or 'none'."""
        rows = [r for r in self.grid_fee_reductions if r.get("type") == module]
        if not rows:
            return "none"
        return max(rows, key=lambda r: r.get("updated_at") or r.get("created_at") or "")["status"]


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
            prices = await self.client.prices(self.subscription_id, today, today + timedelta(days=1))
        except NomosAuthError as err:
            raise ConfigEntryAuthFailed(str(err)) from err
        except NomosError as err:
            raise UpdateFailed(str(err)) from err
        return NomosData(
            subscription=data.subscription,
            prices=parse_prices(prices),
            invoices=data.invoices,
            grid_fee_reductions=data.grid_fee_reductions,
            usage_yesterday=data.usage_yesterday,
            usage_updated=data.usage_updated,
        )

    async def _update_slow(self, data: NomosData, today: date) -> None:
        data.subscription = await self.client.subscription(self.subscription_id)
        data.invoices = await self.client.invoices(self.subscription_id)
        data.grid_fee_reductions = await self.client.grid_fee_reductions(self.subscription_id)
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
