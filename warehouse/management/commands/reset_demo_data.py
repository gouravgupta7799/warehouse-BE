"""DESTRUCTIVE: wipe all pallets and movement history, then re-seed.

Deliberately separate from `seed_demo`. It refuses to run unless --confirm
names the exact active database (the SQLite file path or the Postgres DB name),
so it cannot be pointed at the wrong database by accident. User accounts other
than demo accounts are not touched.

    python manage.py reset_demo_data --confirm "$SQLITE_PATH"
"""

from pathlib import Path

from django.core.management import call_command
from django.core.management.base import BaseCommand, CommandError
from django.db import connection, transaction

from warehouse.models import Movement, Pallet


class Command(BaseCommand):
    help = "Delete all pallets and history in the selected database and re-seed demo data."

    def add_arguments(self, parser):
        parser.add_argument("--confirm", required=True, help="Exact path/name of the active database.")

    def handle(self, *args, **options):
        active = str(connection.settings_dict["NAME"])
        given = options["confirm"]
        same = given == active
        if not same and connection.vendor == "sqlite":
            same = Path(given).resolve() == Path(active).resolve()
        if not same:
            raise CommandError(f"Refusing to reset: --confirm '{given}' does not match the active database '{active}'.")
        with transaction.atomic():
            deleted_pallets, _ = Pallet.objects.all().delete()
            deleted_movements, _ = Movement.objects.all().delete()
        self.stdout.write(f"Deleted {deleted_pallets} pallets and {deleted_movements} movements from {active}.")
        call_command("seed_demo", stdout=self.stdout)
