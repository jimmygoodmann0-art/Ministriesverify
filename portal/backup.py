import gzip
import io

from django.core.management import call_command

EXCLUDE = ["contenttypes", "auth.permission", "sessions", "admin.logentry"]


def make_backup() -> bytes:
    """Whole database as gzipped JSON (includes files stored in the database).
    Restore into an empty, migrated database with:  python manage.py loaddata backup.json.gz"""
    buf = io.StringIO()
    call_command("dumpdata", exclude=EXCLUDE, indent=None, stdout=buf)
    return gzip.compress(buf.getvalue().encode("utf-8"), 6)
