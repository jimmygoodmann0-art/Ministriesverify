import gzip
import json

from django.core.management.base import BaseCommand, CommandError


class Command(BaseCommand):
    help = "Check that a backup file (backup.json.gz) is readable and holds documents. Does not touch the database."

    def add_arguments(self, parser):
        parser.add_argument("path")

    def handle(self, *args, **opts):
        try:
            with gzip.open(opts["path"], "rt", encoding="utf-8") as f:
                rows = json.load(f)
        except Exception as exc:
            raise CommandError(f"Backup is NOT readable: {exc}")
        counts = {}
        for r in rows:
            counts[r.get("model", "?")] = counts.get(r.get("model", "?"), 0) + 1
        for model, n in sorted(counts.items()):
            self.stdout.write(f"{model}: {n}")
        if not counts.get("documents.document") and not counts.get("ministries.ministry"):
            raise CommandError("Backup is readable but holds no ministries or documents. Do not rely on it.")
        self.stdout.write(self.style.SUCCESS("Backup looks complete."))
