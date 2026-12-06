# m2-design-model: Django forms and an HTMX editor

The frontend now turns the domain models into a working design editor. Its main
boundary is deliberately simple: `designer/forms.py` describes editable input,
`designer/views.py` translates HTTP requests, and `games.services` performs every
persistent change. The UI can read related models, but it never calls a model's
`save()`, `delete()`, or a many-to-many manager's `set()` itself.

## ModelForms without automatic persistence

A Django ModelForm combines field conversion, model validation, and error
presentation. Explicit `Meta.fields` lists are important: adding a sensitive
field to a model later must not silently make it editable. Parent relationships
are omitted from forms. Instead, the view finds the game, deck, or board through
the URL and binds that parent to a new instance before constructing the form.
This also lets `model.clean()` find the correct attribute schema during validation.

After `is_valid()`, `save(commit=False)` builds the model instance without writing
SQL. `save_form()` then passes it to `services.save_design()`. Phases need special
handling because their allowed actions are a many-to-many relation: the service
receives `cleaned_data['allowed_actions']` explicitly instead of the view calling
`save_m2m()`. Related-choice querysets are restricted to the current game or board,
so a forged card/action/space identifier cannot cross that boundary.

## Data-driven attributes

`AttributeValuesForm` reads AttributeDefinition rows and creates one typed field
per schema key. Integer fields convert browser strings to integers; boolean
selects preserve false as a real value while also allowing an unset value.
Choice fields present the schema's permitted strings. The form assembles those
values into the model's attributes dictionary and calls the backend's
`validate_attributes()` helper. Keeping the helper authoritative avoids a second,
slightly different schema implementation in the frontend. Defaults are applied
by that helper. Raw submitted attributes JSON is not the editable source of truth.

## Full documents and fragments

`respond()` selects a partial for HX-Request and otherwise wraps the same partial
in `templates/designer/page.html`. Its Vary header tells HTTP caches that those
responses differ. Tabs replace `#editor`; row Edit links replace their own row
with `row_form.html`, and a successful save returns the display row. Parent and
space changes refresh the editor when dependent lists or board cells must also
change. Normal forms keep action/method attributes, so navigation and submission
also work without HTMX. Invalid forms return visible error markup with status
200, which HTMX swaps using its default response handling.

The board grid submits coordinates through POST; the server checks bounds and
uses services to create or remove spaces. Required space attributes can prevent
a bare toggle, so the response explains the problem and offers the space form.
Phase reordering uses one transaction and service saves to normalize tied order
values. CSRF protection comes from both ordinary form tokens and the shared
HTMX header in `templates/base.html`.

`designer/tests.py` exercises full pages, fragments, typed card attributes,
related-object restrictions, CSRF enforcement, board toggles, phase actions and
ordering, duplicate validation, and authoring a complete small design via HTTP.
These tests check both the rendered response and persisted domain data.

## Review: validation and routing state

ModelForm validation mutates its instance even when it fails. The overview view
now passes a deep copy into the form and retains the persisted game for routing
until saving succeeds. Bound form data still displays the attempted slug, but
navigation and resubmission cannot accidentally target another game. HTMX slug
changes return HTTP 200 with HX-Redirect: a browser follows a 302 before HTMX
can process that header. Ordinary submissions retain their 302 redirect.

Schema edits can also leave stored JSON incompatible with a new field type.
Boolean fields now show an unset selection and repair guidance instead of
crashing during construction. Opening the form does not change stored data;
normal validation and a service save apply the user's correction.

`GameForm.clean_slug()` also rejects `new`: Django resolves `/games/new/` to
the create view before considering the editor's slug route. A valid model slug
can therefore still be unusable as a UI address. Field-specific cleaning keeps
this routing rule in the frontend and attaches its error directly to the slug
input for both creation and editing. Normal and HTMX regression tests verify
that rejection never persists the attempted slug and preserves editor links.
