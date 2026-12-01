from django.conf import settings
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.db.models import Q
from django.utils import timezone

COLUMNS = "ABCDE"
ROWS = range(1, 6)
TRANSFER_POINT_CODE = "A1"
STORAGE_CAPACITY = len(COLUMNS) * len(ROWS) - 1  # 24
MAX_QUANTITY = 100_000


class Location(models.Model):
    class Kind(models.TextChoices):
        TRANSFER = "transfer", "Transfer point"
        STORAGE = "storage", "Storage"

    code = models.CharField(max_length=2, unique=True)
    column = models.CharField(max_length=1)
    row = models.PositiveSmallIntegerField()
    kind = models.CharField(max_length=10, choices=Kind.choices)

    class Meta:
        ordering = ["row", "column"]
        constraints = [
            models.UniqueConstraint(fields=["column", "row"], name="unique_location_cell"),
        ]

    @property
    def is_storage(self) -> bool:
        return self.kind == self.Kind.STORAGE

    def __str__(self) -> str:
        return self.code


class Pallet(models.Model):
    """A pallet currently in warehouse stock.

    Unloading deletes the row (the pallet leaves stock); its details survive in
    the Movement log. Uniqueness therefore applies to pallets *in stock*, so a
    physical pallet/barcode can be loaded again after it has left.
    """

    pallet_number = models.CharField(max_length=32, unique=True)
    barcode = models.CharField(max_length=64, unique=True)
    product_name = models.CharField(max_length=120)
    quantity = models.PositiveIntegerField(validators=[MinValueValidator(1), MaxValueValidator(MAX_QUANTITY)])
    # One pallet per location is enforced by the database, not just by code.
    location = models.OneToOneField(Location, on_delete=models.PROTECT, related_name="pallet")
    loaded_at = models.DateTimeField(default=timezone.now)
    loaded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )

    class Meta:
        ordering = ["location__row", "location__column"]
        constraints = [
            models.CheckConstraint(condition=Q(quantity__gte=1), name="pallet_quantity_positive"),
        ]

    def __str__(self) -> str:
        return f"{self.pallet_number} @ {self.location_id}"


class Movement(models.Model):
    """Append-only log of every load/unload. Source of the occupancy history."""

    class Action(models.TextChoices):
        LOAD = "load", "Load"
        UNLOAD = "unload", "Unload"

    action = models.CharField(max_length=10, choices=Action.choices)
    location = models.ForeignKey(Location, on_delete=models.PROTECT, related_name="movements")
    # Snapshot of the pallet so history stays readable after the pallet is gone.
    pallet_number = models.CharField(max_length=32)
    barcode = models.CharField(max_length=64)
    product_name = models.CharField(max_length=120)
    quantity = models.PositiveIntegerField()
    performed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="movements"
    )
    performed_by_username = models.CharField(max_length=150, blank=True)
    created_at = models.DateTimeField(default=timezone.now, db_index=True)

    class Meta:
        ordering = ["-created_at", "-id"]

    def __str__(self) -> str:
        return f"{self.action} {self.pallet_number} {self.location_id} @ {self.created_at:%Y-%m-%d %H:%M}"


class Shuttle(models.Model):
    class Status(models.TextChoices):
        IDLE = "idle", "Idle"
        BUSY = "busy", "Busy"
        CHARGING = "charging", "Charging"
        MAINTENANCE = "maintenance", "Maintenance"
        OFFLINE = "offline", "Offline"

    # Statuses in which load/unload requests are refused.
    UNAVAILABLE_STATUSES = (Status.MAINTENANCE, Status.OFFLINE)

    identifier = models.CharField(max_length=32, unique=True)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.IDLE)
    battery_percent = models.PositiveSmallIntegerField(validators=[MinValueValidator(0), MaxValueValidator(100)])
    last_operation_at = models.DateTimeField(null=True, blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["identifier"]
        constraints = [
            models.CheckConstraint(condition=Q(battery_percent__lte=100), name="shuttle_battery_max_100"),
        ]

    def __str__(self) -> str:
        return self.identifier
