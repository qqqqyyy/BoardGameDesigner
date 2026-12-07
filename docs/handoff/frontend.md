# Frontend handoff: m2-design-model

## m5-game-files update

Built Import navigation on the game list, Export links next to Delete on the
list and Overview, multipart upload with a replacement checkbox, complete
escaped domain problem lists, and downloadable JSON. Invalid export drafts show
problems and a link back to the editor. GameForm reserves `new` and `import`.
All import writes use `games.services.import_game`.

Public routes and adapters:

- `designer:game_import`, `/games/import/`: GET form, POST fields `file` and
  optional `replace`; `designer.views.game_import(request)` and
  `designer.forms.GameImportForm`. Service errors render in
  `designer/partials/import.html`; malformed JSON/encoding uses field errors.
  Success returns 302 to the new editor, or 200 with `HX-Redirect` for HTMX.
- `designer:game_export`, `/games/<slug>/export/`: GET/HEAD attachment named
  `<slug>.json`, content type `application/json`, from
  `designer.views.game_export(request, slug)`. Domain failures render
  `designer/partials/export_errors.html`. Missing games return 404.
- Import/error pages return full pages or partials with `Vary: HX-Request`.
  Download links use normal navigation. Upload supports normal and HTMX
  multipart submission with CSRF. No frontend migrations are needed.

Verification: project virtualenv full suite **261 passed**, including **97
frontend tests**; `ruff check .` clean after sorting an import block;
`manage.py check` clean; `makemigrations --check --dry-run`: no changes.
Tests cover fixture import, download headers, full/HX paths, export/delete/import
equality, conflict/replacement and failed replacement, invalid uploads creating
nothing, escaped problem lists, reserved slugs, navigation, methods, missing
uploads/slugs, and enforced CSRF. Learning note:
`docs/learn/frontend/m5-game-files.md`.

Known gaps: no interactive browser smoke test was run. Users must reselect the
file after an invalid upload (normal browser behavior). Development database
was not modified. No backend changes requested. Only frontend-owned paths were
edited; earlier milestone notes below remain historical context.

## m4-delete-game update

Built Delete links on the game list and Overview tab, a confirmation displaying
all 15 backend count categories (including zeros), a red Delete permanently
POST button, and a Cancel link to the editor. The base template now displays
Django messages. All deletion writes use `games.services.delete_game`; GET
reads only `games.services.game_deletion_counts`.

Public route: `designer:game_delete`, `/games/<slug>/delete/`, handled by
`designer.views.game_delete(request, slug)`. GET returns a full confirmation or
`designer/partials/delete.html` for HX-Request. POST returns HTTP 302 to `/`, or
HTTP 200 with `HX-Redirect: /` for HTMX, with a success message for the destination
page. Unknown slugs return 404; unsupported methods return 405. The normal form
includes a CSRF token. Existing URLs and helpers retain their signatures.

Verification using `.venv/Scripts/python.exe`: full suite **137 passed**;
`ruff check .` clean; `manage.py check` clean; `makemigrations --check --dry-run`
reports no changes. Eleven new frontend tests cover rendered counts, read-only
GET, deletion of active/finished sessions and events, preservation of another
complete game, full/HX responses, navigation, missing slugs, messages, escaping,
allowed methods, and enforced CSRF. Learning note:
`docs/learn/frontend/m4-delete-game.md`.

Known gaps / integration: no interactive browser smoke test was run. Apply
backend migration `0003_alter_gamesession_definition` before browser acceptance;
the development database was not changed. Counts are a snapshot, not a lock on
future edits. No backend changes requested. All retained changes are within
frontend ownership. Earlier milestone notes below remain historical context.

## Built (m2-design-model)

- Game list/create and nine editor tabs: Overview, Attributes, Cards, Decks,
  Boards, Pieces, Actions, Phases, Setup & win.
- Explicit ModelForms for every design model. Card, Piece and Space forms use
  typed `attr_<schema-key>` fields and the backend attribute helper.
- Inline add/edit/delete lists; nested deck entries and board spaces/links.
- CSS-grid board cells POST to toggle spaces; bounds are checked server-side.
- Phase action checkboxes and up/down ordering, including tied initial orders.
- Validate results from `services.validate_game`; JSON setup, win conditions,
  action parameters and effects can be authored through forms.
- Full-page fallback for fragment routes, local HTMX, CSRF, scoped relationships,
  and service-only persistence. No changes outside frontend-owned paths.
- Review fixes: overview forms validate a detached instance, keeping navigation
  and POST targets bound to the persisted game on failure while retaining bound
  input. HTMX slug changes return HTTP 200 with HX-Redirect; ordinary submissions
  still return HTTP 302. Incompatible stored boolean attributes open as unset
  with repair guidance, allowing card, piece and space values to be corrected.
- Reserved-route review fix: `GameForm.clean_slug()` rejects `new` on both
  creation and editing with a slug field error. Failed edits preserve the saved
  slug and navigation targets; no service write or redirect occurs.

## Public URLs and helpers

All URL names use the `designer:` namespace:

- `home`: `/`; `game_create`: `/games/new/`.
- `editor`: `/games/<slug>/?tab=<key>`; keys are overview, attributes, cards,
  decks, boards, pieces, actions, phases, setup. Overview/setup accept POST.
- `validate`: GET `/games/<slug>/validate/`.
- `items`: GET/POST `/games/<slug>/items/<kind>/`.
- `item`: GET/POST `/games/<slug>/items/<kind>/<pk>/`.
  GET renders the row form; POST saves, or uses `operation=delete`.
  Phases also accept `operation=up` and `operation=down`.
- `toggle_space`: POST `/games/<slug>/boards/<pk>/toggle/`, fields `x`, `y`.

Item kinds: attributes, cards, decks, entries, boards, spaces, links, pieces,
actions, phases. Entries require `?parent=<deck-pk>`; spaces/links require
`?parent=<board-pk>`. Parents and objects must belong to the URL game.

`designer.forms` exports GameForm, SetupForm, AttributeForm, CardForm, DeckForm,
DeckEntryForm, BoardForm, SpaceForm, SpaceLinkForm, PieceForm, ActionForm,
PhaseForm. Pass a server-parented instance and `game=game` for child forms.
`save_form(form)` in views is the service adapter. No frontend migrations needed.

HTMX requests receive fragments and `Vary: HX-Request`. Successful parent/space
changes, deletes, and reorders can retarget `#editor` with HX-Retarget. Inline
validation failures remain HTTP 200 so errors swap into the existing UI.
Successful HTMX overview slug changes return HTTP 200 with `HX-Redirect` pointing
to the new editor URL and no `Location` header. Public function/URL signatures
are unchanged by the review fixes.

## Verification

Using `.venv/Scripts/python.exe`: full pytest suite **79 passed**;
`ruff check .` clean. Includes a complete small-design HTTP authoring test and
full/HX tests for every tab, dynamic attribute creation/editing, nested records,
phase ordering, validation results, cross-game rejection and CSRF enforcement.
Review regressions cover duplicate, invalid and empty slugs, rendered form/tab
targets, correction/resubmission without changing another game, both redirect
contracts, and text-to-boolean repair for cards/pieces/spaces in full/HX flows.
Reserved-slug regressions cover normal and HTMX creation rejection without a
database row, editing rejection with the original slug/name and form/tab targets
preserved, and successful correction/resubmission. Re-ran the full pytest suite
and `ruff check .` after this fix; both passed.

## Known gaps / limits

- Playtest/session UI is deliberately outside this milestone.
- Setup, effects, action parameters and win conditions use JSON textareas;
  their deeper semantic validation remains the backend's future engine work.
- Grid previews above 2,500 cells use the coordinate-based space list instead
  of rendering an unbounded grid. Hex/graph boards use coordinate grids for
  placement; graph adjacency is authored through SpaceLink forms.
- A cell without required schema defaults cannot be created by a bare toggle;
  the error points to the space form for entering those attributes.
- No authentication/ownership policy is added (none specified in this milestone).
- Verification uses Django's test client; no interactive browser smoke test run.
- No backend changes requested.

## m3-engine update

Built the play-test start form, active-seat session table, board/piece display,
seat counters, active hand, concrete legal-action forms, safe recent event log,
deck counts, winner banner, and inline illegal/stale submission recovery.
The editor now links to Play-test. Existing m2 routes and helpers remain intact.
All game/session mutations go through games.services.

New public routes (designer namespace):
- playtest: GET/POST /games/<slug>/playtest/; seat_names is newline-separated,
  seed is optional. Success redirects to the table (HX-Redirect for HTMX).
- session: GET /sessions/<pk>/; active-seat hot-seat projection.
- session_act: POST /sessions/<pk>/act/; action is serialized JSON,
  expected_version is a nonnegative integer. Returns #table for HX-Request,
  a full page otherwise. Illegal, malformed and stale actions return HTTP 200
  with an inline alert and current controls, allowing the default HTMX swap.

New helpers: PlaytestForm(*args, game=game), SessionActionForm, and
views.table_response(request, session, notice=""). Session writes use only
start_session and submit_action; reads use session_view. JSON is escaped in
hidden form fields; no raw state or raw event payloads are rendered.
Learning note: docs/learn/frontend/m3-engine.md.

Verification using the project virtualenv: 122 tests passed; ruff check . clean;
manage.py check clean; makemigrations --check --dry-run reports no changes.
The rendered-controls integration test seeds Market Race and plays through the
HTTP endpoint to a 10-VP win. Includes full/HX start and table responses, stale
version rejection without duplicate events, illegal/malformed commands, invalid
start input/design, board/unplaced pieces, winner, escaping and enforced CSRF.

Known gaps / integration:
- Interactive browser smoke test remains for the orchestrator. No development
  database was modified: apply migrations and run manage.py seed_example before
  browser acceptance. The test suite seeds an isolated test database.
- Local hot-seat play exposes the active hand to whoever is at the screen; no
  authentication/seat ownership policy was specified.
- Hex/graph boards retain coordinate-grid presentation, as in the editor; no
  connector drawing is added.
- The earlier m2 note saying play-test UI is absent is superseded by this update.
  Backend semantic validation now handles start-time engine rules.
- No backend changes requested.
