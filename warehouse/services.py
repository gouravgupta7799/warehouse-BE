"""Warehouse operations. All stock changes go through here.

Each operation runs in a transaction and locks the target location row
(`select_for_update`, effective on Postgres; SQLite serialises writers anyway).
Database constraints (one pallet per location, unique pallet number/barcode)
are the final safeguard against races; IntegrityError becomes a 409.
"""

from datetime import datetime
from typing import TypedDict

from django.db import IntegrityError, transaction
from django.utils import timezone
from rest_framework.exceptions import NotFound, ValidationError

from .exceptions import Conflict
from .models import Location, Movement, Pallet, Shuttle


class LoadData(TypedDict):
    pallet_number: str
    barcode: str
    product_name: str
    quantity: int
    location: str


def _check_shuttle_available() -> Shuttle | None:
    shuttle = Shuttle.objects.select_for_update().order_by("identifier").first()
    if shuttle and shuttle.status in Shuttle.UNAVAILABLE_STATUSES:
        raise Conflict(f"Shuttle {shuttle.identifier} is {shuttle.get_status_display().lower()}; operations are paused.")
    return shuttle


def _touch_shuttle(shuttle: Shuttle | None, at: datetime) -> None:
    if shuttle:
        shuttle.last_operation_at = at
        shuttle.save(update_fields=["last_operation_at", "updated_at"])


def _get_location_locked(code: str) -> Location:
    location = Location.objects.select_for_update().filter(code=code.upper()).first()
    if location is None:
        raise NotFound(f"Location {code} does not exist.")
    return location


def load_pallet(user, data: LoadData, at: datetime | None = None) -> Pallet:
    at = at or timezone.now()
    try:
        with transaction.atomic():
            shuttle = _check_shuttle_available()
            location = _get_location_locked(data["location"])
            if not location.is_storage:
                raise ValidationError({"location": ["A1 is the transfer point and cannot store pallets."]})
            if Pallet.objects.filter(location=location).exists():
                raise Conflict(f"Location {location.code} is already occupied. Choose a free location.")
            errors = {}
            if Pallet.objects.filter(pallet_number=data["pallet_number"]).exists():
                errors["pallet_number"] = ["A pallet with this number is already in stock."]
            if Pallet.objects.filter(barcode=data["barcode"]).exists():
                errors["barcode"] = ["A pallet with this barcode is already in stock."]
            if errors:
                raise ValidationError(errors)

            pallet = Pallet.objects.create(
                pallet_number=data["pallet_number"],
                barcode=data["barcode"],
                product_name=data["product_name"],
                quantity=data["quantity"],
                location=location,
                loaded_at=at,
                loaded_by=user,
            )
            Movement.objects.create(
                action=Movement.Action.LOAD,
                location=location,
                pallet_number=pallet.pallet_number,
                barcode=pallet.barcode,
                product_name=pallet.product_name,
                quantity=pallet.quantity,
                performed_by=user,
                performed_by_username=getattr(user, "username", ""),
                created_at=at,
            )
            _touch_shuttle(shuttle, at)
            return pallet
    except IntegrityError as exc:
        # A concurrent request won the race between our checks and the insert.
        raise Conflict("Another operation changed this location or pallet at the same time. Refresh and try again.") from exc


def unload_pallet(user, location_code: str, expected_pallet_number: str | None = None, at: datetime | None = None) -> Movement:
    at = at or timezone.now()
    with transaction.atomic():
        shuttle = _check_shuttle_available()
        location = _get_location_locked(location_code)
        if not location.is_storage:
            raise ValidationError({"location": ["A1 is the transfer point; there is nothing stored there to unload."]})
        pallet = Pallet.objects.select_for_update().filter(location=location).first()
        if pallet is None:
            raise Conflict(f"Location {location.code} is empty; there is no pallet to unload.")
        # Guards against acting on a stale map: the user saw pallet X, but
        # someone else already swapped it.
        if expected_pallet_number and expected_pallet_number != pallet.pallet_number:
            raise Conflict(
                f"Location {location.code} now holds pallet {pallet.pallet_number}, "
                f"not {expected_pallet_number}. Refresh and try again."
            )
        movement = Movement.objects.create(
            action=Movement.Action.UNLOAD,
            location=location,
            pallet_number=pallet.pallet_number,
            barcode=pallet.barcode,
            product_name=pallet.product_name,
            quantity=pallet.quantity,
            performed_by=user,
            performed_by_username=getattr(user, "username", ""),
            created_at=at,
        )
        pallet.delete()
        _touch_shuttle(shuttle, at)
        return movement
