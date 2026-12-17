from django.urls import path

from . import views

app_name = "ledger"

urlpatterns = [
    path("", views.dashboard, name="dashboard"),
    path("add/", views.entry_create, name="entry_create"),
    path("entries/", views.entry_list, name="entry_list"),
    path("report/", views.month_report, name="month_report"),
    path("export/", views.phone_export, name="phone_export"),
    path("export/preview/", views.phone_export_preview, name="phone_export_preview"),
    path("entries/<int:pk>/edit/", views.entry_update, name="entry_update"),
    path("entries/<int:pk>/delete/", views.entry_delete, name="entry_delete"),
]
