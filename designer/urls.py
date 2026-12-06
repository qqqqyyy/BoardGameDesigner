"""Namespaced UI routes mounted at the project root by config.urls."""

from django.urls import path

from designer import views

app_name = "designer"

urlpatterns = [path("", views.home, name="home")]
