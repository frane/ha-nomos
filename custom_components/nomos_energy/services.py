"""Actions: report a meter reading (needed for analog meters), save an invoice as PDF."""

from __future__ import annotations

from pathlib import Path

import voluptuous as vol
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant, ServiceCall, SupportsResponse, callback
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import config_validation as cv
from homeassistant.util import dt as dt_util

from .api import NomosError, NomosForbiddenError
from .const import DOMAIN
from .coordinator import NomosCoordinator

ATTR_CONFIG_ENTRY = "config_entry_id"
ATTR_VALUE = "value"
ATTR_TIMESTAMP = "timestamp"
ATTR_MESSAGE = "message"
ATTR_INVOICE_NUMBER = "invoice_number"

SCHEMA = vol.Schema({
    vol.Required(ATTR_CONFIG_ENTRY): cv.string,
    vol.Required(ATTR_VALUE): vol.All(vol.Coerce(float), vol.Range(min=0)),
    vol.Optional(ATTR_TIMESTAMP): cv.datetime,
    vol.Optional(ATTR_MESSAGE): cv.string,
})


INVOICE_SCHEMA = vol.Schema({
    vol.Required(ATTR_CONFIG_ENTRY): cv.string,
    vol.Optional(ATTR_INVOICE_NUMBER): cv.string,
})


def _coordinator(hass: HomeAssistant, call: ServiceCall) -> NomosCoordinator:
    entry = hass.config_entries.async_get_entry(call.data[ATTR_CONFIG_ENTRY])
    if entry is None or entry.domain != DOMAIN or entry.state is not ConfigEntryState.LOADED:
        raise ServiceValidationError(translation_domain=DOMAIN, translation_key="entry_not_loaded")
    return entry.runtime_data


def _failed(err: NomosError) -> HomeAssistantError:
    return HomeAssistantError(
        translation_domain=DOMAIN, translation_key="request_failed", translation_placeholders={"error": str(err)},
    )


@callback
def async_setup_services(hass: HomeAssistant) -> None:
    async def submit_meter_reading(call: ServiceCall) -> dict:
        coordinator = _coordinator(hass, call)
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
            raise _failed(err) from err
        return {"id": reading.get("id"), "value": reading.get("value"), "timestamp": reading.get("timestamp")}

    async def download_invoice(call: ServiceCall) -> dict:
        """Saves an invoice to the media folder (Media → My media → nomos), the newest by default."""
        coordinator = _coordinator(hass, call)
        invoices = coordinator.data.billed_invoices
        number = call.data.get(ATTR_INVOICE_NUMBER)
        invoice = next((i for i in invoices if i.get("invoice_number") == number), None) if number else (
            invoices[0] if invoices else None)
        if invoice is None:
            raise ServiceValidationError(
                translation_domain=DOMAIN, translation_key="invoice_not_found",
                translation_placeholders={"number": number or "-"},
            )
        try:
            pdf = await coordinator.client.invoice_pdf(invoice["id"])
        except NomosError as err:
            raise _failed(err) from err
        media = Path(hass.config.media_dirs.get("local") or hass.config.path("media"))
        name = f"{invoice.get('invoice_number') or invoice['id']}.pdf".replace("/", "-")
        target = media / "nomos" / name

        def write() -> None:
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(pdf)

        await hass.async_add_executor_job(write)
        return {
            "invoice_number": invoice.get("invoice_number"), "path": str(target),
            "media_content_id": f"media-source://media_source/local/nomos/{name}",
        }

    hass.services.async_register(
        DOMAIN, "submit_meter_reading", submit_meter_reading, schema=SCHEMA,
        supports_response=SupportsResponse.OPTIONAL,
    )
    hass.services.async_register(
        DOMAIN, "download_invoice", download_invoice, schema=INVOICE_SCHEMA,
        supports_response=SupportsResponse.OPTIONAL,
    )
