import re
from datetime import timedelta
from itertools import groupby
from operator import attrgetter

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db.models import Q, Sum
from django.http import HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from ledger.exports import available_formats, collect_contacts, get_exporter
from ledger.forms import EntryForm, PhoneExportForm
from ledger.jalali import (
    jalali_month_range,
    jformat,
    jformat_numeric,
    jformat_weekday,
    month_label,
    shift_jalali_month,
    to_en_digits,
    to_jalali,
    today_jalali,
)
from ledger.models import Entry
from ledger.reports import (
    build_month_report,
    daily_series,
    delta_summary,
    month_chart_svg,
)

MONTH_PARAM_RE = re.compile(r"^(\d{3,4})-(\d{1,2})$")


def _resolve_month(request, today_j):
    """Parse ?month=1405-09 (Persian or Latin digits); fall back to current."""
    jyear, jmonth = today_j.year, today_j.month
    match = MONTH_PARAM_RE.match(to_en_digits((request.GET.get("month") or "").strip()))
    if match:
        candidate = (int(match.group(1)), int(match.group(2)))
        try:
            jalali_month_range(*candidate)
        except ValueError:
            pass
        else:
            jyear, jmonth = candidate
    return jyear, jmonth


def _month_nav(jyear, jmonth, today_j):
    prev_year, prev_month = shift_jalali_month(jyear, jmonth, -1)
    next_year, next_month = shift_jalali_month(jyear, jmonth, 1)
    return {
        "month_param": f"{jyear}-{jmonth:02d}",
        "prev_param": f"{prev_year}-{prev_month:02d}",
        "next_param": f"{next_year}-{next_month:02d}",
        "next_disabled": (jyear, jmonth) >= (today_j.year, today_j.month),
    }


def _title_suggestions(user, limit=8):
    """Most recently used distinct titles, for the quick-entry datalist.

    Done in Python so it stays correct on every database backend.
    """
    seen = set()
    suggestions = []
    titles = (
        Entry.objects.filter(owner=user)
        .order_by("-created_at")
        .values_list("title", flat=True)
    )
    for title in titles:
        title = title.strip()
        if title and title not in seen:
            seen.add(title)
            suggestions.append(title)
            if len(suggestions) >= limit:
                break
    return suggestions


@login_required
def dashboard(request):
    today = timezone.localdate()
    today_j = today_jalali()

    today_entries = Entry.objects.filter(owner=request.user, date=today)
    today_total = today_entries.aggregate(total=Sum("amount"))["total"] or 0
    today_count = today_entries.count()

    month_start, month_end = jalali_month_range(today_j.year, today_j.month)
    month_entries = Entry.objects.filter(
        owner=request.user, date__gte=month_start, date__lte=month_end
    )
    month_total = month_entries.aggregate(total=Sum("amount"))["total"] or 0
    month_count = month_entries.count()

    series = daily_series(month_entries, today_j.year, today_j.month)

    context = {
        "today": jformat(today_j),
        "today_total": today_total,
        "today_count": today_count,
        "month_label": month_label(today_j.year, today_j.month),
        "month_total": month_total,
        "month_count": month_count,
        "month_param": f"{today_j.year}-{today_j.month:02d}",
        "chart": month_chart_svg(series, today_j.year, today_j.month),
        "recent": Entry.objects.filter(owner=request.user)[:5],
    }
    return render(request, "ledger/dashboard.html", context)


@login_required
def entry_create(request):
    if request.method == "POST":
        form = EntryForm(request.POST, user=request.user)
        if form.is_valid():
            form.save()
            messages.success(request, "تراکنش ثبت شد")
            if "save_and_new" in request.POST:
                return redirect("ledger:entry_create")
            return redirect("ledger:dashboard")
    else:
        form = EntryForm(user=request.user)

    yesterday_jalali = jformat_numeric(
        to_jalali(timezone.localdate() - timedelta(days=1))
    )
    return render(
        request,
        "ledger/entry_form.html",
        {
            "form": form,
            "is_edit": False,
            "back_url": reverse("ledger:dashboard"),
            "yesterday_jalali": yesterday_jalali,
            "title_suggestions": _title_suggestions(request.user),
        },
    )


@login_required
def entry_update(request, pk):
    entry = get_object_or_404(Entry, pk=pk, owner=request.user)
    if request.method == "POST":
        form = EntryForm(request.POST, instance=entry, user=request.user)
        if form.is_valid():
            form.save()
            messages.success(request, "تغییرات ذخیره شد")
            return redirect("ledger:entry_list")
    else:
        form = EntryForm(instance=entry, user=request.user)
    return render(
        request,
        "ledger/entry_form.html",
        {
            "form": form,
            "is_edit": True,
            "back_url": reverse("ledger:entry_list"),
            "title_suggestions": _title_suggestions(request.user),
        },
    )


@login_required
@require_POST
def entry_delete(request, pk):
    entry = get_object_or_404(Entry, pk=pk, owner=request.user)
    entry.delete()
    messages.success(request, "تراکنش حذف شد")
    return redirect("ledger:entry_list")


@login_required
def entry_list(request):
    today_j = today_jalali()
    jyear, jmonth = _resolve_month(request, today_j)

    start, end = jalali_month_range(jyear, jmonth)
    entries_qs = Entry.objects.filter(
        owner=request.user, date__gte=start, date__lte=end
    )

    kind = request.GET.get("kind") or ""
    if kind in Entry.Kind.values:
        entries_qs = entries_qs.filter(kind=kind)
    else:
        kind = ""

    query = (request.GET.get("q") or "").strip()
    if query:
        query_filter = (
            Q(title__icontains=query)
            | Q(note__icontains=query)
            | Q(customer_name__icontains=query)
        )
        phone_digits = to_en_digits(query).replace(" ", "").replace("-", "")
        if phone_digits and any(ch.isdigit() for ch in phone_digits):
            query_filter |= Q(customer_phone__contains=phone_digits)
        entries_qs = entries_qs.filter(query_filter)

    entries = list(entries_qs.order_by("-date", "-created_at"))
    total = sum(entry.amount for entry in entries)

    days = []
    for gregorian_date, group in groupby(entries, key=attrgetter("date")):
        group = list(group)
        jd = to_jalali(gregorian_date)
        days.append(
            {
                "label": jformat_weekday(jd),
                "total": sum(entry.amount for entry in group),
                "entries": group,
            }
        )

    context = {
        "days": days,
        "total": total,
        "count": len(entries),
        "month_label": month_label(jyear, jmonth),
        **_month_nav(jyear, jmonth, today_j),
        "kind": kind,
        "query": query,
        "export_formats": available_formats(),
    }
    return render(request, "ledger/entry_list.html", context)


@login_required
def month_report(request):
    today_j = today_jalali()
    jyear, jmonth = _resolve_month(request, today_j)

    report = build_month_report(jyear, jmonth, owner=request.user)
    direction, delta_text = delta_summary(report)

    context = {
        **report,
        **_month_nav(jyear, jmonth, today_j),
        "delta_direction": direction,
        "delta_text": delta_text,
    }
    return render(request, "ledger/report.html", context)


def _validated_export_form(request) -> PhoneExportForm | None:
    form = PhoneExportForm(request.GET)
    if not form.is_valid():
        return None
    return form


@login_required
def phone_export(request):
    """Stream the phone-number file selected in the export dialog."""
    form = _validated_export_form(request)
    if form is None:
        messages.error(request, "تنظیمات خروجی نامعتبر است.")
        return redirect("ledger:entry_list")

    contacts = collect_contacts(
        request.user,
        date_range=form.date_range(),
        dedupe=not form.cleaned_data["include_duplicates"],
    )
    exporter = get_exporter(form.cleaned_data["format"])
    response = HttpResponse(
        exporter.render(contacts, include_names=not form.cleaned_data["exclude_names"]),
        content_type=exporter.content_type,
    )
    response["Content-Disposition"] = (
        f'attachment; filename="{exporter.filename(form.scope_token())}"'
    )
    return response


@login_required
def phone_export_preview(request):
    """Live count of the numbers the current filters would export."""
    form = _validated_export_form(request)
    if form is None:
        return JsonResponse({"count": None}, status=400)

    contacts = collect_contacts(
        request.user,
        date_range=form.date_range(),
        dedupe=not form.cleaned_data["include_duplicates"],
    )
    return JsonResponse({"count": len(contacts)})
