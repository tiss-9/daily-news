import os
import builtins
import re
import json
import time
import smtplib
import unicodedata
import requests
import feedparser
from datetime import datetime, timedelta, timezone
from html import escape
from urllib.parse import urljoin, urlparse, quote_plus
from bs4 import BeautifulSoup
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart
import anthropic
from dotenv import load_dotenv
from ddgs import DDGS


def log_print(*args, **kwargs):
    """Affiche chaque message de console avec horodatage et niveau."""
    sep = kwargs.get("sep", " ")
    message = sep.join(str(arg) for arg in args)
    normalized = message.lstrip().lower()
    if normalized.startswith(("erreur", "attention", "warning", "avertissement")):
        level = "WARNING"
    else:
        level = "INFO"
    timestamp = datetime.now().astimezone().strftime("%Y-%m-%d %H:%M:%S")
    builtins.print(f"{timestamp} | {level} | {message}", file=kwargs.get("file", None) or __import__("sys").stdout, flush=kwargs.get("flush", False))

# La base SQLite est la source unique du catalogue. Pas de fallback vers sources.py.
from source_store import export_matrices
MATRICE_FRANCE, MATRICE_INTERNATIONAL = export_matrices()

# Charge les variables d'environnement depuis le fichier .env
load_dotenv()

ANTHROPIC_API_KEY = os.getenv("ANTHROPIC_API_KEY")
EMAIL_SENDER = os.getenv("EMAIL_SENDER")
EMAIL_PASSWORD = os.getenv("EMAIL_PASSWORD")

# Choix du fournisseur LLM : "gemini" (gratuit) ou "anthropic"
LLM_PROVIDER = os.getenv("LLM_PROVIDER", "gemini").strip().lower()
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY")
GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-flash-latest")

# Chargement et nettoyage des listes de destinataires multiples depuis le .env
EMAIL_RECV_FRANCE = [e.strip() for e in os.getenv("EMAIL_RECV_FRANCE", "").split(",") if e.strip()]
EMAIL_RECV_INTERNATIONAL = [e.strip() for e in os.getenv("EMAIL_RECV_INTERNATIONAL", "").split(",") if e.strip()]

if not EMAIL_SENDER or not EMAIL_PASSWORD:
    log_print("Erreur : Vos secrets principaux (EMAIL_SENDER, EMAIL_PASSWORD) ne sont pas définis dans le .env !")
    exit(1)

if LLM_PROVIDER == "anthropic" and not ANTHROPIC_API_KEY:
    log_print("Erreur : LLM_PROVIDER=anthropic mais ANTHROPIC_API_KEY n'est pas défini dans le .env !")
    exit(1)

if LLM_PROVIDER == "gemini" and not GEMINI_API_KEY:
    log_print("Erreur : LLM_PROVIDER=gemini mais GEMINI_API_KEY n'est pas défini dans le .env !")
    exit(1)

if LLM_PROVIDER not in ("anthropic", "gemini"):
    log_print(f"Erreur : LLM_PROVIDER '{LLM_PROVIDER}' inconnu (valeurs possibles : gemini, anthropic).")
    exit(1)

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
}

# Domaines à exclure (stock photos avec filigrane, marketplaces, posters) et domaines de confiance (musées, Wikimedia)
ART_BLACKLIST = (
    "alamy", "shutterstock", "istockphoto", "gettyimages", "dreamstime", "123rf", "depositphotos",
    "pinterest", "redbubble", "etsy", "fineartamerica", "pixels.com", "ebay", "amazon", "walmart",
    "aliexpress", "alibaba", "temu", "zazzle", "pngtree", "freepik", "adobe", "saatchiart",
    "posterlounge", "europosters", "allposters", "wallpaper",
)
ART_WHITELIST = (
    "wikimedia.org", "wikipedia.org", "metmuseum.org", "artic.edu", "rijksmuseum.nl", "nga.gov",
    "nationalgallery", "louvre.fr", "museodelprado.es", "musee-orsay.fr", "si.edu", "loc.gov",
    "getty.edu", "gallica.bnf.fr",
)

# Mots vides ignorés pour vérifier qu'une image correspond bien au titre de l'œuvre
TITLE_STOPWORDS = {
    "le", "la", "les", "un", "une", "des", "du", "de", "et", "the", "of", "and",
    "der", "die", "das", "el", "los", "las", "del", "dans", "sur", "aux", "au",
}

def scrape_web_fallback(url):
    """Fallback de scraping HTML direct si le flux RSS est indisponible."""
    try:
        response = requests.get(url, headers=HEADERS, timeout=10)
        if response.status_code == 200:
            content_type = response.headers.get("Content-Type", "").lower()
            body_start = response.text.lstrip()[:200].lower()
            looks_xml = ("xml" in content_type) or body_start.startswith(("<?xml", "<rss", "<feed", "<rdf:rdf"))
            if looks_xml:
                # RSS/Atom : laisser feedparser traiter le document XML, sans l'interpréter comme HTML.
                parsed_feed = feedparser.parse(response.content)
                articles = []
                for entry in parsed_feed.entries[:5]:
                    title = str(entry.get("title", "")).strip()
                    link = str(entry.get("link", "")).strip()
                    summary = str(entry.get("summary", entry.get("description", "")))
                    if title and link:
                        articles.append({"title": title, "link": link, "summary": BeautifulSoup(summary, "html.parser").get_text(" ", strip=True)[:300]})
                return articles

            soup = BeautifulSoup(response.text, "html.parser")
            articles = []
            for item in soup.find_all(["article", "div"], limit=5):
                title_tag = item.find(["h2", "h3", "a"])
                if title_tag and title_tag.get_text(strip=True):
                    link_tag = item.find("a", href=True)
                    link = urljoin(response.url, link_tag["href"]) if link_tag else response.url
                    articles.append({"title": title_tag.get_text(" ", strip=True), "link": link, "summary": ""})
            return articles
    except Exception as e:
        log_print(f"Attention : Erreur Scraping Fallback pour {url}: {e}")
    return []

def get_article_image(url):
    """Récupère l'image principale d'un article via og:image / twitter:image."""
    try:
        response = requests.get(url, headers=HEADERS, timeout=10, allow_redirects=True)
        if response.status_code != 200:
            return None
        soup = BeautifulSoup(response.text, "html.parser")
        for attrs in (
            {"property": "og:image"},
            {"name": "twitter:image"},
            {"property": "og:image:url"},
        ):
            tag = soup.find("meta", attrs=attrs)
            if tag and tag.get("content"):
                return urljoin(response.url, tag["content"].strip())
    except Exception as e:
        log_print(f"Attention : pas d'image pour {url}: {e}")
    return None

def _is_image_url(url, timeout=6):
    """Vérifie qu'une URL répond réellement avec un contenu image."""
    if not isinstance(url, str) or not url.lower().startswith("https://"):
        return False
    try:
        response = requests.get(
            url, headers=HEADERS, timeout=timeout, allow_redirects=True, stream=True
        )
        try:
            return response.status_code == 200 and response.headers.get("Content-Type", "").lower().startswith("image/")
        finally:
            response.close()
    except requests.RequestException:
        return False


def _search_bing_image_urls(query, limit=8):
    """Recherche de secours via la page HTML Bing Images, sans clé API."""
    try:
        response = requests.get(
            "https://www.bing.com/images/search",
            params={"q": query, "form": "HDRSC3"},
            headers=HEADERS,
            timeout=10,
        )
        response.raise_for_status()
        # Les résultats Bing exposent souvent les métadonnées dans des attributs m="{...}".
        soup = BeautifulSoup(response.text, "html.parser")
        urls = []
        for tag in soup.select("a.iusc"):
            metadata = tag.get("m", "")
            if not metadata:
                continue
            try:
                item = json.loads(metadata)
            except (TypeError, json.JSONDecodeError):
                continue
            candidate = item.get("murl")
            if candidate and candidate.startswith("https://") and candidate not in urls:
                urls.append(candidate)
                if len(urls) >= limit:
                    break
        return urls
    except Exception as exc:
        log_print(f"Attention : recherche Bing Images échouée pour '{query}': {exc}")
        return []


def search_fallback_image(query):
    """Recherche une image d'article : DuckDuckGo d'abord, Bing Images en secours."""
    # Premier moteur : DDGS. Un échec de bibliothèque ne bloque pas la pipeline.
    try:
        results = DDGS().images(query, max_results=8)
        for result in results:
            img_url = result.get("image")
            if _is_image_url(img_url):
                log_print(f"Image article trouvée via DuckDuckGo : {query}")
                return img_url
    except Exception as exc:
        log_print(f"Attention : DuckDuckGo indisponible pour '{query}': {exc}")

    # Secours indépendant de la bibliothèque DDGS.
    for img_url in _search_bing_image_urls(query, limit=8):
        if _is_image_url(img_url):
            log_print(f"Image article trouvée via Bing Images : {query}")
            return img_url

    log_print(f"Attention : aucun moteur n'a fourni d'image valide pour '{query}'.")
    return None

def get_photo_of_the_day():
    """Photo du jour Wikimedia Commons (API Wikifeeds) avec légende courte."""
    wiki_headers = {"User-Agent": "daily-briefing/1.0 (usage perso)"}
    for days_back in (0, 1):
        day = datetime.now(timezone.utc) - timedelta(days=days_back)
        for lang in ("fr", "en"):
            url = f"https://api.wikimedia.org/feed/v1/wikipedia/{lang}/featured/{day:%Y/%m/%d}"
            try:
                r = requests.get(url, headers=wiki_headers, timeout=10)
                if r.status_code != 200:
                    continue
                img = r.json().get("image")
                if not img:
                    continue
                thumb = (img.get("thumbnail") or {}).get("source")
                if not thumb:
                    continue

                # Version 960px (meilleure netteté), sinon on garde la vignette d'origine
                src = re.sub(r"/\d+px-", "/960px-", thumb)
                try:
                    head = requests.head(src, headers=wiki_headers, timeout=5, allow_redirects=True)
                    if head.status_code != 200:
                        src = thumb
                except Exception:
                    src = thumb

                raw = (img.get("description") or {}).get("text", "")
                caption = " ".join(BeautifulSoup(raw, "html.parser").text.split())
                if len(caption) > 220:
                    caption = caption[:220].rsplit(" ", 1)[0].rstrip(",;:") + "…"

                return {
                    "image": src,
                    "caption": caption,
                    "link": img.get("file_page") or "https://commons.wikimedia.org/wiki/Commons:Picture_of_the_day",
                }
            except Exception as e:
                log_print(f"Attention : photo du jour indisponible ({lang}) : {e}")
    return None

def _host_matches(url, names):
    """True si le domaine de l'URL contient l'un des fragments donnés."""
    host = urlparse(url or "").netloc.lower()
    return any(n in host for n in names)

def _norm(text):
    """Minuscules, sans accents ni ponctuation (pour comparer des titres)."""
    text = unicodedata.normalize("NFKD", str(text or "")).encode("ascii", "ignore").decode("ascii")
    return re.sub(r"[^a-z0-9]+", " ", text.lower()).strip()

def _is_relevant(result, title, artist):
    """Vérifie que l'image trouvée correspond bien à l'œuvre (et pas à une pub ou un hors-sujet)."""
    haystack = set(_norm(" ".join([
        result.get("title") or "",
        result.get("url") or "",
        result.get("image") or "",
    ])).split())

    artist_words = _norm(artist).split()
    surname = artist_words[-1] if artist_words else ""
    surname_hit = len(surname) >= 3 and surname in haystack

    title_words = [w for w in _norm(title).split() if len(w) >= 4 and w not in TITLE_STOPWORDS]
    if not title_words:
        return surname_hit
    hits = sum(1 for w in title_words if w in haystack)

    return (surname_hit and hits >= 1) or (hits / len(title_words) >= 0.6)

def _wikimedia_thumb(img_url):
    """Réduit une image upload.wikimedia.org à 1280px de large (évite les originaux de 10+ Mo dans le mail)."""
    m = re.match(r"^(https://upload\.wikimedia\.org/wikipedia/(?:commons|en|fr))/(?:thumb/)?([0-9a-f]/[0-9a-f]{2})/([^/]+)", img_url)
    if not m:
        return img_url
    base, path, fname = m.groups()
    thumb = f"{base}/thumb/{path}/{fname}/1280px-{fname}"
    try:
        head = requests.head(thumb, headers=HEADERS, timeout=5, allow_redirects=True)
        if head.status_code == 200 and head.headers.get("Content-Type", "").startswith("image"):
            return thumb
    except Exception:
        pass
    return img_url

def get_artwork_image(artwork):
    """Cherche via DuckDuckGo l'image de l'œuvre choisie par le LLM (filtrée : pertinente, sans stock/filigrane, haute résolution)."""
    if not artwork or not artwork.get("title") or not artwork.get("artist"):
        return None

    title = str(artwork["title"]).strip()
    artist = str(artwork["artist"]).strip()
    year = str(artwork.get("year", "")).strip()

    queries = [
        f"{title} {artist} site:commons.wikimedia.org",
        f'"{title}" {artist}',
    ]
    # Filtres natifs DDG, du plus strict au plus souple
    filter_tiers = [
        {"size": "Large", "license_image": "Public"},
        {"size": "Large"},
    ]

    for query in queries:
        for opts in filter_tiers:
            try:
                time.sleep(1)
                results = DDGS().images(query, max_results=20, **opts)
            except Exception as e:
                log_print(f"Attention : recherche d'œuvre échouée pour '{query}' ({opts}): {e}")
                continue

            candidates = []
            for r in results:
                img_url = r.get("image") or ""
                page_url = r.get("url") or ""
                if not img_url.lower().startswith("https"):
                    continue
                if _host_matches(img_url, ART_BLACKLIST) or _host_matches(page_url, ART_BLACKLIST):
                    continue
                try:
                    w, h = int(r.get("width") or 0), int(r.get("height") or 0)
                except (TypeError, ValueError):
                    continue
                if h == 0 or min(w, h) < 700 or not (0.6 <= w / h <= 2.5):
                    continue
                if not _is_relevant(r, title, artist):
                    continue
                trusted = _host_matches(img_url, ART_WHITELIST) or _host_matches(page_url, ART_WHITELIST)
                candidates.append((not trusted, r))

            # Tri stable : sources de confiance d'abord
            candidates.sort(key=lambda c: c[0])

            for _, r in candidates[:8]:
                img_url = r["image"]
                try:
                    head = requests.head(img_url, headers=HEADERS, timeout=5, allow_redirects=True)
                    if head.status_code != 200 or not head.headers.get("Content-Type", "").startswith("image"):
                        continue
                except Exception:
                    continue
                caption = f"{title}, {artist}, {year}" if year else f"{title}, {artist}"
                return {
                    "image": _wikimedia_thumb(img_url),
                    "caption": escape(caption),
                    "link": r.get("url") or img_url,
                    "label": "ŒUVRE DU JOUR",
                }

    # Dernier recours indépendant de DDGS : Bing Images. On conserve les garde-fous
    # (domaines blacklistés, correspondance titre/artiste et validation du contenu image).
    for query in queries:
        for img_url in _search_bing_image_urls(query, limit=12):
            if _host_matches(img_url, ART_BLACKLIST):
                continue
            if not _is_relevant({"title": "", "url": img_url, "image": img_url}, title, artist):
                continue
            if not _is_image_url(img_url):
                continue
            caption = f"{title}, {artist}, {year}" if year else f"{title}, {artist}"
            log_print(f"Œuvre du jour trouvée via Bing Images : {title} — {artist}")
            return {
                "image": _wikimedia_thumb(img_url),
                "caption": escape(caption),
                "link": img_url,
                "label": "ŒUVRE DU JOUR",
            }

    log_print(f"Attention : aucune image pertinente trouvée pour '{title}' ({artist}).")
    return None

def collect_news(scope):
    """Collecte les articles et regroupe les avertissements RSS par média."""
    log_print(f"Debut de la collecte multi-sources pour l'Édition {scope}...")

    matrice = MATRICE_FRANCE if scope == "FRANCE" else MATRICE_INTERNATIONAL
    all_articles = []
    rss_warnings = {}  # média -> liste de problèmes rencontrés sur ses flux

    def add_rss_warning(media_name, message):
        rss_warnings.setdefault(media_name, []).append(message)

    for source in matrice:
        media = source["media"]
        topic = source["topic"]
        url = source["url"]

        try:
            # Requête explicite pour récupérer les statuts HTTP que feedparser peut masquer.
            response = requests.get(
                url,
                timeout=15,
                headers={"User-Agent": "Mozilla/5.0 (compatible; DailyBriefing/1.0)"},
            )

            if response.status_code >= 400:
                add_rss_warning(
                    media,
                    f"lien : {url} — HTTP {response.status_code} {response.reason}",
                )
                feed = None  # Une page d'erreur HTML ne doit pas être signalée en plus comme XML mal formé.
            else:
                feed = feedparser.parse(response.content)
                if getattr(feed, "bozo", False):
                    parse_error = getattr(feed, "bozo_exception", None)
                    add_rss_warning(media, f"lien : {url} — flux mal formé : {parse_error}")

            if feed is not None and feed.entries:
                for entry in feed.entries[:5]:
                    summary = entry.get('summary', entry.get('description', ''))
                    soup_summary = BeautifulSoup(summary, "html.parser").text.strip()
                    all_articles.append({
                        "media": media,
                        "topic": topic,
                        "title": entry.get('title', ''),
                        "link": entry.get('link', url),
                        "summary": soup_summary[:300]
                    })
            else:
                fallback_url = source.get("fallback_web", url)
                web_articles = scrape_web_fallback(fallback_url)
                for wa in web_articles:
                    all_articles.append({
                        "media": media,
                        "topic": topic,
                        "title": wa["title"],
                        "link": wa["link"],
                        "summary": wa["summary"]
                    })
                if response.status_code < 400 and feed is not None and not feed.entries:
                    add_rss_warning(
                        media,
                        f"lien : {url} — aucun article RSS ; fallback web utilisé",
                    )
        except Exception as e:
            add_rss_warning(media, f"lien : {url} — {type(e).__name__} : {e}")
            try:
                fallback_url = source.get("fallback_web", url)
                web_articles = scrape_web_fallback(fallback_url)
                for wa in web_articles:
                    all_articles.append({
                        "media": media,
                        "topic": topic,
                        "title": wa["title"],
                        "link": wa["link"],
                        "summary": wa["summary"]
                    })
            except Exception as fallback_error:
                add_rss_warning(
                    media,
                    f"fallback web : {fallback_url} — {type(fallback_error).__name__} : {fallback_error}",
                )

    # Affiche les avertissements en un seul bloc par média, en conservant l'ordre des sources.
    for media, messages in rss_warnings.items():
        log_print(f"Attention : problèmes RSS pour {media} :")
        for message in messages:
            log_print(f"  - {message}")

    log_print(f"Total articles bruts collectés ({scope}) : {len(all_articles)}")
    return all_articles

def call_gemini(prompt):
    """Appelle l'API Gemini (palier gratuit) et renvoie le texte brut, avec quelques tentatives si quota/erreur temporaire."""
    from google import genai
    from google.genai import types

    client = genai.Client(api_key=GEMINI_API_KEY)
    last_error = None
    for attempt in range(1, 4):
        try:
            response = client.models.generate_content(
                model=GEMINI_MODEL,
                contents=prompt,
                config=types.GenerateContentConfig(
                    response_mime_type="application/json",
                    max_output_tokens=16384,
                ),
            )
            return response.text or ""
        except Exception as e:
            last_error = e
            log_print(f"Attention : appel Gemini échoué (tentative {attempt}/3) : {e}")
            time.sleep(20 * attempt)
    raise last_error

def generate_newsletter_json(news_data, scope):
    """Envoie la collecte brute au LLM (Gemini ou Claude) pour extraire un JSON structuré avec un ton purement journalistique."""
    log_print(f"Traitement et structuration JSON par {LLM_PROVIDER} (Édition {scope})...")

    scope_instructions = (
        "Focus exclusif sur la FRANCE (Économie, Politique, Business, Tech et impact sur les entreprises et ménages français)."
        if scope == "FRANCE"
        else "Focus exclusif sur l'INTERNATIONAL (Marchés mondiaux, Géopolitique globale, Tech & AI mondiale, Macroéconomie internationale)."
    )

    prompt = f"""
Tu es un rédacteur en chef financier et géopolitique senior pour un média de référence mondial (style Bloomberg, Financial Times, Les Échos).

PÉRIMÈTRE DE L'ÉDITION : Édition {scope}.
{scope_instructions}

DIRECTIVES STRICTES DE RÉDACTION (ANTI-STYLE IA) :
1. ABSOLUMENT AUCUN MOT OU PHRASE D'INTRODUCTION OU DE TRANSITION FLOU/ROBOTIQUE.
   - Interdit : "Bonjour", "Voici votre briefing", "Dans un monde en constante évolution", "Il convient de noter", "Face aux défis actuels", "En conclusion".
2. TON BRUT, DIRECT ET PERCUTANT :
   - Phrases courtes, orientées chiffres, faits, décisions et impacts macroéconomiques ou géopolitiques directs.
   - Attaque immédiatement chaque analyse par le fait principal ou la décision stratégique.
3. ŒUVRE DU JOUR :
   - Choisis UNE œuvre extrêmement célèbre (peinture de préférence ; ou photographie historique iconique) en résonance avec l'actualité de cette édition.
   - Titre exact et officiel, artiste, année. Pour une peinture, artiste mort depuis plus de 70 ans.
   - Aucune œuvre obscure : si tu as un doute sur le titre exact ou l'artiste, choisis une autre œuvre.
4. CHIFFRES CLÉS :
   - "number" = valeur numérique COURTE, 10 caractères maximum, jamais une phrase ni une formule vague (ex valides : "700+", "58,5 M€", "+3,7%", "1,4 Md€"). Interdit : "Plusieurs centaines de M€".
   - "label" = 5 mots maximum, 35 caractères maximum.
   - Si aucun chiffre précis n'est disponible pour un sujet, choisis un autre chiffre.

Génère un objet JSON **strictement valide** (sans markdown autour, sans ```json, uniquement le texte JSON brut) respectant EXACTEMENT la structure suivante :

{{
  "metrics": [
    {{
      "number": "Chiffre clé court, 10 caractères max (ex: +3,7% ou 1,4 Md€)",
      "label": "Libellé en majuscules, 5 mots max"
    }},
    {{
      "number": "Chiffre clé",
      "label": "Libellé synthétique"
    }},
    {{
      "number": "Chiffre clé",
      "label": "Libellé synthétique"
    }}
  ],
  "top_5": [
    {{
      "media": "Nom exact du média",
      "topic": "Thématique",
      "title": "Titre incisif et factuel",
      "summary": "Résumé de 2 à 3 phrases ultra-dense. Les faits -> La cause/chiffre clé -> L'impact direct sur les marchés ou les institutions.",
      "url": "Lien URL valide issu des données brutes"
    }}
    // EXACTEMENT 5 ÉLÉMENTS DANS CE TABLEAU
  ],
  "flashs": [
    {{
      "media": "Nom exact du média",
      "text": "Brève incisive et factuelle rédigée en une seule phrase percutante.",
      "url": "Lien URL valide issu des données brutes"
    }}
    // EXACTEMENT 15 ÉLÉMENTS DANS CE TABLEAU
  ],
  "artwork": {{
    "title": "Titre exact et officiel de l'œuvre",
    "artist": "Nom de l'artiste",
    "year": "Année ou période"
  }}
}}

DONNÉES BRUTES COLLECTÉES ({scope}) :
{news_data}
"""

    if LLM_PROVIDER == "gemini":
        full_text = call_gemini(prompt)
    else:
        client = anthropic.Anthropic(api_key=ANTHROPIC_API_KEY)
        response = client.messages.create(
            model="claude-sonnet-5-5",
            max_tokens=8192,
            messages=[{"role": "user", "content": prompt}]
        )

        full_text = ""
        for block in response.content:
            if hasattr(block, "text"):
                full_text += block.text

    full_text = full_text.strip()
    if full_text.startswith("```json"):
        full_text = full_text[7:]
    if full_text.endswith("```"):
        full_text = full_text[:-3]
    
    return json.loads(full_text.strip())

def build_html_email(data, scope):
    """Génère l'e-mail complet avec une typographie agrandie, lisible et un footer interactif."""
    
    header_title = "ÉDITION FRANCE" if scope == "FRANCE" else "ÉDITION INTERNATIONALE"
    subtitle_text = "BUSINESS, POLITIQUE & MACRO" if scope == "FRANCE" else "MARKETS, GEOPOLITICS & TECH"

    # 1. Génération des 3 chiffres percutants
    metrics_data = data.get("metrics", [])
    metrics_cells = ""
    for i, m in enumerate(metrics_data):
        divider = "border-left: 1px solid #d1c4b2;" if i > 0 else ""
        # Filet de sécurité : la police du chiffre diminue si le LLM renvoie un texte trop long
        num_len = len(str(m['number']))
        num_size = 26 if num_len <= 10 else (20 if num_len <= 16 else 16)
        metrics_cells += f"""
        <td width="33%" align="center" valign="top" style="width: 33%; padding: 6px 12px; {divider}">
            <div class="metric-num" style="font-family: fabrikat_monomedium, ui-monospace, monospace; font-size: {num_size}px; font-weight: bold; color: #e53316; line-height: 1.1; margin-bottom: 10px; word-break: break-word; text-align: center;">{m['number']}</div>
            <div class="metric-label" style="font-family: baton_turboregular, Arial, sans-serif; font-size: 12px; font-weight: 700; color: #554330; text-transform: uppercase; letter-spacing: 1px; line-height: 1.4; text-align: center;">{m['label']}</div>
        </td>
        """

    metrics_html = f"""
    <table width="730" border="0" cellspacing="0" cellpadding="0" align="center" class="wrapper" style="width: 730px; border-collapse: collapse;">
      <tr>
        <td width="60" class="side15" style="width: 60px;">&nbsp;</td>
        <td>
          <table width="100%" border="0" cellspacing="0" cellpadding="0">
            <tr><td bgcolor="#291f13" height="1" style="line-height: 0px; font-size: 0px;">&nbsp;</td></tr>
            <tr>
              <td align="center" style="font-family: fabrikat_monomedium, ui-monospace, monospace; color: #e53316; font-size: 17px; line-height: 22px; padding: 15px 0px; text-transform: uppercase; font-weight: bold;">
                CHIFFRES CLÉS DE LA SEMAINE
              </td>
            </tr>
            <tr><td bgcolor="#291f13" height="1" style="line-height: 0px; font-size: 0px;">&nbsp;</td></tr>
            <tr><td height="30" style="height: 30px;">&nbsp;</td></tr>
            <tr>
              <td>
                <table width="100%" border="0" cellspacing="0" cellpadding="0" style="table-layout: fixed; width: 100%;">
                  <tr>
                    {metrics_cells}
                  </tr>
                </table>
              </td>
            </tr>
            <tr><td height="50" style="height: 50px;" class="height30">&nbsp;</td></tr>
          </table>
        </td>
        <td width="60" class="side15" style="width: 60px;">&nbsp;</td>
      </tr>
    </table>
    """ if metrics_data else ""

    # Photo / œuvre du jour (vide si indisponible)
    photo = data.get("photo")
    photo_html = f"""
    <tr>
      <td>
        <table width="730" border="0" cellspacing="0" cellpadding="0" align="center" class="wrapper" style="width: 730px; border-collapse: collapse;">
          <tr>
            <td width="60" class="side15" style="width: 60px;">&nbsp;</td>
            <td align="center">
              <a href="{photo['link']}" target="_blank">
                <img src="{photo['image']}" alt="" style="width: auto; max-width: 100%; max-height: 520px; height: auto; display: block; margin: 0 auto; border: 0; border-radius: 3px;">
              </a>
              <div style="font-family: baton_turboregular, Arial, sans-serif; font-size: 14px; line-height: 21px; color: #554330; font-style: italic; padding: 12px 20px 0 20px; text-align: center;">{photo['caption']}</div>
              <div style="font-family: fabrikat_monomedium, ui-monospace, monospace; font-size: 11px; color: #786855; text-transform: uppercase; letter-spacing: 1px; padding-top: 8px; text-align: center;">{photo.get('label', 'PHOTO DU JOUR &bull; WIKIMEDIA COMMONS')}</div>
            </td>
            <td width="60" class="side15" style="width: 60px;">&nbsp;</td>
          </tr>
          <tr><td colspan="3" height="40" class="height30" style="height: 40px;">&nbsp;</td></tr>
        </table>
      </td>
    </tr>
    """ if photo else ""

    # Bloc image d'un article du top 5 (vide si pas d'image)
    def image_block(item):
        if not item.get("image"):
            return ""
        return f"""
        <!-- Image de l'article -->
        <table width="730" border="0" cellspacing="0" cellpadding="0" align="center" class="wrapper" style="width: 730px; border-collapse: collapse;">
          <tr>
            <td width="60" class="side15" style="width: 60px;">&nbsp;</td>
            <td align="center" style="padding: 0 20px 30px 20px;">
              <a href="{item['url']}" target="_blank">
                <img src="{item['image']}" alt="" width="610" style="width: 100%; max-width: 610px; height: auto; display: block; border: 0; border-radius: 3px;">
              </a>
            </td>
            <td width="60" class="side15" style="width: 60px;">&nbsp;</td>
          </tr>
        </table>
        """

    # 2. Génération du Top 5 des analyses approfondies
    top_5_html = ""
    for item in data.get("top_5", []):
        top_5_html += f"""
        <!-- En-tête de section article -->
        <table width="730" border="0" cellspacing="0" cellpadding="0" align="center" class="wrapper" style="width: 730px; border-collapse: collapse;">
          <tr>
            <td width="60" class="side15" style="width: 60px;">&nbsp;</td>
            <td>
              <table width="100%" border="0" cellspacing="0" cellpadding="0">
                <tr><td bgcolor="#291f13" height="1" style="line-height: 0px; font-size: 0px;">&nbsp;</td></tr>
                <tr>
                  <td align="center" style="font-family: fabrikat_monomedium, ui-monospace, monospace; color: #e53316; font-size: 17px; line-height: 22px; padding: 15px 0px; text-transform: uppercase; font-weight: bold;">
                    {item['media']} &bull; {item['topic']}
                  </td>
                </tr>
                <tr><td bgcolor="#291f13" height="1" style="line-height: 0px; font-size: 0px;">&nbsp;</td></tr>
                <tr><td height="40" class="height30" style="height: 40px;">&nbsp;</td></tr>
              </table>
            </td>
            <td width="60" class="side15" style="width: 60px;">&nbsp;</td>
          </tr>
        </table>

        <!-- Titre de l'article -->
        <table width="730" border="0" cellspacing="0" cellpadding="0" align="center" class="wrapper" style="width: 730px; border-collapse: collapse;">
          <tr>
            <td width="60" class="side15" style="width: 60px;">&nbsp;</td>
            <td>
              <table width="100%" border="0" cellspacing="0" cellpadding="0">
                <tr>
                  <td style="font-family: times_nowsemilight, Georgia, serif; color: #554330; font-size: 32px; line-height: 40px; padding: 0px 30px;" align="center" class="aside15">
                    {item['title']}
                  </td>
                </tr>
                <tr><td height="30" style="height: 30px;">&nbsp;</td></tr>
              </table>
            </td>
            <td width="60" class="side15" style="width: 60px;">&nbsp;</td>
          </tr>
        </table>

        {image_block(item)}

        <!-- Résumé et Bouton -->
        <table width="100%" border="0" cellspacing="0" cellpadding="0" align="center" style="border-collapse: collapse;">
          <tr>
            <td width="60" class="side15" style="width: 60px;">&nbsp;</td>
            <td>
              <table width="100%" border="0" cellspacing="0" cellpadding="0">
                <tr>
                  <td style="font-family: baton_turboregular, Arial, sans-serif; color: #554330; font-size: 19px; line-height: 28px; padding: 0px 20px;" align="center">
                    {item['summary']}
                  </td>
                </tr>
                <tr><td height="30" style="height: 30px;">&nbsp;</td></tr>
                <tr>
                  <td align="center">
                    <table border="0" cellspacing="0" cellpadding="0" align="center">
                      <tr>
                        <td align="center" bgcolor="#e53316" style="border-radius: 3px;">
                          <a href="{item['url']}" target="_blank" style="font-family: fabrikat_monomedium, ui-monospace, monospace; font-size: 15px; color: #ffffff; text-decoration: none; padding: 14px 28px; display: inline-block; font-weight: bold; letter-spacing: 1.5px;">LIRE L'ARTICLE</a>
                        </td>
                      </tr>
                    </table>
                  </td>
                </tr>
                <tr><td height="60" style="height: 60px;" class="height30">&nbsp;</td></tr>
              </table>
            </td>
            <td width="60" class="side15" style="width: 60px;">&nbsp;</td>
          </tr>
        </table>
        """

    # 3. Génération des 15 Flash Info
    flashs_data = data.get("flashs", [])
    flash_items_html = ""
    for f in flashs_data:
        flash_items_html += f"""
        <tr>
          <td style="padding: 14px 0; border-bottom: 1px dashed #d1c4b2; font-family: baton_turboregular, Arial, sans-serif; font-size: 17px; line-height: 25px; color: #554330;">
            <strong style="font-family: fabrikat_monomedium, monospace; color: #e53316; font-size: 14px; text-transform: uppercase;">[{f['media']}]</strong> 
            {f['text']} 
            <a href="{f['url']}" target="_blank" style="color: #e53316; text-decoration: none; font-weight: bold; font-size: 13px; margin-left: 6px;">[+]</a>
          </td>
        </tr>
        """

    flashs_section_html = f"""
    <table width="730" border="0" cellspacing="0" cellpadding="0" align="center" class="wrapper" style="width: 730px; border-collapse: collapse;">
      <tr>
        <td width="60" class="side15" style="width: 60px;">&nbsp;</td>
        <td>
          <table width="100%" border="0" cellspacing="0" cellpadding="0">
            <tr><td bgcolor="#291f13" height="1" style="line-height: 0px; font-size: 0px;">&nbsp;</td></tr>
            <tr>
              <td align="center" style="font-family: fabrikat_monomedium, ui-monospace, monospace; color: #e53316; font-size: 17px; line-height: 22px; padding: 15px 0px; text-transform: uppercase; font-weight: bold;">
                FLASH INFO &bull; 15 BRÈVES ESSENTIELLES
              </td>
            </tr>
            <tr><td bgcolor="#291f13" height="1" style="line-height: 0px; font-size: 0px;">&nbsp;</td></tr>
            <tr><td height="20" style="height: 20px;">&nbsp;</td></tr>
            <tr>
              <td>
                <table width="100%" border="0" cellspacing="0" cellpadding="0">
                  {flash_items_html}
                </table>
              </td>
            </tr>
            <tr><td height="60" style="height: 60px;" class="height30">&nbsp;</td></tr>
          </table>
        </td>
        <td width="60" class="side15" style="width: 60px;">&nbsp;</td>
      </tr>
    </table>
    """ if flashs_data else ""

    # Squelette HTML Global
    html_content = f"""
    <!DOCTYPE html>
    <html xmlns="http://www.w3.org/1999/xhtml">
      <head>
        <meta http-equiv="Content-Type" content="text/html; charset=utf-8">
        <meta name="viewport" content="width=device-width, initial-scale=1.0">
        <title>The Daily Briefing &bull; {scope}</title>
        <link href="https://fonts.googleapis.com/css2?family=Mulish:wght@300;400;500;600;700;800;900&display=swap" rel="stylesheet">
        <style type="text/css">
          @font-face {{
            font-family: 'fabrikat_monomedium';
            src: url('https://images.opumo.com/fonts/ef/fabrikatmono-medium-webfont.woff2') format('woff2');
            font-weight: normal; font-style: normal;
          }}
          @font-face {{
            font-family: 'times_nowsemilight';
            src: url('https://images.opumo.com/fonts/ef/times_now_semilight-webfont.woff2') format('woff2');
            font-weight: normal; font-style: normal;
          }}
          @font-face {{
            font-family: 'baton_turboregular';
            src: url('https://images.opumo.com/fonts/ef/baton_turbo_regular-webfont.woff2') format('woff2');
            font-weight: normal; font-style: normal;
          }}
          body, table, td, p, a {{ -webkit-text-size-adjust: 100%; -ms-text-size-adjust: 100%; }}
          table {{ border-collapse: collapse !important; }}
          body {{ margin: 0 !important; padding: 0 !important; width: 100% !important; background: #fcf5eb; font-family: 'baton_turboregular', Arial, sans-serif; }}
          @media only screen and (max-width: 599px) {{
            .wrapper {{ width: 100% !important; max-width: 100% !important; }}
            .side15 {{ width: 15px !important; }}
            .aside15 {{ padding: 0 10px !important; }}
            .height30 {{ height: 20px !important; }}
            .metric-num {{ font-size: 18px !important; }}
            .metric-label {{ font-size: 10px !important; letter-spacing: 0.5px !important; }}
          }}
        </style>
      </head>
      <body style="padding: 0; margin: 0 auto; background: #fcf5eb;">
        <table width="100%" border="0" cellspacing="0" cellpadding="0" bgcolor="#fcf5eb" align="center" style="border-collapse: collapse;">
          <tr>
            <td align="center" valign="top">
              <table align="center" style="width: 730px; max-width: 730px;" class="wrapper" border="0" cellspacing="0" cellpadding="0" bgcolor="#fcf5eb">
                
                <!-- LOGO / TITRE PRINCIPAL -->
                <tr>
                  <td style="padding: 50px 0 25px 0;" align="center">
                    <h1 style="font-family: 'times_nowsemilight', Georgia, serif; font-size: 40px; color: #291f13; margin: 0; text-transform: uppercase; letter-spacing: 1px; font-weight: normal;">THE DAILY BRIEFING</h1>
                  </td>
                </tr>

                <!-- BARRE DE NAVIGATION / MÉTADONNÉES -->
                <tr>
                  <td>
                    <table width="730" border="0" cellspacing="0" cellpadding="0" align="center" class="wrapper" style="width: 730px;">
                      <tr>
                        <td width="61" class="side15" style="width: 61px;">&nbsp;</td>
                        <td>
                          <table width="100%" border="0" cellspacing="0" cellpadding="0">
                            <tr><td bgcolor="#291f13" height="1"></td></tr>
                            <tr>
                              <td align="center" style="font-family: fabrikat_monomedium, ui-monospace, monospace; color: #291f13; font-size: 17px; line-height: 22px; padding: 15px 20px; text-transform: uppercase;">
                                {header_title} &nbsp;|&nbsp; {subtitle_text}
                              </td>
                            </tr>
                            <tr><td bgcolor="#291f13" height="1"></td></tr>
                          </table>
                        </td>
                        <td width="61" class="side15" style="width: 61px;">&nbsp;</td>
                      </tr>
                    </table>
                  </td>
                </tr>

                <tr><td height="40" style="height: 40px;">&nbsp;</td></tr>

                <!-- PHOTO / ŒUVRE DU JOUR -->
                {photo_html}

                <!-- SECTION 3 CHIFFRES CLÉS -->
                {metrics_html}

                <!-- SECTION TOP 5 ANALYSES -->
                {top_5_html}

                <!-- SECTION 15 FLASH BULLETS -->
                {flashs_section_html}

                <!-- FOOTER -->
                <tr>
                  <td style="padding: 40px 60px; background-color: #fcf5eb; text-align: center; font-family: baton_turboregular, Arial, sans-serif; font-size: 13px; color: #786855; border-top: 1px solid #291f13;">
                    <p style="margin: 0 0 12px 0; color: #786855; line-height: 1.5;">
                      Cet e-mail est généré automatiquement, mais tu peux y répondre pour commenter l'actualité et/ou suggérer des améliorations !<br>
                      <strong style="display: inline-block; margin-top: 6px;">— Baptiste</strong>
                    </p>
                    <p style="margin: 0;">
                      <a href="https://media.tenor.com/pDPo5ET0h3wAAAAM/fucek.gif" target="_blank" style="color: #e53316; text-decoration: underline; font-weight: bold; display: inline-block; cursor: pointer;">Se désabonner</a>
                    </p>
                  </td>
                </tr>

              </table>
            </td>
          </tr>
        </table>
      </body>
    </html>
    """
    return html_content

def send_email(html_content, scope):
    """Envoie l'e-mail aux destinataires via SMTP SSL Gmail."""
    recipients = EMAIL_RECV_FRANCE if scope == "FRANCE" else EMAIL_RECV_INTERNATIONAL
    
    if not recipients:
        log_print(f"Erreur : Aucun destinataire trouvé pour l'édition {scope} dans le fichier .env.")
        return

    subject = f"The Daily Briefing • Édition {scope}"

    log_print(f"Envoi de l'e-mail ({scope}) à {len(recipients)} destinataire(s)...")

    try:
        smtp_host = os.getenv("SMTP_HOST", "smtp.gmail.com").strip() or "smtp.gmail.com"
        smtp_port = int(os.getenv("SMTP_PORT", "587").strip() or "587")
        smtp_use_ssl = os.getenv("SMTP_USE_SSL", "false").strip().lower() == "true"
        # STARTTLS est requis sur le port 587 pour que Gmail expose AUTH.
        smtp_use_tls = os.getenv("SMTP_USE_TLS", "true").strip().lower() == "true" or (smtp_port == 587 and not smtp_use_ssl)
        smtp_class = smtplib.SMTP_SSL if smtp_use_ssl else smtplib.SMTP
        with smtp_class(smtp_host, smtp_port, timeout=30) as server:
            if smtp_use_tls and not smtp_use_ssl:
                server.ehlo()
                server.starttls(context=ssl.create_default_context())
                server.ehlo()
            if not smtp_use_ssl and not smtp_use_tls:
                raise ValueError("SMTP non sécurisé : active STARTTLS (port 587) ou SSL (port 465).")
            server.login(EMAIL_SENDER, EMAIL_PASSWORD)
            
            for recipient in recipients:
                msg = MIMEMultipart("alternative")
                msg["Subject"] = subject
                msg["From"] = EMAIL_SENDER
                msg["To"] = recipient
                msg.attach(MIMEText(html_content, "html", "utf-8"))
                
                server.sendmail(EMAIL_SENDER, recipient, msg.as_string())
                log_print(f"   -> Envoyé à : {recipient}")
                
        log_print(f"E-mails Édition {scope} diffusés avec succès !")
    except Exception as e:
        log_print(f"Erreur lors de l'envoi SMTP ({scope}) : {e}")

def log_rss_audit_summary():
    """Teste rapidement les URL RSS et affiche le résumé d'audit au démarrage.

    Audit informatif : n'altère ni les matrices de sources ni la collecte normale.
    Les erreurs réseau ne bloquent jamais la newsletter.
    """
    try:
        import importlib.util
        from concurrent.futures import ThreadPoolExecutor, as_completed
        from pathlib import Path
        from collections import Counter

        audit_path = Path(__file__).resolve().with_name("audit_rss.py")
        if not audit_path.exists():
            log_print("Audit RSS : audit_rss.py absent ; résumé ignoré.")
            return
        spec = importlib.util.spec_from_file_location("daily_briefing_rss_audit", audit_path)
        if spec is None or spec.loader is None:
            log_print("Avertissement : impossible de charger le module d'audit RSS.")
            return
        audit = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(audit)
        sources = audit.load_sources(Path(__file__).resolve().parent)

        # Une requête par URL unique ; délais courts pour limiter l'impact sur le lancement.
        unique = {}
        for source in sources:
            unique.setdefault(source["url"], source)
        audit.TIMEOUT_SECONDS = 6
        audit.MAX_WORKERS = 8
        classifications_by_url = {}
        with ThreadPoolExecutor(max_workers=audit.MAX_WORKERS) as pool:
            future_map = {pool.submit(audit.audit_one, source): url
                          for url, source in unique.items()}
            for future in as_completed(future_map):
                url = future_map[future]
                try:
                    result = future.result()
                    classifications_by_url[url] = result.get("classification", "À INVESTIGUER")
                except Exception:
                    classifications_by_url[url] = "À INVESTIGUER"

        # Le résumé compte les entrées de la matrice, comme audit_rss.py,
        # même si une URL partagée n'a été testée qu'une seule fois.
        counts = Counter(classifications_by_url.get(row["url"], "À INVESTIGUER")
                         for row in sources)
        log_print("========== RÉSUMÉ AUDIT RSS ==========")
        log_print(f"CANDIDAT À REMPLACEMENT: {counts.get('CANDIDAT À REMPLACEMENT', 0)}")
        log_print(f"PROBABLEMENT VALIDE: {counts.get('PROBABLEMENT VALIDE', 0)}")
        log_print(f"À CORRIGER / FALLBACK: {counts.get('À CORRIGER / FALLBACK', 0)}")
        log_print(f"À INVESTIGUER: {counts.get('À INVESTIGUER', 0)}")
        log_print("À INVESTIGUER (blocage/limite possible): "
                  f"{counts.get('À INVESTIGUER (blocage/limite possible)', 0)}")
        log_print(f"Entrées auditées: {len(sources)} | URL uniques testées: {len(unique)}")
        log_print("Note : 403/429 et erreurs réseau peuvent être temporaires.")
    except Exception as exc:
        log_print(f"Avertissement : résumé d'audit RSS indisponible ({type(exc).__name__}: {exc}).")


def run_pipeline_for_scope(scope):
    """Exécute la chaîne complète pour un scope."""
    log_print(f"\n--------------------------------------------------")
    log_print(f"LANCEMENT DU PIPELINE : ÉDITION {scope}")
    log_print(f"--------------------------------------------------")
    
    pipeline_started = time.perf_counter()
    collect_started = time.perf_counter()
    raw_articles = collect_news(scope)
    # Afficher le résumé après les avertissements RSS émis pendant la collecte France.
    if scope == "FRANCE":
        log_rss_audit_summary()
    log_print(f"Durée collecte {scope} : {time.perf_counter() - collect_started:.1f} s")
    if raw_articles:
        llm_started = time.perf_counter()
        structured_data = generate_newsletter_json(str(raw_articles), scope)
        log_print(f"Durée structuration LLM {scope} : {time.perf_counter() - llm_started:.1f} s")

        # Récupération des images d'articles ; les images OG évitent une recherche externe.
        images_started = time.perf_counter()
        for item in structured_data.get("top_5", []):
            article_image_started = time.perf_counter()
            item["image"] = get_article_image(item["url"])
            if not item["image"]:
                item["image"] = search_fallback_image(f"{item['title']} {item['media']}")
            log_print(f"Durée image article ({item.get('media', 'média inconnu')}) : {time.perf_counter() - article_image_started:.1f} s")

        # Œuvre du jour ; en cas d'échec, utiliser la photo du jour Wikimedia.
        artwork_started = time.perf_counter()
        structured_data["photo"] = (
            get_artwork_image(structured_data.get("artwork"))
            or get_photo_of_the_day()
        )
        log_print(f"Durée recherche œuvre/photo {scope} : {time.perf_counter() - artwork_started:.1f} s")
        log_print(f"Durée totale images {scope} : {time.perf_counter() - images_started:.1f} s")

        final_html = build_html_email(structured_data, scope)
        email_started = time.perf_counter()
        send_email(final_html, scope)
        log_print(f"Durée envoi e-mail {scope} : {time.perf_counter() - email_started:.1f} s")
        log_print(f"Durée totale pipeline {scope} : {time.perf_counter() - pipeline_started:.1f} s")
    else:
        log_print(f"Aucun article collecté pour l'édition {scope}.")

if __name__ == "__main__":
    run_pipeline_for_scope("FRANCE")
    run_pipeline_for_scope("INTERNATIONAL")