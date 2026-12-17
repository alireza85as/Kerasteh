from django.contrib import admin

from .models import Entry


@admin.register(Entry)
class EntryAdmin(admin.ModelAdmin):
    list_display = (
        "title",
        "owner",
        "kind",
        "appliance",
        "amount",
        "customer_name",
        "customer_phone",
        "date",
    )
    list_filter = ("owner", "kind", "appliance")
    search_fields = ("title", "note", "customer_name", "customer_phone", "owner__username")
    date_hierarchy = "date"

    def save_model(self, request, obj, form, change):
        if not obj.owner_id:
            obj.owner = request.user
        super().save_model(request, obj, form, change)
