from django.core.management.base import BaseCommand

from portal.backup import make_backup


class Command(BaseCommand):
    help = "Write a gzipped JSON backup of the database to a file."

    def add_arguments(self, parser):
        parser.add_argument("path", help="e.g. backup.json.gz")

    def handle(self, *args, **opts):
        data = make_backup()
        with open(opts["path"], "wb") as f:
            f.write(data)
        self.stdout.write(f"Wrote {len(data) / 1024:.0f} KB to {opts['path']}")
