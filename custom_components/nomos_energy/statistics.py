"""Imports the metered consumption and its cost into the long-term statistics.

Smart meter data arrives a day late, so a sensor can't put it at the right hour.
External statistics can: they appear in the energy dashboard as grid consumption
with the actual cost, hour by hour. Only final values are imported; preliminary
ones are picked up on a later run once they are final.
"""

from __future__ import annotations

import logging
from collections import defaultdict
from datetime import date, datetime, timedelta

from homeassistant.components.recorder import get_instance
from homeassistant.components.recorder.models import (
    StatisticData,
    StatisticMeanType,
    StatisticMetaData,
)
from homeassistant.components.recorder.statistics import (
    async_add_external_statistics,
    get_last_statistics,
)
from homeassistant.const import UnitOfEnergy
from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util

from .api import NomosClient
from .const import DOMAIN, HISTORY_DAYS

_LOGGER = logging.getLogger(__name__)

_CHUNK_DAYS = 14


def statistic_ids(subscription_id: str) -> tuple[str, str]:
    base = f"{DOMAIN}:{subscription_id.lower()}"
    return f"{base}_consumption", f"{base}_cost"


async def _last(hass: HomeAssistant, statistic_id: str) -> tuple[datetime | None, float]:
    rows = await get_instance(hass).async_add_executor_job(
        get_last_statistics, hass, 1, statistic_id, True, {"sum"}
    )
    if not rows.get(statistic_id):
        return None, 0.0
    row = rows[statistic_id][0]
    return dt_util.utc_from_timestamp(row["start"]), float(row.get("sum") or 0.0)


async def async_import_usage(
    hass: HomeAssistant, client: NomosClient, subscription_id: str, today: date, title: str, feed_in: bool = False
) -> None:
    energy_id, cost_id = statistic_ids(subscription_id)
    last_start, energy_sum = await _last(hass, energy_id)
    _, cost_sum = await _last(hass, cost_id)

    if last_start is None:
        start_day = today - timedelta(days=HISTORY_DAYS)
    else:
        start_day = dt_util.as_local(last_start + timedelta(hours=1)).date()
    first_hour = last_start + timedelta(hours=1) if last_start else None

    energy_rows: list[StatisticData] = []
    cost_rows: list[StatisticData] = []
    day = start_day
    while day < today:
        end = min(day + timedelta(days=_CHUNK_DAYS), today)
        usage = await client.usage(subscription_id, day, end, "15min")
        prices = await client.prices(subscription_id, day, end - timedelta(days=1))
        hours = _hourly(usage.get("data") or [], prices.get("items") or [])
        complete = True
        for hour, (kwh, eur, final) in sorted(hours.items()):
            if first_hour and hour < first_hour:
                continue
            if not final:
                complete = False
                break
            energy_sum += kwh
            cost_sum += eur
            energy_rows.append(StatisticData(start=hour, state=kwh, sum=round(energy_sum, 4)))
            cost_rows.append(StatisticData(start=hour, state=eur, sum=round(cost_sum, 4)))
        if not complete:
            break
        day = end

    if not energy_rows:
        return
    async_add_external_statistics(hass, StatisticMetaData(
        mean_type=StatisticMeanType.NONE, has_sum=True, name=f"{title} {'feed-in' if feed_in else 'consumption'}",
        source=DOMAIN, statistic_id=energy_id, unit_class="energy",
        unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
    ), energy_rows)
    async_add_external_statistics(hass, StatisticMetaData(
        mean_type=StatisticMeanType.NONE, has_sum=True, name=f"{title} {'compensation' if feed_in else 'cost'}",
        source=DOMAIN, statistic_id=cost_id, unit_class=None, unit_of_measurement="EUR",
    ), cost_rows)
    _LOGGER.debug("Imported %s hours of consumption up to %s", len(energy_rows), energy_rows[-1]["start"])


def _hourly(
    usage: list[dict], prices: list[dict]
) -> dict[datetime, tuple[float, float, bool]]:
    """Sum 15-minute consumption per hour, priced with the matching interval."""
    price_at: list[tuple[datetime, float]] = []
    for item in prices:
        start = dt_util.parse_datetime(item["timestamp"])
        if start is not None and item.get("amount") is not None:
            price_at.append((start, item["amount"] / 100))
    price_at.sort()

    def price(when: datetime) -> float:
        current = 0.0
        for start, eur in price_at:
            if start > when:
                break
            current = eur
        return current

    hours: dict[datetime, list] = defaultdict(lambda: [0.0, 0.0, True])
    for row in usage:
        start = dt_util.parse_datetime(row["start"])
        if start is None:
            continue
        hour = start.replace(minute=0, second=0, microsecond=0)
        kwh = float(row.get("usage") or 0.0)
        bucket = hours[hour]
        bucket[0] += kwh
        bucket[1] += kwh * price(start)
        bucket[2] = bucket[2] and row.get("type") == "final"
    return {h: (round(v[0], 4), round(v[1], 4), v[2]) for h, v in hours.items()}
