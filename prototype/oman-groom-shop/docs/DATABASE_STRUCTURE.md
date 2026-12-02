# هيكل قاعدة البيانات (Firestore) — الإصدار 1.1

> النموذج الأولي يحاكي هذه المجموعات داخل المتصفح (`localStorage`، مفتاح `ogs-demo-v3`، الحقل `S.v = 4`).
> الأسماء أدناه هي أسماء مجموعات Firestore المستهدفة. المبالغ كلها **أعداد صحيحة بالبيسة** (1 ر.ع = 1000).
> الأوقات `serverTimestamp()` في النظام الفعلي، و`Asia/Muscat` لتحديد يوم العمل.

## المجموعات الجديدة أو المعدّلة في 1.1

| المجموعة | الغرض | الحقول الأساسية | الوصول |
|---|---|---|---|
| `rentalReservations` | حجز إيجار داخلي (يحمل فاتورة RNT) | `no`, `customerId`, `items[] {rid, code, price, listPrice, condOut, condIn, returned}`, `from` (الاستلام), `to` (الإرجاع), `gross`, `discount`, `charges`, `deposit`, `depositHeld`, `paid`, `status`, `createdBy`, `createdAt`, `deliveredAt`, `deliveredBy`, `returnedAt` | موظفون بـ `rentals.reservations.*` فقط — **لا قراءة ولا كتابة عامة** |
| `rentalReservationEvents` | سجل أحداث كل حجز (إلحاقي) | `id`, `no`, `ev` (CREATED/MODIFIED/READY/DELIVERED/PARTIAL_RETURN/RETURNED/OVERDUE/CANCELLED), `detail`, `uid`, `ts` | قراءة: `rentals.reservations.view` · إنشاء فقط داخل معاملة الحجز |
| `notifications` | محتوى الإشعار **الثابت** | `id` (حتمي: `EVENT:entityId`), `recipientUserId`, `recipientRole` (OWNER/MANAGERS/ALL), `category`, `eventType`, `titleAr`, `titleEn`, `messageAr`, `messageEn`, `entityType`, `entityId`, `invoiceNumber`, `reportId`, `employeeId`, `employeeName`, `createdAt`, `priority`, `idempotencyKey`, `deliveryStatus`, `link`, `data`, `mandatory` | إنشاء داخل معاملة العملية فقط · **لا تعديل ولا حذف** · قراءة حسب المستلم |
| `notificationReadStates` | حالة القراءة منفصلة عن المحتوى | المعرّف `notifId|userId` ← `readAt` | كل مستخدم يكتب حالته فقط؛ إشعارات المالك تتطلب `owner.notifications.read` |
| `notificationOutbox` | طابور للمُرسل المحلي الاختياري (FCM) | `id`, `status`, `createdAt`, `attempts` | يُستخدم فقط عند تفعيل المُرسل المحلي؛ يقرأه سكربت Admin SDK |
| `ownerActivity` | تدفّق نشاط المالك | `id`, `ts`, `evt`, `title`, `employeeName`, `ref`, `link`, `status` | قراءة: `owner.activity.view` · إنشاء مع الإشعار |
| `reportArchive` | سجل كل تقرير رسمي | `id` (RPT-00001), `key`, `title`, `type`, `from`, `to`, `period`, `by`, `byName`, `ts`, `summary`, `rowCount`, `closingId` | قراءة: `reports.archive.view` · إنشاء: `reports.generate` · لا تعديل ولا حذف |
| `reportSnapshots` | بيانات التقرير الثابتة | `head[]`, `rows[][]` (في النموذج داخل نفس السجل؛ في Firestore وثيقة منفصلة أو مقسّمة لتجنب حد 1 MiB) | نفس صلاحيات الأرشيف |
| `auditLogs` | سجل التدقيق (إلحاقي) | أُضيفت أحداث: `RENTAL_EDIT`, `REPORT_GENERATE`, `REPORT_DOWNLOAD`, `REPORT_PRINT` | `audit.view` |
| `idempotencyKeys` | منع تكرار الفواتير والحجوزات والخدمات | المفتاح ← معرّف المستند الناتج | تُكتب داخل نفس المعاملة |
| `payments` | سجل المبالغ المستلمة يدويًا | أُضيف `refNo` (رقم إيصال POS أو مرجع التحويل) | **لا يوجد أي حقل لبيانات البطاقة** |
| `refunds` | كل استرداد | `id`, `ref`, `m`, `v`, `why`, `approval`, `uid`, `ts` | إنشاء عبر موافقة `PAYMENT_REFUND` أو إلغاء معتمد |
| `approvalRequests` | أُضيف النوع `PAYMENT_REFUND`؛ و`RENTAL_CANCEL` يتطلب `rentals.reservations.cancel.*` | — | — |

## حالات حجز الإيجار

```
RESERVED ──(تجهيز)──► READY_FOR_PICKUP ──(تسليم)──► RENTED ──(إرجاع جزئي)──► PARTIALLY_RETURNED ──► RETURNED
    │                       │                         │  └─(تجاوز تاريخ الإرجاع، فحص آلي)─► OVERDUE ──► RETURNED
    └──────(طلب إلغاء + موافقة)──────► CANCELLED
```

- الحجز يتعارض مع أي حجز نشط (`RESERVED`, `READY_FOR_PICKUP`, `RENTED`, `PARTIALLY_RETURNED`, `OVERDUE`) لنفس القطعة إذا تداخلت الفترات. الحجز المتأخر تُمدّ نهايته حتى اليوم.
- حالة القطعة المادية (`rentalItems.status`) مستقلة: `AVAILABLE`, `RESERVED` (حجز يبدأ اليوم), `RENTED`, `MAINTENANCE`, `ARCHIVED`.

## الفهارس المطلوبة (firestore.indexes.json — مستهدف)

| المجموعة | الحقول | الاستعلام |
|---|---|---|
| `notifications` | `recipientRole ASC, createdAt DESC` | مركز إشعارات المالك (آخر 50، onSnapshot) |
| `notifications` | `recipientRole ASC, category ASC, createdAt DESC` | تصفية الفئة |
| `notifications` | `recipientRole ASC, employeeId ASC, createdAt DESC` | تصفية الموظف |
| `notifications` | `recipientUserId ASC, createdAt DESC` | إشعارات الموظف |
| `rentalReservations` | `status ASC, from ASC` | التقويم والحجوزات النشطة |
| `rentalReservations` | `items.rid` (حقل مسطّح `itemIds` array-contains) + `status` | فحص التداخل |
| `reportArchive` | `type ASC, ts DESC` | أرشيف التقارير |
| `ownerActivity` | `ts DESC` | تدفّق النشاط |

## الترحيل من 1.0 إلى 1.1 (بدون حذف أي سجل)

نُفّذ في `Store.migrate3to4()` واختُبر في `tests/run-migration.js` على بيانات حقيقية من نسخة 1.0:

1. إعادة تسمية الصلاحيات في `allow`/`deny` والأدوار المخصصة: `rentals.create → rentals.reservations.create`، وكذلك `rentals.view` و`rentals.cancel.request` و`rentals.cancel.approve`.
2. حالات الإيجار: `DELIVERED → RENTED` و`PARTIAL_RETURN → PARTIALLY_RETURNED`، مع إضافة `createdBy` من `uid`.
3. الإشعارات القديمة تُعاد صياغتها للهيكل الجديد (`recipientRole`, `titleAr`, `createdAt`…) وتُنقل حالة «مقروء» إلى `notificationReadStates`.
4. إنشاء المجموعات الجديدة الفارغة، وحالة التكامل `onlinePayments = NOT_USED_BY_DESIGN` و`fcmLocal = DISABLED`.
5. في Firestore الفعلي يتم الترحيل بسكربت Admin SDK محلي يعمل على دفعات صغيرة (≤ 500 كتابة لكل دفعة)، مع تشغيل تجريبي أولًا.
