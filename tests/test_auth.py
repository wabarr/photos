"""Accounts on the photo host: login, access permission, password reset/change.

The test project mirrors the host project (LoginRequiredMiddleware, axes,
django.contrib.sites with SITE_ID=1, virtual-host urlconfs), so these tests
check the photo site works inside that setup.
"""
import re
from datetime import datetime, timedelta
from unittest import mock

from django.conf import settings
from django.contrib.auth.models import User
from django.contrib.auth.tokens import default_token_generator
from django.contrib.sites.models import Site
from django.core import mail
from django.test import TestCase, override_settings

from photos.models import Album, AlbumMembership

from .helpers import grant_site_access

NEW_PASSWORD = "brand-New-pass-4821"
OLD_PASSWORD = "old-Pass-1234"


class LoginAndAccessTests(TestCase):
    def setUp(self):
        self.member = User.objects.create_user("dana", "dana@example.com", OLD_PASSWORD)
        grant_site_access(self.member)
        # An account from one of the host project's other sites.
        self.outsider = User.objects.create_user("blogger", "blogger@example.com", OLD_PASSWORD)

    def login(self, username, password=OLD_PASSWORD):
        # Through the real form, so axes sees the request.
        return self.client.post("/accounts/login/", {"username": username, "password": password})

    def test_anonymous_pages_redirect_to_this_sites_login(self):
        for url in ("/", "/albums/", "/photos/", "/upload/", "/accounts/password_change/"):
            res = self.client.get(url, follow=True)
            self.assertEqual(res.redirect_chain[-1][0].split("?")[0], "/accounts/login/", url)
            self.assertTemplateUsed(res, "photos/registration/login.html")

    def test_anonymous_api_gets_401_json_not_a_redirect(self):
        res = self.client.get("/api/tags/")
        self.assertEqual(res.status_code, 401)
        self.assertEqual(res.json()["error"], "Authentication required")

    def test_login_lands_on_albums(self):
        res = self.login("dana")
        self.assertRedirects(res, "/albums/")

    def test_account_without_permission_is_turned_away(self):
        self.login("blogger")
        res = self.client.get("/albums/")
        self.assertEqual(res.status_code, 403)
        self.assertTemplateUsed(res, "photos/no_access.html")
        self.assertEqual(self.client.get("/api/tags/").status_code, 403)

    def test_superuser_has_access(self):
        User.objects.create_superuser("root", "root@example.com", OLD_PASSWORD)
        self.login("root")
        self.assertEqual(self.client.get("/albums/").status_code, 200)

    def test_axes_locks_out_after_repeated_failures(self):
        for _ in range(settings.AXES_FAILURE_LIMIT):
            self.login("dana", "wrong-password")
        res = self.login("dana")  # correct password, but locked out
        self.assertNotEqual(res.status_code, 302)
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_logout(self):
        self.login("dana")
        res = self.client.post("/accounts/logout/")
        self.assertRedirects(res, "/accounts/login/")
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_sharing_only_offers_users_with_access(self):
        album = Album.objects.create(owner=self.member, name="Family")
        self.client.force_login(self.member)
        url = f"/albums/{album.id}/members/"
        res = self.client.post(url, {"action": "add", "user": "blogger", "role": "viewer"}, follow=True)
        self.assertContains(res, "No one with access to the photo site matches")
        self.assertFalse(AlbumMembership.objects.filter(album=album, user=self.outsider).exists())

    def test_members_page_flags_revoked_access(self):
        album = Album.objects.create(owner=self.member, name="Family")
        AlbumMembership.objects.create(album=album, user=self.outsider)
        self.client.force_login(self.member)
        self.assertContains(self.client.get(f"/albums/{album.id}/members/"), "no site access")


class PasswordResetTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user("carol", "carol@example.com", OLD_PASSWORD)
        grant_site_access(self.user)
        # The shared Site record points at another of the project's sites.
        Site.objects.update_or_create(pk=settings.SITE_ID, defaults={"domain": "fentarr.family", "name": "Blog"})

    def request_reset(self, email):
        return self.client.post("/accounts/password_reset/", {"email": email}, follow=True)

    def reset_link(self):
        self.assertEqual(len(mail.outbox), 1)
        match = re.search(r"https?://([^/\s]+)(/accounts/reset/\S+/)", mail.outbox[0].body)
        self.assertIsNotNone(match, mail.outbox[0].body)
        self.assertEqual(match.group(1), "testserver")  # the request's host, not the Site domain
        return match.group(2)

    def set_password_via(self, link):
        res = self.client.get(link, follow=True)
        return self.client.post(res.redirect_chain[-1][0],
                                {"new_password1": NEW_PASSWORD, "new_password2": NEW_PASSWORD}, follow=True)

    def test_pages_use_photo_templates(self):
        res = self.client.get("/accounts/password_reset/")
        self.assertTemplateUsed(res, "photos/registration/password_reset_form.html")
        self.assertContains(res, "Send reset link")

    def test_full_reset_flow(self):
        res = self.request_reset("CAROL@example.com")
        self.assertContains(res, "Check your email")
        msg = mail.outbox[0]
        self.assertEqual(msg.to, ["carol@example.com"])
        self.assertEqual(msg.subject, "Reset your password for Fentarr Family Photos")
        self.assertNotIn("fentarr.family/", msg.body)
        self.assertIn("expires in 3 days", msg.body)  # Django's default PASSWORD_RESET_TIMEOUT

        res = self.set_password_via(self.reset_link())
        self.assertContains(res, "Password changed")
        res = self.client.post("/accounts/login/", {"username": "carol", "password": NEW_PASSWORD})
        self.assertRedirects(res, "/albums/")

    @override_settings(PASSWORD_RESET_TIMEOUT=24 * 3600)
    def test_lifetime_text_follows_setting(self):
        self.request_reset("carol@example.com")
        self.assertIn("expires in 24 hours", mail.outbox[0].body)

    def test_link_works_only_once(self):
        self.request_reset("carol@example.com")
        link = self.reset_link()
        self.set_password_via(link)
        self.client.logout()
        self.assertContains(self.client.get(link, follow=True), "Link expired")

    def test_unknown_email_sends_nothing_but_looks_the_same(self):
        res = self.request_reset("nobody@example.com")
        self.assertContains(res, "Check your email")
        self.assertEqual(len(mail.outbox), 0)

    def test_link_expires(self):
        self.request_reset("carol@example.com")
        later = datetime.now() + timedelta(seconds=settings.PASSWORD_RESET_TIMEOUT + 60)
        with mock.patch.object(default_token_generator, "_now", return_value=later):
            res = self.client.get(self.reset_link(), follow=True)
        self.assertContains(res, "Link expired")

    @override_settings(PHOTOS_FROM_EMAIL="Family Photos <photos@example.com>")
    def test_from_address_setting(self):
        self.request_reset("carol@example.com")
        self.assertEqual(mail.outbox[0].from_email, "Family Photos <photos@example.com>")

    def test_change_password_when_logged_in(self):
        self.client.force_login(self.user)
        res = self.client.post("/accounts/password_change/", {
            "old_password": OLD_PASSWORD, "new_password1": NEW_PASSWORD, "new_password2": NEW_PASSWORD,
        }, follow=True)
        self.assertContains(res, "Your new password is saved")
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password(NEW_PASSWORD))
