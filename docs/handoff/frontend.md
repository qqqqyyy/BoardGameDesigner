# Frontend handoff: m1-scaffold

## Built

- Added the read-only home view, namespaced route, shared base template, and
  reusable home partial displaying "No games yet".
- Added navigation, responsive minimal CSS, keyboard focus styles, and a skip link.
- Added the exact SPEC section 8 body CSRF header and a deferred local HTMX script.
- Vendored HTMX **2.0.11** from
  `https://unpkg.com/htmx.org@2.0.11/dist/htmx.min.js`, with `htmx.LICENSE` alongside.
  Download succeeded through the project virtualenv's urllib after PowerShell's
  downloader failed. No placeholder or CDN fallback is used.
- Added three view tests and `docs/learn/frontend/m1-scaffold.md`.

## Public integration points

- `designer.views.home(request)` and URL name `designer:home`: GET/HEAD `/`.
- Normal requests render `templates/designer/home.html`, extending `base.html`.
- Requests with `HX-Request` render `templates/designer/partials/home.html` only;
  its root is `#game-list`. Responses vary on `HX-Request` for cache correctness.
- Base template exposes `title` and `content` blocks. Main content is
  `#main-content`; shared assets are `css/app.css` and `vendor/htmx.min.js`.
- POST to `/` returns 405. No game/session writes or domain imports were added.

## Verification

Using `.venv/Scripts/python.exe`:

- `-m pytest -q`: **4 passed**, including three frontend tests.
- `-m ruff check .`: **all checks passed**.
- `manage.py check`: **no issues**, including no static-directory warning.
- `manage.py makemigrations --check --dry-run`: **no changes detected**.

## Known gaps

- None for the frontend scaffold scope. Real game data, the New game link/form,
  and other editor/session routes are deferred to later milestones.
- Browser interaction was not manually tested; the automated client verifies
  rendering and asset discovery, not JavaScript execution.
- No backend changes requested.
