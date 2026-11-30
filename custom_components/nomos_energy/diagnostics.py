"""Diagnostics with personal data removed."""

from __future__ import annotations

from dataclasses import asdict
from typing import Any

from homeassistant.components.diagnostics import async_redact_data
from homeassistant.const import CONF_CLIENT_ID, CONF_CLIENT_SECRET
from homeassistant.core import HomeAssistant

from .coordinator import NomosConfigEntry

TO_REDACT = {
    CONF_CLIENT_ID, CONF_CLIENT_SECRET, "first_name", "last_name", "company_name", "email", "iban",
    "account_holder", "street", "house_number", "vat_id", "number", "melo", "malo", "invoice_number",
    "metadata", "external_id", "mastr_unit_id",
}


async def async_get_config_entry_diagnostics(hass: HomeAssistant, entry: NomosConfigEntry) -> dict[str, Any]:
    data = entry.runtime_data.data
    return {
        "entry": async_redact_data(dict(entry.data), TO_REDACT),
        "subscription": async_redact_data(data.subscription, TO_REDACT),
        "prices": [{k: str(v) for k, v in asdict(p).items()} for p in data.prices],
        "invoices": async_redact_data(data.invoices, TO_REDACT),
        "grid_fee_reductions": data.grid_fee_reductions,
        "usage_yesterday": data.usage_yesterday,
        "months": asdict(data.months) if data.months else None,
        "meter_readings": data.meter_readings[-5:],
        "meter_orders": data.meter_orders,
        "assets": async_redact_data(data.assets, TO_REDACT),
        "schedules": {
            a: [{**s, "start": s["start"].isoformat()} for s in slots[:8]] for a, slots in data.schedules.items()
        },
        "snapshots": data.snapshots,
        # Data the key may not see or the tariff does not have
        "not_available": sorted(entry.runtime_data.missing),
    }
