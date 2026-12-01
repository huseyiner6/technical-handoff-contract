from django.core.exceptions import PermissionDenied
from django.shortcuts import get_object_or_404

from .models import Membership


def memberships_for(actor):
    if not actor.is_authenticated:
        return Membership.objects.none()
    return Membership.objects.select_related("workspace", "user", "account").filter(user=actor)


def workspace_member(actor, workspace_id, *, admin=False):
    membership = get_object_or_404(memberships_for(actor), workspace_id=workspace_id)
    if admin and not membership.is_admin:
        raise PermissionDenied
    return membership
