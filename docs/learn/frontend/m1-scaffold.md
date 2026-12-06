# Frontend scaffold: Django serves pages and fragments

This milestone adds a small, read-only home page. It deliberately does not query
game models: real game lists and creation belong to the next milestone. The UI
app translates HTTP requests into responses, while the domain app will own game
data and services. Future changes to game or session state must call
`games.services`, even when a Django ModelForm helps validate the input.

## URLs and views

`designer/urls.py` declares `app_name = "designer"` and names the empty route
`home`. Because `config.urls` includes this URL configuration at the root, the
public address is `/`. Templates use `{% url 'designer:home' %}` and tests use
`reverse("designer:home")`. These names keep links working if a URL path changes
later and prevent collisions with routes in another app.

`designer/views.py` uses Django's `render(request, template)` shortcut. Passing
the request gives templates request-aware context, including the CSRF token.
The `require_safe` decorator allows GET and HEAD; this page has no operation
that should accept POST. The view checks the `HX-Request` header to choose either
a complete page or a fragment. Its `Vary` response header tells caches that this
request header affects the representation, preventing a cached fragment from
being served as a whole page.

## Templates, assets, and CSRF

`templates/base.html` supplies the document shell, navigation, stylesheet, and
deferred HTMX script. Its `content` block is the extension point for pages.
`templates/designer/home.html` extends that shell and includes
`templates/designer/partials/home.html`. Both request paths therefore share the
same content without duplicating markup. HTMX requests receive only the partial,
so replacing content does not nest another document or repeat the navigation.

The base template puts the spec's `hx-headers` attribute on the body. HTMX
inherits it for descendant requests and sends Django's CSRF token in the
`X-CSRFToken` header. Django's CSRF middleware remains responsible for checking
unsafe requests; adding the header does not replace that protection. Rendering
the token also causes Django to set the corresponding CSRF cookie.

The `{% static %}` template tag resolves asset URLs through Django's static-file
configuration. HTMX 2.0.11 is stored in `static/vendor/htmx.min.js`, with its
license alongside it, so pages do not depend on a CDN. Plain CSS provides a
responsive container, readable empty state, focus indicators, and a skip link.

## Verification

`designer/tests.py` uses pytest-django's client fixture to exercise actual URL
resolution and template rendering. Tests cover the full page, static discovery,
rendered CSRF header and cookie, HTMX fragment, cache variation, and rejected
POST. No database marker is needed because the scaffold never accesses models.
The full suite passes alongside Ruff, Django system checks, and the migration
drift check.
