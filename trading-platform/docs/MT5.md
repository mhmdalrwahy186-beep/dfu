# ربط المنصة مع ميتاتريدر 5 (MT5) — دليل الإعداد

> **حساب تجريبي (Demo) فقط.** الجسر والمنصة كلاهما يرفضان التنفيذ على حساب حقيقي.
> الإشارات ليست نصيحة مالية، ولا يوجد أي ربح مضمون.

## كيف يعمل الربط

```
 جهازك (Windows)                                   خادم المنصة (Aegis)
┌─────────────────────────┐   HTTPS + مفتاح الجسر   ┌──────────────────────────────┐
│ MetaTrader 5 (Demo)     │ ─── أسعار وحساب وصفقات ─►│ الوكلاء العشرون + الإجماع      │
│ aegis_mt5_bridge.py     │ ◄── أوامر موافَق عليها ── │ المخاطر + التنفيذ (تلقائي/يدوي) │
└─────────────────────────┘                          └──────────────────────────────┘
```

1. الجسر يرسل كل 5 ثوانٍ أسعار الذهب ومعلومات الحساب والصفقات المفتوحة، ويرسل الشموع كل دقيقة.
   - الأطر الزمنية: 15 دقيقة، ساعة، 4 ساعات، يومي.
   - الأوقات تُحوَّل من توقيت خادم الوسيط إلى UTC.
2. المنصة تحلل الذهب XAUUSD بأسعار وسيطك نفسه.
3. إذا وافق **كل** الوكلاء المطلوبين:
   - **يدوي:** تظهر الإشارة في صفحة **الإشارات** مع زرّي «تنفيذ» و«تجاهل» وعدّاد تنازلي لانتهاء الصلاحية.
   - **تلقائي:** يُرسل الأمر مباشرة.
4. الجسر ينفذ الأمر في MT5 **مع وقف الخسارة وجني الأرباح**، فتبقى الحماية عند الوسيط حتى لو انقطع الإنترنت.
5. عند إغلاق الصفقة (وقف خسارة أو جني أرباح أو غير ذلك)، تقرأ المنصة النتيجة الفعلية من سجل صفقات MT5.

## المتطلبات

- Windows عليه **MetaTrader 5** مسجّل الدخول إلى **حساب تجريبي**.
- **Python 3.10 أو أحدث** من python.org. اختر «Add Python to PATH» أثناء التثبيت.
- خادم المنصة يعمل، إما على نفس الجهاز أو على خادم بعنوان https.
- **رصيد كافٍ في الحساب التجريبي.** المنصة لا تخاطر بأكثر من 0.5% من رأس المال في الصفقة، ولا تستخدم الرافعة.
  - أصغر لوت للذهب (0.01) يساوي أونصة واحدة، أي نحو 2,600 دولار من حجم الصفقة.
  - بوقف خسارة 25 دولارًا، تكون المخاطرة 25 دولارًا.
  - لذلك يلزم رصيد **10,000 دولار تقريبًا أو أكثر**. يمكنك اختيار هذا الرصيد عند فتح الحساب التجريبي.
  - بحساب أصغر، ترفض المنصة الصفقة وتشرح السبب بدل أن تخاطر أكثر من الحد.
- عملة الحساب يجب أن تكون **الدولار (USD)**، لأن أرباح XAUUSD بالدولار.

## خطوات الإعداد

### 1) على الخادم
في ملف `.env`:
```ini
MARKET_DATA_PROVIDER=mt5
WATCHLIST=XAUUSD
```
ثم أعد تشغيل المنصة.

### 2) إنشاء مفتاح الجسر
1. افتح المنصة، ثم **الإعدادات ← MetaTrader 5**، واضغط **Create bridge token**.
2. انسخ المفتاح فورًا، فهو يظهر **مرة واحدة فقط**.
3. إنشاء مفتاح جديد يلغي القديم تلقائيًا.

### 3) على جهاز Windows
1. انسخ مجلد `mt5-bridge` إلى جهازك.
2. افتح موجه الأوامر داخل المجلد ونفّذ:
   ```
   pip install -r requirements.txt
   ```
3. انسخ `aegis_bridge.ini.example` إلى `aegis_bridge.ini` واملأه:
   ```ini
   [bridge]
   AEGIS_URL = http://localhost          ; أو https://your-domain.com إذا كان الخادم بعيدًا
   AEGIS_BRIDGE_TOKEN = aegis_xxxxxxxx   ; المفتاح من الخطوة 2
   SYMBOLS = XAUUSD                      ; إذا كان اسم الذهب عند وسيطك مختلفًا: XAUUSD=XAUUSDm أو XAUUSD=GOLD
   ```
4. في MT5:
   - سجّل الدخول إلى الحساب **التجريبي**.
   - فعّل زر **Algo Trading** في الشريط العلوي.
   - تأكد من ظهور رمز الذهب في نافذة Market Watch.
5. شغّل الجسر بالضغط مرتين على `start_bridge.bat`. يجب أن ترى:
   ```
   Connected to MT5: ... account mode DEMO, currency USD
   Broker server time offset detected: UTC+2.0h
   History XAUUSD 1h: 5000 bars sent
   ```
6. في المنصة، تأكد أن **الإعدادات ← MT5** تعرض «bridge online» و«DEMO».

### 4) اختيار طريقة التنفيذ
من صفحة **الإشارات** أو **الإعدادات** (للمشرف فقط):
- **مكان التنفيذ:** «ميتاتريدر 5 (حساب تجريبي)».
- **يدوي** (نوصي بالبدء به): لا يُرسل شيء إلى MT5 إلا بعد ضغطك «تنفيذ».
- **تلقائي:** يطلب تأكيدًا عند التفعيل. كل صفقة يوافق عليها الجميع تُرسل فورًا.
- **إشارات فقط (تنبيهات):** لا يُرسل أي أمر إلى MT5 أبدًا. تصلك كل إشارة على تيليجرام لتتداول بنفسك، ثم تنبيه عند وصولها للهدف أو الوقف. التفاصيل في `windows/README_AR.md`.

### 5) قبل أن تظهر أول إشارة
هذه الشروط مقصودة لحماية أموالك:
- **اختبار الاستراتيجية:**
  1. من **الاختبار التاريخي**، اختر الرمز XAUUSD.
  2. اضغط **Run validation pipeline**. تُستخدم شموع MT5 التاريخية التي أرسلها الجسر.
  3. إذا نجحت الاستراتيجية في كل المعايير، اضغط **Approve & activate**.
  4. إذا فشلت، فلن تتداول المنصة بها. هذا هو التصرف الصحيح.
- **التقويم الاقتصادي:** من **الاستخبارات ← التقويم الاقتصادي**، أضف الأحداث المهمة للدولار مثل CPI وNFP وقرارات الفيدرالي. وكيل التقويم يوقف التداول قبلها بـ60 دقيقة وبعدها بـ30 دقيقة.

## ما الذي تغيّر في التحليل مع الذهب

| البند | السلوك |
|---|---|
| عمق السوق | معظم وسطاء MT5 لا يوفرونه. وكيل السيولة يعتمد على السبريد، ويقدّر الانزلاق بنصف السبريد (بحد أدنى 0.02%) ويذكر ذلك صراحة. |
| مؤشر الخوف والطمع | خاص بالعملات الرقمية، فلا يُستخدم مع الذهب. المزاج يأتي من الأخبار إن كانت مفعّلة. |
| بيانات البلوكتشين | لا تنطبق على الذهب (مستبعدة مسبقًا حسب سياسة المعادن). |
| إغلاق السوق | إذا توقفت الأسعار (عطلة نهاية الأسبوع مثلًا) تُعتبر البيانات قديمة، ولا صفقات جديدة. |
| الرسوم | السبريد محسوب. إن كان وسيطك يأخذ عمولة، عدّل «Taker fee» في مركز المخاطر لتطابقها. |

## تيليجرام
إذا ضبطت `TELEGRAM_BOT_TOKEN` و`TELEGRAM_CHAT_ID`، تصلك إشارات الوضع اليدوي بزرّي **تنفيذ** و**تجاهل**، مع أمرين:
`/status` للحالة، و`/stop` للإيقاف الطارئ. التفاصيل في `windows/README_AR.md`.

## الحماية

- **حساب حقيقي ← رفض.** يتحقق الخادم أولًا، ثم الجسر مرة ثانية.
- **قبل الإرسال مباشرة يُتحقق من:**
  - زر الإيقاف الطارئ؛
  - انتهاء صلاحية الموافقة؛
  - عدم تعديل المقترح؛
  - اتصال الجسر؛
  - تفعيل Algo Trading؛
  - حداثة السعر؛
  - تحرك السعر (أكثر من 0.4% أو ربع ATR ← رفض)؛
  - مسافة وقف الخسارة الدنيا لدى الوسيط؛
  - حدود اللوت.
- **لا تكرار:** لكل أمر معرّف فريد. وإذا نفّذ الجسر أمرًا ثم انقطع قبل إبلاغ المنصة، تتعرف المنصة على الصفقة من تعليقها ولا ترسلها مرة ثانية.
- **صفقات بنفس رقم المنصة (Magic) لا تعرفها المنصة ← إيقاف طارئ تلقائي.**
- **الإيقاف الطارئ:**
  - يلغي الأوامر التي لم تُرسل بعد.
  - مع خيار «إغلاق الكل» يرسل أوامر إغلاق للجسر.
  - مع الخيار الافتراضي تبقى الصفقات بحمايتها عند الوسيط.
- **حدود الخسارة** (2% يوميًا و5% تراجعًا) تُحسب على رصيد حساب MT5 نفسه.
- **نوصي باستخدام حساب تجريبي مخصص للمنصة**، لأن صفقاتك اليدوية في نفس الحساب تؤثر على الرصيد وحدود المخاطر.

## حل المشاكل

| المشكلة | الحل |
|---|---|
| `MetaTrader5 package is missing` | `pip install -r requirements.txt` (يعمل على Windows فقط) |
| `MT5 initialize() failed` | افتح MT5 وسجّل الدخول، أو حدد `MT5_PATH` إلى `terminal64.exe` |
| `symbol XAUUSD not available` | استخدم اسم وسيطك: `SYMBOLS = XAUUSD=XAUUSDm` |
| `HTTP 401` | المفتاح خطأ أو أُلغي: أنشئ مفتاحًا جديدًا |
| `AutoTrading is disabled` | فعّل زر Algo Trading في MT5 |
| `below broker minimum lot` | الرصيد صغير على قاعدة 0.5%: استخدم حسابًا تجريبيًا برصيد أكبر |
| `profit currency differs` | استخدم حسابًا بالدولار |
| أوقات الشموع خاطئة | حدد `UTC_OFFSET_HOURS` (مثلًا 2 أو 3) في `aegis_bridge.ini` |

---

# MT5 integration (English summary)

- **Architecture:** `mt5-bridge/aegis_mt5_bridge.py` runs on Windows next to the MetaTrader 5 terminal,
  using the official `MetaTrader5` Python package.
  - It pushes snapshots to `POST /api/mt5/bridge/snapshot`: account, terminal, symbol specs, quotes,
    15m/1h/4h/1d candles (converted to UTC), positions and deals.
  - It uploads history to `/api/mt5/bridge/history` and polls `/api/mt5/bridge/commands`.
  - It authenticates with a dedicated bridge token: admin-created, stored hashed, revocable.
- **Execution:** venue `internal_paper`, `mt5` or `signals`, mode `auto` or `manual` (`PUT /api/execution/settings`, admin only;
  `auto` needs explicit confirmation).
  - `signals` (signals only): nothing is ever executed. Each unanimous TRADE is recorded as a `ShadowTrade(kind="signal")`,
    sent to Telegram without buttons, and its hypothetical TP/SL/expiry outcome is notified when resolved.
    An open signal blocks a second one on the same symbol. Track record: `GET /api/signals/track-record`.
  - In manual mode, approved proposals become `awaiting_manual` signals at `GET /api/signals/pending`.
  - `POST /api/signals/{id}/execute` and `POST /api/signals/{id}/dismiss` act on them before the approval expires.
    Dismissed and expired signals go to the shadow ledger.
- **Safety:**
  - Demo accounts only, checked on the server and again in the bridge.
  - Stop-loss and take-profit are attached to every order.
  - Re-validation before queuing and again in the bridge (price drift).
  - Idempotent client order IDs plus comment-based adoption.
  - Unexpected positions carrying the Aegis magic number trigger the kill switch.
  - Daily-loss and drawdown limits are computed on MT5 equity.
  - The account currency must equal the symbol's profit currency.
- **Analysis adaptations for gold:**
  - Top-of-book only, so the liquidity agent is spread-based and slippage is modeled.
  - Fear & Greed is ignored for non-crypto assets.
  - Sentiment for metals/forex comes from news and is `required_if_configured`.
  - On-chain analysis is not applicable.
- **Sizing:** 0.5% risk, no leverage (total notional ≤ equity), minimum 0.01 lot = 1 oz.
  A demo balance of about USD 10,000 or more is needed for XAUUSD.
- **Verification:** tested end to end with the real bridge script against an in-memory fake of the
  `MetaTrader5` package (`backend/tests/fake_mt5.py`, `tests/test_mt5.py`).
  It has **not** been run against a real MT5 terminal, which needs Windows. The first run on your machine
  is the real-terminal test.
