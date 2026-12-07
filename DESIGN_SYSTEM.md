# 🎨 نظام التصميم وهندسة الواجهات — MDD AI Gateway (v3.0 Control Plane)

> المرجع القياسي المعتمد لواجهات **MDD AI Gateway v3.0** المبنية بهيكلية **8 شاشات موحّدة** ثنائية اللغة (العربية RTL / الإنجليزية LTR) على نمط **Semi Design Dark**.

---

## 1. لوحة الألوان وسلّم السطوح (Color Palette & Surface Tokens)
المعرّفة في [app/templates/base.html](app/templates/base.html#L13-L30):

* **Canvas (`bg-canvas`):** `#12141A` — الخلفية الأساسية والشريط الجانبي.
* **Surface (`bg-surface`):** `#1A1D24` — بطاقات المحتوى، الجداول، والأدراج الجانبية (`Drawers`).
* **Elevated (`bg-elevated`):** `#222630` — رؤوس الجداول، العناصر التفاعلية، وحالات التحويم (`hover`).
* **Borderline (`border-borderline`):** `#2B2F3B` — حدود البطاقات والفاصلات الدقيقة.
* **Primary Accent (`semiblue`):** `#2563EB` — أزرار الإجراءات الأساسية، الروابط، والتبويبات النشطة.
* **Semantic States:**
  * نجاح / متاح: `emerald-400 / emerald-500`
  * تحذير / تحويل / عزل مؤقت (`429`/`failover`): `amber-300 / amber-400`
  * خطأ حرج / عزل يومي (`5xx`/`OPEN`): `red-400 / red-500`
  * كاش / معلومة: `sky-300 / sky-400`

---

## 2. التايبوغرافي والأرقام (Typography & Tabular Discipline)
* **النص العربي والإنجليزي العام:** `'Readex Pro', 'Inter', sans-serif`
* **المعرفات والأرقام التقنية والـ JSON:** `'JetBrains Mono', monospace`
* **الأرقام المستقرة (`tabular-nums`):** إلزامية في جميع جداول الطلبات والأخطاء وحصص القنوات لمنع اهتزاز الأعمدة عند التحديث الحي.
* **التنسيق الصارم للبيانات:** توحيد عرض التوكنات، الكمون (`ms`/`s`)، والتاريخ والـ CSV عبر [app/static/js/formatters.js](app/static/js/formatters.js).

---

## 3. المعمارية البرمجية للواجهة الأمامية (`app/static/js/`)
تم تفكيك السكربتات إلى 4 وحدات واضحة المسؤوليات:
1. **[i18n.js](app/static/js/i18n.js):** قاموس ثنائي اللغة كامل (`355` مفتاحاً عربياً وإنجليزياً متطابقة 100%) مع دوال صياغة عربية دقيقة للأعداد والحالات في [app.js](app/static/js/app.js).
2. **[formatters.js](app/static/js/formatters.js):** دوال `MDD_FMT` لتنسيق الأرقام والكمون والنسب المئوية وتوليد `curl` وتصدير CSV.
3. **[api.js](app/static/js/api.js):** عميل HTTP موحد (`MDD_API`) مع مفاتيح `abortKey` مستقلة لكل نقطة نهاية لمنع تضارب الإلغاء بين التبويبات والمكونات.
4. **[app.js](app/static/js/app.js):** مركز الحالة والتنقل (`controlPlane`) عبر 8 شاشات بدون إعادة تحميل الصفحة (`History API`):
   * `/` (`overview.html`)
   * `/activity` (`activity.html`: الطلبات + الأخطاء + قرارات التوجيه)
   * `/providers` (`providers.html`: القنوات + مصفوفة الحصص + درج فحص القناة)
   * `/models` (`models.html`: كتالوج النماذج + درج المواصفات والسجلات والتصدير)
   * `/routing` (`routing.html`: قواطع الدائرة، Thompson Sampling، وحالة القنوات المتكيفة)
   * `/analytics` (`analytics.html`: التحليلات والتوفير وتصفية التاريخ)
   * `/playground` (`playground.html`: تجربة الطلبات مع تتبع فوري بـ `X-Request-ID`)
   * `/settings` (`settings.html`: مفاتيح الوصول وإعدادات المحرك والاحتفاظ بالسجلات)
   * مكونات عالمية في [base.html](app/templates/base.html): درج تتبع الطلب (`Trace Drawer`)، نافذة التأكيد الموحدة (`Confirm Modal`)، والإشعارات (`Toast`).

---

## 4. التكافؤ اللغوي RTL/LTR وسياسة المصدر الوحيد للحقيقة
* استخدام الخصائص المنطقية (`text-start`، `text-end`، `ms-*`، `me-*`، `ltr:`، `rtl:`) عبر جميع القوالب لضمان سلامة العرض في الاتجاهين.
* **Zero-Hardcoded Policy:** جميع القوائم، القنوات، النماذج، المناطق الزمنية للتصفير (`providers_meta`)، وحدود النوافذ الزمنية تُجلب ديناميكياً من API الخادم.

> **ملاحظة مستقبلية:** يوثّق ملف [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) خطة التطور اللاحقة لفصل طبقة الواجهة إلى `React + TypeScript + Vite` مع الإبقاء على نفس عقود الـ API الحالية.
