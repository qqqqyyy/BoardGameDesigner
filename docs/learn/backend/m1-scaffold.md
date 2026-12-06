# M1: How the Django scaffold fits together

Django separates project configuration from reusable applications. In this
repository, `config/` is the project: it chooses settings, database connections,
middleware, and the top-level URL table. `games/` is the domain application and
`designer/` is the HTTP-facing application. Creating them with `startapp` gives
each an app configuration and a migrations package. Registering
`games.apps.GamesConfig` and `designer.apps.DesignerConfig` in
`config/settings.py` tells Django to discover them during startup. Importing a
Python package alone does not register it as a Django app.

`manage.py` selects `config.settings` and delegates command-line arguments to
Django. This is why `check`, `migrate`, and `runserver` share the same project
configuration. `config/wsgi.py` and `config/asgi.py` are equivalent entry points
for deployment servers using different Python web-server protocols. The
generated settings are development settings, including SQLite, debug mode, and
a development-only secret key.

URL resolution starts in `config/urls.py`. The `admin/` prefix delegates to
Django's admin site. The empty prefix delegates to `designer.urls`, allowing the
frontend to add public routes without editing project configuration. An empty
`urlpatterns` is valid: Django can boot and run checks, but `/` has no matching
view until the frontend supplies one. URL inclusion does not create a home
page automatically.

Templates and static assets have separate discovery mechanisms.
`TEMPLATES[0]["DIRS"]` points at the shared root `templates/` directory;
`APP_DIRS=True` also enables template lookup inside installed apps.
`STATICFILES_DIRS` points at the root `static/` directory for CSS and the
vendored HTMX script. `STATIC_URL` is the browser-facing URL prefix, not a
filesystem directory. The frontend owns both root directories. If `static/`
does not yet exist, Django correctly reports `staticfiles.W004`; suppressing
that warning would hide an unfinished integration dependency.

The smoke test in `games/tests/test_settings.py` relies on pytest-django to
initialize settings and the app registry. `pyproject.toml` supplies
`DJANGO_SETTINGS_MODULE`, so test commands do not need a separate environment
variable. The test needs no database access and therefore no
`django_db` marker. Later model and service tests will need that marker.

Run commands through `.venv/Scripts/python.exe` so dependencies stay local to
this project. The initial system interpreter was Python 3.11; this workspace
now uses a Python 3.12 runtime under the ignored `.venv/runtime/` directory.
On another machine with Python 3.12+, ordinary `python -m venv .venv` followed
by installing `requirements.txt` is sufficient. Ruff excludes generated
migrations and the virtual environment. Tests, system checks, and migration
checks complement linting: they verify Django wiring rather than just Python
syntax and unused imports.
