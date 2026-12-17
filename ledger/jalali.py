"""Jalali (Persian) calendar helpers backed by jdatetime."""

import re
from datetime import timedelta

import jdatetime
from django.utils import timezone

MONTH_NAMES = (
    "فروردین",
    "اردیبهشت",
    "خرداد",
    "تیر",
    "مرداد",
    "شهریور",
    "مهر",
    "آبان",
    "آذر",
    "دی",
    "بهمن",
    "اسفند",
)

# Indexed by gregorian_date.weekday() where Monday == 0.
WEEKDAY_NAMES = (
    "دوشنبه",
    "سه‌شنبه",
    "چهارشنبه",
    "پنجشنبه",
    "جمعه",
    "شنبه",
    "یکشنبه",
)

EN_TO_FA = str.maketrans("0123456789", "۰۱۲۳۴۵۶۷۸۹")
FA_TO_EN = str.maketrans("۰۱۲۳۴۵۶۷۸۹", "0123456789")
ARABIC_TO_EN = str.maketrans("٠١٢٣٤٥٦٧٨٩", "0123456789")


def fa_digits(value):
    """Convert Latin digits in *value* to Persian digits (۰-۹)."""
    return str(value).translate(EN_TO_FA)


def to_en_digits(value):
    """Convert Persian (۰-۹) and Arabic (٠-٩) digits to Latin digits."""
    return str(value).translate(FA_TO_EN).translate(ARABIC_TO_EN)


def to_jalali(gregorian_date=None):
    if gregorian_date is None:
        gregorian_date = timezone.localdate()
    return jdatetime.date.fromgregorian(date=gregorian_date)


def today_jalali():
    return to_jalali()


def jformat(jd=None, pattern="{day} {month} {year}"):
    """Format a jdatetime.date as Persian text, e.g. «۲۷ آذر ۱۴۰۵»."""
    if jd is None:
        jd = today_jalali()
    return pattern.format(
        day=fa_digits(jd.day),
        month=MONTH_NAMES[jd.month - 1],
        year=fa_digits(jd.year),
    )


def jformat_weekday(jd):
    """e.g. «شنبه ۲۷ آذر ۱۴۰۵»."""
    gregorian = jd.togregorian()
    return f"{WEEKDAY_NAMES[gregorian.weekday()]} {jformat(jd)}"


def jformat_numeric(jd, persian=True):
    """e.g. «۱۴۰۵/۰۹/۲۷» (or Latin digits when persian=False)."""
    text = f"{jd.year}/{jd.month:02d}/{jd.day:02d}"
    return fa_digits(text) if persian else text


def parse_jalali_date(text):
    """Parse user-entered Jalali date text («۱۴۰۵/۰۹/۲۰», «1405-9-20», …).

    Returns a gregorian datetime.date, or None when invalid.
    """
    if not text:
        return None
    cleaned = to_en_digits(text).strip().replace(" ", "")
    parts = re.split(r"[/\-.]", cleaned)
    if len(parts) != 3:
        return None
    try:
        year, month, day = (int(part) for part in parts)
        return jdatetime.date(year, month, day).togregorian()
    except ValueError:
        return None


def jalali_month_range(jyear, jmonth):
    """First and last gregorian date (inclusive) of a Jalali month."""
    start = jdatetime.date(jyear, jmonth, 1).togregorian()
    next_year, next_month = (jyear + 1, 1) if jmonth == 12 else (jyear, jmonth + 1)
    end = jdatetime.date(next_year, next_month, 1).togregorian() - timedelta(days=1)
    return start, end


def shift_jalali_month(jyear, jmonth, offset):
    """Return (year, month) shifted by *offset* months, wrapping across years."""
    total = jyear * 12 + (jmonth - 1) + offset
    return total // 12, total % 12 + 1


def month_label(jyear, jmonth):
    """e.g. «آذر ۱۴۰۵»."""
    return f"{MONTH_NAMES[jmonth - 1]} {fa_digits(jyear)}"
