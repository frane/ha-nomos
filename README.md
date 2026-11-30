# Nomos Energy for Home Assistant

**English** | [Deutsch](README.de.md)

Your **Nomos** electricity tariff in Home Assistant: dynamic prices, metered consumption with cost in the energy dashboard, invoices and the status of your §14a grid fee reduction. Works with tariffs that run on Nomos, such as **thermondo dynamic**, **Svea Strom**, **COPPEN**, **Cloover** or **hansetherm**. If your customer portal says *powered by Nomos* or its address ends in `customerportal.energy`, it is one.

[![Open your Home Assistant instance and open this repository in HACS.](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=frane&repository=ha-nomos&category=integration)

## What you get

All prices are what you actually pay per kWh, in EUR, including VAT, for the 15-minute interval they belong to.

| Entity | What it means |
|---|---|
| **Price** | Your total price right now. Carries `prices_today` and `prices_tomorrow` (every interval with `start`, `end`, `price`) for charts; tomorrow's prices appear in the early afternoon. |
| **Price energy** | The electricity itself: energy purchase and your supplier's margin |
| **Price grid fee** | The part that goes to the grid operator; lower with §14a module 3 at the cheap times |
| **Price taxes and levies** | Electricity tax, levies and the rest |
| **Next price** | Total price of the next interval |
| **Lowest / highest / average price today** | Over all intervals of today |
| **Consumption yesterday** | kWh your meter recorded yesterday (smart meter only) |
| **Last invoice** | Amount of the newest invoice; period, consumption and status as attributes |
| **Contract** *(diagnostic)* | pending, active or ended |
| **Grid fee reduction module 1 / 2 / 3** *(diagnostic)* | Where your §14a application stands: not requested, requested, sent to grid operator, rejected, active, ended. Module 2 is disabled by default, few people use it. |
| **Statistics … consumption / … cost** | Hourly consumption and its cost for the energy dashboard (see below) |
| **Action: Submit meter reading** | Report a reading, e.g. for an analog meter |

Prices are fetched every 15 minutes and switch exactly at the start of each interval. Consumption, invoices and §14a are fetched hourly.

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

On first setup the last 90 days are imported. Values Nomos still marks as preliminary are imported too; the last 7 days are imported again on every run, so later corrections replace them.

## Price chart

With [apexcharts-card](https://github.com/RomRider/apexcharts-card):

```yaml
type: custom:apexcharts-card
graph_span: 2d
span:
  start: day
now:
  show: true
series:
  - entity: sensor.YOUR_CONTRACT_price
    type: column
    data_generator: |
      return [...entity.attributes.prices_today, ...entity.attributes.prices_tomorrow]
        .map(p => [new Date(p.start).getTime(), p.price]);
```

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
