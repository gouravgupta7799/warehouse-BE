"""Daily occupancy history derived from the Movement log.

Definition (also in DESIGN.md): for each calendar day D in the warehouse time
zone (settings.TIME_ZONE, default UTC), *occupied* is the number of pallets in
stock at the end of D, i.e. loads minus unloads with created_at < start of D+1.
For today, "end of day" is "now", so today's value equals the live map.
*free* = 24 - occupied. `loads`/`unloads` count the movements during D.

Because every pallet in stock was created by a load movement (seed data
included), replaying the log reproduces current state exactly.
"""

from datetime import date, datetime, time, timedelta

from django.db.models import Count, Q
from django.utils import timezone

from .models import STORAGE_CAPACITY, Movement


def _day_start(day: date) -> datetime:
    return timezone.make_aware(datetime.combine(day, time.min), timezone.get_current_timezone())


def occupancy_history(days: int = 7, today: date | None = None) -> list[dict]:
    today = today or timezone.localdate()
    first_day = today - timedelta(days=days - 1)

    # Net stock before the window opens.
    before = Movement.objects.filter(created_at__lt=_day_start(first_day)).aggregate(
        loads=Count("id", filter=Q(action=Movement.Action.LOAD)),
        unloads=Count("id", filter=Q(action=Movement.Action.UNLOAD)),
    )
    occupied = before["loads"] - before["unloads"]

    result = []
    for offset in range(days):
        day = first_day + timedelta(days=offset)
        counts = Movement.objects.filter(
            created_at__gte=_day_start(day), created_at__lt=_day_start(day + timedelta(days=1))
        ).aggregate(
            loads=Count("id", filter=Q(action=Movement.Action.LOAD)),
            unloads=Count("id", filter=Q(action=Movement.Action.UNLOAD)),
        )
        occupied += counts["loads"] - counts["unloads"]
        result.append(
            {
                "date": day.isoformat(),
                "occupied": occupied,
                "free": STORAGE_CAPACITY - occupied,
                "loads": counts["loads"],
                "unloads": counts["unloads"],
                "is_today": day == today,
            }
        )
    return result
