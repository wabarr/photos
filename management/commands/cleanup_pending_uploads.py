from datetime import timedelta

from django.core.management.base import BaseCommand
from django.utils import timezone

from photos import storage
from photos.conf import photo_settings
from photos.models import Photo


class Command(BaseCommand):
    help = "Delete photos whose upload was never finalized, along with any blobs they left behind."

    def add_arguments(self, parser):
        parser.add_argument("--hours", type=int, default=photo_settings.PENDING_UPLOAD_MAX_AGE_HOURS)
        parser.add_argument("--dry-run", action="store_true")

    def handle(self, *args, hours, dry_run, **opts):
        cutoff = timezone.now() - timedelta(hours=hours)
        stale = list(Photo.objects.filter(status=Photo.Status.PENDING, uploaded_at__lt=cutoff))
        if not dry_run and stale:
            storage.delete_blobs([k for p in stale for k in (p.display_key, p.thumb_key)])
            Photo.objects.filter(pk__in=[p.pk for p in stale]).delete()
        verb = "Would delete" if dry_run else "Deleted"
        self.stdout.write(f"{verb} {len(stale)} stale pending upload(s).")
