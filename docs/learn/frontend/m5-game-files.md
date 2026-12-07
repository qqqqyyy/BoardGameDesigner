# m5-game-files: Django uploads and downloads

A game file represents many related database rows, so the import screen uses a
plain Django `Form`, not a `ModelForm`. In `designer/forms.py`, `GameImportForm`
declares a required file and an optional boolean. Django normalizes an unchecked
checkbox to `False`; the view passes that value directly to the service's
`replace` argument. The help text explains that replacement also removes the old
game's play-test sessions.

File uploads have two parts in Django: ordinary fields arrive in `request.POST`,
while uploaded files arrive in `request.FILES`. `game_import` in
`designer/views.py` binds both collections. The form in
`templates/designer/partials/import.html` declares
`enctype="multipart/form-data"` for browser submissions and
`hx-encoding="multipart/form-data"` for HTMX. Without multipart encoding, the
server would not receive the file contents. Both submission paths retain CSRF
protection through Django's middleware and the rendered token.

`clean_file()` decodes UTF-8, accepts an optional byte-order mark, and parses
JSON. Invalid encoding or JSON becomes a normal field error. The filename's
`.json` accept hint helps the file picker but is not trusted as validation.
The parsed value goes to `games.services.import_game`. That service owns schema
validation, related-row creation, and the replacement transaction. The view
catches `GameFileError` and passes every problem to a template list. Django
autoescaping protects messages even when they contain uploaded text. No frontend
code saves imported models directly.

Successful browser submissions follow POST/redirect/GET to the imported game's
editor, preventing refresh from repeating the upload. HTMX instead receives
HTTP 200 with `HX-Redirect`: browsers follow a 302 before HTMX can inspect its
headers. Failed imports remain HTTP 200 so the default HTMX swap renders errors.
The shared `respond()` helper selects a partial or full page and sets
`Vary: HX-Request` so caches distinguish them. After a failed upload, users must
select the file again because browsers do not repopulate file inputs.

Export uses `JsonResponse` with `Content-Disposition: attachment` and the slug
as the filename. Its links use ordinary navigation so browsers handle downloads.
Invalid designs instead receive an escaped error page or fragment. The export
service excludes sessions and converts internal references to portable names.
Static `/games/import/` routing precedes the slug route, and `GameForm` reserves
`import` alongside `new` to prevent unreachable editors.

`designer/test_game_files.py` creates fresh `SimpleUploadedFile` objects for
each request because file streams are consumed. Tests cover the reference
fixture, download headers, export/delete/import equality, replacement and failed
replacement, malformed files, complete escaped problem lists, CSRF, reserved
slugs, and full-page versus HTMX behavior. They exercise real services in an
isolated test database without changing the development database.
