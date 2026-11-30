"""Prices, consumption, invoices and §14a as sensors."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.const import EntityCategory, UnitOfEnergy
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.event import async_track_time_change
from homeassistant.util import dt as dt_util

from .const import GRID_FEE_MODULES, GRID_FEE_STATUSES
from .coordinator import NomosConfigEntry, NomosCoordinator, NomosData, Price
from .entity import NomosEntity

PRICE_UNIT = f"EUR/{UnitOfEnergy.KILO_WATT_HOUR}"


def _now() -> datetime:
    return dt_util.utcnow()


def _today(data: NomosData) -> list[Price]:
    return [p for p in data.prices_on(dt_util.now().date()) if p.total is not None]


def _component(name: str) -> Callable[[NomosData], float | None]:
    def value(data: NomosData) -> float | None:
        price = data.price_at(_now())
        return getattr(price, name) if price else None
    return value


def _next(data: NomosData) -> float | None:
    current = data.price_at(_now())
    nxt = data.price_at(current.end) if current else None
    return nxt.total if nxt else None


def _avg(data: NomosData) -> float | None:
    today = _today(data)
    return round(sum(p.total for p in today) / len(today), 5) if today else None


def _series(prices: list[Price]) -> list[dict[str, Any]]:
    return [{"start": p.start.isoformat(), "end": p.end.isoformat(), "price": p.total} for p in prices]


def _price_attributes(data: NomosData) -> dict[str, Any]:
    today = dt_util.now().date()
    return {
        "prices_today": _series(data.prices_on(today)),
        "prices_tomorrow": _series(data.prices_on(today + timedelta(days=1))),
    }


def _invoice_attributes(data: NomosData) -> dict[str, Any] | None:
    inv = data.latest_invoice
    if not inv:
        return None
    keys = ("invoice_number", "type", "status", "period_start", "period_end", "usage", "issued_at", "paid_at")
    return {k: inv.get(k) for k in keys}


@dataclass(frozen=True, kw_only=True)
class NomosSensorDescription(SensorEntityDescription):
    value: Callable[[NomosData], Any]
    attributes: Callable[[NomosData], dict[str, Any] | None] | None = None
    # Changes with the clock (price intervals), not only with new data.
    timed: bool = False
    smart_meter_only: bool = False


def _price(key: str, value: Callable[[NomosData], Any], **kw: Any) -> NomosSensorDescription:
    return NomosSensorDescription(
        key=key, value=value, native_unit_of_measurement=PRICE_UNIT,
        state_class=SensorStateClass.MEASUREMENT, suggested_display_precision=4, timed=True, **kw,
    )


SENSORS: tuple[NomosSensorDescription, ...] = (
    _price("price", _component("total"), attributes=_price_attributes),
    _price("price_electricity", _component("electricity")),
    _price("price_grid", _component("grid")),
    _price("price_levies", _component("levies")),
    _price("price_next", _next),
    _price("price_min_today", lambda d: min((p.total for p in _today(d)), default=None)),
    _price("price_max_today", lambda d: max((p.total for p in _today(d)), default=None)),
    _price("price_avg_today", _avg),
    NomosSensorDescription(
        key="usage_yesterday", value=lambda d: d.usage_yesterday, smart_meter_only=True,
        device_class=SensorDeviceClass.ENERGY, native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        suggested_display_precision=2,
    ),
    NomosSensorDescription(
        key="last_invoice", value=lambda d: (d.latest_invoice or {}).get("total"),
        attributes=_invoice_attributes, device_class=SensorDeviceClass.MONETARY,
        native_unit_of_measurement="EUR", suggested_display_precision=2,
    ),
    *(
        NomosSensorDescription(
            key=module.replace("enwg-14a-", "grid_fee_").replace("-", "_"),
            value=lambda d, m=module: d.grid_fee_status(m),
            device_class=SensorDeviceClass.ENUM, options=GRID_FEE_STATUSES,
            entity_category=EntityCategory.DIAGNOSTIC,
            entity_registry_enabled_default=module != "enwg-14a-module-2",
        )
        for module in GRID_FEE_MODULES
    ),
    NomosSensorDescription(
        key="subscription_status", value=lambda d: d.subscription.get("status"),
        device_class=SensorDeviceClass.ENUM, options=["pending", "active", "ended"],
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant, entry: NomosConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback
) -> None:
    coordinator = entry.runtime_data
    analog = (coordinator.data.subscription.get("meter") or {}).get("type") == "analog"
    async_add_entities(
        NomosSensor(coordinator, d) for d in SENSORS if not (d.smart_meter_only and analog)
    )


class NomosSensor(NomosEntity, SensorEntity):
    entity_description: NomosSensorDescription
    # The price series are large and only useful live (charts), not in the history.
    _unrecorded_attributes = frozenset({"prices_today", "prices_tomorrow"})

    def __init__(self, coordinator: NomosCoordinator, description: NomosSensorDescription) -> None:
        super().__init__(coordinator, description.key)
        self.entity_description = description

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        if self.entity_description.timed:
            self.async_on_remove(async_track_time_change(
                self.hass, self._tick, minute=(0, 15, 30, 45), second=1
            ))

    @callback
    def _tick(self, _now: datetime) -> None:
        self.async_write_ha_state()

    @property
    def native_value(self) -> Any:
        return self.entity_description.value(self.coordinator.data)

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        fn = self.entity_description.attributes
        return fn(self.coordinator.data) if fn else None
