"""Imports the metered consumption and its cost into the long-term statistics.

Smart meter data arrives a day late, so a sensor can't put it at the right hour.
External statistics can: they appear in the energy dashboard as grid consumption
with the actual cost, hour by hour. Preliminary values are imported too (some stay
preliminary for good, and a gap would stall the dashboard); every run imports the
last days again, so values corrected or finalised later replace them.
"""

from __future__ import annotations

import logging
from collections import defaultdict
from dataclasses import dataclass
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
    statistics_during_period,
)
from homeassistant.const import UnitOfEnergy
from homeassistant.core import HomeAssistant, callback
from homeassistant.util import dt as dt_util

from .api import NomosClient
from .const import DOMAIN, HISTORY_DAYS

_LOGGER = logging.getLogger(__name__)

_CHUNK_DAYS = 14
_RECHECK_DAYS = 7  # imported again on every run, so later corrections arrive


@dataclass(frozen=True)
class MonthTotals:
    """Consumption (kWh) and its cost (EUR, energy price only) per calendar month, from the statistics."""

    this_month_kwh: float | None
    this_month_eur: float | None
    last_month_kwh: float | None
    last_month_eur: float | None
    until: datetime | None  # end of the last hour with data

    def forecast(self, value: float | None) -> float | None:
        """This month's value extrapolated to the whole month."""
        if value is None or self.until is None:
            return None
        local = dt_util.as_local(self.until - timedelta(seconds=1))
        start = dt_util.start_of_local_day(local.date().replace(day=1))
        end = dt_util.start_of_local_day((local.date().replace(day=28) + timedelta(days=4)).replace(day=1))
        done = (self.until - start) / (end - start)
        return round(value / done, 2) if done > 0 else None


def statistic_ids(subscription_id: str) -> tuple[str, str]:
    base = f"{DOMAIN}:{subscription_id.lower()}"
    return f"{base}_consumption", f"{base}_cost"


def invoice_statistic_ids(subscription_id: str) -> tuple[str, str]:
    base = f"{DOMAIN}:{subscription_id.lower()}"
    return f"{base}_invoiced", f"{base}_invoiced_energy"


@callback
def async_import_invoices(hass: HomeAssistant, subscription_id: str, invoices: list[dict], title: str) -> None:
    """Every invoice as a statistic at the start of its period: amounts and kWh per month for graphs."""
    per_start: dict[datetime, list[float]] = defaultdict(lambda: [0.0, 0.0])
    for inv in invoices:
        start = dt_util.parse_datetime(inv.get("period_start") or "")
        if start is None or inv.get("total") is None:
            continue
        bucket = per_start[start.replace(minute=0, second=0, microsecond=0)]
        bucket[0] += float(inv["total"])
        bucket[1] += float(inv.get("usage") or 0.0)
    if not per_start:
        return
    eur_id, kwh_id = invoice_statistic_ids(subscription_id)
    eur_rows: list[StatisticData] = []
    kwh_rows: list[StatisticData] = []
    eur_sum = kwh_sum = 0.0
    for start, (eur, kwh) in sorted(per_start.items()):
        eur_sum += eur
        kwh_sum += kwh
        eur_rows.append(StatisticData(start=start, state=round(eur, 2), sum=round(eur_sum, 2)))
        kwh_rows.append(StatisticData(start=start, state=round(kwh, 3), sum=round(kwh_sum, 3)))
    async_add_external_statistics(hass, StatisticMetaData(
        mean_type=StatisticMeanType.NONE, has_sum=True, name=f"{title} invoiced", source=DOMAIN,
        statistic_id=eur_id, unit_class=None, unit_of_measurement="EUR",
    ), eur_rows)
    async_add_external_statistics(hass, StatisticMetaData(
        mean_type=StatisticMeanType.NONE, has_sum=True, name=f"{title} invoiced consumption", source=DOMAIN,
        statistic_id=kwh_id, unit_class="energy", unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
    ), kwh_rows)


async def async_usage_history(
    hass: HomeAssistant, subscription_id: str, start: datetime, end: datetime, period: str
) -> list[dict]:
    """Consumption and cost per hour/day/week/month from the imported statistics."""
    energy_id, cost_id = statistic_ids(subscription_id)
    rows = await get_instance(hass).async_add_executor_job(
        statistics_during_period, hass, start, end, {energy_id, cost_id}, period, None, {"change"},
    )
    cost = {r["start"]: r.get("change") for r in rows.get(cost_id) or []}
    return [
        {
            "start": dt_util.as_local(dt_util.utc_from_timestamp(r["start"])).isoformat(),
            "consumption_kwh": round(r.get("change") or 0.0, 3),
            "cost_eur": round(cost.get(r["start"]) or 0.0, 2),
        }
        for r in rows.get(energy_id) or []
    ]


async def _last(hass: HomeAssistant, statistic_id: str) -> tuple[datetime | None, float]:
    rows = await get_instance(hass).async_add_executor_job(
        get_last_statistics, hass, 1, statistic_id, True, {"sum"}
    )
    if not rows.get(statistic_id):
        return None, 0.0
    row = rows[statistic_id][0]
    return dt_util.utc_from_timestamp(row["start"]), float(row.get("sum") or 0.0)


async def _sum_before(hass: HomeAssistant, statistic_id: str, hour: datetime) -> float:
    """The running sum up to (excluding) the given hour, 0 before the first row."""
    rows = await get_instance(hass).async_add_executor_job(
        statistics_during_period, hass, hour - timedelta(days=31), hour,
        {statistic_id}, "hour", None, {"sum"},
    )
    found = rows.get(statistic_id) or []
    return float(found[-1].get("sum") or 0.0) if found else 0.0


async def async_import_usage(
    hass: HomeAssistant, client: NomosClient, subscription_id: str, today: date, title: str, feed_in: bool = False
) -> None:
    energy_id, cost_id = statistic_ids(subscription_id)
    last_start, _ = await _last(hass, energy_id)

    recheck = dt_util.start_of_local_day(today - timedelta(days=_RECHECK_DAYS))
    if last_start is None:
        first_hour = dt_util.start_of_local_day(today - timedelta(days=HISTORY_DAYS))
        energy_sum = cost_sum = 0.0
    else:
        first_hour = min(last_start + timedelta(hours=1), recheck)
        energy_sum = await _sum_before(hass, energy_id, first_hour)
        cost_sum = await _sum_before(hass, cost_id, first_hour)

    energy_rows: list[StatisticData] = []
    cost_rows: list[StatisticData] = []
    day = dt_util.as_local(first_hour).date()
    while day < today:
        end = min(day + timedelta(days=_CHUNK_DAYS), today)
        usage = await client.usage(subscription_id, day, end, "15min")
        prices = await client.prices(subscription_id, day, end - timedelta(days=1))
        hours = _hourly(usage.get("data") or [], prices.get("items") or [])
        for hour, (kwh, eur, _final) in sorted(hours.items()):
            if hour < first_hour:
                continue
            energy_sum += kwh
            cost_sum += eur
            energy_rows.append(StatisticData(start=hour, state=kwh, sum=round(energy_sum, 4)))
            cost_rows.append(StatisticData(start=hour, state=eur, sum=round(cost_sum, 4)))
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
    _LOGGER.debug("Imported %s hours of consumption from %s to %s",
                  len(energy_rows), energy_rows[0]["start"], energy_rows[-1]["start"])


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


async def async_month_totals(hass: HomeAssistant, subscription_id: str, today: date) -> MonthTotals:
    energy_id, cost_id = statistic_ids(subscription_id)
    this_month = today.replace(day=1)
    last_month = (this_month - timedelta(days=1)).replace(day=1)
    rows = await get_instance(hass).async_add_executor_job(
        statistics_during_period, hass, dt_util.start_of_local_day(last_month), None,
        {energy_id, cost_id}, "month", None, {"change"},
    )

    def month(statistic_id: str, first: date) -> float | None:
        start = dt_util.start_of_local_day(first).timestamp()
        for row in rows.get(statistic_id) or []:
            if abs(row["start"] - start) < 1:
                return round(row.get("change") or 0.0, 3)
        return None

    last, _ = await _last(hass, energy_id)
    return MonthTotals(
        this_month_kwh=month(energy_id, this_month), this_month_eur=month(cost_id, this_month),
        last_month_kwh=month(energy_id, last_month), last_month_eur=month(cost_id, last_month),
        until=last + timedelta(hours=1) if last else None,
    )
