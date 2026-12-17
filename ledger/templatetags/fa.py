from django import template

from ledger.jalali import fa_digits, jformat, today_jalali

register = template.Library()

THOUSANDS_SEPARATOR = "٬"


@register.filter(name="fa")
def persian_digits(value):
    return fa_digits(value)


@register.filter
def toman(value):
    """250000 → «۲۵۰٬۰۰۰» (Persian digits, Persian thousands separator)."""
    try:
        value = int(value)
    except (TypeError, ValueError):
        return ""
    grouped = f"{value:,}".replace(",", THOUSANDS_SEPARATOR)
    return fa_digits(grouped)


@register.simple_tag
def jdate(pattern="{day} {month} {year}"):
    """Today's Jalali date as natural Persian text."""
    return jformat(today_jalali(), pattern)
