> ARCHIVE : ces anciennes instructions sont obsolètes. Utilise le README à la racine.

# The Daily Briefing — Patch France, groupes et suivi

Ce patch est prévu pour l'archive de ton projet fournie avec cette demande. Il regroupe le précédent super patch et les nouvelles modifications d’interface : panneaux repliables, filtres intégrés à Médias et liens, groupes de campagne mémorisés, presets ciblés par lien, bouton de réinitialisation et nouveau template « Classic Design ». Il ne contient ni `sources.db`, ni `.env`, ni clés, ni historiques personnels.

## 1. Installation Windows

1. Attends la fin des envois et contrôles en cours, puis arrête le serveur et ferme la fenêtre lancée par `lancer_dashboard.bat`.
2. Fais une copie de sécurité de ton dossier projet ou, au minimum, de `sources.db`, `email_activity.log` et du dossier `artwork_history` s'ils existent. Le journal et les historiques d'œuvres ne sont pas inclus dans la sauvegarde SQLite.
3. Décompresse **le contenu** du ZIP dans :

   `C:\Users\bapti\daily-briefing\daily-briefing`

   Accepte le remplacement des fichiers du même nom. Garde la structure du dossier `web`. Le ZIP ne remplace pas ton `sources.db` ni ton `.env`.
4. Si tu as déjà importé le catalogue France et que les groupes sont présents dans Sources, passe directement à l’étape 5. Sinon, ouvre PowerShell et exécute ces commandes :

   ```powershell
   cd "C:\Users\bapti\daily-briefing\daily-briefing"
   .\.venv\Scripts\python.exe import_france_catalog.py --dry-run
   .\.venv\Scripts\python.exe import_france_catalog.py
   ```

   La première commande affiche les volumes du catalogue, sans modifier la base. La deuxième l'importe et crée d'abord une sauvegarde SQLite `sources_before_france_catalog_...db`. Si tu n'as pas de `.venv`, utilise le Python qui lance déjà ton serveur : `python import_france_catalog.py --dry-run`, puis `python import_france_catalog.py`.
5. Si tu as lancé l’import, vérifie que sa sortie indique `"sqlite_integrity": "ok"`. Si l'import échoue, garde son message d'erreur avant de continuer. Puis démarre :

   ```powershell
   .\lancer_dashboard.bat
   ```

6. Au premier démarrage sur une base existante, l’application crée une sauvegarde `sources_before_preset_links_...db`, puis adapte les presets thématiques aux liens. Les campagnes et groupes personnalisés sont conservés. Ouvre `http://127.0.0.1:8765` et fais **Ctrl + F5**. Lance ensuite « Vérifier tous les flux » si tu veux tester leur disponibilité.

L'import a été testé deux fois sur une copie de la base fournie : il préserve les campagnes et les liens existants et ne rajoute pas une seconde fois les mêmes liens. Sur cette copie, le résultat est de 151 médias français, 424 liens français et 45 groupes prédéfinis, dont « Agriculture ». Le total dépend de la base sur laquelle tu importes.

## 2. Sources et groupes

- Les panneaux « Groupes de sources » et « Diagnostic RSS » possèdent chacun un bouton « Réduire / Afficher ». Leur état est mémorisé dans ton navigateur. Un contrôle RSS en cours continue quand le panneau est réduit et sa progression reste visible dans son en-tête.
- Les filtres se trouvent dans la section « Médias et liens ».
- Les 400 flux candidats comprennent des flux directs recensés et des recherches Google Actualités ciblées. Les recherches Google sont étiquetées « non officielle » dans l'interface. L'accessibilité de chaque URL n'a pas été contrôlée individuellement avant livraison ; les nouveaux liens commencent « À vérifier ».
- Dans Sources, utilise les filtres Automatisation, Statut, Groupe et la recherche multiple avec des expressions séparées par `;`.
- Clique sur « Nouveau groupe ». Coche un média entier ou développe-le pour ne cocher que certains de ses liens. La recherche et les boutons de sélection portent sur les médias affichés. Un groupe personnalisé conserve la liste de liens sélectionnés ; un lien ajouté plus tard à un média n'y entre pas automatiquement. Les presets thématiques sont mappés sur des liens précis ; ceux qui regroupent des médias ou des régions peuvent inclure tous les liens de ces médias.
- Tu peux modifier ou supprimer un groupe personnalisé et dupliquer un preset pour l'adapter. En filtrant par groupe, la liste affiche uniquement les liens de ce groupe. Le classement thématique se base sur les rubriques, URL et quelques médias spécialisés : vérifie les cas ambigus et personnalise-les au besoin.
- Dans une campagne, coche un ou plusieurs groupes puis ajuste les liens à la main. Les cases des groupes, les ajustements et les liens sont conservés à l’enregistrement. Les modifications ultérieures d’un groupe ne changent pas automatiquement la campagne. Les deux boutons « Réinitialiser tout », placés à droite des titres des groupes et des sources, effacent toutes les cases dans le formulaire ; la modification ne devient définitive qu’après « Enregistrer la campagne ».

### Campagnes créées avant ce correctif

L’ancienne version enregistrait les liens mais pas les noms des groupes cochés : il est impossible de retrouver les cases initiales avec certitude. Les liens des anciennes campagnes restent donc inchangés. Pour repartir avec les presets affinés : ouvre « Configurer », clique sur « Réinitialiser tout », coche à nouveau les groupes voulus, ajuste les liens si nécessaire, puis enregistre. Sans réinitialisation, les anciens liens restent sélectionnés en plus des nouveaux.

La base de départ fournie contient un seul lien explicitement agricole, celui du Sénat. Le nouveau preset « Agriculture » ne prétend pas fournir un catalogue exhaustif.

## 3. Diagnostic RSS et coche manuelle

Cliquer sur « Vérifiée » fixe manuellement le statut du lien, qu'on le coche ou qu'on le décoche. Ce choix est conservé après un scan manuel ou automatique et après un redémarrage. Le dernier résultat du scan reste visible séparément.

Pour laisser de nouveau le diagnostic décider du statut, clique sur « Revenir au diagnostic » sur le lien. Le dernier résultat connu est alors appliqué ; s'il n'y a pas de diagnostic, le lien revient à « À vérifier ».

## 4. Campagnes et journaux

- Les tentatives Gemini sont visibles dans le suivi et le journal : tentative en cours, échec et prochain essai, ou réponse reçue. Trois essais au maximum, avec une attente de 20 puis 40 secondes ; la requête est limitée à 120 secondes par tentative. Le bouton Stop interrompt l'attente entre deux essais.
- Les erreurs d'envoi attribuées à une campagne sont comptées sur sa carte et dans le tableau de bord. Le compteur se base sur les événements présents dans `email_activity.log` ; il ne peut pas compter des événements absents ou sans identifiant de campagne.
- Le journal est ajouté à `email_activity.log` sans suppression automatique par l'application. Dans « Configurer », clique sur « Afficher les logs précédents » pour consulter les anciennes entrées. Pense à sauvegarder ce fichier pour conserver l'historique si tu changes ou restaures ton installation.

## 5. Nouveau template « Classic Design »

Le modèle apparaît automatiquement dans **Templates e-mail** et dans la liste de sélection d’une campagne. Dans « Configurer », choisis **Classic Design** puis enregistre. L’aperçu de la page Templates montre des données d’exemple ; `APERCU_CLASSIC_DESIGN.html`, inclus dans le ZIP, peut aussi être ouvert directement dans un navigateur ; il est autonome et ne contacte aucun serveur pour ses images de démonstration.

Le modèle reprend le style du fichier fourni : bandeau sombre, image du jour, trois chiffres, cinq analyses avec leur image quand elle est disponible, puis quinze brèves. Les trois illustrations décoratives sont intégrées au message. Les images d’actualité et de l’œuvre restent des liens externes, comme dans le pipeline existant ; certains clients e-mail peuvent les bloquer jusqu’à autorisation de l’affichage.

Le contenu est injecté par des balises explicites : `{{ briefing_title }}`, `{{ briefing_subtitle }}`, `{{ briefing_date }}`, `{{ hero_image_block }}`, `{{ metric_1_number }}` et `{{ metric_1_label }}` (1 à 3), `{{ article_1_title }}`, `{{ article_1_summary }}`, `{{ article_1_media }}`, `{{ article_1_topic }}`, `{{ article_1_url }}` et `{{ article_1_image_block }}` (1 à 5), ainsi que `{{ brief_1_media }}`, `{{ brief_1_text }}`, `{{ brief_1_url }}` (1 à 15). Les balises `{{ design_icon_1 }}` à `{{ design_icon_3 }}` servent aux illustrations décoratives. Tu peux changer la mise en page et les couleurs ; conserve les balises de contenu requises. L’application refuse d’enregistrer un modèle auquel elles manquent.

Le modèle enregistré dans la base est utilisé par la campagne. Le classique historique garde son rendu existant. Le moteur ignore encore la sélection des autres anciens modèles ; ce correctif ne modifie pas leur comportement.

## 6. Travaux gardés pour plus tard

- L'arrêt forcé et immédiat d'un appel RSS, Gemini ou SMTP déjà en cours n'est pas encore implémenté. Stop est coopératif, sauf pendant l'attente entre les tentatives Gemini où il réagit rapidement. Un e-mail déjà transmis ne peut pas être rappelé.
- L'application reste locale : le serveur doit fonctionner à l'heure programmée.
- Le déploiement en ligne, la relance automatique complète d'une vague d'envoi et les notifications externes d'échec restent à concevoir. Aucun renvoi complet automatique n'a été ajouté.

## 7. Fichiers livrés

`source_store.py`, `server.py`, `automation.py`, `professional_newsletter.py`, `classic_design.py`, `email_templates/classic_design.html`, les images `web/assets/classic-design/`, `APERCU_CLASSIC_DESIGN.html`, `preset_mapping.py`, `update_preset_groups.py`, `import_france_catalog.py`, `france_rss_catalog.json`, `sources_france_catalogue.db` (base de référence facultative), `web/index.html`, `web/app.js`, `web/styles.css` et ce guide.

La base de référence `sources_france_catalogue.db` est facultative : ne la renomme pas en `sources.db` pour l'installation recommandée. L'import utilise ta base existante.

Contrôles effectués sur une copie : syntaxe Python et JavaScript, intégrité SQLite, import répété, conservation des campagnes, groupes, liens précis et groupes mémorisés par campagne, réinitialisation des sources, choix manuel des statuts après scan, journal paginé, compteur d'échecs, tentatives Gemini simulées, modèle et envoi SMTP simulé avec images intégrées. Aucun e-mail ou appel Gemini réel n'a été envoyé. Le rendu dans ton navigateur reste à vérifier.
