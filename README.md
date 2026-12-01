# Freelancer.ma Manager (ISLI v2.0 Skill)

Standalone Dockerized HTTP microservice for managing and scraping [freelancer.ma](https://www.freelancer.ma) via the ISLI v2.0 Universal Skill Runtime (USR).

## Endpoints

- `GET /health` — Health check (`{"status": "ok"}`)
- `GET /.well-known/isli-manifest` — Returns `isli-skill.yaml` as JSON
- `POST /login` — Authenticate with email/password or session cookies
- `POST /session-status` — Inspect current authentication state and currency
- `POST /search-missions` — Search & filter missions with pagination
- `POST /get-mission-detail` — Fetch full mission details, JSON-LD, and bids
- `POST /submit-offer` — Submit or edit a quote (`devis`) on a mission
- `POST /toggle-favorite-mission` — Favorite/unfavorite a mission
- `POST /reveal-bid-price` — Reveal a bid price when permitted
- `POST /get-account-dashboard` — Inspect `/mon-compte/`, `/suivi/`, and `/abonnement/`
- `POST /switch-currency` — Switch currency (`MAD`, `EUR`, `USD`)
- `POST /publish-mission` — Publish a mission via `/missions/publier/`

All `POST` tool endpoints require `X-Internal-Auth` containing an HS256 JWT signed with `JWT_SECRET`.

## Local Development

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt -r requirements-dev.txt
pytest -v
```

Run locally:

```bash
JWT_SECRET=dev-secret uvicorn main:app --host 0.0.0.0 --port 8000
```
