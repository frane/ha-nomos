# Nomos Energy für Home Assistant

[English](README.md) | **Deutsch**

Dein **Nomos**-Stromtarif in Home Assistant: dynamische Preise, gemessener Verbrauch mit Kosten im Energie-Dashboard, Rechnungen und der Stand deiner §14a-Netzentgeltreduzierung. Funktioniert mit Tarifen, die auf Nomos laufen, etwa **thermondo dynamic**, **Svea Strom**, **COPPEN**, **Cloover** oder **hansetherm**. Steht in deinem Kundenportal *powered by Nomos* oder endet seine Adresse auf `customerportal.energy`, gehört er dazu.

[![Home Assistant öffnen und dieses Repository in HACS anzeigen.](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=frane&repository=ha-nomos&category=integration)

## Was du bekommst

Alle Preise sind das, was du tatsächlich pro kWh zahlst, in EUR inkl. MwSt., für das jeweilige 15-Minuten-Intervall.

| Entität | Bedeutung |
|---|---|
| **Strompreis** | Dein Gesamtpreis jetzt. Enthält `prices_yesterday`, `prices_today`, `prices_tomorrow` und `prices_forecast` (Nomos-Prognose für die Tage danach, falls dein Anbieter sie freigeschaltet hat) (jedes Intervall mit `start`, `end`, `price`) für Diagramme; die Preise für morgen kommen am frühen Nachmittag. |
| **Preis Energie** | Der Strom selbst: Einkauf und Marge deines Anbieters |
| **Preis Netzentgelt** | Der Anteil für den Netzbetreiber; mit §14a Modul 3 zu den günstigen Zeiten niedriger |
| **Preis Steuern und Umlagen** | Stromsteuer, Umlagen und der Rest |
| **Nächster Preis** | Gesamtpreis des nächsten Intervalls |
| **Niedrigster / höchster / durchschnittlicher Preis heute** | Über alle Intervalle von heute |
| **Verbrauch gestern** | kWh, die dein Zähler gestern gemessen hat (nur Smart Meter) |
| **Verbrauch diesen / letzten Monat** | kWh pro Kalendermonat aus den übernommenen Zählerdaten, bis Ende gestern (nur Smart Meter) |
| **Kosten diesen / letzten Monat** | Was dieser Verbrauch zu deinem kWh-Preis gekostet hat, ohne monatliche Grundgebühr (nur Smart Meter) |
| **Bezahlter Durchschnittspreis diesen / letzten Monat** | Kosten geteilt durch Verbrauch: was eine kWh dich im Schnitt gekostet hat, gewichtet danach, wann du sie verbraucht hast |
| **Rechnung Prognose diesen Monat** | Kostenprognose plus monatliche Fixkosten: ungefähr deine Rechnung für diesen Monat |
| **Fixkosten pro Monat** *(Diagnose)* | Grundgebühren zusätzlich zum kWh-Preis (Anbieter, Netzbetreiber, Messstelle). Aus der letzten Rechnung abgeleitet (Rechnung minus Verbrauch zum kWh-Preis), oder unter *Konfigurieren* selbst eintragen |
| **Grundgebühr Anbieter** *(Diagnose)* | Die monatliche Grundgebühr deines Tarifs, falls Nomos sie für deinen Schlüssel zeigt |
| **Verbrauch / Kosten Prognose diesen Monat** | Der Monat bis jetzt, hochgerechnet auf den ganzen Monat |
| **Erwarteter Jahresverbrauch** *(Diagnose)* | Der Jahresverbrauch aus deinem Vertrag |
| **Letzte Rechnung** | Betrag der neuesten Rechnung; Zeitraum, Verbrauch und Status als Attribute, dazu `invoices` mit allen Rechnungen |
| **Zählerstand** | Der neueste Zählerstand bei Nomos (vom Netzbetreiber, geschätzt oder von dir gemeldet), die letzten Stände als Attribute |
| **Smart-Meter-Bestellung** *(Diagnose)* | Stand der Smart-Meter-Bestellung, falls Nomos eine aufgegeben hat |
| **Vertrag** *(Diagnose)* | ausstehend, aktiv oder beendet |
| **Netzentgeltreduzierung Modul 1 / 2 / 3** *(Diagnose)* | Stand deines §14a-Antrags: nicht beantragt, beantragt, an Netzbetreiber weitergeleitet, abgelehnt, aktiv, beendet. Modul 2 ist standardmäßig deaktiviert, das nutzen wenige. |
| **Statistik … consumption / … cost** | Stündlicher Verbrauch und seine Kosten, fürs Energie-Dashboard und Diagramme (siehe unten) |
| **Statistik … invoiced / … invoiced consumption** | Jede Rechnung zum Beginn ihres Abrechnungszeitraums, für Diagramme pro Monat |
| **Aktion: Zählerstand melden** | Zählerstand übermitteln, z. B. bei einem analogen Zähler |
| **Aktionen: Preise / Verbrauch und Kosten / Rechnungen / Zählerstände abrufen** | Liefern die Daten selbst, für Skripte, Automationen oder *Entwicklerwerkzeuge → Aktionen*: Preise beliebiger Tage, Verbrauch und Kosten pro Stunde, Tag, Woche oder Monat, alle Rechnungen, alle Zählerstände |
| **Aktion: Rechnung als PDF abrufen** | Liefert eine Rechnung als PDF (Base64) in der Antwort, die neueste, wenn du keine Nummer angibst. Nur für Administratoren, in Home Assistant wird nichts gespeichert |

### Geräte

Kennt Nomos Geräte deines Haushalts (Wärmepumpe, Wallbox, Batterie, PV-Anlage, Wechselrichter), bekommt jedes ein eigenes Gerät. Bei manchen Tarifen, z. B. mit thermondo intelligence, plant Nomos jede Viertelstunde, was sie tun:

| Entität | Bedeutung |
|---|---|
| **Plan** | Was das Gerät gerade tut: *eigene Regelung* (kein Plan), *feste Leistung*, *PV-Überschuss* oder *eigene Regelung mit Grenzen*. Der Plan für heute und morgen steht in den Attributen. |
| **Von Nomos gesteuert** | An, solange ein Nomos-Plan gilt |
| **Geplante Leistung** | Die Leistung, die der Plan jetzt erwartet, in kW |
| **Leistungsgrenze / Abgabegrenze** | Obergrenze für Bezug / Abgabe in dieser Viertelstunde, falls der Plan eine setzt |
| **Gesteuert von**, **Erreichbar** *(Diagnose)* | Was das Gerät zuletzt an Nomos gemeldet hat |
| **Gemeldete Leistung / Ladestand**, **Auto angeschlossen** | Ebenfalls an Nomos gemeldet; standardmäßig aus, deine eigenen Integrationen zeigen das live |

Ob dein API-Schlüssel Geräte lesen darf, hängt vom Tarif ab; wenn nicht, tauchen sie einfach nicht auf.

Die Preise werden alle 15 Minuten geholt und wechseln genau zu Beginn jedes Intervalls. Gerätepläne ebenfalls alle 15 Minuten; Verbrauch, Rechnungen, Zählerstände und §14a stündlich.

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

**Live statt einen Tag später:** Hast du einen eigenen Zähler am Netzanschluss (z. B. einen Shelly Pro 3EM hinter dem Stromzähler oder deinen Wechselrichter), nimm ihn als Netzbezug und wähle **Entität mit dem aktuellen Preis verwenden** → **… Strompreis**. Home Assistant rechnet die Kosten dann live zu deinem dynamischen Preis, Viertelstunde für Viertelstunde. Entweder das oder die Statistik oben, nicht beides.

Bei der ersten Einrichtung werden die letzten 90 Tage übernommen. Vorläufige Werte kommen gleich mit; die letzten 7 Tage werden bei jedem Lauf neu übernommen, spätere Korrekturen ersetzen sie also.

## Diagramme

**Preis: die letzten 24 Stunden, jetzt und die nächsten 24 Stunden** (wie in der App), mit [apexcharts-card](https://github.com/RomRider/apexcharts-card):

```yaml
type: custom:apexcharts-card
header:
  show: true
  title: Strompreis
graph_span: 48h
span:
  start: hour
  offset: -24h
now:
  show: true
  label: Jetzt
series:
  - entity: sensor.DEIN_VERTRAG_strompreis
    name: Preis
    type: column
    unit: €/kWh
    float_precision: 3
    data_generator: |
      const a = entity.attributes;
      return [...(a.prices_yesterday || []), ...(a.prices_today || []), ...(a.prices_tomorrow || [])]
        .map(p => [new Date(p.start).getTime(), p.price]);
```

**Verbrauch und Kosten pro Tag**, direkt mit Home Assistant:

```yaml
type: statistics-graph
title: Verbrauch und Kosten pro Tag
chart_type: bar
period: day
days_to_show: 30
stat_types: [change]
entities:
  - nomos_energy:DEIN_VERTRAG_consumption
  - nomos_energy:DEIN_VERTRAG_cost
```

Für Monate `period: month` und `days_to_show: 365`. Die Statistik-IDs findest du unter *Entwicklerwerkzeuge → Statistiken* (nach „nomos“ suchen).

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
