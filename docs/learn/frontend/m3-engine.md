# m3-engine: Django views around a turn engine

The play-test UI is an HTTP adapter around `games.services`. The engine owns the
rules; Django views translate a browser request into a service command and turn
the resulting projection into HTML. This keeps the same game logic available to
other callers without teaching the engine about request headers or templates.

## Forms are command validation

`designer/forms.py` adds `PlaytestForm`, a plain Django `Form`. A `ModelForm` would
be misleading here: starting a session creates a frozen ruleset, state, seats,
and other values that users should not edit directly. The form accepts only seat
names and an optional signed 64-bit seed. Its cleaning method splits names into
turn order and checks the game's player limits. The view passes cleaned values
to `services.start_session`; it never calls a session model's `save()`.

`SessionActionForm` similarly converts the submitted JSON into a dictionary and
the expected version into an integer. These checks establish input shape, not
permission to take an action. The service still checks the action against the
engine's current legal choices. Hidden HTML fields are editable by a client and
must never be treated as trusted authorization.

## One table, two response shapes

The `respond` helper in `designer/views.py` chooses a partial for `HX-Request`
and a complete document for ordinary requests. `Vary: HX-Request` tells caches
that these are different representations. The new table template lives at
`templates/designer/partials/table.html`. Each action form submits escaped JSON
and `expected_version`, targets `#table`, and replaces it with `outerHTML`.
Replacing the entire table keeps counters, hand, event log, and available actions
consistent with the new version. Ordinary HTML forms work without JavaScript.

Starting a session uses a redirect to its canonical table URL. With HTMX, the
view uses `HX-Redirect` on a 200 response because browser handling of an ordinary
302 would hide that response from HTMX. Invalid start forms stay on the form and
show Django's field or non-field errors.

## Conflicts are expected interaction

Two tabs can display the same session version. After one submits an action, the
other has an obsolete form. `session_act` catches `StaleSession`, reads the
session again, and returns an inline notice with fresh controls. It deliberately
returns 200 so HTMX's default response handling swaps the content. Illegal and
malformed actions also produce a usable table without writing state. The
service remains responsible for transaction boundaries and version comparisons.

## Presentation and verification

`table_response` uses `services.session_view`, which exposes the active seat's
hand and other seats' hand counts. It does not render raw state or event payloads.
Names and action JSON retain Django's automatic HTML escaping, and both normal
forms and HTMX requests use Django's CSRF protection. Board cells use CSS grid
coordinates; piece labels come from the session's frozen rules rather than the
editable design.

`designer/test_playtest.py` uses Django's test client and the seeded example.
One integration test extracts the actual hidden fields from rendered forms and
posts only those choices until Market Race finishes. Other tests cover fragment
and full-page responses, stale versions, invalid commands, validation errors,
board rendering, escaping, and enforced CSRF. These HTTP tests verify the server
contract but do not substitute for an interactive browser smoke test.
