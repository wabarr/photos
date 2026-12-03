from django.conf import settings
from django.core.checks import Error, Warning, register

from .conf import photo_settings


def _default_mail_backend():
    mailers = getattr(settings, "MAILERS", None)
    if mailers:
        return (mailers.get("default") or {}).get("BACKEND", "")
    return getattr(settings, "EMAIL_BACKEND", "")


@register()
def photos_config(app_configs, **kwargs):
    issues = []
    if not photo_settings.GCS_BUCKET:
        issues.append(Error(
            "PHOTOS_GCS_BUCKET isn't set, so photos can't be uploaded or shown.",
            hint="Set PHOTOS_GCS_BUCKET to the photo app's private bucket.",
            id="photos.E001",
        ))
    backend = _default_mail_backend()
    if not settings.DEBUG and backend.endswith(("console.EmailBackend", "dummy.EmailBackend")):
        issues.append(Warning(
            "The default mailer doesn't send email, so photo-site password reset emails "
            "will only appear in the server log.",
            hint="Configure an SMTP mailer in MAILERS['default'] (see the photo app's INSTALL.md).",
            id="photos.W001",
        ))
    return issues
