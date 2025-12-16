from django.db import models
from django.contrib.auth.models import User


class Chat(models.Model):
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="chats")
    claim_document = models.ForeignKey(
    "ClaimDocument", on_delete=models.CASCADE, related_name="chats",
    null=True, blank=True
    )

    message = models.TextField()
    response = models.TextField()
    attachment = models.FileField(upload_to="chat/uploads/", null=True, blank=True)  # ✅ חדש
    created_at = models.DateTimeField(auto_now_add=True)
    def __str__(self) -> str:  # pragma: no cover - simple representation
        return f"{self.user.username}: {self.message[:40]}"


class Court(models.Model):
    """
    Court type (e.g. Small Claims, Magistrate, Traffic).
    Configured by admin.
    """
    name = models.CharField(max_length=255, unique=True)
    description = models.TextField(blank=True)

    def __str__(self) -> str:  # pragma: no cover
        return self.name


class ClaimType(models.Model):
    """
    Type of pleading, per court (e.g. Statement of Claim, Statement of Defence).
    """
    court = models.ForeignKey(Court, on_delete=models.CASCADE, related_name="claim_types")
    name = models.CharField(max_length=255)
    description = models.TextField(blank=True)

    class Meta:
        unique_together = ("court", "name")

    def __str__(self) -> str:  # pragma: no cover
        return f"{self.court.name} - {self.name}"


class ClaimParameter(models.Model):
    """
    Dynamic parameters that a specific claim type requires, configured in admin.
    Example: צד א, צד ב, ת\"ז, פרטי האירוע, סיכום התביעה וכו'.
    """
    claim_type = models.ForeignKey(ClaimType, on_delete=models.CASCADE, related_name="parameters")
    name = models.CharField(max_length=255)
    label = models.CharField(max_length=255)
    help_text = models.TextField(blank=True)
    required = models.BooleanField(default=True)
    order = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ["order", "id"]

    def __str__(self) -> str:  # pragma: no cover
        return f"{self.claim_type}: {self.label}"


class ClaimDocument(models.Model):
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="claim_documents")
    court = models.ForeignKey("Court", on_delete=models.PROTECT)
    claim_type = models.ForeignKey("ClaimType", on_delete=models.PROTECT)

    title = models.CharField(max_length=255)

    # ✅ 4 שדות חדשים
    plaintiff_name = models.CharField(max_length=255, blank=True)
    plaintiff_id = models.CharField(max_length=50, blank=True)
    defendant_name = models.CharField(max_length=255, blank=True)
    defendant_id = models.CharField(max_length=50, blank=True)

    description = models.TextField(blank=True)
    source_file = models.FileField(upload_to="claims/uploads/", null=True, blank=True)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    content = models.TextField()

    def __str__(self) -> str:  # pragma: no cover
return f/*************  ✨ Windsurf Command ⭐  *************/
    """
    Return a human-readable string representation of this ClaimDocument.
    """
/*******  68bd0135-81e1-4a96-b0c0-24f0e1de5b43  *******/"{self.title} ({self.claim_type})"


class ClaimParameterValue(models.Model):
    """
    Stores the actual values the lawyer filled for each parameter
    when creating a ClaimDocument.
    """
    claim_document = models.ForeignKey(
        ClaimDocument, on_delete=models.CASCADE, related_name="parameter_values"
    )
    parameter = models.ForeignKey(ClaimParameter, on_delete=models.CASCADE)
    value = models.TextField()

    class Meta:
        unique_together = ("claim_document", "parameter")

    def __str__(self) -> str:  # pragma: no cover
        return f"{self.parameter.label}: {self.value[:40]}"