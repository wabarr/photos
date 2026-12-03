"""Access control. Every view and API endpoint goes through here.

Two layers:
1. Site access: the user needs the photos.use_photos permission. The host project
   shares one users table across many sites, so being logged in isn't enough.
2. Album roles: no access to an album -> 404 (so IDs don't leak);
   some access but too low a role -> 403.
"""
import uuid

from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied
from django.db.models import Q
from django.http import Http404

from .models import ROLE_RANK, Album, AlbumMembership, Photo, Role


ACCESS_PERMISSION = "photos.use_photos"


def has_site_access(user):
    return bool(user.is_authenticated and user.is_active and user.has_perm(ACCESS_PERMISSION))


def users_with_site_access():
    # The backend must be named because the host project has several (e.g. axes).
    return get_user_model().objects.with_perm(
        ACCESS_PERMISSION, backend="django.contrib.auth.backends.ModelBackend"
    )


def role_for(user, album):
    """Return the user's Role on the album, or None."""
    if not has_site_access(user):
        return None
    if album.owner_id == user.id:
        return Role.OWNER
    role = (
        AlbumMembership.objects.filter(album=album, user=user).values_list("role", flat=True).first()
    )
    return Role(role) if role else None


def has_role(role, min_role):
    return role is not None and ROLE_RANK[role] >= ROLE_RANK[min_role]


def visible_albums(user):
    if not has_site_access(user):
        return Album.objects.none()
    return Album.objects.filter(Q(owner=user) | Q(memberships__user=user)).distinct()


def albums_with_role(user, min_role):
    """Albums where the user has at least min_role."""
    if not has_site_access(user):
        return Album.objects.none()
    if min_role == Role.OWNER:
        return Album.objects.filter(owner=user)
    allowed = [r for r in (Role.VIEWER, Role.CONTRIBUTOR) if ROLE_RANK[r] >= ROLE_RANK[min_role]]
    return Album.objects.filter(
        Q(owner=user) | Q(memberships__user=user, memberships__role__in=allowed)
    ).distinct()


def visible_photos(user):
    """Ready photos in albums the user can see."""
    return Photo.objects.filter(
        status=Photo.Status.READY, album__in=visible_albums(user).values("id")
    )


def _uuid_or_404(value):
    try:
        return uuid.UUID(str(value))
    except (ValueError, TypeError, AttributeError):
        raise Http404


def get_album_or_404(user, album_id, min_role=Role.VIEWER):
    """Return (album, role). 404 if no access, 403 if role too low."""
    album = Album.objects.filter(pk=_uuid_or_404(album_id)).first()
    role = role_for(user, album) if album else None
    if role is None:
        raise Http404("Album not found")
    if not has_role(role, min_role):
        raise PermissionDenied
    return album, role


def get_photo_or_404(user, photo_id, min_role=Role.VIEWER, include_pending=False):
    """Return (photo, role) for a photo in an album the user can access."""
    qs = Photo.objects.select_related("album")
    if not include_pending:
        qs = qs.filter(status=Photo.Status.READY)
    photo = qs.filter(pk=_uuid_or_404(photo_id)).first()
    role = role_for(user, photo.album) if photo else None
    if role is None:
        raise Http404("Photo not found")
    if not has_role(role, min_role):
        raise PermissionDenied
    return photo, role
