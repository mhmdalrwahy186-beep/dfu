# الأمان — الإصدار 1.1

## الوضع الحالي بصراحة

- هذا المستودع يحتوي **نموذجًا أوليًا يعمل في المتصفح** فقط. لا يوجد بعد مشروع Firebase ولا ملف `firestore.rules` ولا Emulator.
- القواعد أدناه **مُنفّذة ومختبرة داخل النموذج** (طبقة `domain.js` + `Rules.verify` في `D.tx`). أما في Firestore فهي **تصميم مستهدف لم يُختبر بعد في Emulator**. لا تُنشر أي قواعد قبل اجتياز `@firebase/rules-unit-testing`.
- لا يوجد أي مفتاح سري أو بيانات اعتماد في الكود.

## ما تغيّر في 1.1

### 1. الإيجار داخلي فقط
- لا يوجد أي مسار عام (`public`) يخص الإيجار. الزائر غير المسجل الذي يفتح `#/rentals/new` يُعاد إلى شاشة الدخول (مختبر).
- كل عمليات الحجز تتطلب جلسة موظف وصلاحية: `rentals.reservations.create/view/edit/cancel.request/cancel.approve`، `rentals.calendar.view`، `rentals.deliver`، `rentals.return`، `rentals.price.override`.
- القاعدة المستهدفة: `match /rentalReservations/{id} { allow read: if hasPerm('rentals.reservations.view'); allow create: if hasPerm('rentals.reservations.create') && validReservation() && ownerNoticeCreated('RENTAL_RESERVATION_CREATED', id); allow delete: if false; }`

### 2. لا دفع إلكتروني
- لا بوابات دفع ولا روابط دفع ولا صفحات checkout. لا تُخزَّن أرقام بطاقات أو CVV أو تواريخ انتهاء أو بيانات بنكية (اختبار يفحص المخزن كاملًا).
- تسجيل أي مبلغ يتطلب `payments.record`. الاسترداد يتطلب `payments.refund.request` ثم موافقة شخص آخر يملك `payments.refund.approve`، ولا يتجاوز المبلغ المستلم القابل للرد.

### 3. إشعارات المالك الإلزامية — كيف لا يمكن تجاوزها
- كل عملية تُنشئ إشعارها **داخل نفس المعاملة الذرّية** (`D.tx`): إن فشل أي جزء تُستعاد الحالة كاملة.
- معرّف الإشعار حتمي `EVENT:entityId` (مثل `SALE_INVOICE:SAL-000128`)، فلا يتكرر حتى لو أُعيدت المحاولة.
- عند الإيداع يفحص `Rules.verify` (محاكاة `getAfter()`):
  - كل سجل جديد في `sales`, `rentals`, `services`, `expenses`, `refunds`, `debtCollections`, `giftCards`, `loyaltyRedemptions`, `businessDays`, `dailyClosings`, `reportArchive` يجب أن يُرافقه إشعار المالك المطابق، وإلا تُرفض المعاملة كاملة.
  - لا يمكن حذف أي إشعار إلزامي ولا تعديل محتواه.
- حالة «مقروء» في `notificationReadStates` منفصلة، فلا تمس الإشعار أو العملية.
- القاعدة المستهدفة (تصميم):

```js
// إنشاء الفاتورة مسموح فقط إذا وُجد إشعار المالك بنفس المعرّف الحتمي بعد المعاملة
match /salesInvoices/{no} {
  allow create: if hasPerm('sales.create') && validSale()
    && getAfter(/databases/$(database)/documents/notifications/$('SALE_INVOICE:' + no)).data.recipientRole == 'OWNER'
    && getAfter(/databases/$(database)/documents/notifications/$('SALE_INVOICE:' + no)).data.entityId == no;
  allow update, delete: if false; // الإلغاء عبر approvalRequests فقط
}
match /notifications/{id} {
  allow read: if isOwner() || (resource.data.recipientRole == 'OWNER' && hasPerm('owner.notifications.view'))
              || resource.data.recipientUserId == request.auth.uid
              || (resource.data.recipientRole == 'MANAGERS' && hasPerm('register.variance.approve'));
  allow create: if id == request.resource.data.eventType + ':' + request.resource.data.entityId
              && request.resource.data.createdAt == request.time
              && request.resource.data.employeeId == request.auth.uid;   // يُنشأ ضمن معاملة العملية
  allow update, delete: if false;
}
match /notificationReadStates/{key} {
  allow write: if key.matches('.*\\|' + request.auth.uid + '$') && canReadNotification(key.split('\\|')[0]);
}
```

- **حد معروف:** قواعد Firestore تسمح بـ 10 قراءات `get/getAfter/exists` لكل طلب (20 في الكتابات المجمعة). العمليات الكبيرة (فاتورة بأصناف كثيرة جدًا) يجب تقسيمها أو تحديد سقف للأصناف، وإلا تُنفّذ عبر أداة محلية موثوقة. لن تُضعف القواعد لتجاوز هذا الحد.

### 4. خصوصية بيانات المالك
- صلاحيات جديدة حساسة: `owner.notifications.view/read`, `owner.activity.view`, `owner.monitoring.view`, `reports.archive.view`. لا يحملها افتراضيًا إلا المالك (والمحاسب يرى أرشيف التقارير فقط).
- قالب المدير لا يتضمن صلاحيات `owner.*`. والمدير لا يستطيع منحها لأنه لا يملكها (منع التصعيد، مختبر).
- لا يستطيع أي موظف تعديل صلاحياته بنفسه، ولا تعديل المستلمين، ولا تعطيل الإشعارات الإلزامية (لا توجد واجهة ولا مسار بيانات لذلك).

### 5. الأرشيف والتقارير
- التقرير الرسمي لقطة ثابتة (`reportArchive` + `reportSnapshots`) لا تُعدّل ولا تُحذف. تغيير الأسعار لاحقًا لا يغيّر القيم التاريخية (مختبر).
- فتح التقرير أو تنزيله من الأرشيف يُسجَّل في التدقيق، ولا يُنشئ إشعارًا جديدًا.

## نتائج الاختبار

- `node tests/run-scenarios.js`: نجح **93 / 93**، تشمل كل اختبارات القسم 15 من مواصفات 1.1، إضافة إلى اختبارات 1.0.
- `node tests/run-migration.js`: نجح **7 / 7** (ترحيل بيانات 1.0 الفعلية).
- **لم يُنفّذ:** اختبارات Firebase Emulator واختبارات `@firebase/rules-unit-testing`، لعدم وجود مشروع Firebase أو ملف قواعد بعد.
