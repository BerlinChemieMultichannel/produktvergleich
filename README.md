# Espumisan Wettbewerbs-Monitor

Dashboard für VK-Preise und Kategorie-Position von Espumisan im Vergleich zu Lefax und Velgastin.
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

- **Quelle:** Kategorie „Blähungen & Krämpfe“ (Magen & Darm) bei Shop Apotheke, Standard-Sortierung „Relevanz“, alle Seiten.
- **Position:** organischer Platz der Produktfamilie im Listing. Gesponserte Kacheln (Anzeigen) zählen nicht mit und werden separat als „Anzeige Platz N“ ausgewiesen.
  Shop Apotheke listet je Produktfamilie eine Kachel (z. B. Espumisan Kautabletten 20/50/100 St = eine Kachel), daher gilt die Position je Familie.
- **VK:** aktueller Verkaufspreis je PZN (bester Anbieter), dazu Streichpreis (AVP/UVP) und Grundpreis.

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

In `config.yaml` unter `product.groups` PZNs eintragen/ändern. Alle Produkte der Marken
(Espumisan, Lefax, Velgastin) in der Kategorie werden ohnehin erfasst; die Gruppen steuern nur die
Vergleichskarten und Verlaufscharts.

## Bekannte Einschränkungen

- **DocMorris:** blockiert automatische Abrufe per Cloudflare-Bot-Schutz (HTTP 403). Ist deaktiviert;
  eine Umgehung des Schutzes ist bewusst nicht eingebaut. Möglich wären z. B. eine offizielle Datenfreigabe
  durch DocMorris oder ein Marktdaten-Dienstleister.
- **Zeitplan:** GitHub startet geplante Läufe oft einige Minuten verspätet, bei hoher Last fallen einzelne aus.
- **Inaktivität:** Bei öffentlichen Repos deaktiviert GitHub geplante Workflows nach 60 Tagen ohne Repo-Aktivität.
  Die Daten-Commits zählen als Aktivität, solange sich Werte ändern.
- **Seitenstruktur:** Ändert die Apotheke ihr Frontend, schlägt der Abruf fehl (sichtbar als ✕ im Dashboard und
  als fehlgeschlagener Actions-Lauf); der letzte Datenstand bleibt erhalten.
