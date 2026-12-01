import uuid

from django.conf import settings
from django.db import models


class Workspace(models.Model):
    name = models.CharField(max_length=120)
    raw_retention_days = models.PositiveIntegerField(null=True, blank=True)
    fixture_key = models.CharField(max_length=64, unique=True, null=True, editable=False)

    class Meta:
        ordering = ["name", "pk"]

    def __str__(self):
        return self.name


class Account(models.Model):
    workspace = models.ForeignKey(Workspace, on_delete=models.CASCADE, related_name="accounts")
    name = models.CharField(max_length=120)

    class Meta:
        ordering = ["name", "pk"]
        constraints = [models.UniqueConstraint(fields=["workspace", "name"], name="unique_account_name")]

    def __str__(self):
        return self.name


class Membership(models.Model):
    class Role(models.TextChoices):
        ENGINEER = "engineer", "Solutions engineer"
        LEAD = "lead", "Implementation lead"
        AE = "ae", "Account executive"
        PM = "pm", "Project manager"
        CUSTOMER = "customer", "Customer technical owner"
        VIEWER = "viewer", "Customer viewer"

    workspace = models.ForeignKey(Workspace, on_delete=models.CASCADE, related_name="memberships")
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="memberships")
    role = models.CharField(max_length=16, choices=Role)
    is_admin = models.BooleanField(default=False)
    account = models.ForeignKey(Account, null=True, blank=True, on_delete=models.CASCADE, related_name="memberships")

    class Meta:
        ordering = ["user__username"]
        constraints = [
            models.UniqueConstraint(fields=["workspace", "user"], name="unique_workspace_member"),
            models.CheckConstraint(
                condition=(models.Q(role__in=["customer", "viewer"], account__isnull=False, is_admin=False)
                           | models.Q(role__in=["engineer", "lead", "ae", "pm"], account__isnull=True)),
                name="valid_workspace_role_and_account",
            ),
        ]

    @property
    def display_name(self):
        return self.user.get_full_name() or self.user.username

    @property
    def is_guest(self):
        return self.role in (self.Role.CUSTOMER, self.Role.VIEWER)


class ExampleIdentity(models.Model):
    """Mark the users provisioned by the optional local example command."""
    key = models.SlugField(unique=True)
    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)


class Handoff(models.Model):
    workspace = models.ForeignKey(Workspace, on_delete=models.CASCADE, related_name="handoffs")
    fixture_key = models.CharField(max_length=64, blank=True, editable=False)
    account = models.ForeignKey(Account, null=True, blank=True, on_delete=models.SET_NULL)
    opportunity = models.CharField(max_length=180, blank=True)
    crm_reference = models.CharField(max_length=500, blank=True)
    crm_context = models.TextField(blank=True)
    signature_date = models.DateField(null=True, blank=True)
    owner = models.ForeignKey(Membership, null=True, blank=True, on_delete=models.SET_NULL, related_name="owned_handoffs")
    lead = models.ForeignKey(Membership, null=True, blank=True, on_delete=models.SET_NULL, related_name="delivery_handoffs")
    customer_contact = models.CharField(max_length=180, blank=True)
    customer_reviewer = models.ForeignKey(Membership, null=True, blank=True, on_delete=models.SET_NULL, related_name="customer_handoffs")
    contributors = models.ManyToManyField(Membership, blank=True, related_name="contributed_handoffs")
    viewers = models.ManyToManyField(Membership, blank=True, related_name="viewable_handoffs")
    outcome = models.TextField(blank=True)
    go_live = models.TextField(blank=True)
    go_live_criteria = models.ManyToManyField("Criterion", blank=True, related_name="+")
    go_live_dependencies = models.ManyToManyField("ScopeNote", blank=True, related_name="+")
    current_version = models.ForeignKey("ContractVersion", null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    revision = models.PositiveIntegerField(default=1)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-updated_at", "-pk"]
        constraints = [models.UniqueConstraint(fields=["workspace", "fixture_key"], condition=~models.Q(fixture_key=""),
                                               name="unique_handoff_fixture")]

    def __str__(self):
        return self.opportunity or self.crm_reference or f"Handoff {self.pk}"

    def missing_details(self):
        needed = []
        if not self.account_id:
            needed.append(("account", "Customer account"))
        if not self.opportunity and not self.crm_reference:
            needed.append(("opportunity", "Opportunity name or reference"))
        if not self.owner_id or self.owner.role != Membership.Role.ENGINEER:
            needed.append(("owner", "Handoff owner"))
        if not self.lead_id or self.lead.role != Membership.Role.LEAD:
            needed.append(("lead", "Implementation lead"))
        if not self.customer_contact and not self.customer_reviewer_id:
            needed.append(("customer_contact", "Customer contact"))
        reviewer = self.customer_reviewer
        if not reviewer or reviewer.role != Membership.Role.CUSTOMER or reviewer.account_id != self.account_id:
            needed.append(("customer_reviewer", "Customer technical reviewer"))
        return needed

    @property
    def active_candidate(self):
        return self.versions.filter(state__in=ContractVersion.ACTIVE).first()

    @property
    def draft_open(self):
        return (not self.current_version_id or self.pending_change is not None) and not self.active_candidate

    @property
    def pending_change(self):
        if self.current_version_id:
            return getattr(self.current_version, "change_request", None)
        return None

    @property
    def next_version_number(self):
        last_number = self.versions.values_list("number", flat=True).first()
        return (last_number or 0) + 1

    @property
    def next_action(self):
        candidate = self.active_candidate
        if candidate:
            reviewer = candidate.lead if candidate.state == ContractVersion.State.INTERNAL else candidate.customer
            return f"Awaiting {reviewer.display_name} · {candidate.get_state_display()}"
        if self.pending_change:
            return f"Prepare amendment v{self.next_version_number} for review"
        if self.current_version_id:
            return f"View accepted v{self.current_version.number}"
        latest = self.versions.first()
        if latest and latest.state == ContractVersion.State.CHANGES:
            return f"Address changes requested on {latest.reference}"
        if self.missing_details():
            return "Complete deal details"
        if not self.sources.exists():
            return "Capture evidence"
        return "Prepare scope"


class Source(models.Model):
    class Category(models.TextChoices):
        CRM = "crm", "CRM record"
        DISCOVERY = "discovery", "Discovery transcript"
        DEMO = "demo", "Demo transcript"
        POC = "poc", "POC criteria and results"
        DIAGRAM = "diagram", "Solution diagram"
        SECURITY = "security", "Security answer"
        PROPOSAL = "proposal", "Proposal"
        SOW = "sow", "Statement of work"
        GAP = "gap", "Product gap"
        EXCEPTION = "exception", "Exception"
        WORKAROUND = "workaround", "Promised workaround"
        CLARIFICATION = "clarification", "Clarification"

    handoff = models.ForeignKey(Handoff, on_delete=models.CASCADE, related_name="sources")
    category = models.CharField(max_length=20, choices=Category)


class SourceRevision(models.Model):
    class Kind(models.TextChoices):
        QUOTE = "quote", "Direct quotation"
        OBSERVATION = "observation", "Operator observation"

    class Result(models.TextChoices):
        PASSED = "passed", "Passed"
        PARTIAL = "partial", "Partial"
        FAILED = "failed", "Failed"
        UNTESTED = "untested", "Untested"

    source = models.ForeignKey(Source, on_delete=models.CASCADE, related_name="revisions")
    number = models.PositiveIntegerField()
    title = models.CharField(max_length=180)
    origin = models.CharField(max_length=180)
    source_version = models.CharField(max_length=120, blank=True)
    locator = models.CharField(max_length=250)
    external_url = models.URLField(max_length=1000, blank=True)
    kind = models.CharField(max_length=16, choices=Kind)
    private_excerpt = models.TextField()
    published_excerpt = models.TextField(blank=True)
    criterion = models.TextField(blank=True)
    expected = models.TextField(blank=True)
    observed = models.TextField(blank=True)
    result = models.CharField(max_length=10, choices=Result, blank=True)
    raw_removed_at = models.DateTimeField(null=True, editable=False)
    shared_removed_at = models.DateTimeField(null=True, editable=False)
    captured_at = models.DateTimeField(auto_now_add=True)
    author = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)

    class Meta:
        ordering = ["-number"]
        constraints = [models.UniqueConstraint(fields=["source", "number"], name="unique_source_revision")]


class AuditEvent(models.Model):
    handoff = models.ForeignKey(Handoff, on_delete=models.CASCADE, related_name="events")
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    action = models.CharField(max_length=64)
    occurred_at = models.DateTimeField(auto_now_add=True)
    item_id = models.CharField(max_length=100, blank=True)
    version_ref = models.CharField(max_length=100, blank=True)
    reason = models.TextField(blank=True)
    correlation_id = models.UUIDField(default=uuid.uuid4, editable=False)

    class Meta:
        ordering = ["occurred_at", "pk"]


class Requirement(models.Model):
    class Decision(models.TextChoices):
        UNRESOLVED = "unresolved", "Unresolved"
        IN = "in", "In scope"
        OUT = "out", "Out of scope"

    handoff = models.ForeignKey(Handoff, on_delete=models.CASCADE, related_name="requirements")
    number = models.PositiveIntegerField()
    title = models.CharField(max_length=200)
    decision = models.CharField(max_length=10, choices=Decision, default=Decision.UNRESOLVED)
    owner = models.ForeignKey(Membership, null=True, blank=True, on_delete=models.SET_NULL)
    rationale = models.TextField(blank=True)

    class Meta:
        ordering = ["number"]
        constraints = [models.UniqueConstraint(fields=["handoff", "number"], name="unique_requirement_number")]

    @property
    def item_id(self):
        return f"R-{self.number}"

    def __str__(self):
        return f"{self.item_id} · {self.title}"


class RequirementEvidence(models.Model):
    class Relation(models.TextChoices):
        SUPPORTS = "supports", "Supports"
        QUALIFIES = "qualifies", "Qualifies"
        CONTRADICTS = "contradicts", "Contradicts"

    requirement = models.ForeignKey(Requirement, on_delete=models.CASCADE, related_name="evidence")
    revision = models.ForeignKey(SourceRevision, on_delete=models.CASCADE, related_name="requirement_links")
    relation = models.CharField(max_length=15, choices=Relation)

    class Meta:
        ordering = ["pk"]
        constraints = [models.UniqueConstraint(fields=["requirement", "revision"], name="unique_evidence_reference")]


class Criterion(models.Model):
    handoff = models.ForeignKey(Handoff, on_delete=models.CASCADE, related_name="criteria")
    requirement = models.ForeignKey(Requirement, on_delete=models.CASCADE, related_name="criteria")
    number = models.PositiveIntegerField()
    title = models.CharField(max_length=200)
    conditions = models.TextField(blank=True)
    procedure = models.TextField(blank=True)
    pass_rule = models.TextField(blank=True)
    owner = models.ForeignKey(Membership, null=True, blank=True, on_delete=models.SET_NULL)

    class Meta:
        ordering = ["number"]
        constraints = [models.UniqueConstraint(fields=["handoff", "number"], name="unique_criterion_number")]

    @property
    def item_id(self):
        return f"AC-{self.number}"

    def __str__(self):
        return f"{self.item_id} · {self.title}"


class ScopeNote(models.Model):
    class Kind(models.TextChoices):
        OBLIGATION = "obligation", "Obligation"
        DEPENDENCY = "dependency", "Dependency"
        RISK = "risk", "Risk"
        ASSUMPTION = "assumption", "Assumption"
        GAP = "gap", "Product gap"
        EXCEPTION = "exception", "Exception"
        WORKAROUND = "workaround", "Workaround"
        EXCLUSION = "exclusion", "Exclusion"

    class Status(models.TextChoices):
        RECORDED = "recorded", "Recorded"
        OPEN = "open", "Open"
        COMPLETE = "complete", "Completed"

    requirement = models.ForeignKey(Requirement, on_delete=models.CASCADE, related_name="notes")
    kind = models.CharField(max_length=16, choices=Kind)
    description = models.TextField()
    status = models.CharField(max_length=12, choices=Status, default=Status.RECORDED)
    consequence = models.TextField(blank=True)
    owner = models.ForeignKey(Membership, null=True, blank=True, on_delete=models.SET_NULL)
    action = models.TextField(blank=True)
    due_point = models.CharField(max_length=220, blank=True)

    @property
    def item_id(self):
        return f"N-{self.pk}"

    def __str__(self):
        return f"{self.item_id} · {self.description}"


class Conflict(models.Model):
    requirement = models.ForeignKey(Requirement, on_delete=models.CASCADE, related_name="conflicts")
    first = models.ForeignKey(SourceRevision, on_delete=models.CASCADE, related_name="+")
    second = models.ForeignKey(SourceRevision, on_delete=models.CASCADE, related_name="+")
    disputed_claim = models.TextField()
    material = models.BooleanField(default=True)
    commercial = models.BooleanField(default=False)
    resolution = models.TextField(blank=True)
    parties = models.CharField(max_length=250, blank=True)
    resolved_on = models.DateField(null=True, blank=True)
    basis = models.ForeignKey(SourceRevision, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    recorded_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+")

    @property
    def item_id(self):
        return f"I-{self.pk}"


class PocDisposition(models.Model):
    revision = models.OneToOneField(SourceRevision, on_delete=models.CASCADE, related_name="disposition")
    criterion = models.ForeignKey(Criterion, null=True, blank=True, on_delete=models.SET_NULL, related_name="poc_mappings")
    exclusion = models.TextField(blank=True)
    limitation = models.TextField(blank=True)

    @property
    def item_id(self):
        return f"POC-{self.revision_id}"


class ContractVersion(models.Model):
    class State(models.TextChoices):
        INTERNAL = "internal", "Internal review"
        CUSTOMER = "customer", "Customer review"
        ACCEPTED = "accepted", "Accepted"
        CHANGES = "changes", "Changes requested"
        WITHDRAWN = "withdrawn", "Withdrawn"
        SUPERSEDED = "superseded", "Superseded"

    ACTIVE = (State.INTERNAL, State.CUSTOMER)
    handoff = models.ForeignKey(Handoff, on_delete=models.CASCADE, related_name="versions")
    number = models.PositiveIntegerField()
    draft_revision = models.PositiveIntegerField()
    parent = models.ForeignKey("self", null=True, on_delete=models.SET_NULL, related_name="successors")
    state = models.CharField(max_length=16, choices=State, default=State.INTERNAL)
    internal = models.JSONField()
    shared = models.JSONField()
    lead = models.ForeignKey(Membership, on_delete=models.CASCADE, related_name="internal_reviews")
    customer = models.ForeignKey(Membership, on_delete=models.CASCADE, related_name="customer_reviews")
    created_at = models.DateTimeField(auto_now_add=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)

    class Meta:
        ordering = ["-number"]
        constraints = [
            models.UniqueConstraint(fields=["handoff", "number"], name="unique_handoff_version"),
            models.UniqueConstraint(fields=["handoff"], condition=models.Q(state__in=["internal", "customer"]), name="one_active_review"),
            models.UniqueConstraint(fields=["handoff"], condition=models.Q(state="accepted"), name="one_accepted_version"),
            models.CheckConstraint(condition=~models.Q(lead=models.F("customer")), name="distinct_named_reviewers"),
        ]

    @property
    def reference(self):
        return f"v{self.number}"


class ChangeRequest(models.Model):
    # A baseline can have one successor in progress. Returns for correction keep this
    # request and freeze a fresh candidate against the same original baseline.
    predecessor = models.OneToOneField(ContractVersion, on_delete=models.CASCADE, related_name="change_request")
    requester = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    requester_name = models.CharField(max_length=310)
    created_at = models.DateTimeField(auto_now_add=True)
    rationale = models.TextField()
    affected_ids = models.JSONField()
    impact = models.TextField()


class ReviewDecision(models.Model):
    class Action(models.TextChoices):
        APPROVE = "approve", "Approved for delivery"
        ACKNOWLEDGE = "acknowledge", "Acknowledged in full"
        CHANGES = "changes", "Requested changes"
        WITHDRAW = "withdraw", "Withdrew from review"

    version = models.ForeignKey(ContractVersion, on_delete=models.CASCADE, related_name="decisions")
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    actor_name = models.CharField(max_length=310)
    action = models.CharField(max_length=16, choices=Action)
    occurred_at = models.DateTimeField(auto_now_add=True)
    item_id = models.CharField(max_length=100, blank=True)
    reason = models.TextField(blank=True)

    class Meta:
        ordering = ["occurred_at", "pk"]
        constraints = [models.UniqueConstraint(fields=["version", "action"], name="one_version_action")]


class ReviewInvitation(models.Model):
    version = models.ForeignKey(ContractVersion, on_delete=models.CASCADE, related_name="invitations")
    member = models.ForeignKey(Membership, on_delete=models.CASCADE, related_name="review_invitations")
    token = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    issued_at = models.DateTimeField(auto_now_add=True)
    expires_at = models.DateTimeField()
    revoked_at = models.DateTimeField(null=True)

    class Meta:
        ordering = ["-issued_at", "-pk"]
        constraints = [
            models.UniqueConstraint(fields=["version", "member"], condition=models.Q(revoked_at__isnull=True),
                                    name="one_current_invitation")
        ]


class DeliveryExport(models.Model):
    version = models.ForeignKey(ContractVersion, on_delete=models.CASCADE, related_name="exports")
    schema_version = models.PositiveSmallIntegerField()
    digest = models.CharField(max_length=64)
    version_url = models.URLField(max_length=500)
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    generated_at = models.DateTimeField(auto_now_add=True)
    restricted_at = models.DateTimeField(null=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["version", "digest"], name="unique_version_export")]


class DeliveryReceipt(models.Model):
    export = models.OneToOneField(DeliveryExport, on_delete=models.CASCADE, related_name="receipt")
    destination = models.CharField(max_length=500)
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    confirmed_at = models.DateTimeField(auto_now_add=True)


class Kickoff(models.Model):
    handoff = models.OneToOneField(Handoff, on_delete=models.CASCADE, related_name="kickoff")
    version = models.ForeignKey(ContractVersion, on_delete=models.CASCADE, related_name="kickoffs")
    held_on = models.DateField()
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    recorded_at = models.DateTimeField(auto_now_add=True)
