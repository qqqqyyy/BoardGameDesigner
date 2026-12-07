# m5-game-files: Portable designs and atomic imports

## A file is a public contract

`games/gamefile.py` defines the `boardgame-designer/1` format with explicit
field lists. Django models contain more information than a portable design:
primary keys, timestamps, ownership, and relationships to play-test sessions.
Exporting a model's entire internal dictionary would expose implementation
details and make a later model change silently change the file format. Our
allowlist exports only the design fields described in the specification. The
same allowlist controls writes, so extra input fields cannot assign an owner
or choose a database ID.

Django relationships normally use primary keys. Those keys may change when a
game is deleted and recreated, or when a file moves to another database. Deck
entries therefore refer to card names, and phase membership refers to action
keys. Effect references also need translation: piece templates use names and
board locations use `Board name:space-key`. Import creates the referenced rows
first, then translates these names into the IDs used by the existing engine.
The engine remains independent of Django and does not need to understand files.

## Validation before persistence

Calling Django's `save()` does not automatically run `full_clean()`. An importer
must therefore deliberately validate its input. It also cannot validate foreign
keys against rows that have not been created yet. `_Validator` reuses Django
field validators for lengths, slug syntax, choices, and numeric limits, while
checking references against in-memory maps of the incoming document.

JSON already carries types, unlike HTML form submissions. We reject a string
where an integer is required instead of relying on Django's form-style
coercion. We also distinguish booleans from integers, although Python treats
`bool` as a subclass of `int`. Attribute definitions reuse the existing schema
validation, and effects reuse the pure engine's semantic validator.

Errors accumulate in `GameFileError.problems`; each structural error includes
its location. Safe placeholders let validation continue after an invalid field,
so a bad name does not hide a bad effect on the same card. These placeholders
are never saved. The frontend can display the problem list without parsing an
exception string. A valid draft need not have playable phases; `validate_game`
remains the separate gate for starting a play-test.

Duplicate detection must not discard rows before semantic validation. The
importer passes every card and action to `games/engine/validation.py`, while
keeping name/key maps for resolving references. Thus an invalid effect or
action parameter in an earlier duplicate is still reported alongside the
duplicate error. The engine validator remains pure Python.

Parsing JSON successfully does not guarantee that recursive copying will
succeed: copying uses a different amount of Python stack space. The service
converts `RecursionError` during copying or validation into `GameFileError`
before opening its write transaction. Django's upload view can display that
ordinary problem list, and replacement leaves the old game and sessions intact.
Regression tests cover both direct service calls and multipart requests,
including the HTMX partial response.

## Transactions and replacement

After validation, `import_game` enters `transaction.atomic()`. With replacement
enabled, Django cascades deletion through the old design and its sessions,
then creates the new design and many-to-many phase memberships. Any exception
rolls back the entire transaction, including those deletions. An integrity
error is caught outside the atomic block, after Django has restored a usable
transaction state, and converted to a domain error.

`games/tests/test_gamefile.py` verifies this by forcing a persistence failure
after deletion and checking that the original session survives. Other tests
export, delete, import, and re-export a design with changed primary keys. The
management commands use the same service functions, giving command-line and
future HTTP callers the same validation and transaction behavior.
