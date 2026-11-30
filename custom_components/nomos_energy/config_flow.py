"""Setup with a key from the customer portal; one entry per subscription."""

from __future__ import annotations

import logging
from collections.abc import Mapping
from typing import Any

import voluptuous as vol
from homeassistant.config_entries import ConfigEntry, ConfigFlow, ConfigFlowResult, OptionsFlow
from homeassistant.const import CONF_CLIENT_ID, CONF_CLIENT_SECRET
from homeassistant.core import callback
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.selector import (
    NumberSelector,
    NumberSelectorConfig,
    NumberSelectorMode,
    SelectOptionDict,
    SelectSelector,
    SelectSelectorConfig,
    TextSelector,
    TextSelectorConfig,
    TextSelectorType,
)

from .api import NomosAuthError, NomosClient, NomosError
from .const import CONF_FIXED_COSTS, CONF_SUBSCRIPTION, DOMAIN

_LOGGER = logging.getLogger(__name__)

KEY_SCHEMA = vol.Schema({
    vol.Required(CONF_CLIENT_ID): TextSelector(),
    vol.Required(CONF_CLIENT_SECRET): TextSelector(TextSelectorConfig(type=TextSelectorType.PASSWORD)),
})


def subscription_title(sub: dict[str, Any]) -> str:
    """'thermondo · Musterstraße 1' from a retrieved subscription."""
    supplier = (sub.get("supplier") or {}).get("name") if isinstance(sub.get("supplier"), dict) else None
    address = sub.get("address") if isinstance(sub.get("address"), dict) else {}
    street = " ".join(x for x in (address.get("street"), address.get("house_number")) if x)
    feed_in = " (feed-in)" if sub.get("type") == "feed_in" else ""
    return " · ".join(x for x in (supplier or "Nomos", street) if x) + feed_in


class NomosConfigFlow(ConfigFlow, domain=DOMAIN):
    VERSION = 1

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> NomosOptionsFlow:
        return NomosOptionsFlow()

    def __init__(self) -> None:
        self._key: dict[str, str] = {}
        self._subscriptions: dict[str, dict[str, Any]] = {}

    async def _load(self, key: dict[str, str]) -> dict[str, str]:
        """Fetch the subscriptions the key can see; errors for the form."""
        client = NomosClient(async_get_clientsession(self.hass), key[CONF_CLIENT_ID], key[CONF_CLIENT_SECRET])
        try:
            listed = await client.subscriptions()
            self._subscriptions = {}
            for sub in listed:
                if sub.get("status") == "ended":
                    continue
                self._subscriptions[sub["id"]] = await client.subscription(sub["id"])
        except NomosAuthError:
            return {"base": "invalid_auth"}
        except NomosError as err:
            _LOGGER.debug("Nomos not reachable: %s", err)
            return {"base": "cannot_connect"}
        if not self._subscriptions:
            return {"base": "no_subscription"}
        return {}

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            self._key = {k: user_input[k].strip() for k in (CONF_CLIENT_ID, CONF_CLIENT_SECRET)}
            errors = await self._load(self._key)
            if not errors:
                if len(self._subscriptions) == 1:
                    return await self._create(next(iter(self._subscriptions)))
                return await self.async_step_subscription()
        return self.async_show_form(
            step_id="user",
            data_schema=self.add_suggested_values_to_schema(KEY_SCHEMA, user_input),
            errors=errors,
        )

    async def async_step_subscription(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        if user_input is not None:
            return await self._create(user_input[CONF_SUBSCRIPTION])
        options = [
            SelectOptionDict(value=sub_id, label=subscription_title(sub))
            for sub_id, sub in self._subscriptions.items()
        ]
        return self.async_show_form(
            step_id="subscription",
            data_schema=vol.Schema(
                {vol.Required(CONF_SUBSCRIPTION): SelectSelector(SelectSelectorConfig(options=options))}
            ),
        )

    async def _create(self, subscription_id: str) -> ConfigFlowResult:
        await self.async_set_unique_id(subscription_id)
        self._abort_if_unique_id_configured(updates=self._key)
        return self.async_create_entry(
            title=subscription_title(self._subscriptions[subscription_id]),
            data={**self._key, CONF_SUBSCRIPTION: subscription_id},
        )

    async def async_step_reauth(self, entry_data: Mapping[str, Any]) -> ConfigFlowResult:
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        entry = self._get_reauth_entry()
        if user_input is not None:
            key = {k: user_input[k].strip() for k in (CONF_CLIENT_ID, CONF_CLIENT_SECRET)}
            errors = await self._load(key)
            if not errors and entry.unique_id not in self._subscriptions:
                errors = {"base": "wrong_subscription"}
            if not errors:
                return self.async_update_reload_and_abort(entry, data_updates=key)
        return self.async_show_form(
            step_id="reauth_confirm",
            data_schema=self.add_suggested_values_to_schema(
                KEY_SCHEMA, {CONF_CLIENT_ID: entry.data[CONF_CLIENT_ID]}
            ),
            errors=errors,
        )


class NomosOptionsFlow(OptionsFlow):
    """Monthly fixed costs for the invoice forecast; empty takes them from the last invoice."""

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        if user_input is not None:
            return self.async_create_entry(data=user_input)
        schema = vol.Schema({
            vol.Optional(CONF_FIXED_COSTS): NumberSelector(NumberSelectorConfig(
                min=0, max=1000, step=0.01, unit_of_measurement="EUR", mode=NumberSelectorMode.BOX,
            )),
        })
        return self.async_show_form(
            step_id="init", data_schema=self.add_suggested_values_to_schema(schema, self.config_entry.options),
        )
