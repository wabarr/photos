import json
from datetime import datetime, timedelta, timezone as dt_tz
from unittest import mock

from django.core.management import call_command
from django.test import TestCase
from django.utils import timezone

from photos.models import Album, AlbumMembership, Favorite, Photo, Role, Tag

from .helpers import AlbumFixtureMixin, make_photo


def fake_sign_put(key, content_type, max_bytes):
    return {"url": f"https://storage.example/{key}?sig", "headers": {"Content-Type": content_type}}


class MockStorageMixin:
    def setUp(self):
        super().setUp()
        patches = {
            "sign_put": mock.patch("photos.storage.sign_put", side_effect=fake_sign_put),
            "sign_get": mock.patch("photos.storage.sign_get", side_effect=lambda k, ttl=None: f"https://signed/{k}"),
            "blob_size": mock.patch("photos.storage.blob_size", return_value=1234),
            "delete_blobs": mock.patch("photos.storage.delete_blobs"),
            "delete_prefix": mock.patch("photos.storage.delete_prefix"),
            "copy_blob": mock.patch("photos.storage.copy_blob"),
        }
        self.gcs = {name: p.start() for name, p in patches.items()}
        for p in patches.values():
            self.addCleanup(p.stop)

    def post(self, url, body=None, method="post"):
        return getattr(self.client, method)(url, data=json.dumps(body or {}), content_type="application/json")


class PermissionMatrixTests(AlbumFixtureMixin, MockStorageMixin, TestCase):
    """Each endpoint × each role → expected status."""

    def expect(self, user, method, url, body, status):
        self.as_user(user)
        res = self.post(url, body, method)
        self.assertEqual(res.status_code, status, f"{user.username} {method} {url}: {res.content!r}")

    def test_matrix(self):
        a, p = self.album.id, self.photo.id
        cases = [
            # (method, url, body, {user: status})
            ("post", f"/api/albums/{a}/uploads/sign/",
             {"content_type": "image/jpeg", "display_bytes": 10, "thumb_bytes": 5, "filename": "x.jpg"},
             {"owner": 201, "contrib": 201, "viewer": 403, "stranger": 404}),
            ("post", f"/api/photos/{p}/tags/", {"add": ["beach"]},
             {"owner": 200, "contrib": 200, "viewer": 403, "stranger": 404}),
            ("patch", f"/api/photos/{p}/", {"title": "Hi"},
             {"owner": 200, "contrib": 200, "viewer": 403, "stranger": 404}),
            ("patch", f"/api/albums/{a}/", {"name": "Renamed"},
             {"owner": 200, "contrib": 403, "viewer": 403, "stranger": 404}),
            ("post", "/api/photos/bulk-delete/", {"photo_ids": [str(p)]},
             {"stranger": 404, "viewer": 403, "contrib": 403, "owner": 200}),
        ]
        users = {u.username: u for u in (self.owner, self.contributor, self.viewer, self.stranger)}
        for method, url, body, expected in cases:
            for username, status in expected.items():
                self.expect(users[username], method, url, body, status)

    def test_pages(self):
        url = f"/albums/{self.album.id}/"
        for user, status in [(self.owner, 200), (self.contributor, 200), (self.viewer, 200), (self.stranger, 404)]:
            self.as_user(user)
            self.assertEqual(self.client.get(url).status_code, status)
        for user, status in [(self.owner, 200), (self.contributor, 403), (self.viewer, 403), (self.stranger, 404)]:
            self.as_user(user)
            self.assertEqual(self.client.get(url + "members/").status_code, status)

    def test_anonymous(self):
        self.assertEqual(self.post(f"/api/photos/{self.photo.id}/tags/", {"add": ["x"]}).status_code, 401)
        self.assertEqual(self.client.get("/albums/").status_code, 302)

    def test_viewer_page_hides_edit_controls(self):
        self.as_user(self.viewer)
        html = self.client.get(f"/albums/{self.album.id}/").content.decode()
        self.assertNotIn("selectbar", html)
        self.assertNotIn("/upload/?album=", html)
        self.assertIn(f"https://signed/{self.photo.thumb_key}", html)

    def test_stranger_gets_no_signed_urls_or_tags(self):
        self.photo.tags.add(Tag.get_or_create_by_name("secret-tag"))
        self.as_user(self.stranger)
        html = self.client.get("/photos/").content.decode()
        self.assertNotIn(self.photo.thumb_key, html)
        self.assertNotIn("secret-tag", html)
        res = self.client.get("/api/tags/")
        self.assertEqual(res.json()["tags"], [])


class UploadFlowTests(AlbumFixtureMixin, MockStorageMixin, TestCase):
    def sign(self, **overrides):
        body = {"content_type": "image/jpeg", "display_bytes": 100, "thumb_bytes": 10, "filename": "../../IMG_1.jpg"}
        body.update(overrides)
        return self.post(f"/api/albums/{self.album.id}/uploads/sign/", body)

    def test_sign_and_finalize(self):
        self.as_user(self.contributor)
        res = self.sign()
        self.assertEqual(res.status_code, 201)
        data = res.json()
        photo = Photo.objects.get(pk=data["photo_id"])
        self.assertEqual(photo.status, Photo.Status.PENDING)
        self.assertEqual(photo.original_filename, "IMG_1.jpg")
        self.assertTrue(photo.display_key.startswith(f"albums/{self.album.id}/{photo.id}/"))
        self.assertIn(photo.display_key, data["display"]["url"])

        res = self.post(f"/api/photos/{photo.id}/finalize/",
                        {"width": 2560, "height": 1920, "taken_at": "2024-07-04T12:30:00Z", "tags": ["Summer Trip"]})
        self.assertEqual(res.status_code, 200, res.content)
        photo.refresh_from_db()
        self.assertEqual(photo.status, Photo.Status.READY)
        self.assertEqual(photo.sort_date, datetime(2024, 7, 4, 12, 30, tzinfo=dt_tz.utc))
        self.assertEqual(photo.bytes, 2468)
        self.assertEqual([t.slug for t in photo.tags.all()], ["summer-trip"])

    def test_rejects_bad_type_and_size(self):
        self.as_user(self.owner)
        self.assertEqual(self.sign(content_type="image/gif").status_code, 400)
        self.assertEqual(self.sign(display_bytes=10**12).status_code, 400)
        self.assertEqual(self.sign(thumb_bytes="lots").status_code, 400)

    def test_finalize_requires_blobs(self):
        self.as_user(self.owner)
        pid = self.sign().json()["photo_id"]
        self.gcs["blob_size"].return_value = None
        res = self.post(f"/api/photos/{pid}/finalize/", {"width": 10, "height": 10})
        self.assertEqual(res.status_code, 400)
        self.assertEqual(Photo.objects.get(pk=pid).status, Photo.Status.PENDING)

    def test_only_uploader_can_finalize(self):
        self.as_user(self.contributor)
        pid = self.sign().json()["photo_id"]
        self.as_user(self.owner)
        self.assertEqual(self.post(f"/api/photos/{pid}/finalize/", {"width": 10, "height": 10}).status_code, 403)

    def test_first_photo_becomes_cover(self):
        album = Album.objects.create(owner=self.owner, name="Empty")
        self.as_user(self.owner)
        pid = self.post(f"/api/albums/{album.id}/uploads/sign/",
                        {"content_type": "image/jpeg", "display_bytes": 1, "thumb_bytes": 1}).json()["photo_id"]
        self.post(f"/api/photos/{pid}/finalize/", {"width": 10, "height": 10})
        album.refresh_from_db()
        self.assertEqual(str(album.cover_photo_id), pid)

    def test_malformed_ids_are_404(self):
        self.as_user(self.owner)
        res = self.post("/api/photos/bulk-tag/", {"photo_ids": ["not-a-uuid"], "add": ["x"]})
        self.assertEqual(res.status_code, 404)


class EditingTests(AlbumFixtureMixin, MockStorageMixin, TestCase):
    def test_tag_add_remove_by_name(self):
        self.as_user(self.contributor)
        url = f"/api/photos/{self.photo.id}/tags/"
        self.post(url, {"add": ["Beach Day", "sunset"]})
        res = self.post(url, {"remove": ["Beach Day"]})
        self.assertEqual([t["slug"] for t in res.json()["tags"]], ["sunset"])

    def test_bulk_tag_all_or_nothing_on_permission(self):
        other = Album.objects.create(owner=self.stranger, name="Theirs")
        theirs = make_photo(other, self.stranger)
        self.as_user(self.owner)
        res = self.post("/api/photos/bulk-tag/", {"photo_ids": [str(self.photo.id), str(theirs.id)], "add": ["x"]})
        self.assertEqual(res.status_code, 404)
        self.assertFalse(self.photo.tags.exists())

    def test_edit_date_updates_sort(self):
        self.as_user(self.contributor)
        self.post(f"/api/photos/{self.photo.id}/", {"taken_at": "2001-01-01T00:00:00Z"}, "patch")
        self.photo.refresh_from_db()
        self.assertEqual(self.photo.sort_date.year, 2001)

    def test_move_photo(self):
        target = Album.objects.create(owner=self.contributor, name="Contrib's")
        self.as_user(self.owner)
        # owner of source but not a member of target → 404
        self.assertEqual(self.post(f"/api/photos/{self.photo.id}/move/", {"album_id": str(target.id)}).status_code, 404)
        AlbumMembership.objects.create(album=target, user=self.owner, role=Role.CONTRIBUTOR)
        old_display = self.photo.display_key
        res = self.post(f"/api/photos/{self.photo.id}/move/", {"album_id": str(target.id)})
        self.assertEqual(res.status_code, 200)
        self.photo.refresh_from_db()
        self.assertEqual(self.photo.album, target)
        self.assertTrue(self.photo.display_key.startswith(f"albums/{target.id}/"))
        self.gcs["copy_blob"].assert_any_call(old_display, self.photo.display_key)
        self.gcs["delete_blobs"].assert_called_once()

    def test_delete_album_removes_prefix(self):
        self.as_user(self.owner)
        res = self.post(f"/api/albums/{self.album.id}/", method="delete")
        self.assertEqual(res.status_code, 200)
        self.gcs["delete_prefix"].assert_called_once_with(f"albums/{self.album.id}/")
        self.assertFalse(Photo.objects.filter(pk=self.photo.pk).exists())


class FilterTests(AlbumFixtureMixin, MockStorageMixin, TestCase):
    def test_tag_date_and_sort(self):
        old = make_photo(self.album, self.owner, taken_at=timezone.now() - timedelta(days=400))
        old.tags.add(Tag.get_or_create_by_name("old"))
        self.as_user(self.viewer)
        url = f"/albums/{self.album.id}/"
        res = self.client.get(url, {"tag": "old"})
        self.assertEqual([p.id for _, ps in res.context["months"] for p in ps], [old.id])
        res = self.client.get(url, {"sort": "oldest"})
        self.assertEqual([p.id for _, ps in res.context["months"] for p in ps], [old.id, self.photo.id])
        since = (timezone.now() - timedelta(days=30)).date().isoformat()
        res = self.client.get(url, {"from": since})
        self.assertEqual([p.id for _, ps in res.context["months"] for p in ps], [self.photo.id])


class MembersPageTests(AlbumFixtureMixin, MockStorageMixin, TestCase):
    def test_add_change_remove_member(self):
        self.as_user(self.owner)
        url = f"/albums/{self.album.id}/members/"
        self.client.post(url, {"action": "add", "user": "STRANGER@example.com", "role": "contributor"})
        m = AlbumMembership.objects.get(album=self.album, user=self.stranger)
        self.assertEqual(m.role, Role.CONTRIBUTOR)
        self.client.post(url, {"action": "role", "membership": m.pk, "role": "viewer"})
        m.refresh_from_db()
        self.assertEqual(m.role, Role.VIEWER)
        self.client.post(url, {"action": "remove", "membership": m.pk})
        self.as_user(self.stranger)
        self.assertEqual(self.client.get(f"/albums/{self.album.id}/").status_code, 404)


class CleanupCommandTests(AlbumFixtureMixin, MockStorageMixin, TestCase):
    def test_removes_only_stale_pending(self):
        stale = make_photo(self.album, self.owner, status=Photo.Status.PENDING)
        Photo.objects.filter(pk=stale.pk).update(uploaded_at=timezone.now() - timedelta(hours=30))
        fresh = make_photo(self.album, self.owner, status=Photo.Status.PENDING)
        call_command("cleanup_pending_uploads", stdout=mock.MagicMock())
        self.assertFalse(Photo.objects.filter(pk=stale.pk).exists())
        self.assertTrue(Photo.objects.filter(pk=fresh.pk).exists())
        self.assertTrue(Photo.objects.filter(pk=self.photo.pk).exists())
        self.gcs["delete_blobs"].assert_called_once_with([stale.display_key, stale.thumb_key])


class SignPutTests(TestCase):
    def test_returned_headers_exclude_host(self):
        from photos import storage

        def fake_generate(**kw):
            kw["headers"]["Host"] = "storage.googleapis.com"  # what the real client does
            return "https://signed"

        blob = mock.Mock(generate_signed_url=mock.Mock(side_effect=fake_generate))
        with mock.patch.object(storage, "_bucket", return_value=mock.Mock(blob=mock.Mock(return_value=blob))):
            result = storage.sign_put("k", "image/jpeg", 100)
        self.assertEqual(result["headers"], {"Content-Type": "image/jpeg", "x-goog-content-length-range": "0,100"})


class FavoriteTests(AlbumFixtureMixin, MockStorageMixin, TestCase):
    def url(self, photo=None):
        return f"/api/photos/{(photo or self.photo).id}/favorite/"

    def test_any_role_can_star_and_unstar(self):
        for user in (self.owner, self.contributor, self.viewer):
            self.as_user(user)
            r = self.post(self.url(), {"favorite": True})
            self.assertEqual(r.status_code, 200)
            self.assertEqual(r.json(), {"id": str(self.photo.id), "favorite": True})
            self.assertTrue(Favorite.objects.filter(user=user, photo=self.photo).exists())
            self.assertEqual(self.post(self.url(), {"favorite": False}).status_code, 200)
            self.assertFalse(Favorite.objects.filter(user=user, photo=self.photo).exists())

    def test_starring_twice_is_harmless(self):
        self.as_user(self.viewer)
        self.post(self.url(), {"favorite": True})
        self.assertEqual(self.post(self.url(), {"favorite": True}).status_code, 200)
        self.assertEqual(Favorite.objects.filter(user=self.viewer).count(), 1)

    def test_outsiders_and_bad_requests(self):
        self.as_user(self.stranger)
        self.assertEqual(self.post(self.url(), {"favorite": True}).status_code, 404)
        self.as_user(self.viewer)
        self.assertEqual(self.post(self.url(), {"favorite": "yes"}).status_code, 400)
        pending = make_photo(self.album, self.owner, status=Photo.Status.PENDING)
        self.assertEqual(self.post(self.url(pending), {"favorite": True}).status_code, 404)
        self.client.logout()
        self.assertEqual(self.post(self.url(), {"favorite": True}).status_code, 401)
        self.assertFalse(Favorite.objects.exists())

    def test_gallery_shows_only_my_stars(self):
        Favorite.objects.create(user=self.viewer, photo=self.photo)
        page = f"/albums/{self.album.id}/"
        self.as_user(self.viewer)
        r = self.client.get(page)
        self.assertTrue(r.context["months"][0][1][0].is_favorite)
        self.assertContains(r, 'class="fav on"')
        self.as_user(self.owner)
        r = self.client.get(page)
        self.assertFalse(r.context["months"][0][1][0].is_favorite)
        self.assertNotContains(r, 'class="fav on"')

    def test_favorites_filter(self):
        other = make_photo(self.album, self.owner)
        Favorite.objects.create(user=self.viewer, photo=self.photo)
        Favorite.objects.create(user=self.owner, photo=other)  # someone else's star
        self.as_user(self.viewer)
        for page in (f"/albums/{self.album.id}/?fav=1", "/photos/?fav=1"):
            ids = [p.id for _, photos in self.client.get(page).context["months"] for p in photos]
            self.assertEqual(ids, [self.photo.id], page)
        ids = [p.id for _, photos in self.client.get(f"/albums/{self.album.id}/").context["months"] for p in photos]
        self.assertCountEqual(ids, [self.photo.id, other.id])

    def test_deleting_a_photo_removes_its_stars(self):
        Favorite.objects.create(user=self.viewer, photo=self.photo)
        self.as_user(self.owner)
        self.assertEqual(self.post(f"/api/photos/{self.photo.id}/", method="delete").status_code, 200)
        self.assertFalse(Favorite.objects.exists())
