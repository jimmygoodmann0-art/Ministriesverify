from django.contrib import admin
from .models import AuditLog, TotpDevice


@admin.register(AuditLog)
class AuditLogAdmin(admin.ModelAdmin):
    list_display = ("at", "user", "action", "document", "detail")
    list_filter = ("action",)
    readonly_fields = [f.name for f in AuditLog._meta.fields]

    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(TotpDevice)
class TotpDeviceAdmin(admin.ModelAdmin):
    """Delete a row here to reset someone's two-factor login (they enrol again at next sign-in)."""
    list_display = ("user", "confirmed", "created_at")
    exclude = ("secret", "backup_hashes")
    readonly_fields = ("user", "confirmed", "last_counter", "created_at")

    def has_add_permission(self, request):
        return False
