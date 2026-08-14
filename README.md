# ChemoThon backend

Deterministic clinical dosing API backing the ChemoThon iOS/Android apps.
Replaces the legacy per-domain Streamlit apps and flat `data/*.json` files
with a normalized PostgreSQL schema, a single dosing rules engine (`app/engine/`),
and a REST API (FastAPI, OpenAPI docs at `/docs`).

See `migration_report.md` for a full accounting of what was migrated from
the legacy app, what needed manual completion, and what was excluded.

## Requirements

- Python 3.12+
- PostgreSQL in production (SQLite works fine for local dev/tests — the ORM
  layer avoids Postgres-only types so both work unmodified)

## Setup

```bash
cd backend
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

Configure the database via environment variable (defaults to a local SQLite
file if unset):

```bash
export CHEMOTHON_DATABASE_URL="postgresql://user:pass@localhost:5432/chemothon"
```

## Database setup

```bash
alembic upgrade head
```

## Migrating legacy data

One-time migration from the legacy `data/*.json` files (run once against a
fresh database):

```bash
python scripts/migrate_legacy_json.py --data-dir ../data --sk-source-dir ..
```

This writes `migration_report.md` documenting every source file: migrated
cleanly, migrated with a flagged caveat, excluded, or left `status=incomplete`
pending manual completion. Read it before trusting any migrated regimen
clinically.

## Bootstrapping the first admin token

No public signup — the first admin account must be created directly against
the database:

```bash
python scripts/issue_token.py --name "Filip Kohutek" --email filip@example.com --role admin
```

Store the printed token securely; it is not stored anywhere in plaintext and
cannot be recovered. That admin can then issue further tokens via
`POST /auth/tokens`.

## Running the API

```bash
uvicorn app.main:app --reload
```

- OpenAPI docs: http://localhost:8000/docs
- Health check: http://localhost:8000/health

## Tests

```bash
PYTHONPATH=. pytest tests -q
```

- `tests/unit/` — the dosing engine only (BSA, Calvert formula, cisplatin
  vial-splitting, DA-EPOCH dose-level scaling), no DB or HTTP involved.
- `tests/integration/` — the full API surface against an in-memory SQLite DB.

## Project layout

```
app/
  domain/     SQLAlchemy models (the normalized clinical schema)
  schemas/    Pydantic request/response models
  engine/     the deterministic dosing engine — the one implementation both
              mobile apps call via POST /regimens/{id}/calculate
  api/        FastAPI routers
  auth/       token hashing/verification
alembic/      DB migrations
scripts/      one-time data migration + admin token bootstrap
tests/
```

## Key design decisions

- **One rules engine.** All dosing math (BSA/flat/weight/Calvert dosing,
  cisplatin 50mg-vial splitting, DA-EPOCH-style dose-level scaling) lives in
  `app/engine/`, exposed only via `POST /regimens/{id}/calculate`. Neither
  mobile app should ever reimplement dosing logic natively — this is the
  reason a shared backend exists at all.
- **Audit log, not silent edits.** Every write to a `regimen` row goes
  through `record_audit()` (`app/domain/audit.py`), visible via
  `GET /regimens/{id}/versions`.
- **`status` is not inherited from the legacy app.** Every migrated regimen
  starts as `needs_verification` regardless of how well-cited the source
  JSON was — clinical re-confirmation happens explicitly via
  `POST /regimens/{id}/review`, not automatically during migration.
- **ADC is a cross-cutting filter, not a domain.** `drug.drug_class` lets
  `GET /domains/{code}/regimens?drug_class=adc` show ADC-class regimens
  across tumor types, the same way the legacy ImmunoThon app worked
  alongside (not instead of) the tumor-type-specific modules.
