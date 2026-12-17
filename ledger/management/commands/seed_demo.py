"""Seed the ledger with realistic demo scenarios for the repair shop.

Usage:
    python manage.py seed_demo
    python manage.py seed_demo --months 6 --clear
    python manage.py seed_demo --months 12 --seed 7

Creates a few Jalali months of plausible traffic: seasonal appliance mix
(vacuum in winter, fans in summer), quiet Fridays, busy pre-Nowruz weeks,
occasional big-ticket jobs and small parts sales.
"""

import random
from datetime import timedelta

from django.core.management.base import BaseCommand
from django.db import transaction
from django.utils import timezone

from ledger.jalali import jalali_month_range, to_jalali
from ledger.models import Entry

# (title, min_amount, max_amount) — realistic Toman ranges.
REPAIR_TITLES = {
    Entry.Appliance.VACUUM: [
        ("سرویس کامل جاروبرقی", 180_000, 320_000),
        ("تعویض زغال موتور جاروبرقی", 220_000, 380_000),
        ("تعویض فلنج موتور", 260_000, 420_000),
        ("رفع صدای موتور جاروبرقی", 200_000, 400_000),
        ("تعویض کابل برق جاروبرقی", 230_000, 390_000),
        ("تعمیر برد الکترونیک جاروبرقی", 420_000, 700_000),
        ("کویل‌پیچی موتور جاروبرقی", 750_000, 1_350_000),
        ("تعویض موتور کامل جاروبرقی", 1_250_000, 2_100_000),
    ],
    Entry.Appliance.IRON: [
        ("رفع نشتی مخزن بخار اتو", 180_000, 350_000),
        ("تعویض المنت اتو", 360_000, 620_000),
        ("تعمیر کلید و پایه اتو", 150_000, 300_000),
        ("تعویض نازل اتوی بخار", 260_000, 450_000),
        ("تعمیر برد بخار اتو", 380_000, 650_000),
        ("سرویس کامل اتوی بخار", 220_000, 400_000),
    ],
    Entry.Appliance.FAN: [
        ("تعویض خازن پنکه", 120_000, 220_000),
        ("تعمیر کلید دور پنکه", 130_000, 260_000),
        ("کویل‌پیچی موتور پنکه", 420_000, 720_000),
        ("رفع لرزش و سرویس هد پنکه", 110_000, 210_000),
        ("تعمیر موتور پنکه رومیزی", 300_000, 550_000),
    ],
    Entry.Appliance.OTHER: [
        ("تعمیر چرخ گوشت", 280_000, 520_000),
        ("تعمیر آبمیوه‌گیری", 250_000, 480_000),
        ("تعمیر مخلوط‌کن", 180_000, 350_000),
        ("تعمیر سماور برقی", 200_000, 380_000),
        ("تعویض دوشاخه و سیم دستگاه", 80_000, 180_000),
        ("تعمیر شارژر دستگاه", 120_000, 240_000),
    ],
}

PARTS_TITLES = [
    ("کیسه جاروبرقی (بسته ۵ عددی)", 35_000, 65_000),
    ("کرباس جاروبرقی", 65_000, 120_000),
    ("فیلتر HEPA جاروبرقی", 150_000, 300_000),
    ("زغال موتور (جفت)", 65_000, 120_000),
    ("خرطومی جاروبرقی", 450_000, 900_000),
    ("لوله تلسکوپی جاروبرقی", 380_000, 700_000),
    ("برس فرش جاروبرقی", 250_000, 450_000),
    ("المنت اتو", 190_000, 380_000),
    ("ترموستات اتو", 90_000, 170_000),
    ("پایه اتوی بخار", 300_000, 550_000),
    ("خازن پنکه", 45_000, 100_000),
    ("پره پنکه", 60_000, 140_000),
    ("سیم برق دو متری", 100_000, 190_000),
    ("دوشاخه برق", 30_000, 70_000),
]

NOTES = [
    "مشتری قدیمی — کمی تخفیف دادم",
    "تضمین یک‌ماهه داده شد",
    "قطعه از بازار تهیه شد",
    "بدون موتور یدکی؛ سفارش داده شد",
    "قرار تحویل فردا گذاشت",
    "خراب موتور پیش ما ماند",
    "تماس بگیرد، آماده تحویل است",
]

# Seasonal demand multiplier per appliance, indexed by Jalali month.
SEASON = {
    Entry.Appliance.VACUUM: {
        1: 1.1,
        2: 1.2,
        3: 0.9,
        4: 0.8,
        5: 0.8,
        6: 0.7,
        7: 0.7,
        8: 0.8,
        9: 1.2,
        10: 1.4,
        11: 1.5,
        12: 1.5,
    },
    Entry.Appliance.FAN: {
        1: 0.2,
        2: 0.2,
        3: 0.5,
        4: 1.2,
        5: 1.8,
        6: 2.2,
        7: 1.6,
        8: 1.0,
        9: 0.6,
        10: 0.3,
        11: 0.2,
        12: 0.2,
    },
    Entry.Appliance.IRON: {
        1: 1.0,
        2: 1.0,
        3: 1.1,
        4: 0.9,
        5: 0.9,
        6: 0.9,
        7: 0.9,
        8: 1.0,
        9: 1.1,
        10: 1.1,
        11: 1.2,
        12: 1.5,
    },
    Entry.Appliance.OTHER: {m: 0.5 for m in range(1, 13)},
}

REPAIRS_PER_DAY = 0.55  # baseline expected repairs per appliance per day
PARTS_PER_DAY = 0.9  # baseline expected parts sales per day
FRIDAY_WORK_CHANCE = 0.12


def make_entry(kind, title, amount, gdate, appliance="", note=""):
    return Entry(
        kind=kind,
        title=title,
        appliance=appliance,
        amount=amount,
        date=gdate,
        note=note,
    )


def day_entries(rng, gdate, jmonth):
    """Generate 0..n entries for one gregorian day."""
    if gdate.weekday() == 4:  # Friday — mostly closed
        if rng.random() > FRIDAY_WORK_CHANCE:
            return
        title, lo, hi = rng.choice(PARTS_TITLES)
        yield make_entry(Entry.Kind.PARTS, title, rng.randrange(lo, hi), gdate)
        return

    weekday_boost = 1.3 if gdate.weekday() == 3 else 1.0  # پنجشنبه بازارِ قطعات

    for appliance, month_weights in SEASON.items():
        weight = month_weights[jmonth]
        chance = REPAIRS_PER_DAY * weight
        count = 2 if rng.random() < chance * 0.18 else 1 if rng.random() < chance else 0
        for _ in range(count):
            title, lo, hi = rng.choice(REPAIR_TITLES[appliance])
            amount = rng.randrange(lo, hi)
            note = rng.choice(NOTES) if rng.random() < 0.12 else ""
            yield make_entry(Entry.Kind.REPAIR, title, amount, gdate, appliance, note)

    chance = PARTS_PER_DAY * weekday_boost
    count = 2 if rng.random() < chance * 0.15 else 1 if rng.random() < chance else 0
    for _ in range(count):
        title, lo, hi = rng.choice(PARTS_TITLES)
        amount = rng.randrange(lo, hi)
        note = rng.choice(NOTES) if rng.random() < 0.10 else ""
        yield make_entry(Entry.Kind.PARTS, title, amount, gdate)


class Command(BaseCommand):
    help = "Fill the ledger with realistic demo scenarios."

    def add_arguments(self, parser):
        parser.add_argument(
            "--months",
            type=int,
            default=6,
            help="How many Jalali months back to seed (default 6)",
        )
        parser.add_argument(
            "--seed", type=int, default=42, help="Random seed for reproducible data"
        )
        parser.add_argument(
            "--clear",
            action="store_true",
            help="Delete existing entries before seeding",
        )

    @transaction.atomic
    def handle(self, *args, **options):
        months = max(1, options["months"])
        rng = random.Random(options["seed"])

        if options["clear"]:
            deleted, _ = Entry.objects.all().delete()
            self.stdout.write(f"Deleted {deleted} existing entries.")

        if Entry.objects.exists():
            self.stderr.write(
                "Ledger is not empty. Re-run with --clear to replace existing data."
            )
            return

        today = timezone.localdate()
        j_today = to_jalali(today)
        entries = []

        for offset in range(months - 1, -1, -1):
            total = j_today.year * 12 + (j_today.month - 1) - offset
            jyear, jmonth = total // 12, total % 12 + 1
            month_start, month_end = jalali_month_range(jyear, jmonth)
            if month_start > today:
                continue
            last_day = min(month_end, today)

            gdate = month_start
            while gdate <= last_day:
                entries.extend(day_entries(rng, gdate, jmonth))
                gdate += timedelta(days=1)

        # One busy "today" so the dashboard feels alive.
        for title, lo, hi, appliance in (
            ("سرویس کامل جاروبرقی", 220_000, 320_000, Entry.Appliance.VACUUM),
            ("تعمیر کلید و پایه اتو", 180_000, 280_000, Entry.Appliance.IRON),
        ):
            entries.append(
                make_entry(
                    Entry.Kind.REPAIR, title, rng.randrange(lo, hi), today, appliance
                )
            )

        Entry.objects.bulk_create(entries)
        repair_count = sum(1 for e in entries if e.kind == Entry.Kind.REPAIR)
        total_amount = sum(e.amount for e in entries)
        self.stdout.write(
            f"Seeded {len(entries)} entries ({repair_count} repairs, "
            f"{len(entries) - repair_count} parts sales) across {months} "
            f"Jalali months. Grand total: {total_amount:,} Toman."
        )
        self.stdout.write(
            f"Today: {j_today.year}/{j_today.month:02d}/{j_today.day:02d} Jalali"
        )
