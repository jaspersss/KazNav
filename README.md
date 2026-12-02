# KazNav — OpenStreetMap Kazerne Navigator

Een snelle, privacyvriendelijke, volledig statische web-app (desktop én mobiel) waarmee je Nederlandse defensielocaties en specifieke gebouwen kunt opzoeken, uitsluitend op basis van openbare **OpenStreetMap (OSM)**-data.

Live: **https://KazNav.jasperneeleman.nl** (en `https://jaspersss.github.io/KazNav/`)

## Functies
- **Direct zoeken:** Zoek op kazernenaam, plaatsnaam, gebouwnummer (`ref`), gebouwnaam of huisnummer (ook zonder streepjes, bijv. `K01` voor `1K-01`, of combinaties zoals `stroe 23`).
- **Interactieve kaart:** Terreincontour + klikbare gebouwen via Leaflet en OpenStreetMap.
- **Google Maps:** Open de GPS-locatie van het geselecteerde gebouw direct in Google Maps.
- **Geheime TomTom GO-knop:** Open eenmalig de site met `?tomtom=1` achter de URL (of tik 5× snel op het logo linksboven op desktop). De voorkeur wordt lokaal opgeslagen, waarna de knop **Open in TomTom** (`tomtomgo://x-callback-url/navigate?destination=...`) permanent zichtbaar blijft op dat apparaat.
- **A4-PDF & Uitnodiging (PDF):** Genereer lokaal in je browser een A4-PDF met de echte OpenStreetMap-kaart van het hele terrein, óf maak een bezoekersuitnodiging (NL/DE/EN) met optioneel eigen logo, datum/tijd en vaste wachtinstructie.
- **Meertalig:** Automatische taaldetectie op basis van de browsertaal (Nederlands, Duits, Engels).
- **100% Privacyvriendelijk:** Geen backend, geen database, geen trackers, geen analytics, geen cookies.

## Data-pipeline & Updates
`scripts/fetch_osm.py` haalt via de Overpass API alle Nederlandse defensielocaties, gebouwen (inclusief `relation`-multipolygonen en `addr:housenumber`-nodes) op en slaat deze compact op in `data/index.json` en `data/locaties/`. Via `.github/workflows/update-osm.yml` wordt de data elke zondag automatisch bijgewerkt.

## Licentie
[MIT License](LICENSE)
