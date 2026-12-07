from django.contrib import admin
from django.contrib.auth import views as auth_views
from django.urls import include, path

from exchange import views

urlpatterns = [
    path("admin/", admin.site.urls),
    path("accounts/login/", auth_views.LoginView.as_view(template_name="registration/login.html"), name="login"),
    path(
        "accounts/password-reset/",
        views.password_reset_request,
        name="password_reset",
    ),
    path(
        "accounts/password-reset/verify/",
        views.password_reset_verify,
        name="password-reset-verify",
    ),
    path(
        "accounts/password-reset/resend/",
        views.resend_password_reset_otp,
        name="resend-password-reset-otp",
    ),
    path(
        "accounts/password-reset/change/",
        views.password_reset_change,
        name="password-reset-change",
    ),
    path(
        "accounts/reset/done/",
        auth_views.PasswordResetCompleteView.as_view(
            template_name="registration/password_reset_complete.html",
        ),
        name="password_reset_complete",
    ),
    path(
        "accounts/reset/<uidb64>/<token>/",
        auth_views.PasswordResetConfirmView.as_view(
            template_name="registration/password_reset_confirm.html",
            success_url="/accounts/reset/done/",
        ),
        name="password_reset_confirm",
    ),
    path("accounts/logout/", auth_views.LogoutView.as_view(), name="logout"),
    path("accounts/signup/", views.signup, name="signup"),
    path("accounts/verify-email/", views.verify_email, name="verify-email"),
    path("accounts/verify-email/resend/", views.resend_signup_otp, name="resend-signup-otp"),
    path("", include("exchange.urls")),
]
