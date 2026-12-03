"""All Google Cloud Storage access lives here (and is mocked in tests).

Credentials come from PHOTOS_GCS_CREDENTIALS, else the project's GS_CREDENTIALS,
else Application Default Credentials. They must be a service account, so V4 URLs
can be signed locally without a network call.
"""
import hashlib
from datetime import timedelta
from functools import lru_cache

from django.core.cache import cache
from django.core.exceptions import ImproperlyConfigured

from .conf import photo_settings


@lru_cache(maxsize=1)
def _client():
    from google.cloud import storage  # imported lazily so tests/dev don't need credentials

    credentials = photo_settings.GCS_CREDENTIALS
    if credentials is None:
        return storage.Client()
    return storage.Client(credentials=credentials, project=getattr(credentials, "project_id", None))


def _bucket_name():
    name = photo_settings.GCS_BUCKET
    if not name:
        raise ImproperlyConfigured("Set PHOTOS_GCS_BUCKET to the photo app's bucket name.")
    return name


def _bucket():
    return _client().bucket(_bucket_name())


def sign_put(key, content_type, max_bytes):
    """Signed URL the browser can PUT one object to. Returns {url, headers}.

    Content-Type and the size limit are part of the signature, so GCS rejects
    uploads with a different type or a larger body.
    """
    headers = {"x-goog-content-length-range": f"0,{max_bytes}"}
    url = _bucket().blob(key).generate_signed_url(
        version="v4",
        expiration=timedelta(seconds=photo_settings.SIGNED_PUT_TTL),
        method="PUT",
        content_type=content_type,
        headers=dict(headers),  # the client library adds "Host" to the dict it's given
    )
    # Browsers refuse to set Host, so only return headers the client can actually send.
    return {"url": url, "headers": {"Content-Type": content_type, **headers}}


def set_bucket_cors(rules):
    """Replace the bucket's CORS rules (needs storage.buckets.update permission)."""
    bucket = _bucket()
    bucket.cors = rules
    bucket.patch()
    return bucket.cors


def get_bucket_cors():
    bucket = _bucket()
    bucket.reload()
    return bucket.cors


def sign_get(key, ttl=None):
    """Signed GET URL, cached for a bit less than its lifetime."""
    ttl = ttl or photo_settings.SIGNED_URL_TTL
    cache_key = "signed-get:" + hashlib.sha1(key.encode()).hexdigest()
    url = cache.get(cache_key)
    if url is None:
        url = _bucket().blob(key).generate_signed_url(
            version="v4", expiration=timedelta(seconds=ttl), method="GET"
        )
        cache.set(cache_key, url, timeout=max(ttl - 300, ttl // 2))
    return url


def blob_size(key):
    """Size in bytes if the object exists, else None."""
    blob = _bucket().get_blob(key)
    return blob.size if blob is not None else None


def copy_blob(src_key, dst_key):
    bucket = _bucket()
    bucket.copy_blob(bucket.blob(src_key), bucket, dst_key)


def delete_blobs(keys):
    keys = [k for k in keys if k]
    if not keys:
        return
    bucket = _bucket()
    with _client().batch(raise_exception=False):
        for key in keys:
            bucket.delete_blob(key)


def delete_prefix(prefix):
    if not prefix or not prefix.endswith("/"):
        raise ValueError("Refusing to delete with an empty or non-directory prefix")
    keys = [b.name for b in _client().list_blobs(_bucket_name(), prefix=prefix)]
    for i in range(0, len(keys), 100):  # GCS batch limit
        delete_blobs(keys[i : i + 100])


def photo_urls(photo):
    return {"thumb": sign_get(photo.thumb_key), "display": sign_get(photo.display_key)}
