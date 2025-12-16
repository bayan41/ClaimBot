from django.contrib import admin

from .models import (
    Chat,
    Court,
    ClaimType,
    ClaimParameter,
    ClaimDocument,
    ClaimParameterValue,
)


@admin.register(Chat)
class ChatAdmin(admin.ModelAdmin):
    list_display = ("user", "created_at", "short_message")
    search_fields = ("user__username", "message", "response")
    list_filter = ("created_at",)

    def short_message(self, obj):
        return obj.message[:50]


@admin.register(Court)
class CourtAdmin(admin.ModelAdmin):
    list_display = ("name",)
    search_fields = ("name",)


@admin.register(ClaimType)
class ClaimTypeAdmin(admin.ModelAdmin):
    list_display = ("name", "court")
    list_filter = ("court",)
    search_fields = ("name",)


class ClaimParameterInline(admin.TabularInline):
    model = ClaimParameter
    extra = 1


@admin.register(ClaimParameter)
class ClaimParameterAdmin(admin.ModelAdmin):
    list_display = ("label", "claim_type", "required", "order")
    list_filter = ("claim_type", "required")
    search_fields = ("label", "name")
    ordering = ("claim_type", "order")


@admin.register(ClaimDocument)
class ClaimDocumentAdmin(admin.ModelAdmin):
    list_display = ("title", "user", "court", "claim_type", "created_at")
    list_filter = ("court", "claim_type", "created_at")
    search_fields = ("title", "content", "user__username")


@admin.register(ClaimParameterValue)
class ClaimParameterValueAdmin(admin.ModelAdmin):
    list_display = ("claim_document", "parameter", "short_value")
    list_filter = ("parameter__claim_type",)

    def short_value(self, obj):
        return obj.value[:50]
