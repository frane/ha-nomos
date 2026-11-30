"""Prices, consumption, invoices, meter readings, §14a and device plans as sensors."""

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
from homeassistant.const import PERCENTAGE, EntityCategory, UnitOfEnergy, UnitOfPower
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.event import async_track_time_change
from homeassistant.util import dt as dt_util

from .const import CONTROLLED_BY, GRID_FEE_MODULES, GRID_FEE_STATUSES, METER_ORDER_STATUSES, PLAN_MODES
from .coordinator import NomosConfigEntry, NomosCoordinator, NomosData, Price
from .entity import NomosAssetEntity, NomosEntity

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
        "prices_yesterday": _series(data.prices_on(today - timedelta(days=1))),
        "prices_forecast": _series(data.forecast_ahead),
    }


_INVOICE_KEYS = ("invoice_number", "type", "status", "month", "year", "period_start", "period_end", "usage",
                 "total", "issued_at", "paid_at")


def _invoice_attributes(data: NomosData) -> dict[str, Any] | None:
    inv = data.latest_invoice
    if not inv:
        return None
    return {
        **{k: inv.get(k) for k in _INVOICE_KEYS if k != "total"},
        "invoices": [{k: i.get(k) for k in _INVOICE_KEYS} for i in data.billed_invoices],
    }


def _month(attr: str) -> Callable[[NomosData], float | None]:
    return lambda d: getattr(d.months, attr) if d.months else None


def _month_start(period: str) -> datetime:
    first = dt_util.now().date().replace(day=1)
    if period == "last_month":
        first = (first - timedelta(days=1)).replace(day=1)
    return dt_util.start_of_local_day(first)


def _paid(data: NomosData, period: str) -> float | None:
    """What a kWh cost on average, weighted by when it was used."""
    if not data.months:
        return None
    kwh, eur = getattr(data.months, f"{period}_kwh"), getattr(data.months, f"{period}_eur")
    return round(eur / kwh, 4) if kwh and eur is not None else None


def _fixed_attributes(data: NomosData) -> dict[str, Any]:
    return {
        "fixed_costs_source": "configured" if data.fixed_costs_setting is not None else "last invoice",
        "fixed_costs_on_last_invoice": data.fixed_costs_from_invoice,
        "supplier_base_fee": data.plan.get("price"),
    }


def _month_attributes(data: NomosData) -> dict[str, Any] | None:
    if not data.months or not data.months.until:
        return None
    return {"until": data.months.until.isoformat()}


def _reading_attributes(data: NomosData) -> dict[str, Any] | None:
    latest = data.latest_meter_reading
    if not latest:
        return None
    readings = sorted(data.meter_readings, key=lambda r: r.get("timestamp") or "", reverse=True)
    return {
        "date": dt_util.as_local(dt_util.parse_datetime(latest["timestamp"])).date().isoformat()
        if latest.get("timestamp") else None,
        "source": latest.get("type"),
        "readings": [{"timestamp": r.get("timestamp"), "value": r.get("value"), "source": r.get("type")}
                     for r in readings[:24]],
    }


def _order_attributes(data: NomosData) -> dict[str, Any] | None:
    order = data.meter_order
    if not order:
        return None
    keys = ("provider", "appointment_at", "installed_at", "activated_at", "blocked_reason", "cancelled_reason",
            "created_at")
    return {k: order.get(k) for k in keys}


@dataclass(frozen=True, kw_only=True)
class NomosSensorDescription(SensorEntityDescription):
    value: Callable[[NomosData], Any]
    attributes: Callable[[NomosData], dict[str, Any] | None] | None = None
    # Changes with the clock (price intervals), not only with new data.
    timed: bool = False
    smart_meter_only: bool = False
    # Only created when the data exists (e.g. a smart meter order).
    exists: Callable[[NomosData], bool] | None = None
    # Start of the period a TOTAL sensor covers (day, month, billing period)
    last_reset: Callable[[NomosData], datetime | None] | None = None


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
        suggested_display_precision=2, state_class=SensorStateClass.TOTAL,
        last_reset=lambda _d: dt_util.start_of_local_day(dt_util.now().date() - timedelta(days=1)),
    ),
    *(
        NomosSensorDescription(
            key=f"{kind}_{period}", value=_month(f"{period}_{'kwh' if kind == 'usage' else 'eur'}"),
            attributes=_month_attributes, smart_meter_only=True, suggested_display_precision=2,
            state_class=SensorStateClass.TOTAL, last_reset=lambda _d, p=period: _month_start(p),
            **({"device_class": SensorDeviceClass.ENERGY, "native_unit_of_measurement": UnitOfEnergy.KILO_WATT_HOUR}
               if kind == "usage" else
               {"device_class": SensorDeviceClass.MONETARY, "native_unit_of_measurement": "EUR"}),
        )
        for kind in ("usage", "cost") for period in ("this_month", "last_month")
    ),
    *(
        _price(
            f"price_paid_{period}", lambda d, p=period: _paid(d, p),
            attributes=_month_attributes, smart_meter_only=True,
        )
        for period in ("this_month", "last_month")
    ),
    NomosSensorDescription(
        key="usage_month_forecast", attributes=_month_attributes, smart_meter_only=True,
        value=lambda d: d.months.forecast(d.months.this_month_kwh) if d.months else None,
        device_class=SensorDeviceClass.ENERGY, native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        suggested_display_precision=0,
    ),
    NomosSensorDescription(
        key="cost_month_forecast", attributes=_month_attributes, smart_meter_only=True,
        value=lambda d: d.months.forecast(d.months.this_month_eur) if d.months else None,
        device_class=SensorDeviceClass.MONETARY, native_unit_of_measurement="EUR", suggested_display_precision=0,
    ),
    NomosSensorDescription(
        key="invoice_forecast", value=lambda d: d.invoice_forecast, attributes=_fixed_attributes,
        smart_meter_only=True, device_class=SensorDeviceClass.MONETARY, native_unit_of_measurement="EUR",
        suggested_display_precision=0,
    ),
    NomosSensorDescription(
        key="fixed_costs", value=lambda d: d.fixed_costs, attributes=_fixed_attributes,
        device_class=SensorDeviceClass.MONETARY, native_unit_of_measurement="EUR", suggested_display_precision=2,
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    NomosSensorDescription(
        key="base_fee", value=lambda d: d.plan.get("price"),
        attributes=lambda d: {"tariff": d.plan.get("name")} if d.plan.get("name") else None,
        device_class=SensorDeviceClass.MONETARY, native_unit_of_measurement="EUR", suggested_display_precision=2,
        entity_category=EntityCategory.DIAGNOSTIC, exists=lambda d: d.plan.get("price") is not None,
    ),
    NomosSensorDescription(
        key="estimated_usage", value=lambda d: d.subscription.get("estimated_usage"),
        device_class=SensorDeviceClass.ENERGY, native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        entity_category=EntityCategory.DIAGNOSTIC, suggested_display_precision=0,
    ),
    NomosSensorDescription(
        key="meter_reading", value=lambda d: (d.latest_meter_reading or {}).get("value"),
        attributes=_reading_attributes, device_class=SensorDeviceClass.ENERGY,
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR, state_class=SensorStateClass.TOTAL_INCREASING,
        suggested_display_precision=1, exists=lambda d: bool(d.meter_readings),
    ),
    NomosSensorDescription(
        key="meter_order", value=lambda d: (d.meter_order or {}).get("status"),
        attributes=_order_attributes, device_class=SensorDeviceClass.ENUM, options=METER_ORDER_STATUSES,
        entity_category=EntityCategory.DIAGNOSTIC, exists=lambda d: bool(d.meter_orders),
    ),
    NomosSensorDescription(
        key="last_invoice", value=lambda d: (d.latest_invoice or {}).get("total"),
        attributes=_invoice_attributes, device_class=SensorDeviceClass.MONETARY,
        state_class=SensorStateClass.TOTAL,
        last_reset=lambda d: dt_util.parse_datetime((d.latest_invoice or {}).get("period_start") or ""),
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
    data = coordinator.data
    analog = (data.subscription.get("meter") or {}).get("type") == "analog"
    entities: list[SensorEntity] = [
        NomosSensor(coordinator, d) for d in SENSORS
        if not (d.smart_meter_only and analog) and (d.exists is None or d.exists(data))
    ]
    for asset in data.assets:
        entities.extend(
            NomosAssetSensor(coordinator, asset, d) for d in ASSET_SENSORS if d.applies(asset["type"])
        )
    async_add_entities(entities)


class NomosSensor(NomosEntity, SensorEntity):
    entity_description: NomosSensorDescription
    # The price series are large and only useful live (charts), not in the history.
    _unrecorded_attributes = frozenset({"prices_yesterday", "prices_today", "prices_tomorrow", "prices_forecast"})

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
    def last_reset(self) -> datetime | None:
        fn = self.entity_description.last_reset
        return fn(self.coordinator.data) if fn else None

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        fn = self.entity_description.attributes
        return fn(self.coordinator.data) if fn else None


def _slot_value(field: str) -> Callable[[dict[str, Any] | None, dict[str, Any] | None], Any]:
    return lambda slot, _snap: slot.get(field) if slot else None


def _planned_power(slot: dict[str, Any] | None, _snap: dict[str, Any] | None) -> float | None:
    if not slot:
        return None
    if slot.get("expected_power_kw") is not None:
        return slot["expected_power_kw"]
    return slot.get("power_kw")


def _snap_value(field: str) -> Callable[[dict[str, Any] | None, dict[str, Any] | None], Any]:
    return lambda _slot, snap: snap.get(field) if snap and snap.get("is_online") is not False else None


@dataclass(frozen=True, kw_only=True)
class NomosAssetSensorDescription(SensorEntityDescription):
    # (slot now, newest snapshot) -> value
    value: Callable[[dict[str, Any] | None, dict[str, Any] | None], Any]
    types: tuple[str, ...] | None = None  # None: every device
    plan_attributes: bool = False

    def applies(self, asset_type: str) -> bool:
        return self.types is None or asset_type in self.types


ASSET_SENSORS: tuple[NomosAssetSensorDescription, ...] = (
    NomosAssetSensorDescription(
        key="plan", value=lambda slot, _snap: slot.get("mode") if slot else "own",
        device_class=SensorDeviceClass.ENUM, options=PLAN_MODES, plan_attributes=True,
    ),
    NomosAssetSensorDescription(
        key="planned_power", value=_planned_power, device_class=SensorDeviceClass.POWER,
        native_unit_of_measurement=UnitOfPower.KILO_WATT, suggested_display_precision=2,
        types=("battery", "wallbox", "heat_pump", "solar"),
    ),
    NomosAssetSensorDescription(
        key="power_limit", value=_slot_value("max_in_kw"), device_class=SensorDeviceClass.POWER,
        native_unit_of_measurement=UnitOfPower.KILO_WATT, suggested_display_precision=2,
        types=("battery", "wallbox", "heat_pump"),
    ),
    NomosAssetSensorDescription(
        key="output_limit", value=_slot_value("max_out_kw"), device_class=SensorDeviceClass.POWER,
        native_unit_of_measurement=UnitOfPower.KILO_WATT, suggested_display_precision=2,
        types=("battery", "inverter"),
    ),
    NomosAssetSensorDescription(
        key="reported_power", value=_snap_value("power_kw"), device_class=SensorDeviceClass.POWER,
        native_unit_of_measurement=UnitOfPower.KILO_WATT, state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=2, entity_category=EntityCategory.DIAGNOSTIC,
        entity_registry_enabled_default=False, types=("battery", "wallbox", "heat_pump", "solar"),
    ),
    NomosAssetSensorDescription(
        key="reported_soc",
        value=lambda _slot, snap: round(snap["soc"] * 100, 1) if snap and snap.get("soc") is not None else None,
        device_class=SensorDeviceClass.BATTERY, native_unit_of_measurement=PERCENTAGE,
        state_class=SensorStateClass.MEASUREMENT, entity_category=EntityCategory.DIAGNOSTIC,
        entity_registry_enabled_default=False, types=("battery",),
    ),
    NomosAssetSensorDescription(
        key="controlled_by", value=_snap_value("controlled_by"), device_class=SensorDeviceClass.ENUM,
        options=CONTROLLED_BY, entity_category=EntityCategory.DIAGNOSTIC,
        types=("battery", "wallbox", "heat_pump", "inverter"),
    ),
)

_SLOT_KEYS = ("mode", "power_kw", "max_in_kw", "max_out_kw", "min_soc", "max_soc", "expected_power_kw", "author")


class NomosAssetSensor(NomosAssetEntity, SensorEntity):
    """What Nomos plans for a device in this quarter hour, and what the device last reported."""

    entity_description: NomosAssetSensorDescription
    _unrecorded_attributes = frozenset({"plan_today", "plan_tomorrow"})

    def __init__(
        self, coordinator: NomosCoordinator, asset: dict[str, Any], description: NomosAssetSensorDescription
    ) -> None:
        super().__init__(coordinator, asset, description.key)
        self.entity_description = description

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        self.async_on_remove(async_track_time_change(
            self.hass, self._tick, minute=(0, 15, 30, 45), second=1
        ))

    @callback
    def _tick(self, _now: datetime) -> None:
        self.async_write_ha_state()

    @property
    def native_value(self) -> Any:
        data = self.coordinator.data
        return self.entity_description.value(data.slot_at(self.asset_id, _now()), data.snapshots.get(self.asset_id))

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        if not self.entity_description.plan_attributes:
            return None
        data = self.coordinator.data
        slot = data.slot_at(self.asset_id, _now()) or {}
        today = dt_util.now().date()

        def day(d: Any) -> list[dict[str, Any]]:
            return [
                {"start": s["start"].isoformat(), **{k: s.get(k) for k in _SLOT_KEYS if s.get(k) is not None}}
                for s in data.schedules.get(self.asset_id, []) if dt_util.as_local(s["start"]).date() == d
            ]

        return {
            **{k: slot.get(k) for k in _SLOT_KEYS if k != "mode"},
            "plan_today": day(today),
            "plan_tomorrow": day(today + timedelta(days=1)),
        }
