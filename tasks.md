# Backend tasks (Django REST Framework)

## Setup
- [x] Django project + DRF, `requirements.txt`, Python version documented
- [x] SQLite via `SQLITE_PATH` (fallback local file); Postgres via `DATABASE_URL` for hosting
- [x] CORS (`CORS_ALLOWED_ORIGINS`), `DJANGO_ALLOWED_HOSTS` from env
- [x] `GET /health/` unauthenticated

## Models
- [x] User role (admin / auditor / technician)
- [x] Location (A1..E5, `is_transfer_point`)
- [x] Pallet (number unique, barcode unique, product, quantity > 0, location one-to-one)
- [x] Shuttle (identifier, status, battery %)
- [x] Movement log (load/unload, pallet snapshot, location, user, timestamp)
- [x] Daily occupancy history (derived from movement log)

## Auth & permissions
- [x] Token login/logout, `/me` endpoint
- [x] Permission classes: IsAdmin, IsTechnicianOrAdmin, IsAuditorOrAdmin
- [x] Deactivated users can't log in; tokens revoked on removal

## API
- [x] Locations/map list with pallet details
- [x] Load (validate free storage location, not A1, uniqueness, quantity) — transactional, `select_for_update`
- [x] Unload (occupied storage location only) — transactional
- [x] Shuttle status read
- [x] Dashboard: current counts + 7-day history
- [x] User admin: list/create/role change/reset password/deactivate (no self-lockout)

## Seed / evaluation
- [x] `seed_demo` command: idempotent; demo users from `EVAL_*` env; locations, shuttle, sample pallets, reproducible 7-day history
- [x] Separate explicit reset command (guarded)
- [x] `evaluation.json` (env, setup_commands, ready_path)
- [x] `.env.example`

## Tests & docs
- [x] API unit tests (permissions, load/unload rules)
- [x] `README.md` setup, env vars, local vs hosted differences

## Deploy
- [ ] Host API (free tier) + persistent Postgres; HTTPS; seed hosted demo users
