# کراسته

سیستم حسابداری ساده، سریع و فارسی برای فروشگاه تعمیرات لوازم خانگی (جاروبرقی، اتو، پنکه و…) و فروش قطعات.

- رابط کاربری کاملاً راست‌به‌چپ (RTL) با فونت وزیرمتن
- تاریخ شمسی (جلالی) در تمام صفحات
- اعداد فارسی و قالب‌بندی مبلغ به تومان
- موبایل‌فرست: ثبت تراکنش با چند لمس (تب نوع، چسبانک امروز/دیروز، پیش‌نمایش زنده‌ی مبلغ، پیشنهاد عنوان‌های تکراری)
- مبلغ با ارقام فارسی/لاتین و جداکننده‌ها پذیرفته می‌شود («۲۵۰٬۰۰۰» یا «250,000»)
- لیست تراکنش‌ها گروه‌بندی‌شده بر اساس روز شمسی + ناوبری ماه + جستجو و فیلتر نوع
- ذخیره‌ی اختیاری نام و شماره موبایل مشتری برای تعمیرات + جستجو بر اساس نام یا شماره
- گزارش ماهانه: نمودار روزانه (SVG بدون کتابخانه)، تفکیک تعمیر/قطعه، بیشترین دستگاه‌های تعمیری، پرتکرارترین کارها و مقایسه با ماه قبل
- چند کاربره با جداسازی کامل داده‌ها — هر کاربر فقط تراکنش‌های خودش را می‌بیند و ویرایش می‌کند
- بک‌اند: Django 5.2 (LTS) + Python
- استقرار: Vercel (سرویس‌لس، سازگار با معماری Vercel Functions)

## اجرای محلی

```powershell
python -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.venv\Scripts\python.exe manage.py migrate

# ساخت کاربر (فروشگاه‌دار)
$env:DJANGO_SUPERUSER_USERNAME = "shop"
$env:DJANGO_SUPERUSER_PASSWORD = "رمز-دلخواه"
$env:DJANGO_SUPERUSER_EMAIL = ""
.venv\Scripts\python.exe manage.py createsuperuser --noinput

# اجرا
.venv\Scripts\python.exe manage.py runserver
```

سپس در مرورگر: `http://127.0.0.1:8000`

- ورود: `http://127.0.0.1:8000/accounts/login/`
- پنل مدیریت: `http://127.0.0.1:8000/admin/`

> فایل `.env.example` را به `.env` کپی کنید و در صورت نیاز تنظیم کنید (به‌صورت محلی اجباری نیست).

## تست و لینت

```powershell
.venv\Scripts\python.exe manage.py test
.venv\Scripts\python.exe -m ruff check .
```

## استقرار روی Vercel

Vercel به‌صورت خودکار `manage.py` و `WSGI_APPLICATION` را شناسایی می‌کند و `collectstatic` را در زمان build اجرا می‌کند. کافی است متغیرهای محیطی زیر را در پروژه‌ی Vercel تعریف کنید:

| متغیر | توضیح |
|---|---|
| `SECRET_KEY` | کلید امن تصادفی (الزامی در production) |
| `DEBUG` | `0` |
| `CSRF_TRUSTED_ORIGINS` | `https://<your-app>.vercel.app` |
| `DATABASE_URL` | رشته‌ی اتصال دیتابیس واقعی (فعلاً اختیاری) |

### ⚠️ نکته‌ی مهم درباره‌ی SQLite

دیسک در محیط سرویس‌لس Vercel **موقتی** است؛ دیتای SQLite بین استقرارها (redeploy) و ری‌استارت تابع از بین می‌رود. تا وقتی که فقط توسعه‌ی محلی و پیش‌نمایش مهم است اشکالی ندارد، اما **قبل از ثبت داده‌های واقعی** باید یک دیتابیس مدیریتی (مثلاً Vercel Postgres / Neon) بسازید و `DATABASE_URL` را تنظیم کنید — هیچ تغییری در کد لازم نیست؛ فقط متغیر محیطی + اجرای migrate روی دیتابیس جدید.

### اجرای migrate روی دیتابیس production

```powershell
npx vercel@latest login
npx vercel@latest link
npx vercel@latest env pull .env.local   # پس از تعریف DATABASE_URL در داشبورد
.venv\Scripts\python.exe manage.py migrate
```

## نقشه‌ی راه

1. ✅ فاز ۱ — زیرساخت، قالب RTL، ورود، پوسته‌ی داشبورد
2. ✅ فاز ۲ — مدل تراکنش (تعمیر / فروش قطعات)، فرم ثبت سریع، لیست گروه‌بندی‌شده‌ی شمسی
3. ✅ فاز ۳ — داشبورد آماری، نمودار روزانه و گزارش ماهانه
4. ✅ فاز ۴ — صیقل نهایی (پیشنهاد عنوان، امنیت production، پوشش کامل تست)
5. ⬜ استقرار روی Vercel — آماده از نظر فنی؛ طبق تصمیم فعلی هنوز منتشر نشده است

## وضعیت توسعه

- ۴۲ تست (pytest نه — رانر داخلی Django) و لینت ruff بدون خطا
- بررسی `check --deploy` در حالت `DEBUG=0` انجام شده؛ فقط هشدارهای عمدی باقی است
  (ریدایرکت HTTPS در لبه‌ی Vercel انجام می‌شود؛ کلید امن واقعی هنگام استقرار تعریف می‌شود)
- `collectstatic` با `CompressedManifestStaticFilesStorage` در حالت production تست شده
