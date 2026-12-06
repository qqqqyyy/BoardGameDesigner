"""Frontend views will translate HTTP requests into domain service calls."""

from django.shortcuts import render
from django.utils.cache import patch_vary_headers
from django.views.decorators.http import require_safe


@require_safe
def home(request):
    """Render a page for navigation or just its content for an HTMX swap.

    Django's request-aware render supplies the CSRF token to the base template.
    Varying on HX-Request prevents caches from mixing fragments and full pages.
    No domain data is read or changed in this scaffold milestone.
    """
    template = (
        "designer/partials/home.html"
        if request.headers.get("HX-Request")
        else "designer/home.html"
    )
    response = render(request, template)
    patch_vary_headers(response, ["HX-Request"])
    return response
