"""
A demo broadband operator for sales demos, with about a month of realistic data.

    python manage.py seed_demo                      # operator code DEMO, Lucknow, Hindi
    python manage.py seed_demo --code DEMO --city Lucknow --name "Shree Shyam Fiber Net" --language hi
    python manage.py seed_demo --reset              # wipe this demo operator's data and make it fresh again
    python manage.py seed_demo --gstin 09ABCDE1234F1Z5   # receipts become Tax Invoices (CGST / SGST)

Safe on the live server:
  - only ever touches the operator with this code, and refuses one that is not marked as a demo;
  - logins get new random passwords, printed once (nothing is stored in code);
  - nothing is sent to the fake customers: broadband SMS is off platform-wide, WhatsApp to customers is
    allowed but left OFF (show the switch, don't save it), the 8 PM owner WhatsApp is off;
  - online pay stays off (no Cashfree merchant), so nobody can pay real money into a demo.
"""
import random
import secrets
from datetime import timedelta
from decimal import Decimal

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone


FIRST = ["Rahul", "Priya", "Amit", "Neha", "Vikas", "Pooja", "Sandeep", "Anjali", "Rohit", "Kavita", "Manoj", "Sunita",
         "Deepak", "Ritu", "Ajay", "Shalini", "Arun", "Meena", "Vivek", "Rekha", "Saurabh", "Nisha", "Pankaj", "Seema",
         "Gaurav", "Komal", "Ankit", "Swati", "Rakesh", "Preeti"]
LAST = ["Sharma", "Verma", "Gupta", "Singh", "Yadav", "Mishra", "Srivastava", "Tiwari", "Pandey", "Agarwal",
        "Chauhan", "Saxena", "Rastogi", "Dubey", "Kumar"]
AREAS = {
    "Lucknow": ["Gomti Nagar", "Indira Nagar", "Aliganj", "Hazratganj", "Mahanagar", "Alambagh", "Chinhat"],
}
DEFAULT_AREAS = ["Civil Lines", "Model Town", "Sector 12", "Rajendra Nagar", "Shastri Nagar", "Gandhi Nagar"]


class Command(BaseCommand):
    help = "Create (or --reset) a demo broadband operator with realistic data for sales demos."

    def add_arguments(self, parser):
        parser.add_argument("--code", default="DEMO")
        parser.add_argument("--name", default="Shree Shyam Fiber Net")
        parser.add_argument("--city", default="Lucknow")
        parser.add_argument("--language", default="hi", choices=["hi", "en", "ta", "te", "kn", "ml"])
        parser.add_argument("--gstin", default="")
        parser.add_argument("--customers", type=int, default=60)
        parser.add_argument("--reset", action="store_true", help="Clear this demo operator's data and seed again")

    def handle(self, *args, **o):
        from orgs.models import Organization

        code = o["code"].strip().upper()
        if not code.startswith("DEMO"):
            raise CommandError("Demo operator codes must start with DEMO (so a real operator is never touched).")
        from accounts.models import User

        existing = Organization.objects.filter(code__iexact=code).first()
        # A demo = DEMO code AND its owner login is the one this command makes. Anything else is left alone.
        if existing and not User.objects.filter(organization=existing, username=f"{code.lower()}_owner").exists():
            raise CommandError(f"Operator {code} exists and is not a demo operator. Nothing changed.")
        if existing and not o["reset"]:
            raise CommandError(f"Demo operator {code} already exists. Use --reset to make it fresh again.")
        rng = random.Random(f"{code}-{timezone.localdate()}")
        with transaction.atomic():
            org, logins = self._operator(existing, code, o)
            stats = self._data(org, logins, rng, o)
        self._print(org, logins, stats)

    # ── operator + staff ──
    def _operator(self, existing, code, o):
        from accounts.models import User
        from orgs import clear_data
        from orgs.models import Organization

        today = timezone.localdate()
        fields = dict(
            name=o["name"], legal_name=o["name"], owner_mobile="9000012345", contact_phone="9000012345",
            business_address=f"Main Market, {o['city']}", app_language=o["language"], sms_language="en",
            subscription_start=today, subscription_end=today + timedelta(days=45), status=Organization.Status.ACTIVE,
            gstin=o["gstin"].strip().upper(), public_page_enabled=True,
            online_pay_enabled=False, cashfree_merchant_id="", whatsapp_summary_enabled=False,
            whatsapp_customers_enabled=True, customer_whatsapp_enabled=False, whatsapp_reminder_days=3,
            sms_enabled=True, sms_credits=0, require_gps_for_collection=False, require_checkin_for_collection=False,
            tracking_enabled=True,
        )
        if existing:
            from billing.models import PaySticker
            from customers.models import Area, Plan, Provider

            try:
                clear_data.clear(existing, user=None)
            except clear_data.OpenOnlineOrders as exc:
                raise CommandError(str(exc)) from None
            org = existing
            for k, v in fields.items():
                setattr(org, k, v)
            org.save()
            PaySticker.objects.filter(organization=org, customer__isnull=True).delete()
            Plan.objects.filter(organization=org).delete()
            Provider.objects.filter(organization=org).delete()
            Area.objects.filter(organization=org).delete()
        else:
            org = Organization.objects.create(code=code, **fields)
        logins = {}
        for role, uname, name in (("owner", "owner", "Shyam Agarwal"), ("manager", "manager", "Ravi Mishra"),
                                  ("agent", "agent1", "Suresh Yadav"), ("agent", "agent2", "Mukesh Kumar"),
                                  ("technician", "tech", "Anil Verma")):
            username = f"{code.lower()}_{uname}"
            password = secrets.token_urlsafe(9)
            u = User.objects.filter(username=username).first() or User(username=username)
            u.role, u.organization, u.name, u.is_active, u.language = role, org, name, True, o["language"]
            u.set_password(password)
            u.save()
            logins[uname] = (u, password)
        return org, logins

    # ── plans, customers, payments, packs, complaints ──
    def _data(self, org, logins, rng, o):
        from billing import online, packs
        from billing.models import Bill, CashHandover, Payment, PaySticker
        from billing.services import record_payment
        from complaints.models import Complaint, raise_complaint
        from core import daily_summary
        from customers.models import Area, Customer, CustomerAddon, Plan, Provider

        today = timezone.localdate()
        now = timezone.now()
        owner, agent1, agent2 = logins["owner"][0], logins["agent1"][0], logins["agent2"][0]
        tech = logins["tech"][0]
        Provider.objects.create(organization=org, name="FiberNet", category="internet")
        Provider.objects.create(organization=org, name="OTT", category="internet")
        rate = Decimal("18") if org.gstin else Decimal("0")

        def base(final):
            """Price before GST so the customer pays a round ₹ amount (₹499, not ₹588.82)."""
            return (Decimal(final) * 100 / (100 + rate)).quantize(Decimal("0.01"))
        main = [
            Plan.objects.create(organization=org, provider="FiberNet", name="50 Mbps", category="internet",
                                price=base(499), gst_rate=rate, validity_days=30),
            Plan.objects.create(organization=org, provider="FiberNet", name="100 Mbps", category="internet",
                                price=base(699), gst_rate=rate, validity_days=30),
            Plan.objects.create(organization=org, provider="FiberNet", name="200 Mbps", category="internet",
                                price=base(999), gst_rate=rate, validity_days=30),
        ]
        quarterly = Plan.objects.create(organization=org, provider="FiberNet", name="100 Mbps (3 months)",
                                        category="internet", price=base(1899), gst_rate=rate, validity_days=90)
        addons = [
            Plan.objects.create(organization=org, provider="OTT", name="JioHotstar", category="internet",
                                price=Decimal("299"), validity_days=90, is_addon=True),
            Plan.objects.create(organization=org, provider="OTT", name="SonyLIV", category="internet",
                                price=Decimal("199"), validity_days=30, is_addon=True),
            Plan.objects.create(organization=org, provider="OTT", name="IPTV 350+ channels", category="internet",
                                price=Decimal("249"), validity_days=30, is_addon=True),
        ]
        areas = [Area.objects.create(organization=org, name=a) for a in AREAS.get(o["city"], DEFAULT_AREAS)]

        # The fake numbers never get a message (see module doc). 9000 1xxxxx: easy to spot as demo data.
        used = set()
        customers = []
        for i in range(o["customers"]):
            while True:
                name = f"{rng.choice(FIRST)} {rng.choice(LAST)}"
                if name not in used:
                    used.add(name)
                    break
            plan = quarterly if i % 12 == 5 else rng.choices(main, weights=[5, 4, 2])[0]
            c = Customer.objects.create(
                organization=org, plan=plan, area=rng.choice(areas), name=name, mobile=f"90001{i:05d}",
                stb_number=f"ONU{2400 + i}", status=Customer.Status.ACTIVE, address_line1=f"House {rng.randint(1, 300)}",
                city=o["city"])
            customers.append(c)
        collectors = [agent1, agent2]
        for i, c in enumerate(customers):
            c.collectors.set([collectors[i % 2]])

        def pay(c, keys, days_ago, agent, method):
            """Collect these packs as if it happened `days_ago` (dates of bills, expiry and receipt moved back)."""
            when = now - timedelta(days=days_ago, hours=rng.randint(0, 6), minutes=rng.randint(0, 59))
            paid_on = timezone.localdate(when)
            ps = packs.collect(user=agent, customer=c, keys=keys, method=method)
            for p in ps:
                b = p.bill
                start = paid_on
                days = b.addon.validity_days() if b.addon_id else c.validity_days()
                end = start + timedelta(days=days)
                Bill.objects.filter(pk=b.pk).update(period=start, due_date=start, renewed_to=end)
                if b.addon_id:
                    CustomerAddon.objects.filter(pk=b.addon_id).update(valid_until=end)
                else:
                    Customer.objects.filter(pk=c.pk).update(valid_until=end)
                Payment.objects.filter(pk=p.pk).update(collected_at=when)
            c.refresh_from_db()
            return ps

        stats = {"paid": 0, "expiring": 0, "expired": 0, "addons": 0, "today": 0}
        for i, c in enumerate(customers):
            agent = collectors[i % 2]
            method = "upi" if rng.random() < 0.35 else "cash"
            kind = i % 10
            if kind in (0, 1, 2, 3, 4, 5):       # paid in the last 3 weeks: active
                c.valid_until = today + timedelta(days=rng.randint(1, 5))
                c.save(update_fields=["valid_until"])
                pay(c, ["main"], rng.randint(0, 20), agent, method)
                stats["paid"] += 1
            elif kind in (6, 7):                 # ending in the next 7 days, not renewed yet
                c.valid_until = today + timedelta(days=rng.randint(1, 7))
                c.save(update_fields=["valid_until"])
                stats["expiring"] += 1
            else:                                # ended a few days ago
                c.valid_until = today - timedelta(days=rng.randint(1, 12))
                c.save(update_fields=["valid_until"])
                stats["expired"] += 1
        # OTT / IPTV packs on 10 customers, a few ending soon
        for j, c in enumerate(customers[:10]):
            plan = addons[j % 3]
            until = today + timedelta(days=rng.randint(2, 6) if j < 4 else rng.randint(15, 60))
            CustomerAddon.objects.create(organization=org, customer=c, plan=plan, valid_until=until)
            stats["addons"] += 1
        # today's collections (the dashboard + 8 PM summary have numbers), incl. one main + pack together
        for c in [x for x in customers if (x.valid_until or today) <= today + timedelta(days=7)][:5]:
            keys = [i["key"] for i in packs.packs(c) if i["payable"]]
            if keys:
                pay(c, keys, 0, collectors[c.id % 2], "cash")
                stats["today"] += 1
        # cash handed to the office by agent 1 yesterday
        cash1 = sum((p.amount for p in Payment.objects.filter(collected_by=agent1, method="cash",
                                                              collected_at__date__lt=today)), Decimal(0))
        if cash1:
            CashHandover.objects.create(organization=org, agent=agent1, amount=cash1, received_by=owner,
                                        note="Weekly cash")
        # QR pay stickers: 20 made by the owner, 8 stuck on boxes
        first, _ = online.create_batch(20, "Demo roll", organization=org, user=owner)
        for k, c in enumerate(customers[:8]):
            st = PaySticker.objects.get(number=first + k)
            online.link_sticker(user=agent1, customer=c, code=st.code)
        # complaints: some open, one with the technician, some fixed
        cats = [Complaint.Category.NO_INTERNET, Complaint.Category.SLOW_INTERNET, Complaint.Category.BOX,
                Complaint.Category.CABLE, Complaint.Category.BILLING]
        for k, c in enumerate(rng.sample(customers, 7)):
            comp = raise_complaint(customer=c, category=cats[k % len(cats)], user=owner,
                                   description=["Red light on router since morning", "Speed very low in evening",
                                                "WiFi keeps disconnecting", "Wire cut near the pole",
                                                "Renewed but still showing expired"][k % 5])
            if k in (1, 2):
                Complaint.objects.filter(pk=comp.pk).update(assigned_to=tech, assigned_at=now,
                                                            status=Complaint.Status.ASSIGNED)
            elif k >= 4:
                Complaint.objects.filter(pk=comp.pk).update(status=Complaint.Status.RESOLVED,
                                                            resolved_at=now - timedelta(days=k - 3),
                                                            resolution_note="Fixed on site", assigned_to=tech)
        # renewal bills for plans ending soon / ended (what the daily scheduler makes), so "still to collect"
        # shows real numbers; customers joined over the last two years, not all today
        from billing.services import generate_internet_renewals

        generate_internet_renewals(organization=org)
        for c in customers:
            Customer.objects.filter(pk=c.pk).update(created_at=now - timedelta(days=rng.randint(40, 720)))
        # day summaries for the last week (Day summary page history)
        for d in range(0, 7):
            daily_summary.save(org, today - timedelta(days=d))
        week = today + timedelta(days=7)
        live = Customer.objects.filter(organization=org)
        stats.update(customers=len(customers), login_customer=customers[0],
                     paid=live.filter(valid_until__gt=week).count(),
                     expiring=live.filter(valid_until__gte=today, valid_until__lte=week).count(),
                     expired=live.filter(valid_until__lt=today).count())
        return stats

    def _print(self, org, logins, stats):
        c = stats["login_customer"]
        w = self.stdout.write
        w(self.style.SUCCESS(f"\nDemo operator ready: {org.name} ({org.code})"))
        w(f"  {stats['customers']} broadband customers: {stats['paid']} paid, {stats['expiring']} ending this week, "
          f"{stats['expired']} ended; {stats['addons']} OTT/IPTV packs; {stats['today']} collections today.\n")
        w("Staff logins (lcodesk.in → Login). Passwords are shown ONLY now:")
        for key, label in (("owner", "Owner"), ("manager", "Manager"), ("agent1", "Agent 1"),
                           ("agent2", "Agent 2"), ("tech", "Technician")):
            u, pw = logins[key]
            w(f"  {label:<11} {u.username:<16} {pw}")
        w(f"\nCustomer app (lcodesk.in/customer/login): mobile {c.mobile}, box / device ID {c.stb_number}")
        w(f"Public page: https://lcodesk.in/o/{org.code.lower()}")
        w("\nNothing is sent to these fake customers. Keep 'Send customer messages on WhatsApp' OFF for this operator.")
        w("Make it fresh again any time: python manage.py seed_demo --reset")
