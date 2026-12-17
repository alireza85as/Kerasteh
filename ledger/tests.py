from datetime import date, timedelta

from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from ledger.forms import EntryForm
from ledger.jalali import (
    fa_digits,
    jalali_month_range,
    jformat,
    jformat_numeric,
    month_label,
    parse_jalali_date,
    shift_jalali_month,
    to_jalali,
)
from ledger.models import Entry
from ledger.reports import (
    build_month_report,
    daily_series,
    delta_summary,
    month_chart_svg,
)


def make_entry(owner=None, **overrides):
    if owner is None:
        owner, _ = User.objects.get_or_create(username="shop")
    defaults = {
        "kind": Entry.Kind.REPAIR,
        "title": "تعمیر موتور جاروبرقی",
        "amount": 250_000,
        "date": timezone.localdate(),
        "owner": owner,
    }
    defaults.update(overrides)
    return Entry.objects.create(**defaults)


class JalaliHelpersTests(TestCase):
    def test_fa_digits(self):
        self.assertEqual(fa_digits("0123456789"), "۰۱۲۳۴۵۶۷۸۹")
        self.assertEqual(fa_digits(1405), "۱۴۰۵")

    def test_jformat_outputs_persian_month_and_digits(self):
        text = jformat(to_jalali(date(2026, 12, 17)))
        self.assertIn("آذر", text)
        self.assertNotIn("1405", text)
        self.assertIn("۱۴۰۵", text)

    def test_parse_jalali_date(self):
        self.assertEqual(parse_jalali_date("۱۴۰۵/۰۹/۲۰"), date(2026, 12, 11))
        self.assertEqual(parse_jalali_date("1405-9-20"), date(2026, 12, 11))
        self.assertIsNone(parse_jalali_date("نامعتبر"))
        self.assertIsNone(parse_jalali_date("1405/13/01"))
        self.assertIsNone(parse_jalali_date(""))

    def test_jalali_month_range(self):
        start, end = jalali_month_range(1405, 9)
        self.assertEqual((start, end), (date(2026, 11, 22), date(2026, 12, 21)))

    def test_shift_jalali_month(self):
        self.assertEqual(shift_jalali_month(1405, 1, -1), (1404, 12))
        self.assertEqual(shift_jalali_month(1405, 12, 1), (1406, 1))
        self.assertEqual(shift_jalali_month(1405, 9, -1), (1405, 8))

    def test_month_label(self):
        self.assertEqual(month_label(1405, 9), "آذر ۱۴۰۵")


class EntryModelTests(TestCase):
    def test_str_and_labels(self):
        entry = make_entry()
        self.assertIn("تعمیر موتور جاروبرقی", str(entry))
        self.assertEqual(entry.kind_label, "تعمیرات")
        self.assertIn("آذر", entry.jdate_label)


class EntryFormTests(TestCase):
    def base_data(self, **overrides):
        data = {
            "kind": Entry.Kind.REPAIR,
            "title": "تعمیر پنکه",
            "appliance": Entry.Appliance.FAN,
            "amount": "۲۵۰٬۰۰۰",
            "customer_name": "",
            "customer_phone": "",
            "date_jalali": "",
            "note": "",
        }
        data.update(overrides)
        return data

    def test_amount_with_persian_digits_and_separators(self):
        form = EntryForm(data=self.base_data())
        self.assertTrue(form.is_valid(), form.errors)
        self.assertEqual(form.cleaned_data["amount"], 250_000)

    def test_amount_with_latin_digits_and_comma(self):
        form = EntryForm(data=self.base_data(amount="1,250,000"))
        self.assertTrue(form.is_valid(), form.errors)
        self.assertEqual(form.cleaned_data["amount"], 1_250_000)

    def test_invalid_amount_rejected(self):
        form = EntryForm(data=self.base_data(amount="abc"))
        self.assertFalse(form.is_valid())
        self.assertIn("amount", form.errors)

    def test_empty_date_defaults_to_today(self):
        form = EntryForm(data=self.base_data())
        self.assertTrue(form.is_valid(), form.errors)
        self.assertEqual(form.cleaned_data["date_jalali"], timezone.localdate())

    def test_persian_jalali_date_parsed(self):
        form = EntryForm(data=self.base_data(date_jalali="۱۴۰۵/۰۹/۲۰"))
        self.assertTrue(form.is_valid(), form.errors)
        self.assertEqual(form.cleaned_data["date_jalali"], date(2026, 12, 11))

    def test_future_date_rejected(self):
        future = timezone.localdate() + timedelta(days=2)
        future_text = jformat_numeric(to_jalali(future), persian=False)
        form = EntryForm(data=self.base_data(date_jalali=future_text))
        self.assertFalse(form.is_valid())
        self.assertIn("آینده", form.errors["date_jalali"][0])

    def test_parts_clears_appliance(self):
        form = EntryForm(data=self.base_data(kind=Entry.Kind.PARTS))
        self.assertTrue(form.is_valid(), form.errors)
        self.assertEqual(form.cleaned_data["appliance"], "")

    def test_customer_fields_optional(self):
        form = EntryForm(data=self.base_data())
        self.assertTrue(form.is_valid(), form.errors)
        self.assertEqual(form.cleaned_data["customer_name"], "")
        self.assertEqual(form.cleaned_data["customer_phone"], "")

    def test_customer_fields_normalized(self):
        form = EntryForm(
            data=self.base_data(
                customer_name="  آقای رضایی ",
                customer_phone="۰۹۱۲ ۳۴۵ ۶۷۸۹",
            )
        )
        self.assertTrue(form.is_valid(), form.errors)
        self.assertEqual(form.cleaned_data["customer_name"], "آقای رضایی")
        self.assertEqual(form.cleaned_data["customer_phone"], "09123456789")

    def test_invalid_customer_phone_rejected(self):
        form = EntryForm(data=self.base_data(customer_phone="abc۱۲۳"))
        self.assertFalse(form.is_valid())
        self.assertIn("customer_phone", form.errors)

    def test_parts_clears_customer_fields(self):
        form = EntryForm(
            data=self.base_data(
                kind=Entry.Kind.PARTS,
                customer_name="رضایی",
                customer_phone="09123456789",
            )
        )
        self.assertTrue(form.is_valid(), form.errors)
        self.assertEqual(form.cleaned_data["customer_name"], "")
        self.assertEqual(form.cleaned_data["customer_phone"], "")


class EntryViewTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username="shop", password="test-pass-123")
        self.client.force_login(self.user)

    def test_create_entry_with_persian_digits(self):
        response = self.client.post(
            reverse("ledger:entry_create"),
            {
                "kind": Entry.Kind.REPAIR,
                "title": "تعمیر اتو",
                "appliance": Entry.Appliance.IRON,
                "amount": "۱۵۰٬۰۰۰",
                "customer_name": "آقای رضایی",
                "customer_phone": "۰۹۱۲۳۴۵۶۷۸۹",
                "date_jalali": "",
                "note": "",
            },
        )
        self.assertRedirects(response, reverse("ledger:dashboard"))
        entry = Entry.objects.get()
        self.assertEqual(entry.amount, 150_000)
        self.assertEqual(entry.date, timezone.localdate())
        self.assertEqual(entry.kind, Entry.Kind.REPAIR)
        self.assertEqual(entry.owner, self.user)
        self.assertEqual(entry.customer_name, "آقای رضایی")
        self.assertEqual(entry.customer_phone, "09123456789")

    def test_list_search_finds_by_customer_name_and_phone(self):
        make_entry(
            owner=self.user,
            title="تعمیر الف",
            customer_name="رضایی",
            customer_phone="09123456789",
        )
        make_entry(owner=self.user, title="تعمیر ب")

        response = self.client.get(reverse("ledger:entry_list"), {"q": "رضایی"})
        self.assertContains(response, "تعمیر الف")
        self.assertContains(response, fa_digits("09123456789"))
        self.assertNotContains(response, "تعمیر ب")

        response = self.client.get(reverse("ledger:entry_list"), {"q": "۰۹۱۲۳۴۵"})
        self.assertContains(response, "تعمیر الف")
        self.assertNotContains(response, "تعمیر ب")

    def test_save_and_new_redirects_back_to_form(self):
        response = self.client.post(
            reverse("ledger:entry_create"),
            {
                "kind": Entry.Kind.PARTS,
                "title": "کرباس جاروبرقی",
                "appliance": "",
                "amount": "80,000",
                "date_jalali": "",
                "note": "",
                "save_and_new": "1",
            },
        )
        self.assertRedirects(response, reverse("ledger:entry_create"))
        self.assertEqual(Entry.objects.count(), 1)

    def test_list_shows_entries_grouped_with_totals(self):
        make_entry(title="کار اول", amount=1000)
        make_entry(title="کار دوم", amount=2000)
        response = self.client.get(reverse("ledger:entry_list"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "کار اول")
        self.assertContains(response, "کار دوم")
        self.assertContains(response, fa_digits("3,000").replace(",", "٬"))

    def test_list_kind_filter_and_search(self):
        make_entry(title="تعمیر جارو", kind=Entry.Kind.REPAIR)
        make_entry(title="فیلتر اتو", kind=Entry.Kind.PARTS)
        response = self.client.get(reverse("ledger:entry_list"), {"kind": Entry.Kind.PARTS})
        self.assertContains(response, "فیلتر اتو")
        self.assertNotContains(response, "تعمیر جارو")
        response = self.client.get(reverse("ledger:entry_list"), {"q": "جارو"})
        self.assertContains(response, "تعمیر جارو")
        self.assertNotContains(response, "فیلتر اتو")

    def test_list_month_navigation_filters_by_jalali_month(self):
        prev_year, prev_month = shift_jalali_month(
            to_jalali(timezone.localdate()).year,
            to_jalali(timezone.localdate()).month,
            -1,
        )
        start, _ = jalali_month_range(prev_year, prev_month)
        make_entry(title="ماه گذشته", date=start)
        make_entry(title="این ماه")

        response = self.client.get(
            reverse("ledger:entry_list"), {"month": f"{prev_year}-{prev_month:02d}"}
        )
        self.assertContains(response, "ماه گذشته")
        self.assertNotContains(response, "این ماه")

    def test_update_prefills_jalali_date_and_saves(self):
        entry = make_entry(date=date(2026, 12, 10))
        response = self.client.get(reverse("ledger:entry_update", args=[entry.pk]))
        self.assertContains(response, jformat_numeric(to_jalali(entry.date)))

        response = self.client.post(
            reverse("ledger:entry_update", args=[entry.pk]),
            {
                "kind": Entry.Kind.REPAIR,
                "title": "عنوان جدید",
                "appliance": Entry.Appliance.VACUUM,
                "amount": "۳۰۰٬۰۰۰",
                "date_jalali": "۱۴۰۵/۰۹/۱۵",
                "note": "",
            },
        )
        self.assertRedirects(response, reverse("ledger:entry_list"))
        entry.refresh_from_db()
        self.assertEqual(entry.amount, 300_000)
        self.assertEqual(entry.title, "عنوان جدید")
        self.assertEqual(entry.date, date(2026, 12, 6))

    def test_delete_entry(self):
        entry = make_entry()
        response = self.client.post(reverse("ledger:entry_delete", args=[entry.pk]))
        self.assertRedirects(response, reverse("ledger:entry_list"))
        self.assertFalse(Entry.objects.filter(pk=entry.pk).exists())

    def test_delete_requires_post(self):
        entry = make_entry()
        response = self.client.get(reverse("ledger:entry_delete", args=[entry.pk]))
        self.assertEqual(response.status_code, 405)
        self.assertTrue(Entry.objects.filter(pk=entry.pk).exists())

    def test_add_form_offers_recent_title_suggestions(self):
        make_entry(title="سرویس موتور جاروبرقی")
        make_entry(title="کرباس جاروبرقی", kind=Entry.Kind.PARTS)
        make_entry(title="سرویس موتور جاروبرقی")  # duplicate — must appear once
        response = self.client.get(reverse("ledger:entry_create"))
        self.assertContains(response, "<datalist", count=1)
        self.assertContains(response, "سرویس موتور جاروبرقی", count=1)
        self.assertContains(response, "کرباس جاروبرقی", count=1)


class DashboardTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username="shop", password="test-pass-123")
        self.client.force_login(self.user)

    def test_dashboard_renders_for_logged_in_user(self):
        response = self.client.get(reverse("ledger:dashboard"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "کراسته")
        self.assertContains(response, "امروز")

    def test_dashboard_shows_today_jalali_date(self):
        response = self.client.get(reverse("ledger:dashboard"))
        self.assertContains(response, jformat(to_jalali()))

    def test_dashboard_shows_today_totals_and_recent(self):
        make_entry(title="تعمیر تازه", amount=123_456)
        response = self.client.get(reverse("ledger:dashboard"))
        self.assertContains(response, "تعمیر تازه")
        self.assertContains(response, fa_digits("123,456").replace(",", "٬"))
        self.assertContains(response, fa_digits(1))  # «۱ تراکنش»

    def test_dashboard_shows_month_chart_and_report_link(self):
        make_entry(amount=50_000)
        response = self.client.get(reverse("ledger:dashboard"))
        self.assertContains(response, "<svg")
        self.assertContains(response, "گزارش کامل")


class ReportHelperTests(TestCase):
    def test_daily_series_covers_full_month(self):
        make_entry(amount=700_000, date=date(2026, 12, 17))  # ۱۴۰۵/۰۹/۲۶
        series = daily_series(Entry.objects.all(), 1405, 9)
        self.assertEqual(len(series), 30)
        self.assertEqual(series[25], (26, 700_000))
        self.assertEqual(series[0], (1, 0))

    def test_daily_series_matches_month_length(self):
        _, end = jalali_month_range(1404, 12)
        series = daily_series(Entry.objects.none(), 1404, 12)
        self.assertEqual(len(series), to_jalali(end).day)

    def test_chart_svg_generates_bars_and_labels(self):
        make_entry(amount=700_000, date=date(2026, 12, 17))
        series = daily_series(Entry.objects.all(), 1405, 9)
        svg = month_chart_svg(series, 1405, 9)
        self.assertIn("<rect", svg)
        self.assertIn("<title>", svg)
        self.assertIn("۲۵", svg)  # x-axis label on day 25
        self.assertIn("۷۰۰٬۰۰۰", svg)  # tooltip amount

    def test_chart_svg_empty_month(self):
        svg = month_chart_svg(daily_series(Entry.objects.none(), 1405, 9), 1405, 9)
        self.assertNotIn("<rect", svg)
        self.assertIn("</svg>", svg)

    def test_build_month_report_aggregates(self):
        make_entry(
            title="تعمیر اول",
            amount=100_000,
            appliance=Entry.Appliance.VACUUM,
            date=date(2026, 12, 17),
        )
        make_entry(
            title="تعمیر دوم",
            amount=50_000,
            appliance=Entry.Appliance.VACUUM,
            date=date(2026, 12, 18),
        )
        make_entry(
            kind=Entry.Kind.PARTS,
            title="کرباس",
            amount=80_000,
            date=date(2026, 12, 19),
        )
        report = build_month_report(1405, 9, owner=User.objects.get(username="shop"))
        self.assertEqual(report["total"], 230_000)
        self.assertEqual(report["count"], 3)
        self.assertEqual(report["repair_count"], 2)
        self.assertEqual(report["parts_total"], 80_000)
        self.assertEqual(report["top_appliances"][0]["label"], "جاروبرقی")
        self.assertEqual(report["top_appliances"][0]["count"], 2)
        self.assertIsNone(report["delta_pct"])  # previous month is empty
        direction, _ = delta_summary(report)
        self.assertEqual(direction, "flat")

    def test_delta_summary_up_and_down(self):
        make_entry(amount=300_000, date=date(2026, 12, 17))  # آذر ۱۴۰۵
        make_entry(amount=100_000, date=date(2026, 11, 10))  # ۱۴۰۵/۰۸/۱۹
        report = build_month_report(1405, 9, owner=User.objects.get(username="shop"))
        self.assertEqual(report["prev_total"], 100_000)
        self.assertEqual(report["delta_pct"], 200)
        direction, text = delta_summary(report)
        self.assertEqual(direction, "up")
        self.assertIn("۲۰۰", text)


class MonthReportViewTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username="shop", password="test-pass-123")
        self.client.force_login(self.user)

    def test_report_renders_current_month(self):
        make_entry(title="کار گزارش")
        response = self.client.get(reverse("ledger:month_report"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "گزارش ماهانه")
        self.assertContains(response, "کار گزارش")
        self.assertContains(response, "روند روزانه")
        self.assertContains(response, "پرتکرارترین کارها")

    def test_report_respects_month_param(self):
        make_entry(title="ماه پیش", date=date(2026, 11, 10))  # ۱۴۰۵/۰۸/۱۹
        response = self.client.get(reverse("ledger:month_report"), {"month": "1405-08"})
        self.assertContains(response, "آبان ۱۴۰۵")
        self.assertContains(response, "ماه پیش")
        self.assertNotContains(response, "کار گزارش")

    def test_report_accepts_persian_digits_month_param(self):
        response = self.client.get(reverse("ledger:month_report"), {"month": "۱۴۰۵-۰۸"})
        self.assertContains(response, "آبان ۱۴۰۵")

    def test_report_invalid_month_falls_back_to_current(self):
        response = self.client.get(reverse("ledger:month_report"), {"month": "9999-99"})
        self.assertContains(response, month_label(to_jalali().year, to_jalali().month))

    def test_report_disables_next_on_current_month(self):
        response = self.client.get(reverse("ledger:month_report"))
        self.assertContains(response, "month-nav__btn--disabled")


class MultiUserIsolationTests(TestCase):
    """Each user must only ever see and modify their own entries."""

    def setUp(self):
        self.alice = User.objects.create_user(
            username="alice", password="alice-pass-123"
        )
        self.bob = User.objects.create_user(username="bob", password="bob-pass-123")
        self.alice_entry = make_entry(
            owner=self.alice, title="کار آلیس", amount=100_000
        )
        self.bob_entry = make_entry(owner=self.bob, title="کار باب", amount=500_000)

    def test_dashboard_shows_only_own_totals(self):
        self.client.force_login(self.alice)
        response = self.client.get(reverse("ledger:dashboard"))
        self.assertContains(response, fa_digits("100,000").replace(",", "٬"))
        self.assertNotContains(response, fa_digits("500,000").replace(",", "٬"))

    def test_list_shows_only_own_entries(self):
        self.client.force_login(self.bob)
        response = self.client.get(reverse("ledger:entry_list"))
        self.assertContains(response, "کار باب")
        self.assertNotContains(response, "کار آلیس")

    def test_report_scoped_to_owner(self):
        self.client.force_login(self.alice)
        response = self.client.get(reverse("ledger:month_report"))
        self.assertContains(response, "کار آلیس")
        self.assertNotContains(response, "کار باب")

    def test_cannot_edit_foreign_entry(self):
        self.client.force_login(self.alice)
        response = self.client.get(
            reverse("ledger:entry_update", args=[self.bob_entry.pk])
        )
        self.assertEqual(response.status_code, 404)

    def test_cannot_delete_foreign_entry(self):
        self.client.force_login(self.alice)
        response = self.client.post(
            reverse("ledger:entry_delete", args=[self.bob_entry.pk])
        )
        self.assertEqual(response.status_code, 404)
        self.assertTrue(Entry.objects.filter(pk=self.bob_entry.pk).exists())

    def test_title_suggestions_scoped_to_owner(self):
        self.client.force_login(self.alice)
        response = self.client.get(reverse("ledger:entry_create"))
        self.assertContains(response, "کار آلیس")
        self.assertNotContains(response, "کار باب")
