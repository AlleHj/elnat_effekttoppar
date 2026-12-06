![Version](https://img.shields.io/badge/version-0.1.0-blue.svg)
![Home Assistant](https://img.shields.io/badge/home%20assistant-component-orange.svg)

# Elnät Effekttoppar (VEAB-modellen)

**Elnät Effekttoppar** (`elnat_effekttoppar`) är en fristående Home Assistant Custom Component med ett **auto-registrerat, skräddarsytt Lovelace-kort** för att med hög mätprecision beräkna, lagra och visuellt presentera elnätets effekttoppar enligt **Växjö Energis (VEAB) säsongsmodell** – med full konfigurerbarhet i gränssnittet för framtida regeländringar.

Komponenten är renodlad för mätning och visualisering (inga prisberäkningar, laststyrningar eller reläingrepp).

---

## Funktioner i korthet

- **Exakt tidsintegrering (Timme eller Kvart):** Integrerar din befintliga effektsensor (`W`, `kW` eller `MW`) över fasta klockintervall (`60` minuter som standard, valbart `15` minuter). Negativa värden vid solelexport kläms automatiskt till `0,00 kW` och avbrott (`unavailable`/`unknown`) hanteras utan spikar.
- **Förinställd för Växjö Energis (VEAB) säsongsmodell:**
  - **Aktiva vintermånader:** November, December, Januari, Februari och Mars (`april–oktober` är avgiftsfri sommarperiod).
  - **Aktiva dagar:** Helgfria vardagar måndag–fredag (exkluderar automatiskt svenska röda dagar samt julafton, nyårsafton och midsommarafton).
  - **Aktivt tidsfönster:** Kl. `07:00–20:00`.
  - **Max 1 topp per dygn & Snitt av Topp 3:** Högst en giltig timtopp per kalenderdygn kan ingå i månadens 3 högsta effekttoppar.
- **Egen persistent lagring (`.storage`):** Sparar alla dygnets timmar/kvartar (både debiterbara och inaktiva gråa timmar) i **400 dagar** samt månadssammanfattningar i **36 månader** – helt oberoende av Home Assistants `recorder`-gallring. Ändrar du tariffregler i *Alternativ (Options)* räknas befintlig historik om direkt.
- **Skräddarsytt Lovelace-kort (`elnat-effekttoppar-card`):**
  - Registreras automatiskt som Lovelace-resurs och dyker upp direkt i Home Assistants visuella **"Lägg till kort"**-väljare (inklusive visuell kort-editor).
  - Segmenterad vy-väljare för **Dag | Vecka | Månad | År**, datumbläddrare och **Idag**-knapp.
  - KPI-sammanfattning med månadens VEAB-snitt, sommar-badge under april–oktober samt klickbara brickor för **Topp #1**, **Topp #2** och **Topp #3**.
  - Färgkodat SVG-stapeldiagram med **#1/#2/#3-markeringar**, **halvtransparent grå skuggstapel** bakom vardagsstapeln när nattladdning varit högre än dagstoppen, streckad månadssnittlinje, interaktiva tooltips samt klick-navigering ned till dagsvy.

---

## Installation

### Alternativ 1: Via HACS (Rekommenderas)
1. Öppna **HACS** i Home Assistant -> **Integrationer** -> menyn uppe till höger -> **Anpassade arkiv (Custom repositories)**.
2. Lägg till URL `https://github.com/AlleHj/elnat_effekttoppar` med kategori **Integration**.
3. Ladda ned **Elnät Effekttoppar** och starta om Home Assistant.

### Alternativ 2: Manuell installation
1. Kopiera mappen `custom_components/elnat_effekttoppar` till din Home Assistant-konfigurationskatalog under `config/custom_components/elnat_effekttoppar`.
2. Starta om Home Assistant.

---

## Konfiguration i UI

1. Gå till **Inställningar** -> **Enheter och tjänster** -> **Lägg till integration**.
2. Sök efter **Elnät Effekttoppar**.
3. Välj din momentaneffektsensor (`device_class: power`, t.ex. från HAN/P1-mätare) och granska tariffreglerna (förifyllda enligt VEAB:s modell):

| Inställning | Standard (VEAB) | Beskrivning |
| :--- | :--- | :--- |
| **Namn** | `Effekttoppar` | Namn på mätinstansen och enheten. |
| **Effektsensor** | *(valfri sensor)* | Källsensor som rapporterar momentaneffekt i `W`, `kW` eller `MW`. |
| **Aktiva tariffmånader** | `Nov, Dec, Jan, Feb, Mar` | Månader då effektavgiften gäller (`apr–okt` ger `0,00 kW` i månadssnitt). |
| **Aktiva veckodagar** | `Måndag–Fredag` | Veckodagar som kan ge debiterbara effekttoppar. |
| **Exkludera helgdagar** | `På` (`True`) | Exkluderar svenska röda dagar (`SE`) samt julafton, nyårsafton och midsommarafton. |
| **Start-/sluttimme** | `07` till `20` | Aktivt tidsfönster (`07:00–20:00`). Timmar utanför visas som gråa staplar. |
| **Antal månadstoppar** | `3` | Antal dygnstoppar som snittas i månadens effektmedeltal. |
| **Max 1 topp per dygn** | `På` (`True`) | Endast den högsta giltiga timmen per dygn kan räknas i månadens toppar. |
| **Mätperiod** | `60 minuter` | Klocktimme (`60` min, 24 staplar/dygn) eller kvart (`15` min, 96 staplar/dygn). |

Alla inställningar kan när som helst justeras under **Konfigurera** på integrationen – sparad historik omutvärderas då omedelbart mot de nya reglerna.

---

## Skapade Sensorer (7 st)

Samtliga sensorer rapporterar i `kW` (`device_class: power`, `state_class: measurement`, 2 decimalers visningsprecision) och samlas under samma enhet:

1. **Månadens effektmedeltal (`monthly_average`):**
   - Medelvärdet av månadens hittills registrerade Topp $N$ giltiga dygnstoppar (`0.0` under april–oktober).
   - Attribut: `active_month`, `recorded_peaks_count`, `target_peaks_count`, `peaks`.
2. **Månadstopp #1 (`monthly_peak_1`):**
   - Högsta giltiga dygnstoppen denna månad (`date`, `time_window`, `weekday_name`).
3. **Månadstopp #2 (`monthly_peak_2`):**
   - Näst högsta giltiga dygnstoppen denna månad (`date`, `time_window`, `weekday_name`).
4. **Månadstopp #3 (`monthly_peak_3`):**
   - Tredje högsta giltiga dygnstoppen denna månad (`date`, `time_window`, `weekday_name`).
5. **Dagens effekttopp (`daily_peak`):**
   - Dagens hittills högsta giltiga timme/kvart samt rå dygnstopp över alla 24 timmar (`time_window`, `is_active_day`, `raw_daily_max_kw`, `raw_daily_max_window`).
6. **Veckans effekttopp (`weekly_peak`):**
   - Innevarande veckas (mån–sön) högsta giltiga topp (`date`, `time_window`, `raw_weekly_max_kw`, `raw_weekly_max_date`).
7. **Föregående månads medeltal (`previous_month_average`):**
   - Slutgiltigt VEAB-medeltal för föregående kalendermånad (`month`, `is_active_month`, `peaks`).

---

## Lägg till Grafkortet i Lovelace

Kortet registreras automatiskt vid uppstart. Öppna valfri instrumentpanel -> **Redigera** -> **Lägg till kort** och välj **Elnät Effekttoppar (VEAB)**, eller använd YAML:

```yaml
type: custom:elnat-effekttoppar-card
title: Effekttoppar
default_view: month
```

### Exempel på notisautomation vid ny månadstopp

```yaml
automation:
  - alias: "Notis vid ny månadstopp #1"
    triggers:
      - trigger: state
        entity_id: sensor.effekttoppar_manadstopp_1
    conditions:
      - condition: template
        value_template: >
          {{ trigger.to_state.state | float(0) > trigger.from_state.state | float(0)
             and trigger.to_state.state | float(0) > 0 }}
    actions:
      - action: notify.persistent_notification
        data:
          title: "Ny högsta effekttopp registrerad"
          message: >
            Ny månadstopp #1 på {{ states('sensor.effekttoppar_manadstopp_1') }} kW
            ({{ state_attr('sensor.effekttoppar_manadstopp_1', 'time_window') }}).
            Månadens snitt är nu {{ states('sensor.effekttoppar_manadens_effektmedeltal') }} kW.
```

---

## Licens

Detta projekt är licensierat under [MIT License](LICENSE) – Copyright (c) 2026 AlleHj.
