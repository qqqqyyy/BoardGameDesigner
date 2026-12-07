# m4-delete-game: confirming destructive requests

The delete flow separates Django's HTTP handling from domain operations.
`designer/urls.py` names `/games/<slug>/delete/` as `designer:game_delete`.
Templates use Django's `url` tag, so the game list, Overview tab, and confirmation
form share a destination without duplicating route strings. `get_object_or_404()`
in `designer/views.py` resolves the slug before previewing or deleting. Missing
games produce HTTP 404 for both GET and POST.

## GET reads; POST changes state

`game_delete()` uses `require_http_methods(["GET", "POST"])` to make accepted
methods explicit. GET calls `games.services.game_deletion_counts()` and renders
the confirmation. Visiting a link must be safe: refreshing or bookmarking the
page cannot delete anything. Counts cover design records, sessions, seats, event
history, and phase/action associations. They describe the current database
snapshot; the service collects relationships again when deletion actually occurs.

POST calls `games.services.delete_game()`. The view never calls a model's
`delete()` method or implements cascades itself. The backend owns atomicity and
relationships while the frontend owns request handling. The form in
`templates/designer/partials/delete.html` includes `{% csrf_token %}`. Django's
CSRF middleware checks this token before executing the view, protecting the
operation from forged cross-site requests. Cancel is an ordinary editor link.

## Redirects, messages, and fragments

After deletion, `messages.success()` stores a notification that survives the
redirect to `/`. `templates/base.html` iterates those messages, displaying and
consuming them. Django escapes the game name in the notification and confirmation
heading, so user-authored text never becomes executable HTML. POST/redirect/GET
also means refreshing the resulting list does not repeat the POST.

The shared `respond()` helper renders a fragment for `HX-Request` and a complete
document otherwise, adding `Vary: HX-Request` for caches. Delete navigation uses
ordinary links and the confirmation uses a normal form. If an HTMX client submits
directly, HTTP 200 with `HX-Redirect: /` lets HTMX navigate to the full list.
Browsers follow ordinary 302 responses before HTMX can inspect their headers.
Normal POST requests therefore receive 302; HTMX requests use the header.

## Testing the boundary

`designer/test_delete_game.py` exercises real services through Django's test
client. Database snapshots prove GET changes nothing and deletion preserves all
rows belonging to another game. Fixtures include active and finished sessions
plus events. Tests check counts, navigation, missing slugs, HTMX, messages,
escaping, and unsupported methods. The default client skips CSRF enforcement,
so `Client(enforce_csrf_checks=True)` verifies rejected tokenless requests and
successful submissions with the rendered token.
