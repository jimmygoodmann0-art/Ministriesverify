import secrets
import uuid

from django.contrib import admin, messages
from django.contrib.auth import get_user_model

from .models import ApiKey, hash_key


@admin.register(ApiKey)
class ApiKeyAdmin(admin.ModelAdmin):
    list_display = ("name", "ministry", "prefix", "auto_approve", "can_revoke", "is_active", "last_used_at")
    list_filter = ("ministry", "is_active")
    fields = ("ministry", "name", "auto_approve", "can_revoke", "is_active",
              "prefix", "service_user", "created_at", "last_used_at")
    readonly_fields = ("prefix", "service_user", "created_at", "last_used_at")

    def save_model(self, request, obj, form, change):
        if change:
            return super().save_model(request, obj, form, change)
        raw = "pv_" + secrets.token_urlsafe(32)
        obj.key_hash = hash_key(raw)
        obj.prefix = raw[:10]
        user = get_user_model()(username=f"api-{obj.ministry.slug}-{uuid.uuid4().hex[:6]}")
        user.set_unusable_password()
        user.save()
        obj.service_user = user
        super().save_model(request, obj, form, change)
        messages.warning(request, f"API key (copy it now, it is shown only once): {raw}")


import secrets as _secrets  # noqa: E402

from .models import Webhook, WebhookDelivery  # noqa: E402
from .webhooks import _start  # noqa: E402


@admin.register(Webhook)
class WebhookAdmin(admin.ModelAdmin):
    list_display = ("name", "ministry", "url", "is_active")
    list_filter = ("ministry", "is_active")
    fields = ("ministry", "name", "url", "events", "is_active")
    actions = ["send_test"]

    def save_model(self, request, obj, form, change):
        if not change:
            obj.secret = _secrets.token_urlsafe(32)
        super().save_model(request, obj, form, change)
        if not change:
            messages.warning(request, f"Webhook signing secret (give it to the receiver, shown only once): {obj.secret}")

    @admin.action(description="Send a test event")
    def send_test(self, request, queryset):
        ids = [WebhookDelivery.objects.create(webhook=h, event="webhook.test",
                                              payload={"message": "Test event from Puntland Verify"}).pk
               for h in queryset]
        _start(ids)
        self.message_user(request, f"Test sent to {len(ids)} webhook(s). Check Webhook deliveries in a few seconds.")


@admin.register(WebhookDelivery)
class WebhookDeliveryAdmin(admin.ModelAdmin):
    list_display = ("created_at", "webhook", "event", "status", "attempts", "last_status_code")
    list_filter = ("status", "event", "webhook")
    readonly_fields = [f.name for f in WebhookDelivery._meta.fields]
    actions = ["retry"]

    def has_add_permission(self, request):
        return False

    @admin.action(description="Retry delivery")
    def retry(self, request, queryset):
        for d in queryset:
            d.status, d.attempts = d.Status.PENDING, 0
            d.save(update_fields=["status", "attempts"])
        _start([d.pk for d in queryset])
        self.message_user(request, "Retrying in the background.")
