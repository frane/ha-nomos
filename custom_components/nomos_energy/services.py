"""Actions: all data of the contract as responses (prices, consumption and cost, invoices, meter readings),
report a meter reading, save an invoice as PDF."""

from __future__ import annotations

from datetime import timedelta
from pathlib import Path

import voluptuous as vol
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant, ServiceCall, SupportsResponse, callback
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import config_validation as cv
from homeassistant.util import dt as dt_util

from .api import NomosError, NomosForbiddenError
from .const import DOMAIN
from .coordinator import NomosCoordinator, parse_prices
from .statistics import async_usage_history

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


ENTRY_SCHEMA = vol.Schema({vol.Required(ATTR_CONFIG_ENTRY): cv.string})
RANGE_SCHEMA = vol.Schema({
    vol.Required(ATTR_CONFIG_ENTRY): cv.string,
    vol.Required("start"): cv.date,
    vol.Optional("end"): cv.date,
})
PRICE_SCHEMA = RANGE_SCHEMA.extend({vol.Optional("forecast", default=False): cv.boolean})
USAGE_SCHEMA = RANGE_SCHEMA.extend({vol.Optional("period", default="day"): vol.In(["hour", "day", "week", "month"])})

_INVOICE_FIELDS = ("invoice_number", "type", "status", "month", "year", "period_start", "period_end", "usage", "total",
                   "issued_at", "paid_at")


@callback
def async_setup_services(hass: HomeAssistant) -> None:
    async def get_prices(call: ServiceCall) -> dict:
        coordinator = _coordinator(hass, call)
        start = call.data["start"]
        end = call.data.get("end") or start
        if end < start or (end - start).days > 92:
            raise ServiceValidationError(translation_domain=DOMAIN, translation_key="bad_range")
        try:
            raw = await coordinator.client.prices(coordinator.subscription_id, start, end, call.data["forecast"])
        except NomosError as err:
            raise _failed(err) from err
        return {"prices": [
            {"start": dt_util.as_local(p.start).isoformat(), "end": dt_util.as_local(p.end).isoformat(),
             "price": p.total, "energy": p.electricity, "grid_fee": p.grid, "taxes_and_levies": p.levies}
            for p in parse_prices(raw)
        ]}

    async def get_usage(call: ServiceCall) -> dict:
        coordinator = _coordinator(hass, call)
        start = call.data["start"]
        end = call.data.get("end") or dt_util.now().date()
        if end < start:
            raise ServiceValidationError(translation_domain=DOMAIN, translation_key="bad_range")
        rows = await async_usage_history(
            hass, coordinator.subscription_id, dt_util.start_of_local_day(start),
            dt_util.start_of_local_day(end + timedelta(days=1)), call.data["period"],
        )
        return {"period": call.data["period"], "usage": rows}

    async def get_invoices(call: ServiceCall) -> dict:
        coordinator = _coordinator(hass, call)
        return {"invoices": [{k: i.get(k) for k in _INVOICE_FIELDS} for i in coordinator.data.billed_invoices]}

    async def get_meter_readings(call: ServiceCall) -> dict:
        coordinator = _coordinator(hass, call)
        readings = sorted(coordinator.data.meter_readings, key=lambda r: r.get("timestamp") or "", reverse=True)
        return {"meter_readings": [
            {"timestamp": r.get("timestamp"), "value": r.get("value"), "source": r.get("type")} for r in readings
        ]}

    for name, handler, schema in (
        ("get_prices", get_prices, PRICE_SCHEMA),
        ("get_usage", get_usage, USAGE_SCHEMA),
        ("get_invoices", get_invoices, ENTRY_SCHEMA),
        ("get_meter_readings", get_meter_readings, ENTRY_SCHEMA),
    ):
        hass.services.async_register(DOMAIN, name, handler, schema=schema, supports_response=SupportsResponse.ONLY)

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
