import uuid

from django.conf import settings
from django.db import models
from django.utils import timezone
from django.utils.text import slugify


class Role(models.TextChoices):
    VIEWER = "viewer", "Viewer"
    CONTRIBUTOR = "contributor", "Contributor"
    OWNER = "owner", "Owner"  # never stored on a membership; derived from Album.owner


ROLE_RANK = {Role.VIEWER: 1, Role.CONTRIBUTOR: 2, Role.OWNER: 3}


class Album(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="owned_albums")
    name = models.CharField(max_length=200)
    description = models.TextField(blank=True)
    cover_photo = models.ForeignKey(
        "Photo", null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["name"]
        # All sites in the host project share one users table; only users with
        # this permission (granted in /admin/) can use the photo site at all.
        permissions = [("use_photos", "Can use the photo site")]

    def __str__(self):
        return self.name

    @property
    def storage_prefix(self):
        return f"albums/{self.id}/"


class AlbumMembership(models.Model):
    album = models.ForeignKey(Album, on_delete=models.CASCADE, related_name="memberships")
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="album_memberships")
    role = models.CharField(
        max_length=20,
        choices=[(Role.VIEWER, "Viewer"), (Role.CONTRIBUTOR, "Contributor")],
        default=Role.VIEWER,
    )
    added_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+"
    )
    added_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["album", "user"], name="unique_album_member")]

    def __str__(self):
        return f"{self.user} → {self.album} ({self.role})"


class Tag(models.Model):
    name = models.CharField(max_length=64)
    slug = models.SlugField(max_length=64, unique=True)

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return self.name

    @classmethod
    def get_or_create_by_name(cls, name):
        name = " ".join(name.split())[:64]
        slug = slugify(name)[:64]
        if not slug:
            return None
        tag, _ = cls.objects.get_or_create(slug=slug, defaults={"name": name})
        return tag


class Photo(models.Model):
    class Status(models.TextChoices):
        PENDING = "pending", "Pending"
        READY = "ready", "Ready"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    album = models.ForeignKey(Album, on_delete=models.CASCADE, related_name="photos")
    uploaded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="uploaded_photos"
    )
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.PENDING)
    original_filename = models.CharField(max_length=255, blank=True)
    title = models.CharField(max_length=200, blank=True)
    taken_at = models.DateTimeField(null=True, blank=True)
    uploaded_at = models.DateTimeField(default=timezone.now)
    sort_date = models.DateTimeField(default=timezone.now)
    width = models.PositiveIntegerField(default=0)
    height = models.PositiveIntegerField(default=0)
    content_type = models.CharField(max_length=50, default="image/jpeg")
    display_key = models.CharField(max_length=300, blank=True)
    thumb_key = models.CharField(max_length=300, blank=True)
    bytes = models.PositiveBigIntegerField(default=0)
    tags = models.ManyToManyField(Tag, blank=True, related_name="photos")

    class Meta:
        ordering = ["-sort_date"]
        indexes = [models.Index(fields=["album", "status", "-sort_date"], name="photo_album_sort_idx")]

    def __str__(self):
        return self.title or self.original_filename or str(self.id)

    def build_keys(self, ext):
        base = f"{self.album.storage_prefix}{self.id}/"
        self.display_key = f"{base}display.{ext}"
        self.thumb_key = f"{base}thumb.{ext}"

    def update_sort_date(self):
        self.sort_date = self.taken_at or self.uploaded_at


class Favorite(models.Model):
    """A user's personal star on a photo. Anyone who can see the photo can star it;
    favorites are private to each user."""

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="photo_favorites")
    photo = models.ForeignKey(Photo, on_delete=models.CASCADE, related_name="favorites")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["user", "photo"], name="unique_photo_favorite")]

    def __str__(self):
        return f"{self.user} ★ {self.photo}"
