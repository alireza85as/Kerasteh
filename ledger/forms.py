import re

from django import forms
from django.utils import timezone

from ledger.exports import available_formats
from ledger.jalali import (
    jalali_month_range,
    jformat_numeric,
    parse_jalali_date,
    to_en_digits,
    to_jalali,
)
from ledger.models import Entry

# Latin comma, Arabic thousands separator (٬) and Arabic comma (،) are all
# accepted when typing amounts.
AMOUNT_SEPARATORS = (",", "٬", "،")
MAX_AMOUNT = 999_999_999_999
MONTH_PARAM_RE = re.compile(r"^(\d{3,4})-(\d{1,2})$")


class EntryForm(forms.ModelForm):
    amount = forms.CharField(
        label="مبلغ (تومان)",
        max_length=32,
        widget=forms.TextInput(
            attrs={
                "class": "field__input",
                "inputmode": "numeric",
                "autocomplete": "off",
                "placeholder": "مثلاً ۲۵۰٬۰۰۰",
            }
        ),
    )
    date_jalali = forms.CharField(
        label="تاریخ",
        required=False,
        max_length=16,
        widget=forms.TextInput(
            attrs={
                "class": "field__input",
                "inputmode": "numeric",
                "autocomplete": "off",
                "placeholder": "مثلاً ۱۴۰۵/۰۹/۲۰",
            }
        ),
        help_text="خالی بگذارید تا امروز ثبت شود.",
    )

    customer_name = forms.CharField(
        label="نام مشتری",
        required=False,
        max_length=80,
        widget=forms.TextInput(
            attrs={
                "class": "field__input",
                "autocomplete": "off",
                "placeholder": "اختیاری؛ مثلاً: آقای رضایی",
            }
        ),
    )
    customer_phone = forms.CharField(
        label="شماره موبایل",
        required=False,
        max_length=15,
        widget=forms.TextInput(
            attrs={
                "class": "field__input",
                "inputmode": "tel",
                "autocomplete": "off",
                "placeholder": "اختیاری؛ مثلاً ۰۹۱۲۳۴۵۶۷۸۹",
            }
        ),
    )

    field_order = [
        "kind",
        "title",
        "appliance",
        "amount",
        "customer_name",
        "customer_phone",
        "date_jalali",
        "note",
    ]

    class Meta:
        model = Entry
        fields = ("kind", "title", "appliance", "amount", "customer_name", "customer_phone", "note")
        widgets = {
            "title": forms.TextInput(
                attrs={
                    "class": "field__input",
                    "autofocus": "autofocus",
                    "placeholder": "مثلاً: تعمیر موتور جاروبرقی",
                    "list": "title-suggestions",
                }
            ),
            "appliance": forms.Select(attrs={"class": "field__input"}),
            "note": forms.Textarea(
                attrs={
                    "class": "field__input field__input--area",
                    "rows": 2,
                    "placeholder": "اختیاری",
                }
            ),
        }

    def __init__(self, *args, user=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.user = user
        if self.instance and self.instance.pk:
            self.fields["date_jalali"].initial = jformat_numeric(
                to_jalali(self.instance.date)
            )

    def clean_amount(self):
        raw = to_en_digits(self.cleaned_data.get("amount", "")).strip()
        for separator in AMOUNT_SEPARATORS:
            raw = raw.replace(separator, "")
        raw = raw.replace(" ", "")
        if not raw.isdigit():
            raise forms.ValidationError("مبلغ را به تومان وارد کنید؛ مثلاً ۲۵۰٬۰۰۰")
        value = int(raw)
        if not 1 <= value <= MAX_AMOUNT:
            raise forms.ValidationError("مبلغ واردشده معتبر نیست.")
        return value

    def clean_date_jalali(self):
        raw = (self.cleaned_data.get("date_jalali") or "").strip()
        if not raw:
            return timezone.localdate()
        parsed = parse_jalali_date(raw)
        if parsed is None:
            raise forms.ValidationError("تاریخ را به شکل ۱۴۰۵/۰۹/۲۰ وارد کنید.")
        return parsed

    def clean_customer_name(self):
        return (self.cleaned_data.get("customer_name") or "").strip()

    def clean_customer_phone(self):
        raw = to_en_digits(self.cleaned_data.get("customer_phone") or "").strip()
        if not raw:
            return ""
        normalized = raw.replace(" ", "").replace("-", "")
        digits = normalized[1:] if normalized.startswith("+") else normalized
        if not digits.isdigit() or not 4 <= len(digits) <= 15:
            raise forms.ValidationError(
                "شماره تماس را درست وارد کنید؛ مثلاً ۰۹۱۲۳۴۵۶۷۸۹"
            )
        return normalized

    def clean(self):
        cleaned = super().clean()
        date_value = cleaned.get("date_jalali")
        if date_value and date_value > timezone.localdate():
            self.add_error("date_jalali", "تاریخ نمی‌تواند در آینده باشد.")
        if cleaned.get("kind") == Entry.Kind.PARTS:
            cleaned["appliance"] = ""
            cleaned["customer_name"] = ""
            cleaned["customer_phone"] = ""
        return cleaned

    def save(self, commit=True):
        self.instance.date = self.cleaned_data["date_jalali"]
        if self.user is not None:
            self.instance.owner = self.user
        return super().save(commit)


class PhoneExportForm(forms.Form):
    """Filters and output options for the phone-number export dialog."""

    SCOPE_MONTH = "month"
    SCOPE_ALL = "all"
    SCOPE_CHOICES = [
        (SCOPE_MONTH, "ماه جاری"),
        (SCOPE_ALL, "همه زمان‌ها"),
    ]

    scope = forms.ChoiceField(choices=SCOPE_CHOICES, initial=SCOPE_MONTH)
    format = forms.ChoiceField(
        choices=[(item["key"], item["label"]) for item in available_formats()]
    )
    include_duplicates = forms.BooleanField(required=False)
    month = forms.CharField(required=False, max_length=8)

    def clean_month(self):
        raw = to_en_digits((self.cleaned_data.get("month") or "").strip())
        if not raw:
            today_j = to_jalali(timezone.localdate())
            return f"{today_j.year}-{today_j.month:02d}"
        match = MONTH_PARAM_RE.match(raw)
        if not match:
            raise forms.ValidationError("ماه نامعتبر است.")
        jyear, jmonth = int(match.group(1)), int(match.group(2))
        try:
            jalali_month_range(jyear, jmonth)
        except ValueError:
            raise forms.ValidationError("ماه نامعتبر است.") from None
        return f"{jyear}-{jmonth:02d}"

    def date_range(self):
        """(start, end) for the selected scope; ``None`` means all-time."""
        if self.cleaned_data.get("scope") != self.SCOPE_MONTH:
            return None
        jyear, jmonth = self.cleaned_data["month"].split("-")
        return jalali_month_range(int(jyear), int(jmonth))

    def scope_token(self):
        """Filename-safe token describing the scope, e.g. ``1405-09``/``all``."""
        if self.cleaned_data.get("scope") == self.SCOPE_MONTH:
            return self.cleaned_data["month"]
        return self.SCOPE_ALL
