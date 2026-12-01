import json
from pathlib import Path

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from handoff.drafts import record_event
from handoff.models import Account, ExampleIdentity, Handoff, Membership, SourceRevision, Workspace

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
            if workspace.fixture_key == "northline-example":
                self.seed_handoff(workspace)
        self.stdout.write(self.style.SUCCESS("Fictional workspaces and local identities are ready."))

    @staticmethod
    def seed_handoff(workspace):
        fixture = json.loads(FIXTURE.with_name("cedar-evidence.json").read_text())
        sources = fixture.pop("sources")
        author = workspace.memberships.get(user__username="demo.maya")
        handoff, created = Handoff.objects.get_or_create(
            workspace=workspace, fixture_key="cedar-invoice", defaults={
                **fixture, "owner": author, "account": workspace.accounts.get(name="Cedar Retail"),
                "lead": workspace.memberships.get(user__username="demo.daniel"),
                "customer_reviewer": workspace.memberships.get(user__username="demo.priya"),
            }
        )
        if created:
            record_event(handoff, author.user, "draft.created", item_id=f"H-{handoff.pk}")
            for row in sources:
                source = handoff.sources.create(category=row["category"])
                for number, fields in enumerate(row["revisions"], 1):
                    revision = SourceRevision.objects.create(source=source, number=number, author=author.user, **fields)
                    handoff.revision += 1
                    action = "source.captured" if number == 1 else "source.revised"
                    record_event(handoff, author.user, action, item_id=f"S-{source.pk}/REV-{revision.pk}")
        elif handoff.outcome or handoff.requirements.exists() or handoff.events.filter(action__startswith="scope.").exists():
            return
        # Upgrade a previously seeded evidence-only draft using its original, unaltered captures.
        refs = {}
        for row in sources:
            matches = SourceRevision.objects.filter(source__handoff=handoff, source__category=row["category"],
                                                    number=len(row["revisions"]), **row["revisions"][-1])
            if matches.count() != 1:
                return
            refs[row["category"]] = matches.get()
        scope = json.loads(FIXTURE.with_name("cedar-scope.json").read_text())
        handoff.outcome = scope["outcome"]
        handoff.revision += 1
        requirement = handoff.requirements.create(number=17, title=scope["requirement"], owner=author, rationale=scope["rationale"])
        for category, relation in (("discovery", "contradicts"), ("poc", "qualifies"), ("sow", "supports")):
            requirement.evidence.create(revision=refs[category], relation=relation)
        requirement.conflicts.create(first=refs["discovery"], second=refs["sow"], disputed_claim=scope["disputed_claim"],
                                     material=True, commercial=True)
        record_event(handoff, author.user, "scope.example.prepared", item_id=requirement.item_id)
        handoff.save(update_fields=["outcome", "revision", "updated_at"])
