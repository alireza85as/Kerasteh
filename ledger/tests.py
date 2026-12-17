import json
from datetime import date, timedelta

from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from ledger.exports import (
    UNKNOWN_NAME,
    Contact,
    Exporter,
    available_formats,
    collect_contacts,
    get_exporter,
    normalize_phone,
    register_exporter,
)
from ledger.forms import EntryForm, PhoneExportForm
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

    def test_parts_keeps_customer_fields(self):
        form = EntryForm(
            data=self.base_data(
                kind=Entry.Kind.PARTS,
                customer_name="رضایی",
                customer_phone="09123456789",
            )
        )
        self.assertTrue(form.is_valid(), form.errors)
        self.assertEqual(form.cleaned_data["customer_name"], "رضایی")
        self.assertEqual(form.cleaned_data["customer_phone"], "09123456789")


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


class PhoneNormalizationTests(TestCase):
    def test_normalize_phone_variants(self):
        cases = {
            "09123456789": "09123456789",
            "۰۹۱۲۳۴۵۶۷۸۹": "09123456789",
            "0912 345 6789": "09123456789",
            "0912-345-6789": "09123456789",
            "+989123456789": "09123456789",
            "989123456789": "09123456789",
            "9123456789": "09123456789",
            "00989123456789": "09123456789",
            "02112345678": "",
            "0912345": "",
            "": "",
            "abc": "",
        }
        for raw, expected in cases.items():
            with self.subTest(raw=raw):
                self.assertEqual(normalize_phone(raw), expected)


class CollectContactsTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username="shop", password="test-pass-123")

    def test_collects_only_own_entries_with_phone(self):
        make_entry(owner=self.user, customer_name="رضایی", customer_phone="09123456789")
        make_entry(owner=self.user, title="بدون شماره")
        other = User.objects.create_user(username="other", password="other-pass-123")
        make_entry(owner=other, customer_name="دیگری", customer_phone="09121112233")

        contacts = collect_contacts(self.user)
        self.assertEqual([contact.phone for contact in contacts], ["09123456789"])

    def test_empty_name_becomes_unknown(self):
        make_entry(owner=self.user, customer_phone="09123456789")
        contact = collect_contacts(self.user)[0]
        self.assertEqual(contact.name, "")
        self.assertEqual(contact.display_name, UNKNOWN_NAME)

    def test_dedupe_keeps_latest_non_empty_name(self):
        make_entry(owner=self.user, customer_phone="09123456789", title="بدون نام")
        make_entry(owner=self.user, customer_phone="09123456789", customer_name="قدیمی")
        make_entry(owner=self.user, customer_phone="09123456789", customer_name="جدید")

        contacts = collect_contacts(self.user, dedupe=True)
        self.assertEqual(len(contacts), 1)
        self.assertEqual(contacts[0].name, "جدید")

    def test_dedupe_off_keeps_every_entry(self):
        make_entry(owner=self.user, customer_phone="09123456789")
        make_entry(owner=self.user, customer_phone="09123456789")
        self.assertEqual(len(collect_contacts(self.user, dedupe=False)), 2)

    def test_non_mobile_numbers_are_skipped_or_normalized(self):
        make_entry(owner=self.user, customer_phone="02112345678")
        make_entry(owner=self.user, customer_phone="+989123456789")
        contacts = collect_contacts(self.user)
        self.assertEqual([contact.phone for contact in contacts], ["09123456789"])

    def test_date_range_filter(self):
        make_entry(owner=self.user, customer_phone="09120000001", date=date(2026, 11, 23))
        make_entry(owner=self.user, customer_phone="09120000002", date=date(2026, 12, 15))

        contacts = collect_contacts(self.user, date_range=(date(2026, 12, 1), date(2026, 12, 31)))
        self.assertEqual([contact.phone for contact in contacts], ["09120000002"])


class ExporterTests(TestCase):
    def sample_contacts(self):
        return [
            Contact("09123456789", "رضایی"),
            Contact("09121112233", ""),
        ]

    def test_txt_one_number_per_line(self):
        payload = get_exporter("txt").render(self.sample_contacts()).decode("utf-8")
        self.assertEqual(payload, "09123456789\n09121112233\n")

    def test_txt_ignores_names_option(self):
        exporter = get_exporter("txt")
        self.assertEqual(
            exporter.render(self.sample_contacts(), include_names=False),
            exporter.render(self.sample_contacts(), include_names=True),
        )

    def test_csv_without_names_has_single_column(self):
        text = (
            get_exporter("csv")
            .render(self.sample_contacts(), include_names=False)
            .decode("utf-8-sig")
        )
        self.assertEqual(text, "phone\r\n09123456789\r\n09121112233\r\n")

    def test_json_without_names_only_phone_keys(self):
        data = json.loads(
            get_exporter("json").render(self.sample_contacts(), include_names=False)
        )
        self.assertEqual(data, [{"phone": "09123456789"}, {"phone": "09121112233"}])

    def test_vcf_without_names_falls_back_to_phone_as_fn(self):
        text = (
            get_exporter("vcf")
            .render(self.sample_contacts(), include_names=False)
            .decode("utf-8")
        )
        self.assertIn("FN:09123456789", text)
        self.assertIn("FN:09121112233", text)
        self.assertNotIn(UNKNOWN_NAME, text)

    def test_format_capabilities_are_exposed(self):
        capabilities = {
            item["key"]: item["supports_names"] for item in available_formats()
        }
        self.assertFalse(capabilities["txt"])
        self.assertTrue(capabilities["csv"])
        self.assertTrue(capabilities["vcf"])

    def test_csv_has_bom_header_and_unknown_name(self):
        payload = get_exporter("csv").render(self.sample_contacts())
        self.assertTrue(payload.startswith(b"\xef\xbb\xbf"))
        text = payload.decode("utf-8-sig")
        self.assertIn("phone,name", text)
        self.assertIn("09123456789,رضایی", text)
        self.assertIn(f"09121112233,{UNKNOWN_NAME}", text)

    def test_json_structure(self):
        data = json.loads(get_exporter("json").render(self.sample_contacts()))
        self.assertEqual(data[0], {"phone": "09123456789", "name": "رضایی"})
        self.assertEqual(data[1]["name"], UNKNOWN_NAME)

    def test_vcf_contains_tel_and_fn(self):
        text = get_exporter("vcf").render(self.sample_contacts()).decode("utf-8")
        self.assertIn("BEGIN:VCARD", text)
        self.assertIn("TEL;TYPE=CELL:09123456789", text)
        self.assertIn(f"FN:{UNKNOWN_NAME}", text)

    def test_registry_lookup_and_unknown_format_error(self):
        self.assertEqual(get_exporter("txt").key, "txt")
        with self.assertRaises(ValueError):
            get_exporter("pdf")

    def test_new_format_registers_without_modifying_existing_code(self):
        @register_exporter
        class DummyExporter(Exporter):
            key = "dummy-test"
            label = "آزمایشی"

            def render(self, contacts):
                return b""

        self.assertIn("dummy-test", [item["key"] for item in available_formats()])


class PhoneExportFormTests(TestCase):
    def base_data(self, **overrides):
        data = {"scope": "month", "format": "txt", "month": ""}
        data.update(overrides)
        return data

    def test_duplicates_included_only_when_requested(self):
        form = PhoneExportForm(data=self.base_data())
        self.assertTrue(form.is_valid(), form.errors)
        self.assertFalse(form.cleaned_data["include_duplicates"])

        form = PhoneExportForm(data=self.base_data(include_duplicates="on"))
        self.assertTrue(form.is_valid(), form.errors)
        self.assertTrue(form.cleaned_data["include_duplicates"])

    def test_names_excluded_only_when_requested(self):
        form = PhoneExportForm(data=self.base_data())
        self.assertTrue(form.is_valid(), form.errors)
        self.assertFalse(form.cleaned_data["exclude_names"])

        form = PhoneExportForm(data=self.base_data(exclude_names="on"))
        self.assertTrue(form.is_valid(), form.errors)
        self.assertTrue(form.cleaned_data["exclude_names"])

    def test_valid_form_fills_current_month(self):
        form = PhoneExportForm(data=self.base_data())
        self.assertTrue(form.is_valid(), form.errors)
        today_j = to_jalali(timezone.localdate())
        self.assertEqual(
            form.cleaned_data["month"], f"{today_j.year}-{today_j.month:02d}"
        )

    def test_month_with_persian_digits_accepted(self):
        form = PhoneExportForm(data=self.base_data(month="۱۴۰۵-۰۹"))
        self.assertTrue(form.is_valid(), form.errors)
        self.assertEqual(form.date_range(), jalali_month_range(1405, 9))
        self.assertEqual(form.scope_token(), "1405-09")

    def test_invalid_month_rejected(self):
        form = PhoneExportForm(data=self.base_data(month="1405-13"))
        self.assertFalse(form.is_valid())
        self.assertIn("month", form.errors)

    def test_invalid_format_rejected(self):
        form = PhoneExportForm(data=self.base_data(format="pdf"))
        self.assertFalse(form.is_valid())
        self.assertIn("format", form.errors)

    def test_all_time_scope_has_no_date_range(self):
        form = PhoneExportForm(data=self.base_data(scope="all"))
        self.assertTrue(form.is_valid(), form.errors)
        self.assertIsNone(form.date_range())
        self.assertEqual(form.scope_token(), "all")


class PhoneExportViewTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username="shop", password="test-pass-123")
        self.client.force_login(self.user)

    def test_requires_login(self):
        self.client.logout()
        response = self.client.get(reverse("ledger:phone_export"), {"format": "txt"})
        self.assertEqual(response.status_code, 302)

    def test_txt_download(self):
        make_entry(owner=self.user, customer_name="رضایی", customer_phone="09123456789")
        response = self.client.get(
            reverse("ledger:phone_export"), {"scope": "month", "format": "txt"}
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Content-Type"], "text/plain; charset=utf-8")
        self.assertIn("attachment", response["Content-Disposition"])
        self.assertEqual(response.content.decode("utf-8"), "09123456789\n")

    def test_all_time_csv_filename(self):
        make_entry(owner=self.user, customer_phone="09123456789")
        response = self.client.get(
            reverse("ledger:phone_export"), {"scope": "all", "format": "csv"}
        )
        self.assertIn(
            'filename="kerasteh-phones-all.csv"', response["Content-Disposition"]
        )

    def test_csv_export_without_names(self):
        make_entry(owner=self.user, customer_name="رضایی", customer_phone="09123456789")
        make_entry(owner=self.user, customer_phone="09121112233")
        response = self.client.get(
            reverse("ledger:phone_export"),
            {"scope": "all", "format": "csv", "exclude_names": "on"},
        )
        text = response.content.decode("utf-8-sig")
        self.assertIn("09123456789", text)
        self.assertIn("09121112233", text)
        self.assertNotIn("رضایی", text)
        self.assertNotIn(UNKNOWN_NAME, text)

    def test_preview_returns_deduped_count(self):
        make_entry(owner=self.user, customer_phone="09123456789")
        make_entry(owner=self.user, customer_phone="09123456789")
        response = self.client.get(
            reverse("ledger:phone_export_preview"), {"scope": "month", "format": "txt"}
        )
        self.assertEqual(response.json(), {"count": 1})

    def test_preview_count_differs_between_month_and_all_scopes(self):
        make_entry(owner=self.user, customer_phone="09123456789")
        make_entry(
            owner=self.user,
            customer_phone="09121112233",
            date=timezone.localdate() - timedelta(days=90),
        )
        response = self.client.get(
            reverse("ledger:phone_export_preview"), {"scope": "month", "format": "txt"}
        )
        self.assertEqual(response.json(), {"count": 1})
        response = self.client.get(
            reverse("ledger:phone_export_preview"), {"scope": "all", "format": "txt"}
        )
        self.assertEqual(response.json(), {"count": 2})

    def test_invalid_params_redirect_with_message(self):
        response = self.client.get(
            reverse("ledger:phone_export"), {"scope": "month", "format": "pdf"}
        )
        self.assertRedirects(response, reverse("ledger:entry_list"))

    def test_owner_isolation(self):
        other = User.objects.create_user(username="other", password="other-pass-123")
        make_entry(owner=other, customer_phone="09120000009")
        response = self.client.get(
            reverse("ledger:phone_export_preview"), {"scope": "all", "format": "txt"}
        )
        self.assertEqual(response.json(), {"count": 0})
