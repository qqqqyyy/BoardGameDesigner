# Board Game Designer: Technical Spec

This is the shared source of truth for the backend agent, the frontend agent and
the reviewer. The orchestrator copies it into the project as `docs/SPEC.md`.
Agents read it and never edit it. A human changes it here, in `agent-team/spec/`.

## 1. What we are building

This is a web app for designing board games and play-testing them. A designer
defines a game's pieces (cards, boards, tokens, attributes) and its rules (how a
turn is split into phases and which actions are allowed in each phase). Then the
designer starts a play-test session where the engine enforces those rules.

The core idea is that most board games have the same shape:

```
Game ─ Turn (one per seat, in rotation)
         └─ Phase 1..n (e.g. Draw → Main → Combat → End)
               └─ Action 0..k (play a card, move a piece, draw, pass, custom)
                     └─ Effect 1..m (draw 2, gain 3 gold, move piece, end phase)
```

Card classes, board shapes and piece types are **data, not code**. Designers add
attributes such as `class`, `cost` or `power` through an attribute schema, and the
engine reads them generically.

## 2. Stack

| Concern | Choice |
|---|---|
| Language | Python 3.12+ |
| Web framework | Django 5.2 LTS or newer |
| Frontend | Django templates + HTMX (vendored in `static/vendor/htmx.min.js`), plain CSS, no JS build step |
| DB | SQLite in development (`db.sqlite3`, git-ignored) |
| Tests | pytest + pytest-django |
| Lint | ruff (config in `pyproject.toml`) |
| Virtualenv | `.venv/` in the project root, git-ignored |

## 3. Project layout and ownership

Every path has exactly one owner. The orchestrator **reverts** any change an
agent makes outside its own paths, so agents should not try.

```
boardgame-designer/
├── manage.py                 backend
├── requirements.txt          backend
├── pyproject.toml            backend   (ruff + pytest config)
├── .gitignore                backend
├── config/                   backend   (settings.py, urls.py, wsgi/asgi)
├── games/                    backend   (domain app: models, engine, services)
│   ├── models.py
│   ├── admin.py
│   ├── services.py           ← the ONLY write API the frontend may call
│   ├── engine/               ← pure Python, no Django imports
│   ├── management/commands/
│   ├── migrations/
│   └── tests/
├── designer/                 frontend  (UI app: views, forms, urls)
│   └── tests/
├── templates/                frontend
├── static/                   frontend
└── docs/
    ├── SPEC.md               orchestrator (read-only for agents)
    ├── handoff/backend.md    backend   (notes for frontend + reviewer)
    ├── handoff/frontend.md   frontend  (notes for backend + reviewer)
    ├── learn/backend/        backend   (Django learning notes, see §9)
    └── learn/frontend/       frontend
```

**The contract:** `designer` may import `games.models` to read data and build
ModelForms, and it calls `games.services` for anything that changes game state
or session state. `games` never imports `designer`. `config/urls.py` (backend)
mounts `designer.urls` at `""` and `admin/` at `admin/`.

## 4. Data model (`games/models.py`)

Every model gets `__str__` and `created_at`/`updated_at` where useful.

### Design-time models

| Model | Key fields | Notes |
|---|---|---|
| `GameDefinition` | `name`, `slug` (unique), `description`, `min_players`, `max_players`, `setup` (JSON), `win_conditions` (JSON list), `owner` (FK User, nullable) | Root of everything below. |
| `AttributeDefinition` | `game` FK, `applies_to` (`card`/`piece`/`space`/`player`), `key` (slug), `label`, `type` (`int`/`text`/`bool`/`choice`), `choices` (JSON list), `default` (JSON), `required` | Unique `(game, applies_to, key)`. This is how designers add "class", "cost", etc. |
| `CardTemplate` | `game` FK, `name`, `text`, `attributes` (JSON), `effects` (JSON list, see §6) | `clean()` validates `attributes` against the game's card `AttributeDefinition`s. |
| `DeckDefinition` | `game` FK, `key`, `name`, `scope` (`shared`/`per_player`), `role` (`draw`/`discard`/`market`/`other`) | |
| `DeckEntry` | `deck` FK, `card` FK, `count` (≥1) | Unique `(deck, card)`. |
| `BoardDefinition` | `game` FK, `name`, `layout` (`grid`/`hex`/`graph`), `width`, `height` | One game can have 0..n boards. |
| `Space` | `board` FK, `key`, `label`, `x`, `y`, `attributes` (JSON) | Unique `(board, key)`. |
| `SpaceLink` | `board` FK, `a` FK Space, `b` FK Space | Adjacency for `graph` layout. Grid and hex adjacency is computed. |
| `PieceTemplate` | `game` FK, `name`, `attributes` (JSON), `owner_kind` (`player`/`neutral`), `count_per_player` | |
| `ActionDefinition` | `game` FK, `key`, `label`, `kind` (`play_card`/`move_piece`/`draw`/`pass`/`custom`), `params` (JSON), `effects` (JSON list) | Unique `(game, key)`. |
| `PhaseDefinition` | `game` FK, `order`, `name`, `allowed_actions` M2M `ActionDefinition`, `end_condition` (`on_pass`/`after_actions`), `max_actions` (nullable) | Ordered by `order`. |

`setup` example: `{"hand_size": 5, "draw_deck": "main", "counters": {"gold": 3, "vp": 0}}`
`win_conditions` example: `[{"type": "counter_at_least", "counter": "vp", "value": 10}, {"type": "deck_empty", "deck": "main", "winner": "highest", "counter": "vp"}]`

### Play-time models

| Model | Key fields | Notes |
|---|---|---|
| `GameSession` | `definition` FK, `ruleset` (JSON, frozen copy from `compile_ruleset`), `state` (JSON), `version` (int), `status` (`active`/`finished`), `seed` (int), `winner_seat` (nullable) | Freezing the ruleset means later edits to the design never break a running play-test. |
| `Seat` | `session` FK, `index`, `name`, `user` FK nullable | Unique `(session, index)`. |
| `GameEvent` | `session` FK, `seq`, `seat_index` (nullable), `action` (JSON), `events` (JSON list), `created_at` | Unique `(session, seq)`. This is an append-only log, so a session can be replayed from `seed` plus its actions. |

## 5. Turn engine (`games/engine/`)

This is **pure Python, with no Django imports**, so it can be tested without a
database. Plain dataclasses round-trip through `to_dict()`/`from_dict()`.

```
engine/
├── __init__.py      re-exports the public API below
├── state.py         GameState, PlayerState (dataclasses, JSON round-trip)
├── actions.py       Action dataclass, IllegalAction exception
├── effects.py       effect registry + handlers
├── rules.py         win-condition checks, adjacency helpers
└── engine.py        new_game, legal_actions, apply_action
```

Public API:

```python
new_game(ruleset: dict, seat_names: list[str], seed: int) -> GameState
legal_actions(ruleset: dict, state: GameState) -> list[Action]
apply_action(ruleset: dict, state: GameState, action: Action) -> tuple[GameState, list[dict]]
    # Never mutates its input. Raises IllegalAction. Returns the new state and the events it produced.
```

`GameState` holds `turn`, `active_seat`, `phase_index`, `actions_this_phase`,
`players` (a list of `PlayerState` with `hand`, `counters`, `zones`), `decks`
(deck key → list of card ids; per-player decks are keyed `"<deck>:<seat>"`),
`pieces` (piece id → `{template, owner, space}`), `rng_counter`, `finished` and `winner`.

Rules:
1. Randomness only comes from `random.Random(f"{seed}:{rng_counter}")`, and every draw increments `rng_counter`. The same seed and the same actions give the same game.
2. The active seat may only take actions listed in the current phase's `allowed_actions`. Choices with parameters (which card, which space) are expanded into concrete `Action`s by `legal_actions`.
3. A phase ends when the seat passes (`on_pass`) or after `max_actions` (`after_actions`). After the last phase, the turn passes to the next seat and `turn` increments.
4. Win conditions are checked after every action. When one is met, `finished=True` is set and `legal_actions` returns `[]`.

## 6. Effects

An effect is a dict such as `{"type": "draw", "deck": "main", "count": 2}`. Handlers are
registered with a decorator (`@effect("draw")`), so adding a new effect means adding one
function. The minimum set is:

| type | params |
|---|---|
| `draw` | `deck`, `count` |
| `discard` | `card` (`"self"` = the played card), `to` deck |
| `gain` | `counter`, `amount` (may be negative) |
| `set_counter` | `counter`, `value` |
| `move_piece` | `piece` (`"chosen"`), `to` (`"chosen"`, must be adjacent unless `"any": true`) |
| `place_piece` | `template`, `to` |
| `end_phase` | none |
| `end_turn` | none |

A `play_card` action moves the card from the hand, runs the card's own `effects`,
then the action's `effects`, then discards the card to the game's `discard` deck
if one exists.

## 7. Services (`games/services.py`): the frontend contract

```python
compile_ruleset(game: GameDefinition) -> dict        # JSON-serialisable snapshot of the whole design
validate_game(game: GameDefinition) -> list[str]     # human-readable problems; [] means playable
start_session(game, seat_names: list[str], seed: int | None = None) -> GameSession
legal_actions_for(session) -> list[dict]             # {"id", "label", "action": {...}} for buttons
submit_action(session_id: int, action: dict, expected_version: int) -> GameSession
    # transaction.atomic + select_for_update; raises StaleSession if the version changed,
    # IllegalAction if the engine refuses. Appends a GameEvent and bumps version.
session_view(session, seat_index: int | None = None) -> dict
    # template-ready dict: board grid, pieces, counters, own hand, other hands as counts, recent log
delete_game(game: GameDefinition) -> dict
    # Deletes the game and everything that belongs to it, including its play-test sessions
    # (GameSession/Seat/GameEvent). Returns counts per model, e.g. {"cards": 12, "sessions": 2}.
export_game(game: GameDefinition) -> dict
    # The whole design as a dict in the game file format (§11). Play-test sessions are not included.
import_game(data: dict, *, replace: bool = False) -> GameDefinition
    # Creates a game from a §11 dict inside transaction.atomic. It validates everything first and
    # raises GameFileError (with a list of human-readable problems) instead of partially importing.
    # If the slug already exists: raise GameFileError, or with replace=True delete the old game first.
    # export_game → import_game must round-trip: the re-exported dict equals the original.
```

Service functions raise domain exceptions (defined in `games/exceptions.py`),
never `Http404` or anything HTTP-related.

## 8. UI (`designer` app, Django templates + HTMX)

| URL | Page |
|---|---|
| `/` | Game list + "New game" |
| `/games/new/` | Create form |
| `/games/<slug>/` | Editor with tabs: Overview · Attributes · Cards · Decks · Boards · Pieces · Actions · Phases · Setup & win |
| `/games/<slug>/validate/` | HTMX partial listing `validate_game` problems |
| `/games/<slug>/playtest/` | Form for seat names, which starts a session |
| `/sessions/<id>/` | Play table: board, counters, hand, legal-action buttons, event log |
| `/sessions/<id>/act/` | POST (HTMX) → returns the re-rendered `#table` partial |
| `/games/<slug>/delete/` |	GET: confirmation page that shows what will be deleted (counts from a dry-run summary). POST: deletes, then redirects to / with a success message
| `/games/<slug>/export/` |	Downloads <slug>.json (the §11 format)
| `/games/import/` |	Upload a .json file. Shows GameFileError problems as a list, or redirects to the new game's editor. A "replace existing game" checkbox maps to replace=True

HTMX conventions:
- `<body hx-headers='{"X-CSRFToken": "{{ csrf_token }}"}'>` in `base.html`.
- Views check `request.headers.get("HX-Request")` and return a partial from `templates/designer/partials/` or the full page.
- Inline editing works like this: list rows are partials, "Edit" swaps a row for its form, and saving swaps it back.
- The board editor is a CSS grid. Clicking a cell toggles a `Space` (`hx-post`).
- The play view sends `expected_version` as a hidden field. On `StaleSession` it re-renders with a notice.

## 9. Code quality and learning notes

The human owner is learning Django with this project, so:
- Write docstrings that explain the *Django* reason as well as the logic, for example why `select_for_update`, why a `ModelForm` or why `related_name`.
- At the end of each milestone, each agent adds one short markdown file to its `docs/learn/<role>/` folder, named `<milestone-id>.md`. It explains the Django concepts it used in that milestone, with file references. Aim for 300–600 words.
- Tests come with the code: engine tests need no DB, model and service tests use `@pytest.mark.django_db`, and view tests use the Django test client, including the HTMX partial path (`HTTP_HX_REQUEST="true"`).
- `ruff check .` must be clean. Keep functions small, and don't use wildcard imports.

## 10. Definition of done (reviewer gate)

A milestone ships only when all of these hold:
1. `manage.py check`, `makemigrations --check --dry-run`, `pytest` and `ruff check .` all pass. The orchestrator runs them.
2. The reviewer finds no `blocker` or `major` issues. In particular, it checks contract violations (designer writing models directly for game or session state), engine purity (no `django` import under `games/engine/`), missing tests, broken HTMX flows, security (CSRF, `|safe` on user input, mass-assignment in forms) and that the milestone's acceptance criteria are met.

## 11. Game file format
A whole game design as one JSON document. It is used for import/export, backups, and by the
game analyst agent. Cards, actions and decks are referenced by their `key`/`name` within the file,
never by database ids.
```json
{
  "format": "boardgame-designer/1",
  "name": "Market Race",
  "slug": "market-race",
  "description": "…",
  "min_players": 2,
  "max_players": 4,
  "setup": {"hand_size": 5, "draw_deck": "main", "counters": {"gold": 3, "vp": 0}},
  "win_conditions": [{"type": "counter_at_least", "counter": "vp", "value": 10}],
  "attributes": [
    {"applies_to": "card", "key": "class", "label": "Class", "type": "choice",
     "choices": ["trade", "build"], "default": "trade", "required": true}
  ],
  "cards": [
    {"name": "Merchant", "text": "Gain 2 gold.", "attributes": {"class": "trade"},
     "effects": [{"type": "gain", "counter": "gold", "amount": 2}]}
  ],
  "decks": [
    {"key": "main", "name": "Market deck", "scope": "shared", "role": "draw",
     "cards": [{"card": "Merchant", "count": 6}]}
  ],
  "boards": [
    {"name": "Town", "layout": "grid", "width": 4, "height": 4,
     "spaces": [{"key": "a1", "label": "Square", "x": 0, "y": 0, "attributes": {}}],
     "links": [["a1", "a2"]]}
  ],
  "pieces": [{"name": "Wagon", "attributes": {}, "owner_kind": "player", "count_per_player": 1}],
  "actions": [
    {"key": "play", "label": "Play a card", "kind": "play_card", "params": {}, "effects": []},
    {"key": "pass", "label": "Pass", "kind": "pass", "params": {}, "effects": []}
  ],
  "phases": [
    {"order": 1, "name": "Main", "allowed_actions": ["play", "pass"],
     "end_condition": "on_pass", "max_actions": null}
  ]
}
```
Rules:
Every key in the example is required (use [] / {} / null when empty), except "description".
Card names are unique within a game, because decks refer to cards by name.
Values must satisfy the same validation as the editor: attribute types and choices, effect types
from §6, and actions in phases must exist. import_game reports every problem it finds, not just the first.
`games/tests/fixtures/market-race.json` is the reference example, and a test imports it.
