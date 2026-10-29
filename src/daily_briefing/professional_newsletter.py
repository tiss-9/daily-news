import html
"""Pipeline éditorial des campagnes, adapté du script historique fourni."""
import os, re, json, time, smtplib, ssl, unicodedata, requests, feedparser, anthropic
from pathlib import Path
from datetime import datetime, timedelta, timezone
from html import escape
from urllib.parse import urljoin, urlparse
from bs4 import BeautifulSoup
from ddgs import DDGS
from dotenv import load_dotenv
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from email.mime.image import MIMEImage
from . import storage
ROOT = storage.PROJECT_ROOT
load_dotenv(ROOT / '.env', override=True)
ANTHROPIC_API_KEY = os.getenv('ANTHROPIC_API_KEY')
GEMINI_API_KEY = os.getenv('GEMINI_API_KEY')
GEMINI_MODEL = os.getenv('GEMINI_MODEL', 'gemini-flash-latest')
LLM_PROVIDER = os.getenv('LLM_PROVIDER','gemini').lower().strip()

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
}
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
TITLE_STOPWORDS = {
    "le", "la", "les", "un", "une", "des", "du", "de", "et", "the", "of", "and",
    "der", "die", "das", "el", "los", "las", "del", "dans", "sur", "aux", "au",
}

def scrape_web_fallback(url):
    """Fallback de scraping HTML direct si le flux RSS est indisponible."""
    try:
        response = requests.get(url, headers=HEADERS, timeout=10)
        if response.status_code == 200:
            soup = BeautifulSoup(response.text, 'html.parser')
            articles = []
            for item in soup.find_all(['article', 'div'], limit=5):
                title_tag = item.find(['h2', 'h3', 'a'])
                if title_tag and title_tag.text.strip():
                    link_tag = item.find('a')
                    link = link_tag['href'] if link_tag and link_tag.has_attr('href') else url
                    if not link.startswith('http'):
                        link = url.rstrip('/') + '/' + link.lstrip('/')
                    articles.append({"title": title_tag.text.strip(), "link": link, "summary": ""})
            return articles
    except Exception as e:
        print(f"Attention : Erreur Scraping Fallback pour {url}: {e}")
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
        print(f"Attention : pas d'image pour {url}: {e}")
    return None

def search_fallback_image(query):
    """Fallback : recherche d'image par titre si l'article n'a pas d'og:image."""
    try:
        results = DDGS().images(query, max_results=5)
        for r in results:
            img_url = r.get("image")
            if not img_url or not img_url.lower().startswith("https"):
                continue
            try:
                head = requests.head(img_url, headers=HEADERS, timeout=5, allow_redirects=True)
                if head.status_code == 200 and head.headers.get("Content-Type", "").startswith("image"):
                    return img_url
            except Exception:
                continue
    except Exception as e:
        print(f"Attention : recherche d'image échouée pour '{query}': {e}")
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
                print(f"Attention : photo du jour indisponible ({lang}) : {e}")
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
                print(f"Attention : recherche d'œuvre échouée pour '{query}' ({opts}): {e}")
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

    print(f"Attention : aucune image pertinente trouvée pour '{title}' ({artist}).")
    return None

def call_gemini(prompt, progress_callback=None, cancel_event=None):
    """Appelle l'API Gemini (palier gratuit) et renvoie le texte brut, avec quelques tentatives si quota/erreur temporaire."""
    from google import genai
    from google.genai import types

    # Empêche les tentatives cachées du SDK : les trois essais ci-dessous sont
    # visibles dans le suivi, avec une limite de temps par requête.
    client = genai.Client(api_key=GEMINI_API_KEY, http_options=types.HttpOptions(
        timeout=300000, retry_options=types.HttpRetryOptions(attempts=1)))
    def report(message):
        if progress_callback: progress_callback(message, 39)
    last_error = None
    for attempt in range(1, 4):
        report(f"Gemini : tentative {attempt}/3 en cours")
        try:
            response = client.models.generate_content(
                model=GEMINI_MODEL,
                contents=prompt,
                config=types.GenerateContentConfig(
                    response_mime_type="application/json",
                    max_output_tokens=16384,
                ),
            )
        except Exception as e:
            last_error = e
            print(f"Attention : appel Gemini échoué (tentative {attempt}/3) : {e}")
            if attempt == 3:
                report(f"Gemini : échec de la tentative {attempt}/3 ({type(e).__name__})")
                raise
            delay = 20 * attempt
            report(f"Gemini : échec de la tentative {attempt}/3 ({type(e).__name__}) · nouvel essai dans {delay} s")
            if cancel_event is not None:
                if cancel_event.wait(delay):
                    report("Gemini : arrêt demandé pendant l’attente")
                    raise RuntimeError('Envoi annulé')
            else:
                time.sleep(delay)
            continue
        report(f"Gemini : tentative {attempt}/3 réussie")
        return response.text or ""
    raise last_error

def generate_newsletter_json(news_data, scope, progress_callback=None, cancel_event=None, editorial_emphasis=False):
    """Envoie la collecte brute au LLM (Gemini ou Claude) pour extraire un JSON structuré avec un ton purement journalistique."""
    print(f"Traitement et structuration JSON par {LLM_PROVIDER} (Édition {scope})...")

    scope_instructions = (
        "Focus exclusif sur la FRANCE (Économie, Politique, Business, Tech et impact sur les entreprises et ménages français)."
        if scope == "FRANCE"
        else "Focus exclusif sur l'INTERNATIONAL (Marchés mondiaux, Géopolitique globale, Tech & AI mondiale, Macroéconomie internationale)."
    )
    emphasis_instruction = (
        '5. MISE EN VALEUR : dans chaque résumé et brève, encadre un ou deux faits clés avec **double astérisque** pour les mettre en gras. Ne mets pas tout le texte en gras, n’utilise pas de HTML et conserve un JSON valide.'
        if editorial_emphasis else ''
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
{emphasis_instruction}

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
        full_text = call_gemini(prompt, progress_callback=progress_callback, cancel_event=cancel_event)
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

def build_html_email(data, scope, campaign_name="THE DAILY BRIEFING", campaign_subtitle=""):
    """Génère l'e-mail complet avec une typographie agrandie, lisible et un footer interactif."""
    
    header_title = "ÉDITION FRANCE" if scope == "FRANCE" else "ÉDITION INTERNATIONALE"
    subtitle_text = campaign_subtitle.strip() or ("ÉDITION FRANCE | BUSINESS, POLITIQUE & MACRO" if scope == "FRANCE" else "ÉDITION INTERNATIONALE | MARKETS, GEOPOLITICS & TECH")
    campaign_name = html.escape(campaign_name)
    subtitle_text = html.escape(subtitle_text)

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
                    <h1 style="font-family: 'times_nowsemilight', Georgia, serif; font-size: 40px; color: #291f13; margin: 0; text-transform: uppercase; letter-spacing: 1px; font-weight: normal;">{campaign_name}</h1>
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
                                {subtitle_text}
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

def _collect_selected(chosen_links):
    articles=[]
    for link in chosen_links:
        url=link.get('url','')
        try:
            feed=feedparser.parse(url)
            entries=feed.entries[:5]
            for entry in entries:
                title=entry.get('title','').strip()
                article_url=entry.get('link','').strip()
                if not title or not article_url.startswith(('https://','http://')):continue
                summary=BeautifulSoup(entry.get('summary',entry.get('description','')),'html.parser').get_text(' ',strip=True)
                articles.append({'media':link.get('_media') or link.get('media') or urlparse(url).netloc,'topic':link.get('topic') or 'Actualité','title':title,'link':article_url,'summary':summary[:500]})
        except Exception as exc:
            print('Flux inaccessible:',url,str(exc))
    if len(articles)<20:
        raise ValueError(f'Pas assez d’articles pour 5 analyses et 15 brèves : {len(articles)} articles collectés (minimum 20).')
    return articles

def _history_path(campaign_id):
    return storage.campaign_artwork_path(campaign_id)

def _read_history(path):
    if not path.exists():return []
    data=json.loads(path.read_text(encoding='utf-8'))
    return data if isinstance(data,list) else []

def _save_history(path,history):
    tmp=path.with_suffix('.tmp')
    tmp.write_text(json.dumps(history,ensure_ascii=False,indent=2),encoding='utf-8')
    tmp.replace(path)

def send_professional_campaign(campaign,chosen_links,progress_callback=None,cancel_event=None,template=None):
    def report(stage, pct):
        if progress_callback: progress_callback(stage,pct)
    # Les paramètres sont rechargés pour chaque envoi.
    global ANTHROPIC_API_KEY,GEMINI_API_KEY,GEMINI_MODEL,LLM_PROVIDER
    load_dotenv(ROOT/'.env',override=True)
    ANTHROPIC_API_KEY=os.getenv('ANTHROPIC_API_KEY')
    GEMINI_API_KEY=os.getenv('GEMINI_API_KEY')
    GEMINI_MODEL=os.getenv('GEMINI_MODEL','gemini-flash-latest')
    LLM_PROVIDER=os.getenv('LLM_PROVIDER','gemini').lower().strip()
    if LLM_PROVIDER=='gemini' and not GEMINI_API_KEY:raise ValueError('GEMINI_API_KEY manquante.')
    if LLM_PROVIDER=='anthropic' and not ANTHROPIC_API_KEY:raise ValueError('ANTHROPIC_API_KEY manquante.')
    if LLM_PROVIDER not in ('gemini','anthropic'):raise ValueError('LLM_PROVIDER invalide.')
    recipients=[r.strip() for r in (campaign.get('recipients') or '').split(',') if r.strip()]
    if not recipients:raise ValueError('Aucun destinataire configuré.')
    sender=os.getenv('EMAIL_SENDER','').strip(); password=os.getenv('EMAIL_PASSWORD','').strip()
    if not sender or not password:raise ValueError('EMAIL_SENDER ou EMAIL_PASSWORD manquant.')
    report("Collecte des articles RSS", 15)
    articles=_collect_selected(chosen_links)
    report("Génération éditoriale Gemini", 38)
    history_path=_history_path(campaign['id']); history=_read_history(history_path)
    excluded=[f"{h.get('title','')} — {h.get('artist','')}" for h in history]
    scope='INTERNATIONAL' if str(campaign.get('edition','')).upper().startswith('INTER') else 'FRANCE'
    # La liste d'exclusion est passée au modèle, puis vérifiée côté serveur.
    payload=json.dumps(articles,ensure_ascii=False)
    for attempt in range(3):
        report("Vérification de la génération Gemini", 39)
        excluded_text=json.dumps(excluded,ensure_ascii=False)
        data=generate_newsletter_json(payload+'\nŒUVRES STRICTEMENT INTERDITES (déjà utilisées par cette campagne): '+excluded_text,scope,progress_callback=progress_callback,cancel_event=cancel_event,editorial_emphasis=bool(template and template.get('id')=='classic-design'))
        if len(data.get('metrics',[]))!=3 or len(data.get('top_5',[]))!=5 or len(data.get('flashs',[]))!=15:
            raise ValueError('Gemini doit fournir exactement 3 chiffres, 5 analyses et 15 brèves.')
        artwork=data.get('artwork') or {}
        title=artwork.get('title',''); artist=artwork.get('artist','')
        if not title or not artist:raise ValueError('Œuvre du jour incomplète dans le JSON Gemini.')
        key=(_norm(title),_norm(artist))
        if key not in {(_norm(h.get('title')),_norm(h.get('artist'))) for h in history}:break
        excluded.append(f'{title} — {artist}')
    else:raise ValueError('Gemini propose uniquement des œuvres déjà utilisées; aucun e-mail envoyé.')
    allowed={a['link'] for a in articles}
    for item in data['top_5']+data['flashs']:
        if item.get('url') not in allowed:raise ValueError('Gemini a proposé un lien absent des sources RSS collectées.')
    report("Recherche des images des cinq analyses", 60)
    for item in data['top_5']:
        report("Recherche des images des cinq analyses", 60)
        item['image']=get_article_image(item['url']) or search_fallback_image(f"{item['title']} {item['media']}")
    report("Sélection de l’œuvre du jour", 74)
    data['photo']=get_artwork_image(artwork) or get_photo_of_the_day()
    if not data['photo']:raise ValueError('Impossible de trouver une image pour l’œuvre ou la photo du jour.')
    inline_images=[]
    if template and template.get('id')=='classic-design':
        from . import classic_design
        body=classic_design.render(template.get('html',''),data,campaign,mode='email')
        for cid,filename in classic_design.INLINE_ASSETS.values():
            if f'cid:{cid}' in body:
                path=classic_design.ASSET_DIR/filename
                if not path.is_file():raise ValueError(f'Image du modèle Classic Design introuvable : {filename}')
                inline_images.append((cid,filename,path.read_bytes()))
    else:
        body=build_html_email(data,scope,campaign.get("name","THE DAILY BRIEFING"),campaign.get("subtitle",""))
    report("Envoi SMTP sécurisé", 90)
    host=os.getenv('SMTP_HOST','smtp.gmail.com').strip() or 'smtp.gmail.com'
    port=int(os.getenv('SMTP_PORT','587') or '587')
    use_ssl=os.getenv('SMTP_USE_SSL','false').lower()=='true'
    use_tls=os.getenv('SMTP_USE_TLS','true').lower()=='true' or (port==587 and not use_ssl)
    if use_ssl and use_tls:raise ValueError('SSL et STARTTLS activés simultanément.')
    if not use_ssl and not use_tls:raise ValueError('SMTP non chiffré refusé.')
    cls=smtplib.SMTP_SSL if use_ssl else smtplib.SMTP
    sent=0
    with cls(host,port,timeout=30) as server:
        if use_tls and not use_ssl:
            server.ehlo();server.starttls(context=ssl.create_default_context());server.ehlo()
        server.login(sender,password)
        for recipient in recipients:
            report("Vérification avant transmission SMTP", 95)
            if inline_images:
                msg=MIMEMultipart('related')
                alternative=MIMEMultipart('alternative')
                alternative.attach(MIMEText(body,'html','utf-8'))
                msg.attach(alternative)
                for cid,filename,image_bytes in inline_images:
                    picture=MIMEImage(image_bytes,_subtype='jpeg')
                    picture.add_header('Content-ID',f'<{cid}>')
                    picture.add_header('Content-Disposition','inline',filename=filename)
                    msg.attach(picture)
            else:
                msg=MIMEMultipart('alternative')
                msg.attach(MIMEText(body,'html','utf-8'))
            msg['Subject']=f"The Daily Briefing • {campaign['name']}";msg['From']=sender;msg['To']=recipient
            server.sendmail(sender,[recipient],msg.as_string());sent+=1
    # Ne pas marquer une œuvre comme utilisée avant au moins un envoi réussi.
    if sent:
        history.append({'title':title,'artist':artist,'year':artwork.get('year',''),'sent_at':datetime.now(timezone.utc).isoformat()})
        _save_history(history_path,history)
    return {'recipients':sent,'articles':len(articles),'message':f'Newsletter complète envoyée : {sent} destinataire(s), 5 analyses, 15 brèves, 1 œuvre du jour.'}
