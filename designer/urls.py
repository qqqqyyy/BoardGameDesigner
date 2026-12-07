"""Namespaced UI routes mounted at the project root by config.urls."""
from django.urls import path

from designer import views

app_name = "designer"
urlpatterns = [
    path("", views.home, name="home"),
    path("games/new/", views.game_create, name="game_create"),
    path("games/import/", views.game_import, name="game_import"),
    path("games/<slug:slug>/", views.editor, name="editor"),
    path("games/<slug:slug>/export/", views.game_export, name="game_export"),
    path("games/<slug:slug>/delete/", views.game_delete, name="game_delete"),
    path("games/<slug:slug>/validate/", views.validate, name="validate"),
    path("games/<slug:slug>/playtest/", views.playtest, name="playtest"),
    path("sessions/<int:pk>/", views.session_table, name="session"),
    path("sessions/<int:pk>/act/", views.session_act, name="session_act"),
    path("games/<slug:slug>/items/<str:kind>/", views.items, name="items"),
    path("games/<slug:slug>/items/<str:kind>/<int:pk>/", views.item, name="item"),
    path("games/<slug:slug>/boards/<int:pk>/toggle/", views.toggle_space, name="toggle_space"),
]
