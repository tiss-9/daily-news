#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Ajoute à la base des flux RSS « mode / sourcing » et « objets / déco / cadeaux ».

Chaque média a une ou plusieurs adresses candidates. Le script teste chaque adresse EN DIRECT (HTTP + XML + au moins
un article) et n'enregistre que la première qui répond. Rien n'est écrit si le flux ne répond pas.
Les liens sont ajoutés avec le statut « À vérifier » (le dashboard les validera) et rangés dans deux groupes.

Usage, depuis la racine du projet (là où se trouve le dossier src) :
    python ajouter_flux_sourcing.py --dry-run     # teste seulement, n'écrit rien
    python ajouter_flux_sourcing.py               # teste et ajoute dans la base
Idempotent : on peut le relancer sans créer de doublons.
"""
from __future__ import annotations

import sys
import urllib.request
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from datetime import date

G_MODE = "Mode : sourcing & fournisseurs"
G_OBJETS = "Objets, déco & cadeaux"

# (média, type, thème, groupe, [adresses candidates])
CANDIDATES = [
    ("Sourcing Journal", "International", "Sourcing, chaîne d'approvisionnement", G_MODE, ["https://sourcingjournal.com/feed/"]),
    ("Just Style", "International", "Industrie textile, fournisseurs, régulation", G_MODE, ["https://www.just-style.com/feed/"]),
    ("Apparel Resources", "International", "Sourcing, usines, technologies", G_MODE, ["https://apparelresources.com/feed/"]),
    ("Fashion Dive", "International", "Industrie mode, retail", G_MODE, ["https://www.fashiondive.com/feeds/news/"]),
    ("FashionUnited", "International", "Industrie mode", G_MODE,
     ["https://fashionunited.com/rss/news", "https://fashionunited.com/rss", "https://fashionunited.com/feed"]),
    ("FashionNetwork FR", "France", "Industrie mode, sourcing", G_MODE,
     ["https://fr.fashionnetwork.com/rss/news.xml", "https://fr.fashionnetwork.com/rss", "https://fr.fashionnetwork.com/rss.xml"]),
    ("Business of Fashion", "International", "Industrie mode, matières, marques", G_MODE,
     ["https://www.businessoffashion.com/arc/outboundfeeds/rss/", "https://www.businessoffashion.com/feed/"]),
    ("Vogue Business", "International", "Business de la mode", G_MODE,
     ["https://www.voguebusiness.com/feed/rss", "https://www.voguebusiness.com/feed"]),
    ("WWD", "International", "Business de la mode", G_MODE, ["https://wwd.com/feed/"]),
    ("Innovation in Textiles", "International", "Matières, innovation textile", G_MODE,
     ["https://www.innovationintextiles.com/feed/"]),
    ("Ecotextile News", "International", "Textile durable, certifications", G_MODE, ["https://www.ecotextile.com/feed/"]),
    ("Textile Today", "International", "Production textile (Asie)", G_MODE, ["https://www.textiletoday.com.bd/feed"]),
    ("Fibre2Fashion", "International", "Matières, marchés textiles", G_MODE,
     ["https://www.fibre2fashion.com/rss/news-rss.aspx", "https://www.fibre2fashion.com/rss"]),
    ("Première Vision", "International", "Salon tissus et fournisseurs", G_MODE,
     ["https://www.premierevision.com/en/feed/", "https://www.premierevision.com/en/blog/feed/"]),
    ("Dezeen", "International", "Design, objets, architecture", G_OBJETS, ["https://www.dezeen.com/feed/"]),
    ("Designboom", "International", "Design, objets", G_OBJETS, ["https://www.designboom.com/feed/"]),
    ("Design Milk", "International", "Design, objets, déco", G_OBJETS, ["https://design-milk.com/feed/"]),
    ("Wallpaper", "International", "Design, déco, luxe", G_OBJETS, ["https://www.wallpaper.com/rss"]),
    ("Giftware Magazine", "International", "Cadeaux, tendances fournisseurs", G_OBJETS, ["https://giftwaremagazine.com/feed/"]),
    ("Gifts & Decorative Accessories", "International", "Cadeaux, déco, acheteurs", G_OBJETS,
     ["https://www.giftsanddec.com/feed/", "https://www.giftsanddec.com/rss.xml"]),
    ("Business of Home", "International", "Déco, fournisseurs, salons", G_OBJETS,
     ["https://businessofhome.com/rss", "https://businessofhome.com/feed"]),
    ("Home Textiles Today", "International", "Linge de maison, fournisseurs", G_OBJETS,
     ["https://www.hometextilestoday.com/feed/"]),
    ("Furniture Today", "International", "Mobilier, fournisseurs", G_OBJETS, ["https://www.furnituretoday.com/feed/"]),
    ("Journal du Design", "France", "Design, objets", G_OBJETS, ["https://www.journal-du-design.fr/feed/"]),
    ("Luxury Daily", "International", "Luxe, marques", G_OBJETS, ["https://www.luxurydaily.com/feed/"]),
]

UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0 Safari/537.36"


def check(url: str, timeout: int = 15) -> tuple[bool, str]:
    """(ok, détail) : HTTP 200, XML valide de type RSS/Atom/RDF, au moins un article."""
    try:
        req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/rss+xml, application/xml, text/xml, */*"})
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = resp.read(2_000_000)
    except Exception as exc:
        return False, f"{type(exc).__name__}: {str(exc)[:80]}"
    try:
        root = ET.fromstring(data)
    except Exception as exc:
        # XML un peu sale (espace avant la déclaration, caractère invalide) : feedparser, tolérant, comme l'appli.
        try:
            import feedparser
            parsed = feedparser.parse(data)
            if parsed.entries:
                return True, f"{len(parsed.entries)} articles (XML tolérant)"
        except Exception:
            pass
        return False, f"{type(exc).__name__}: {str(exc)[:80]}"
    tag = root.tag.rsplit("}", 1)[-1].lower()
    if tag not in {"rss", "feed", "rdf"}:
        return False, f"pas un flux (balise {tag})"
    items = [e for e in root.iter() if e.tag.rsplit("}", 1)[-1].lower() in {"item", "entry"}]
    return (True, f"{len(items)} articles") if items else (False, "flux vide")


def pick(candidate):
    media, kind, topic, group, urls = candidate
    tried = []
    for url in urls:
        ok, detail = check(url)
        tried.append(f"{url} -> {detail}")
        if ok:
            return candidate, url, detail, tried
    return candidate, None, "", tried


def main() -> int:
    dry = "--dry-run" in sys.argv
    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(pick, CANDIDATES))
    items, good, bad = [], 0, 0
    for (media, kind, topic, group, _), url, detail, tried in results:
        if url:
            good += 1
            print(f"OK    {media:34s} {detail:14s} {url}")
            items.append({"media": media, "type": kind, "topic": topic, "url": url, "groups": [group],
                          "kind": "live_checked_candidate", "confidence": "checked"})
        else:
            bad += 1
            print(f"ECHEC {media:34s}")
            for line in tried:
                print(f"        {line}")
    print(f"\n{good} flux fonctionnent, {bad} sans flux utilisable.")
    if dry or not items:
        print("Mode test : rien n'a été écrit." if dry else "Rien à ajouter.")
        return 0
    try:
        from src.daily_briefing import source_store
    except ImportError:
        print("Lance ce script depuis la racine du projet (le dossier qui contient « src »).")
        return 1
    res = source_store.bulk_add_links(items, catalog_date=date.today().isoformat())
    print(f"Ajouté : {res['added_media']} médias, {res['added_links']} liens ({res['existing_links']} déjà présents, {res['invalid']} invalides).")
    print("Ouvre le dashboard, onglet Sources : les nouveaux liens sont en « À vérifier », lance la vérification des flux.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
