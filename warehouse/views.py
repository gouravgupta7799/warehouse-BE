from django.db import connection
from django.db.models import Count, Min, Q, Sum
from django.http import JsonResponse
from django.utils import timezone
from rest_framework import generics, status
from rest_framework.pagination import PageNumberPagination
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.permissions import IsAuditorOrAdmin, IsTechnicianOrAdmin

from . import services
from .history import occupancy_history
from .models import STORAGE_CAPACITY, Location, Movement, Pallet, Shuttle
from .serializers import (
    LoadSerializer,
    LocationSerializer,
    MovementSerializer,
    PalletSerializer,
    ShuttleSerializer,
    UnloadSerializer,
)


def health(request):
    """Unauthenticated readiness probe; also checks the database is reachable."""
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1")
    except Exception:  # pragma: no cover - only when the DB is down
        return JsonResponse({"status": "error", "database": "unavailable"}, status=503)
    return JsonResponse({"status": "ok"})


def root(request):
    return JsonResponse({"service": "warehouse-api", "health": "/health/", "api": "/api/"})


def _locations_queryset():
    return Location.objects.select_related("pallet", "pallet__loaded_by").order_by("row", "column")


def _summary() -> dict:
    occupied = Pallet.objects.count()
    return {
        "capacity": STORAGE_CAPACITY,
        "occupied": occupied,
        "free": STORAGE_CAPACITY - occupied,
        "occupancy_percent": round(occupied * 100 / STORAGE_CAPACITY, 1),
    }


class LocationListView(APIView):
    """The full 5x5 map plus summary counts. Polled by the UI."""

    def get(self, request):
        return Response(
            {
                "locations": LocationSerializer(_locations_queryset(), many=True).data,
                "summary": _summary(),
                "server_time": timezone.now(),
            }
        )


class LocationDetailView(generics.RetrieveAPIView):
    serializer_class = LocationSerializer
    lookup_field = "code"

    def get_queryset(self):
        return _locations_queryset()

    def get_object(self):
        self.kwargs["code"] = self.kwargs["code"].upper()
        return super().get_object()


class PalletListView(generics.ListAPIView):
    """Pallets currently in stock. `?q=` searches number, barcode or product."""

    serializer_class = PalletSerializer

    def get_queryset(self):
        qs = Pallet.objects.select_related("location", "loaded_by")
        q = self.request.query_params.get("q", "").strip()
        if q:
            qs = qs.filter(Q(pallet_number__icontains=q) | Q(barcode__icontains=q) | Q(product_name__icontains=q))
        return qs


class LoadView(APIView):
    permission_classes = [IsTechnicianOrAdmin]

    def post(self, request):
        serializer = LoadSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        pallet = services.load_pallet(request.user, serializer.validated_data)
        return Response(
            {
                "detail": f"Pallet {pallet.pallet_number} loaded to {pallet.location.code}.",
                "pallet": PalletSerializer(pallet).data,
                "summary": _summary(),
            },
            status=status.HTTP_201_CREATED,
        )


class UnloadView(APIView):
    permission_classes = [IsTechnicianOrAdmin]

    def post(self, request):
        serializer = UnloadSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        movement = services.unload_pallet(
            request.user,
            serializer.validated_data["location"],
            serializer.validated_data.get("pallet_number") or None,
        )
        return Response(
            {
                "detail": f"Pallet {movement.pallet_number} unloaded from {movement.location.code} to A1 and removed from stock.",
                "movement": MovementSerializer(movement).data,
                "summary": _summary(),
            }
        )


class ShuttleView(APIView):
    """The single warehouse shuttle (the first by identifier)."""

    def get(self, request):
        shuttle = Shuttle.objects.order_by("identifier").first()
        if shuttle is None:
            return Response({"detail": "No shuttle is configured. Run the seed command."}, status=status.HTTP_404_NOT_FOUND)
        return Response(ShuttleSerializer(shuttle).data)


class MovementPagination(PageNumberPagination):
    page_size = 25
    page_size_query_param = "page_size"
    max_page_size = 200


class MovementListView(generics.ListAPIView):
    permission_classes = [IsAuditorOrAdmin]
    serializer_class = MovementSerializer
    pagination_class = MovementPagination

    def get_queryset(self):
        qs = Movement.objects.select_related("location")
        action = self.request.query_params.get("action")
        if action in Movement.Action.values:
            qs = qs.filter(action=action)
        return qs


class DashboardView(APIView):
    permission_classes = [IsAuditorOrAdmin]

    def get(self, request):
        pallets = Pallet.objects.select_related("location")
        products = (
            pallets.values("product_name")
            .annotate(pallets=Count("id"), quantity=Sum("quantity"))
            .order_by("-pallets", "product_name")
        )
        agg = pallets.aggregate(total_quantity=Sum("quantity"), oldest=Min("loaded_at"))
        oldest = pallets.order_by("loaded_at").first()
        free_locations = list(
            Location.objects.filter(kind=Location.Kind.STORAGE, pallet__isnull=True)
            .order_by("row", "column")
            .values_list("code", flat=True)
        )
        return Response(
            {
                "summary": _summary(),
                "history": occupancy_history(days=7),
                "history_definition": (
                    "Occupied = pallets in stock at the end of each day (now, for today), "
                    "replayed from the load/unload log; free = 24 - occupied."
                ),
                "total_quantity": agg["total_quantity"] or 0,
                "products": list(products),
                "oldest_pallet": PalletSerializer(oldest).data if oldest else None,
                "free_locations": free_locations,
                "recent_movements": MovementSerializer(
                    Movement.objects.select_related("location")[:10], many=True
                ).data,
            }
        )
