import { createContext, useContext, useEffect, useMemo, useState, type ReactNode } from "react";

export type Lang = "en" | "ar";

const en = {
  appName: "GOLD AI SCALPER",
  tagline: "XAUUSD scalping signal research — analysis only, never executes trades",
  "nav.dashboard": "Dashboard", "nav.chart": "Live Gold Chart", "nav.active": "Active Signals", "nav.history": "Signal History",
  "nav.analysis": "AI Market Analysis", "nav.news": "News Center", "nav.calendar": "Economic Calendar",
  "nav.sentiment": "Market Sentiment", "nav.sessions": "Trading Sessions", "nav.performance": "Strategy Performance",
  "nav.risk": "Risk Calculator", "nav.backtests": "Backtesting", "nav.models": "AI Model Performance",
  "nav.reports": "Reports", "nav.system": "System Health", "nav.providers": "Data Providers", "nav.settings": "Settings",
  "nav.admin": "Admin Panel", "nav.paper": "Paper Trading", "nav.group.markets": "Markets", "nav.group.signals": "Signals",
  "nav.group.research": "Research", "nav.group.system": "System",
  logout: "Sign out", login: "Sign in", loading: "Loading…", error: "Something went wrong", retry: "Retry", empty: "Nothing here yet",
  bid: "Bid", ask: "Ask", spread: "Spread", price: "Price", session: "Session", direction: "Direction", score: "Score",
  status: "Status", strategy: "Strategy", entry: "Entry", entryZone: "Entry zone", stopLoss: "Stop Loss", time: "Time",
  created: "Created", expires: "Expires", result: "Result", details: "Details", source: "Source", impact: "Impact",
  sentiment: "Sentiment", verified: "Verified", unverified: "Unverified", confirmations: "Independent confirmations",
  forecast: "Forecast", previous: "Previous", actual: "Actual", country: "Country", event: "Event", save: "Save",
  cancel: "Cancel", apply: "Apply", run: "Run", export: "Export", download: "Download", filters: "Filters", all: "All",
  marketOpen: "Market open", marketClosed: "Market closed", dataFreshness: "Data freshness", aiStatus: "AI model",
  marketDirection: "Market direction", upcomingEvents: "Upcoming high-impact events", latestSignals: "Latest signals",
  decision: "Engine decision", blockers: "Why no signal", killSwitch: "Emergency kill switch", paperMode: "PAPER MODE",
  noSignalExplain: "No signal is a valid outcome. Quality over quantity.",
  scoreNote: "Setup score is a quality rating, not a win probability.",
  disclaimer: "For analysis and education only. Not financial advice. Trading gold involves substantial risk of loss. No outcome is guaranteed and this system never places trades.",
  "dc.live": "LIVE", "dc.delayed": "DELAYED", "dc.historical": "HISTORICAL", "dc.simulated": "SIMULATED", "dc.unavailable": "NO DATA",
  "st.ready": "Waiting for entry", "st.active": "Active", "st.tp1_reached": "TP1 reached", "st.tp2_reached": "TP2 reached",
  "st.tp3_reached": "TP3 reached", "st.stop_loss_reached": "Stop loss", "st.expired": "Expired", "st.cancelled": "Cancelled",
  "st.invalidated": "Invalidated", "st.watching": "Watching", "st.waiting_confirmation": "Waiting for confirmation",
  "sess.asian": "Asian", "sess.london": "London", "sess.new_york": "New York", "sess.overlap": "London–NY overlap",
  "sess.off_hours": "Off hours", "sess.closed": "Closed",
  "sent.bullish": "Bullish for gold", "sent.bearish": "Bearish for gold", "sent.neutral": "Neutral", "sent.uncertain": "Uncertain",
  "sent.high_volatility_risk": "High volatility risk",
  language: "العربية", theme: "Theme", dark: "Dark", light: "Light",
  tokenLogin: "Access token", tokenHint: "Local mode: paste the token generated with scripts/create_local_token.py",
  email: "Email", password: "Password", google: "Continue with Google",
};

type Key = keyof typeof en;

const ar: Partial<Record<Key, string>> = {
  appName: "GOLD AI SCALPER",
  tagline: "أبحاث إشارات المضاربة السريعة على الذهب XAUUSD — للتحليل فقط، لا يتم تنفيذ أي صفقات",
  "nav.dashboard": "لوحة التحكم", "nav.chart": "الرسم البياني المباشر", "nav.active": "الإشارات النشطة", "nav.history": "سجل الإشارات",
  "nav.analysis": "تحليل السوق الذكي", "nav.news": "مركز الأخبار", "nav.calendar": "التقويم الاقتصادي", "nav.sentiment": "معنويات السوق",
  "nav.sessions": "جلسات التداول", "nav.performance": "أداء الاستراتيجيات", "nav.risk": "حاسبة المخاطر", "nav.backtests": "الاختبار الخلفي",
  "nav.models": "أداء نماذج الذكاء الاصطناعي", "nav.reports": "التقارير", "nav.system": "صحة النظام", "nav.providers": "مزودو البيانات",
  "nav.settings": "الإعدادات", "nav.admin": "لوحة الإدارة", "nav.paper": "التداول التجريبي", "nav.group.markets": "الأسواق",
  "nav.group.signals": "الإشارات", "nav.group.research": "الأبحاث", "nav.group.system": "النظام",
  logout: "تسجيل الخروج", login: "تسجيل الدخول", loading: "جارٍ التحميل…", error: "حدث خطأ", retry: "إعادة المحاولة", empty: "لا توجد بيانات بعد",
  bid: "سعر البيع", ask: "سعر الشراء", spread: "الفارق", price: "السعر", session: "الجلسة", direction: "الاتجاه", score: "التقييم",
  status: "الحالة", strategy: "الاستراتيجية", entry: "الدخول", entryZone: "منطقة الدخول", stopLoss: "وقف الخسارة", time: "الوقت",
  created: "أُنشئت", expires: "تنتهي", result: "النتيجة", details: "التفاصيل", source: "المصدر", impact: "التأثير", sentiment: "المعنويات",
  verified: "موثّق", unverified: "غير موثّق", confirmations: "تأكيدات مستقلة", forecast: "التوقع", previous: "السابق", actual: "الفعلي",
  country: "الدولة", event: "الحدث", save: "حفظ", cancel: "إلغاء", apply: "تطبيق", run: "تشغيل", export: "تصدير", download: "تنزيل",
  filters: "التصفية", all: "الكل", marketOpen: "السوق مفتوح", marketClosed: "السوق مغلق", dataFreshness: "حداثة البيانات",
  aiStatus: "نموذج الذكاء الاصطناعي", marketDirection: "اتجاه السوق", upcomingEvents: "أحداث قادمة عالية التأثير",
  latestSignals: "أحدث الإشارات", decision: "قرار المحرك", blockers: "سبب عدم وجود إشارة", killSwitch: "مفتاح الإيقاف الطارئ",
  paperMode: "وضع التداول التجريبي", noSignalExplain: "عدم وجود إشارة نتيجة صحيحة. الجودة قبل الكمية.",
  scoreNote: "تقييم الإعداد هو مقياس جودة وليس احتمال ربح.",
  disclaimer: "للتحليل والتعليم فقط. ليست نصيحة مالية. تداول الذهب ينطوي على مخاطر خسارة كبيرة. لا توجد نتيجة مضمونة ولا يقوم هذا النظام بتنفيذ أي صفقات.",
  "dc.live": "مباشر", "dc.delayed": "متأخر", "dc.historical": "تاريخي", "dc.simulated": "محاكاة", "dc.unavailable": "لا بيانات",
  "st.ready": "بانتظار الدخول", "st.active": "نشطة", "st.tp1_reached": "تحقق الهدف 1", "st.tp2_reached": "تحقق الهدف 2",
  "st.tp3_reached": "تحقق الهدف 3", "st.stop_loss_reached": "وقف الخسارة", "st.expired": "منتهية", "st.cancelled": "ملغاة",
  "st.invalidated": "غير صالحة", "st.watching": "قيد المراقبة", "st.waiting_confirmation": "بانتظار التأكيد",
  "sess.asian": "الآسيوية", "sess.london": "لندن", "sess.new_york": "نيويورك", "sess.overlap": "تداخل لندن ونيويورك",
  "sess.off_hours": "خارج الجلسات", "sess.closed": "مغلق",
  "sent.bullish": "إيجابي للذهب", "sent.bearish": "سلبي للذهب", "sent.neutral": "محايد", "sent.uncertain": "غير مؤكد",
  "sent.high_volatility_risk": "خطر تقلبات عالية",
  language: "English", theme: "المظهر", dark: "داكن", light: "فاتح",
  tokenLogin: "رمز الدخول", tokenHint: "الوضع المحلي: الصق الرمز الذي تم إنشاؤه بواسطة scripts/create_local_token.py",
  email: "البريد الإلكتروني", password: "كلمة المرور", google: "المتابعة باستخدام Google",
};

const DICTS: Record<Lang, Partial<Record<Key, string>>> = { en, ar };

interface I18n {
  lang: Lang;
  dir: "ltr" | "rtl";
  setLang: (l: Lang) => void;
  t: (k: string) => string;
}
const Ctx = createContext<I18n | null>(null);

export function I18nProvider({ children }: { children: ReactNode }) {
  const [lang, setLang] = useState<Lang>(() => (localStorage.getItem("gas.lang") as Lang) || (navigator.language.startsWith("ar") ? "ar" : "en"));
  const dir = lang === "ar" ? "rtl" : "ltr";
  useEffect(() => {
    document.documentElement.lang = lang;
    document.documentElement.dir = dir;
    localStorage.setItem("gas.lang", lang);
  }, [lang, dir]);
  const value = useMemo<I18n>(() => ({
    lang, dir, setLang,
    t: (k: string) => (DICTS[lang] as Record<string, string>)[k] ?? (en as Record<string, string>)[k] ?? k,
  }), [lang, dir]);
  return <Ctx.Provider value={value}>{children}</Ctx.Provider>;
}

export function useI18n() {
  const v = useContext(Ctx);
  if (!v) throw new Error("useI18n outside provider");
  return v;
}
