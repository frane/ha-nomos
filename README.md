# Nomos Energy for Home Assistant

**English** | [Deutsch](README.de.md)

Your **Nomos** electricity tariff in Home Assistant: dynamic prices, metered consumption with cost in the energy dashboard, invoices and the status of your §14a grid fee reduction. Works with tariffs that run on Nomos, such as **thermondo dynamic**, **Svea Strom**, **COPPEN**, **Cloover** or **hansetherm**. If your customer portal says *powered by Nomos* or its address ends in `customerportal.energy`, it is one.

[![Open your Home Assistant instance and open this repository in HACS.](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=frane&repository=ha-nomos&category=integration)

## What you get

All prices are what you actually pay per kWh, in EUR, including VAT, for the 15-minute interval they belong to.

| Entity | What it means |
|---|---|
| **Price** | Your total price right now. Carries `prices_yesterday`, `prices_today`, `prices_tomorrow` and `prices_forecast` (Nomos's forecast for the following days, if your supplier enabled it) (every interval with `start`, `end`, `price`) for charts; tomorrow's prices appear in the early afternoon. |
| **Price energy** | The electricity itself: energy purchase and your supplier's margin |
| **Price grid fee** | The part that goes to the grid operator; lower with §14a module 3 at the cheap times |
| **Price taxes and levies** | Electricity tax, levies and the rest |
| **Next price** | Total price of the next interval |
| **Lowest / highest / average price today** | Over all intervals of today |
| **Consumption yesterday** | kWh your meter recorded yesterday (smart meter only) |
| **Consumption this month / last month** | kWh per calendar month from the imported meter data, up to the end of yesterday (smart meter only) |
| **Cost this month / last month** | What that consumption cost at your price per kWh, without the monthly base fee (smart meter only) |
| **Average price paid this month / last month** | Cost divided by consumption: what a kWh cost you on average, weighted by when you used it |
| **Invoice forecast this month** | Cost forecast plus the monthly fixed costs: what this month's invoice will roughly be |
| **Fixed costs per month** *(diagnostic)* | Base fees beyond the kWh price (supplier, grid operator, metering). Taken from the last invoice (invoice minus consumption at the kWh price), or set them under *Configure* |
| **Supplier base fee** *(diagnostic)* | The monthly base fee of your tariff, if Nomos shows it to your key |
| **Consumption / cost forecast this month** | This month so far, extrapolated to the whole month |
| **Expected annual consumption** *(diagnostic)* | The annual consumption in your contract |
| **Last invoice** | Amount of the newest invoice; period, consumption and status as attributes, plus `invoices` with all invoices |
| **Meter reading** | The newest reading Nomos has (from the grid operator, estimated or reported by you), with the last readings as attributes |
| **Smart meter order** *(diagnostic)* | Where the smart meter order stands, if Nomos ordered one |
| **Contract** *(diagnostic)* | pending, active or ended |
| **Grid fee reduction module 1 / 2 / 3** *(diagnostic)* | Where your §14a application stands: not requested, requested, sent to grid operator, rejected, active, ended. Module 2 is disabled by default, few people use it. |
| **Statistics … consumption / … cost** | Hourly consumption and its cost, for the energy dashboard and graphs (see below) |
| **Statistics … invoiced / … invoiced consumption** | Every invoice at the start of its billing period, for graphs per month |
| **Action: Submit meter reading** | Report a reading, e.g. for an analog meter |
| **Actions: Get prices / consumption and cost / invoices / meter readings** | Return the data itself, for scripts, automations or *Developer tools → Actions*: prices of any days, consumption and cost per hour, day, week or month, every invoice, every meter reading |
| **Action: Get invoice PDF** | Returns an invoice as PDF (base64) in the response, the newest unless you give a number. Administrators only; nothing is stored in Home Assistant |

### Devices

If Nomos knows devices of your household (heat pump, wallbox, battery, solar, inverter), each gets a device of its own. With some tariffs, e.g. thermondo intelligence, Nomos plans what they do every quarter hour:

| Entity | What it means |
|---|---|
| **Plan** | What the device does now: *own control* (no plan), *fixed power*, *solar surplus*, or *own control with limits*. The plan for today and tomorrow is in the attributes. |
| **Steered by Nomos** | On while a Nomos plan is in force |
| **Planned power** | The power the plan expects now, in kW |
| **Power limit / output limit** | Cap on power drawn / delivered in this quarter hour, if the plan sets one |
| **Controlled by**, **Reachable** *(diagnostic)* | What the device last reported to Nomos |
| **Reported power / charge**, **Car connected** | Also reported to Nomos; disabled by default, your own integrations show this live |

Whether your API key may read devices depends on the tariff; if not, they simply don't appear.

Prices are fetched every 15 minutes and switch exactly at the start of each interval. Device plans every 15 minutes too; consumption, invoices, meter readings and §14a hourly.

## Installation

1. In Home Assistant: **HACS** → search **Nomos Energy** → **Download**. Or use the button above.
2. Restart Home Assistant.

<details><summary>Not found in HACS?</summary>

Add it as a custom repository: **HACS** → ⋮ → **Custom repositories** → `https://github.com/frane/ha-nomos`, type **Integration**. Then continue with step 1.
</details>

<details><summary>Without HACS</summary>

Copy `custom_components/nomos_energy` into the `custom_components` folder of your Home Assistant configuration and restart.
</details>

## Setup

**API key** (once). You create it yourself in the customer portal of your tariff.

1. thermondo dynamic: **Profile → API access → Create key**. Other tariffs on Nomos: the same page in their customer portal.
2. Name, e.g. *Home Assistant*. Permission **Read only** is enough; write access only if you want to submit meter readings. The API version doesn't matter.
3. Copy **Client ID** and **Client secret**. The secret is shown only once.

**In Home Assistant:** *Settings → Devices & services → Add integration →* **Nomos Energy**, enter Client ID and secret. If the key sees several contracts (e.g. consumption and feed-in), you pick one; add the integration again for the others.

## Energy dashboard

The smart meter data reaches Nomos a day late. Instead of a sensor that would put it at the wrong time, the integration imports it hour by hour into the statistics, together with what each hour cost at your dynamic price:

*Settings → Dashboards → Energy → Grid consumption → Add*: choose the statistic **… consumption**, and under costs **Use an entity tracking the total costs** → **… cost**.

**Live instead of a day late:** if you have your own meter for the grid connection (e.g. a Shelly Pro 3EM behind the utility meter, or your inverter), use it as grid consumption and pick **Use an entity with current price** → **… Price**. Home Assistant then counts the cost live at your dynamic price, quarter hour by quarter hour. Use either this or the statistics above, not both.

On first setup the last 90 days are imported. Values Nomos still marks as preliminary are imported too; the last 7 days are imported again on every run, so later corrections replace them.

## Charts

**Price: the last 24 hours, now and the next 24 hours** (like the app), with [apexcharts-card](https://github.com/RomRider/apexcharts-card):

```yaml
type: custom:apexcharts-card
header:
  show: true
  title: Electricity price
graph_span: 48h
span:
  start: hour
  offset: -24h
now:
  show: true
  label: Now
series:
  - entity: sensor.YOUR_CONTRACT_price
    name: Price
    type: column
    unit: €/kWh
    float_precision: 3
    data_generator: |
      const a = entity.attributes;
      return [...(a.prices_yesterday || []), ...(a.prices_today || []), ...(a.prices_tomorrow || [])]
        .map(p => [new Date(p.start).getTime(), p.price]);
```

**Consumption and cost per day**, built into Home Assistant:

```yaml
type: statistics-graph
title: Consumption and cost per day
chart_type: bar
period: day
days_to_show: 30
stat_types: [change]
entities:
  - nomos_energy:YOUR_SUBSCRIPTION_consumption
  - nomos_energy:YOUR_SUBSCRIPTION_cost
```

Use `period: month` and `days_to_show: 365` for months. The statistic IDs are listed under *Developer tools → Statistics* (search for "nomos").

## Help

- **Client ID or secret is wrong:** create a new key; the secret can't be shown again.
- **Re-authentication:** if Nomos refuses the key later (deleted or rotated), Home Assistant asks for a new one.
- **Submit meter reading fails with "read-only":** the key needs write permission.
- **Diagnostics:** *Settings → Devices & services → Nomos Energy → ⋮ → Download diagnostics*. Names, addresses, bank details and numbers are removed.

Nomos API documentation: [docs.nomos.energy](https://docs.nomos.energy).

## License

MIT

---

*Not affiliated with Nomos, thermondo or Svea. Nomos and its logo are trademarks of their respective owner; the logo is used only to identify the supported service.*
