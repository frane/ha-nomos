# Nomos Energy for Home Assistant

**English** | [Deutsch](README.de.md)

Your **Nomos** electricity tariff in Home Assistant: dynamic prices, metered consumption with cost in the energy dashboard, invoices and the status of your §14a grid fee reduction. Works with tariffs that run on Nomos, such as **thermondo dynamic**, **Svea Strom**, **COPPEN**, **Cloover** or **hansetherm**. If your customer portal says *powered by Nomos* or its address ends in `customerportal.energy`, it is one.

[![Open your Home Assistant instance and open this repository in HACS.](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=frane&repository=ha-nomos&category=integration)

## What you get

| | |
|---|---|
| **Price** | Current price in EUR/kWh incl. VAT, also split into energy, grid fee, taxes and levies; next price; lowest, highest and average price today. The price sensor carries all intervals of today and tomorrow for charts. |
| **Energy dashboard** | Your metered consumption and its actual cost, hour by hour, as statistics (smart meter only, see below) |
| **Consumption yesterday** | kWh (smart meter) |
| **Last invoice** | Amount, with period, consumption and status as attributes |
| **§14a grid fee reduction** | Status of module 1, 2 and 3 (not requested, requested, sent to grid operator, rejected, active, ended), under *Diagnostic*; module 2 is disabled by default |
| **Action** | *Submit meter reading*, e.g. for an analog meter |

Prices update every 15 minutes and switch exactly at the start of each interval. Consumption, invoices and §14a are fetched hourly.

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

On first setup the last 90 days are imported. Values are only imported once final.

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
