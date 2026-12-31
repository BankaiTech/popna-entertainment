from django.conf import settings
from django.contrib import admin
from django.urls import include, path
from rest_framework.routers import DefaultRouter

from billing.cash import CashHandoverViewSet, cash_summary
from billing.followups import follow_ups
from billing.verify import verify_receipt
from billing import pay_views
from core import summary_views
from orgs.public_page import operator_page

from accounts.views import LoginView, RefreshView, UserViewSet, logout_view, me_view
from complaints.views import ComplaintViewSet
from portal import views as portal
from billing.views import BillViewSet, PaymentViewSet
from core import whatsapp_webhook
from network import views as network_views
from orgs import deletion, self_signup, support_view
from core.views import dashboard_stats, health
from core.client_issues import client_issues
from customers.views import AreaViewSet, CustomerViewSet, PlanViewSet, ProviderViewSet, cutoff_list
from inventory.views import PurchaseViewSet, SaleViewSet, StockItemViewSet, StockUnitViewSet, SupplierViewSet
from notifications.views import SmsLogViewSet
from orgs.views import (
    DistributorViewSet, OrganizationViewSet, PlatformPaymentViewSet, SignupRequestViewSet, distributor_summary, my_plan,
    cashfree_webhook,
    public_pricing,
    payu_return,
    payu_webhook,
)
from tracking import views as tracking

router = DefaultRouter(trailing_slash=False)
router.register("users", UserViewSet, basename="user")
router.register("organizations", OrganizationViewSet, basename="organization")
router.register("distributors", DistributorViewSet, basename="distributor")
router.register("signup-requests", SignupRequestViewSet, basename="signup-request")
router.register("platform-payments", PlatformPaymentViewSet, basename="platform-payment")
router.register("areas", AreaViewSet, basename="area")
router.register("plans", PlanViewSet, basename="plan")
router.register("products", ProviderViewSet, basename="product")  # providers; name used by the React app
router.register("contacts", CustomerViewSet, basename="contact")  # name used by the React app
router.register("customers", CustomerViewSet, basename="customer")
router.register("bills", BillViewSet, basename="bill")
router.register("payments", PaymentViewSet, basename="payment")
router.register("cash-handovers", CashHandoverViewSet, basename="cash-handover")
router.register("sms-logs", SmsLogViewSet, basename="sms-log")
router.register("suppliers", SupplierViewSet, basename="supplier")
router.register("stock-items", StockItemViewSet, basename="stock-item")
router.register("stock-units", StockUnitViewSet, basename="stock-unit")
router.register("network/connectors", network_views.ConnectorViewSet, basename="network-connector")
router.register("network/devices", network_views.DeviceViewSet, basename="network-device")
router.register("purchases", PurchaseViewSet, basename="purchase")
router.register("sales", SaleViewSet, basename="sale")
router.register("complaints", ComplaintViewSet, basename="complaint")

api = [
    path("health", health),
    path("client-issues", client_issues),
    path("auth/login", LoginView.as_view()),
    path("auth/refresh", RefreshView.as_view()),
    path("auth/logout", logout_view),
    path("auth/me", me_view),
    path("dashboard/stats", dashboard_stats),
    path("connections/cutoff", cutoff_list),
    path("distributor/summary", distributor_summary),
    path("my-plan", my_plan),
    path("payments/cashfree/webhook", cashfree_webhook),
    path("pricing", public_pricing),
    path("payments/payu/return", payu_return),
    path("payments/payu/webhook", payu_webhook),
    # Meta WhatsApp: delivered / read / failed for each message (signed by Meta)
    path("whatsapp/webhook", whatsapp_webhook.webhook),
    # Live modem status from the operator's connector (its own token, no login)
    path("network/report", network_views.report),
    path("network/summary", network_views.summary),
    # Self sign-up: makes the operator account, locked until the first plan payment
    path("signup/account", self_signup.create_account),
    # Delete an operator account (store rule): owner asks, platform admin completes
    path("account/deletion", deletion.my_deletion),
    path("account/support-visits", support_view.my_support_visits),
    path("platform/deletion-requests", deletion.deletion_requests),
    path("platform/deletion-requests/<int:pk>/complete", deletion.complete_deletion),
    path("whatsapp/deliveries", summary_views.whatsapp_deliveries),
    # Customer app (separate customer token; staff tokens are refused there and vice versa)
    path("customer/auth/login", portal.login),
    path("customer/auth/refresh", portal.refresh),
    path("customer/auth/logout", portal.logout),
    path("customer/me", portal.me),
    path("customer/bills", portal.bills),
    path("customer/complaints", portal.complaints),
    path("customer/complaints/<int:pk>/cancel", portal.cancel_complaint),
    path("customer/pay", portal.pay),
    path("customer/pay/orders/<str:order_id>", portal.pay_order_status),
    path("customer/payments/<int:payment_id>/receipt.pdf", portal.receipt_pdf),
    path("cash/summary", cash_summary),
    path("receipts/verify/<str:code>", verify_receipt),  # public: QR on printed receipts
    # Customers pay their operator by the QR sticker on the box (billing/pay_views.py). Public, rate limited.
    path("pay/webhook", pay_views.pay_webhook),
    path("pay/<str:code>", pay_views.pay_page),
    path("pay/<str:code>/order", pay_views.pay_order),
    path("pay/<str:code>/orders/<str:order_id>", pay_views.pay_order_status),
    path("stickers", pay_views.sticker_list),
    path("stickers/batch", pay_views.sticker_batch),
    path("follow-ups", follow_ups),
    path("my-stickers", pay_views.my_stickers),
    path("my-stickers/batches", pay_views.my_sticker_batches),
    path("my-stickers/batch", pay_views.my_sticker_batch),
    path("online-orders", pay_views.online_orders),
    # Owner's end-of-day summary + phone notifications (core/summary_views.py)
    path("daily-summary", summary_views.summary),
    # Public business page of an operator (payment gateway KYC): lcodesk.in/o/<code>
    path("operators/<str:code>/page", operator_page),
    path("push/config", summary_views.push_config),
    path("push/subscriptions", summary_views.push_subscriptions),
    path("push/native-tokens", summary_views.push_native_tokens),
    path("push/test", summary_views.push_test),
    path("tracking/status", tracking.duty_status),
    path("tracking/check-in", tracking.check_in),
    path("tracking/check-out", tracking.check_out),
    path("tracking/ping", tracking.ping),
    path("tracking/live", tracking.live),
    path("tracking/route", tracking.route),
    path("", include(router.urls)),
]

urlpatterns = [path("api/", include(api))]

# Django admin: only where DJANGO_ADMIN_URL says (a hard-to-guess path), so bots cannot find a login page.
# Empty = no admin on this server. Local / test: "admin/" by default.
if settings.ADMIN_URL:
    urlpatterns.append(path(settings.ADMIN_URL, admin.site.urls))

admin.site.site_header = "LCO Desk admin"
admin.site.site_title = "LCO Desk"
