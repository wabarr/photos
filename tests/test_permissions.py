from django.contrib.auth.models import AnonymousUser
from django.core.exceptions import PermissionDenied
from django.http import Http404
from django.test import TestCase

from photos.models import Album, AlbumMembership, Photo, Role
from photos.permissions import (
    albums_with_role,
    get_album_or_404,
    get_photo_or_404,
    role_for,
    visible_albums,
    visible_photos,
)

from .helpers import AlbumFixtureMixin, make_photo


class RoleTests(AlbumFixtureMixin, TestCase):
    def test_role_for_each_user(self):
        self.assertEqual(role_for(self.owner, self.album), Role.OWNER)
        self.assertEqual(role_for(self.contributor, self.album), Role.CONTRIBUTOR)
        self.assertEqual(role_for(self.viewer, self.album), Role.VIEWER)
        self.assertIsNone(role_for(self.stranger, self.album))
        self.assertIsNone(role_for(AnonymousUser(), self.album))

    def test_visible_albums(self):
        other = Album.objects.create(owner=self.stranger, name="Private")
        self.assertEqual(list(visible_albums(self.viewer)), [self.album])
        self.assertEqual(set(visible_albums(self.stranger)), {other})
        self.assertFalse(visible_albums(AnonymousUser()).exists())

    def test_albums_with_role(self):
        self.assertIn(self.album, albums_with_role(self.contributor, Role.CONTRIBUTOR))
        self.assertNotIn(self.album, albums_with_role(self.viewer, Role.CONTRIBUTOR))
        self.assertNotIn(self.album, albums_with_role(self.contributor, Role.OWNER))
        self.assertIn(self.album, albums_with_role(self.owner, Role.OWNER))

    def test_visible_photos_excludes_pending_and_other_albums(self):
        make_photo(self.album, self.owner, status=Photo.Status.PENDING)
        other = Album.objects.create(owner=self.stranger, name="Private")
        make_photo(other, self.stranger)
        self.assertEqual(list(visible_photos(self.viewer)), [self.photo])

    def test_get_album_404_for_stranger_403_for_low_role(self):
        with self.assertRaises(Http404):
            get_album_or_404(self.stranger, self.album.id)
        with self.assertRaises(PermissionDenied):
            get_album_or_404(self.viewer, self.album.id, Role.CONTRIBUTOR)
        album, role = get_album_or_404(self.contributor, self.album.id, Role.CONTRIBUTOR)
        self.assertEqual((album, role), (self.album, Role.CONTRIBUTOR))

    def test_get_photo_checks(self):
        with self.assertRaises(Http404):
            get_photo_or_404(self.stranger, self.photo.id)
        with self.assertRaises(PermissionDenied):
            get_photo_or_404(self.contributor, self.photo.id, Role.OWNER)
        pending = make_photo(self.album, self.owner, status=Photo.Status.PENDING)
        with self.assertRaises(Http404):
            get_photo_or_404(self.owner, pending.id)
        self.assertEqual(get_photo_or_404(self.owner, pending.id, include_pending=True)[0], pending)

    def test_removing_membership_revokes_access(self):
        AlbumMembership.objects.filter(user=self.viewer).delete()
        with self.assertRaises(Http404):
            get_album_or_404(self.viewer, self.album.id)
        self.assertFalse(visible_photos(self.viewer).exists())
