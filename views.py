import uuid
from datetime import datetime, time
from itertools import groupby

from django.contrib import messages
from django.core.paginator import Paginator
from django.db.models import Count, Q
from django.shortcuts import redirect, render
from django.utils import timezone
from django.utils.dateparse import parse_date
from django.views.decorators.http import require_POST

from . import storage
from .conf import photo_settings
from .decorators import photos_login_required
from .forms import AlbumForm, MemberForm
from .models import Album, AlbumMembership, Favorite, Photo, Role, Tag
from .permissions import (
    albums_with_role,
    get_album_or_404,
    users_with_site_access,
    visible_albums,
    visible_photos,
)


def _filter_photos(request, qs):
    """Apply ?tag=&fav=&sort=&from=&to= to a photo queryset. Returns (qs, filters)."""
    filters = {
        "tag": request.GET.get("tag", ""),
        "fav": request.GET.get("fav") == "1",
        "sort": "oldest" if request.GET.get("sort") == "oldest" else "newest",
        "from": request.GET.get("from", ""),
        "to": request.GET.get("to", ""),
    }
    if filters["tag"]:
        qs = qs.filter(tags__slug=filters["tag"])
    if filters["fav"]:
        qs = qs.filter(favorites__user=request.user)
    tz = timezone.get_current_timezone()
    if d := parse_date(filters["from"] or ""):
        qs = qs.filter(sort_date__gte=datetime.combine(d, time.min, tz))
    if d := parse_date(filters["to"] or ""):
        qs = qs.filter(sort_date__lte=datetime.combine(d, time.max, tz))
    qs = qs.order_by("sort_date" if filters["sort"] == "oldest" else "-sort_date")
    return qs.distinct(), filters


def _gallery_context(request, base_qs):
    qs, filters = _filter_photos(request, base_qs)
    page = Paginator(qs.select_related("album").prefetch_related("tags"),
                     photo_settings.PER_PAGE).get_page(request.GET.get("page"))
    photos = list(page.object_list)
    favorite_ids = set(
        Favorite.objects.filter(user=request.user, photo__in=photos).values_list("photo_id", flat=True)
    )
    for p in photos:
        p.urls = storage.photo_urls(p)
        p.is_favorite = p.id in favorite_ids
    months = [
        (month, list(items))
        for month, items in groupby(photos, key=lambda p: timezone.localtime(p.sort_date).strftime("%B %Y"))
    ]
    tag_chips = (
        Tag.objects.filter(photos__in=base_qs).annotate(n=Count("photos", distinct=True)).order_by("-n", "name")[:40]
    )
    query = request.GET.copy()
    query.pop("page", None)
    return {"page": page, "months": months, "filters": filters, "tag_chips": tag_chips,
            "querystring": query.urlencode()}


@photos_login_required
def album_list(request):
    user = request.user
    albums = visible_albums(user).select_related("owner", "cover_photo").annotate(
        n_photos=Count("photos", filter=Q(photos__status=Photo.Status.READY), distinct=True)
    )
    roles = dict(AlbumMembership.objects.filter(user=user).values_list("album_id", "role"))
    owned, shared = [], []
    for album in albums:
        album.cover_url = storage.sign_get(album.cover_photo.thumb_key) if album.cover_photo else None
        if album.owner_id == user.id:
            album.my_role = Role.OWNER
            owned.append(album)
        else:
            album.my_role = Role(roles[album.id])
            shared.append(album)
    return render(request, "photos/album_list.html",
                  {"owned": owned, "shared": shared, "form": AlbumForm()})


@photos_login_required
@require_POST
def album_create(request):
    form = AlbumForm(request.POST)
    if form.is_valid():
        album = form.save(commit=False)
        album.owner = request.user
        album.save()
        return redirect("album_detail", album_id=album.id)
    messages.error(request, "Album name is required.")
    return redirect("album_list")


@photos_login_required
def album_detail(request, album_id):
    album, role = get_album_or_404(request.user, album_id)
    ctx = _gallery_context(request, Photo.objects.filter(album=album, status=Photo.Status.READY))
    ctx.update({
        "album": album,
        "role": role,
        "can_edit": role in (Role.OWNER, Role.CONTRIBUTOR),
        "is_owner": role == Role.OWNER,
        "move_targets": albums_with_role(request.user, Role.CONTRIBUTOR).exclude(pk=album.pk)
        if role == Role.OWNER else [],
    })
    return render(request, "photos/album_detail.html", ctx)


@photos_login_required
def all_photos(request):
    base = visible_photos(request.user)
    album_id = request.GET.get("album")
    if album_id:
        base = base.filter(album_id__in=visible_albums(request.user).filter(pk=album_id).values("id")) \
            if _is_uuid(album_id) else base.none()
    ctx = _gallery_context(request, base)
    ctx["albums"] = visible_albums(request.user)
    return render(request, "photos/all_photos.html", ctx)


def _is_uuid(value):
    try:
        uuid.UUID(value)
        return True
    except ValueError:
        return False


@photos_login_required
def upload(request):
    albums = albums_with_role(request.user, Role.CONTRIBUTOR).order_by("name")
    selected = request.GET.get("album")
    if selected and not (_is_uuid(selected) and albums.filter(pk=selected).exists()):
        selected = None
    return render(request, "photos/upload.html", {
        "albums": albums,
        "selected": selected,
    })


@photos_login_required
def album_members(request, album_id):
    album, _ = get_album_or_404(request.user, album_id, Role.OWNER)
    form = MemberForm(request.POST or None)
    if request.method == "POST":
        action = request.POST.get("action", "add")
        if action == "add" and form.is_valid():
            ident = form.cleaned_data["user"].strip()
            # Only users granted the photo-site permission can be added.
            user = users_with_site_access().filter(Q(username__iexact=ident) | Q(email__iexact=ident)).first()
            if not user:
                messages.error(request, f"No one with access to the photo site matches “{ident}”.")
            elif user == album.owner:
                messages.error(request, "That user owns this album.")
            else:
                AlbumMembership.objects.update_or_create(
                    album=album, user=user,
                    defaults={"role": form.cleaned_data["role"], "added_by": request.user},
                )
                messages.success(request, f"{user.username} can now access this album.")
            return redirect("album_members", album_id=album.id)
        if action in ("role", "remove"):
            membership = AlbumMembership.objects.filter(album=album, pk=request.POST.get("membership")).first()
            if membership and action == "remove":
                membership.delete()
                messages.success(request, f"Removed {membership.user.username}.")
            elif membership and request.POST.get("role") in (Role.VIEWER, Role.CONTRIBUTOR):
                membership.role = request.POST["role"]
                membership.save(update_fields=["role"])
                messages.success(request, f"{membership.user.username} is now a {membership.get_role_display()}.")
            return redirect("album_members", album_id=album.id)
    members = list(album.memberships.select_related("user").order_by("user__username"))
    with_access = set(users_with_site_access().filter(pk__in=[m.user_id for m in members]).values_list("pk", flat=True))
    for m in members:
        m.has_site_access = m.user_id in with_access
    return render(request, "photos/members.html",
                  {"album": album, "members": members, "form": form, "roles": [Role.VIEWER, Role.CONTRIBUTOR]})

