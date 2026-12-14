"""Staff accounts page (/api/admin/staff/...): rules, permissions and lockout protection."""
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import SimpleTestCase
from rest_framework.test import APIClient, APITestCase

from . import staff_rules as rules
from .models import StaffRole

STRONG = "Nukus-Staff-2026"


class StaffRulesTests(SimpleTestCase):
    """The plain-Python rules (the part that moves to FastAPI unchanged)."""

    def test_email(self):
        self.assertEqual(rules.clean_email("  Ali@Stanford.UZ "), "ali@stanford.uz")
        for bad in ["", "ali", "ali@", "ali@uz", "a b@x.uz", None]:
            with self.assertRaises(rules.RuleError):
                rules.clean_email(bad)

    def test_roles(self):
        self.assertEqual(rules.clean_role("owner"), "owner")
        self.assertEqual(rules.clean_role("Staff"), "editor")
        self.assertEqual(rules.clean_role("editor"), "editor")
        for bad in ["admin", "superuser", "", None]:
            with self.assertRaises(rules.RuleError):
                rules.clean_role(bad)

    def test_password_strength(self):
        self.assertEqual(rules.clean_password(STRONG), STRONG)
        for bad in ["short1A", "alllowercase123", "ALLUPPERCASE123", "NoDigitsHereAtAll", " Padded-Pass123 "]:
            with self.assertRaises(rules.RuleError, msg=bad):
                rules.clean_password(bad)
        with self.assertRaises(rules.RuleError):
            rules.clean_password("Xaliyev2026xx", email="aliyev@stanford.uz")

    def test_generated_password_is_strong(self):
        for _ in range(20):
            rules.clean_password(rules.generate_password())

    def test_last_owner(self):
        # the only active owner cannot be demoted, disabled or deleted
        for kw in [dict(new_role="editor", new_active=True), dict(new_role="owner", new_active=False),
                   dict(new_role=None, new_active=False, deleting=True)]:
            with self.assertRaises(rules.RuleError) as cm:
                rules.check_change(target_is_active_owner=True, active_owner_count=1, **kw)
            self.assertEqual(cm.exception.code, "LAST_OWNER")
        # with a second owner it is allowed
        rules.check_change(target_is_active_owner=True, new_role="editor", new_active=True, active_owner_count=2)
        # editors are never blocked by this rule
        rules.check_change(target_is_active_owner=False, new_role="editor", new_active=False, active_owner_count=1)

    def test_owner_only(self):
        rules.require_owner("owner")
        for role in ["editor", None, "staff"]:
            with self.assertRaises(rules.RuleError) as cm:
                rules.require_owner(role)
            self.assertEqual(cm.exception.status, 403)


class StaffApiTests(APITestCase):
    def setUp(self):
        cache.clear()
        User = get_user_model()
        self.owner = User.objects.create_user("owner@stanford.uz", "owner@stanford.uz", "pw-owner-123", first_name="Owner One")
        self.editor = User.objects.create_user("editor@stanford.uz", "editor@stanford.uz", "pw-editor-123")
        self.owner_row = StaffRole.objects.create(email="owner@stanford.uz", role="owner")
        self.editor_row = StaffRole.objects.create(email="editor@stanford.uz", role="editor")

    def login(self, email, password, client=None):
        return (client or self.client).post("/api/auth/login/", {"email": email, "password": password}, format="json")

    def as_owner(self):
        self.assertEqual(self.login("owner@stanford.uz", "pw-owner-123").status_code, 200)

    def as_editor(self):
        self.assertEqual(self.login("editor@stanford.uz", "pw-editor-123").status_code, 200)

    def new_staff(self, **kw):
        data = dict(full_name="Aziza Karimova", email="aziza@stanford.uz", password=STRONG, role="staff")
        data.update(kw)
        return self.client.post("/api/admin/staff/", data, format="json")

    # ── who can do what ──

    def test_anonymous_gets_nothing(self):
        self.assertEqual(self.client.get("/api/admin/staff/").status_code, 403)
        self.assertEqual(self.new_staff().status_code, 403)
        self.assertEqual(self.client.patch(f"/api/admin/staff/{self.editor_row.id}/", {"role": "owner"}, format="json").status_code, 403)
        self.assertEqual(self.client.post(f"/api/admin/staff/{self.owner_row.id}/password/", {"password": STRONG}, format="json").status_code, 403)
        self.assertEqual(self.client.delete(f"/api/admin/staff/{self.owner_row.id}/", {"confirm_email": "owner@stanford.uz"}, format="json").status_code, 403)
        self.assertEqual(StaffRole.objects.count(), 2)

    def test_editor_cannot_read_list_or_create(self):
        self.as_editor()
        res = self.client.get("/api/admin/staff/")
        self.assertEqual(res.status_code, 403)
        self.assertEqual(res.data["code"], "OWNER_ONLY")
        self.assertEqual(self.new_staff().status_code, 403)
        self.assertFalse(get_user_model().objects.filter(email="aziza@stanford.uz").exists())

    def test_editor_cannot_promote_self_or_change_others(self):
        self.as_editor()
        res = self.client.patch(f"/api/admin/staff/{self.editor_row.id}/", {"role": "owner"}, format="json")
        self.assertEqual(res.status_code, 403)
        self.editor_row.refresh_from_db()
        self.assertEqual(self.editor_row.role, "editor")
        self.assertEqual(self.client.get("/api/auth/me/").data["role"], "editor")
        # nor demote/disable the owner, reset passwords or delete
        self.assertEqual(self.client.patch(f"/api/admin/staff/{self.owner_row.id}/", {"is_active": False}, format="json").status_code, 403)
        self.assertEqual(self.client.post(f"/api/admin/staff/{self.owner_row.id}/password/", {"password": STRONG}, format="json").status_code, 403)
        self.assertEqual(self.client.delete(f"/api/admin/staff/{self.owner_row.id}/", {"confirm_email": "owner@stanford.uz"}, format="json").status_code, 403)
        self.owner.refresh_from_db()
        self.assertTrue(self.owner.is_active)
        self.assertTrue(self.owner.check_password("pw-owner-123"))

    # ── owner: create and list ──

    def test_owner_creates_staff_who_can_log_in(self):
        self.as_owner()
        res = self.new_staff()
        self.assertEqual(res.status_code, 201, res.data)
        self.assertEqual(res.data["role"], "editor")
        self.assertEqual(res.data["full_name"], "Aziza Karimova")
        self.assertTrue(res.data["is_active"])
        self.assertNotIn("password", res.data)
        self.assertEqual(StaffRole.objects.get(email="aziza@stanford.uz").role, "editor")

        other = APIClient()
        res = self.login("Aziza@Stanford.uz", STRONG, client=other)
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.data["role"], "editor")

    def test_list_has_only_safe_fields(self):
        self.as_owner()
        res = self.client.get("/api/admin/staff/")
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res["Cache-Control"], "no-store")
        self.assertEqual([r["email"] for r in res.data], ["owner@stanford.uz", "editor@stanford.uz"])
        allowed = {"id", "full_name", "email", "role", "is_active", "has_account", "is_superuser", "is_you", "created_at", "last_login"}
        for r in res.data:
            self.assertEqual(set(r), allowed)
        self.assertTrue(res.data[0]["is_you"])
        self.assertNotIn("pbkdf2", str(res.content))

    def test_create_validation(self):
        self.as_owner()
        cases = [
            (dict(email="not-an-email"), 400, "BAD_EMAIL"),
            (dict(password="weak"), 400, "WEAK_PASSWORD"),
            (dict(password="Password1234"), 400, "WEAK_PASSWORD"),  # on Django's common-password list
            (dict(role="admin"), 400, "BAD_ROLE"),
            (dict(full_name="  "), 400, "NAME_REQUIRED"),
            (dict(email="Editor@Stanford.uz"), 409, "EMAIL_TAKEN"),
        ]
        for data, code, err in cases:
            res = self.new_staff(**data)
            self.assertEqual((res.status_code, res.data["code"]), (code, err), data)
            self.assertIn("detail_en", res.data)
        self.assertEqual(StaffRole.objects.count(), 2)

    def test_old_role_row_without_account_is_reused(self):
        StaffRole.objects.create(email="old@stanford.uz", role="owner")
        self.as_owner()
        res = self.new_staff(email="old@stanford.uz", role="staff")
        self.assertEqual(res.status_code, 201, res.data)
        self.assertEqual(StaffRole.objects.filter(email__iexact="old@stanford.uz").count(), 1)
        self.assertEqual(StaffRole.objects.get(email="old@stanford.uz").role, "editor")

    # ── owner: change role, disable, reset password, delete ──

    def test_promote_and_demote(self):
        self.as_owner()
        res = self.client.patch(f"/api/admin/staff/{self.editor_row.id}/", {"role": "owner"}, format="json")
        self.assertEqual((res.status_code, res.data["role"]), (200, "owner"))
        res = self.client.patch(f"/api/admin/staff/{self.editor_row.id}/", {"role": "staff"}, format="json")
        self.assertEqual((res.status_code, res.data["role"]), (200, "editor"))

    def test_disable_blocks_login_and_ends_open_session(self):
        editor_client = APIClient()
        self.login("editor@stanford.uz", "pw-editor-123", client=editor_client)
        self.assertTrue(editor_client.get("/api/auth/me/").data["authenticated"])

        self.as_owner()
        res = self.client.patch(f"/api/admin/staff/{self.editor_row.id}/", {"is_active": False}, format="json")
        self.assertEqual((res.status_code, res.data["is_active"]), (200, False))

        self.assertFalse(editor_client.get("/api/auth/me/").data["authenticated"])
        self.assertEqual(editor_client.get("/api/admin/news/").status_code, 403)
        res = self.login("editor@stanford.uz", "pw-editor-123", client=APIClient())
        self.assertEqual(res.status_code, 403)
        self.assertIn("отключён", res.data["detail"])
        # a wrong password on a disabled account still says only "wrong password"
        self.assertEqual(self.login("editor@stanford.uz", "nope", client=APIClient()).status_code, 400)

        self.client.patch(f"/api/admin/staff/{self.editor_row.id}/", {"is_active": True}, format="json")
        self.assertEqual(self.login("editor@stanford.uz", "pw-editor-123", client=APIClient()).status_code, 200)

    def test_is_active_must_be_boolean(self):
        self.as_owner()
        res = self.client.patch(f"/api/admin/staff/{self.editor_row.id}/", {"is_active": "no"}, format="json")
        self.assertEqual(res.status_code, 400)
        self.editor.refresh_from_db()
        self.assertTrue(self.editor.is_active)

    def test_reset_password(self):
        editor_client = APIClient()
        self.login("editor@stanford.uz", "pw-editor-123", client=editor_client)
        self.as_owner()
        self.assertEqual(self.client.post(f"/api/admin/staff/{self.editor_row.id}/password/", {"password": "weak"}, format="json").status_code, 400)
        res = self.client.post(f"/api/admin/staff/{self.editor_row.id}/password/", {"password": STRONG}, format="json")
        self.assertEqual(res.status_code, 200)
        self.assertNotIn("password", res.data)
        self.assertFalse(editor_client.get("/api/auth/me/").data["authenticated"])  # old session ended
        self.assertEqual(self.login("editor@stanford.uz", "pw-editor-123", client=APIClient()).status_code, 400)
        self.assertEqual(self.login("editor@stanford.uz", STRONG, client=APIClient()).status_code, 200)

    def test_owner_resetting_own_password_stays_logged_in(self):
        self.as_owner()
        res = self.client.post(f"/api/admin/staff/{self.owner_row.id}/password/", {"password": STRONG}, format="json")
        self.assertEqual(res.status_code, 200)
        self.assertTrue(self.client.get("/api/auth/me/").data["authenticated"])

    def test_delete_needs_confirmation(self):
        self.as_owner()
        url = f"/api/admin/staff/{self.editor_row.id}/"
        res = self.client.delete(url, {"confirm_email": "wrong@stanford.uz"}, format="json")
        self.assertEqual((res.status_code, res.data["code"]), (400, "CONFIRM_REQUIRED"))
        self.assertEqual(self.client.delete(url).status_code, 400)
        self.assertEqual(self.client.delete(url, {"confirm_email": "Editor@stanford.uz"}, format="json").status_code, 204)
        self.assertFalse(StaffRole.objects.filter(pk=self.editor_row.id).exists())
        self.assertFalse(get_user_model().objects.filter(email="editor@stanford.uz").exists())

    # ── lockout protection ──

    def test_last_owner_cannot_demote_disable_or_delete_self(self):
        self.as_owner()
        url = f"/api/admin/staff/{self.owner_row.id}/"
        for body in [{"role": "staff"}, {"is_active": False}, {"role": "staff", "is_active": False}]:
            res = self.client.patch(url, body, format="json")
            self.assertEqual((res.status_code, res.data["code"]), (409, "LAST_OWNER"), body)
        res = self.client.delete(url, {"confirm_email": "owner@stanford.uz"}, format="json")
        self.assertEqual((res.status_code, res.data["code"]), (409, "LAST_OWNER"))
        self.owner_row.refresh_from_db()
        self.owner.refresh_from_db()
        self.assertEqual(self.owner_row.role, "owner")
        self.assertTrue(self.owner.is_active)

    def test_two_owners_one_may_step_down_but_not_both(self):
        self.as_owner()
        self.client.patch(f"/api/admin/staff/{self.editor_row.id}/", {"role": "owner"}, format="json")
        res = self.client.patch(f"/api/admin/staff/{self.owner_row.id}/", {"role": "staff"}, format="json")
        self.assertEqual(res.status_code, 200)  # the caller is now an editor
        second = APIClient()
        self.login("editor@stanford.uz", "pw-editor-123", client=second)
        res = second.patch(f"/api/admin/staff/{self.editor_row.id}/", {"role": "staff"}, format="json")
        self.assertEqual((res.status_code, res.data["code"]), (409, "LAST_OWNER"))

    def test_disabled_owner_does_not_count(self):
        self.as_owner()
        self.client.patch(f"/api/admin/staff/{self.editor_row.id}/", {"role": "owner"}, format="json")
        self.client.patch(f"/api/admin/staff/{self.editor_row.id}/", {"is_active": False}, format="json")
        res = self.client.patch(f"/api/admin/staff/{self.owner_row.id}/", {"role": "staff"}, format="json")
        self.assertEqual((res.status_code, res.data["code"]), (409, "LAST_OWNER"))

    def test_superuser_is_read_only_here(self):
        User = get_user_model()
        root = User.objects.create_superuser("root@stanford.uz", "root@stanford.uz", "pw-root-123")
        root_row = StaffRole.objects.create(email="root@stanford.uz", role="owner")
        self.as_owner()
        res = self.client.patch(f"/api/admin/staff/{root_row.id}/", {"is_active": False}, format="json")
        self.assertEqual((res.status_code, res.data["code"]), (409, "SUPERUSER"))
        res = self.client.post(f"/api/admin/staff/{root_row.id}/password/", {"password": STRONG}, format="json")
        self.assertEqual(res.status_code, 409)
        root.refresh_from_db()
        self.assertTrue(root.is_active)
        self.assertTrue(root.check_password("pw-root-123"))

    def test_superuser_without_row_is_listed_as_owner(self):
        get_user_model().objects.create_superuser("root@stanford.uz", "root@stanford.uz", "pw-root-123")
        self.as_owner()
        rows = self.client.get("/api/admin/staff/").data
        root = [r for r in rows if r["email"] == "root@stanford.uz"][0]
        self.assertEqual((root["id"], root["role"], root["is_superuser"]), (None, "owner", True))
        # with the superuser as a second active owner, the first may step down
        res = self.client.patch(f"/api/admin/staff/{self.owner_row.id}/", {"role": "staff"}, format="json")
        self.assertEqual(res.status_code, 200)
