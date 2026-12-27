"""Vinted deal bot: cerca un oggetto in un range di prezzo, trova le offerte migliori
e (in modalita' watch) avvisa quando ne compaiono di nuove.

Uso:
  python vinted_bot.py search "ps5" --min 150 --max 300          # una ricerca singola
  python vinted_bot.py watch                                     # monitora le ricerche di config.json
Vedi README.md.
"""
import argparse
import re
import json
import os
import sqlite3
import statistics
import sys
import time
from pathlib import Path

import requests
from curl_cffi import requests as cr

BASE = Path(__file__).parent
CONFIG = BASE / "config.json"
if not CONFIG.exists():  # nel cloud non c'e' config.json (contiene il token)
    CONFIG = BASE / "config.cloud.json"
DB = BASE / "seen.db"


class Vinted:
    def __init__(self, domain="vinted.it"):
        self.domain = domain
        self.s = cr.Session(impersonate="chrome")
        self.s.headers.update({"Accept-Language": "it-IT,it;q=0.9"})
        self._refresh()

    def _refresh(self):
        # la home assegna i cookie di sessione (access_token_web) richiesti dall'API
        self.s.get(f"https://www.{self.domain}/", timeout=30)

    def search(self, query, price_from=None, price_to=None, order="newest_first",
               per_page=96, pages=1, extra=None):
        """API JSON usata dal sito (api.vinted.<dominio>/svc-catalogue/items), senza login."""
        items, seen = [], set()
        lang = LOCALES.get(self.domain, "en-GB")
        headers = {"Origin": f"https://www.{self.domain}", "Referer": f"https://www.{self.domain}/",
                   "Accept": "application/json", "Locale": lang,
                   "Accept-Language": f"{lang},{lang[:2]};q=0.9"}
        url = f"https://api.{self.domain}/svc-catalogue/items"
        for page in range(1, pages + 1):
            params = {"search_text": query, "order": order, "page": page, "per_page": per_page}
            if price_from is not None:
                params["price_from"] = price_from
            if price_to is not None:
                params["price_to"] = price_to
            params.update(extra or {})
            r = self.s.get(url, params=params, headers=headers, timeout=30)
            if r.status_code in (401, 403):
                self._refresh()
                r = self.s.get(url, params=params, headers=headers, timeout=30)
            r.raise_for_status()
            data = r.json()
            for raw in data["items"]:
                if raw["id"] not in seen:
                    seen.add(raw["id"])
                    items.append(parse_item(raw, self.domain))
            if page >= data["pagination"]["total_pages"]:
                break
        return items


LOCALES = {"vinted.it": "it-IT", "vinted.fr": "fr-FR", "vinted.de": "de-DE",
           "vinted.es": "es-ES", "vinted.co.uk": "en-GB"}


def parse_item(raw, domain):
    box = raw.get("item_box") or {}
    size = re.search(r"(?:taglia|taille|size|talla|gr\u00f6\u00dfe): ([^,]+)",
                     box.get("accessibility_label", ""), re.I)
    url = raw.get("url", "")
    return {
        "id": raw["id"], "title": raw.get("title", ""), "brand_title": box.get("first_line", ""),
        "status": box.get("second_line", "").split(" \u00b7 ")[-1], "size_title": size.group(1) if size else "",
        "price": float(raw["price"]["amount"]),
        "url": url if url.startswith("http") else f"https://www.{domain}{url}",
    }


def price_of(it):
    p = it.get("price")
    if isinstance(p, dict):
        p = p.get("amount")
    return float(p)


def keep(it, include=(), exclude=()):
    """include: tutte le parole devono comparire nel titolo; exclude: nessuna deve comparire."""
    ti = it["title"].lower()
    return all(w.lower() in ti for w in include) and not any(w.lower() in ti for w in exclude)


def fmt(it, median=None):
    pr = price_of(it)
    tag = ""
    if median:
        sconto = (1 - pr / median) * 100
        tag = f"  [{sconto:+.0f}% vs mediana {median:.0f}]"
    return (f"{pr:>7.2f} EUR | {it.get('title','')[:60]} | {it.get('brand_title','')} "
            f"| {it.get('size_title','')} | {it.get('status','')}{tag}\n         {it.get('url','')}")


def telegram(cfg, text):
    tg = cfg.get("telegram") or {}
    tg = {"token": os.environ.get("TELEGRAM_TOKEN") or tg.get("token"),
          "chat_id": os.environ.get("TELEGRAM_CHAT_ID") or tg.get("chat_id")}
    if not tg.get("token") or not tg.get("chat_id"):
        return
    try:
        requests.post(f"https://api.telegram.org/bot{tg['token']}/sendMessage",
                      json={"chat_id": tg["chat_id"], "text": text,
                            "disable_web_page_preview": False}, timeout=20)
    except Exception as e:
        print("telegram errore:", type(e).__name__)  # str(e) conterrebbe il token


def cmd_search(a):
    v = Vinted(a.domain)
    items = v.search(a.query, a.min, a.max, order="relevance", pages=a.pages)
    items = [i for i in items if keep(i, a.include, a.exclude)]
    if not items:
        print("Nessun risultato.")
        return
    prices = [price_of(i) for i in items]
    med = statistics.median(prices)
    items.sort(key=price_of)
    print(f"{len(items)} annunci, mediana {med:.2f} EUR, min {min(prices):.2f}, max {max(prices):.2f}\n")
    for it in items[: a.top]:
        print(fmt(it, med), "\n")


def cmd_watch(a):
    cfg = json.loads(CONFIG.read_text(encoding="utf-8-sig"))
    v = Vinted(cfg.get("domain", "vinted.it"))
    db = sqlite3.connect(DB)
    db.execute("create table if not exists seen(id integer primary key)")
    db.execute("create table if not exists known(name text primary key)")
    interval = cfg.get("interval_seconds", 120)
    print(f"Monitoro {len(cfg['searches'])} ricerche ogni {interval}s. Ctrl+C per fermare.")
    deadline = time.monotonic() + a.minutes * 60 if a.minutes else None
    while True:
        started = time.monotonic()
        errors = 0
        for s in cfg["searches"]:
            try:
                items = v.search(s["query"], s.get("price_from"), s.get("price_to"),
                                 extra=s.get("filters"))
            except Exception as e:
                print(f"[{s['name']}] errore: {e}")
                errors += 1
                continue
            items = [i for i in items if keep(i, s.get("include", ()), s.get("exclude", ()))]
            print(f"[{s['name']}] {len(items)} annunci letti")
            if not items:
                continue
            med = statistics.median(price_of(i) for i in items)
            min_disc = s.get("min_discount_pct", 0)
            first_run = not db.execute("select 1 from known where name=?", (s["name"],)).fetchone()
            for it in items:
                if db.execute("select 1 from seen where id=?", (it["id"],)).fetchone():
                    continue
                db.execute("insert into seen values(?)", (it["id"],))
                if first_run:  # al primo avvio memorizza soltanto, niente raffica di avvisi
                    continue
                disc = (1 - price_of(it) / med) * 100
                if disc >= min_disc:
                    msg = f"NUOVO [{s['name']}]\n{fmt(it, med)}"
                    print(msg, "\n")
                    telegram(cfg, msg)
            db.execute("insert or ignore into known values(?)", (s["name"],))
            db.commit()
        if a.once:
            if errors == len(cfg["searches"]):
                sys.exit("Tutte le ricerche sono fallite.")
            return
        next_at = max(started + interval, time.monotonic())
        if deadline and next_at > deadline:
            return
        time.sleep(max(0, next_at - time.monotonic()))


def main():
    p = argparse.ArgumentParser()
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("search")
    s.add_argument("query")
    s.add_argument("--min", type=float)
    s.add_argument("--max", type=float)
    s.add_argument("--pages", type=int, default=1)
    s.add_argument("--top", type=int, default=15)
    s.add_argument("--domain", default="vinted.it")
    s.add_argument("--include", nargs="*", default=[], help="parole obbligatorie nel titolo")
    s.add_argument("--exclude", nargs="*", default=[], help="parole da escludere dal titolo")
    s.set_defaults(f=cmd_search)
    w = sub.add_parser("watch")
    w.add_argument("--once", action="store_true", help="un solo controllo e poi esce (cloud)")
    w.add_argument("--minutes", type=float, help="controlla a intervalli regolari e si ferma dopo N minuti (cloud)")
    w.set_defaults(f=cmd_watch)
    a = p.parse_args()
    try:
        a.f(a)
    except KeyboardInterrupt:
        sys.exit(0)


if __name__ == "__main__":
    main()

