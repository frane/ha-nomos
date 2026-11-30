"""Client for the Nomos API (https://docs.nomos.energy)."""

from __future__ import annotations

import asyncio
import logging
import time
from datetime import UTC, date, datetime
from typing import Any

import aiohttp
from yarl import URL

from .const import API_BASE, API_VERSION

_LOGGER = logging.getLogger(__name__)

_RETRY_STATUSES = {429, 500, 502, 503, 504}
_RETRIES = 3
_TIMEOUT = aiohttp.ClientTimeout(total=30)


class NomosError(Exception):
    """The API could not be used."""


class NomosConnectionError(NomosError):
    """The API was not reachable or failed."""


class NomosAuthError(NomosError):
    """Client ID or secret were refused."""


class NomosForbiddenError(NomosError):
    """The key may not do this, e.g. a read-only key writing."""


class NomosClient:
    """Customer access with a key from the customer portal (OAuth client credentials)."""

    def __init__(
        self,
        session: aiohttp.ClientSession,
        client_id: str,
        client_secret: str,
        base: str | None = None,
    ) -> None:
        self._session = session
        self._auth = aiohttp.BasicAuth(client_id, client_secret)
        self._base = base or API_BASE
        self._token: str | None = None
        self._token_until = 0.0

    async def _fetch_token(self) -> str:
        try:
            async with self._session.post(
                f"{self._base}/oauth/token",
                auth=self._auth,
                data={"grant_type": "client_credentials"},
                timeout=_TIMEOUT,
            ) as resp:
                if resp.status in (400, 401, 403):
                    raise NomosAuthError(f"token refused: HTTP {resp.status}")
                if resp.status >= 400:
                    raise NomosConnectionError(f"token: HTTP {resp.status}")
                data = await resp.json()
        except (aiohttp.ClientError, TimeoutError) as err:
            raise NomosConnectionError(f"token: {err}") from err
        self._token = data["access_token"]
        self._token_until = time.monotonic() + float(data.get("expires_in", 3600)) - 60
        return self._token

    async def _request(
        self,
        method: str,
        path: str,
        *,
        params: dict[str, str] | None = None,
        json: dict[str, Any] | None = None,
    ) -> Any:
        fresh_token = False
        for attempt in range(_RETRIES + 1):
            if self._token is None or time.monotonic() >= self._token_until:
                await self._fetch_token()
                fresh_token = True
            headers = {"Authorization": f"Bearer {self._token}", "X-API-Version": API_VERSION}
            try:
                async with self._session.request(
                    method, f"{self._base}{path}", params=params, json=json,
                    headers=headers, timeout=_TIMEOUT,
                ) as resp:
                    if resp.status == 401:
                        self._token = None
                        if fresh_token:
                            raise NomosAuthError(f"{path}: HTTP 401")
                        continue
                    if resp.status == 403:
                        raise NomosForbiddenError(f"{path}: {await resp.text()}")
                    if resp.status in _RETRY_STATUSES and attempt < _RETRIES:
                        _LOGGER.debug("%s: HTTP %s, retrying", path, resp.status)
                        await asyncio.sleep(2**attempt)
                        continue
                    if resp.status >= 400:
                        raise NomosConnectionError(f"{path}: HTTP {resp.status} {await resp.text()}")
                    return await resp.json()
            except (aiohttp.ClientError, TimeoutError) as err:
                if attempt < _RETRIES:
                    await asyncio.sleep(2**attempt)
                    continue
                raise NomosConnectionError(f"{path}: {err}") from err
        raise NomosConnectionError(f"{path}: no answer after {_RETRIES} retries")

    async def _list(self, path: str, params: dict[str, str] | None = None) -> list[dict[str, Any]]:
        items: list[dict[str, Any]] = []
        query = {"limit": "100", **(params or {})}
        while True:
            page = await self._request("GET", path, params=query)
            items.extend(page.get("items", []))
            if not page.get("has_more") or not page.get("next_page"):
                return items
            query = {**query, "cursor": page["next_page"]}

    async def subscriptions(self) -> list[dict[str, Any]]:
        return await self._list("/subscriptions")

    async def subscription(self, subscription_id: str) -> dict[str, Any]:
        return await self._request("GET", f"/subscriptions/{subscription_id}")

    async def prices(
        self, subscription_id: str, start: date, end: date, forecast: bool = False
    ) -> dict[str, Any]:
        """Prices from start 00:00 to end 23:59 local time, in ct/kWh including VAT.

        With forecast, priced on Nomos's forecast of the day-ahead auction (up to seven days ahead;
        the supplier has to enable it).
        """
        params = {"start": start.isoformat(), "end": end.isoformat()}
        if forecast:
            params["type"] = "day_ahead_forecast"
        return await self._request("GET", f"/subscriptions/{subscription_id}/prices", params=params)

    async def usage(
        self, subscription_id: str, start: date, end: date, resolution: str = "auto"
    ) -> dict[str, Any]:
        """Consumption from start (inclusive) to end (exclusive), in kWh."""
        return await self._request(
            "GET", f"/subscriptions/{subscription_id}/usage",
            params={"start": start.isoformat(), "end": end.isoformat(), "resolution": resolution},
        )

    async def invoices(self, subscription_id: str) -> list[dict[str, Any]]:
        return await self._list("/invoices", {"filter[subscription][eq]": subscription_id})

    async def grid_fee_reductions(self, subscription_id: str) -> list[dict[str, Any]]:
        return await self._list("/grid-fee-reductions", {"filter[subscription][eq]": subscription_id})

    async def plan(self, plan_id: str) -> dict[str, Any]:
        """The tariff: name and monthly base fee of the supplier (EUR incl. VAT)."""
        return await self._request("GET", f"/plans/{plan_id}")

    async def meter_readings(self, subscription_id: str) -> list[dict[str, Any]]:
        return await self._list("/meter-readings", {"filter[subscription][eq]": subscription_id})

    async def meter_orders(self, subscription_id: str) -> list[dict[str, Any]]:
        """Smart meter orders of the subscription."""
        return await self._list("/meter-orders", {"filter[subscription][eq]": subscription_id})

    async def assets(self, household_id: str) -> list[dict[str, Any]]:
        """Devices of the household: heat pump, wallbox, battery, solar, inverter."""
        return await self._list("/assets", {"filter[household][eq]": household_id})

    async def asset_schedule(self, asset_id: str, start: date, end: date) -> dict[str, Any]:
        """The quarter-hour plan for an asset over Berlin delivery dates."""
        return await self._request(
            "GET", f"/assets/{asset_id}/schedule", params={"start": start.isoformat(), "end": end.isoformat()},
        )

    async def asset_snapshots(self, household_id: str) -> list[dict[str, Any]]:
        """The newest reported values of each asset from the last 24 hours."""
        return await self._list("/asset-snapshots", {"filter[household][eq]": household_id})

    async def invoice_pdf(self, invoice_id: str) -> bytes:
        """The invoice as PDF. The API redirects to a signed storage URL, fetched without our token."""
        if self._token is None or time.monotonic() >= self._token_until:
            await self._fetch_token()
        headers = {"Authorization": f"Bearer {self._token}", "X-API-Version": API_VERSION}
        try:
            async with self._session.get(
                f"{self._base}/invoices/{invoice_id}/file", headers=headers,
                allow_redirects=False, timeout=_TIMEOUT,
            ) as resp:
                if resp.status == 403:
                    raise NomosForbiddenError(f"invoice file: {await resp.text()}")
                if resp.status in (301, 302, 303, 307, 308):
                    location = resp.url.join(URL(resp.headers["Location"]))
                elif resp.status == 200:
                    return await resp.read()
                else:
                    raise NomosConnectionError(f"invoice file: HTTP {resp.status}")
            async with self._session.get(location, timeout=_TIMEOUT) as resp:
                if resp.status != 200:
                    raise NomosConnectionError(f"invoice file download: HTTP {resp.status}")
                return await resp.read()
        except (aiohttp.ClientError, TimeoutError) as err:
            raise NomosConnectionError(f"invoice file: {err}") from err

    async def add_meter_reading(
        self, subscription_id: str, value: float, timestamp: datetime, message: str | None = None
    ) -> dict[str, Any]:
        body: dict[str, Any] = {
            "subscription": subscription_id,
            "value": value,
            # The API wants UTC with a Z suffix.
            "timestamp": timestamp.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%S.000Z"),
        }
        if message:
            body["message"] = message
        return await self._request("POST", "/meter-readings", json=body)
