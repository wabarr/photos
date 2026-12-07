"""JSON endpoints. Session auth + CSRF; all access checks via permissions.py."""
import json
import os
from functools import wraps

from django.contrib.auth.decorators import login_not_required
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.http import Http404, JsonResponse
from django.utils import timezone
from django.utils.dateparse import parse_datetime
from django.utils.text import slugify
from django.views.decorators.http import require_http_methods

from . import storage
from .conf import photo_settings
from .models import Album, Favorite, Photo, Role, Tag
from .permissions import get_album_or_404, get_photo_or_404, has_site_access, visible_photos


class BadRequest(Exception):
    pass


def api_view(*methods):
    """Login + site access, JSON body parsing, and JSON error responses.

    Exempt from LoginRequiredMiddleware so API clients get a 401 instead of an
    HTML redirect to a login page.
    """

    def decorator(fn):
        @login_not_required
        @require_http_methods(list(methods))
        @wraps(fn)
        def wrapper(request, *args, **kwargs):
            if not request.user.is_authenticated:
                return JsonResponse({"error": "Authentication required"}, status=401)
            if not has_site_access(request.user):
                return JsonResponse({"error": "You don't have access to the photo site"}, status=403)
            try:
                request.json = json.loads(request.body or b"{}") if request.body else {}
                if not isinstance(request.json, dict):
                    raise BadRequest("Expected a JSON object")
                return fn(request, *args, **kwargs)
            except json.JSONDecodeError:
                return JsonResponse({"error": "Invalid JSON"}, status=400)
            except BadRequest as e:
                return JsonResponse({"error": str(e)}, status=400)
            except Http404:
                return JsonResponse({"error": "Not found"}, status=404)
            except PermissionDenied:
                return JsonResponse({"error": "You don't have permission to do that"}, status=403)

        return wrapper

    return decorator


def _int(value, name, lo, hi):
    try:
        value = int(value)
    except (TypeError, ValueError):
        raise BadRequest(f"{name} must be an integer")
    if not lo <= value <= hi:
        raise BadRequest(f"{name} out of range")
    return value


def _str_list(value, name):
    if value is None:
        return []
    if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
        raise BadRequest(f"{name} must be a list of strings")
    return value


def _tags_json(photo):
    return [{"name": t.name, "slug": t.slug} for t in photo.tags.all()]


def _apply_tags(photo, add, remove):
    for name in add:
        tag = Tag.get_or_create_by_name(name)
        if tag:
            photo.tags.add(tag)
    slugs = [slugify(r) for r in remove]  # accepts tag names or slugs
    if slugs:
        photo.tags.remove(*Tag.objects.filter(slug__in=slugs))


# ---------- Uploads ----------

@api_view("POST")
def sign_upload(request, album_id):
    album, _ = get_album_or_404(request.user, album_id, Role.CONTRIBUTOR)
    data = request.json
    content_type = data.get("content_type")
    ext = photo_settings.ALLOWED_UPLOAD_TYPES.get(content_type)
    if not ext:
        raise BadRequest("Unsupported image type; upload JPEG or WebP")
    max_bytes = photo_settings.MAX_UPLOAD_BYTES
    _int(data.get("display_bytes"), "display_bytes", 1, max_bytes)
    _int(data.get("thumb_bytes"), "thumb_bytes", 1, max_bytes)
    filename = os.path.basename(str(data.get("filename", "")))[:255]

    photo = Photo(album=album, uploaded_by=request.user, original_filename=filename,
                  content_type=content_type)
    photo.build_keys(ext)
    photo.save()
    return JsonResponse({
        "photo_id": str(photo.id),
        "display": storage.sign_put(photo.display_key, content_type, max_bytes),
        "thumb": storage.sign_put(photo.thumb_key, content_type, max_bytes),
    }, status=201)


@api_view("POST")
def finalize_upload(request, photo_id):
    photo, role = get_photo_or_404(request.user, photo_id, Role.CONTRIBUTOR, include_pending=True)
    if photo.uploaded_by_id != request.user.id:
        raise PermissionDenied
    if photo.status == Photo.Status.READY:
        return JsonResponse({"id": str(photo.id), "status": photo.status})
    data = request.json
    width = _int(data.get("width"), "width", 1, 20000)
    height = _int(data.get("height"), "height", 1, 20000)
    taken_at = None
    if data.get("taken_at"):
        taken_at = parse_datetime(str(data["taken_at"]))
        if taken_at is None:
            raise BadRequest("taken_at must be an ISO 8601 datetime")
        if timezone.is_naive(taken_at):
            taken_at = timezone.make_aware(taken_at)

    sizes = [storage.blob_size(photo.display_key), storage.blob_size(photo.thumb_key)]
    if None in sizes:
        raise BadRequest("Upload not found in storage; retry the upload")

    photo.width, photo.height, photo.taken_at = width, height, taken_at
    photo.bytes = sum(sizes)
    photo.uploaded_at = timezone.now()
    photo.update_sort_date()
    photo.status = Photo.Status.READY
    photo.save()
    _apply_tags(photo, _str_list(data.get("tags"), "tags"), [])
    if not photo.album.cover_photo_id:
        Album.objects.filter(pk=photo.album_id, cover_photo__isnull=True).update(cover_photo=photo)
    return JsonResponse({"id": str(photo.id), "status": photo.status})


# ---------- Photos ----------

@api_view("PATCH", "DELETE")
def photo_detail(request, photo_id):
    if request.method == "DELETE":
        photo, _ = get_photo_or_404(request.user, photo_id, Role.OWNER)
        _delete_photos([photo])
        return JsonResponse({"deleted": [str(photo_id)]})

    photo, _ = get_photo_or_404(request.user, photo_id, Role.CONTRIBUTOR)
    data = request.json
    if "title" in data:
        photo.title = str(data["title"] or "")[:200]
    if "taken_at" in data:
        if data["taken_at"]:
            taken_at = parse_datetime(str(data["taken_at"]))
            if taken_at is None:
                raise BadRequest("taken_at must be an ISO 8601 datetime")
            photo.taken_at = taken_at if timezone.is_aware(taken_at) else timezone.make_aware(taken_at)
        else:
            photo.taken_at = None
        photo.update_sort_date()
    photo.save()
    return JsonResponse({"id": str(photo.id), "title": photo.title,
                         "taken_at": photo.taken_at.isoformat() if photo.taken_at else None})


@api_view("POST")
def photo_tags(request, photo_id):
    photo, _ = get_photo_or_404(request.user, photo_id, Role.CONTRIBUTOR)
    _apply_tags(photo, _str_list(request.json.get("add"), "add"),
                _str_list(request.json.get("remove"), "remove"))
    return JsonResponse({"id": str(photo.id), "tags": _tags_json(photo)})


@api_view("POST")
def photo_favorite(request, photo_id):
    """Star or unstar a photo for the current user. Body: {"favorite": true|false}.
    Any role can do this: favorites are personal and change nothing others see."""
    photo, _ = get_photo_or_404(request.user, photo_id, Role.VIEWER)
    favorite = request.json.get("favorite")
    if not isinstance(favorite, bool):
        raise BadRequest("favorite must be true or false")
    if favorite:
        Favorite.objects.get_or_create(user=request.user, photo=photo)
    else:
        Favorite.objects.filter(user=request.user, photo=photo).delete()
    return JsonResponse({"id": str(photo.id), "favorite": favorite})


def _photos_for_bulk(user, ids, min_role):
    ids = _str_list(ids, "photo_ids")
    if not ids or len(ids) > 500:
        raise BadRequest("photo_ids must contain 1–500 ids")
    return [get_photo_or_404(user, pid, min_role)[0] for pid in ids]


@api_view("POST")
def bulk_tag(request):
    photos = _photos_for_bulk(request.user, request.json.get("photo_ids"), Role.CONTRIBUTOR)
    add = _str_list(request.json.get("add"), "add")
    remove = _str_list(request.json.get("remove"), "remove")
    with transaction.atomic():
        for photo in photos:
            _apply_tags(photo, add, remove)
    return JsonResponse({"updated": [str(p.id) for p in photos]})


@api_view("POST")
def bulk_delete(request):
    photos = _photos_for_bulk(request.user, request.json.get("photo_ids"), Role.OWNER)
    _delete_photos(photos)
    return JsonResponse({"deleted": [str(p.id) for p in photos]})


def _delete_photos(photos):
    keys = [k for p in photos for k in (p.display_key, p.thumb_key)]
    Photo.objects.filter(pk__in=[p.pk for p in photos]).delete()
    storage.delete_blobs(keys)


@api_view("POST")
def move_photo(request, photo_id):
    photo, _ = get_photo_or_404(request.user, photo_id, Role.OWNER)
    target, _ = get_album_or_404(request.user, request.json.get("album_id"), Role.CONTRIBUTOR)
    if target.pk == photo.album_id:
        return JsonResponse({"id": str(photo.id), "album_id": str(target.id)})
    old_keys = [photo.display_key, photo.thumb_key]
    source_album = photo.album
    photo.album = target
    photo.build_keys(old_keys[0].rsplit(".", 1)[-1])
    storage.copy_blob(old_keys[0], photo.display_key)
    storage.copy_blob(old_keys[1], photo.thumb_key)
    photo.save()
    if source_album.cover_photo_id == photo.id:
        source_album.cover_photo = None
        source_album.save(update_fields=["cover_photo"])
    storage.delete_blobs(old_keys)
    return JsonResponse({"id": str(photo.id), "album_id": str(target.id)})


# ---------- Albums ----------

@api_view("PATCH", "DELETE")
def album_detail(request, album_id):
    album, _ = get_album_or_404(request.user, album_id, Role.OWNER)
    if request.method == "DELETE":
        prefix = album.storage_prefix
        album.delete()
        storage.delete_prefix(prefix)
        return JsonResponse({"deleted": str(album_id)})

    data = request.json
    if "name" in data:
        name = str(data["name"]).strip()[:200]
        if not name:
            raise BadRequest("Album name can't be empty")
        album.name = name
    if "description" in data:
        album.description = str(data["description"] or "")
    if "cover_photo_id" in data:
        if data["cover_photo_id"]:
            cover = Photo.objects.filter(pk=data["cover_photo_id"], album=album,
                                         status=Photo.Status.READY).first()
            if not cover:
                raise BadRequest("Cover photo must be a photo in this album")
            album.cover_photo = cover
        else:
            album.cover_photo = None
    album.save()
    return JsonResponse({"id": str(album.id), "name": album.name})


@api_view("GET")
def tag_suggestions(request):
    """Tag names used on photos the user can see, for autocomplete."""
    q = request.GET.get("q", "").strip()
    tags = Tag.objects.filter(photos__in=visible_photos(request.user)).distinct()
    if q:
        tags = tags.filter(name__icontains=q)
    return JsonResponse({"tags": [t.name for t in tags[:20]]})

