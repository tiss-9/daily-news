# =========================================================================
# MATRICE DES SOURCES : ÉDITION FRANCE (VERSION ENRICHIE ET MASSIVE)
# =========================================================================
# Les flux Google Actualités ci-dessous servent de solution de syndication
# lorsque le flux direct est cassé ou bloque le collecteur. Ils ne sont pas
# des flux officiels du média ; ils filtrent les résultats par domaine.

MATRICE_FRANCE = [
    # --- LES ÉCHOS (les 7 flux directs renvoient HTTP 403 dans l'audit local) ---
    {"media": "Les Échos", "topic": "Économie & Marchés", "url": "https://news.google.com/rss/search?q=site%3Alesechos.fr+economie+OR+marches&hl=fr&gl=FR&ceid=FR%3Afr"},
    {"media": "Les Échos", "topic": "Tech, AI & Data", "url": "https://news.google.com/rss/search?q=site%3Alesechos.fr+tech+OR+IA+OR+numerique&hl=fr&gl=FR&ceid=FR%3Afr"},
    {"media": "Les Échos", "topic": "Mondes", "url": "https://news.google.com/rss/search?q=site%3Alesechos.fr+monde+OR+international&hl=fr&gl=FR&ceid=FR%3Afr"},
    {"media": "Les Échos", "topic": "Finance & Bourse", "url": "https://news.google.com/rss/search?q=site%3Alesechos.fr+finance+OR+bourse+OR+marches&hl=fr&gl=FR&ceid=FR%3Afr"},
    {"media": "Les Échos", "topic": "Entreprises", "url": "https://news.google.com/rss/search?q=site%3Alesechos.fr+entreprises&hl=fr&gl=FR&ceid=FR%3Afr"},
    {"media": "Les Échos", "topic": "Politique & Régulation", "url": "https://news.google.com/rss/search?q=site%3Alesechos.fr+politique+OR+regulation&hl=fr&gl=FR&ceid=FR%3Afr"},
    {"media": "Les Échos", "topic": "Elections", "url": "https://news.google.com/rss/search?q=site%3Alesechos.fr+elections&hl=fr&gl=FR&ceid=FR%3Afr"},

    # --- LE FIGARO (Business, Politique & Géopolitique) ---
    {"media": "Le Figaro", "topic": "Économie & Entreprises", "url": "https://www.lefigaro.fr/rss/figaro_economie.xml"},
    {"media": "Le Figaro", "topic": "Politique & Institutions", "url": "https://www.lefigaro.fr/rss/figaro_politique.xml"},
    {"media": "Le Figaro", "topic": "International & Géopolitique", "url": "https://www.lefigaro.fr/rss/figaro_international.xml"},

    # --- LE MONDE (Macro, Tech & Société) ---
    {"media": "Le Monde", "topic": "Économie & Marchés", "url": "https://www.lemonde.fr/economie/rss_full.xml"},
    {"media": "Le Monde", "topic": "Tech, AI & Data", "url": "https://www.lemonde.fr/pixels/rss_full.xml"},
    {"media": "Le Monde", "topic": "Géopolitique & Politique", "url": "https://www.lemonde.fr/international/rss_full.xml"},

    # --- L'OPINION (Business & Décideurs) ---
    {"media": "L'Opinion", "topic": "Politique & Institutions", "url": "https://www.lopinion.fr/theme/politique.rss"},
    {"media": "L'Opinion", "topic": "Économie & Marchés", "url": "https://www.lopinion.fr/theme/economie.rss"},
    {"media": "L'Opinion", "topic": "International & Géopolitique", "url": "https://www.lopinion.fr/international.rss"},

    # --- PRESSE ÉCONOMIQUE, BUSINESS & MAGAZINE ---
    {"media": "La Tribune", "topic": "Économie & Macro", "url": "https://www.latribune.fr/rss/homepage"},
    # L'ancien flux Bourse renvoie 404 : flux Google News filtré sur La Tribune.
    {"media": "La Tribune", "topic": "Bourse & Finance", "url": "https://news.google.com/rss/search?q=site%3Alatribune.fr+bourse+OR+finance+OR+marches&hl=fr&gl=FR&ceid=FR%3Afr"},
    {"media": "Challenges", "topic": "Business & Entreprises", "url": "https://www.challenges.fr/rss.xml"},
    {"media": "Challenges", "topic": "Économie & Macro", "url": "https://www.challenges.fr/category/rss/economie"},
    {"media": "L'Express", "topic": "Économie & Macro", "url": "https://www.lexpress.fr/rss/economie.xml"},
    # Flux Capital corrigé : endpoint Prismamedia documenté pour entreprises/marchés.
    {"media": "Capital", "topic": "Finance & Entreprises", "url": "https://feed.prismamediadigital.com/v1/cap/rss?sources=capital,polemik,xerfi,capital-avec-agence-france-presse,capital-avec-aof,capital-avec-reuters,capital-avec-optimaretraite&categories=entreprises-marches"},
    # Le flux direct renvoie 403 dans l'audit local : solution Google News.
    {"media": "Le Point", "topic": "Économie & Politique", "url": "https://news.google.com/rss/search?q=site%3Alepoint.fr%2Feconomie+economie+OR+politique&hl=fr&gl=FR&ceid=FR%3Afr"},

    # --- BOURSE, FINANCE & INVESTISSEMENT ---
    {"media": "BFM Business", "topic": "Bourse & Marchés", "url": "https://www.bfmtv.com/rss/economie/entreprises/"},
    # L'ancien flux Boursorama renvoie 404 : résultats de la rubrique Bourse via Google News.
    {"media": "Boursorama", "topic": "Marchés & Bourse", "url": "https://news.google.com/rss/search?q=site%3Aboursorama.com%2Fbourse%2Factualites+marches+OR+bourse&hl=fr&gl=FR&ceid=FR%3Afr"},
    # URL conservée : l'erreur est un problème de certificat local Python.
    # Ne pas désactiver la vérification TLS pour corriger ce problème.
    {"media": "Bourse Direct", "topic": "Analyse Financière", "url": "https://www.boursedirect.fr/fr/actualites/rss"},

    # --- INDUSTRIE, TECH & INNOVATION ---
    {"media": "Usine Nouvelle", "topic": "Industrie & Énergie", "url": "https://www.usinenouvelle.com/rss"},
    {"media": "Usine Digitale", "topic": "Tech & AI", "url": "https://www.usine-digitale.fr/rss"},
    {"media": "Maddyness", "topic": "Startups & Venture Capital", "url": "https://www.maddyness.com/feed/"},
    {"media": "Journal du Net", "topic": "Tech & Web Business", "url": "https://www.journaldunet.com/rss/"},
    {"media": "BFM Crypto/Tech", "topic": "Tech & Crypto", "url": "https://www.bfmtv.com/rss/crypto/"},

    # --- ANALYSES, REVUES STRATÉGIQUES & IDÉES ---
    {"media": "Courrier International", "topic": "Géopolitique & Regard Mondial", "url": "https://www.courrierinternational.com/feed/all/rss.xml"},
    {"media": "Le Monde Diplo", "topic": "Géopolitique & Stratégie", "url": "https://www.monde-diplomatique.fr/rss/"},
    # L'ancien /tag/economie/feed redirige vers une page HTML : flux de recherche filtré.
    {"media": "Contrepoints", "topic": "Économie & Libéralisme", "url": "https://news.google.com/rss/search?q=site%3Acontrepoints.org+economie+OR+entreprise+OR+finance&hl=fr&gl=FR&ceid=FR%3Afr"},
    # Pas de flux RSS natif confirmé : flux de recherche comme solution de repli.
    {"media": "La Lettre Libérale", "topic": "Politique & Économie", "url": "https://news.google.com/rss/search?q=site%3Alalettreliberale.fr&hl=fr&gl=FR&ceid=FR%3Afr"},
    {"media": "Commentaire", "topic": "Idées & Géopolitique", "url": "https://www.commentaire.fr/", "fallback_web": "https://www.commentaire.fr/"},
    {"media": "Revue Conflits", "topic": "Géopolitique & Défense", "url": "https://www.revueconflits.com/feed/"}
]


# =========================================================================
# MATRICE DES SOURCES : ÉDITION INTERNATIONALE
# =========================================================================
MATRICE_INTERNATIONAL = [
    # --- FINANCIAL TIMES ---
    {"media": "Financial Times", "topic": "Markets & Finance", "url": "https://www.ft.com/markets?format=rss"},
    {"media": "Financial Times", "topic": "Global Economy", "url": "https://www.ft.com/global-economy?format=rss"},
    {"media": "Financial Times", "topic": "Tech & AI", "url": "https://www.ft.com/technology?format=rss"},
    {"media": "Financial Times", "topic": "Geopolitics", "url": "https://www.ft.com/world/uk?format=rss"},

    # --- BLOOMBERG ---
    {"media": "Bloomberg", "topic": "Markets & Finance", "url": "https://feeds.bloomberg.com/markets/news.rss"},
    {"media": "Bloomberg", "topic": "Economics", "url": "https://feeds.bloomberg.com/economics/news.rss"},
    {"media": "Bloomberg", "topic": "Technology", "url": "https://feeds.bloomberg.com/technology/news.rss"},

    # --- REUTERS (Google News : Reuters a arrêté ses anciens flux RSS publics) ---
    {"media": "Reuters", "topic": "Markets & Business", "url": "https://news.google.com/rss/search?q=when%3A24h+site%3Areuters.com%2Fbusiness&ceid=US%3Aen&hl=en-US&gl=US"},
    {"media": "Reuters", "topic": "World & Geopolitics", "url": "https://news.google.com/rss/search?q=when%3A24h+site%3Areuters.com%2Fworld&ceid=US%3Aen&hl=en-US&gl=US"},
    {"media": "Reuters", "topic": "Tech & AI", "url": "https://news.google.com/rss/search?q=when%3A24h+site%3Areuters.com%2Ftechnology&ceid=US%3Aen&hl=en-US&gl=US"},

    # --- THE ECONOMIST ---
    # Business & Finance direct feed renvoie 403 : solution Google News filtrée.
    {"media": "The Economist", "topic": "Business & Finance", "url": "https://news.google.com/rss/search?q=site%3Aeconomist.com%2Fbusiness-finance&ceid=US%3Aen&hl=en-US&gl=US"},
    {"media": "The Economist", "topic": "Economics", "url": "https://www.economist.com/finance-and-economics/rss.xml"},
    {"media": "The Economist", "topic": "Leaders & Politics", "url": "https://www.economist.com/leaders/rss.xml"},

    # --- WSJ & CNBC ---
    {"media": "WSJ", "topic": "Global Markets & Economy", "url": "https://feeds.a.dj.com/rss/WSJcomUSBusiness.xml"},
    {"media": "CNBC", "topic": "Finance & Business", "url": "https://www.cnbc.com/id/10000664/device/rss/rss.html"},
    {"media": "CNBC", "topic": "Tech & Innovation", "url": "https://www.cnbc.com/id/19854910/device/rss/rss.html"},

    # --- PRESSE & REVUES ANGLO-SAXONNES ---
    {"media": "BBC News", "topic": "World Geopolitics", "url": "http://feeds.bbci.co.uk/news/world/rss.xml"},
    {"media": "BBC News", "topic": "Business & Economy", "url": "http://feeds.bbci.co.uk/news/business/rss.xml"},
    {"media": "The Guardian", "topic": "Global Economy & Business", "url": "https://www.theguardian.com/business/rss"},
    {"media": "The Guardian", "topic": "Tech", "url": "https://www.theguardian.com/technology/rss"},
    {"media": "The Guardian", "topic": "World Politics", "url": "https://www.theguardian.com/world/rss"},
    # Les URL Independent répondent avec un XML invalide depuis le collecteur : repli Google News.
    {"media": "The Independent", "topic": "Business", "url": "https://news.google.com/rss/search?q=site%3Aindependent.co.uk%2Fnews%2Fbusiness&ceid=GB%3Aen&hl=en-GB&gl=GB"},
    {"media": "The Independent", "topic": "World News & Politics", "url": "https://news.google.com/rss/search?q=site%3Aindependent.co.uk%2Fnews%2Fworld&ceid=GB%3Aen&hl=en-GB&gl=GB"},

    # --- INSTITUTIONS, RÉGULATION & MACRO MONDIALE ---
    {"media": "Politico Europe", "topic": "EU Politics & Policy", "url": "https://www.politico.eu/feed/"},
    # Le flux Politico US renvoie 403 : solution de syndication Google News.
    {"media": "Politico", "topic": "Tech Policy & Regulation", "url": "https://news.google.com/rss/search?q=site%3Apolitico.com%2Ftechnology+technology+OR+regulation&ceid=US%3Aen&hl=en-US&gl=US"},
    {"media": "Foreign Affairs", "topic": "Geopolitics & Strategy", "url": "https://www.foreignaffairs.com/rss.xml"},
    {"media": "Foreign Policy", "topic": "World Affairs & Defense", "url": "https://foreignpolicy.com/feed/"},
    {"media": "MarketWatch", "topic": "Top Stories & Markets", "url": "http://feeds.marketwatch.com/marketwatch/topstories/"},
    {"media": "Quartz", "topic": "Global Economy & Business", "url": "https://qz.com/rss"},
    {"media": "Nikkei Asia", "topic": "Asian Economy & Tech", "url": "https://asia.nikkei.com/rss/feed/nar"},
    {"media": "Euractiv", "topic": "EU Politics & Regulation", "url": "https://www.euractiv.fr/feed/"},
    {"media": "Euronews", "topic": "Business & European Affairs", "url": "https://fr.euronews.com/rss?format=xml"},

    # --- TECH, AI & MANAGEMENT ---
    {"media": "MIT Tech Review", "topic": "Tech, AI & Data", "url": "https://www.technologyreview.com/feed/"},
    {"media": "TechCrunch", "topic": "Venture Capital & AI", "url": "https://techcrunch.com/feed/"},
    {"media": "Wired", "topic": "Tech Policy & AI", "url": "https://www.wired.com/feed/rss"},
    {"media": "VentureBeat", "topic": "AI & Enterprise Tech", "url": "https://venturebeat.com/feed/"},
    {"media": "Ars Technica", "topic": "Tech & Data Policy", "url": "https://feeds.arstechnica.com/arstechnica/index"},
    {"media": "Harvard Business Review", "topic": "Strategy & Leadership", "url": "https://feeds.feedburner.com/harvardbusiness"}
]
