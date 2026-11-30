"""Base entity: one device per subscription."""

from __future__ import annotations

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
