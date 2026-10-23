
# =========================================================================
# MATRICE DES SOURCES : ÉDITION FRANCE (VERSION ENRICHIE ET MASSIVE)
# =========================================================================

MATRICE_FRANCE = [
    # --- LES ÉCHOS (Référence Économie, Finance & Tech) ---
    {"media": "Les Échos", "topic": "Économie & Marchés", "url": "https://services.lesechos.fr/rss/les-echos-economie.xml"},
    {"media": "Les Échos", "topic": "Tech, AI & Data", "url": "https://services.lesechos.fr/rss/les-echos-tech-medias.xml"},
    {"media": "Les Échos", "topic": "Mondes", "url": "https://services.lesechos.fr/rss/les-echos-monde.xml"},
    {"media": "Les Échos", "topic": "Finance & Bourse", "url": "https://services.lesechos.fr/rss/les-echos-finance-marches.xml"},
    {"media": "Les Échos", "topic": "Entreprises", "url": "https://services.lesechos.fr/rss/les-echos-entreprises.xml"},
    {"media": "Les Échos", "topic": "Politique & Régulation", "url": "https://services.lesechos.fr/rss/les-echos-politique.xml"},
    {"media": "Les Échos", "topic": "Elections", "url": "https://services.lesechos.fr/rss/elections.xml"},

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
    # URL La Tribune remplacée par une candidate à tester localement.
    {"media": "La Tribune", "topic": "Économie & Macro", "url": "https://www.latribune.fr/rss/homepage"},
    {"media": "La Tribune", "topic": "Bourse & Finance", "url": "https://www.latribune.fr/rss/rubriques/bourse.xml"},
    {"media": "Challenges", "topic": "Business & Entreprises", "url": "https://www.challenges.fr/rss.xml"},
    # URL économie remplacée par une candidate à tester localement.
    {"media": "Challenges", "topic": "Économie & Macro", "url": "https://www.challenges.fr/category/rss/economie"},
    {"media": "L'Express", "topic": "Économie & Macro", "url": "https://www.lexpress.fr/rss/economie.xml"},
    # URL originale conservée : aucune remplaçante suffisamment confirmée.
    {"media": "Capital", "topic": "Finance & Entreprises", "url": "https://www.capital.fr/rss"},
    {"media": "Le Point", "topic": "Économie & Politique", "url": "https://www.lepoint.fr/economie/rss.xml"},

    # --- BOURSE, FINANCE & INVESTISSEMENT ---
    # Candidate BFM à tester ; le flux est orienté entreprises/économie.
    {"media": "BFM Business", "topic": "Bourse & Marchés", "url": "https://www.bfmtv.com/rss/economie/entreprises/"},
    # URL conservée : aucune URL RSS de remplacement confirmée.
    {"media": "Boursorama", "topic": "Marchés & Bourse", "url": "https://www.boursorama.com/rss/actualites/"},
    # URL conservée : l'erreur observée concerne le certificat SSL Python,
    # elle ne prouve pas que le flux est indisponible. Ne pas désactiver TLS.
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
    # Remplacement des anciens endpoints Reutersagency par des recherches
    # Google News limitées au domaine Reuters. Ce ne sont pas des flux officiels
    # Reuters ; leur contenu et leur disponibilité restent à vérifier.
    {"media": "Reuters", "topic": "Markets & Business", "url": "https://news.google.com/rss/search?q=when:24h+site:reuters.com/business&ceid=US:en&hl=en-US&gl=US"},
    {"media": "Reuters", "topic": "World & Geopolitics", "url": "https://news.google.com/rss/search?q=when:24h+site:reuters.com/world&ceid=US:en&hl=en-US&gl=US"},
    {"media": "Reuters", "topic": "Tech & AI", "url": "https://news.google.com/rss/search?q=when:24h+site:reuters.com/technology&ceid=US:en&hl=en-US&gl=US"},

    # --- THE ECONOMIST ---
    {"media": "The Economist", "topic": "Business & Finance", "url": "https://www.economist.com/business-finance/rss.xml"},
    {"media": "The Economist", "topic": "Economics", "url": "https://www.economist.com/finance-and-economics/rss.xml"},
    {"media": "The Economist", "topic": "Leaders & Politics", "url": "https://www.economist.com/leaders/rss.xml"},

    # --- WSJ & CNBC ---
    {"media": "WSJ", "topic": "Global Markets & Economy", "url": "https://feeds.a.dj.com/rss/WSJcomUSBusiness.xml"},
    # Flux CNBC dédiés, en remplacement des anciennes URLs qui renvoyaient 0 article.
    {"media": "CNBC", "topic": "Finance & Business", "url": "https://www.cnbc.com/id/10000664/device/rss/rss.html"},
    {"media": "CNBC", "topic": "Tech & Innovation", "url": "https://www.cnbc.com/id/19854910/device/rss/rss.html"},

    # --- PRESSE & REVUES ANGLO-SAXONNES ---
    {"media": "BBC News", "topic": "World Geopolitics", "url": "http://feeds.bbci.co.uk/news/world/rss.xml"},
    {"media": "BBC News", "topic": "Business & Economy", "url": "http://feeds.bbci.co.uk/news/business/rss.xml"},
    {"media": "The Guardian", "topic": "Global Economy & Business", "url": "https://www.theguardian.com/business/rss"},
    {"media": "The Guardian", "topic": "Tech", "url": "https://www.theguardian.com/technology/rss"},
    {"media": "The Guardian", "topic": "World Politics", "url": "https://www.theguardian.com/world/rss"},
    # URL business remplacée par une candidate à tester localement.
    {"media": "The Independent", "topic": "Business", "url": "https://www.independent.co.uk/news/business/rss"},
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
    # FeedBurner proposé en remplacement de l'ancien endpoint HBR en 404.
    {"media": "Harvard Business Review", "topic": "Strategy & Leadership", "url": "https://feeds.feedburner.com/harvardbusiness"}
]
