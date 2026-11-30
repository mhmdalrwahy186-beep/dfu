"use client";
import { createContext, useCallback, useContext, useEffect, useMemo, useState } from "react";

const en = {
  appName: "VX Trading", tagline: "AI multi-agent trading terminal",
  nav_dashboard: "Dashboard", nav_markets: "Markets", nav_agents: "Agent Control", nav_consensus: "Consensus",
  nav_intel: "Intelligence", nav_trades: "Trade History", nav_shadow: "Shadow Trading", nav_risk: "Risk Center",
  nav_backtest: "Backtesting", nav_learning: "Learning", nav_settings: "Settings",
  killSwitch: "Emergency Stop", stopShort: "STOP", killActive: "TRADING HALTED", resume: "Resume trading",
  paper: "PAPER", live: "LIVE", simulatedFunds: "Virtual funds — not real money",
  login: "Sign in", email: "Email", password: "Password", mfa: "Authenticator code", logout: "Sign out",
  totalBalance: "Account balance", available: "Available", equity: "Portfolio equity", dailyPnl: "Daily P&L",
  weeklyPnl: "Weekly realized", monthlyPnl: "Monthly realized", totalReturn: "Total return", openPositions: "Open positions",
  closedPositions: "Closed positions", maxDrawdown: "Max drawdown", exposure: "Risk exposure", marketStatus: "Market status",
  agentStatus: "Agent status", connectivity: "API connectivity", systemHealth: "System health", tradingMode: "Trading mode",
  lastUpdate: "Last data update", watchlist: "Watchlist", recentDecisions: "Recent consensus decisions",
  noData: "No data yet", unavailable: "Unavailable", loading: "Loading…", error: "Error",
  approved: "Approved", rejected: "Rejected", analyzing: "Analyzing", waiting: "Waiting", offline: "Offline",
  notApplicable: "Not applicable", errorState: "Error", trade: "TRADE", noTrade: "NO TRADE",
  required: "Required", approvedCount: "Approved", rejectedCount: "Rejected", other: "Abstain/Error",
  finalDecision: "Final decision", evidence: "Evidence", reasons: "Rejection reasons", risks: "Risks",
  scanNow: "Scan now", refresh: "Refresh", exportCsv: "Export CSV", run: "Run", save: "Save", cancel: "Cancel", confirm: "Confirm",
  hypothetical: "HYPOTHETICAL", direction: "Direction", entry: "Entry", stop: "Stop-loss", target: "Take-profit",
  size: "Size", pnl: "P&L", fees: "Fees", status: "Status", strategy: "Strategy", symbol: "Symbol", time: "Time",
  confidence: "Confidence", latency: "Latency", dataSources: "Data sources", stats: "Approval stats", recentErrors: "Recent errors",
  currentTask: "Current task", latestDecision: "Latest decision", configured: "Configured", notConfigured: "Not configured",
  dataMode: "Data mode", bestDecision: "Sometimes the best trade is no trade.",
  pipeline_scanner: "Market Scanner", pipeline_analysis: "Independent Analysis", pipeline_fact: "Fact Verification",
  pipeline_risk: "Risk Review", pipeline_critical: "Critical Review", pipeline_consensus: "Consensus Engine", pipeline_exec: "Execution",
  verified: "Verified", unverified: "Unverified", credibility: "Credibility", sentiment: "Sentiment", impact: "Impact",
  calendar: "Economic calendar", whales: "Whale activity", alerts: "Suspicious activity", news: "Financial news", xfeed: "X / Twitter",
  riskSettings: "Risk limits", emergency: "Emergency controls", correlations: "Asset correlations", riskEvents: "Risk events",
  language: "Language", timezone: "Timezone",
  nav_signals: "Signals", executionMode: "Execution mode", auto: "Automatic", manual: "Manual",
  autoDesc: "Approved trades are sent to the venue immediately (after re-validation).",
  manualDesc: "Approved trades wait for you: press Execute or Dismiss before they expire.",
  pendingSignals: "Signals awaiting your decision", execute: "Execute", dismiss: "Dismiss", expiresIn: "Expires in",
  venue: "Execution venue", venuePaper: "Internal paper broker", venueMt5: "MetaTrader 5 (demo)",
  venueSignals: "Signals only (notifications)", signalsBadge: "🔔 SIGNALS", signalsOnly: "Signals only",
  signalsOnlyDesc: "Every unanimously approved trade is sent to your phone (Telegram + app alerts) with entry, stop-loss and take-profit. VX places no orders: you decide and trade yourself. You are also notified when a signal reaches its target or stop.",
  trackRecord: "Signal track record", trackRecordSub: "Hypothetical: assumes entry at the signal price. Your own fills may differ. Past results do not guarantee future results.",
  hitRate: "Hit rate", totalR: "Total R", avgR: "Average R", wins: "Wins", losses: "Losses", openSignals: "Open",
  noSignalsYet: "No signal has been sent yet. Signals appear only when every required agent approves and a validated strategy is active.",
  sentAt: "Sent", result: "Result",
  profitFactor: "Profit factor", simBalance: "Simulated balance", riskEach: "risk",
  netR: "Net R", afterCosts: "after estimated costs", byAsset: "By asset", byStrategy: "By strategy", byMonth: "By month",
  costNote: "Simulated results (not executed trades) after estimated costs",
  bridge: "MT5 bridge", online: "Online", lots: "Lots", signalHistory: "Signal history", outcome: "Outcome",
  confirmAuto: "Enable automatic execution? Every unanimously approved trade will be sent without asking you.",
  noPending: "No signal is waiting. A signal appears here only when every required agent approves.",
  signalsSubtitle: "Signals become trades only after every required agent approves. Not financial advice; no profit is guaranteed.",
  recheckNote: "The price is checked again when you press Execute; if it moved too much, the order is not sent.",
  historySubtitle: "Every strategy signal the scanner found, and what happened to it.",
  account: "Account", server: "Server", lastUpdated: "Last update", maxRisk: "Max risk", sentToMt5: "Sent to MT5",
  demoOnlyRefused: "Orders are refused: only DEMO accounts are allowed.", waitingBridge: "Waiting for the bridge on your MT5 computer (see Settings → MT5).",
  heroTitle: "Trade with a team of 20 AI agents", heroSub: "Every trade needs unanimous approval. Strict risk control. Gold on MetaTrader 5.",
  heroStat1: "AI agents", heroStat2: "unanimous", heroStat3: "max risk / trade",
} as const;

export type Key = keyof typeof en;

const ar: Partial<Record<Key, string>> = {
  appName: "VX Trading", tagline: "منصة تداول بإجماع الوكلاء الأذكياء",
  nav_dashboard: "لوحة التحكم", nav_markets: "الأسواق", nav_agents: "مركز الوكلاء", nav_consensus: "الإجماع",
  nav_intel: "الاستخبارات", nav_trades: "سجل الصفقات", nav_shadow: "التداول الظلي", nav_risk: "مركز المخاطر",
  nav_backtest: "الاختبار التاريخي", nav_learning: "التعلّم", nav_settings: "الإعدادات",
  killSwitch: "إيقاف طارئ", stopShort: "إيقاف", killActive: "التداول متوقف", resume: "استئناف التداول",
  paper: "ورقي", live: "حقيقي", simulatedFunds: "أموال افتراضية — ليست أموالًا حقيقية",
  login: "تسجيل الدخول", email: "البريد الإلكتروني", password: "كلمة المرور", mfa: "رمز المصادقة", logout: "تسجيل الخروج",
  totalBalance: "رصيد الحساب", available: "الرصيد المتاح", equity: "قيمة المحفظة", dailyPnl: "ربح/خسارة اليوم",
  weeklyPnl: "المحقق أسبوعيًا", monthlyPnl: "المحقق شهريًا", totalReturn: "العائد الإجمالي", openPositions: "الصفقات المفتوحة",
  closedPositions: "الصفقات المغلقة", maxDrawdown: "أقصى تراجع", exposure: "التعرض للمخاطر", marketStatus: "حالة السوق",
  agentStatus: "حالة الوكلاء", connectivity: "اتصال الواجهات", systemHealth: "صحة النظام", tradingMode: "وضع التداول",
  lastUpdate: "آخر تحديث للبيانات", watchlist: "قائمة المراقبة", recentDecisions: "أحدث قرارات الإجماع",
  noData: "لا توجد بيانات بعد", unavailable: "غير متاح", loading: "جارٍ التحميل…", error: "خطأ",
  approved: "موافَق", rejected: "مرفوض", analyzing: "قيد التحليل", waiting: "في الانتظار", offline: "غير متصل",
  notApplicable: "غير مطبّق", errorState: "خطأ", trade: "تداول", noTrade: "لا تداول",
  required: "مطلوب", approvedCount: "موافقة", rejectedCount: "رفض", other: "امتناع/خطأ",
  finalDecision: "القرار النهائي", evidence: "الأدلة", reasons: "أسباب الرفض", risks: "المخاطر",
  scanNow: "افحص الآن", refresh: "تحديث", exportCsv: "تصدير CSV", run: "تشغيل", save: "حفظ", cancel: "إلغاء", confirm: "تأكيد",
  hypothetical: "افتراضي", direction: "الاتجاه", entry: "الدخول", stop: "وقف الخسارة", target: "جني الأرباح",
  size: "الحجم", pnl: "الربح/الخسارة", fees: "الرسوم", status: "الحالة", strategy: "الاستراتيجية", symbol: "الرمز", time: "الوقت",
  confidence: "الثقة", latency: "زمن الاستجابة", dataSources: "مصادر البيانات", stats: "إحصاءات الموافقة", recentErrors: "أخطاء حديثة",
  currentTask: "المهمة الحالية", latestDecision: "آخر قرار", configured: "مُهيّأ", notConfigured: "غير مُهيّأ",
  dataMode: "نوع البيانات", bestDecision: "أحيانًا يكون أفضل قرار هو عدم التداول.",
  pipeline_scanner: "ماسح السوق", pipeline_analysis: "تحليل مستقل", pipeline_fact: "التحقق من الحقائق",
  pipeline_risk: "مراجعة المخاطر", pipeline_critical: "المراجعة النقدية", pipeline_consensus: "محرك الإجماع", pipeline_exec: "التنفيذ",
  verified: "موثّق", unverified: "غير موثّق", credibility: "المصداقية", sentiment: "المزاج", impact: "الأثر",
  calendar: "التقويم الاقتصادي", whales: "نشاط الحيتان", alerts: "نشاط مشبوه", news: "الأخبار المالية", xfeed: "منصة X",
  riskSettings: "حدود المخاطر", emergency: "أدوات الطوارئ", correlations: "ارتباط الأصول", riskEvents: "أحداث المخاطر",
  language: "اللغة", timezone: "المنطقة الزمنية",
  nav_signals: "الإشارات", executionMode: "طريقة التنفيذ", auto: "تلقائي", manual: "يدوي",
  autoDesc: "الصفقات الموافَق عليها تُرسل للتنفيذ مباشرة (بعد إعادة التحقق).",
  manualDesc: "الصفقات الموافَق عليها تنتظرك: اضغط «تنفيذ» أو «تجاهل» قبل انتهاء صلاحيتها.",
  pendingSignals: "إشارات بانتظار قرارك", execute: "تنفيذ", dismiss: "تجاهل", expiresIn: "تنتهي خلال",
  venue: "مكان التنفيذ", venuePaper: "الوسيط الورقي الداخلي", venueMt5: "ميتاتريدر 5 (حساب تجريبي)",
  venueSignals: "إشارات فقط (تنبيهات)", signalsBadge: "🔔 إشارات", signalsOnly: "إشارات فقط",
  signalsOnlyDesc: "كل صفقة يوافق عليها جميع الوكلاء تصلك على الجوال (تيليجرام + تنبيهات الموقع) مع سعر الدخول ووقف الخسارة وجني الأرباح. VX لا يفتح أي صفقة: أنت تقرر وتتداول بنفسك. ويصلك تنبيه أيضاً عندما تصل الإشارة للهدف أو الوقف.",
  trackRecord: "سجل نتائج الإشارات", trackRecordSub: "نتائج افتراضية: تفترض الدخول بسعر الإشارة، وقد يختلف دخولك الفعلي. النتائج السابقة لا تضمن النتائج المستقبلية.",
  hitRate: "نسبة النجاح", totalR: "مجموع R", avgR: "متوسط R", wins: "رابحة", losses: "خاسرة", openSignals: "مفتوحة",
  noSignalsYet: "لم تُرسل أي إشارة بعد. تظهر الإشارات فقط عندما يوافق جميع الوكلاء المطلوبين وتكون هناك استراتيجية معتمدة ومفعّلة.",
  sentAt: "وقت الإرسال", result: "النتيجة",
  profitFactor: "عامل الربح", simBalance: "رصيد المحاكاة", riskEach: "مخاطرة",
  netR: "صافي R", afterCosts: "بعد تقدير التكاليف", byAsset: "حسب الأصل", byStrategy: "حسب الاستراتيجية", byMonth: "حسب الشهر",
  costNote: "نتائج محاكاة (ليست صفقات منفّذة) بعد تقدير التكاليف",
  bridge: "جسر MT5", online: "متصل", lots: "اللوت", signalHistory: "سجل الإشارات", outcome: "النتيجة",
  confirmAuto: "تفعيل التنفيذ التلقائي؟ كل صفقة يوافق عليها جميع الوكلاء ستُرسل دون سؤالك.",
  noPending: "لا توجد إشارة بانتظارك. تظهر الإشارة هنا فقط عندما يوافق جميع الوكلاء المطلوبين.",
  signalsSubtitle: "تتحول الإشارة إلى صفقة فقط بعد موافقة جميع الوكلاء المطلوبين. ليست نصيحة مالية ولا يوجد ربح مضمون.",
  recheckNote: "يُعاد فحص السعر عند الضغط على «تنفيذ»؛ وإذا تحرك كثيرًا لا يُرسل الأمر.",
  historySubtitle: "كل إشارة وجدها الماسح، وماذا حدث لها.",
  account: "الحساب", server: "الخادم", lastUpdated: "آخر تحديث", maxRisk: "أقصى مخاطرة", sentToMt5: "أُرسل إلى MT5",
  demoOnlyRefused: "الأوامر مرفوضة: يُسمح بالحسابات التجريبية فقط.", waitingBridge: "بانتظار الجسر على جهاز MT5 (راجع الإعدادات ← MT5).",
  heroTitle: "تداول مع فريق من 20 وكيلًا ذكيًا", heroSub: "كل صفقة تحتاج إجماعًا كاملًا. إدارة مخاطر صارمة. الذهب على ميتاتريدر 5.",
  heroStat1: "وكيلًا ذكيًا", heroStat2: "إجماع كامل", heroStat3: "أقصى مخاطرة للصفقة",
};

type Ctx = { lang: "en" | "ar"; dir: "ltr" | "rtl"; t: (k: Key) => string; setLang: (l: "en" | "ar") => void; tz: string; setTz: (tz: string) => void };
const I18n = createContext<Ctx | null>(null);

export function I18nProvider({ children }: { children: React.ReactNode }) {
  const [lang, setLangState] = useState<"en" | "ar">("en");
  const [tz, setTzState] = useState<string>("UTC");
  useEffect(() => {
    try {
      const l = localStorage.getItem("aegis.lang");
      if (l === "ar" || l === "en") setLangState(l);
      setTzState(localStorage.getItem("aegis.tz") || Intl.DateTimeFormat().resolvedOptions().timeZone || "UTC");
    } catch {
      /* storage unavailable */
    }
  }, []);
  useEffect(() => {
    document.documentElement.lang = lang;
    document.documentElement.dir = lang === "ar" ? "rtl" : "ltr";
  }, [lang]);
  const setLang = useCallback((l: "en" | "ar") => {
    setLangState(l);
    try { localStorage.setItem("aegis.lang", l); } catch { /* ignore */ }
  }, []);
  const setTz = useCallback((z: string) => {
    setTzState(z);
    try { localStorage.setItem("aegis.tz", z); } catch { /* ignore */ }
  }, []);
  const value = useMemo<Ctx>(() => ({
    lang, dir: lang === "ar" ? "rtl" : "ltr", setLang, tz, setTz,
    t: (k: Key) => (lang === "ar" ? ar[k] ?? en[k] : en[k]),
  }), [lang, setLang, tz, setTz]);
  return <I18n.Provider value={value}>{children}</I18n.Provider>;
}

export function useI18n() {
  const c = useContext(I18n);
  if (!c) throw new Error("I18nProvider missing");
  return c;
}
