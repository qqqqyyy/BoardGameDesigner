"""Check project wiring without creating a database."""

from django.apps import apps
from django.conf import settings


def test_settings_load():
    """pytest-django loads settings and populates Django's app registry for us.

    No database marker is needed: configuration and app discovery do not query
    models. Checking these paths catches integration mistakes before view work.
    """
    assert settings.SETTINGS_MODULE == "config.settings"
    assert apps.is_installed("games")
    assert apps.is_installed("designer")
    assert settings.TEMPLATES[0]["DIRS"] == [settings.BASE_DIR / "templates"]
    assert settings.STATICFILES_DIRS == [settings.BASE_DIR / "static"]
