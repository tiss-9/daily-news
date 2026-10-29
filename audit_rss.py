#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Audit non-destructif des URL RSS de la base SQLite (ou de l’ancien sources.py).
- Ne modifie ni la base ni le script de newsletter.
- Vérifie HTTP, redirections, type de contenu, XML et présence d'articles.
- Produit un CSV et un JSON horodatés.
Compatible avec Python 3.10+ (bibliothèque standard uniquement).
"""

from __future__ import annotations

import csv
import importlib.util
import json
import sys
import time
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

TIMEOUT_SECONDS = 15
MAX_WORKERS = 4
MAX_BYTES = 2_000_000
USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/130.0.0.0 Safari/537.36 (RSS feed audit; contact site owner if needed)"
)

FIELDS = [
    "edition", "media", "topic", "url", "status", "http_status",
    "final_url", "content_type", "bytes_read", "xml_valid",
    "article_count", "classification", "details", "elapsed_seconds",
]


def load_sources(folder: Path) -> list[dict[str, Any]]:
    """Lit SQLite, avec compatibilité pour un ancien fichier sources.py."""
    path = folder / "sources.py"
    if path.exists():
        spec = importlib.util.spec_from_file_location("daily_briefing_sources_for_audit", path)
        if spec is None or spec.loader is None:
            raise RuntimeError(f"Impossible de charger {path}")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        matrices = (
            ("FRANCE", getattr(module, "MATRICE_FRANCE", None)),
            ("INTERNATIONAL", getattr(module, "MATRICE_INTERNATIONAL", None)),
        )
    else:
        from source_store import export_matrices
        france, international = export_matrices()
        matrices = (("FRANCE", france), ("INTERNATIONAL", international))

    rows: list[dict[str, Any]] = []
    for edition, matrix in matrices:
        if not isinstance(matrix, list):
            print(f"AVERTISSEMENT : matrice {edition} introuvable ou invalide.")
            continue
        for item in matrix:
            if not isinstance(item, dict) or not item.get("url"):
                continue
            rows.append({
                "edition": edition,
                "media": str(item.get("media", "")),
                "topic": str(item.get("topic", "")),
                "url": str(item["url"]),
            })

    if not rows:
        raise RuntimeError("Aucune URL trouvée dans les matrices de sources.")
    return rows


def local_name(tag: str) -> str:
    return tag.rsplit("}", 1)[-1].lower()


def inspect_xml(data: bytes) -> tuple[bool, int, str]:
    """Retourne (XML valide, nombre d'articles, note)."""
    stripped = data.lstrip(b"\xef\xbb\xbf \t\r\n")
    if not stripped:
        return False, 0, "Réponse vide"

    # Beaucoup de sites renvoient une page de blocage HTML avec HTTP 200.
    head = stripped[:500].lower()
    if head.startswith(b"<!doctype html") or head.startswith(b"<html"):
        return False, 0, "La réponse ressemble à une page HTML, pas à un flux XML"

    try:
        root = ET.fromstring(data)
    except ET.ParseError as exc:
        return False, 0, f"XML invalide : {exc}"

    count = 0
    for element in root.iter():
        if local_name(element.tag) in ("item", "entry"):
            count += 1

    root_name = local_name(root.tag)
    if root_name not in ("rss", "feed", "rdf"):
        # Certains flux RSS/RDF utilisent un namespace et un nom de racine différent.
        if count == 0:
            return True, 0, f"XML valide, mais racine inattendue : {root_name}"

    if count == 0:
        return True, 0, "XML valide, aucun élément item/entry détecté"
    return True, count, "Flux XML exploitable en apparence"


def audit_one(source: dict[str, Any]) -> dict[str, Any]:
    started = time.perf_counter()
    result: dict[str, Any] = {
        **source,
        "status": "ERREUR",
        "http_status": "",
        "final_url": "",
        "content_type": "",
        "bytes_read": 0,
        "xml_valid": "",
        "article_count": "",
        "classification": "",
        "details": "",
        "elapsed_seconds": "",
    }

    req = urllib.request.Request(
        source["url"],
        headers={
            "User-Agent": USER_AGENT,
            "Accept": "application/rss+xml, application/atom+xml, application/xml, text/xml, */*;q=0.8",
            "Accept-Encoding": "identity",
        },
        method="GET",
    )

    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT_SECONDS) as response:
            status_code = response.getcode()
            final_url = response.geturl()
            content_type = response.headers.get("Content-Type", "")
            data = response.read(MAX_BYTES + 1)
            if len(data) > MAX_BYTES:
                data = data[:MAX_BYTES]
                truncated = True
            else:
                truncated = False

        result["http_status"] = status_code
        result["final_url"] = final_url
        result["content_type"] = content_type
        result["bytes_read"] = len(data)

        if status_code < 200 or status_code >= 300:
            result["status"] = "HTTP_NON_2XX"
            result["classification"] = "À INVESTIGUER"
            result["details"] = f"Réponse HTTP {status_code}"
        else:
            xml_valid, article_count, note = inspect_xml(data)
            result["xml_valid"] = xml_valid
            result["article_count"] = article_count
            result["details"] = note + (" (réponse tronquée à 2 Mo)" if truncated else "")

            if not xml_valid:
                result["status"] = "HTTP_OK_NON_XML"
                result["classification"] = "À CORRIGER / FALLBACK"
            elif article_count == 0:
                result["status"] = "XML_SANS_ARTICLES"
                result["classification"] = "À INVESTIGUER"
            else:
                result["status"] = "OK"
                result["classification"] = "PROBABLEMENT VALIDE"

            # Un content-type HTML est un indice, mais l'analyse du corps prime.
            if "text/html" in content_type.lower() and xml_valid:
                result["details"] += " ; Content-Type déclaré text/html"

    except urllib.error.HTTPError as exc:
        result["http_status"] = exc.code
        result["final_url"] = exc.geturl()
        result["content_type"] = exc.headers.get("Content-Type", "") if exc.headers else ""
        result["status"] = f"HTTP_{exc.code}"
        if exc.code in (401, 403, 429):
            result["classification"] = "À INVESTIGUER (blocage/limite possible)"
        elif exc.code == 404 or exc.code == 410:
            result["classification"] = "CANDIDAT À REMPLACEMENT"
        else:
            result["classification"] = "À INVESTIGUER"
        result["details"] = str(exc.reason or exc)
    except Exception as exc:
        result["status"] = "ERREUR_REQUÊTE"
        result["classification"] = "À INVESTIGUER"
        result["details"] = f"{type(exc).__name__}: {exc}"

    result["elapsed_seconds"] = round(time.perf_counter() - started, 2)
    return result


def main() -> int:
    project_folder = Path(__file__).resolve().parent
    from src.daily_briefing.storage import DATA_DIR
    reports_folder = DATA_DIR / "reports"
    reports_folder.mkdir(parents=True, exist_ok=True)
    try:
        sources = load_sources(project_folder)
    except Exception as exc:
        print(f"ERREUR : {exc}")
        return 1

    # Audit toutes les entrées, mais évite de retester deux fois exactement la même URL.
    unique: dict[str, dict[str, Any]] = {}
    duplicates: dict[str, list[dict[str, Any]]] = {}
    for row in sources:
        key = row["url"]
        if key not in unique:
            unique[key] = row
            duplicates[key] = [row]
        else:
            duplicates[key].append(row)

    print(f"\nAudit RSS non destructif — {len(sources)} entrées, {len(unique)} URL uniques")
    print(f"Timeout : {TIMEOUT_SECONDS}s | Concurrence : {MAX_WORKERS}")
    print("Aucun fichier source ne sera modifié.\n")

    results_by_url: dict[str, dict[str, Any]] = {}
    with ThreadPoolExecutor(max_workers=MAX_WORKERS) as pool:
        future_map = {pool.submit(audit_one, row): url for url, row in unique.items()}
        completed = 0
        for future in as_completed(future_map):
            url = future_map[future]
            try:
                result = future.result()
            except Exception as exc:
                result = {**unique[url], "status": "ERREUR_INTERNE",
                          "classification": "À INVESTIGUER", "details": str(exc),
                          "http_status": "", "final_url": "", "content_type": "",
                          "bytes_read": "", "xml_valid": "", "article_count": "",
                          "elapsed_seconds": ""}
            results_by_url[url] = result
            completed += 1
            code = result.get("http_status") or result.get("status")
            print(f"[{completed:02}/{len(unique)}] {result['media']} | {code} | {result['classification']}")

    # Réassocie chaque URL à chaque rubrique de la matrice, même en cas de doublon.
    results = []
    for row in sources:
        base = dict(results_by_url[row["url"]])
        base.update({
            "edition": row["edition"],
            "media": row["media"],
            "topic": row["topic"],
            "url": row["url"],
        })
        results.append(base)

    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    csv_path = reports_folder / f"audit_rss_{stamp}.csv"
    json_path = reports_folder / f"audit_rss_{stamp}.json"

    with csv_path.open("w", newline="", encoding="utf-8-sig") as handle:
        writer = csv.DictWriter(handle, fieldnames=FIELDS, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(results)

    with json_path.open("w", encoding="utf-8") as handle:
        json.dump(results, handle, ensure_ascii=False, indent=2)

    counts: dict[str, int] = {}
    for result in results:
        label = result["classification"]
        counts[label] = counts.get(label, 0) + 1

    print("\n========== RÉSUMÉ ==========")
    for label, count in sorted(counts.items()):
        print(f"{label}: {count}")
    print(f"\nRapport CSV : {csv_path}")
    print(f"Rapport JSON : {json_path}")
    print("\nImportant : un 403/429 ne prouve pas que le flux est mort ; vérifie les candidats avant toute modification.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
