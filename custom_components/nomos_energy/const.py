"""Constants of the Nomos Energy integration."""

from __future__ import annotations

from datetime import timedelta

DOMAIN = "nomos_energy"

API_BASE = "https://api.nomos.energy"
# The API version this integration is written against; sent with every request,
# so the version chosen for the key in the customer portal does not matter.
API_VERSION = "2026-09-08.gauss"

CONF_SUBSCRIPTION = "subscription"
# Monthly fixed costs beyond the kWh price (base fees); empty: taken from the last invoice
CONF_FIXED_COSTS = "fixed_costs"

PRICE_INTERVAL = timedelta(minutes=15)
# Consumption, invoices and §14a change at most daily.
SLOW_INTERVAL = timedelta(hours=1)
# How far back consumption is imported into the statistics on first setup.
HISTORY_DAYS = 90

GRID_FEE_MODULES = ("enwg-14a-module-1", "enwg-14a-module-2", "enwg-14a-module-3")
GRID_FEE_STATUSES = ["none", "intended", "ordered", "rejected", "activated", "ended"]

# Devices Nomos knows of (assets); the household meter points are left out,
# their values are the house's own grid connection.
ASSET_TYPES = ("heat_pump", "wallbox", "battery", "solar", "inverter")
PLAN_MODES = ["own", "setpoint", "self_consumption", "local"]
CONTROLLED_BY = ["schedule", "local", "customer", "grid_operator", "protection", "unknown"]
METER_ORDER_STATUSES = [
    "created", "placed", "check_submitted", "check_reviewed", "scheduled", "installed", "activated", "cancelled",
]
