# The Daily Briefing — Liquid Glass UI

Nouvelle interface web locale inspirée de la maquette : sidebar fixe, quatre KPI, panneau de filtres, cartes média et édition des liens RSS dans un style Liquid Glass. Le frontend est servi localement par FastAPI, et les opérations utilisent `source_store.py` et SQLite (aucune donnée de démonstration dans l'interface).

## Installer sans perdre tes données

1. **Fais une copie de sécurité de ton `sources.db` actuel.**
2. Décompresse ce dossier dans un emplacement dédié, ou copie les fichiers de code/assets dans le dossier de ton projet actuel.
3. Si tu installes dans ton projet existant, conserve ton `sources.db` actuel : **ne le remplace pas par la copie incluse dans l'archive** si tu as des modifications récentes.
4. Double-clique `lancer_dashboard.bat` sous Windows.
5. L'interface s'ouvre sur `http://127.0.0.1:8765`.

La première exécution crée un environnement `.venv` et installe FastAPI/Uvicorn. Une connexion Internet est nécessaire pour cette installation initiale. L'image de fond est locale (`web/assets/milky-way.jpg`) et ne dépend pas d'une URL externe.

## Fonctionnalités présentes

- Quatre indicateurs calculés depuis SQLite : médias, liens, liens vérifiés et liens à vérifier.
- Filtres indépendants du tableau : type, statut global et recherche média/URL (combinaison ET).
- Statut global du média dérivé des statuts de ses liens.
- Ajout global d'un lien avec détection du média depuis le domaine ; ajout direct dans une carte média ouverte.
- Modification URL/rubrique, case de vérification par lien et suppressions avec confirmation.
- Téléchargement de la base et restauration validée avec snapshot automatique avant remplacement.
- `daily_briefing_script.py` reste séparé de l'interface et utilise `source_store.py` pour lire les sources.

## Données et sécurité

Le serveur écoute uniquement sur `127.0.0.1` et est destiné à un usage local. La base active par défaut est `sources.db` dans le dossier de `server.py`; la variable `DAILY_BRIEFING_DB` peut définir un chemin différent. N'expose pas ce serveur sur Internet.

## Intégration de la nouvelle interface

Cette version reprend la structure HTML et la feuille de style Liquid Glass du projet d’interface fourni, intégrées au frontend local existant. Le backend FastAPI, `server.py`, `source_store.py`, la base SQLite et `web/app.js` ont été conservés.

- L’interface utilise `web/index.html` et `web/styles.css`.
- L’image d’arrière-plan est servie depuis `web/assets/earth-horizon.jpg`.
- Le fichier `.env`, le dépôt `.git` et l’environnement virtuel `.venv` ne sont pas inclus dans cette archive.
- Fais une copie de `sources.db` avant de remplacer des fichiers dans ton installation actuelle.

## Phase 2 — automatisation, diagnostics RSS et templates

- Le contrôle RSS est disponible depuis la page Sources et Automatisation. Il vérifie HTTP et la structure XML RSS/Atom, conserve le dernier résultat par lien et distingue les erreurs HTTP, réseau, délai dépassé et flux invalide. Les URL ne sont jamais supprimées ou réécrites automatiquement.
- Un contrôle global est lancé en arrière-plan au démarrage du serveur et après restauration de sauvegarde.
- La page Automatisation permet d’enregistrer une heure quotidienne et d’activer le lancement du script local `daily_briefing_script.py`. Le serveur doit rester lancé ; l’exécution n’est pas un service système indépendant. Le script est lancé uniquement si le fichier existe et si l’option est activée.
- La page Templates e-mail propose trois modèles HTML éditables et persistés en SQLite. Balises prises en charge dans les modèles : `{{ briefing_title }}`, `{{ briefing_date }}`, `{{ briefing_content }}`. L’aperçu utilise un contenu d’exemple ; l’intégration du template choisi dans le pipeline d’envoi réel reste une étape à raccorder au script d’e-mail.

Avant d’activer l’envoi planifié, lancer manuellement `daily_briefing_script.py` et vérifier la configuration SMTP/API dans l’environnement local. Le contrôle RSS peut prendre plusieurs secondes selon le nombre de flux et les délais réseau.


## Paramètres d’environnement et e-mail de test

La page **Paramètres → Environnement & clés API** permet de configurer les clés IA, le compte SMTP, les paramètres réseau et l’adresse de réception des tests. Les secrets déjà configurés ne sont jamais renvoyés au navigateur ; un champ secret vide conserve la valeur existante. Le fichier `.env` reste local et ne doit pas être partagé.

Dans **Templates e-mail**, sélectionne un modèle puis utilise **Envoyer le mail test**. Le test utilise du contenu Lorem ipsum et des images distantes de démonstration (`placehold.co`). Il envoie uniquement à `TEST_EMAIL_TO`, jamais aux listes de destinataires de la newsletter.

Variables proposées : `LLM_PROVIDER`, `GEMINI_API_KEY`, `GEMINI_MODEL`, `ANTHROPIC_API_KEY`, `EMAIL_SENDER`, `EMAIL_PASSWORD`, `SMTP_HOST`, `SMTP_PORT`, `SMTP_USE_SSL`, `SMTP_USE_TLS`, `TEST_EMAIL_TO`, `REQUEST_TIMEOUT`, `MAX_ARTICLES`, `SUMMARY_MAX_TOKENS`. Les destinataires de newsletter restent volontairement hors de cette page.

Les variables SMTP sont maintenant utilisées aussi par le script principal. Pour Gmail, un mot de passe d’application est généralement requis. Le service doit pouvoir joindre le serveur SMTP et les images de démonstration seront chargées par le client mail depuis Internet.
