from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from cell import screw_ml
from cell.models import FasteningResult

class Command(BaseCommand):
    help = "Re-evaluate existing real-linked fastening results; preserve manual decisions and HOLD."

    @transaction.atomic
    def handle(self, *args, **options):
        if screw_ml.load() is None:
            raise CommandError("Train the model first: python ml/train_screw.py")
        n = 0
        for f in FasteningResult.objects.filter(screw_run__isnull=False).select_related("screw_run", "work_order"):
            if screw_ml.refresh_result(f) is not None:
                n += 1
        self.stdout.write(self.style.SUCCESS(f"ML re-evaluation completed: {n} real-linked records (manual decisions retained)."))
