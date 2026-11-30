"""Action: report a meter reading (needed for analog meters)."""

from __future__ import annotations

import voluptuous as vol
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant, ServiceCall, SupportsResponse, callback
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import config_validation as cv
from homeassistant.util import dt as dt_util

from .api import NomosError, NomosForbiddenError
from .const import DOMAIN

ATTR_CONFIG_ENTRY = "config_entry_id"
ATTR_VALUE = "value"
ATTR_TIMESTAMP = "timestamp"
ATTR_MESSAGE = "message"

SCHEMA = vol.Schema({
    vol.Required(ATTR_CONFIG_ENTRY): cv.string,
    vol.Required(ATTR_VALUE): vol.All(vol.Coerce(float), vol.Range(min=0)),
    vol.Optional(ATTR_TIMESTAMP): cv.datetime,
    vol.Optional(ATTR_MESSAGE): cv.string,
})


@callback
def async_setup_services(hass: HomeAssistant) -> None:
    async def submit_meter_reading(call: ServiceCall) -> dict:
        entry = hass.config_entries.async_get_entry(call.data[ATTR_CONFIG_ENTRY])
        if entry is None or entry.domain != DOMAIN or entry.state is not ConfigEntryState.LOADED:
            raise ServiceValidationError(translation_domain=DOMAIN, translation_key="entry_not_loaded")
        coordinator = entry.runtime_data
        when = call.data.get(ATTR_TIMESTAMP) or dt_util.now()
        if when.tzinfo is None:
            when = when.replace(tzinfo=dt_util.get_default_time_zone())
        try:
            reading = await coordinator.client.add_meter_reading(
                coordinator.subscription_id, call.data[ATTR_VALUE], when, call.data.get(ATTR_MESSAGE)
            )
        except NomosForbiddenError as err:
            raise ServiceValidationError(translation_domain=DOMAIN, translation_key="read_only_key") from err
        except NomosError as err:
            raise HomeAssistantError(
                translation_domain=DOMAIN,
                translation_key="request_failed",
                translation_placeholders={"error": str(err)},
            ) from err
        return {"id": reading.get("id"), "value": reading.get("value"), "timestamp": reading.get("timestamp")}

    hass.services.async_register(
        DOMAIN, "submit_meter_reading", submit_meter_reading, schema=SCHEMA,
        supports_response=SupportsResponse.OPTIONAL,
    )
