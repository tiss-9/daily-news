"""Règles prudentes de correspondance entre presets thématiques et flux RSS.

Un preset de média/région peut inclure le média entier ; les presets de thème
ne retiennent que les liens dont le sujet ou l'URL indique ce thème. Les flux
très généraux des médias clairement spécialisés sont une exception explicite.
"""
from __future__ import annotations
import re
import unicodedata
from urllib.parse import parse_qs, unquote, urlparse


def normalize(value: str) -> str:
    text=unicodedata.normalize('NFKD',str(value or '')).encode('ascii','ignore').decode('ascii').casefold()
    return re.sub(r'[^a-z0-9]+',' ',text).strip()


def group_key(value: str) -> str:
    return normalize(value)

# Prefixes de mots : « art » est volontairement entier pour ne pas matcher « article ».
CULTURE=('culture',r'arts?\b', 'artist','livre','litterat','cinema','film','musique','theatre','spectacle','patrimoine culturel','photograph','exposition','musee','danse',r'mode\b','design','architecture')
MEDIA=('media','presse','audiovisuel','television','radio','journalism')
POLITICS=('politiqu','election','electoral','gouvernement','parlement','depute','senat','legislat','assemblee nationale','loi','institution','constitution','ministre','executif','elysee','mairie','collectivit')
ECONOMY=('econom','entrepris','industrie','business','finance','bourse','banque',r'marches?\b', 'argent','immobilier','emploi','travail','patrimoine','epargne','invest','budget','fiscal','croissance','consommation','pouvoir achat')
FINANCE=('finance','bourse','banque',r'marches?\b', 'argent','patrimoine','epargne','invest',r'actions?\b', 'obligation','assurance','monnaie')
BUSINESS=('business','entrepris','industrie','bourse',r'marches?\b', 'finance','startup','start up','levee','entrepreneur','management','dirigeant')
TECH=('technolog',r'tech\b', 'high tech','numerique','pixels','informatique','intelligence artificielle',r'ia\b', 'cyber','digital','internet','mobile','logiciel','startup','start up','donnees',r'data\b','informatique')
ENVIRONMENT=('environnement','ecolog','climat','planet','energie','transition','biodivers','pollution','durable','nature','carbone','rechauffement','renouvelable')
SCIENCE=('science','scientif',r'recherche\b', 'espace','astronom','physique','biologie','medecine','sante','medical','epidemi','universite')
HEALTH=('sante','medical','medecine','hospital','epidemi','maladie','soin','pharma')
WORLD=('international','etranger','geopoliti',r'monde\b', 'afrique','asie','amerique','moyen orient','union europe','europe','ukraine','russie','chine','conflit')
EUROPE=('europe','europeen','union europe','bruxelles')
SOCIETY=('societ','social','justice','education','faits divers','travail','emploi','droit','discrimin','logement','famille','immigration','violence')
SPORT=('sport','football','rugby','mercato','basket','tennis','olympi','cyclisme','top 14')
INVESTIGATION=('enquet','investig','decodeur','revelation','exclusif')
AGRICULTURE=('agricultur','agricol','agronom','agroaliment','agroalimentaire','agroecolog','elevage','agroecologie','peche','viticol','alimentaire')

RULES={
 'culture et medias':CULTURE+MEDIA, 'culture':CULTURE, 'medias':MEDIA,
 'politique et institutions':POLITICS, 'medias politiques':POLITICS, 'politique':POLITICS,
 'politiques publiques':POLITICS+('public','service public','demarch'),
 'economie et finance':ECONOMY, 'economie':ECONOMY, 'finance':FINANCE,
 'business et marches':BUSINESS, 'entreprises et industrie':('entrepris','industrie','business','management','startup','start up','entrepreneur','usine'),
 'industrie':('industrie','usine','manufactur','production','energie'),
 'technologie et ia':TECH, 'technologie':TECH,
 'environnement et energie':ENVIRONMENT, 'ecologie':ENVIRONMENT,
 'sante et sciences':SCIENCE, 'sante':HEALTH, 'sciences':SCIENCE,
 'international et europe':WORLD, 'international':WORLD, 'europe':EUROPE,
 'societe et justice':SOCIETY, 'sport':SPORT,
 'enquetes et investigations':INVESTIGATION, 'enquetes':INVESTIGATION,
 'opinions':('opinion','tribune','editorial','idees'),
 'agriculture':AGRICULTURE,
}

# Médias spécialisés dont le flux d'actualité général reste pertinent pour le thème.
SPECIALISTS={
 'economie et finance':('les echos','la tribune','challenges','bfm business','xerfi','alternatives economiques','boursorama','bourse direct','zonebourse','investir','le revenu','moneyvox','capital','la finance pour tous'),
 'economie':('les echos','la tribune','challenges','bfm business','xerfi','alternatives economiques'),
 'finance':('boursorama','bourse direct','zonebourse','investir','le revenu','moneyvox','la finance pour tous'),
 'business et marches':('les echos','la tribune','challenges','bfm business','boursorama','bourse direct','zonebourse','investir'),
 'entreprises et industrie':('la tribune','challenges','usine nouvelle','usine digitale','maddyness','xerfi'),
 'industrie':('usine nouvelle',),
 'technologie et ia':('usine digitale','maddyness','numerama','frandroid','01net','clubic','next','les numeriques','journal du geek','presse citron','frenchweb','siecle digital'),
 'technologie':('usine digitale','maddyness','numerama','frandroid','01net','clubic','next','les numeriques','journal du geek','presse citron','frenchweb','siecle digital'),
 'environnement et energie':('reporterre','vert','bon pote','actu environnement','reseau action climat','france nature environnement','greenpeace france','wwf france'),
 'ecologie':('reporterre','vert','bon pote','actu environnement','reseau action climat','france nature environnement','greenpeace france','wwf france'),
 'sante et sciences':('sciences et avenir','science vie','futura','pour la science','sante publique france','cnrs'),
 'sciences':('sciences et avenir','science vie','futura','pour la science','cnrs'),
 'sante':('sante publique france',),
 'international et europe':('france 24','rfi','tv5monde info','courrier international','le monde diplo','revue conflits','euronews france','le grand continent'),
 'international':('france 24','rfi','tv5monde info','courrier international','le monde diplo','revue conflits','euronews france','le grand continent'),
 'sport':('l equipe','rmc sport','eurosport france','foot mercato','so foot','rugbyrama'),
 'enquetes et investigations':('mediapart','disclose','forbidden stories','splann'),
 'enquetes':('mediapart','disclose','forbidden stories','splann'),
 'agriculture':('la france agricole','terre net','reussir','agriculture et environnement'),
}
GENERIC=re.compile(r'^(?:actualites?|a la une|une|en continu|l essentiel|general|fil info|flux rss|publications|articles|rss|news)$')


def is_thematic(name: str) -> bool:
    return group_key(name) in RULES


def link_matches_theme(group_name: str, media: str, topic: str, url: str) -> bool:
    """Ne pas utiliser le nom d'un généraliste comme preuve du thème d'un lien."""
    key=group_key(group_name)
    if key not in RULES: return False
    parsed=urlparse(url or '')
    query=parse_qs(parsed.query).get('q',[''])[0]
    query=re.sub(r'\bsite\s*:\s*\S+', ' ', unquote(query), flags=re.I)
    topic_without_search=re.sub(r'^\s*recherche\s*:\s*','',str(topic or ''),flags=re.I)
    text=normalize(' '.join((topic_without_search,unquote(parsed.path),query)))
    for word in RULES[key]:
        # Boundary at the start, optional explicit end for ambiguous short words.
        if re.search(r'\b'+word, text):return True
    plain_topic=normalize(topic_without_search)
    specialized={normalize(name) for name in SPECIALISTS.get(key,())}
    return normalize(media) in specialized and bool(GENERIC.fullmatch(plain_topic))
