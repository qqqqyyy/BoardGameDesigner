"""Namespaced UI routes mounted at the project root by config.urls."""
from django.urls import path

from designer import views

app_name = "designer"
urlpatterns = [
    path("", views.home, name="home"),
    path("games/new/", views.game_create, name="game_create"),
    path("games/<slug:slug>/", views.editor, name="editor"),
    path("games/<slug:slug>/validate/", views.validate, name="validate"),
    path("games/<slug:slug>/items/<str:kind>/", views.items, name="items"),
    path("games/<slug:slug>/items/<str:kind>/<int:pk>/", views.item, name="item"),
    path("games/<slug:slug>/boards/<int:pk>/toggle/", views.toggle_space, name="toggle_space"),
]
