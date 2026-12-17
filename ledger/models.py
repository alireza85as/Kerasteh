from django.conf import settings
from django.core.validators import MinValueValidator
from django.db import models
from django.utils import timezone
from django.core.validators import RegexValidator

from ledger.jalali import fa_digits, jformat, to_jalali


class Entry(models.Model):
    """A single business record: a completed repair or a spare-parts sale."""

    class Kind(models.TextChoices):
        REPAIR = "repair", "تعمیرات"
        PARTS = "supplies", "فروش لوازم"

    class Appliance(models.TextChoices):
        VACUUM = "vacuum", "جاروبرقی"
        FAN = "fan", "پنکه"
        BLENDER = "blender", "مخلوط کن"
        MICROWAVE = "microwave", "مایکروفر"
        HAIR_DRYER = "hair_dryer", "سشوار"
        IRON = "iron", "اتو"
        STEAM_IRON = "steam_iron", "اتو بخار"
        JUICER = "juicer", "آبمیوه گیری"
        RICE_COOKER = "rice_cooker", "پلوپز"
        MEAT_GRINDER = "meat_grinder", "چرخ گوشت"
        TEA_MAKER = "tea_maker", "چایی ساز"
        MIXER = "mixer", "همزن"
        TOASTER = "toaster", "توستر"
        OTHER = "other", "سایر"


    kind = models.CharField(
        "نوع",
        max_length=12,
        choices=Kind.choices,
        default=Kind.REPAIR,
    )
    owner = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="entries",
        verbose_name="مالک",
    )
    title = models.CharField("عنوان", max_length=120)
    appliance = models.CharField(
        "دستگاه",
        max_length=20,
        choices=Appliance.choices,
        blank=True,
        default="",
    )
    customer_name = models.CharField(
        "نام مشتری",
        max_length=80,
        blank=True,
        default="",
    )

    phone_validator = RegexValidator(
        regex=r"^09\d{9}$",
        message="شماره موبایل باید دقیقاً ۱۱ رقم و با ۰۹ شروع شود.",
    )

    customer_phone = models.CharField(
        "شماره موبایل",
        max_length=11,
        blank=True,
        default="",
        validators=[phone_validator],
    )
    amount = models.BigIntegerField(
        "مبلغ (تومان)",
        validators=[MinValueValidator(1)],
    )
    date = models.DateField("تاریخ", default=timezone.localdate)
    note = models.TextField("یادداشت", blank=True)
    created_at = models.DateTimeField("ایجاد", auto_now_add=True)
    updated_at = models.DateTimeField("ویرایش", auto_now=True)

    class Meta:
        ordering = ("-date", "-created_at")
        verbose_name = "تراکنش"
        verbose_name_plural = "تراکنش‌ها"

    def __str__(self):
        return f"{self.title} — {self.amount:,}"

    @property
    def kind_label(self):
        return self.get_kind_display()

    @property
    def jdate_label(self):
        """Short Jalali date for compact lists, e.g. «۲۷ آذر»."""
        return jformat(to_jalali(self.date), "{day} {month}")

    @property
    def customer_label(self):
        """«نام · ۰۹۱۲۳۴۵۶۷۸۹» for compact lists; empty when unset."""
        parts = []
        if self.customer_name:
            parts.append(self.customer_name)
        if self.customer_phone:
            parts.append(fa_digits(self.customer_phone))
        return " · ".join(parts)
