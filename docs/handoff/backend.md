# Backend handoff: m5-game-files

## Review fixes

- Semantic validation now checks every card/action input row, including
  duplicates, while reference lookup still uses name/key maps. Tests cover
  invalid effects in either duplicate position and invalid action cost, filter,
  boolean and draw parameters alongside duplicate errors.
- `import_game` converts recursion failures during copying/validation into
  `GameFileError` with a readable nesting problem before any database writes.
  A parsed document with an extra value 600 arrays deep is covered directly
  and through normal/HTMX multipart uploads. Failed replacement preserves the
  original design and play-test session.
- Public service signatures and URLs are unchanged. The pure engine validator
  now accepts optional `card_definitions` and `action_definitions` iterables
  for validation before duplicate rows are collapsed.
- Regression tests live in backend-owned `games/tests/test_gamefile.py`;
  no frontend changes were needed. No outstanding gaps for these two issues.

## Built

- `games/gamefile.py`: explicit versioned JSON export and validation-first,
  atomic import. All structural, field, attribute, reference and semantic
  problems accumulate before any writes. Errors include field/list context.
- `games.exceptions.GameFileError`: `.problems` is a list of strings;
  `str(error)` joins them with newlines.
- Commands: `manage.py import_game <path> [--replace]` and
  `manage.py export_game <slug> [-o <file>]`. Export stdout contains only JSON.
  Read/write/encoding/JSON/domain failures become Django `CommandError`.
- `games/tests/fixtures/market-race.json`, generated from `seed_example` in an
  isolated in-memory database. Its export matches the seeded design exactly.
- Tests for all required fields, malformed documents, schema/effect/reference
  validation, duplicates, CLI errors, conflict/replacement, rollback including
  sessions, and export/delete/import/export equality with changed database IDs.
- Learning note: `docs/learn/backend/m5-game-files.md`.

## Public contract and frontend integration

Import `export_game(game) -> dict` and
`import_game(data, *, replace=False) -> GameDefinition` from `games.services`.
Catch `GameFileError` from `games.exceptions` and render `.problems` as a list.
The service accepts an already parsed JSON object and has no HTTP/file IO.
The importer also safely rejects non-object JSON roots. Callers handle JSON
parse errors themselves. No backend URLs or model migrations were added.

Frontend work requested: implement the SPEC export download and import upload
routes, mapping the replace checkbox to `replace=True`. Reserve both `new`
and `import` in the editor's slug form (currently only `new` is reserved).
The importer rejects both because they collide with static application routes.

File references are card names, deck/action keys, piece-template names, and
`<board-name>:<space-key>` effect destinations. Export translates existing
engine IDs to these portable references; import translates back after creating
parents. Board and piece names, like card names, must be unique to make these
references unambiguous. The engine API and its stored reference conventions
are unchanged. The special effect values `self` and `chosen` are preserved.

Export excludes owner, IDs, timestamps, and sessions; import leaves owner null.
Unknown fields are ignored rather than mass-assigned. A valid incomplete draft
can round-trip; playability remains `validate_game`'s responsibility. Export
rejects invalid or ambiguous designs with `GameFileError` rather than producing
a file that cannot be imported. Explicitly absent attribute values stay absent
on disk even when the schema supplies a runtime default.

A slug conflict is an error unless replacement is requested. Replacement
cascades the old design and all its play-tests inside the same transaction as
creation, so a failed replacement restores everything. JSON key order does
not affect dict equality; exported array ordering follows saved creation order,
including many-to-many actions ordered by their action IDs.

## Verification and known gaps

Project virtualenv after review fixes: **269 tests passed**; `ruff check .` clean;
`manage.py check` clean; `makemigrations --check --dry-run`: no changes.
Tests execute both management commands, including fixture import, file/stdout
export, deletion and reimport. Development database was not modified.
No files outside backend ownership were changed.

Frontend HTTP routes and browser acceptance remain frontend/reviewer work.
The file-format spec does not spell out qualified effect locations; the named
convention above extends its no-database-IDs rule consistently. Existing invalid
editor drafts must be corrected before export. No new migrations are required.

---

# Backend handoff: m4-delete-game

## m4-delete-game update

Built the complete game deletion service and read-only count preview in
`games/services.py`. Changed `GameSession.definition` from PROTECT to CASCADE;
apply migration `0003_alter_gamesession_definition` with `manage.py migrate`.
All other owned foreign keys already cascade. User accounts remain intact.

Frontend contract (import from `games.services`):

- `game_deletion_counts(game) -> dict`: read-only preview for the confirmation GET.
- `delete_game(game) -> dict`: atomic deletion of the design and all active or
  finished sessions, seats and events. Returns actual deleted row counts.
- Both dictionaries always contain these integer keys, including zeros:
  `games`, `attributes`, `cards`, `decks`, `deck_entries`, `boards`, `spaces`,
  `space_links`, `pieces`, `actions`, `phases`, `allowed_actions`, `sessions`,
  `seats`, `events`. `allowed_actions` counts M2M associations; `deck_entries`
  counts entry rows, not the sum of their physical card quantities.
- Unsaved games raise `games.exceptions.InvalidGame`. A stale instance whose
  row is already deleted returns all zeros. Preview counts are a snapshot;
  deletion recollects current relationships and reports actual deletions.

Frontend integration requested: GET `/games/<slug>/delete/` should render the
preview; only a confirmed CSRF-protected POST should call `delete_game`, then
redirect to `/` with a success message. Add the game-list link. No HTTP routes
were changed by backend; that work belongs to the frontend engineer.

Verification: full suite **126 passed**; `.venv/Scripts/python.exe -m ruff check .`
clean; `manage.py check` clean; `makemigrations --check --dry-run` reports no
changes. Tests cover every owned model, active and finished sessions, exact
deduplicated counts, read-only preview, empty/stale/unsaved games, and unchanged
second-game rows and user accounts. Learning note:
`docs/learn/backend/m4-delete-game.md`.

Known gaps: frontend GET/POST behavior and browser acceptance require frontend
integration. Development database was not migrated. The preview uses Django's
deletion Collector API; keep these regression tests when upgrading Django.
No files outside backend ownership were changed.

## Previous milestone: m3-engine

## Built

- Pure dataclass engine, effect registry and all eight minimum effects; deterministic
  draws, concrete legal actions, phase/turn rotation, card execution/discard and wins.
- GameSession, Seat, GameEvent and migration 0002; read-only play audit admin.
- Frozen rules, transactional/versioned submissions, event logging and replay.
- Semantic effect/win validation at session start.
- Idempotent `manage.py seed_example`: Market Race, class/cost card attributes,
  shared decks, Draw/Main/End phases, gold, VP purchases and a 10-VP win.
- Learning note: docs/learn/backend/m3-engine.md.

## Frontend contract

Existing save_design, delete_design, validate_game and compile_ruleset remain.
Design snapshot maps and reverse relations remain unchanged from m2. No HTTP
routes were added; config continues mounting designer.urls.

Import from games.services:

- start_session(game, seat_names, seed=None): validates and freezes rules, creates
  version 0 and seats. Names must be nonblank strings up to 200 characters, within
  player limits. Optional seed is a signed 64-bit integer.
- legal_actions_for(session): returns {id, label, action} button rows. ID is
  canonical JSON; action is {key: str, seat_index: int, params: dict}.
- submit_action(session_id, action, expected_version): takes the parsed action
  dictionary and integer version; returns the refreshed session. Illegal/stale
  submissions do not append an event or increment the version.
- session_view(session, seat_index=None): template projection described below.

Exceptions in games.exceptions: InvalidGame, IllegalAction, StaleSession,
SessionNotFound. Serialize action dictionaries in escaped form fields and parse
on POST. Catch domain errors in views; services have no HTTP dependencies.

session_view returns:

- session_id, name, version, status, turn, active_seat, seat_index;
- phase: frozen phase object including name;
- players: {index, name, counters, hand_count, active};
- hand: selected seat's card objects with string id/name/text/attributes/effects;
- boards: frozen boards plus cells, each containing space fields, qualified
  location and pieces (id/template/owner/space); top-level pieces includes unplaced;
- decks: [{key, count}]; finished and winner (seat index or null);
- legal_actions: button rows, empty when finished or viewing a nonactive seat;
- recent_log: newest-first, up to 20 {seq, seat_index, label, created_at} entries.

Default seat is active seat for hot-seat play. Do not render raw state or event
payloads as public logs: they include card identities. Reverse relations are
session.seats ordered by index and session.events ordered by seq.

## Rules authoring details

Action params.cost optionally maps counters to nonnegative costs charged before
effects. play_card expands the hand; params.filter matches card attributes.
Card cost attributes are data; payments use explicit action costs. draw kind
uses params.deck/count (defaults: setup draw deck/1), then runs action effects.
Use custom for purely effect-driven draws. move_piece expands owned/neutral
pieces and destinations; params.any bypasses adjacency. Effects use qualified
space IDs `<board-id>:<space-key>` and string piece-template IDs. Grid adjacency
is orthogonal, hex is axial, graph links are undirected. Setup creates template
pieces unplaced; place_piece or any-enabled moves put pieces on a board.

Draws increment rng_counter even for empty decks. Empty draws are allowed and
there is no automatic reshuffle. Per-player decks use `<deck>:<seat>`.
Deck-empty wins require all instances empty; highest-counter ties choose the
lowest seat index. Cards without a discard deck go into the played zone.
End effects advance once after all effects; end_turn overrides end_phase.

Market Race Main offers Play, Work (+1 gold), Buy (2 gold for 1 VP), and Pass.
Work permits progress after cards run out. Pass Main and End to rotate. Buy
ten VP to finish. The simple example deliberately has no Main action limit.

## Verification and remaining integration

Virtualenv: 106 pytest tests passed; ruff check . clean; manage.py check clean;
makemigrations --check --dry-run reports no changes. Tests invoke seed_example
in the test database, play Market Race to a win, and replay every event with
exact state/event equality. Coverage includes rollback, uniqueness, stale and
illegal submissions, invalid rules, every effect, adjacency, deterministic JSON
round-trips and engine import purity.

Frontend request: implement /games/<slug>/playtest/, /sessions/<id>/ and
/sessions/<id>/act/ with this contract and HTMX stale notices. These routes were
absent from the supplied frontend handoff. Browser acceptance remains unverified
and requires frontend integration. No frontend-owned files or development DB
were edited. Apply migrations and run seed_example before browser use.
No authentication/seat ownership policy is specified: local hot-seat play.
Direct ORM writes can bypass the event contract; admin edits are disabled.
