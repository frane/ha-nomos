"""Config flow, entities, statistics, reauth and the meter reading action."""

from __future__ import annotations

import base64
from datetime import UTC, date, datetime

import pytest
from homeassistant import config_entries
from homeassistant.components.recorder.statistics import get_last_statistics
from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import CONF_CLIENT_ID, CONF_CLIENT_SECRET
from homeassistant.core import Context
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.exceptions import ServiceValidationError, Unauthorized
from pytest_homeassistant_custom_component.common import async_fire_time_changed
from pytest_homeassistant_custom_component.components.recorder.common import async_wait_recording_done

from custom_components.nomos_energy.const import CONF_SUBSCRIPTION, DOMAIN
from custom_components.nomos_energy.diagnostics import async_get_config_entry_diagnostics
from custom_components.nomos_energy.statistics import statistic_ids

from .conftest import CLIENT_ID, SECRET, SUB, SUBSCRIPTION

NOW = "2026-11-30 09:07:00+00:00"  # 10:07 in Berlin


def _state(hass, entity_id):
    st = hass.states.get(entity_id)
    assert st is not None, f"{entity_id} missing; have {sorted(hass.states.async_entity_ids())}"
    return st


async def _setup(hass, entry):
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.LOADED


async def _key_step(hass, secret=SECRET):
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_USER})
    return await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_CLIENT_ID: f" {CLIENT_ID} ", CONF_CLIENT_SECRET: secret})


@pytest.mark.freeze_time(NOW)
async def test_config_flow(hass, nomos):
    result = await _key_step(hass)
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == "thermondo · Musterstraße 1"
    assert result["data"] == {CONF_CLIENT_ID: CLIENT_ID, CONF_CLIENT_SECRET: SECRET, CONF_SUBSCRIPTION: SUB}
    assert result["result"].unique_id == SUB


async def test_config_flow_wrong_key(hass, nomos):
    result = await _key_step(hass, "wrong")
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "invalid_auth"}


async def test_config_flow_unreachable(hass, socket_enabled, monkeypatch):
    from custom_components.nomos_energy import api
    monkeypatch.setattr(api, "API_BASE", "http://127.0.0.1:1")
    monkeypatch.setattr(api, "_RETRIES", 0)
    result = await _key_step(hass)
    assert result["errors"] == {"base": "cannot_connect"}


async def test_config_flow_picks_one_of_several_contracts(hass, nomos):
    feed_in = {**SUBSCRIPTION, "id": "sub_feedin", "type": "feed_in"}
    nomos.subscriptions.append({**nomos.subscriptions[0], "id": "sub_feedin", "type": "feed_in"})
    nomos.subscriptions.append({**nomos.subscriptions[0], "id": "sub_old", "status": "ended"})
    nomos.details["sub_feedin"] = feed_in
    result = await _key_step(hass)
    assert result["type"] is FlowResultType.FORM and result["step_id"] == "subscription"
    options = result["data_schema"].schema[CONF_SUBSCRIPTION].config["options"]
    assert [o["label"] for o in options] == ["thermondo · Musterstraße 1", "thermondo · Musterstraße 1 (feed-in)"]
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {CONF_SUBSCRIPTION: "sub_feedin"})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"][CONF_SUBSCRIPTION] == "sub_feedin"


async def test_options(hass, nomos, entry):
    await _setup(hass, entry)
    result = await hass.config_entries.options.async_init(entry.entry_id)
    result = await hass.config_entries.options.async_configure(result["flow_id"], {"fixed_costs": 15.5})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert entry.options == {"fixed_costs": 15.5}


async def test_config_flow_once_per_contract(hass, nomos, entry):
    result = await _key_step(hass)
    assert result["type"] is FlowResultType.ABORT and result["reason"] == "already_configured"


@pytest.mark.freeze_time(NOW)
async def test_entities(hass, nomos, entry):
    await _setup(hass, entry)
    price = _state(hass, "sensor.thermondo_musterstrasse_1_price")
    assert float(price.state) == 0.40  # 10:00 local
    assert price.attributes["unit_of_measurement"] == "EUR/kWh"
    assert len(price.attributes["prices_today"]) == 96
    assert len(price.attributes["prices_tomorrow"]) == 96
    assert len(price.attributes["prices_yesterday"]) == 96
    # forecast only after the last known price: 1 Dec .. 7 Dec
    forecast = price.attributes["prices_forecast"]
    assert len(forecast) == 6 * 96 and forecast[0]["start"] == "2026-12-01T23:00:00+00:00"
    assert forecast[0]["price"] == 0.35
    assert float(_state(hass, "sensor.thermondo_musterstrasse_1_price_energy").state) == 0.20
    assert float(_state(hass, "sensor.thermondo_musterstrasse_1_price_grid_fee").state) == 0.12
    assert float(_state(hass, "sensor.thermondo_musterstrasse_1_price_taxes_and_levies").state) == 0.08
    assert float(_state(hass, "sensor.thermondo_musterstrasse_1_lowest_price_today").state) == 0.30
    assert float(_state(hass, "sensor.thermondo_musterstrasse_1_highest_price_today").state) == 0.53
    assert float(_state(hass, "sensor.thermondo_musterstrasse_1_average_price_today").state) == 0.415
    assert float(_state(hass, "sensor.thermondo_musterstrasse_1_consumption_yesterday").state) == 24
    invoice = _state(hass, "sensor.thermondo_musterstrasse_1_last_invoice")
    assert float(invoice.state) == 325.08 and invoice.attributes["invoice_number"] == "A-002"
    assert _state(hass, "sensor.thermondo_musterstrasse_1_grid_fee_reduction_module_1").state == "ordered"
    assert _state(hass, "sensor.thermondo_musterstrasse_1_grid_fee_reduction_module_3").state == "none"
    assert _state(hass, "sensor.thermondo_musterstrasse_1_contract").state == "active"
    assert [i["invoice_number"] for i in invoice.attributes["invoices"]] == ["A-002", "A-001"]
    reading = _state(hass, "sensor.thermondo_musterstrasse_1_meter_reading")
    assert float(reading.state) == 3120.5
    assert reading.attributes["date"] == "2026-11-01" and reading.attributes["source"] == "grid_estimation"
    assert _state(hass, "sensor.thermondo_musterstrasse_1_smart_meter_order").state == "activated"


@pytest.mark.freeze_time(NOW)
async def test_month_totals(hass, nomos, entry):
    await _setup(hass, entry)
    await async_wait_recording_done(hass)
    await entry.runtime_data.async_refresh()  # totals are read after the import has been written
    await hass.async_block_till_done()
    p = "sensor.thermondo_musterstrasse_1_"
    assert float(_state(hass, p + "consumption_this_month").state) == pytest.approx(29 * 24)
    assert float(_state(hass, p + "consumption_last_month").state) == pytest.approx(31 * 24 + 1)
    assert float(_state(hass, p + "cost_this_month").state) == pytest.approx(29 * 9.96)
    assert float(_state(hass, p + "cost_last_month").state) == pytest.approx(31 * 9.96 + 0.32)
    month = _state(hass, p + "consumption_this_month")
    assert month.attributes["state_class"] == "total" and month.attributes["last_reset"] == "2026-11-01T00:00:00+01:00"
    assert float(_state(hass, p + "average_price_paid_this_month").state) == pytest.approx(9.96 / 24, abs=1e-4)
    # 29 of 30 days done
    forecast = float(_state(hass, p + "consumption_forecast_this_month").state)
    assert forecast == pytest.approx(29 * 24 * 30 / 29, abs=0.01)
    assert float(_state(hass, p + "expected_annual_consumption").state) == 9000
    # invoices as statistics, one per billing period
    invoiced = await _last(hass, "nomos_energy:" + SUB + "_invoiced")
    assert invoiced["sum"] == pytest.approx(160.2 + 325.08)
    # fixed costs from the October invoice: 325.08 minus October at the kWh price
    assert float(_state(hass, p + "fixed_costs_per_month").state) == pytest.approx(325.08 - (31 * 9.96 + 0.32))
    assert float(_state(hass, p + "invoice_forecast_this_month").state) == pytest.approx(30 * 9.96 + 16.0, abs=0.01)
    assert float(_state(hass, p + "supplier_base_fee").state) == 10.99
    # configured fixed costs win
    hass.config_entries.async_update_entry(entry, options={"fixed_costs": 20})
    await hass.async_block_till_done()
    await entry.runtime_data.async_refresh()
    assert float(_state(hass, p + "invoice_forecast_this_month").state) == pytest.approx(30 * 9.96 + 20, abs=0.01)


@pytest.mark.freeze_time(NOW)
async def test_data_actions(hass, nomos, entry):
    await _setup(hass, entry)
    await async_wait_recording_done(hass)
    call = {"config_entry_id": entry.entry_id}
    prices = await hass.services.async_call(
        DOMAIN, "get_prices", {**call, "start": "2026-11-29", "end": "2026-11-30"}, blocking=True, return_response=True)
    assert len(prices["prices"]) == 192 and prices["prices"][0]["price"] == 0.30
    assert prices["prices"][0]["grid_fee"] == 0.12
    usage = await hass.services.async_call(
        DOMAIN, "get_usage", {**call, "start": "2026-10-01", "end": "2026-11-29", "period": "month"},
        blocking=True, return_response=True)
    assert [round(u["consumption_kwh"]) for u in usage["usage"]] == [745, 696]
    days = await hass.services.async_call(
        DOMAIN, "get_usage", {**call, "start": "2026-11-28"}, blocking=True, return_response=True)
    assert days["usage"][0]["consumption_kwh"] == 24 and days["usage"][0]["cost_eur"] == 9.96
    invoices = await hass.services.async_call(DOMAIN, "get_invoices", call, blocking=True, return_response=True)
    assert [i["invoice_number"] for i in invoices["invoices"]] == ["A-002", "A-001"]
    readings = await hass.services.async_call(DOMAIN, "get_meter_readings", call, blocking=True, return_response=True)
    assert readings["meter_readings"][0]["value"] == 3120.5
    with pytest.raises(ServiceValidationError):
        await hass.services.async_call(
            DOMAIN, "get_prices", {**call, "start": "2026-11-30", "end": "2026-11-01"}, blocking=True,
            return_response=True)


@pytest.mark.freeze_time(NOW)
async def test_devices(hass, nomos, entry):
    await _setup(hass, entry)
    plan = _state(hass, "sensor.heat_pump_plan")
    assert plan.state == "local"
    assert plan.attributes["max_in_kw"] == 4.2 and plan.attributes["author"] == "nomos"
    assert len(plan.attributes["plan_today"]) == 8
    assert float(_state(hass, "sensor.heat_pump_planned_power").state) == 2.5
    assert float(_state(hass, "sensor.heat_pump_power_limit").state) == 4.2
    assert _state(hass, "binary_sensor.heat_pump_steered_by_nomos").state == "on"
    assert _state(hass, "binary_sensor.heat_pump_reachable").state == "on"
    assert _state(hass, "sensor.heat_pump_controlled_by").state == "schedule"
    assert _state(hass, "sensor.wallbox_plan").state == "setpoint"
    assert float(_state(hass, "sensor.wallbox_planned_power").state) == 7
    # the household meter points and decommissioned devices are left out
    assert not [e for e in hass.states.async_entity_ids() if "battery" in e or "household" in e]


async def test_devices_follow_the_plan(hass, nomos, entry, freezer):
    freezer.move_to("2026-11-30 09:14:30+00:00")  # 10:14 local, last quarter of the wallbox plan
    await _setup(hass, entry)
    assert _state(hass, "binary_sensor.wallbox_steered_by_nomos").state == "on"
    freezer.move_to("2026-11-30 09:15:02+00:00")
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert _state(hass, "binary_sensor.wallbox_steered_by_nomos").state == "off"
    assert _state(hass, "sensor.wallbox_plan").state == "own"


@pytest.mark.freeze_time(NOW)
async def test_devices_hidden_from_the_key(hass, nomos, entry):
    nomos.assets_forbidden = True
    await _setup(hass, entry)
    assert not hass.states.async_entity_ids("binary_sensor")
    assert _state(hass, "sensor.thermondo_musterstrasse_1_price").state != "unavailable"


@pytest.mark.freeze_time(NOW)
async def test_get_invoice_pdf(hass, nomos, entry, tmp_path, hass_read_only_user):
    hass.config.media_dirs = {"local": str(tmp_path)}
    await _setup(hass, entry)
    result = await hass.services.async_call(
        DOMAIN, "get_invoice_pdf", {"config_entry_id": entry.entry_id}, blocking=True, return_response=True)
    assert result["invoice_number"] == "A-002"
    assert result["filename"] == "A-002.pdf"
    assert result["content_type"] == "application/pdf"
    assert base64.b64decode(result["content"]) == b"%PDF-1.7 inv_2.pdf"
    result = await hass.services.async_call(
        DOMAIN, "get_invoice_pdf", {"config_entry_id": entry.entry_id, "invoice_number": "A-001"},
        blocking=True, return_response=True)
    assert result["invoice_number"] == "A-001"
    # Nothing lands in the media folder.
    assert not any(tmp_path.iterdir())
    with pytest.raises(ServiceValidationError):
        await hass.services.async_call(
            DOMAIN, "get_invoice_pdf", {"config_entry_id": entry.entry_id, "invoice_number": "X"},
            blocking=True, return_response=True)
    # Only administrators may fetch invoices.
    with pytest.raises(Unauthorized):
        await hass.services.async_call(
            DOMAIN, "get_invoice_pdf", {"config_entry_id": entry.entry_id}, blocking=True, return_response=True,
            context=Context(user_id=hass_read_only_user.id))


async def test_price_follows_the_clock(hass, nomos, entry, freezer):
    freezer.move_to("2026-11-30 09:59:30+00:00")  # 10:59 local
    await _setup(hass, entry)
    assert float(_state(hass, "sensor.thermondo_musterstrasse_1_price").state) == 0.40
    assert float(_state(hass, "sensor.thermondo_musterstrasse_1_next_price").state) == 0.41
    freezer.move_to("2026-11-30 10:00:02+00:00")
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert float(_state(hass, "sensor.thermondo_musterstrasse_1_price").state) == 0.41


async def _last(hass, statistic_id):
    rows = await hass.async_add_executor_job(get_last_statistics, hass, 1, statistic_id, True, {"sum", "state"})
    return rows[statistic_id][0]


@pytest.mark.freeze_time(NOW)
async def test_statistics(hass, nomos, entry, freezer):
    nomos.preliminary_from = date(2026, 11, 29)  # yesterday not final yet: 0.8 instead of 1 kWh per hour
    await _setup(hass, entry)
    await async_wait_recording_done(hass)
    energy_id, cost_id = statistic_ids(SUB)
    energy, cost = await _last(hass, energy_id), await _last(hass, cost_id)
    # 1 Sept .. 29 Nov local: 90 days, one with 25 hours (end of summer time on 25 Oct)
    assert energy["sum"] == pytest.approx(89 * 24 + 1 + 24 * 0.8)
    assert cost["sum"] == pytest.approx(89 * 9.96 + 0.32 + 9.96 * 0.8)
    assert datetime.fromtimestamp(energy["start"], UTC).isoformat() == "2026-11-29T22:00:00+00:00"  # 23:00 local
    # later the 29th is final: it replaces the preliminary values, nothing is counted twice
    nomos.preliminary_from = None
    freezer.move_to("2026-11-30 10:20:00+00:00")
    await entry.runtime_data.async_refresh()
    await async_wait_recording_done(hass)
    assert (await _last(hass, energy_id))["sum"] == pytest.approx(90 * 24 + 1)
    assert (await _last(hass, cost_id))["sum"] == pytest.approx(90 * 9.96 + 0.32)


@pytest.mark.freeze_time(NOW)
async def test_statistics_continue_past_a_preliminary_day(hass, nomos, entry):
    nomos.preliminary_days = {date(2026, 9, 17)}  # stays preliminary for good
    await _setup(hass, entry)
    await async_wait_recording_done(hass)
    energy = await _last(hass, statistic_ids(SUB)[0])
    assert energy["sum"] == pytest.approx(89 * 24 + 1 + 24 * 0.8)
    assert datetime.fromtimestamp(energy["start"], UTC).isoformat() == "2026-11-29T22:00:00+00:00"


@pytest.mark.freeze_time(NOW)
async def test_reauth(hass, nomos, entry):
    await _setup(hass, entry)
    nomos.secret = "rotated"
    entry.runtime_data._slow_at = None
    entry.runtime_data.client._token = None
    await entry.runtime_data.async_refresh()
    await hass.async_block_till_done()
    flows = hass.config_entries.flow.async_progress()
    assert [f["context"]["source"] for f in flows] == ["reauth"]
    result = await hass.config_entries.flow.async_configure(
        flows[0]["flow_id"], {CONF_CLIENT_ID: CLIENT_ID, CONF_CLIENT_SECRET: "rotated"})
    assert result["type"] is FlowResultType.ABORT and result["reason"] == "reauth_successful"
    assert entry.data[CONF_CLIENT_SECRET] == "rotated"


@pytest.mark.freeze_time(NOW)
async def test_submit_meter_reading(hass, nomos, entry):
    await _setup(hass, entry)
    call = {"config_entry_id": entry.entry_id, "value": 12345.6, "timestamp": "2026-11-30 08:00:00"}
    with pytest.raises(ServiceValidationError) as err:
        await hass.services.async_call(DOMAIN, "submit_meter_reading", call, blocking=True)
    assert err.value.translation_key == "read_only_key"
    nomos.read_only = False
    result = await hass.services.async_call(
        DOMAIN, "submit_meter_reading", call, blocking=True, return_response=True)
    assert nomos.readings == [{"subscription": SUB, "value": 12345.6, "timestamp": "2026-11-30T07:00:00.000Z"}]
    assert result["id"] == "mr_1"


@pytest.mark.freeze_time(NOW)
async def test_diagnostics_hide_personal_data(hass, nomos, entry):
    await _setup(hass, entry)
    diag = await async_get_config_entry_diagnostics(hass, entry)
    text = str(diag)
    for secret in (SECRET, CLIENT_ID, "Mustermann", "max@example.com", "DE00123", "Musterstraße", "50000000001",
                   "SN-1"):
        assert secret not in text
    assert diag["grid_fee_reductions"][1]["status"] == "ordered"
