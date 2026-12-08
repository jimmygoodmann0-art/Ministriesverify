"""Store uploaded files (photos, logos, issued PDFs) inside PostgreSQL.

Needed on hosts with an ephemeral filesystem (e.g. Render's free tier), where files written
to disk disappear on every deploy or restart. Enable with FILE_STORAGE=database.
Files are small (photos are resized, PDFs are a few KB), so this is fine at ministry scale.
"""
from urllib.parse import quote

from django.core.files.base import ContentFile
from django.core.files.storage import Storage
from django.utils.deconstruct import deconstructible


@deconstructible
class DatabaseStorage(Storage):
    def _model(self):
        from .models import StoredFile
        return StoredFile

    def _open(self, name, mode="rb"):
        try:
            obj = self._model().objects.get(name=name)
        except self._model().DoesNotExist:
            raise FileNotFoundError(name)
        return ContentFile(bytes(obj.data), name=name)

    def _save(self, name, content):
        if hasattr(content, "seek"):
            content.seek(0)
        data = b"".join(content.chunks())
        self._model().objects.update_or_create(name=name, defaults={"data": data, "size": len(data)})
        return name

    def exists(self, name):
        return self._model().objects.filter(name=name).exists()

    def delete(self, name):
        self._model().objects.filter(name=name).delete()

    def size(self, name):
        return self._model().objects.values_list("size", flat=True).get(name=name)

    def url(self, name):
        return "/media/" + quote(name)

    def get_available_name(self, name, max_length=None):
        # uploads get unique names (uuid photos, ref-based PDFs); let Django add a suffix on clashes
        return super().get_available_name(name, max_length=max_length)
