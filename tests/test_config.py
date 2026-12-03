from unittest import mock

from django.test import SimpleTestCase, override_settings

from photos import storage
from photos.checks import photos_config


class StorageCredentialsTests(SimpleTestCase):
    def tearDown(self):
        storage._client.cache_clear()

    def client_kwargs(self):
        storage._client.cache_clear()
        with mock.patch("google.cloud.storage.Client") as client_cls:
            storage._client()
        return client_cls.call_args.kwargs

    @override_settings(GS_CREDENTIALS=mock.Mock(project_id="proj-1"))
    def test_uses_project_gs_credentials(self):
        from django.conf import settings

        kwargs = self.client_kwargs()
        self.assertIs(kwargs["credentials"], settings.GS_CREDENTIALS)
        self.assertEqual(kwargs["project"], "proj-1")

    @override_settings(PHOTOS_GCS_CREDENTIALS=mock.Mock(project_id="photos"), GS_CREDENTIALS=mock.Mock())
    def test_photos_credentials_win(self):
        self.assertEqual(self.client_kwargs()["project"], "photos")

    @override_settings(PHOTOS_GCS_BUCKET="")
    def test_missing_bucket_is_an_error(self):
        with self.assertRaisesMessage(Exception, "PHOTOS_GCS_BUCKET"):
            storage._bucket_name()


class SystemCheckTests(SimpleTestCase):
    @override_settings(PHOTOS_GCS_BUCKET="", DEBUG=False,
                       MAILERS={"default": {"BACKEND": "django.core.mail.backends.console.EmailBackend"}})
    def test_flags_missing_bucket_and_console_email(self):
        ids = {issue.id for issue in photos_config(None)}
        self.assertEqual(ids, {"photos.E001", "photos.W001"})

    @override_settings(PHOTOS_GCS_BUCKET="b", DEBUG=False,
                       MAILERS={"default": {"BACKEND": "django.core.mail.backends.smtp.EmailBackend"}})
    def test_clean_config(self):
        self.assertEqual(photos_config(None), [])
