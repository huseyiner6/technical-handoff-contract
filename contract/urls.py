from django.contrib.auth.views import LoginView, LogoutView
from django.urls import path

from handoff import deal_views, delivery_views, review_views, scope_views, views
from handoff.forms import LocalAuthenticationForm

handler403 = views.permission_denied
handler404 = views.page_not_found

urlpatterns = [
    path("", views.home, name="home"),
    path("sign-in/", LoginView.as_view(template_name="handoff/auth.html", authentication_form=LocalAuthenticationForm, redirect_authenticated_user=True), name="login"),
    path("sign-out/", LogoutView.as_view(), name="logout"),
    path("register/", views.register, name="register"),
    path("workspaces/new/", views.create_workspace, name="workspace_create"),
    path("w/<int:workspace_id>/", views.workspace, name="workspace"),
    path("w/<int:workspace_id>/people/", views.people, name="people"),
    path("w/<int:workspace_id>/people/add/", views.member_form, name="member_add"),
    path("w/<int:workspace_id>/people/<int:member_id>/edit/", views.member_form, name="member_edit"),
    path("w/<int:workspace_id>/accounts/new/", views.create_account, name="account_create"),
]

deal = "w/<int:workspace_id>/handoffs/"
draft = deal + "<int:handoff_id>/"
source = draft + "sources/<int:source_id>/"
urlpatterns += [
    path(deal + "new/", deal_views.handoff_form, name="handoff_create"),
    path(draft, deal_views.handoff_detail, name="handoff_detail"),
    path(draft + "edit/", deal_views.handoff_form, name="handoff_edit"),
    path(draft + "sources/new/", deal_views.evidence_form, name="evidence_create"),
    path(source + "revise/", deal_views.evidence_form, name="evidence_revise"),
    path(source + "<int:revision_id>/", deal_views.evidence_detail, name="evidence_detail"),
]


version = draft + "versions/<int:version_id>/"
urlpatterns += [
    path("w/<int:workspace_id>/reviews/", review_views.review_queue, name="review_queue"),
    path(draft + "submit/", review_views.submit_candidate, name="submit_candidate"),
    path(draft + "customer-preview/", review_views.draft_preview, name="draft_preview"),
    path(version + "amend/", review_views.start_amendment, name="start_amendment"),
    path(version, review_views.version_detail, name="version_detail"),
    path(version + "customer-preview/", review_views.version_detail, {"preview": True}, name="version_preview"),
    path(version + "invitations/<uuid:token>/", review_views.version_detail, name="invited_version"),
    path(version + "recipients/<int:member_id>/", review_views.manage_invitation, name="manage_invitation"),
]

scope = draft + "scope/"
urlpatterns += [
    path(scope, scope_views.scope_matrix, name="scope_matrix"),
    path(scope + "readiness/", scope_views.scope_matrix, {"check": True}, name="readiness"),
    path(scope + "plan/", scope_views.scope_form, {"kind": "plan"}, name="scope_plan"),
    path(scope + "requirements/new/", scope_views.scope_form, {"kind": "requirement"}, name="requirement_add"),
    path(scope + "requirements/<int:requirement_id>/<slug:kind>/new/", scope_views.scope_form, name="scope_add"),
    path(scope + "poc/<int:revision_id>/disposition/", scope_views.scope_form, {"kind": "poc"}, name="poc_edit"),
    path(scope + "<slug:kind>/<int:item_id>/remove/", scope_views.remove_scope_item, name="scope_remove"),
    path(scope + "<slug:kind>/<int:item_id>/edit/", scope_views.scope_form, name="scope_edit"),
]

urlpatterns += [
    path(version + "delivery/", delivery_views.delivery_page, name="delivery_page"),
    path(version + "delivery/download/<slug:extension>/", delivery_views.delivery_page, name="delivery_file"),
    path(version + "history/", delivery_views.history, name="version_history"),
    path(draft + "history/", delivery_views.history, name="handoff_history"),
    path("w/<int:workspace_id>/retention/", delivery_views.retention, name="retention"),
    path(source + "<int:revision_id>/remove/", delivery_views.remove_capture, name="remove_capture"),
]
