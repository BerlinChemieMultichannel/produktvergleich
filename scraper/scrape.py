"""Wettbewerbs-Monitor: liest Kategorie-Listing der Online-Apotheke,
ermittelt Kategorie-Positionen (organisch) und VK-Preise aller Varianten
der eigenen Marke und der Wettbewerber, schreibt Snapshot + Verlauf.

Mehrere Produkte (config.yaml: products), je Produkt eigene Kategorie.
History-Schlüssel: shop|produkt|price|pzn, shop|produkt|pos|familie, shop|produkt|total.

Dateien (relativ zum Repo-Root):
  data/latest.json   aktueller Stand (nur bei inhaltlicher Änderung neu geschrieben)
  data/history.json  Zeitreihen, ein Punkt pro Änderung
  data/changes.json  Änderungsprotokoll (neueste zuerst)
  data/status.json   Zeitpunkt/Ergebnis der letzten Prüfung (nicht versioniert)
"""

from __future__ import annotations

import json
import html as htmllib
import re
import ssl
import sys
import time
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0 Safari/537.36"
)
MAX_CHANGES = 1000

# Normale Zertifikatsprüfung; nur die ab Python 3.13 zusätzliche Strenge-Prüfung (VERIFY_X509_STRICT)
# ist aus, weil manche Shops (z. B. aponeo) eine Zertifikatskette nutzen, die daran scheitert.
_SSL = ssl.create_default_context()
_SSL.verify_flags &= ~getattr(ssl, "VERIFY_X509_STRICT", 0)


def now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def load_json(path: Path, default):
    if path.exists():
        return json.loads(path.read_text(encoding="utf-8"))
    return default


def write_json(path: Path, obj) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")


def fetch(url: str, retries: int = 3) -> str:
    last = None
    for attempt in range(retries):
        try:
            req = urllib.request.Request(
                url,
                headers={"User-Agent": UA, "Accept-Language": "de-DE,de;q=0.9"},
            )
            with urllib.request.urlopen(req, timeout=40, context=_SSL) as r:
                return r.read().decode("utf-8", "replace")
        except Exception as e:  # noqa: BLE001
            last = e
            time.sleep(3 * (attempt + 1))
    raise RuntimeError(f"Abruf fehlgeschlagen: {url}: {last}")


# ---------------------------------------------------------------- Shop Apotheke

_META_RE = re.compile(r'\s*,"nbHits":(\d+),"hitsPerPage":(\d+).*?"page":(\d+),"nbPages":(\d+)', re.S)


def parse_listing(html: str):
    """Findet das Algolia-Ergebnis des Produkt-Listings im HTML."""
    dec = json.JSONDecoder()
    for m in re.finditer(r'"hits":\[', html):
        try:
            hits, end = dec.raw_decode(html, m.end() - 1)
        except ValueError:
            continue
        meta = _META_RE.match(html[end : end + 600])
        if not meta or not hits or "masterID" not in hits[0]:
            continue
        nb_hits, _per, page, nb_pages = map(int, meta.groups())
        return hits, {"nbHits": nb_hits, "page": page, "nbPages": nb_pages}
    raise RuntimeError("Produkt-Listing im HTML nicht gefunden (Seitenstruktur geändert?)")


def scrape_shop_apotheke(shop_cfg: dict, base: str) -> dict:
    max_pages = int(shop_cfg.get("max_pages", 20))
    delay = float(shop_cfg.get("delay_seconds", 1.5))
    tiles = []
    total = None
    page = 1
    while page <= max_pages:
        url = base if page == 1 else f"{base}?pageNumber={page}"
        hits, meta = parse_listing(fetch(url))
        if meta["page"] != page - 1:
            raise RuntimeError(f"Seite {page} lieferte Algolia-Seite {meta['page']}")
        total = meta["nbHits"]
        tiles.extend(_sa_tile(h) for h in hits)
        if page >= meta["nbPages"]:
            break
        page += 1
        time.sleep(delay)
    return {"total": total, "pages": page, "tiles": tiles}


def _sa_tile(h: dict) -> dict:
    """Algolia-Treffer -> gemeinsames Kachel-Format (eine Kachel = eine Produktfamilie)."""
    name = h.get("productName", "")
    variants = []
    for v in h.get("variants") or []:
        pzn = v.get("pzn") or v.get("id")
        if not pzn:
            continue
        bo = v.get("best_offer") or {}
        price = (bo.get("price") or {}).get("amount")
        variants.append({
            "pzn": pzn,
            "name": v.get("productName") or name,
            "pack": v.get("packSize"),
            "form": v.get("pharmaForm"),
            "price": price,
            "strike": (bo.get("strike_price") or {}).get("amount"),
            "base_price": (bo.get("base_price") or {}).get("formatted"),
            "seller": (bo.get("seller") or {}).get("name"),
            "available": price is not None,
        })
    vd = h.get("variantDetails")
    parts = vd.split("|") if isinstance(vd, str) else []
    url = "https://www.shop-apotheke.com" + parts[5] if len(parts) > 5 and parts[5].startswith("/") else None
    return {
        "family": h["masterID"], "name": name, "sponsored": h.get("adServerMetadata") is not None,
        "url": url, "variants": variants,
    }


# ---------------------------------------------------------------- aponeo
# Serverseitig gerendertes HTML, 30 Kacheln je Seite, Folgeseiten /seiteN.html.
# Jede Packungsgröße ist eine eigene Kachel; Preis/AVP/PZN stehen im versteckten Warenkorb-Feld.
# Anzeigen (Kairion) werden erst im Browser per JavaScript nachgeladen und sind im HTML nicht enthalten.

_APO_TILE = '<div class="productlist-combi w-100">'


def _cents(x):
    try:
        return round(float(x) * 100) if x not in (None, "") else None
    except ValueError:
        return None


def parse_aponeo(html: str) -> tuple[list[dict], int]:
    end = html.find('class="apn-pagination"')
    chunks = html[: end if end > 0 else len(html)].split(_APO_TILE)[1:]
    if not chunks:
        raise RuntimeError("Produkt-Listing im HTML nicht gefunden (Seitenstruktur geändert?)")
    tiles = []
    for c in chunks:
        # erste (aktive) Registerkarte = die gelistete Packung
        panes = re.split(r'<div class="productlist-combi_element tab-pane', c)
        pane = panes[1] if len(panes) > 1 else c
        head = re.search(r'class="apn-product-list-product-name[^"]*" data-pzn="(\d{8})">([^<]*)</a>', pane)
        if not head:
            raise RuntimeError("Kachel ohne Produktdaten (Seitenstruktur geändert?)")
        pzn = head.group(1)
        name = htmllib.unescape(head.group(2)).strip()
        # Warenkorb-Feld fehlt bei nicht bestellbaren Artikeln -> sichtbare Preise als Rückfall
        inp = re.search(r'<input type="hidden" name="abskt"[^>]*>', pane)
        attrs = dict(re.findall(r'data-([a-z-]+)="([^"]*)"', inp.group(0))) if inp else {}
        if not inp:
            vis = re.search(r'apn-product-list-price">\s*([\d.]+,\d{2})', pane)
            avp = re.search(r'apn-price-label-amount">([\d.]+,\d{2})', pane)
            attrs = {
                "gross-price": vis.group(1).replace(".", "").replace(",", ".") if vis else None,
                "base-price": avp.group(1).replace(".", "").replace(",", ".") if avp else None,
            }
        info = re.search(r'<div class="apn-copy-bold apn-mb-10"><span>([^<]*)', pane)
        pack, _, form = htmllib.unescape(info.group(1)).partition(",") if info else ("", "", "")
        unit = re.search(r'apn-product-list-price-info">\s*\(([^)]*)\)', pane)
        base = None
        if unit:
            base = re.sub(r"\s*/\s*", " / ", htmllib.unescape(unit.group(1)).strip())
        link = re.search(r'href="(https://www\.aponeo\.de/[^"]+\.html)"[^>]*class="apn-product-list-product-name', pane)
        avail = re.search(r'data-availability="([^"]*)"', pane)
        price = _cents(attrs.get("gross-price"))
        strike = _cents(attrs.get("base-price"))  # "base-price" ist bei aponeo der AVP
        sponsored = re.search(r"Sponsored_position:(\d+)", pane)
        tiles.append({
            "family": pzn,
            "name": f"{name} {pack.strip()}".strip(),
            "sponsored": bool(sponsored and sponsored.group(1) != "0"),
            "url": link.group(1) if link else None,
            "variants": [{
                "pzn": pzn, "name": name, "pack": pack.strip() or None, "form": form.strip() or None,
                "price": price, "strike": strike if strike and strike != price else None,
                "base_price": base, "seller": "aponeo",
                "available": price is not None and (avail is None or avail.group(1) == "available"),
            }],
        })
    pages = max([int(x) for x in re.findall(r"/seite(\d+)\.html", html)] or [1])
    return tiles, pages


def scrape_aponeo(shop_cfg: dict, base: str) -> dict:
    max_pages = int(shop_cfg.get("max_pages", 20))
    delay = float(shop_cfg.get("delay_seconds", 1.5))
    base = base if base.endswith("/") else base + "/"
    tiles, page, last = [], 1, 1
    while True:
        t, pages = parse_aponeo(fetch(base if page == 1 else f"{base}seite{page}.html"))
        last = max(last, pages)
        tiles.extend(t)
        if page >= last or page >= max_pages:
            break
        page += 1
        time.sleep(delay)
    if page < last:
        raise RuntimeError(f"nur {page} von {last} Seiten gelesen (max_pages erhöhen)")
    return {"total": len(tiles), "pages": page, "tiles": tiles}


SCRAPERS = {
    "shop-apotheke": scrape_shop_apotheke,
    "aponeo": scrape_aponeo,
}


def build_snapshot(raw: dict, prod_cfg: dict) -> dict:
    own_re = re.compile(prod_cfg["own_pattern"], re.I)
    comp = [(c["name"], re.compile(c["pattern"], re.I)) for c in prod_cfg["competitors"]]

    def brand_of(name: str):
        if own_re.search(name):
            return prod_cfg["name"]
        for b, rx in comp:
            if rx.search(name):
                return b
        return None

    families: dict[str, dict] = {}
    items: dict[str, dict] = {}
    organic = 0
    slot = 0
    for t in raw["tiles"]:
        slot += 1
        sponsored = t["sponsored"]
        fam = t["family"]
        if not sponsored:
            organic += 1
        name = t["name"]
        brand = brand_of(name)
        if brand is None:
            continue
        f = families.setdefault(
            fam,
            {
                "name": name,
                "brand": brand,
                "own": brand == prod_cfg["name"],
                "position": None,
                "ad_slots": [],
                "pzns": [],
                "url": None,
            },
        )
        if sponsored:
            f["ad_slots"].append(slot)
        elif f["position"] is None:
            f["position"] = organic
        for v in t["variants"]:
            if v["pzn"] in items:
                continue
            items[v["pzn"]] = {"pzn": v["pzn"], "family": fam, "brand": brand,
                               **{k: x for k, x in v.items() if k != "pzn"}}
            f["pzns"].append(v["pzn"])
        if not f["url"]:
            f["url"] = t.get("url")

    return {"total": raw["total"], "families": families, "items": items}


# ---------------------------------------------------------------- Verlauf / Änderungen


def append_point(series: dict, key: str, ts: str, value) -> bool:
    pts = series.setdefault(key, [])
    if pts and pts[-1][1] == value:
        return False
    pts.append([ts, value])
    return True


def fmt_eur(c):
    return "–" if c is None else f"{c / 100:.2f} €".replace(".", ",")


def update_history(shop_id: str, pid: str, snap: dict, prev: dict | None, history: dict, changes: list, ts: str):
    pre = f"{shop_id}|{pid}"
    series = history.setdefault("series", {})
    first_run = prev is None
    prev_items = (prev or {}).get("items", {})
    prev_fams = (prev or {}).get("families", {})

    for pzn, it in snap["items"].items():
        changed = append_point(series, f"{pre}|price|{pzn}", ts, it["price"])
        if changed and not first_run:
            old = prev_items.get(pzn, {}).get("price") if pzn in prev_items else None
            kind = "price" if pzn in prev_items else "new"
            changes.insert(0, {
                "ts": ts, "shop": shop_id, "product": pid, "type": kind, "brand": it["brand"],
                "pzn": pzn, "name": f"{it['name']} {it.get('pack') or ''}".strip(),
                "old": old, "new": it["price"],
                "text": f"VK {fmt_eur(old)} → {fmt_eur(it['price'])}" if kind == "price" else f"neu gelistet, VK {fmt_eur(it['price'])}",
            })
    for pzn, it in prev_items.items():
        if pzn not in snap["items"]:
            if append_point(series, f"{pre}|price|{pzn}", ts, None):
                changes.insert(0, {
                    "ts": ts, "shop": shop_id, "product": pid, "type": "gone", "brand": it["brand"], "pzn": pzn,
                    "name": f"{it['name']} {it.get('pack') or ''}".strip(), "old": it["price"], "new": None,
                    "text": "nicht mehr in Kategorie gelistet",
                })

    for fam, f in snap["families"].items():
        changed = append_point(series, f"{pre}|pos|{fam}", ts, f["position"])
        if changed and not first_run:
            old = prev_fams.get(fam, {}).get("position")
            changes.insert(0, {
                "ts": ts, "shop": shop_id, "product": pid, "type": "position", "brand": f["brand"], "family": fam,
                "name": f["name"], "old": old, "new": f["position"],
                "text": f"Platz {old if old is not None else '–'} → {f['position'] if f['position'] is not None else '–'}",
            })
    for fam, f in prev_fams.items():
        if fam not in snap["families"]:
            if append_point(series, f"{pre}|pos|{fam}", ts, None):
                changes.insert(0, {
                    "ts": ts, "shop": shop_id, "product": pid, "type": "position", "brand": f["brand"], "family": fam,
                    "name": f["name"], "old": f.get("position"), "new": None,
                    "text": f"Platz {f.get('position')} → nicht gelistet",
                })
    append_point(series, f"{pre}|total", ts, snap["total"])
    del changes[MAX_CHANGES:]


def migrate(latest: dict, history: dict, changes: list, legacy: str) -> None:
    """Altes Ein-Produkt-Format (vor Bitosen) auf Produkt-Schlüssel umstellen."""
    series = history.get("series", {})
    for key in list(series):
        parts = key.split("|")
        if (len(parts) == 3 and parts[1] in ("price", "pos")) or (len(parts) == 2 and parts[1] == "total"):
            series[f"{parts[0]}|{legacy}|{'|'.join(parts[1:])}"] = series.pop(key)
    for c in changes:
        c.setdefault("product", legacy)
    if "products" not in latest and "shops" in latest:
        old = latest.pop("shops")
        latest.clear()
        latest["products"] = {legacy: {"shops": old}}


def main() -> int:
    cfg = yaml.safe_load((ROOT / "config.yaml").read_text(encoding="utf-8"))
    ts = now_iso()
    latest_path, history_path, changes_path = DATA / "latest.json", DATA / "history.json", DATA / "changes.json"
    latest = load_json(latest_path, {})
    history = load_json(history_path, {"series": {}})
    changes = load_json(changes_path, [])
    migrate(latest, history, changes, cfg["products"][0]["id"])
    status = {"checked_at": ts, "shops": {}, "products": {}}

    # Deaktivierte Shops tauchen weder im Status noch im Dashboard auf
    shops = {k: v for k, v in cfg["shops"].items() if v.get("enabled")}
    new_products = {}
    any_error = False
    for prod in cfg["products"]:
        pid = prod["id"]
        old_shops = ((latest.get("products") or {}).get(pid) or {}).get("shops") or {}
        new_shops = {}
        pstatus = status["products"].setdefault(pid, {})
        for shop_id, shop_cfg in shops.items():
            cat = (prod.get("categories") or {}).get(shop_id) or {}
            if not cat.get("url"):
                pstatus[shop_id] = {"ok": None, "message": "keine Kategorie hinterlegt"}
                continue
            try:
                scraper = SCRAPERS.get(shop_id)
                if scraper is None:
                    raise RuntimeError("kein Scraper für diesen Shop implementiert")
                raw = scraper(shop_cfg, cat["url"])
                snap = build_snapshot(raw, prod)
                missing = sorted({p for g in prod["groups"] for p in [g["own"], *g["compare"]]} - set(snap["items"]))
                if not snap["families"]:
                    raise RuntimeError("keine Zielprodukte im Listing gefunden")
                update_history(shop_id, pid, snap, old_shops.get(shop_id), history, changes, ts)
                new_shops[shop_id] = snap
                pstatus[shop_id] = {
                    "ok": True, "tiles": len(raw["tiles"]), "pages": raw["pages"],
                    "message": f"{len(raw['tiles'])} Kacheln, {raw['pages']} Seiten"
                    + (f"; fehlende PZN: {', '.join(missing)}" if missing else ""),
                }
            except Exception as e:  # noqa: BLE001
                any_error = True
                pstatus[shop_id] = {"ok": False, "message": str(e)[:300]}
                if shop_id in old_shops:
                    new_shops[shop_id] = old_shops[shop_id]  # alten Stand behalten
                print(f"[{pid}/{shop_id}] FEHLER: {e}", file=sys.stderr)
        new_products[pid] = {
            "name": prod["name"],
            "logo": prod.get("logo"),
            "logo_dark": prod.get("logo_dark"),
            "competitors": [c["name"] for c in prod["competitors"]],
            "groups": prod["groups"],
            "categories": {k: {"name": v.get("name", ""), "url": v.get("url", "")}
                           for k, v in (prod.get("categories") or {}).items() if k in shops},
            "shops": new_shops,
        }

    # Gesamtstatus je Shop (für ältere Dashboard-Stände)
    for shop_id in shops:
        vals = [p[shop_id] for p in status["products"].values() if shop_id in p]
        oks = [v["ok"] for v in vals]
        status["shops"][shop_id] = {
            "ok": False if False in oks else (True if True in oks else None),
            "message": " | ".join(f"{pid}: {p[shop_id]['message']}" for pid, p in status["products"].items() if shop_id in p),
        }

    new_latest = {
        "shops_cfg": {
            k: {"name": v["name"], "enabled": True, "position_basis": v.get("position_basis", "familie"),
                "note": v.get("note", "")}
            for k, v in shops.items()
        },
        "products": new_products,
    }
    content_changed = json.dumps(new_latest, sort_keys=True) != json.dumps(
        {k: v for k, v in latest.items() if k != "updated_at"}, sort_keys=True
    )
    if content_changed:
        new_latest["updated_at"] = ts
        write_json(latest_path, new_latest)
        write_json(history_path, history)
        write_json(changes_path, changes)
    status["data_changed"] = content_changed
    status["updated_at"] = new_latest.get("updated_at") or latest.get("updated_at")
    write_json(DATA / "status.json", status)

    for pid, p in status["products"].items():
        for k, v in p.items():
            print(f"[{pid}/{k}] {v}")
    print("Daten geändert" if content_changed else "Keine Änderung")
    return 1 if any_error else 0


if __name__ == "__main__":
    sys.exit(main())
