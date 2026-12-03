"""Photo app settings, read from PHOTOS_* entries in the host project's settings.

Values are looked up on every access, so override_settings works in tests.
"""
from django.conf import settings

DEFAULTS = {
    "SITE_NAME": "Photos",
    # From address for password reset emails; None → DEFAULT_FROM_EMAIL.
    "FROM_EMAIL": None,
    "GCS_BUCKET": "",
    # google.oauth2 credentials used to sign URLs. None → the project's
    # GS_CREDENTIALS (django-storages) if set, else Application Default Credentials.
    "GCS_CREDENTIALS": None,
    "MAX_UPLOAD_BYTES": 25 * 1024 * 1024,
    "SIGNED_URL_TTL": 30 * 60,  # seconds a signed GET URL stays valid
    "SIGNED_PUT_TTL": 15 * 60,
    "ALLOWED_UPLOAD_TYPES": {"image/jpeg": "jpg", "image/webp": "webp"},
    "PENDING_UPLOAD_MAX_AGE_HOURS": 24,
    "PER_PAGE": 60,
}


class _PhotoSettings:
    def __getattr__(self, name):
        if name not in DEFAULTS:
            raise AttributeError(name)
        value = getattr(settings, f"PHOTOS_{name}", DEFAULTS[name])
        if name == "GCS_CREDENTIALS" and value is None:
            value = getattr(settings, "GS_CREDENTIALS", None)
        return value


photo_settings = _PhotoSettings()
