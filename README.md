# Finance Advisor

Application web FastAPI protegee par OIDC pour importer un Excel/CSV/PDF
contenant des ISIN et produire un Excel enrichi avec Boursorama et Quantalys.

## Configuration

Copier `.env.example` ou exporter ces variables:

```bash
APP_SECRET_KEY=change-me
OIDC_ISSUER_URL=https://keycloak.example.com/realms/finance
OIDC_CLIENT_ID=finance-advisor
OIDC_CLIENT_SECRET=secret
OIDC_SCOPES="openid email profile groups"
OIDC_GROUP_PERMISSIONS='{"/finance-admin":["imports:read","imports:write","imports:download"],"/finance-user":["imports:read","imports:write","imports:download"],"/finance-viewer":["imports:read","imports:download"]}'
FRONTEND_URL=http://localhost:3000
ALLOWED_ORIGINS=http://localhost:3000
SESSION_HTTPS_ONLY=false
DATA_DIR=./data
RABBITMQ_URL=amqp://advisor:advisor-local-password@rabbitmq:5672/
RABBITMQ_QUEUE=finance-advisor.imports
RABBITMQ_PERSISTENCE_QUEUE=finance-advisor.persistence
```

Dans Keycloak, creer un client confidentiel avec:

- **Client authentication** activee et le flux **Standard flow**;
- **Root URL**: `http://localhost:3000`;
- **Home URL**: `http://localhost:3000`;
- **Valid redirect URIs**: `http://localhost:8000/oidc/callback`;
- **Valid post logout redirect URIs**: `http://localhost:3000`;
- **Web origins**: `http://localhost:3000`;
- un mapper de type **Group Membership** qui ajoute les groupes au claim
  `groups` de l'ID token/userinfo (chemins complets recommandes).

Le secret du client reste uniquement dans le backend. Apres le callback, FastAPI
stocke dans une session signee l'identite, les groupes et les permissions
deduites de `OIDC_GROUP_PERMISSIONS`. Un groupe absent du mapping ne donne
aucune permission.

Les routes utilisees par le frontend sont:

- `GET /api/me`: utilisateur, groupes et permissions;
- `GET /api/imports`: permission `imports:read`;
- `POST /api/imports`: permission `imports:write`;
- `GET /api/imports/{id}/download`: permission `imports:download`.

En production, utiliser HTTPS, une valeur aleatoire longue pour
`APP_SECRET_KEY` et `SESSION_HTTPS_ONLY=true`.

Le collecteur Boursorama/Quantalys utilise ces paramètres :

```bash
SCRAPER_HEADLESS=true
SCRAPER_TIMEOUT_SECONDS=30
SCRAPER_WORKERS=10
# Facultatif si une instance Quantalys expose une URL directe par ISIN:
QUANTALYS_URL_TEMPLATE=
```

## Lancement local

```bash
just install
just dev
```

Pour developper sans Keycloak:

```bash
AUTH_REQUIRED=false just dev
```

## Devcontainer avec PostgreSQL

Le Compose du devcontainer demarre deux services: l'environnement de
developpement et PostgreSQL 17. Le service PostgreSQL est disponible sous le
nom DNS `db` depuis l'application. `just dev` lance ensuite FastAPI et Next.js.

Prerequis: Docker doit etre demarre sur la machine hote. Ouvrir ensuite le
depot dans VS Code et choisir **Dev Containers: Reopen in Container**.

Dans le terminal du devcontainer:

```bash
just dev
```

Services locaux:

- interface: http://localhost:3000
- documentation API: http://localhost:8000/docs
- PostgreSQL depuis la machine hote:
  `postgresql://advisor:advisor-local-password@localhost:5432/advisor`
- PostgreSQL depuis le devcontainer:
  `postgresql+psycopg://advisor:advisor-local-password@db:5432/advisor`
- RabbitMQ Management: http://localhost:15672

Toutes les commandes de developpement sont centralisees dans le `Justfile`:

```bash
just                 # liste les commandes
just install         # installe toutes les dependances
just scraper-install  # installe Chromium pour le collecteur
just notebook-install # alias de scraper-install
just notebook        # ouvre Jupyter Lab
just api             # backend uniquement
just frontend        # frontend uniquement
just worker          # worker d'enrichissement uniquement
just db-worker       # worker de persistance uniquement
just dev             # backend, worker et frontend
just test
just lint
just check
just build
```

## Collecteur Boursorama / Quantalys

Le collecteur de production reprend le parcours validé dans
`notebooks/fund_web_scraper.ipynb`:
il ouvre la fiche Boursorama correspondant à chaque ISIN, extrait la note et
la jauge de risque, recherche ensuite le fonds sur Quantalys, sélectionne la
période de cinq ans et collecte les indicateurs ainsi que l'historique.

```bash
just install
just scraper-install
```

Un seul navigateur est réutilisé pour tout le lot importé. Une erreur sur un
site ou un fonds est reportée dans la ligne correspondante sans interrompre les
autres ISIN. `QUANTALYS_URL_TEMPLATE` peut être renseigné avec un placeholder
`{isin}` lorsque l'instance utilisée fournit une route directe, par exemple
`https://example.test/funds/{isin}`.

La stack locale est definie dans `.devcontainer/compose.yaml`. Quand le
devcontainer est ferme, `shutdownAction: stopCompose` arrete aussi PostgreSQL.
Les donnees restent conservees dans le volume Docker `postgres_data`. Les
identifiants fournis sont uniquement destines au developpement local.

## Images Docker et workers

Deux images de production sont définies :

- `backend/Dockerfile` contient FastAPI, Chromium et le worker ;
- `frontend/Dockerfile` produit un serveur Next.js standalone.

Le backend et le worker DB réutilisent la même image légère. Le worker de
collecte utilise une cible Docker séparée qui contient Chromium ; l’API et le
worker DB n’embarquent donc pas inutilement le navigateur et ses dépendances.
L'API enregistre le job puis publie son identifiant dans
`finance-advisor.imports`. Le worker de collecte lit le fichier et interroge
les sources sans écrire dans les tables métier. Il publie un résultat validé
et versionné dans `finance-advisor.persistence`. Le worker DB consomme ensuite
ce résultat, effectue les upserts PostgreSQL et génère l'export.
Les deux files sont des quorum queues durables, avec cinq livraisons maximum
et une dead-letter queue suffixée par `.dead`.

Pour tester la stack complète :

```bash
docker compose up --build
```

Ports par défaut de la stack Compose :

- interface : http://localhost:3000
- API : http://localhost:8000/docs
- RabbitMQ AMQP : `localhost:5672`
- RabbitMQ Management : http://localhost:15672

Pour construire et publier séparément :

```bash
docker build -f backend/Dockerfile -t registry.example.com/finance-advisor-backend:TAG .
docker build -f frontend/Dockerfile \
  --build-arg NEXT_PUBLIC_BACKEND_URL=https://api.advisor.example.com \
  -t registry.example.com/finance-advisor-frontend:TAG .
docker push registry.example.com/finance-advisor-backend:TAG
docker push registry.example.com/finance-advisor-frontend:TAG
```

`DATABASE_URL` utilise le dialecte SQLAlchemy
`postgresql+psycopg://...`. SQLite reste adapté au développement mono-worker,
mais PostgreSQL est requis pour plusieurs workers.

Chaque worker traite un import à la fois. `SCRAPER_WORKERS` contrôle la
concurrence Chromium à l'intérieur du processus ; commencer à `2` évite de
multiplier brutalement la charge lorsque le nombre de workers augmente.
Un job `running` redélivré après être resté silencieux plus longtemps que
`WORKER_LEASE_SECONDS` est considéré comme abandonné et repris depuis le début.
Au démarrage, un worker republie aussi les jobs encore `pending`; cela répare
le cas où PostgreSQL était disponible mais RabbitMQ ne l'était pas au moment
de l'import.

## Notes sources

Le navigateur respecte le parcours public des sites. Vérifiez leurs conditions
d'utilisation et les droits d'accès applicables avant une collecte en volume.
# finance-scrapper
