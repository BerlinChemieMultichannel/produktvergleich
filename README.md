# Wettbewerbs-Monitor (Espumisan, Bitosen)

Dashboard für VK-Preise und Kategorie-Position im Vergleich zum Wettbewerb:

- **Espumisan** vs. Lefax, Velgastin und Sab simplex, Kategorie „Blähungen & Krämpfe“
- **Bitosen** vs. Allegra, ADGC und Stada, Kategorie „Allergiemittel zum Einnehmen“

Ganz oben im Dashboard wird zwischen den Produkten umgeschaltet; die Seite wechselt dabei in die
jeweilige CI. Direktlinks: `…/produktvergleich/#espumisan`, `…/produktvergleich/#bitosen`.
**Dashboard:** https://berlinchemiemultichannel.github.io/produktvergleich/

Ein GitHub-Actions-Job prüft alle 30 Minuten die Kategorieseite der Online-Apotheke, speichert
Änderungen im Repo (`data/`) und veröffentlicht das Dashboard über GitHub Pages.

## Aufbau

| Pfad | Inhalt |
|---|---|
| `config.yaml` | Shops, Kategorie-URL, Marken-Muster, Vergleichsgruppen (PZNs) |
| `scraper/scrape.py` | Abruf + Auswertung, schreibt `data/*.json` |
| `site/` | Dashboard (statisches HTML/JS, Chart.js) |
| `data/latest.json` | aktueller Stand aller Produkte der Marken in der Kategorie |
| `data/history.json` | Zeitreihen; ein Punkt pro Änderung (Preis in Cent, Position) |
| `data/changes.json` | Änderungsprotokoll |
| `.github/workflows/monitor.yml` | Zeitplan (alle 30 Min), Commit, Pages-Deploy |

### Wie gemessen wird

- **Quelle:** je Produkt und Apotheke eine Kategorie (siehe `config.yaml`), Standard-Sortierung des Shops, alle Seiten.
- **Shop Apotheke:** organischer Platz der Produktfamilie im Listing. Shop Apotheke listet je Produktfamilie eine Kachel
  (z. B. Espumisan Kautabletten 20/50/100 St = eine Kachel), daher gilt die Position je Familie. Gesponserte Kacheln
  (Anzeigen) zählen nicht mit und werden separat als „Anzeige Platz N“ ausgewiesen.
- **aponeo:** jede Packungsgröße ist eine eigene Kachel, daher gilt die Position je Packung (`position_basis: packung`).
  Anzeigen lädt aponeo erst im Browser nach; sie sind im abgerufenen HTML nicht enthalten und werden nicht erfasst.
- **VK:** aktueller Verkaufspreis je PZN, dazu Streichpreis (AVP/UVP) und Grundpreis.

Neue Apotheke: Scrape-Funktion in `scraper/scrape.py` schreiben (liefert Kacheln im gemeinsamen Format), in `SCRAPERS`
eintragen, Shop unter `shops:` und je Produkt `categories.<shop>` in `config.yaml` ergänzen.

## Einrichtung auf GitHub

1. Repository: https://github.com/BerlinChemieMultichannel/produktvergleich (öffentlich).
2. Lokal pushen:
   ```bash
   git remote add origin https://github.com/BerlinChemieMultichannel/produktvergleich.git
   git push -u origin main
   ```
3. Im Repo: **Settings → Pages → Build and deployment → Source: „GitHub Actions“**.
4. **Settings → Actions → General → Workflow permissions:** „Read and write permissions“.
5. **Actions → Monitor → Run workflow** einmal manuell starten. Danach läuft er automatisch alle 30 Minuten.
6. Dashboard-URL: https://berlinchemiemultichannel.github.io/produktvergleich/

## Lokal testen

```bash
pip install -r requirements.txt
python scraper/scrape.py
# Vorschau:
mkdir -p _site/data && cp -r site/. _site/ && cp data/*.json _site/data/
python -m http.server -d _site 8000   # http://localhost:8000
```

## Vergleichsgruppen ändern

In `config.yaml` unter `products[].groups` PZNs eintragen/ändern. Alle Produkte der eigenen Marke und
der Wettbewerber (`own_pattern`, `competitors`) in der Kategorie werden ohnehin erfasst; die Gruppen
steuern nur die Vergleichskarten und Verlaufscharts. Pro Gruppe höchstens 3 Wettbewerber-PZNs
(Chart-Farben sind für 4 Serien geprüft). `compare: []` ist erlaubt: Die Karte zeigt dann nur Preis und Platz des eigenen Produkts.

## Weiteres Produkt ergänzen

Neuen Eintrag unter `products:` anlegen (eigene Kategorie-URL je Shop, Muster, Gruppen, Logo). Für eine
eigene CI in `site/style.css` einen Block `:root[data-brand="<id>"]` (hell + dunkel) ergänzen; ohne
diesen Block wird die Espumisan-CI verwendet.

## Bekannte Einschränkungen

- **Medikamente-per-Klick, apo.com, medpex:** blockieren automatische Abrufe (Akamai- bzw. Cloudflare-Bot-Schutz;
  medpex liefert automatischen Abrufen eine Wartungsseite mit HTTP 403, im Browser lädt die Seite normal), daher
  nicht angebunden.
- **DocMorris:** bewusst nicht angebunden. Die Seite blockiert automatische Abrufe per Cloudflare-Bot-Schutz
  (HTTP 403); eine Umgehung des Schutzes wird nicht eingebaut. Der Shop ist in `config.yaml` auskommentiert und
  erscheint daher nicht im Dashboard. Möglich wären z. B. eine offizielle Datenfreigabe durch DocMorris oder ein
  Marktdaten-Dienstleister.
- **Zeitplan:** GitHub startet geplante Läufe oft einige Minuten verspätet, bei hoher Last fallen einzelne aus.
- **Inaktivität:** Bei öffentlichen Repos deaktiviert GitHub geplante Workflows nach 60 Tagen ohne Repo-Aktivität.
  Die Daten-Commits zählen als Aktivität, solange sich Werte ändern.
- **Seitenstruktur:** Ändert die Apotheke ihr Frontend, schlägt der Abruf fehl (sichtbar als ✕ im Dashboard und
  als fehlgeschlagener Actions-Lauf); der letzte Datenstand bleibt erhalten.
