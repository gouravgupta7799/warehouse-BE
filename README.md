# Warehouse API

Django REST Framework backend for the warehouse management take-home. The UI repository holds the primary docs (`README.md`, `DESIGN.md`, `AI_USAGE.md`); this file covers API setup.

- **Python:** 3.12 (tested with 3.12.14). Django 5.2 LTS supports 3.10–3.13.
- **Database:** SQLite locally (`SQLITE_PATH`), PostgreSQL when hosted (`DATABASE_URL`).
- **Auth:** DRF token auth. `POST /api/auth/login/` returns a token, sent as `Authorization: Token <key>`.

## Local setup

```bash
python -m venv .venv
# Windows: .venv\Scripts\activate    macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt

export SQLITE_PATH=./db.sqlite3
export EVAL_ADMIN_USERNAME=demo_admin       EVAL_ADMIN_PASSWORD=<your-local-password>
export EVAL_AUDITOR_USERNAME=demo_auditor   EVAL_AUDITOR_PASSWORD=<your-local-password>
export EVAL_TECHNICIAN_USERNAME=demo_technician EVAL_TECHNICIAN_PASSWORD=<your-local-password>

python manage.py migrate --noinput
python manage.py seed_demo
python manage.py runserver 127.0.0.1:8000 --noreload
```

Settings are read from the process environment. `.env` files are not loaded automatically; see `.env.example` for every variable.

Readiness: `GET /health/` returns `{"status": "ok"}` with no auth needed (it also checks the database connection).

## Environment variables

| Variable | Default | Purpose |
| --- | --- | --- |
| `SQLITE_PATH` | `./db.sqlite3` | SQLite file. Takes precedence over `DATABASE_URL`. |
| `DATABASE_URL` | unset | Hosted Postgres. When set (and `SQLITE_PATH` is not), hosted mode is on. |
| `DJANGO_SECRET_KEY` | dev key locally | **Required** in hosted mode. |
| `DJANGO_DEBUG` | on locally, off hosted | |
| `DJANGO_ALLOWED_HOSTS` | `127.0.0.1,localhost` | Comma-separated. |
| `CORS_ALLOWED_ORIGINS` | `http://localhost:5173,http://127.0.0.1:5173` | UI origin(s). |
| `CORS_ALLOW_LOCALHOST` | on locally, off hosted | Also allow `http://localhost:<any port>`. |
| `CSRF_TRUSTED_ORIGINS` | empty | Only for the Django admin site when hosted. |
| `WAREHOUSE_TIME_ZONE` | `UTC` | Time zone that defines a "day" in the history chart. |
| `LOGIN_THROTTLE_RATE` | `60/min` | Login attempts allowed per client. |
| `EVAL_{ADMIN,AUDITOR,TECHNICIAN}_{USERNAME,PASSWORD}` | usernames default to `demo_*` | Demo accounts for `seed_demo`. |

## Management commands

- **`seed_demo`** (idempotent, safe to repeat):
  - Creates or updates the three demo accounts from the `EVAL_*` variables. An existing account keeps its password if the variable is unset. A new account with no password is an error.
  - Ensures the 25 locations (A1 = transfer point) and shuttle `SHUTTLE-01`.
  - Generates reproducible sample pallets and 6 days of movement history (fixed random seed). This happens only when the warehouse has no pallets and no movements, so existing data is never changed or duplicated.
  - `--skip-sample-data` sets up only the accounts and layout.
- **`reset_demo_data --confirm <active db path or name>`** (destructive):
  - Deletes all pallets and movements, then re-runs `seed_demo`.
  - Refuses to run unless `--confirm` exactly matches the active database.
  - User accounts are kept.

`evaluation.json` runs `python manage.py seed_demo` after migrations and uses `/health/` as the readiness path.

## API overview

All routes need a token except `/health/`, `/` and login.

| Method & path | Roles | Notes |
| --- | --- | --- |
| `POST /api/auth/login/` | public | `{username, password}` → `{token, user}`. Throttled. |
| `POST /api/auth/logout/` | any | Revokes the token. |
| `GET /api/auth/me/` | any | Current user and role. |
| `GET /api/locations/` | any | All 25 locations with the pallet in each, plus summary counts. The UI polls this. |
| `GET /api/locations/<code>/` | any | One location. |
| `GET /api/pallets/?q=` | any | Pallets in stock; `q` searches number, barcode and product. |
| `GET /api/shuttle/` | any | Shuttle id, status and battery %. |
| `POST /api/operations/load/` | technician, admin | `{pallet_number, barcode, product_name, quantity, location}` |
| `POST /api/operations/unload/` | technician, admin | `{location, pallet_number?}`. The optional `pallet_number` guards against acting on a stale map. |
| `GET /api/dashboard/` | auditor, admin | Counts, 7-day history, product breakdown, free locations, recent movements. |
| `GET /api/movements/?action=&page=` | auditor, admin | Paginated load/unload log. |
| `GET/POST /api/users/` | admin | List users; create an auditor or technician. |
| `PATCH /api/users/<id>/` | admin | `{role?, is_active?}`. Deactivating revokes the user's tokens. |
| `POST /api/users/<id>/set-password/` | admin | Resets the password and revokes the user's tokens. |
| `DELETE /api/users/<id>/` | admin | Deletes the user; history keeps a username snapshot. |

Error responses always include a `detail` message, plus per-field lists for validation errors:

| Status | Meaning |
| --- | --- |
| 400 | Invalid input |
| 401 | Not logged in |
| 403 | Role not allowed |
| 404 | Unknown location |
| 409 | Request conflicts with current state (location occupied, location empty, stale pallet, shuttle unavailable) |

## Tests

```bash
python manage.py test
```

25 tests cover:
- authentication and token revocation
- role permissions on every protected area
- load/unload rules (A1, occupied or empty locations, duplicate pallet numbers and barcodes, field validation, stale unload, shuttle unavailable)
- user-admin protections
- history replay
- seed idempotency

## Local vs hosted differences

| | Local | Hosted |
| --- | --- | --- |
| Database | SQLite (`SQLITE_PATH`) | PostgreSQL (`DATABASE_URL`) |
| `DJANGO_SECRET_KEY` | Optional | Required |
| Debug | On | Off |
| HTTPS headers | Off | On |
| CORS | Any localhost port allowed | Only `CORS_ALLOWED_ORIGINS` |
| Static files | Django | WhiteNoise |
| Server | `runserver` | `gunicorn config.wsgi` |
| Locking | `select_for_update` does nothing on SQLite (writes are serialised) | Row locks on Postgres |

Database unique constraints are the final safeguard against races in both cases.
