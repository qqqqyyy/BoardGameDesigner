"""Admin inlines expose natural parent/child editing for the design schema."""
from typing import ClassVar

from django import forms
from django.contrib import admin

from . import models


class AttributeInline(admin.TabularInline):
    model = models.AttributeDefinition
    extra = 0


class DeckEntryInline(admin.TabularInline):
    model = models.DeckEntry
    extra = 0


class SpaceInline(admin.TabularInline):
    model = models.Space
    extra = 0


class SpaceLinkInline(admin.TabularInline):
    model = models.SpaceLink
    extra = 0


@admin.register(models.GameDefinition)
class GameAdmin(admin.ModelAdmin):
    list_display = ("name", "slug", "min_players", "max_players")
    prepopulated_fields: ClassVar = {"slug": ("name",)}
    search_fields = ("name", "description")
    inlines = (AttributeInline,)


@admin.register(models.DeckDefinition)
class DeckAdmin(admin.ModelAdmin):
    list_display = ("name", "game", "scope", "role")
    inlines = (DeckEntryInline,)


@admin.register(models.BoardDefinition)
class BoardAdmin(admin.ModelAdmin):
    inlines = (SpaceInline, SpaceLinkInline)


class PhaseAdminForm(forms.ModelForm):
    """M2M values live on the form until save, so validate their ownership here."""

    class Meta:
        model = models.PhaseDefinition
        fields = "__all__"

    def clean(self):
        data = super().clean()
        game = data.get("game")
        if game and any(a.game_id != game.pk for a in data.get("allowed_actions", [])):
            self.add_error("allowed_actions", "Actions must belong to the phase's game.")
        return data


@admin.register(models.PhaseDefinition)
class PhaseAdmin(admin.ModelAdmin):
    form = PhaseAdminForm
    filter_horizontal = ("allowed_actions",)
    list_display = ("name", "game", "order", "end_condition")


for model in (models.AttributeDefinition, models.CardTemplate, models.DeckEntry,
              models.Space, models.SpaceLink, models.PieceTemplate, models.ActionDefinition):
    admin.site.register(model)


@admin.register(models.GameSession, models.Seat, models.GameEvent)
class PlayAuditAdmin(admin.ModelAdmin):
    """Play rows are read-only: admin edits would invalidate deterministic replay."""

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False

