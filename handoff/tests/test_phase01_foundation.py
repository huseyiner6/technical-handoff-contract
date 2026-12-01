from io import StringIO

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import Client, TestCase
from django.urls import reverse

from handoff.management.commands.seed_example import EXAMPLE_PASSWORD
from handoff.models import Account, ExampleIdentity, Membership, Workspace


def seed(*args):
    call_command("seed_example", *args, stdout=StringIO())


class FoundationTests(TestCase):
    def test_empty_registration_login_and_workspace_creation(self):
        self.assertEqual(Workspace.objects.count(), 0)
        self.assertRedirects(self.client.get("/"), "/sign-in/?next=/")
        self.client.post("/register/", {"username": "nora", "password1": "Saffron-Night-25", "password2": "Saffron-Night-25"})
        self.assertContains(self.client.get("/"), "No workspaces yet")
        self.assertContains(self.client.post("/workspaces/new/", {"name": ""}), "This field is required")
        response = self.client.post("/workspaces/new/", {"name": "Delivery"}, follow=True)
        self.assertContains(response, "No handoffs yet")
        self.assertTrue(Membership.objects.get(user__username="nora").is_admin)
        self.client.post("/sign-out/")
        self.assertRedirects(self.client.post("/sign-in/", {"username": "nora", "password": "Saffron-Night-25"}), "/")
        self.assertContains(self.client.get("/"), "Delivery")

    def test_distinct_seed_identities_have_only_assigned_workspace_access(self):
        seed()
        northline = Workspace.objects.get(fixture_key="northline-example")
        other = Workspace.objects.get(fixture_key="isolation-example")
        for name in ["maya", "daniel", "priya"]:
            with self.subTest(name=name):
                browser = Client()
                self.assertTrue(browser.login(username=f"demo.{name}", password=EXAMPLE_PASSWORD))
                self.assertContains(browser.get(reverse("workspace", args=[northline.pk])), "Northline")
                self.assertEqual(browser.get(reverse("workspace", args=[other.pk])).status_code, 404)
                self.assertEqual(browser.get(reverse("people", args=[northline.pk])).status_code, 200 if name == "maya" else 403)
                self.assertNotContains(browser.get("/"), other.name)
        self.assertEqual(northline.memberships.get(user__username="demo.priya").account.name, "Cedar Retail")

    def test_administrator_assigns_and_edits_scoped_membership_through_forms(self):
        seed()
        workspace = Workspace.objects.get(fixture_key="northline-example")
        maya = workspace.memberships.get(is_admin=True)
        self.client.force_login(maya.user)
        guest = get_user_model().objects.create_user("real-reviewer")
        self.client.post(reverse("account_create", args=[workspace.pk]), {"name": "Indigo"})
        account = workspace.accounts.get(name="Indigo")
        add = reverse("member_add", args=[workspace.pk])
        data = {"username": guest.username, "role": "viewer", "account": account.pk}
        self.assertContains(self.client.post(add, {**data, "account": ""}), "Choose the customer account")
        self.assertContains(self.client.post(add, {**data, "is_admin": "on"}), "Only an internal team")
        other = Account.objects.get(name="Linden Supply")
        self.assertContains(self.client.post(add, {**data, "account": other.pk}), "Select a valid choice")
        self.assertRedirects(self.client.post(add, data), reverse("people", args=[workspace.pk]))
        target = workspace.memberships.get(user=guest)
        self.assertEqual(target.account_id, account.pk)
        response = self.client.post(reverse("member_edit", args=[workspace.pk, target.pk]), {"role": "lead", "account": ""})
        self.assertEqual(response.status_code, 302)
        target.refresh_from_db()
        self.assertEqual((target.role, target.account_id), ("lead", None))
        self.assertContains(self.client.post(reverse("member_edit", args=[workspace.pk, maya.pk]), {"role": "engineer"}),
                            "Assign another administrator")

    def test_direct_management_writes_check_actor_and_workspace(self):
        seed()
        northline = Workspace.objects.get(fixture_key="northline-example")
        robin = get_user_model().objects.get(username="demo.robin")
        self.client.force_login(robin)
        self.assertEqual(self.client.post(reverse("account_create", args=[northline.pk]), {"name": "Unauthorized"}).status_code, 404)
        own = Workspace.objects.get(fixture_key="isolation-example")
        member = northline.memberships.get(user__username="demo.daniel")
        self.assertEqual(self.client.post(reverse("member_edit", args=[own.pk, member.pk]), {"role": "engineer"}).status_code, 404)
        self.client.force_login(member.user)
        self.assertEqual(self.client.post(reverse("account_create", args=[northline.pk]), {"name": "Unauthorized"}).status_code, 403)
        self.assertFalse(Account.objects.filter(name="Unauthorized").exists())

    def test_seed_is_repeatable_and_reset_preserves_unrelated_workspace_and_identity(self):
        seed()
        own = Workspace.objects.create(name="Northline")
        personal = Account.objects.create(name="Personal", workspace=own)
        user = get_user_model().objects.create_user("operator", password="Library-Green-80")
        record = Membership.objects.create(workspace=own, user=user, role="engineer", is_admin=True)
        demo = Workspace.objects.get(fixture_key="northline-example")
        demo_extra = demo.accounts.create(name="Reset this")
        other = Workspace.objects.get(fixture_key="isolation-example")
        other_extra = other.accounts.create(name="Keep this")
        seed()
        self.assertEqual(Workspace.objects.count(), 3)
        self.assertEqual(ExampleIdentity.objects.count(), 4)
        self.assertTrue(Account.objects.filter(pk=demo_extra.pk).exists())
        seed("--reset")
        for pk in [other_extra.pk, personal.pk]:
            self.assertTrue(Account.objects.filter(pk=pk).exists())
        self.assertFalse(Account.objects.filter(pk=demo_extra.pk).exists())
        self.assertTrue(Membership.objects.filter(pk=record.pk).exists())
        self.assertTrue(user.check_password("Library-Green-80"))
        self.assertEqual(ExampleIdentity.objects.count(), 4)

    def test_seed_refuses_to_claim_preexisting_user_and_registration_reserves_example_names(self):
        response = self.client.post("/register/", {"username": "Demo.Maya", "password1": "Sample-Cloud-91", "password2": "Sample-Cloud-91"})
        self.assertContains(response, "reserved demo.* namespace")
        existing = get_user_model().objects.create_user("demo.maya", password="Local-Rock-84")
        with self.assertRaisesMessage(CommandError, "reserved example username already exists"):
            seed()
        existing.refresh_from_db()
        self.assertTrue(existing.check_password("Local-Rock-84"))
        self.assertFalse(Workspace.objects.exists())

    def test_error_navigation_uses_only_an_existing_viewer_membership(self):
        seed()
        northline = Workspace.objects.get(fixture_key="northline-example")
        other = Workspace.objects.get(fixture_key="isolation-example")
        self.client.force_login(northline.memberships.get(user__username="demo.priya").user)
        restricted = self.client.get(reverse("people", args=[northline.pk]))
        self.assertContains(restricted, reverse("review_queue", args=[northline.pk]), status_code=403)
        self.assertNotContains(restricted, reverse("retention", args=[northline.pk]), status_code=403)
        missing = self.client.get(reverse("workspace", args=[other.pk]))
        self.assertNotContains(missing, other.name, status_code=404)
        self.assertNotContains(missing, 'class="workspace-menu"', status_code=404)
