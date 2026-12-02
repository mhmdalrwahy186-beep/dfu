# حالة التنفيذ

آخر تحديث: الإصدار 1.1 (نموذج أولي تفاعلي). القيم: `TESTED` (مُختبر في النموذج) · `IMPLEMENTED` · `BLOCKED_EXTERNAL_CONFIGURATION` · `REQUIRES_TRUSTED_LOCAL_TOOL` · `NOT_STARTED`.

> «مختبر» هنا يعني مختبرًا داخل النموذج الأولي في المتصفح. **لا شيء جاهز للإنتاج**: النظام الفعلي على Firebase لم يبدأ بعد.

| الميزة | الحالة | التوفر على Spark |
|---|---|---|
| حجوزات الإيجار الداخلية + الحالات السبع + منع التداخل | TESTED | FULLY_SUPPORTED_ON_SPARK |
| تقويم الإيجار الداخلي + فحص التوفر | IMPLEMENTED | FULLY_SUPPORTED_ON_SPARK |
| تعديل الحجز + سجل الأحداث | TESTED | FULLY_SUPPORTED_ON_SPARK |
| كشف المتأخرات الآلي | TESTED | SUPPORTED_WITH_FREE_ALTERNATIVE (يُشغَّل عند فتح التطبيق، فلا توجد مهام مجدولة بدون Cloud Functions) |
| إزالة الدفع الإلكتروني | TESTED | FULLY_SUPPORTED_ON_SPARK |
| تسجيل المدفوعات يدويًا + رقم المرجع | TESTED | FULLY_SUPPORTED_ON_SPARK |
| الاسترداد بموافقة | TESTED | FULLY_SUPPORTED_ON_SPARK |
| إشعارات المالك الإلزامية (30 حدثًا) | TESTED | FULLY_SUPPORTED_ON_SPARK |
| منع تجاوز الإشعار (معاملة + فحص قواعد) | TESTED في النموذج · NOT_STARTED في Firestore Rules | FULLY_SUPPORTED_ON_SPARK (`getAfter`) ضمن حد 10/20 قراءة |
| مركز إشعارات المالك + الفلاتر + حالات القراءة | TESTED | FULLY_SUPPORTED_ON_SPARK |
| أرشيف الفواتير | IMPLEMENTED | FULLY_SUPPORTED_ON_SPARK |
| أرشيف التقارير (لقطات ثابتة) | TESTED | FULLY_SUPPORTED_ON_SPARK |
| تقرير الإقفال المؤرشف تلقائيًا | TESTED | FULLY_SUPPORTED_ON_SPARK |
| نشاط المالك + المتابعة عن بُعد | IMPLEMENTED | FULLY_SUPPORTED_ON_SPARK |
| صوت الإشعار أثناء فتح التطبيق | IMPLEMENTED | FULLY_SUPPORTED_ON_SPARK |
| إشعارات والمتصفح مغلق | BLOCKED_EXTERNAL_CONFIGURATION | REQUIRES_LOCAL_TRUSTED_ADMIN_TOOL (مُرسل FCM محلي) |
| ترحيل بيانات 1.0 إلى 1.1 | TESTED | REQUIRES_LOCAL_TRUSTED_ADMIN_TOOL في الإنتاج |
| قواعد Firestore + Emulator | NOT_STARTED | — |
| مشروع React/TypeScript/Vite | NOT_STARTED | — |

## العوائق المتبقية

1. لا يوجد مشروع Firebase. لذلك لا توجد `firestore.rules` حقيقية ولا اختبارات Emulator. التصميم موجود في `docs/SECURITY.md`.
2. المُرسل المحلي للإشعارات يحتاج قرار المالك وجهازًا يبقى يعمل.
3. حد قراءات القواعد (10 أو 20) يفرض سقفًا لعدد الأصناف في الفاتورة الواحدة عند التنفيذ الفعلي.
4. قيم الأعمال غير المحددة: سعر المصر، والضريبة، والعمولات.
