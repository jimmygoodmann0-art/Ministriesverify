from django.contrib import admin
from .models import ScanLog


@admin.register(ScanLog)
class ScanLogAdmin(admin.ModelAdmin):
    list_display = ("scanned_at", "result", "document", "ip")
    list_filter = ("result",)
    readonly_fields = [f.name for f in ScanLog._meta.fields]

    def has_add_permission(self, request):
        return False


from .models import Report  # noqa: E402


@admin.register(Report)
class ReportAdmin(admin.ModelAdmin):
    list_display = ("created_at", "document", "status", "contact")
    list_filter = ("status",)
