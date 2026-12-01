from django.contrib import admin
from django.urls import include, path

from warehouse.views import health, root

urlpatterns = [
    path("", root),
    path("health/", health, name="health"),
    path("admin/", admin.site.urls),
    path("api/", include("accounts.urls")),
    path("api/", include("warehouse.urls")),
]
