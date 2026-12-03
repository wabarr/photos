from django.contrib.auth.models import Permission, User
from django.utils import timezone

from photos.models import Album, AlbumMembership, Photo, Role


class AlbumFixtureMixin:
    """owner / contributor / viewer / stranger around one album with one ready photo."""

    def setUp(self):
        super().setUp()
        self.owner = User.objects.create_user("owner", "owner@example.com", "pw-owner-123")
        self.contributor = User.objects.create_user("contrib", "contrib@example.com", "pw-contrib-123")
        self.viewer = User.objects.create_user("viewer", "viewer@example.com", "pw-viewer-123")
        self.stranger = User.objects.create_user("stranger", "stranger@example.com", "pw-stranger-123")
        for user in (self.owner, self.contributor, self.viewer, self.stranger):
            grant_site_access(user)
        self.album = Album.objects.create(owner=self.owner, name="Trip")
        AlbumMembership.objects.create(album=self.album, user=self.contributor, role=Role.CONTRIBUTOR)
        AlbumMembership.objects.create(album=self.album, user=self.viewer, role=Role.VIEWER)
        self.photo = make_photo(self.album, self.owner)

    def as_user(self, user):
        self.client.force_login(user)
        return self.client


def grant_site_access(user):
    user.user_permissions.add(Permission.objects.get(content_type__app_label="photos", codename="use_photos"))


def make_photo(album, user, status=Photo.Status.READY, taken_at=None, **kw):
    photo = Photo(album=album, uploaded_by=user, status=status, taken_at=taken_at,
                  width=800, height=600, **kw)
    photo.build_keys("jpg")
    photo.update_sort_date()
    if taken_at is None:
        photo.sort_date = timezone.now()
    photo.save()
    return photo
