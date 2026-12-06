# m2-design-model: data, validation and the service boundary

Django models describe both database structure and the objects Python code uses.
In `games/models.py`, a GameDefinition owns the design through foreign keys.
The `related_name` on each foreign key gives a readable reverse query: for
example, `game.cards.all()` retrieves its CardTemplates, while `deck.entries`
retrieves the counts of cards in one deck. `on_delete=CASCADE` means deleting a
game removes its owned design rows. The nullable owner instead uses SET_NULL,
so deleting a user does not destroy game designs.

The abstract DesignModel supplies timestamps and a useful string representation
without creating another database table. Each concrete model receives its own
columns. The generated `games/migrations/0001_initial.py` records the schema so
another developer can reproduce it with `manage.py migrate`. Migrations should
be committed with the models: editing Python alone does not update a database.

Validation has two layers. Database constraints protect uniqueness and numeric
invariants even when someone bypasses our service. For example, a deck cannot
contain two entries for the same card, and a count cannot be zero. Model
`clean()` handles rules involving related objects or JSON, such as ensuring a
card belongs to the same game as its deck. Django does not automatically call
`full_clean()` from `save()`. Our `save_design()` service in `games/services.py`
therefore validates before saving inside a transaction. ModelForms also invoke
model validation, which lets the editor display errors beside the relevant
fields instead of receiving a database exception.

JSONField provides flexible storage but does not describe the shape of the
stored object. `games/attributes.py` supplies the missing schema: designers
create AttributeDefinitions, and cards, pieces and spaces validate against the
appropriate definitions. The helper returns a copy with missing defaults
filled in. An explicit false, zero or empty string is a valid default; None
means there is no default. Exact Python type checks matter because `True` is
also an instance of int. We want a boolean checkbox value to fail an integer
attribute check.

Many-to-many relations need special treatment. A phase must have a primary key
before Django can save its allowed actions. The frontend passes cleaned actions
to `save_design()` separately; the service validates their game ownership,
saves the phase and sets the relation in one transaction. It accepts empty
phases as drafts, while `validate_game()` reports that they are not ready to
play. The admin has equivalent form validation for this relation.

Finally, `compile_ruleset()` turns ORM objects into ordinary JSON-compatible
dictionaries and lists. String map keys survive a JSON round trip unchanged,
and copying nested JSON prevents later edits from mutating an existing
snapshot. Tests in `games/tests/test_design.py` use pytest-django's temporary
database to exercise these relationships, deliberately bypass validation to
prove database constraints, and verify the compiled snapshot remains detached.
