# Backend handoff: m1-scaffold

## Built

- Created `.venv` and installed Django 5.2.20, pytest, pytest-django, and ruff.
  The available interpreter was 3.11, so a project-local Python 3.12.16 runtime
  was downloaded under `.venv/runtime/` and used to recreate the virtualenv.
  No global Python packages were installed.
- Generated `config`, `games`, and `designer` using Django's scaffold commands.
- Registered both apps, configured SQLite, shared templates and static paths,
  and included frontend URLs at the project root.
- Added requirements, Python 3.12+ metadata, pytest configuration, Ruff's
  100-character line limit and migration/virtualenv exclusions, and one smoke test.
- Preserved the existing `.gitignore`, which already covers all requested paths.
- Added `docs/learn/backend/m1-scaffold.md`.

## Public integration points

- Project settings: `config.settings`.
- `/admin/`: Django admin URLs (run migrations before using its database-backed pages).
- `config.urls` includes `designer.urls` at `""`. Frontend should replace the
  empty `urlpatterns` in `designer/urls.py` with its routes.
- Shared templates: `BASE_DIR / "templates"`; static assets: `BASE_DIR / "static"`.
- Domain models/services/engine are deferred to their own milestones. There are
  no public service functions yet. Future writes must use `games.services`;
  the engine must remain free of Django imports.
- Scaffold-only `designer` files are ready for frontend ownership.

## Verification

Using `.venv/Scripts/python.exe`:

- `manage.py check`: exit 0; one `staticfiles.W004` warning (see below).
- `manage.py makemigrations --check --dry-run`: exit 0, no changes detected;
  same static-directory warning.
- `-m pytest -q`: 1 passed.
- `-m ruff check .`: all checks passed.

## Known gaps / frontend request

There was no frontend handoff or frontend implementation when this work ran.
Please create the frontend-owned `templates/` and `static/` content, vendor
HTMX at `static/vendor/htmx.min.js`, and implement `/` with the base template
loading that asset. The missing static directory currently causes the warning
above, and the intentionally empty frontend URL list does not render a home
page. These are remaining shared milestone acceptance criteria; this backend
handoff does not claim they pass. Root templates/static paths are outside the
backend's permitted write area.
