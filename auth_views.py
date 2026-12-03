"""Login, logout, and password views for the photo site's own hostname.

The host project serves many sites from one project, so these views avoid the
global settings that would point somewhere else:
- redirects go to this site's URL names, not LOGIN_URL / LOGIN_REDIRECT_URL;
- reset links use the request's host, not the django.contrib.sites Site (SITE_ID);
- templates live under photos/registration/ so other sites keep theirs.
"""
from django.conf import settings
from django.contrib.auth import views as auth_views
from django.contrib.auth.decorators import login_not_required
from django.http import HttpResponseRedirect
from django.urls import reverse_lazy
from django.utils.decorators import method_decorator

from .conf import photo_settings
from .decorators import photos_login_required


def reset_link_lifetime():
    """PASSWORD_RESET_TIMEOUT as words, e.g. '24 hours' or '3 days'."""
    seconds = settings.PASSWORD_RESET_TIMEOUT
    if seconds % 86400 == 0 and seconds >= 2 * 86400:
        return f"{seconds // 86400} days"
    hours = max(1, round(seconds / 3600))
    return f"{hours} hour{'s' if hours != 1 else ''}"


class LoginView(auth_views.LoginView):
    template_name = "photos/registration/login.html"
    next_page = reverse_lazy("album_list")
    redirect_authenticated_user = True


@method_decorator(login_not_required, name="dispatch")
class LogoutView(auth_views.LogoutView):
    next_page = reverse_lazy("login")


class PasswordResetView(auth_views.PasswordResetView):
    template_name = "photos/registration/password_reset_form.html"
    email_template_name = "photos/registration/password_reset_email.html"
    subject_template_name = "photos/registration/password_reset_subject.txt"
    success_url = reverse_lazy("password_reset_done")

    def form_valid(self, form):
        # Same as Django's PasswordResetView.form_valid, plus domain_override so the
        # link uses this request's host (e.g. photos.fentarr.family) rather than the
        # shared django.contrib.sites record.
        form.save(
            domain_override=self.request.get_host(),
            use_https=self.request.is_secure(),
            token_generator=self.token_generator,
            from_email=photo_settings.FROM_EMAIL,
            email_template_name=self.email_template_name,
            subject_template_name=self.subject_template_name,
            request=self.request,
            html_email_template_name=self.html_email_template_name,
            extra_email_context={
                "photos_site_name": photo_settings.SITE_NAME,
                "link_lifetime": reset_link_lifetime(),
            },
        )
        return HttpResponseRedirect(self.get_success_url())


class PasswordResetDoneView(auth_views.PasswordResetDoneView):
    template_name = "photos/registration/password_reset_done.html"
    extra_context = {"link_lifetime": reset_link_lifetime}


class PasswordResetConfirmView(auth_views.PasswordResetConfirmView):
    template_name = "photos/registration/password_reset_confirm.html"
    success_url = reverse_lazy("password_reset_complete")
    extra_context = {"link_lifetime": reset_link_lifetime}


class PasswordResetCompleteView(auth_views.PasswordResetCompleteView):
    template_name = "photos/registration/password_reset_complete.html"


@method_decorator(photos_login_required(require_access=False), name="dispatch")
class PasswordChangeView(auth_views.PasswordChangeView):
    template_name = "photos/registration/password_change_form.html"
    success_url = reverse_lazy("password_change_done")


@method_decorator(photos_login_required(require_access=False), name="dispatch")
class PasswordChangeDoneView(auth_views.PasswordChangeDoneView):
    template_name = "photos/registration/password_change_done.html"
