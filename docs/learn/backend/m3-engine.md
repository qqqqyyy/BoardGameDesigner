# m3-engine: separating rules from persistence

The turn engine in `games/engine/` receives ordinary dictionaries and dataclasses.
It never asks Django for a model or a database connection. This makes the rules
 easy to test without setting up records and permits future command-line simulators.
`GameState.to_dict()` creates a detached snapshot; `apply_action()` works on a
copy, so a rejected action cannot partially change its caller's state. Effects
use a decorator registry: a string stored in JSON selects a Python handler
without embedding executable code in user data.

Random draws construct `random.Random` from the seed and a counter stored in
state. Each attempted draw increments that counter, even when its deck is empty.
We do not depend on the process's global random generator. Replay starts with
the same seed and seat names and applies recorded actions in sequence. Tests
compare both the final state and every action's emitted events.

`GameSession` in `games/models.py` keeps two JSON documents: frozen rules and
current state. Foreign keys connect the session to its original design, but
the engine never reads live design rows during play. Editing a card therefore
does not change a running session. The definition foreign key uses `PROTECT`
so deleting a design cannot silently remove its play history. Seat indices and
event sequence numbers have database uniqueness constraints; form validation
alone would not protect these invariants against simultaneous requests.

`games/services.py` is the persistence boundary. Starting a session creates its
snapshot and seats in one `transaction.atomic` block. Submitting an action locks
the session using `select_for_update()`, compares the submitted version, applies
the transition, and writes both state and an event. If event creation fails,
Django rolls the state update back too. A stale form gets `StaleSession`, which
the frontend can turn into a friendly notice without putting HTTP concepts in
the service.

SQLite does not implement row locks for `select_for_update()`. A conditional
version update provides an additional guard, and lock contention is translated
to a retryable domain error. Databases with row-lock support also serialize
access to that session. This is why the transaction and optimistic version
check both matter.

Finally, `session_view()` builds template data from the frozen snapshot. It
exposes the selected player's hand, opponents' hand counts, and public log
summaries. Raw replay events can contain card identities, so they are excluded
from that projection. The admin exposes session records as read-only audit
data because manual state edits would break replay. `seed_example` demonstrates
Django's management-command discovery and wraps sample creation in a transaction;
repeated runs preserve existing Market Race designs instead of overwriting edits.
