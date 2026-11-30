"""Base entities: one device per subscription, and one per device Nomos knows of."""

from __future__ import annotations

from typing import Any

from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN
from .coordinator import NomosCoordinator


class NomosEntity(CoordinatorEntity[NomosCoordinator]):
    _attr_has_entity_name = True

    def __init__(self, coordinator: NomosCoordinator, key: str) -> None:
        super().__init__(coordinator)
        sub = coordinator.data.subscription
        supplier = sub.get("supplier") if isinstance(sub.get("supplier"), dict) else {}
        self._attr_translation_key = key
        self._attr_unique_id = f"{coordinator.subscription_id}_{key}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, coordinator.subscription_id)},
            name=coordinator.config_entry.title,
            manufacturer=supplier.get("name") or "Nomos",
            model="Electricity tariff" if sub.get("type") != "feed_in" else "Feed-in tariff",
            entry_type=DeviceEntryType.SERVICE,
            configuration_url="https://nomos.energy",
        )


class NomosAssetEntity(CoordinatorEntity[NomosCoordinator]):
    """An entity of a device Nomos knows (heat pump, wallbox, battery, …), on a device of its own."""

    _attr_has_entity_name = True

    def __init__(self, coordinator: NomosCoordinator, asset: dict[str, Any], key: str) -> None:
        super().__init__(coordinator)
        self.asset_id: str = asset["id"]
        self._attr_translation_key = key
        self._attr_unique_id = f"{coordinator.subscription_id}_{self.asset_id}_{key}"
        model = asset.get("model")
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, self.asset_id)},
            via_device=(DOMAIN, coordinator.subscription_id),
            manufacturer=asset.get("manufacturer"),
            model=model,
            translation_key=asset["type"],
        )

    @property
    def available(self) -> bool:
        return super().available and any(a["id"] == self.asset_id for a in self.coordinator.data.assets)
