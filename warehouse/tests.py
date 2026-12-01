import io
from datetime import timedelta

from django.core.management import call_command
from django.test import TestCase
from django.utils import timezone
from rest_framework.authtoken.models import Token
from rest_framework.test import APIClient

from accounts.models import Role, User
from warehouse.history import occupancy_history
from warehouse.models import Location, Movement, Pallet, Shuttle


def make_layout():
    for row in range(1, 6):
        for column in "ABCDE":
            code = f"{column}{row}"
            Location.objects.create(
                code=code, column=column, row=row,
                kind=Location.Kind.TRANSFER if code == "A1" else Location.Kind.STORAGE,
            )
    Shuttle.objects.create(identifier="SHUTTLE-01", battery_percent=80)


class ApiTestCase(TestCase):
    def setUp(self):
        make_layout()
        self.admin = User.objects.create_user("admin1", password="x-admin-pass-1", role=Role.ADMIN)
        self.auditor = User.objects.create_user("audit1", password="x-audit-pass-1", role=Role.AUDITOR)
        self.tech = User.objects.create_user("tech1", password="x-tech-pass-1", role=Role.TECHNICIAN)

    def client_for(self, user):
        client = APIClient()
        client.force_authenticate(user)
        return client

    def load(self, user, **overrides):
        payload = {
            "pallet_number": "PLT-9001",
            "barcode": "5901234567890",
            "product_name": "Test Widgets",
            "quantity": 12,
            "location": "B2",
        }
        payload.update(overrides)
        return self.client_for(user).post("/api/operations/load/", payload, format="json")


class HealthAndAuthTests(ApiTestCase):
    def test_health_is_public(self):
        self.assertEqual(APIClient().get("/health/").status_code, 200)

    def test_api_requires_authentication(self):
        self.assertEqual(APIClient().get("/api/locations/").status_code, 401)

    def test_login_returns_token_and_role(self):
        res = APIClient().post("/api/auth/login/", {"username": "tech1", "password": "x-tech-pass-1"}, format="json")
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.data["user"]["role"], "technician")
        me = APIClient(HTTP_AUTHORIZATION=f"Token {res.data['token']}").get("/api/auth/me/")
        self.assertEqual(me.data["username"], "tech1")

    def test_login_rejects_bad_password_and_inactive_user(self):
        res = APIClient().post("/api/auth/login/", {"username": "tech1", "password": "wrong"}, format="json")
        self.assertEqual(res.status_code, 400)
        self.tech.is_active = False
        self.tech.save()
        res = APIClient().post("/api/auth/login/", {"username": "tech1", "password": "x-tech-pass-1"}, format="json")
        self.assertEqual(res.status_code, 400)

    def test_logout_revokes_token(self):
        token = Token.objects.create(user=self.tech)
        client = APIClient(HTTP_AUTHORIZATION=f"Token {token.key}")
        self.assertEqual(client.post("/api/auth/logout/").status_code, 204)
        self.assertEqual(client.get("/api/auth/me/").status_code, 401)


class RolePermissionTests(ApiTestCase):
    def test_every_role_can_read_map_and_shuttle(self):
        for user in (self.admin, self.auditor, self.tech):
            client = self.client_for(user)
            res = client.get("/api/locations/")
            self.assertEqual(res.status_code, 200)
            self.assertEqual(len(res.data["locations"]), 25)
            self.assertEqual(client.get("/api/shuttle/").status_code, 200)

    def test_auditor_cannot_load_or_unload(self):
        self.assertEqual(self.load(self.auditor).status_code, 403)
        self.load(self.tech)
        res = self.client_for(self.auditor).post("/api/operations/unload/", {"location": "B2"}, format="json")
        self.assertEqual(res.status_code, 403)
        self.assertEqual(Pallet.objects.count(), 1)

    def test_admin_can_load(self):
        self.assertEqual(self.load(self.admin).status_code, 201)

    def test_dashboard_is_auditor_and_admin_only(self):
        self.assertEqual(self.client_for(self.tech).get("/api/dashboard/").status_code, 403)
        self.assertEqual(self.client_for(self.auditor).get("/api/dashboard/").status_code, 200)
        self.assertEqual(self.client_for(self.admin).get("/api/dashboard/").status_code, 200)

    def test_user_admin_is_admin_only(self):
        for user in (self.auditor, self.tech):
            self.assertEqual(self.client_for(user).get("/api/users/").status_code, 403)
        self.assertEqual(self.client_for(self.admin).get("/api/users/").status_code, 200)


class LoadUnloadTests(ApiTestCase):
    def test_load_places_pallet_and_logs_movement(self):
        res = self.load(self.tech, pallet_number=" plt-77 ", product_name="  Big   Box ")
        self.assertEqual(res.status_code, 201, res.data)
        pallet = Pallet.objects.get()
        self.assertEqual((pallet.pallet_number, pallet.product_name, pallet.location.code), ("PLT-77", "Big Box", "B2"))
        self.assertEqual(Movement.objects.get().action, "load")
        self.assertEqual(res.data["summary"]["occupied"], 1)

    def test_cannot_load_into_transfer_point(self):
        res = self.load(self.tech, location="A1")
        self.assertEqual(res.status_code, 400)
        self.assertIn("location", res.data)

    def test_cannot_load_into_occupied_location(self):
        self.load(self.tech)
        res = self.load(self.tech, pallet_number="PLT-2", barcode="5900000000002")
        self.assertEqual(res.status_code, 409)
        self.assertEqual(Pallet.objects.count(), 1)

    def test_duplicate_pallet_number_or_barcode_rejected(self):
        self.load(self.tech)
        res = self.load(self.tech, location="C3", barcode="5900000000002")
        self.assertEqual(res.status_code, 400)
        self.assertIn("pallet_number", res.data)
        res = self.load(self.tech, location="C3", pallet_number="PLT-2")
        self.assertEqual(res.status_code, 400)
        self.assertIn("barcode", res.data)

    def test_field_validation(self):
        for field, value in [("quantity", 0), ("quantity", 100_001), ("location", "F9"),
                             ("pallet_number", "bad number!"), ("barcode", "12"), ("product_name", "   ")]:
            res = self.load(self.tech, **{field: value})
            self.assertEqual(res.status_code, 400, (field, value))
            self.assertIn(field, res.data)
            self.assertIn("detail", res.data)
        self.assertEqual(Pallet.objects.count(), 0)

    def test_unload_removes_pallet_from_stock(self):
        self.load(self.tech)
        res = self.client_for(self.tech).post("/api/operations/unload/", {"location": "b2", "pallet_number": "PLT-9001"}, format="json")
        self.assertEqual(res.status_code, 200, res.data)
        self.assertEqual(Pallet.objects.count(), 0)
        self.assertEqual(list(Movement.objects.values_list("action", flat=True)), ["unload", "load"])
        # The same pallet can be loaded again after leaving.
        self.assertEqual(self.load(self.tech).status_code, 201)

    def test_unload_empty_location_conflicts(self):
        res = self.client_for(self.tech).post("/api/operations/unload/", {"location": "C3"}, format="json")
        self.assertEqual(res.status_code, 409)

    def test_unload_stale_pallet_number_conflicts(self):
        self.load(self.tech)
        res = self.client_for(self.tech).post("/api/operations/unload/", {"location": "B2", "pallet_number": "PLT-OTHER"}, format="json")
        self.assertEqual(res.status_code, 409)
        self.assertEqual(Pallet.objects.count(), 1)

    def test_operations_paused_when_shuttle_unavailable(self):
        Shuttle.objects.update(status=Shuttle.Status.MAINTENANCE)
        self.assertEqual(self.load(self.tech).status_code, 409)
        self.assertEqual(Pallet.objects.count(), 0)


class UserAdminTests(ApiTestCase):
    def test_admin_creates_and_manages_technician(self):
        admin = self.client_for(self.admin)
        res = admin.post("/api/users/", {"username": "newtech", "password": "fresh-pass-123", "role": "technician"}, format="json")
        self.assertEqual(res.status_code, 201, res.data)
        uid = res.data["id"]
        self.assertEqual(admin.patch(f"/api/users/{uid}/", {"role": "auditor"}, format="json").data["role"], "auditor")
        self.assertEqual(admin.post(f"/api/users/{uid}/set-password/", {"password": "another-pass-456"}, format="json").status_code, 204)
        login = APIClient().post("/api/auth/login/", {"username": "newtech", "password": "another-pass-456"}, format="json")
        self.assertEqual(login.status_code, 200)
        self.assertEqual(admin.patch(f"/api/users/{uid}/", {"is_active": False}, format="json").status_code, 200)
        # Deactivation revokes the existing token immediately.
        self.assertEqual(APIClient(HTTP_AUTHORIZATION=f"Token {login.data['token']}").get("/api/auth/me/").status_code, 401)

    def test_admin_role_cannot_be_assigned(self):
        res = self.client_for(self.admin).post("/api/users/", {"username": "x", "password": "fresh-pass-123", "role": "admin"}, format="json")
        self.assertEqual(res.status_code, 400)

    def test_protected_accounts(self):
        admin = self.client_for(self.admin)
        self.assertEqual(admin.patch(f"/api/users/{self.admin.id}/", {"is_active": False}, format="json").status_code, 403)
        other_admin = User.objects.create_user("admin2", password="x-admin-pass-2", role=Role.ADMIN)
        self.assertEqual(admin.delete(f"/api/users/{other_admin.id}/").status_code, 403)
        self.tech.is_demo = True
        self.tech.save()
        self.assertEqual(admin.post(f"/api/users/{self.tech.id}/set-password/", {"password": "fresh-pass-123"}, format="json").status_code, 403)

    def test_duplicate_username_rejected_case_insensitive(self):
        res = self.client_for(self.admin).post("/api/users/", {"username": "TECH1", "password": "fresh-pass-123", "role": "auditor"}, format="json")
        self.assertEqual(res.status_code, 400)


class HistoryTests(ApiTestCase):
    def test_history_replays_log_and_matches_current_state(self):
        now = timezone.now()
        self.load(self.tech)  # today
        Movement.objects.update(created_at=now - timedelta(days=2))
        self.load(self.tech, pallet_number="PLT-2", barcode="5900000000002", location="C3")
        history = occupancy_history(days=7)
        self.assertEqual(len(history), 7)
        self.assertEqual(history[-1]["occupied"], Pallet.objects.count())
        self.assertEqual(history[-3]["occupied"], 1)
        self.assertEqual(history[0]["occupied"], 0)
        self.assertTrue(all(d["occupied"] + d["free"] == 24 for d in history))


class SeedCommandTests(TestCase):
    ENV = {
        "EVAL_ADMIN_USERNAME": "demo_admin", "EVAL_ADMIN_PASSWORD": "seed-admin-pass-1",
        "EVAL_AUDITOR_USERNAME": "demo_auditor", "EVAL_AUDITOR_PASSWORD": "seed-audit-pass-1",
        "EVAL_TECHNICIAN_USERNAME": "demo_technician", "EVAL_TECHNICIAN_PASSWORD": "seed-tech-pass-1",
    }

    def test_seed_is_idempotent_and_consistent(self):
        from unittest import mock

        with mock.patch.dict("os.environ", self.ENV):
            call_command("seed_demo", stdout=io.StringIO())
            first = (User.objects.count(), Pallet.objects.count(), Movement.objects.count())
            call_command("seed_demo", stdout=io.StringIO())
        self.assertEqual(first, (User.objects.count(), Pallet.objects.count(), Movement.objects.count()))
        self.assertEqual(User.objects.get(username="demo_auditor").role, Role.AUDITOR)
        self.assertTrue(User.objects.get(username="demo_admin").check_password("seed-admin-pass-1"))
        self.assertEqual(occupancy_history()[-1]["occupied"], Pallet.objects.count())
        self.assertFalse(Pallet.objects.filter(location__code="A1").exists())
