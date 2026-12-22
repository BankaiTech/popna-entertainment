from django.contrib import admin, messages
from django.template.response import TemplateResponse

from .models import Distributor, Organization, SignupRequest


@admin.register(Distributor)
class DistributorAdmin(admin.ModelAdmin):
    list_display = ["name", "mobile", "is_active"]
    search_fields = ["name", "mobile"]


@admin.action(description="Clear customer data (customers, bills, receipts…)")
def clear_customer_data(modeladmin, request, queryset):
    """Shows what will go, then needs the operator code typed in. One operator at a time."""
    from . import clear_data

    if queryset.count() != 1:
        modeladmin.message_user(request, "Select exactly one operator.", messages.ERROR)
        return None
    org = queryset.first()
    typed = request.POST.get("confirm_code")
    if typed is not None:
        if typed.strip().upper() != org.code.upper():
            modeladmin.message_user(request, "The code did not match. Nothing was deleted.", messages.ERROR)
            return None
        try:
            done = clear_data.clear(org, user=request.user)
        except clear_data.OpenOnlineOrders as exc:
            modeladmin.message_user(request, f"Nothing was deleted: {exc}", messages.ERROR)
            return None
        modeladmin.message_user(
            request, f"{org.name}: deleted {done['customers']} customers, {done['bills']} bills and "
                     f"{done['receipts']} receipts.", messages.SUCCESS)
        return None
    return TemplateResponse(request, "admin/orgs/clear_customer_data.html", {
        **modeladmin.admin_site.each_context(request), "title": "Clear customer data",
        "org": org, "c": clear_data.counts(org), "queryset": queryset,
    })


@admin.register(Organization)
class OrganizationAdmin(admin.ModelAdmin):
    actions = [clear_customer_data]
    list_display = ["name", "code", "status", "distributor", "owner_mobile", "subscription_end"]
    list_filter = ["status", "distributor"]
    search_fields = ["name", "code", "owner_mobile"]


@admin.register(SignupRequest)
class SignupRequestAdmin(admin.ModelAdmin):
    list_display = ["business_name", "name", "mobile", "city", "service", "status", "created_at"]
    list_filter = ["status", "service"]
    search_fields = ["business_name", "name", "mobile", "city"]
