from django.conf import settings
from django.db import models


class Workspace(models.Model):
    name = models.CharField(max_length=120)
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
    def is_guest(self):
        return self.role in (self.Role.CUSTOMER, self.Role.VIEWER)


class ExampleIdentity(models.Model):
    """Mark the users provisioned by the optional local example command."""
    key = models.SlugField(unique=True)
    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
