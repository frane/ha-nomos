"""Whether Nomos steers a device right now, and what the device last reported."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
    BinarySensorEntityDescription,
)
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.event import async_track_time_change
from homeassistant.util import dt as dt_util

from .coordinator import NomosConfigEntry, NomosCoordinator
from .entity import NomosAssetEntity


@dataclass(frozen=True, kw_only=True)
class NomosAssetBinaryDescription(BinarySensorEntityDescription):
    # (slot now, newest snapshot) -> on/off/unknown
    value: Callable[[dict[str, Any] | None, dict[str, Any] | None], bool | None]
    types: tuple[str, ...] | None = None


BINARY_SENSORS: tuple[NomosAssetBinaryDescription, ...] = (
    NomosAssetBinaryDescription(key="steered", value=lambda slot, _snap: slot is not None),
    NomosAssetBinaryDescription(
        key="online", value=lambda _slot, snap: snap.get("is_online") if snap else None,
        device_class=BinarySensorDeviceClass.CONNECTIVITY, entity_category=EntityCategory.DIAGNOSTIC,
    ),
    NomosAssetBinaryDescription(
        key="car_connected", value=lambda _slot, snap: snap.get("is_car_connected") if snap else None,
        device_class=BinarySensorDeviceClass.PLUG, types=("wallbox",), entity_registry_enabled_default=False,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant, entry: NomosConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback
) -> None:
    coordinator = entry.runtime_data
    async_add_entities(
        NomosAssetBinarySensor(coordinator, asset, d)
        for asset in coordinator.data.assets
        for d in BINARY_SENSORS if d.types is None or asset["type"] in d.types
    )


class NomosAssetBinarySensor(NomosAssetEntity, BinarySensorEntity):
    entity_description: NomosAssetBinaryDescription

    def __init__(
        self, coordinator: NomosCoordinator, asset: dict[str, Any], description: NomosAssetBinaryDescription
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
    def is_on(self) -> bool | None:
        data = self.coordinator.data
        return self.entity_description.value(
            data.slot_at(self.asset_id, dt_util.utcnow()), data.snapshots.get(self.asset_id)
        )
