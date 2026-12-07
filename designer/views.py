"""HTTP adapters: scope reads to the URL game and delegate every write to services."""
import json
from copy import deepcopy

from django.contrib import messages
from django.core.exceptions import ValidationError
from django.db import transaction
from django.http import Http404, HttpResponse, HttpResponseBadRequest, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils.cache import patch_vary_headers
from django.views.decorators.http import require_http_methods, require_POST, require_safe

from games import models, services
from games.exceptions import (
    GameFileError,
    IllegalAction,
    InvalidGame,
    SessionNotFound,
    StaleSession,
)

from . import forms

TABS = [("overview", "Overview"), ("attributes", "Attributes"), ("cards", "Cards"),
        ("decks", "Decks"), ("boards", "Boards"), ("pieces", "Pieces"),
        ("actions", "Actions"), ("phases", "Phases"), ("setup", "Setup & win")]
EDITORS = {
    "attributes": (forms.AttributeForm, "attribute_definitions", "attributes"),
    "cards": (forms.CardForm, "cards", "cards"),
    "decks": (forms.DeckForm, "decks", "decks"),
    "entries": (forms.DeckEntryForm, "entries", "decks"),
    "boards": (forms.BoardForm, "boards", "boards"),
    "spaces": (forms.SpaceForm, "spaces", "boards"),
    "links": (forms.SpaceLinkForm, "links", "boards"),
    "pieces": (forms.PieceForm, "pieces", "pieces"),
    "actions": (forms.ActionForm, "actions", "actions"),
    "phases": (forms.PhaseForm, "phases", "phases"),
}


def respond(request, partial, context):
    """Vary on HX-Request so caches cannot serve fragments as complete documents."""
    context["partial"] = f"designer/partials/{partial}.html"
    response = render(request, context["partial"] if request.headers.get("HX-Request")
                      else "designer/page.html", context)
    patch_vary_headers(response, ["HX-Request"])
    return response


def save_form(form):
    """commit=False constructs an instance; the service owns SQL and phase M2M writes."""
    if not form.is_valid():
        return False
    try:
        kwargs = {}
        if isinstance(form, forms.PhaseForm):
            kwargs["allowed_actions"] = form.cleaned_data["allowed_actions"]
        services.save_design(form.save(commit=False), **kwargs)
    except ValidationError as exc:
        form.add_error(None, ValidationError(exc.messages))
        return False
    return True


@require_safe
def home(request):
    return respond(request, "home", {"games": models.GameDefinition.objects.order_by("name")})


@require_http_methods(["GET", "POST"])
def game_create(request):
    form = forms.GameForm(request.POST if request.method == "POST" else None)
    if request.method == "POST" and save_form(form):
        return redirect("designer:editor", slug=form.instance.slug)
    return respond(request, "create", {"form": form})


@require_http_methods(["GET", "POST"])
def game_import(request):
    """Bind multipart uploads and delegate all writes to the atomic import service.

    Failed forms render with HTTP 200 so HTMX swaps in the error list. Successful
    HTMX requests use HX-Redirect because browsers consume ordinary 302 headers.
    """
    form = forms.GameImportForm(
        request.POST if request.method == "POST" else None,
        request.FILES if request.method == "POST" else None)
    problems = []
    if request.method == "POST" and form.is_valid():
        try:
            game = services.import_game(form.cleaned_data["file"],
                                        replace=form.cleaned_data["replace"])
        except GameFileError as exc:
            problems = exc.problems
        else:
            url = reverse("designer:editor", args=[game.slug])
            if request.headers.get("HX-Request"):
                response = HttpResponse(headers={"HX-Redirect": url})
                patch_vary_headers(response, ["HX-Request"])
                return response
            return redirect(url)
    return respond(request, "import", {"form": form, "problems": problems})


@require_safe
def game_export(request, slug):
    """Use an attachment response so the browser downloads JSON instead of swapping it.

    Export links deliberately use ordinary navigation, even on HTMX fragments.
    Invalid drafts get an escaped problem list through the normal page adapter.
    """
    game = get_object_or_404(models.GameDefinition, slug=slug)
    try:
        data = services.export_game(game)
    except GameFileError as exc:
        return respond(request, "export_errors", {"game": game, "problems": exc.problems})
    return JsonResponse(data, json_dumps_params={"indent": 2}, headers={
        "Content-Disposition": f'attachment; filename="{game.slug}.json"',
    })


@require_http_methods(["GET", "POST"])
def game_delete(request, slug):
    """Preview on GET; delegate deletion only after a CSRF-protected POST.

    Django messages survive the redirect, and POST/redirect/GET prevents a
    refresh from repeating the mutation. HTMX needs HX-Redirect on a 200 because
    browsers follow 302 responses before HTMX can inspect their headers.
    """
    game = get_object_or_404(models.GameDefinition, slug=slug)
    if request.method == "POST":
        name = game.name
        services.delete_game(game)
        messages.success(request, f'Game "{name}" and its play-test sessions were deleted.')
        if request.headers.get("HX-Request"):
            response = HttpResponse(headers={"HX-Redirect": reverse("designer:home")})
            patch_vary_headers(response, ["HX-Request"])
            return response
        return redirect("designer:home")
    counts = services.game_deletion_counts(game)
    labels = {
        "games": "Games", "attributes": "Attributes", "cards": "Cards",
        "decks": "Decks", "deck_entries": "Deck entries", "boards": "Boards",
        "spaces": "Spaces", "space_links": "Space links", "pieces": "Piece templates",
        "actions": "Actions", "phases": "Phases", "allowed_actions": "Phase/action links",
        "sessions": "Play-test sessions", "seats": "Seats", "events": "Session events",
    }
    return respond(request, "delete", {
        "game": game, "counts": counts,
        "deletion_rows": [(labels[key], count) for key, count in counts.items()],
    })


def collection(game, kind, parent_id=None):
    """Nested parent lookup prevents cross-game writes even with forged URLs."""
    if kind not in EDITORS:
        raise Http404
    form_class, relation, tab = EDITORS[kind]
    parent, parent_field = game, "game"
    if kind in ("entries", "spaces", "links"):
        try:
            parent_id = int(parent_id)
        except (TypeError, ValueError) as exc:
            raise Http404("A valid parent ID is required.") from exc
    if kind == "entries":
        parent = get_object_or_404(game.decks, pk=parent_id)
        parent_field = "deck"
    elif kind in ("spaces", "links"):
        parent = get_object_or_404(game.boards, pk=parent_id)
        parent_field = "board"
    queryset = getattr(parent, relation).all()
    instance = form_class._meta.model(**{parent_field: parent})
    url = reverse("designer:items", args=[game.slug, kind])
    if parent != game:
        url += f"?parent={parent.pk}"
    return {"game": game, "kind": kind, "tab": tab, "parent": parent,
            "parent_id": parent.pk if parent != game else "", "queryset": queryset,
            "form_class": form_class, "instance": instance, "url": url,
            "section_id": f"collection-{kind}-{parent.pk}"}


def row_context(section, obj):
    """Template dictionaries keep routing and display decisions out of HTML."""
    url = reverse("designer:item", args=[section["game"].slug, section["kind"], obj.pk])
    if section["parent_id"]:
        url += f'?parent={section["parent_id"]}'
    details = []
    for field in obj._meta.fields:
        if field.name not in ("id", "game", "board", "deck", "created_at", "updated_at"):
            details.append((field.verbose_name, getattr(obj, field.name)))
    if section["kind"] == "phases":
        details.append(("allowed actions", ", ".join(str(a) for a in obj.allowed_actions.all())))
    return {**section, "obj": obj, "item_url": url,
            "row_id": f'row-{section["kind"]}-{obj.pk}', "details": details}


def populate(section, form=None):
    return {**section, "rows": [row_context(section, obj) for obj in section["queryset"]],
            "form": form if form is not None else section["form_class"](
                instance=section["instance"], game=section["game"],
                auto_id=f'id_{section["section_id"]}_%s')}


def editor_context(game, tab, *, section_override=None, form=None, notice=""):
    if tab not in dict(TABS):
        raise Http404
    context = {"game": game, "tab": tab, "tabs": TABS, "notice": notice}
    if tab in ("overview", "setup"):
        context["form"] = form if form is not None else (
            forms.GameForm if tab == "overview" else forms.SetupForm)(instance=game)
    else:
        section = collection(game, tab)
        context["section"] = section_override or populate(section)
        if tab == "decks":
            context["children"] = [populate(collection(game, "entries", d.pk))
                                   for d in game.decks.all()]
        if tab == "boards":
            context["boards"] = [board_context(game, b) for b in game.boards.all()]
    return context


def board_context(game, board, notice=""):
    occupied = {(s.x, s.y): s for s in board.spaces.all()}
    # Large designs remain editable through the space list without enormous HTML grids.
    cells = [] if board.width * board.height > 2500 else [
        {"x": x, "y": y, "space": occupied.get((x, y))}
        for y in range(board.height) for x in range(board.width)]
    return {"game": game, "board": board, "cells": cells, "notice": notice,
            "spaces": populate(collection(game, "spaces", board.pk)),
            "links": populate(collection(game, "links", board.pk))}


@require_http_methods(["GET", "POST"])
def editor(request, slug):
    """Keep routing separate: ModelForm validation mutates even invalid instances."""
    game = get_object_or_404(models.GameDefinition, slug=slug)
    tab = request.GET.get("tab", "overview")
    form, notice = None, ""
    if request.method == "POST":
        if tab not in ("overview", "setup"):
            return HttpResponseBadRequest("Use the item endpoint for this tab.")
        form = (forms.GameForm if tab == "overview" else forms.SetupForm)(
            request.POST, instance=deepcopy(game))
        if save_form(form):
            game = form.instance
            # A changed slug must also update the browser's location and every tab link.
            if request.headers.get("HX-Request") and slug != game.slug:
                # Browsers follow 302s before HTMX can read their response headers.
                response = HttpResponse()
                response["HX-Redirect"] = reverse("designer:editor", args=[game.slug])
                patch_vary_headers(response, ["HX-Request"])
                return response
            if not request.headers.get("HX-Request"):
                return redirect(f'{reverse("designer:editor", args=[game.slug])}?tab={tab}')
            notice = "Saved."
    return respond(request, "editor", editor_context(game, tab, form=form, notice=notice))


def collection_response(request, section, form=None):
    content = populate(section, form)
    if request.headers.get("HX-Request"):
        return respond(request, "collection", content)
    if section["kind"] in ("entries", "spaces", "links"):
        return respond(request, "collection", content)
    return respond(request, "editor", editor_context(
        section["game"], section["tab"], section_override=content))


@require_http_methods(["GET", "POST"])
def items(request, slug, kind):
    game = get_object_or_404(models.GameDefinition, slug=slug)
    section = collection(game, kind, request.GET.get("parent"))
    form = section["form_class"](request.POST if request.method == "POST" else None,
                                 instance=section["instance"], game=game)
    if request.method == "POST" and save_form(form):
        if not request.headers.get("HX-Request"):
            return redirect(f'{reverse("designer:editor", args=[slug])}?tab={section["tab"]}')
        # Refresh the entire editor for parents so newly added nested editors appear.
        if kind in ("boards", "decks", "spaces"):
            response = respond(request, "editor", editor_context(game, section["tab"]))
            response["HX-Retarget"] = "#editor"
            return response
        form = None
    return collection_response(request, section, form)


@require_http_methods(["GET", "POST"])
def item(request, slug, kind, pk):
    game = get_object_or_404(models.GameDefinition, slug=slug)
    section = collection(game, kind, request.GET.get("parent"))
    obj = get_object_or_404(section["queryset"], pk=pk)
    action = request.POST.get("operation")
    if request.method == "POST" and action == "delete":
        services.delete_design(obj)
        return refresh_editor(request, game, section["tab"])
    if request.method == "POST" and action in ("up", "down") and kind == "phases":
        # Reindexing handles tied orders; one transaction prevents a half-reordered list.
        with transaction.atomic():
            phases = list(game.phases.select_for_update())
            index = next(i for i, phase in enumerate(phases) if phase.pk == obj.pk)
            other = index + (-1 if action == "up" else 1)
            if 0 <= other < len(phases):
                phases[index], phases[other] = phases[other], phases[index]
                for order, phase in enumerate(phases):
                    phase.order = order
                    services.save_design(phase)
        return refresh_editor(request, game, "phases")
    context = row_context(section, obj)
    form = section["form_class"](request.POST if request.method == "POST" else None,
                                 instance=obj, game=game)
    if request.method == "POST" and save_form(form):
        if kind in ("boards", "spaces", "decks"):
            return refresh_editor(request, game, section["tab"])
        if request.headers.get("HX-Request"):
            return respond(request, "row", row_context(section, obj))
        return refresh_editor(request, game, section["tab"])
    context["form"] = form
    return respond(request, "row_form", context)


def refresh_editor(request, game, tab):
    if not request.headers.get("HX-Request"):
        return redirect(f'{reverse("designer:editor", args=[game.slug])}?tab={tab}')
    response = respond(request, "editor", editor_context(game, tab))
    response["HX-Retarget"] = "#editor"
    response["HX-Reswap"] = "outerHTML"
    return response


@require_POST
def toggle_space(request, slug, pk):
    game = get_object_or_404(models.GameDefinition, slug=slug)
    board = get_object_or_404(game.boards, pk=pk)
    try:
        x, y = int(request.POST.get("x", "")), int(request.POST.get("y", ""))
    except ValueError:
        return HttpResponseBadRequest("Coordinates must be integers.")
    if not (0 <= x < board.width and 0 <= y < board.height):
        return HttpResponseBadRequest("Cell is outside the board.")
    notice = ""
    try:
        with transaction.atomic():
            spaces = list(board.spaces.filter(x=x, y=y))
            if spaces:
                for space in spaces:
                    services.delete_design(space)
            else:
                services.save_design(models.Space(board=board, key=f"cell-{x}-{y}", x=x, y=y))
    except ValidationError as exc:
        notice = " ".join(exc.messages) + " Add a space with the form below to provide attributes."
    if request.headers.get("HX-Request"):
        return respond(request, "board", board_context(game, board, notice))
    return respond(request, "editor", editor_context(game, "boards", notice=notice))


@require_safe
def validate(request, slug):
    game = get_object_or_404(models.GameDefinition, slug=slug)
    return respond(request, "validation", {"game": game, "problems": services.validate_game(game)})


@require_http_methods(["GET", "POST"])
def playtest(request, slug):
    """Use POST/redirect/GET so refreshing the table never creates another session."""
    game = get_object_or_404(models.GameDefinition, slug=slug)
    form = forms.PlaytestForm(request.POST if request.method == "POST" else None, game=game)
    if request.method == "POST" and form.is_valid():
        try:
            session = services.start_session(game, **form.cleaned_data)
        except InvalidGame as exc:
            form.add_error(None, str(exc))
        else:
            url = reverse("designer:session", args=[session.pk])
            if request.headers.get("HX-Request"):
                response = HttpResponse(headers={"HX-Redirect": url})
                patch_vary_headers(response, ["HX-Request"])
                return response
            return redirect(url)
    return respond(request, "playtest", {"game": game, "form": form})


def table_response(request, session, notice=""):
    """Render the service projection, never raw state containing other hands.

    Escaped hidden inputs carry JSON through ordinary forms and HTMX alike.
    Every response replaces the whole table, keeping buttons and version together.
    """
    table = services.session_view(session)
    for button in table["legal_actions"]:
        button["json"] = json.dumps(button["action"])
    names = {player["index"]: player["name"] for player in table["players"]}
    table["active_name"] = names.get(table["active_seat"])
    table["winner_name"] = names.get(table["winner"])
    for event in table["recent_log"]:
        event["seat_name"] = names.get(event["seat_index"], "System")
    for piece in table["pieces"].values():
        piece["name"] = session.ruleset["pieces"][piece["template"]]["name"]
        piece["owner_name"] = names.get(piece["owner"], "Neutral")
    for board in table["boards"]:
        for cell in board["cells"]:
            cell["column"], cell["row"] = cell["x"] + 1, cell["y"] + 1
            for piece in cell["pieces"]:
                piece["name"] = session.ruleset["pieces"][piece["template"]]["name"]
                piece["owner_name"] = names.get(piece["owner"], "Neutral")
    return respond(request, "table", {"table": table, "notice": notice})


@require_safe
def session_table(request, pk):
    """GET only reads a session; active-seat selection supports local hot-seat play."""
    return table_response(request, get_object_or_404(models.GameSession, pk=pk))


@require_POST
def session_act(request, pk):
    """Return HTTP 200 on domain conflicts so HTMX swaps in a fresh table and notice."""
    session = get_object_or_404(models.GameSession, pk=pk)
    form = forms.SessionActionForm(request.POST)
    notice = ""
    if not form.is_valid():
        notice = "Invalid action submission. Choose an action from the refreshed table."
    else:
        try:
            session = services.submit_action(pk, **form.cleaned_data)
        except StaleSession:
            notice = "This table was out of date. It has been refreshed; choose your action again."
        except IllegalAction as exc:
            notice = f"That action is not legal: {exc}"
        except SessionNotFound as exc:
            raise Http404(str(exc)) from exc
    if notice:
        session = get_object_or_404(models.GameSession, pk=pk)
    return table_response(request, session, notice)
