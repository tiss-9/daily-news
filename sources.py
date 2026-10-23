# =========================================================================
# MATRICE DES SOURCES : ÉDITION FRANCE (VERSION ENRICHIE ET MASSIVE)
# =========================================================================

MATRICE_FRANCE = [
    # --- LES ÉCHOS (Référence Économie, Finance & Tech) ---
    {"media": "Les Échos", "topic": "Économie & Marchés", "url": "https://www.lesechos.fr/rss/rss_economie.xml"},
    {"media": "Les Échos", "topic": "Tech, AI & Data", "url": "https://www.lesechos.fr/rss/rss_tech.xml"},
    {"media": "Les Échos", "topic": "Finance & Bourse", "url": "https://www.lesechos.fr/rss/rss_finance.xml"},
    {"media": "Les Échos", "topic": "Industrie & Services", "url": "https://www.lesechos.fr/rss/rss_industrie.xml"},
    {"media": "Les Échos", "topic": "Politique & Régulation", "url": "https://www.lesechos.fr/rss/rss_politique.xml"},

    # --- LE FIGARO (Business, Politique & Géopolitique) ---
    {"media": "Le Figaro", "topic": "Économie & Entreprises", "url": "https://www.lefigaro.fr/rss/figaro_economie.xml"},
    {"media": "Le Figaro", "topic": "Politique & Institutions", "url": "https://www.lefigaro.fr/rss/figaro_politique.xml"},
    {"media": "Le Figaro", "topic": "International & Géopolitique", "url": "https://www.lefigaro.fr/rss/figaro_international.xml"},

    # --- LE MONDE (Macro, Tech & Société) ---
    {"media": "Le Monde", "topic": "Économie & Marchés", "url": "https://www.lemonde.fr/economie/rss_full.xml"},
    {"media": "Le Monde", "topic": "Tech, AI & Data", "url": "https://www.lemonde.fr/pixels/rss_full.xml"},
    {"media": "Le Monde", "topic": "Géopolitique & Politique", "url": "https://www.lemonde.fr/international/rss_full.xml"},

    # --- L'OPINION (Business & Décideurs) ---
    {"media": "L'Opinion", "topic": "Politique & Institutions", "url": "https://www.lopinion.fr/politique/rss.xml"},
    {"media": "L'Opinion", "topic": "Économie & Marchés", "url": "https://www.lopinion.fr/economie/rss.xml"},
    {"media": "L'Opinion", "topic": "International & Géopolitique", "url": "https://www.lopinion.fr/international/rss.xml"},

    # --- PRESSE ÉCONOMIQUE, BUSINESS & MAGAZINE ---
    {"media": "La Tribune", "topic": "Économie & Macro", "url": "https://www.latribune.fr/feed/full.xml"},
    {"media": "La Tribune", "topic": "Bourse & Finance", "url": "https://www.latribune.fr/rss/rubriques/bourse.xml"},
    {"media": "Challenges", "topic": "Business & Entreprises", "url": "https://www.challenges.fr/rss.xml"},
    {"media": "Challenges", "topic": "Économie & Macro", "url": "https://www.challenges.fr/economie/rss.xml"},
    {"media": "L'Express", "topic": "Économie & Macro", "url": "https://www.lexpress.fr/rss/economie.xml"},
    {"media": "Capital", "topic": "Finance & Entreprises", "url": "https://www.capital.fr/rss"},
    {"media": "Le Point", "topic": "Économie & Politique", "url": "https://www.lepoint.fr/economie/rss.xml"},

    # --- BOURSE, FINANCE & INVESTISSEMENT ---
    {"media": "BFM Business", "topic": "Bourse & Marchés", "url": "https://www.bfmtv.com/rss/bfm-business/"},
    {"media": "Boursorama", "topic": "Marchés & Bourse", "url": "https://www.boursorama.com/rss/actualites/"},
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
    {"media": "Contrepoints", "topic": "Économie & Libéralisme", "url": "https://www.contrepoints.org/tag/economie/feed"},
    {"media": "La Lettre Libérale", "topic": "Politique & Économie", "url": "https://lalettreliberale.fr/"},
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

    # --- REUTERS ---
    {"media": "Reuters", "topic": "Markets & Business", "url": "https://www.reutersagency.com/feed/?best-topics=business-finance&post_type=best"},
    {"media": "Reuters", "topic": "World & Geopolitics", "url": "https://www.reutersagency.com/feed/?best-topics=world-news&post_type=best"},
    {"media": "Reuters", "topic": "Tech & AI", "url": "https://www.reutersagency.com/feed/?best-topics=tech&post_type=best"},

    # --- THE ECONOMIST ---
    {"media": "The Economist", "topic": "Business & Finance", "url": "https://www.economist.com/business-finance/rss.xml"},
    {"media": "The Economist", "topic": "Economics", "url": "https://www.economist.com/finance-and-economics/rss.xml"},
    {"media": "The Economist", "topic": "Leaders & Politics", "url": "https://www.economist.com/leaders/rss.xml"},

    # --- WSJ & CNBC ---
    {"media": "WSJ", "topic": "Global Markets & Economy", "url": "https://feeds.a.dj.com/rss/WSJcomUSBusiness.xml"},
    {"media": "CNBC", "topic": "Finance & Business", "url": "https://search.cnbc.com/rs/search/combinedrenderer.view?query=finance&partnerId=2000&target=news"},
    {"media": "CNBC", "topic": "Tech & Innovation", "url": "https://search.cnbc.com/rs/search/combinedrenderer.view?query=technology&partnerId=2000&target=news"},

    # --- PRESSE & REVUES ANGLO-SAXONNES ---
    {"media": "BBC News", "topic": "World Geopolitics", "url": "http://feeds.bbci.co.uk/news/world/rss.xml"},
    {"media": "BBC News", "topic": "Business & Economy", "url": "http://feeds.bbci.co.uk/news/business/rss.xml"},
    {"media": "The Guardian", "topic": "Global Economy & Business", "url": "https://www.theguardian.com/business/rss"},
    {"media": "The Guardian", "topic": "Tech", "url": "https://www.theguardian.com/technology/rss"},
    {"media": "The Guardian", "topic": "World Politics", "url": "https://www.theguardian.com/world/rss"},
    {"media": "The Independent", "topic": "Business", "url": "https://www.independent.co.uk/business/rss"},
    {"media": "The Independent", "topic": "World News & Politics", "url": "https://www.independent.co.uk/news/world/rss"},

    # --- INSTITUTIONS, RÉGULATION & MACRO MONDIALE ---
    {"media": "Politico Europe", "topic": "EU Politics & Policy", "url": "https://www.politico.eu/feed/"},
    {"media": "Politico", "topic": "Tech Policy & Regulation", "url": "https://www.politico.com/rss/technology.xml"},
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
    {"media": "Harvard Business Review", "topic": "Strategy & Leadership", "url": "https://hbr.org/rss/topic/strategy"}
]