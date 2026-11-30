# Nomos Energy für Home Assistant

[English](README.md) | **Deutsch**

Dein **Nomos**-Stromtarif in Home Assistant: dynamische Preise, gemessener Verbrauch mit Kosten im Energie-Dashboard, Rechnungen und der Stand deiner §14a-Netzentgeltreduzierung. Funktioniert mit Tarifen, die auf Nomos laufen, etwa **thermondo dynamic**, **Svea Strom**, **COPPEN**, **Cloover** oder **hansetherm**. Steht in deinem Kundenportal *powered by Nomos* oder endet seine Adresse auf `customerportal.energy`, gehört er dazu.

[![Home Assistant öffnen und dieses Repository in HACS anzeigen.](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=frane&repository=ha-nomos&category=integration)

## Was du bekommst

| | |
|---|---|
| **Preis** | Aktueller Preis in EUR/kWh inkl. MwSt., auch aufgeteilt in Energie, Netzentgelt, Steuern und Umlagen; nächster Preis; niedrigster, höchster und durchschnittlicher Preis heute. Der Preis-Sensor enthält alle Intervalle von heute und morgen für Diagramme. |
| **Energie-Dashboard** | Dein gemessener Verbrauch und was er tatsächlich gekostet hat, Stunde für Stunde, als Statistik (nur Smart Meter, siehe unten) |
| **Verbrauch gestern** | kWh (Smart Meter) |
| **Letzte Rechnung** | Betrag, mit Zeitraum, Verbrauch und Status als Attribute |
| **§14a-Netzentgeltreduzierung** | Stand von Modul 1, 2 und 3 (nicht beantragt, beantragt, an Netzbetreiber weitergeleitet, abgelehnt, aktiv, beendet), unter *Diagnose*; Modul 2 ist standardmäßig deaktiviert |
| **Aktion** | *Zählerstand melden*, z. B. bei einem analogen Zähler |

Die Preise werden alle 15 Minuten geholt und wechseln genau zu Beginn jedes Intervalls. Verbrauch, Rechnungen und §14a stündlich.

## Installation

1. In Home Assistant: **HACS** → **Nomos Energy** suchen → **Herunterladen**. Oder über den Button oben.
2. Home Assistant neu starten.

<details><summary>In HACS nicht gefunden?</summary>

Als benutzerdefiniertes Repository hinzufügen: **HACS** → ⋮ → **Benutzerdefinierte Repositories** → `https://github.com/frane/ha-nomos`, Typ **Integration**. Dann weiter mit Schritt 1.
</details>

<details><summary>Ohne HACS</summary>

`custom_components/nomos_energy` in den Ordner `custom_components` deiner Home-Assistant-Konfiguration kopieren und neu starten.
</details>

## Einrichtung

**API-Schlüssel** (einmalig). Den legst du selbst im Kundenportal deines Tarifs an.

1. thermondo dynamic: **Profil → API-Zugriff → Schlüssel erstellen**. Andere Tarife auf Nomos: dieselbe Seite in deren Kundenportal.
2. Name, z. B. *Home Assistant*. Berechtigung **Nur lesen** reicht; Schreibrecht nur, wenn du Zählerstände melden willst. Die API-Version ist egal.
3. **Client ID** und **Client Secret** kopieren. Das Secret wird nur einmal angezeigt.

**In Home Assistant:** *Einstellungen → Geräte & Dienste → Integration hinzufügen →* **Nomos Energy**, Client ID und Secret eintragen. Sieht der Schlüssel mehrere Verträge (z. B. Bezug und Einspeisung), wählst du einen aus; für die anderen fügst du die Integration erneut hinzu.

## Energie-Dashboard

Die Smart-Meter-Daten kommen einen Tag verspätet bei Nomos an. Statt eines Sensors, der sie zur falschen Zeit zeigen würde, schreibt die Integration sie Stunde für Stunde in die Statistik, zusammen mit dem, was jede Stunde zu deinem dynamischen Preis gekostet hat:

*Einstellungen → Dashboards → Energie → Netzbezug → Hinzufügen*: Statistik **… consumption** wählen und bei den Kosten **Entität mit den Gesamtkosten verwenden** → **… cost**.

Bei der ersten Einrichtung werden die letzten 90 Tage übernommen. Werte kommen erst dazu, wenn sie endgültig sind.

## Preisdiagramm

Mit [apexcharts-card](https://github.com/RomRider/apexcharts-card):

```yaml
type: custom:apexcharts-card
graph_span: 2d
span:
  start: day
now:
  show: true
series:
  - entity: sensor.DEIN_VERTRAG_strompreis
    type: column
    data_generator: |
      return [...entity.attributes.prices_today, ...entity.attributes.prices_tomorrow]
        .map(p => [new Date(p.start).getTime(), p.price]);
```

## Hilfe

- **Client ID oder Secret ist falsch:** einen neuen Schlüssel anlegen; das Secret lässt sich nicht erneut anzeigen.
- **Erneute Anmeldung:** Lehnt Nomos den Schlüssel später ab (gelöscht oder erneuert), fragt Home Assistant nach einem neuen.
- **Zählerstand melden schlägt mit „nur lesend“ fehl:** Der Schlüssel braucht Schreibrecht.
- **Diagnose:** *Einstellungen → Geräte & Dienste → Nomos Energy → ⋮ → Diagnose herunterladen*. Namen, Adressen, Bankdaten und Nummern werden entfernt.

Nomos-API-Dokumentation: [docs.nomos.energy](https://docs.nomos.energy).

## Lizenz

MIT

---

*Kein offizielles Projekt von Nomos, thermondo oder Svea. Nomos und das Nomos-Logo sind Marken ihres jeweiligen Inhabers; das Logo dient nur dazu, den unterstützten Dienst zu kennzeichnen.*
