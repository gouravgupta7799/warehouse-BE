"""Idempotent demo setup: demo accounts, the 5x5 grid, the shuttle and
reproducible sample stock + 7-day history.

Safe to run repeatedly:
- Demo accounts are created or updated in place (never duplicated). Passwords
  come from EVAL_<ROLE>_PASSWORD; an existing account keeps its password when
  the variable is unset.
- Locations and the shuttle use get_or_create.
- Sample pallets/history are only generated when the warehouse has never been
  used (no pallets and no movements), so real data is never touched.
"""

import os
import random
from datetime import datetime, time, timedelta

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone

from accounts.models import Role, User
from warehouse import services
from warehouse.models import COLUMNS, ROWS, TRANSFER_POINT_CODE, Location, Movement, Pallet, Shuttle

DEMO_ACCOUNTS = [
    (Role.ADMIN, "EVAL_ADMIN_USERNAME", "EVAL_ADMIN_PASSWORD", "demo_admin"),
    (Role.AUDITOR, "EVAL_AUDITOR_USERNAME", "EVAL_AUDITOR_PASSWORD", "demo_auditor"),
    (Role.TECHNICIAN, "EVAL_TECHNICIAN_USERNAME", "EVAL_TECHNICIAN_PASSWORD", "demo_technician"),
]

SHUTTLE_ID = "SHUTTLE-01"
HISTORY_SEED = 20261201  # fixed RNG seed -> same sample data every fresh run

# End-of-day occupancy for the 6 days before today (oldest first). Today
# starts equal to the last value; live operations then move it.
OCCUPANCY_TARGETS = [6, 10, 13, 11, 15, 14]

PRODUCTS = [
    "Bottled Water 24x500ml",
    "Canned Tomatoes 12x400g",
    "Paper Towels 16-pack",
    "Laundry Detergent 5L",
    "Rice 10kg Sacks",
    "Olive Oil 6x1L",
    "Breakfast Cereal 8x750g",
    "Dish Soap 12x900ml",
]


class Command(BaseCommand):
    help = "Create/update demo accounts and seed warehouse sample data (idempotent)."

    def add_arguments(self, parser):
        parser.add_argument(
            "--skip-sample-data",
            action="store_true",
            help="Only ensure accounts, locations and shuttle; never add sample pallets/history.",
        )

    def handle(self, *args, **options):
        with transaction.atomic():
            users = self._ensure_demo_users()
            self._ensure_locations()
            self._ensure_shuttle()
        if options["skip_sample_data"]:
            self.stdout.write("Skipping sample data (--skip-sample-data).")
        elif Pallet.objects.exists() or Movement.objects.exists():
            self.stdout.write("Warehouse already has stock/history; sample data left unchanged.")
        else:
            technician = users.get(Role.TECHNICIAN)
            self._seed_history(technician)
        self.stdout.write(self.style.SUCCESS("Demo setup complete."))

    # -- accounts -------------------------------------------------------------
    def _ensure_demo_users(self) -> dict:
        users = {}
        for role, username_var, password_var, default_username in DEMO_ACCOUNTS:
            username = (os.environ.get(username_var) or default_username).strip()
            password = os.environ.get(password_var)
            user = User.objects.filter(username=username).first()
            if user is None and not password:
                raise CommandError(
                    f"{password_var} is not set and user '{username}' does not exist yet. "
                    f"Set {password_var} (see .env.example)."
                )
            if user is None:
                user = User(username=username)
                created = True
            else:
                created = False
            user.role = role
            user.is_active = True
            user.is_demo = True
            user.is_staff = role == Role.ADMIN
            user.is_superuser = role == Role.ADMIN
            if password:
                if any(ch.isspace() for ch in password):
                    raise CommandError(f"{password_var} must not contain whitespace.")
                user.set_password(password)
            user.save()
            users[role] = user
            verb = "Created" if created else "Updated"
            self.stdout.write(f"{verb} {role} account '{username}'.")
        return users

    # -- static warehouse layout ------------------------------------------------
    def _ensure_locations(self) -> None:
        created = 0
        for row in ROWS:
            for column in COLUMNS:
                code = f"{column}{row}"
                kind = Location.Kind.TRANSFER if code == TRANSFER_POINT_CODE else Location.Kind.STORAGE
                _, was_created = Location.objects.get_or_create(
                    code=code, defaults={"column": column, "row": row, "kind": kind}
                )
                created += was_created
        self.stdout.write(f"Locations ready ({created} created).")

    def _ensure_shuttle(self) -> None:
        _, created = Shuttle.objects.get_or_create(
            identifier=SHUTTLE_ID,
            defaults={"status": Shuttle.Status.IDLE, "battery_percent": 87},
        )
        self.stdout.write(f"Shuttle {SHUTTLE_ID} {'created' if created else 'already present'}.")

    # -- sample stock + history -----------------------------------------------
    def _seed_history(self, user) -> None:
        """Replay a deterministic sequence of loads/unloads over the past 6 days
        through the normal service layer, so stock and history stay consistent.
        """
        rng = random.Random(HISTORY_SEED)
        tz = timezone.get_current_timezone()
        today = timezone.localdate()
        storage_codes = list(Location.objects.filter(kind=Location.Kind.STORAGE).values_list("code", flat=True))
        in_stock: dict[str, str] = {}  # location -> pallet number
        counter = 0

        for index, target in enumerate(OCCUPANCY_TARGETS):
            day = today - timedelta(days=len(OCCUPANCY_TARGETS) - index)
            # A couple of unloads first (except on day one), then loads to target.
            unloads = min(len(in_stock), rng.randint(1, 3)) if in_stock else 0
            loads = target - (len(in_stock) - unloads)
            if loads < 0:
                unloads += -loads
                loads = 0
            minute = 8 * 60
            for _ in range(unloads):
                code = rng.choice(sorted(in_stock))
                minute += rng.randint(10, 40)
                at = timezone.make_aware(datetime.combine(day, time(minute // 60, minute % 60)), tz)
                services.unload_pallet(user, code, in_stock.pop(code), at=at)
            for _ in range(loads):
                counter += 1
                code = rng.choice(sorted(set(storage_codes) - set(in_stock)))
                minute += rng.randint(10, 40)
                at = timezone.make_aware(datetime.combine(day, time(minute // 60, minute % 60)), tz)
                pallet_number = f"PLT-{counter:04d}"
                services.load_pallet(
                    user,
                    {
                        "pallet_number": pallet_number,
                        "barcode": f"590{rng.randint(10**9, 10**10 - 1)}",
                        "product_name": rng.choice(PRODUCTS),
                        "quantity": rng.randint(10, 240),
                        "location": code,
                    },
                    at=at,
                )
                in_stock[code] = pallet_number
        self.stdout.write(
            f"Seeded {Movement.objects.count()} movements; {Pallet.objects.count()} pallets now in stock."
        )
