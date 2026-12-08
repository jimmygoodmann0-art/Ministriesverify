from django.conf import settings
from django.db import models


class Ministry(models.Model):
    name = models.CharField(max_length=200, unique=True)
    slug = models.SlugField(unique=True)
    logo = models.ImageField(upload_to="logos/", blank=True)
    primary_color = models.CharField(max_length=7, default="#0b5d3b",
                                     help_text="Hex colour used on cards and letters, e.g. #0b5d3b")
    signatory_title = models.CharField(max_length=150, blank=True,
                                       help_text="Shown under the approval line on letters, e.g. Director General")
    contact_info = models.CharField(max_length=200, blank=True,
                                    help_text="Shown on the public verify page, e.g. phone or email for questions")
    is_active = models.BooleanField(default=True)

    class Meta:
        verbose_name_plural = "ministries"

    def __str__(self):
        return self.name


class Membership(models.Model):
    class Role(models.TextChoices):
        ADMIN = "admin", "Ministry admin"
        ISSUER = "issuer", "Issuer"
        APPROVER = "approver", "Approver"

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="memberships")
    ministry = models.ForeignKey(Ministry, on_delete=models.CASCADE, related_name="memberships")
    role = models.CharField(max_length=10, choices=Role.choices)

    class Meta:
        unique_together = ("user", "ministry", "role")

    def __str__(self):
        return f"{self.user} - {self.ministry} ({self.role})"
