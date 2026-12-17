"""Aggregations and report-building for the ledger."""

import jdatetime
from django.db.models import Sum
from django.utils.safestring import mark_safe

from ledger.jalali import (
    MONTH_NAMES,
    fa_digits,
    jalali_month_range,
    jformat_weekday,
    month_label,
    shift_jalali_month,
    to_jalali,
)
from ledger.models import Entry
from ledger.templatetags.fa import toman

CHART_WIDTH = 720
CHART_HEIGHT = 170
CHART_PAD_BOTTOM = 22
CHART_PAD_TOP = 8


def daily_series(entries, jyear, jmonth):
    """[(jalali_day, total)] for every day of the month, zero days included.

    *entries* must already be scoped to the given Jalali month.
    """
    totals = {}
    for entry in entries:
        jd = to_jalali(entry.date)
        totals[jd.day] = totals.get(jd.day, 0) + entry.amount
    _, month_end = jalali_month_range(jyear, jmonth)
    last_day = to_jalali(month_end).day
    return [(day, totals.get(day, 0)) for day in range(1, last_day + 1)]


def month_chart_svg(series, jyear, jmonth):
    """Inline SVG bar chart of daily totals — no JS, no chart library.

    Fully self-generated from integers and static month names, hence safe.
    """
    max_total = max((total for _, total in series), default=0)
    usable = CHART_HEIGHT - CHART_PAD_BOTTOM - CHART_PAD_TOP
    step = CHART_WIDTH / len(series)
    bar_width = max(step * 0.62, 1.5)

    parts = [
        f'<svg class="chart" viewBox="0 0 {CHART_WIDTH} {CHART_HEIGHT}" role="img" '
        f'aria-label="نمودار درآمد روزانه {month_label(jyear, jmonth)}">'
    ]
    for index, (day, total) in enumerate(series):
        if max_total > 0 and total > 0:
            bar_height = max(round(total / max_total * usable), 2)
        else:
            bar_height = 0
        x = index * step + (step - bar_width) / 2
        y = CHART_HEIGHT - CHART_PAD_BOTTOM - bar_height
        if bar_height:
            title = f"{fa_digits(day)} {MONTH_NAMES[jmonth - 1]}: {toman(total)} تومان"
            parts.append(
                f'<rect x="{x:.1f}" y="{y}" width="{bar_width:.1f}" '
                f'height="{bar_height}" rx="2" class="chart__bar">'
                f"<title>{title}</title></rect>"
            )
        if day % 5 == 0 or day == 1:
            parts.append(
                f'<text x="{index * step + step / 2:.1f}" '
                f'y="{CHART_HEIGHT - 6}" class="chart__label">{fa_digits(day)}</text>'
            )
    parts.append("</svg>")
    return mark_safe("".join(parts))


def _top_group(entries, key_fn):
    groups = {}
    for entry in entries:
        key = key_fn(entry)
        stats = groups.setdefault(key, {"count": 0, "total": 0})
        stats["count"] += 1
        stats["total"] += entry.amount
    return groups


def build_month_report(jyear, jmonth, owner):
    """Aggregate everything the monthly report page needs, scoped to *owner*."""
    start, end = jalali_month_range(jyear, jmonth)
    entries = list(Entry.objects.filter(owner=owner, date__gte=start, date__lte=end))
    total = sum(entry.amount for entry in entries)
    count = len(entries)

    repair_entries = [e for e in entries if e.kind == Entry.Kind.REPAIR]
    parts_entries = [e for e in entries if e.kind == Entry.Kind.PARTS]
    repair_total = sum(e.amount for e in repair_entries)
    parts_total = sum(e.amount for e in parts_entries)

    series = daily_series(entries, jyear, jmonth)
    active_days = [item for item in series if item[1] > 0]
    busiest = max(active_days, key=lambda item: item[1]) if active_days else None
    busiest_label = ""
    if busiest:
        busiest_date = jdatetime.date(jyear, jmonth, busiest[0]).togregorian()
        busiest_label = jformat_weekday(to_jalali(busiest_date))

    appliance_groups = _top_group(repair_entries, lambda e: e.appliance or "-")
    top_appliances = []
    for key, stats in appliance_groups.items():
        if key == "-":
            continue
        top_appliances.append(
            {
                "label": Entry.Appliance(key).label,
                "count": stats["count"],
                "total": stats["total"],
            }
        )
    top_appliances.sort(key=lambda s: (-s["count"], -s["total"]))
    top_appliances = top_appliances[:4]

    title_groups = _top_group(entries, lambda e: e.title.strip())
    top_titles = [
        {"label": key, "count": stats["count"], "total": stats["total"]}
        for key, stats in title_groups.items()
    ]
    top_titles.sort(key=lambda s: (-s["count"], -s["total"]))
    top_titles = top_titles[:5]

    prev_year, prev_month = shift_jalali_month(jyear, jmonth, -1)
    prev_start, prev_end = jalali_month_range(prev_year, prev_month)
    prev_total = (
        Entry.objects.filter(
            owner=owner, date__gte=prev_start, date__lte=prev_end
        ).aggregate(total=Sum("amount"))["total"]
        or 0
    )

    if prev_total > 0 and total != prev_total:
        delta_pct = round((total - prev_total) * 100 / prev_total)
    else:
        delta_pct = None

    return {
        "jyear": jyear,
        "jmonth": jmonth,
        "label": month_label(jyear, jmonth),
        "total": total,
        "count": count,
        "repair_total": repair_total,
        "repair_count": len(repair_entries),
        "parts_total": parts_total,
        "parts_count": len(parts_entries),
        "repair_pct": round(repair_total * 100 / total) if total else 0,
        "active_day_count": len(active_days),
        "avg_active": total // len(active_days) if active_days else 0,
        "busiest": ({"label": busiest_label, "total": busiest[1]} if busiest else None),
        "chart": month_chart_svg(series, jyear, jmonth),
        "top_appliances": top_appliances,
        "top_titles": top_titles,
        "prev_label": month_label(prev_year, prev_month),
        "prev_total": prev_total,
        "delta_pct": delta_pct,
    }


def delta_summary(report):
    """Human-facing comparison text with the previous month."""
    delta_pct = report["delta_pct"]
    prev_label = report["prev_label"]
    if delta_pct is None:
        if report["prev_total"] == 0:
            return "flat", f"در {prev_label} تراکنشی ثبت نشده بود"
        return "flat", f"هم‌اندازه‌ی {prev_label}"
    if delta_pct > 0:
        return "up", f"{fa_digits(abs(delta_pct))}٪ بیشتر از {prev_label}"
    return "down", f"{fa_digits(abs(delta_pct))}٪ کمتر از {prev_label}"
