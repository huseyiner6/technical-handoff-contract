from django.contrib.auth.views import LoginView, LogoutView
from django.urls import path

from handoff import views
from handoff.forms import LocalAuthenticationForm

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
