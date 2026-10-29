# The Daily Briefing — version réorganisée

Cette archive est une copie complète du projet fourni : elle comprend les fichiers de l’application, sa base et ses campagnes, les historiques, le fichier `.env` et l’historique Git. Elle correspond à l’état de l’archive transmise ; des modifications réalisées après sa création n’y figurent pas. L’environnement Python `.venv` et les caches ne sont pas inclus : ils seront recréés localement.

## Installation Windows

1. Arrête le serveur actuel et conserve ton ancien dossier comme sauvegarde. Les campagnes activées conservent leur programmation : ne lance pas les deux installations en même temps.
2. Décompresse le ZIP dans un **nouveau dossier**, par exemple `C:\Users\bapti\daily-briefing-reorganise`. Le dossier décompressé doit directement contenir `lancer_dashboard.bat`, `src`, `data` et `web`. Ne décompresse pas par-dessus ton installation actuelle : cette archive contient une base et une configuration personnelles.
3. Dans PowerShell :

   ```powershell
   cd "C:\Users\bapti\daily-briefing-reorganise"
   .\lancer_dashboard.bat
   ```

   Le premier lancement crée `.venv` puis installe les dépendances : Python et une connexion Internet sont nécessaires. Le lanceur utilise Python 3.13 ou 3.12 s’ils sont installés, sinon la version par défaut du lanceur `py`.
4. Ouvre `http://127.0.0.1:8765`, puis fais `Ctrl + F5`. Si le navigateur s’ouvre avant le démarrage du serveur, recharge la page quelques secondes plus tard.

La base contient déjà les sources et les groupes installés dans le ZIP transmis : il n’est pas nécessaire de relancer l’import France.

### Si tu as changé tes données depuis l’archive

Arrête d’abord l’ancienne application. Pour reprendre **ses données les plus récentes** avant le premier lancement de la nouvelle version, copie sa base, ses paramètres, son journal et ses historiques dans le nouveau dossier. Adapte les deux chemins si nécessaire :

```powershell
$ancien = "C:\Users\bapti\daily-briefing\daily-briefing"
$nouveau = "C:\Users\bapti\daily-briefing-reorganise"
Copy-Item (Join-Path $ancien "sources.db") (Join-Path $nouveau "data\sources.db") -Force
if (Test-Path (Join-Path $ancien ".env")) {
    Copy-Item (Join-Path $ancien ".env") (Join-Path $nouveau ".env") -Force
}
if (Test-Path (Join-Path $ancien "email_activity.log")) {
    Copy-Item (Join-Path $ancien "email_activity.log") (Join-Path $nouveau "data\logs\email_activity.log") -Force
}
$historiques = Join-Path $ancien "artwork_history"
if (Test-Path $historiques) {
    Get-ChildItem -LiteralPath $historiques -Filter "campaign_*.json" -File | ForEach-Object {
        if ($_.BaseName -match '^campaign_(\d+)$') {
            $destination = Join-Path $nouveau "data\campaigns\campaign_$($Matches[1])"
            New-Item -ItemType Directory -Path $destination -Force | Out-Null
            Copy-Item $_.FullName (Join-Path $destination "artwork_history.json") -Force
        }
    }
}
```

Cette copie remplace uniquement les fichiers correspondants de la **nouvelle** installation. Les fichiers de l’ancien dossier restent en place. Les métadonnées des campagnes sont recalculées au démarrage depuis la base copiée. En cas de doute, conserve une copie des deux dossiers avant de remplacer quoi que ce soit.

## Utiliser Classic Design

- Dans **Templates e-mail**, `Classic Design` est sélectionné à l’ouverture et son aperçu utilise des données de démonstration. Les autres modèles restent dans la liste.
- Pour une campagne existante : **Automatisation → Configurer → Template e-mail → Classic Design → Enregistrer**. La campagne conserve son modèle actuel tant que tu n’enregistres pas ce changement.
- Pour une nouvelle campagne, Classic Design est proposé par défaut ; tu peux en choisir un autre.
- L’aperçu intègre une image principale, trois chiffres, cinq analyses et quinze brèves. L’envoi utilise les données produites pour la campagne et le HTML enregistré. Les balises du modèle sont contrôlées avant enregistrement.
- `APERCU_CLASSIC_DESIGN.html` permet aussi de voir le rendu de démonstration hors de l’application.

## Organisation

- `src/daily_briefing/` : code du serveur, stockage, automatisation, rendu de newsletter et outils d’import. Les ressources par défaut se trouvent dans `src/daily_briefing/resources/`.
- `web/` : interface du tableau de bord, styles et images.
- `data/sources.db` : base active des médias, liens, groupes, campagnes et modèles. C’est la référence pour les paramètres de campagne.
- `data/campaigns/campaign_<id>/` : `metadata.json` est un instantané lisible des paramètres ; `artwork_history.json` contient l’historique d’œuvres de cette campagne. Les identifiants sont stables même si une campagne change de nom. Le dossier d’une campagne supprimée est conservé et ses métadonnées sont marquées supprimées.
- `data/logs/` : journal des activités. `data/backups/` : anciennes sauvegardes SQLite. `data/reference/` : base française de référence facultative. `data/legacy/` : copie des anciennes données du ZIP, conservée comme archive locale.
- `.env` : configuration privée utilisée par l’application.
- Les petits modules Python à la racine préservent les anciens imports et les commandes existantes. `app.py` lance l’ancienne interface Streamlit si tu en as besoin. Le lanceur normal utilise le serveur de `src/`.
- `docs/archives/` : ancienne documentation fournie, conservée pour référence ; elle ne décrit pas les nouveaux chemins.

Les anciens fichiers de données sont également migrés par copie au premier démarrage lorsqu’une installation ancienne est utilisée sans base active dans `data/`. Une base `data/sources.db` déjà présente n’est jamais remplacée par cette migration. Les variables d’environnement `DAILY_BRIEFING_DATA_DIR` et `DAILY_BRIEFING_DB` permettent, si nécessaire, de choisir d’autres chemins.

## Sauvegardes et confidentialité

La sauvegarde téléchargée dans **Paramètres** concerne SQLite uniquement. Pour retrouver toute l’installation, sauvegarde également `.env`, `data/logs/` et `data/campaigns/` lorsque le serveur est arrêté. La restauration SQLite ne remplace pas les historiques d’œuvres ni le journal.

Cette archive contient tes données privées et ta configuration : garde-la privée. Le `.gitignore` a été complété pour les données locales, mais certains fichiers de données étaient déjà suivis dans les anciens commits Git fournis. Ignorer ces fichiers ne les retire pas de l’historique : examine cet historique avant toute publication d’un dépôt.

## Outils et vérifications

L’import reste disponible avec `python import_france_catalog.py --dry-run`, puis `python import_france_catalog.py` si nécessaire ; il sauvegarde la base avant modification. `python update_preset_groups.py --dry-run` simule l’ajustement des presets. Les deux outils utilisent la base active par défaut.

Pour exécuter les tests inclus, depuis le dossier du projet :

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
node tests\test_template_ui.js  # facultatif : nécessite Node.js
```

Les tests utilisent des données temporaires. Les tests d’interface JavaScript utilisent un DOM simulé ; les tests ne lancent ni diagnostic réseau ni envoi réel.
