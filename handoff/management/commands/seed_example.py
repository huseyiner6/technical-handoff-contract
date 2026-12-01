import json
from pathlib import Path

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from handoff.models import Account, ExampleIdentity, Membership, Workspace

FIXTURE = Path(settings.BASE_DIR) / "examples" / "workspaces.json"
EXAMPLE_PASSWORD = "Nightly-Example-500"


class Command(BaseCommand):
    help = "Load the optional fictional identities and workspaces. Reset replaces Northline only."

    def add_arguments(self, parser):
        parser.add_argument("--reset", action="store_true", help="Delete and rebuild only the marked Northline example workspace.")

    @transaction.atomic
    def handle(self, *args, **options):
        fixtures = json.loads(FIXTURE.read_text())
        if options["reset"]:
            Workspace.objects.filter(fixture_key="northline-example").delete()
        for record in fixtures:
            workspace, _ = Workspace.objects.get_or_create(fixture_key=record["key"], defaults={"name": record["name"]})
            for account_name in record["accounts"]:
                Account.objects.get_or_create(workspace=workspace, name=account_name)
            for row in record["people"]:
                identity = ExampleIdentity.objects.filter(key=row["username"]).select_related("user").first()
                if identity:
                    user = identity.user
                else:
                    user_model = get_user_model()
                    if user_model.objects.filter(username__iexact=row["username"]).exists():
                        raise CommandError("A reserved example username already exists outside the fixture. No changes applied.")
                    user = user_model.objects.create_user(username=row["username"], first_name=row["name"], password=EXAMPLE_PASSWORD)
                    ExampleIdentity.objects.create(key=row["username"], user=user)
                account = workspace.accounts.get(name=row["account"]) if row.get("account") else None
                Membership.objects.get_or_create(workspace=workspace, user=user, defaults={
                    "role": row["role"], "is_admin": row.get("admin", False), "account": account,
                })
        self.stdout.write(self.style.SUCCESS("Fictional workspaces and local identities are ready."))
