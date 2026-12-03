import json
from pathlib import Path

from django.core.management.base import BaseCommand, CommandError

from photos import storage
from photos.conf import photo_settings

DEFAULT_FILE = Path(__file__).resolve().parents[2] / "deploy" / "cors.json"


class Command(BaseCommand):
    help = (
        "Show or apply the bucket's CORS rules. The browser uploads straight to GCS, "
        "so the bucket must allow PUT/GET from the site's origin."
    )

    def add_arguments(self, parser):
        parser.add_argument("--apply", action="store_true", help="Apply the rules from --file to the bucket")
        parser.add_argument("--file", default=str(DEFAULT_FILE))

    def handle(self, *args, apply, file, **opts):
        if apply:
            try:
                rules = json.loads(Path(file).read_text())
            except (OSError, ValueError) as e:
                raise CommandError(f"Couldn't read CORS rules from {file}: {e}")
            try:
                storage.set_bucket_cors(rules)
            except Exception as e:
                raise CommandError(
                    f"Couldn't update CORS on gs://{photo_settings.GCS_BUCKET}: {e}\n"
                    "The app's service account usually only has object access (roles/storage.objectAdmin). "
                    "Run this with credentials that can update the bucket, or set CORS in the Cloud Console."
                )
            self.stdout.write(self.style.SUCCESS(f"Applied CORS rules from {file}"))
        rules = storage.get_bucket_cors()
        self.stdout.write(f"CORS for gs://{photo_settings.GCS_BUCKET}:")
        self.stdout.write(json.dumps(rules, indent=2) if rules else "  (none: browser uploads will be blocked)")
