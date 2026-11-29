"use client";
import { createContext, useCallback, useContext, useEffect, useMemo, useState } from "react";

const en = {
  appName: "Aegis", tagline: "Multi-Agent Consensus Trading",
  nav_dashboard: "Dashboard", nav_markets: "Markets", nav_agents: "Agent Control", nav_consensus: "Consensus",
  nav_intel: "Intelligence", nav_trades: "Trade History", nav_shadow: "Shadow Trading", nav_risk: "Risk Center",
  nav_backtest: "Backtesting", nav_learning: "Learning", nav_settings: "Settings",
  killSwitch: "Emergency Stop", killActive: "TRADING HALTED", resume: "Resume trading",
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
} as const;

export type Key = keyof typeof en;

const ar: Partial<Record<Key, string>> = {
  appName: "إيجيس", tagline: "تداول بإجماع الوكلاء الأذكياء",
  nav_dashboard: "لوحة التحكم", nav_markets: "الأسواق", nav_agents: "مركز الوكلاء", nav_consensus: "الإجماع",
  nav_intel: "الاستخبارات", nav_trades: "سجل الصفقات", nav_shadow: "التداول الظلي", nav_risk: "مركز المخاطر",
  nav_backtest: "الاختبار التاريخي", nav_learning: "التعلّم", nav_settings: "الإعدادات",
  killSwitch: "إيقاف طارئ", killActive: "التداول متوقف", resume: "استئناف التداول",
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
