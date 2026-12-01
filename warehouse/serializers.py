import re

from rest_framework import serializers

from .models import MAX_QUANTITY, Location, Movement, Pallet, Shuttle

PALLET_NUMBER_RE = re.compile(r"^[A-Z0-9][A-Z0-9_-]*$")
BARCODE_RE = re.compile(r"^[A-Za-z0-9-]+$")
LOCATION_RE = re.compile(r"^[A-E][1-5]$")


class PalletSerializer(serializers.ModelSerializer):
    location = serializers.CharField(source="location.code", read_only=True)
    loaded_by = serializers.CharField(source="loaded_by.username", read_only=True, default=None)

    class Meta:
        model = Pallet
        fields = ["id", "pallet_number", "barcode", "product_name", "quantity", "location", "loaded_at", "loaded_by"]


class LocationSerializer(serializers.ModelSerializer):
    pallet = serializers.SerializerMethodField()
    is_occupied = serializers.SerializerMethodField()

    class Meta:
        model = Location
        fields = ["code", "column", "row", "kind", "is_occupied", "pallet"]

    def get_pallet(self, obj):
        pallet = getattr(obj, "pallet", None)
        return PalletSerializer(pallet).data if pallet else None

    def get_is_occupied(self, obj) -> bool:
        return getattr(obj, "pallet", None) is not None


class MovementSerializer(serializers.ModelSerializer):
    location = serializers.CharField(source="location.code", read_only=True)
    performed_by = serializers.CharField(source="performed_by_username", read_only=True)

    class Meta:
        model = Movement
        fields = ["id", "action", "location", "pallet_number", "barcode", "product_name", "quantity", "performed_by", "created_at"]


class ShuttleSerializer(serializers.ModelSerializer):
    status_label = serializers.CharField(source="get_status_display", read_only=True)
    accepting_operations = serializers.SerializerMethodField()

    class Meta:
        model = Shuttle
        fields = ["identifier", "status", "status_label", "battery_percent", "accepting_operations", "last_operation_at", "updated_at"]

    def get_accepting_operations(self, obj) -> bool:
        return obj.status not in Shuttle.UNAVAILABLE_STATUSES


class LoadSerializer(serializers.Serializer):
    pallet_number = serializers.CharField(max_length=32)
    barcode = serializers.CharField(min_length=4, max_length=64)
    product_name = serializers.CharField(max_length=120)
    quantity = serializers.IntegerField(min_value=1, max_value=MAX_QUANTITY)
    location = serializers.CharField(max_length=2)

    def validate_pallet_number(self, value: str) -> str:
        value = value.strip().upper()
        if not PALLET_NUMBER_RE.match(value):
            raise serializers.ValidationError("Use letters, digits, '-' or '_' (e.g. PLT-0001).")
        return value

    def validate_barcode(self, value: str) -> str:
        value = value.strip()
        if not BARCODE_RE.match(value):
            raise serializers.ValidationError("Barcode may contain only letters, digits and '-'.")
        return value

    def validate_product_name(self, value: str) -> str:
        value = " ".join(value.split())
        if not value:
            raise serializers.ValidationError("Product name is required.")
        return value

    def validate_location(self, value: str) -> str:
        value = value.strip().upper()
        if not LOCATION_RE.match(value):
            raise serializers.ValidationError("Location must be A1–E5, e.g. B2.")
        return value


class UnloadSerializer(serializers.Serializer):
    location = serializers.CharField(max_length=2)
    # Optional optimistic check: the pallet the user saw when they clicked.
    pallet_number = serializers.CharField(max_length=32, required=False, allow_blank=True)

    def validate_location(self, value: str) -> str:
        value = value.strip().upper()
        if not LOCATION_RE.match(value):
            raise serializers.ValidationError("Location must be A1–E5, e.g. B2.")
        return value

    def validate_pallet_number(self, value: str) -> str:
        return value.strip().upper()
