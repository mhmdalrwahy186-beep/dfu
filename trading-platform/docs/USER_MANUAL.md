# User manual

> Paper trading uses **virtual funds**. Simulated profits are not real earnings, and no
> result is guaranteed. Read the data-mode badge on every screen: `LIVE`, `DELAYED`,
> `HISTORICAL`, `SIMULATED`, `UNAVAILABLE`.

## Header (every page)

- **PAPER / LIVE** — trading mode (always PAPER in this build).
- **Data badge** — provenance of the market data being shown.
- **WS** — live event stream connected.
- **Emergency Stop** — halts trading immediately (any role). While active, the button pulses
  red and a banner shows the reason. Only an admin can resume, by typing `RESUME TRADING`
  (and an MFA code if enabled).
- **العربية / EN** — switches language and right-to-left layout.

## Dashboard

Balances (virtual), equity, daily/weekly/monthly P&L, total return, open/closed positions,
max/current drawdown, exposure, agents online, integrations healthy/configured, system
health (trading mode, data mode, market status, last data update, last scan), equity curve,
watchlist, recent consensus decisions (click for the full report), open positions,
notifications.

## Markets

Interactive candlesticks for any watchlist symbol and timeframe (1m–1w) with volume,
EMA 20/50/200, Bollinger Bands, support/resistance, entry/stop/target lines and entry/exit
markers for paper trades. Side panels: indicator values on the last closed bar (RSI, MACD,
ADX, ATR, Stoch RSI, VWAP, EMAs, ROC, volume ratio, structure, divergence, candlestick/chart
patterns, Fibonacci) and the live order book.

## Agent Control

Cards for all 20 agents: status (Analyzing, Approved, Rejected, Waiting, Offline, Error, Not
applicable — each with an icon and label), current task, latest decision and confidence,
average latency, voting policy, approval statistics, missing integrations, recent errors.
Click a card for recent decisions with evidence and — for admins — configuration
(enable/disable, parameters, optional LLM enrichment). Disabling a required agent blocks all
trades; it is never silently skipped.

## Consensus

Animated pipeline: Market Scanner → Independent Analysis → Fact Verification → Risk Review →
Critical Review → Consensus Engine → Execution. Votes appear in real time. The tally shows
*Required / Approved / Rejected / Abstain-Error* and the final decision (any non-approval ⇒
**NO TRADE**). Use the selector to replay earlier proposals and **Inspect evidence & reasons**
for the full trade decision report. Traders can trigger **Scan now**.

## Intelligence

Source status cards (news, X, calendar, on-chain, Fear & Greed) with honest DISCONNECTED states;
tabs for financial news, X posts, economic calendar (in your timezone; traders can add or remove
official events), whale activity and suspicious activity. Each item shows verification status
(CONFIRMED / UNVERIFIED / MISLEADING / FALSE / OUTDATED), credibility, sentiment, impact,
related assets, original link, publication and retrieval time, and flags for prompt-injection
patterns, coordination and duplicates.

## Trade History

Closed paper trades (filters: symbol, strategy, period) with entry/exit, size, stop/target,
timestamps, P&L, fees, exit reason, approvals and data mode; click a row for the agent
decisions and reasons for entry. **Export CSV** (formula-injection safe). Also open positions
and all orders (client IDs, fills, rejections).

## Shadow Trading

Clearly labelled **HYPOTHETICAL**: rejected opportunities simulated with realistic costs using
only data after the decision. Shows missed wins, losses avoided, comparison with approved
paper trades, and per-agent effectiveness (rejection precision).

## Risk Center

Usage vs. limits (daily loss, drawdown, open risk at stops, exposure, positions), editable
limits within safe bounds (admins), emergency controls, correlations between open positions,
and the risk event log.

## Backtesting

Choose strategy, symbol, timeframe, period, capital, fees, spread, slippage, latency, risk and
whether deterministic agent filters apply. Results: return, annualized return, win rate, max
drawdown, profit factor, Sharpe/Sortino, average win/loss, expectancy, costs, equity and
drawdown curves, out-of-sample, walk-forward, Monte Carlo, cost sensitivity, baselines
(buy-and-hold, unfiltered EMA cross, strategy without agents), trade list, CSV export and the
list of limitations. **Run validation pipeline** records a strategy version; if all criteria
pass, an admin must **Approve & activate** it before it can trade.

## Learning

Paper performance statistics, agent decision distribution, confidence calibration and
recommendations. Each recommendation shows five gates; only after backtest, out-of-sample,
walk-forward and paper gates pass can an admin record human approval. Nothing is applied
automatically.

## Settings

Language, timezone, MFA; platform configuration (secrets shown only as set/not set); watchlist
(admin); voting policy; notification channels, categories and quiet hours; encrypted broker
credentials (admin; withdrawal permissions are refused); live-trading preflight; users and
roles (admin).

---

# دليل المستخدم (ملخص بالعربية)

> التداول الورقي يستخدم **أموالًا افتراضية**؛ الأرباح المحاكاة ليست أرباحًا حقيقية ولا توجد أي
> نتيجة مضمونة. انتبه دائمًا لشارة نوع البيانات: حية، متأخرة، تاريخية، محاكاة، غير متاحة.

- **زر الإيقاف الطارئ**: متاح لكل المستخدمين ويوقف فتح أي صفقات جديدة فورًا ويلغي أوامر الدخول
  المعلقة مع الإبقاء على أوامر الحماية. الاستئناف للمشرف فقط بكتابة `RESUME TRADING`.
- **لوحة التحكم**: الأرصدة والقيمة والأرباح والخسائر اليومية والأسبوعية والشهرية، والتراجع،
  والتعرض للمخاطر، وحالة الوكلاء والاتصال وصحة النظام.
- **الأسواق**: شموع يابانية تفاعلية بعدة أطر زمنية مع المتوسطات وبولينجر والدعم والمقاومة
  وعلامات الدخول والخروج.
- **مركز الوكلاء**: بطاقات الوكلاء العشرين بحالتهم وقراراتهم وثقتهم وزمن استجابتهم.
- **الإجماع**: عرض حي لمسار القرار؛ يجب أن يوافق **كل** وكيل مطلوب على نفس نسخة المقترح، وأي
  رفض أو امتناع أو خطأ أو انتهاء مهلة يعني **لا تداول**.
- **الاستخبارات**: الأخبار ومنشورات X والتقويم الاقتصادي ونشاط الحيتان والنشاط المشبوه مع حالة
  التحقق والمصداقية والرابط الأصلي. لا تُنفّذ صفقة أبدًا بناءً على منشور غير موثّق.
- **سجل الصفقات** مع التصدير إلى CSV، و**التداول الظلي** (افتراضي بالكامل)، و**مركز المخاطر**،
  و**الاختبار التاريخي**، و**التعلّم** (توصيات فقط تتطلب موافقة بشرية)، و**الإعدادات**.
