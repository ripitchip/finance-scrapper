# Finance Advisor

Application web FastAPI protegee par OIDC pour importer un Excel/CSV/PDF contenant des ISIN et produire un Excel enrichi avec les champs Yahoo/Morningstar disponibles.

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

L'enrichissement des identifiants utilise OpenFIGI v3. Il fonctionne sans cle
par lots de 5, avec une limite de 25 requetes par minute. Une cle gratuite
permet des lots de 100 et une limite de 25 requetes toutes les 6 secondes:

```bash
OPENFIGI_API_KEY=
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

Toutes les commandes de developpement sont centralisees dans le `Justfile`:

```bash
just                 # liste les commandes
just install         # installe toutes les dependances
just notebook-install # installe Chromium pour Playwright
just notebook        # ouvre Jupyter Lab
just api             # backend uniquement
just frontend        # frontend uniquement
just dev             # backend et frontend
just test
just lint
just check
just build
```

## Prototype du collecteur Morningstar

Le notebook `notebooks/morningstar_scraper.ipynb` permet d'explorer une page
Morningstar avec Playwright et de valider les sélecteurs de la note, de la
médaille et de la date de mise à jour avant intégration dans l'API:

```bash
just notebook-install
just notebook
```

Le notebook renvoie un objet simple (`isin`, `name`, `morningstar_rating`,
`morningstar_medal`, `source_updated_at`) correspondant au schéma PostgreSQL.
Les sélecteurs doivent être renseignés après inspection de la page réellement
accessible et ne doivent pas contourner une authentification ou une protection
du site.

La stack locale est definie dans `.devcontainer/compose.yaml`. Quand le
devcontainer est ferme, `shutdownAction: stopCompose` arrete aussi PostgreSQL.
Les donnees restent conservees dans le volume Docker `postgres_data`. Les
identifiants fournis sont uniquement destines au developpement local.

## Notes sources

Les connecteurs Yahoo et Morningstar sont volontairement isoles. Yahoo est interroge via son endpoint de recherche public pour resoudre un symbole quand possible. Morningstar est livre comme adaptateur explicite a brancher sur un acces officiel ou approuve.
# finance-scrapper
