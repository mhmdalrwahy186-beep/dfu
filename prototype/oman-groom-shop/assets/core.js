/* =====================================================================
   النواة: أدوات، أيقونات، المخزن المحلي، الصلاحيات، الواجهة، الموجّه
   ===================================================================== */
'use strict';
/* تخزين محلي آمن: يعمل حتى لو منع المتصفح localStorage (يرجع للذاكرة) */
const LS = (()=>{ try{ localStorage.setItem('_t','1'); localStorage.removeItem('_t'); return localStorage; }catch(e){ const m={}; return {getItem:k=>k in m?m[k]:null, setItem:(k,v)=>{m[k]=String(v);}, removeItem:k=>{delete m[k];}}; } })();
const $ = (s, r=document) => r.querySelector(s);
const $$ = (s, r=document) => [...r.querySelectorAll(s)];
const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));

const Core = {
  TZ: 'Asia/Muscat',
  today(){ return new Intl.DateTimeFormat('en-CA',{timeZone:this.TZ}).format(new Date()); },
  addDays(iso, n){ const d = new Date(iso+'T12:00:00Z'); d.setUTCDate(d.getUTCDate()+n); return d.toISOString().slice(0,10); },
  now(){ return new Date().toISOString(); },
  t(ts){ return ts ? new Date(ts).toLocaleTimeString('en-GB',{hour:'2-digit',minute:'2-digit',timeZone:this.TZ}) : '—'; },
  dt(ts){ return ts ? new Date(ts).toLocaleString('en-GB',{day:'2-digit',month:'2-digit',year:'numeric',hour:'2-digit',minute:'2-digit',timeZone:this.TZ}).replace(',',' ·') : '—'; },
  dayName(iso){ return new Date(iso+'T12:00:00Z').toLocaleDateString('ar-OM',{weekday:'long',timeZone:'UTC'}); },
  mins(a,b){ return Math.max(0, Math.round((new Date(b||Date.now()) - new Date(a))/60000)); },
  uid(p='id'){ return p+'_'+Math.random().toString(36).slice(2,9); },
};

/* ---------- المال: عدد صحيح بالبيسة فقط ---------- */
const omr = b => { if (b==null||Number.isNaN(b)) return '—'; const n=b<0; b=Math.abs(Math.round(b)); return (n?'−':'')+Math.floor(b/1000).toLocaleString('en')+'.'+String(b%1000).padStart(3,'0'); };
const money = (b, unit=true) => `<span class="num">${omr(b)}</span>${unit?' <span class="faint small">ر.ع</span>':''}`;
const toBaisa = s => { s=String(s??'').trim().replace(/[٠-٩]/g,d=>'٠١٢٣٤٥٦٧٨٩'.indexOf(d)); if(!s) return null; if(!/^\d+(\.\d{0,3})?$/.test(s)) return NaN; const [a,c='']=s.split('.'); return parseInt(a,10)*1000+parseInt((c+'000').slice(0,3),10); };
const sum = (arr, f=x=>x) => arr.reduce((a,x)=>a+(f(x)||0),0);

/* ---------- أيقونات (نمط Lucide) ---------- */
const ICONS = {
 dash:'<rect x="3" y="3" width="7" height="9" rx="1"/><rect x="14" y="3" width="7" height="5" rx="1"/><rect x="14" y="12" width="7" height="9" rx="1"/><rect x="3" y="16" width="7" height="5" rx="1"/>',
 cart:'<circle cx="8" cy="21" r="1"/><circle cx="19" cy="21" r="1"/><path d="M2.05 2.05h2l2.66 12.42a2 2 0 0 0 2 1.58h9.78a2 2 0 0 0 1.95-1.57l1.65-7.43H5.12"/>',
 shirt:'<path d="M20.38 3.46 16 2a4 4 0 0 1-8 0L3.62 3.46a2 2 0 0 0-1.34 2.23l.58 3.47a1 1 0 0 0 .99.84H6v10c0 1.1.9 2 2 2h8a2 2 0 0 0 2-2V10h2.15a1 1 0 0 0 .99-.84l.58-3.47a2 2 0 0 0-1.34-2.23z"/>',
 users:'<path d="M16 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2"/><circle cx="9" cy="7" r="4"/><path d="M22 21v-2a4 4 0 0 0-3-3.87"/><path d="M16 3.13a4 4 0 0 1 0 7.75"/>',
 user:'<circle cx="12" cy="8" r="5"/><path d="M20 21a8 8 0 0 0-16 0"/>',
 qr:'<rect x="3" y="3" width="7" height="7" rx="1"/><rect x="14" y="3" width="7" height="7" rx="1"/><rect x="3" y="14" width="7" height="7" rx="1"/><path d="M14 14h3v3h-3zM20 14v.01M14 20h.01M17 20h4M20 17v3"/>',
 lock:'<rect x="3" y="11" width="18" height="11" rx="2"/><path d="M7 11V7a5 5 0 0 1 10 0v4"/>',
 unlock:'<rect x="3" y="11" width="18" height="11" rx="2"/><path d="M7 11V7a5 5 0 0 1 9.9-1"/>',
 shield:'<path d="M20 13c0 5-3.5 7.5-7.66 8.95a1 1 0 0 1-.67-.01C7.5 20.5 4 18 4 13V6a1 1 0 0 1 1-1c2 0 4.5-1.2 6.24-2.72a1.17 1.17 0 0 1 1.52 0C14.51 3.81 17 5 19 5a1 1 0 0 1 1 1z"/>',
 phone:'<rect x="5" y="2" width="14" height="20" rx="2"/><path d="M12 18h.01"/>',
 tv:'<rect x="2" y="7" width="20" height="15" rx="2"/><path d="m17 2-5 5-5-5"/>',
 search:'<circle cx="11" cy="11" r="8"/><path d="m21 21-4.3-4.3"/>',
 bell:'<path d="M6 8a6 6 0 0 1 12 0c0 7 3 9 3 9H3s3-2 3-9"/><path d="M10.3 21a1.94 1.94 0 0 0 3.4 0"/>',
 moon:'<path d="M12 3a6 6 0 0 0 9 9 9 9 0 1 1-9-9Z"/>',
 sun:'<circle cx="12" cy="12" r="4"/><path d="M12 2v2M12 20v2M4.93 4.93l1.41 1.41M17.66 17.66l1.41 1.41M2 12h2M20 12h2M6.34 17.66l-1.41 1.41M19.07 4.93l-1.41 1.41"/>',
 store:'<path d="m2 7 4.41-4.41A2 2 0 0 1 7.83 2h8.34a2 2 0 0 1 1.42.59L22 7"/><path d="M4 12v8a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-8"/><path d="M2 7h20v3a3 3 0 0 1-6 0 3 3 0 0 1-4 0 3 3 0 0 1-4 0 3 3 0 0 1-6 0z"/>',
 bag:'<path d="M6 2 3 6v14a2 2 0 0 0 2 2h14a2 2 0 0 0 2-2V6l-3-4Z"/><path d="M3 6h18"/><path d="M16 10a4 4 0 0 1-8 0"/>',
 scissors:'<circle cx="6" cy="6" r="3"/><path d="M8.12 8.12 12 12"/><path d="M20 4 8.12 15.88"/><circle cx="6" cy="18" r="3"/><path d="M14.8 14.8 20 20"/>',
 alert:'<circle cx="12" cy="12" r="10"/><path d="M12 8v4M12 16h.01"/>',
 cash:'<rect x="2" y="6" width="20" height="12" rx="2"/><circle cx="12" cy="12" r="2"/><path d="M6 12h.01M18 12h.01"/>',
 card:'<rect x="2" y="5" width="20" height="14" rx="2"/><path d="M2 10h20"/>',
 bank:'<path d="M3 22h18M6 18v-7M10 18v-7M14 18v-7M18 18v-7M12 2l8 5H4z"/>',
 receipt:'<path d="M4 2v20l2-1 2 1 2-1 2 1 2-1 2 1 2-1 2 1V2l-2 1-2-1-2 1-2-1-2 1-2-1-2 1Z"/><path d="M16 8h-6a2 2 0 1 0 0 4h4a2 2 0 1 1 0 4H8M12 17.5v-11"/>',
 file:'<path d="M15 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V7Z"/><path d="M14 2v4a2 2 0 0 0 2 2h4M16 13H8M16 17H8M10 9H8"/>',
 box:'<path d="M21 8a2 2 0 0 0-1-1.73l-7-4a2 2 0 0 0-2 0l-7 4A2 2 0 0 0 3 8v8a2 2 0 0 0 1 1.73l7 4a2 2 0 0 0 2 0l7-4A2 2 0 0 0 21 16Z"/><path d="m3.3 7 8.7 5 8.7-5M12 22V12"/>',
 boxes:'<path d="M2.97 12.92A2 2 0 0 0 2 14.63v3.24a2 2 0 0 0 .97 1.71l3 1.8a2 2 0 0 0 2.06 0L12 19v-5.5l-5-3-4.03 2.42Z"/><path d="m7 16.5-4.74-2.85M7 16.5l5-3M7 16.5v5.17M12 13.5V19l3.97 2.38a2 2 0 0 0 2.06 0l3-1.8a2 2 0 0 0 .97-1.71v-3.24a2 2 0 0 0-.97-1.71L17 10.5l-5 3Z"/><path d="m17 16.5-5-3M17 16.5l4.74-2.85M17 16.5v5.17M7.97 4.42A2 2 0 0 0 7 6.13v4.37l5 3 5-3V6.13a2 2 0 0 0-.97-1.71l-3-1.8a2 2 0 0 0-2.06 0l-3 1.8Z"/><path d="M12 8 7.26 5.15M12 8l4.74-2.85M12 13.5V8"/>',
 tag:'<path d="M12.586 2.586A2 2 0 0 0 11.172 2H4a2 2 0 0 0-2 2v7.172a2 2 0 0 0 .586 1.414l8.704 8.704a2.426 2.426 0 0 0 3.42 0l6.58-6.58a2.426 2.426 0 0 0 0-3.42z"/><circle cx="7.5" cy="7.5" r=".5"/>',
 barcode:'<path d="M3 5v14M8 5v14M12 5v14M17 5v14M21 5v14"/>',
 camera:'<path d="M14.5 4h-5L7 7H4a2 2 0 0 0-2 2v9a2 2 0 0 0 2 2h16a2 2 0 0 0 2-2V9a2 2 0 0 0-2-2h-3l-2.5-3z"/><circle cx="12" cy="13" r="3"/>',
 info:'<circle cx="12" cy="12" r="10"/><path d="M12 16v-4M12 8h.01"/>',
 help:'<circle cx="12" cy="12" r="10"/><path d="M9.09 9a3 3 0 0 1 5.83 1c0 2-3 3-3 3M12 17h.01"/>',
 check:'<path d="M20 6 9 17l-5-5"/>',
 gift:'<rect x="3" y="8" width="18" height="4" rx="1"/><path d="M12 8v13M19 12v7a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2v-7"/><path d="M7.5 8a2.5 2.5 0 0 1 0-5A4.8 8 0 0 1 12 8a4.8 8 0 0 1 4.5-5 2.5 2.5 0 0 1 0 5"/>',
 plus:'<path d="M5 12h14M12 5v14"/>',
 upload:'<path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"/><path d="m17 8-5-5-5 5M12 3v12"/>',
 download:'<path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"/><path d="m7 10 5 5 5-5M12 15V3"/>',
 clock:'<circle cx="12" cy="12" r="10"/><path d="M12 6v6l4 2"/>',
 x:'<path d="M18 6 6 18M6 6l12 12"/>',
 wa:'<path d="M7.9 20A9 9 0 1 0 4 16.1L2 22Z"/>',
 print:'<path d="M6 9V2h12v7"/><path d="M6 18H4a2 2 0 0 1-2-2v-5a2 2 0 0 1 2-2h16a2 2 0 0 1 2 2v5a2 2 0 0 1-2 2h-2"/><rect x="6" y="14" width="12" height="8"/>',
 vol:'<path d="M11 5 6 9H2v6h4l5 4z"/><path d="M15.5 8.5a5 5 0 0 1 0 7M19 5a10 10 0 0 1 0 14"/>',
 home:'<path d="M3 10a2 2 0 0 1 .7-1.5l7-6a2 2 0 0 1 2.6 0l7 6A2 2 0 0 1 21 10v9a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z"/>',
 wallet:'<path d="M19 7V4a1 1 0 0 0-1-1H5a2 2 0 0 0 0 4h15a1 1 0 0 1 1 1v4h-3a2 2 0 0 0 0 4h3a1 1 0 0 0 1-1v-2a1 1 0 0 0-1-1"/><path d="M3 5v14a2 2 0 0 0 2 2h15a1 1 0 0 0 1-1v-4"/>',
 trend:'<path d="m22 7-8.5 8.5-5-5L2 17"/><path d="M16 7h6v6"/>',
 chart:'<path d="M3 3v16a2 2 0 0 0 2 2h16"/><path d="M18 17V9M13 17V5M8 17v-3"/>',
 settings:'<path d="M12.22 2h-.44a2 2 0 0 0-2 2v.18a2 2 0 0 1-1 1.73l-.43.25a2 2 0 0 1-2 0l-.15-.08a2 2 0 0 0-2.73.73l-.22.38a2 2 0 0 0 .73 2.73l.15.1a2 2 0 0 1 1 1.72v.51a2 2 0 0 1-1 1.74l-.15.09a2 2 0 0 0-.73 2.73l.22.38a2 2 0 0 0 2.73.73l.15-.08a2 2 0 0 1 2 0l.43.25a2 2 0 0 1 1 1.73V20a2 2 0 0 0 2 2h.44a2 2 0 0 0 2-2v-.18a2 2 0 0 1 1-1.73l.43-.25a2 2 0 0 1 2 0l.15.08a2 2 0 0 0 2.73-.73l.22-.39a2 2 0 0 0-.73-2.73l-.15-.08a2 2 0 0 1-1-1.74v-.5a2 2 0 0 1 1-1.74l.15-.09a2 2 0 0 0 .73-2.73l-.22-.38a2 2 0 0 0-2.73-.73l-.15.08a2 2 0 0 1-2 0l-.43-.25a2 2 0 0 1-1-1.73V4a2 2 0 0 0-2-2z"/><circle cx="12" cy="12" r="3"/>',
 palette:'<circle cx="13.5" cy="6.5" r=".5"/><circle cx="17.5" cy="10.5" r=".5"/><circle cx="8.5" cy="7.5" r=".5"/><circle cx="6.5" cy="12.5" r=".5"/><path d="M12 2C6.5 2 2 6.5 2 12s4.5 10 10 10c.93 0 1.65-.75 1.65-1.69 0-.44-.18-.84-.44-1.13-.29-.29-.44-.65-.44-1.13a1.64 1.64 0 0 1 1.67-1.67h2c3.05 0 5.55-2.5 5.55-5.55C21.97 6.01 17.46 2 12 2z"/>',
 plug:'<path d="M12 22v-5M9 8V2M15 8V2M18 8v5a4 4 0 0 1-4 4h-4a4 4 0 0 1-4-4V8Z"/>',
 list:'<path d="M3 12h.01M3 18h.01M3 6h.01M8 12h13M8 18h13M8 6h13"/>',
 calendar:'<rect x="3" y="4" width="18" height="18" rx="2"/><path d="M16 2v4M8 2v4M3 10h18"/>',
 log:'<path d="M12 7v14M3 18a1 1 0 0 1-1-1V4a1 1 0 0 1 1-1h5a4 4 0 0 1 4 4 4 4 0 0 1 4-4h5a1 1 0 0 1 1 1v13a1 1 0 0 1-1 1h-6a3 3 0 0 0-3 3 3 3 0 0 0-3-3z"/>',
 db:'<ellipse cx="12" cy="5" rx="9" ry="3"/><path d="M3 5v14a9 3 0 0 0 18 0V5M3 12a9 3 0 0 0 18 0"/>',
 percent:'<path d="M19 5 5 19"/><circle cx="6.5" cy="6.5" r="2.5"/><circle cx="17.5" cy="17.5" r="2.5"/>',
 return:'<path d="M9 14 4 9l5-5"/><path d="M4 9h10.5a5.5 5.5 0 0 1 5.5 5.5 5.5 5.5 0 0 1-5.5 5.5H11"/>',
 logout:'<path d="M9 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h4M16 17l5-5-5-5M21 12H9"/>',
 flow:'<rect x="3" y="3" width="6" height="6" rx="1"/><rect x="15" y="15" width="6" height="6" rx="1"/><path d="M6 9v3a3 3 0 0 0 3 3h6"/>',
 key:'<path d="m15.5 7.5 2.3 2.3a1 1 0 0 0 1.4 0l2.1-2.1a1 1 0 0 0 0-1.4L19 4M21 2l-9.6 9.6"/><circle cx="7.5" cy="15.5" r="5.5"/>',
 coins:'<circle cx="8" cy="8" r="6"/><path d="M18.09 10.37A6 6 0 1 1 10.34 18M7 6h1v4M16.71 13.88l.7.71-2.82 2.82"/>',
 star:'<path d="M11.525 2.295a.53.53 0 0 1 .95 0l2.31 4.679a2.12 2.12 0 0 0 1.595 1.16l5.166.756a.53.53 0 0 1 .294.904l-3.736 3.638a2.12 2.12 0 0 0-.611 1.878l.882 5.14a.53.53 0 0 1-.771.56l-4.618-2.428a2.12 2.12 0 0 0-1.973 0L6.396 21.01a.53.53 0 0 1-.77-.56l.881-5.139a2.12 2.12 0 0 0-.611-1.879L2.16 9.795a.53.53 0 0 1 .294-.906l5.165-.755a2.12 2.12 0 0 0 1.597-1.16z"/>',
 edit:'<path d="M21.174 6.812a1 1 0 0 0-3.986-3.987L3.842 16.174a2 2 0 0 0-.5.83l-1.321 4.352a.5.5 0 0 0 .623.622l4.353-1.32a2 2 0 0 0 .83-.497z"/>',
 archive:'<rect x="2" y="3" width="20" height="5" rx="1"/><path d="M4 8v11a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8M10 12h4"/>',
 eye:'<path d="M2.06 12.35a1 1 0 0 1 0-.7 10.75 10.75 0 0 1 19.88 0 1 1 0 0 1 0 .7 10.75 10.75 0 0 1-19.88 0"/><circle cx="12" cy="12" r="3"/>',
 laptop:'<path d="M20 16V7a2 2 0 0 0-2-2H6a2 2 0 0 0-2 2v9m16 0H4m16 0 1.28 2.55a1 1 0 0 1-.9 1.45H3.62a1 1 0 0 1-.9-1.45L4 16"/>',
 ext:'<path d="M15 3h6v6M10 14 21 3M18 13v6a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h6"/>',
 chev:'<path d="m15 18-6-6 6-6"/>',
 menu:'<path d="M4 6h16M4 12h16M4 18h16"/>',
 refresh:'<path d="M3 12a9 9 0 0 1 9-9 9.75 9.75 0 0 1 6.74 2.74L21 8M21 3v5h-5M21 12a9 9 0 0 1-9 9 9.75 9.75 0 0 1-6.74-2.74L3 16M8 16H3v5"/>',
};
function hydrate(root=document){ $$('svg[data-i]',root).forEach(s=>{ if(s.dataset.done) return; s.setAttribute('viewBox','0 0 24 24'); s.setAttribute('fill','none'); s.setAttribute('stroke','currentColor'); s.setAttribute('stroke-width','1.8'); s.setAttribute('stroke-linecap','round'); s.setAttribute('stroke-linejoin','round'); s.innerHTML=ICONS[s.dataset.i]||''; s.dataset.done=1; }); }
const ic = (n, sz=18) => `<svg width="${sz}" height="${sz}" data-i="${n}"></svg>`;
const ORN = (sz=26, cls='') => `<svg width="${sz}" height="${sz}" class="${cls}" viewBox="0 0 100 100" fill="none" stroke="currentColor" stroke-width="1.4"><rect x="20" y="20" width="60" height="60"/><rect x="20" y="20" width="60" height="60" transform="rotate(45 50 50)"/><circle cx="50" cy="50" r="18"/><circle cx="50" cy="50" r="10"/><rect x="35" y="35" width="30" height="30" transform="rotate(45 50 50)"/></svg>`;

/* ---------- المخزن (محاكاة Firestore عبر localStorage) ---------- */
const KEY = 'ogs-demo-v3';
let S;
const Store = {
  load(){ try{ S = JSON.parse(LS.getItem(KEY)); }catch(e){ S=null; } if(!S || ![3,4].includes(S.v)){ S = seedBase(); Store.save(true); seedToday(); Store.save(true); } if(S.v===3){ Store.migrate3to4(); Store.save(true); } const o=S.users.find(u=>u.id==='u0'&&u.name==='المالك'); if(o){ o.name='صاحب المحل'; Store.save(true); } },
  /* ترحيل آمن من الإصدار 1.0 إلى 1.1 — لا يُحذف أي سجل */
  migrate3to4(){
    const ren={'rentals.create':'rentals.reservations.create','rentals.view':'rentals.reservations.view','rentals.cancel.request':'rentals.reservations.cancel.request','rentals.cancel.approve':'rentals.reservations.cancel.approve'}; const mp=a=>(a||[]).map(k=>ren[k]||k);
    S.users.forEach(u=>{ u.allow=mp(u.allow); u.deny=mp(u.deny); }); (S.customRoles||[]).forEach(r=>r.perms=mp(r.perms));
    S.rentals.forEach(r=>{ r.status={DELIVERED:'RENTED',PARTIAL_RETURN:'PARTIALLY_RETURNED'}[r.status]||r.status; r.createdBy=r.createdBy||r.uid; r.discount=r.discount||0; r.gross=r.gross||r.charges; });
    S.sales.forEach(x=>x.createdBy=x.createdBy||x.uid);
    const owner=S.users.find(u=>u.role==='SUPER_ADMIN'); S.notificationReadStates={};
    S.notifications=S.notifications.map(n=>{ if(n.createdAt) return n; const role=['OWNER','MANAGERS','ALL'].includes(n.to); if(n.read&&owner) S.notificationReadStates[n.id+'|'+owner.id]=n.ts;
      return {id:n.id, recipientRole:role?n.to:null, recipientUserId:role?null:n.to, category:({approval:'APPROVALS',closing:'DAILY_CLOSING',security:'SECURITY',stock:'INVENTORY',loyalty:'LOYALTY'})[n.kind]||'FINANCE', eventType:'LEGACY_'+String(n.kind||'info').toUpperCase(), titleAr:n.title, titleEn:'', messageAr:n.body, messageEn:'', link:n.link, createdAt:n.ts, priority:'normal', deliveryStatus:'IN_APP', idempotencyKey:n.dedupe||n.id, legacy:true}; });
    S.rentalEvents=S.rentalEvents||[]; S.reportArchive=S.reportArchive||[]; S.ownerActivity=S.ownerActivity||[]; S.counters.RPT=S.counters.RPT||0; S.counters.EVT=S.counters.EVT||0;
    S.integrations.fcmLocal={status:'DISABLED'}; S.integrations.onlinePayments={status:'NOT_USED_BY_DESIGN'};
    S.v=4; S.migratedFrom=3; S.migratedAt=Core.now();
  },
  save(silent){ try{ LS.setItem(KEY, JSON.stringify(S)); }catch(e){ if(!silent) UI.toast('تجاوزت مساحة التخزين المحلية للمتصفح — احذف صورًا كبيرة (يماثل حدود الحصة المجانية)', true); } },
  reset(){ LS.removeItem(KEY); LS.removeItem('ogs-device'); location.hash='#/welcome'; location.reload(); },
  next(k, prefix, pad=6){ S.counters[k]=(S.counters[k]||0)+1; return prefix+String(S.counters[k]).padStart(pad,'0'); },
};
/* تحديث فوري بين النوافذ — يحاكي مستمعات Firestore الآنية */
window.addEventListener('storage', e => { if (e.key===KEY){ const sess=S&&S.session; Store.load(); S.session=sess; App.refresh(true); } });

/* ---------- الهوية والصلاحيات ---------- */
const Auth = {
  me(){ return S.session ? S.users.find(u=>u.id===S.session.uid) : null; },
  roleOf(u){ return ROLE_TEMPLATES[u.role] || S.customRoles.find(r=>r.id===u.role) || {n:u.role, perms:[]}; },
  perms(u){ if(!u || u.status!=='ACTIVE') return new Set(); if(u.role==='SUPER_ADMIN') return new Set(ALL_PERMS); const set=new Set(Auth.roleOf(u).perms); (u.allow||[]).forEach(k=>set.add(k)); (u.deny||[]).forEach(k=>set.delete(k)); return set; },
  can(k, u=Auth.me()){ if(!k) return true; const p=Auth.perms(u); return Array.isArray(k) ? k.some(x=>p.has(x)) : p.has(k); },
  need(k){ if(!Auth.can(k)) throw new Error('ليست لديك صلاحية: '+(PERM_LABEL[k]||k)+'  ('+k+')'); },
  name(uid){ const u=S.users.find(x=>x.id===uid); return u?u.name:'—'; },
};

/* ---------- واجهة: أدوات عامة ---------- */
const UI = {
  toast(t, err=false){ const el=$('#toast'); el.className='toast'+(err?' err':''); el.innerHTML=ic(err?'alert':'check',16)+'<span>'+esc(t)+'</span>'; hydrate(el); requestAnimationFrame(()=>el.classList.add('on')); clearTimeout(el._t); el._t=setTimeout(()=>el.classList.remove('on'), err?4200:2600); },
  try(fn, ok){ try{ const r=D.tx(fn); Store.save(); if(ok) UI.toast(typeof ok==='function'?ok(r):ok); App.refresh(); return r; }catch(e){ console.warn(e); UI.toast(e.message, true); return null; } },
  modal(html, wide=false){ const m=$('#modal'); m.innerHTML=`<div class="box ${wide?'wide':''}">${html}</div>`; m.classList.add('on'); hydrate(m); const f=$('input,select,textarea',m); if(f) setTimeout(()=>f.focus(),50); },
  close(){ $('#modal').classList.remove('on'); },
  mh(title, sub=''){ return `<div class="mh"><div><h3>${title}</h3>${sub?`<div class="muted small">${sub}</div>`:''}</div><span class="sp"></span><button class="ibtn" onclick="UI.close()" aria-label="إغلاق">${ic('x',16)}</button></div>`; },
  confirm(title, body, okLabel, fn, danger=false){ UI._cb=fn; UI.modal(UI.mh(title)+`<div class="mb2">${body}</div><div class="mf"><button class="btn" onclick="UI.close()">إلغاء</button><button class="btn ${danger?'danger':'pri'}" onclick="UI.close();UI._cb()">${okLabel}</button></div>`); },
  badge(t, c='b-mute'){ return `<span class="badge ${c}">${t}</span>`; },
  note(t, c='i', i){ return `<div class="note ${c}">${ic(i||({i:'info',w:'alert',b:'alert',g:'check'}[c]),17)}<div>${t}</div></div>`; },
  empty(t, i='box'){ return `<div class="empty">${ic(i,30)}${t}</div>`; },
  kpi(l, v, d='', i='chart'){ return `<div class="card kpi"><div class="l">${ic(i,16)}${l}</div><div class="v">${v}</div>${d?`<div class="d">${d}</div>`:''}</div>`; },
  card(title, body, right='', pad=true){ return `<div class="card"><div class="card-h"><h3>${title}</h3>${right?`<div class="r">${right}</div>`:''}</div>${pad?`<div class="card-b">${body}</div>`:body}</div>`; },
  sec(title, desc, actions=''){ return `<div class="sec"><div><h2>${title}</h2>${desc?`<p>${desc}</p>`:''}</div>${actions?`<div class="r">${actions}</div>`:''}</div>`; },
  /* جدول مع بحث وتصفية وترقيم — حالة كل جدول محفوظة في U */
  table(key, cols, rows, opt={}){
    const st = App.ui(key, {page:0}); const size = opt.size||10;
    const pages = Math.max(1, Math.ceil(rows.length/size)); if (st.page>=pages) st.page=pages-1;
    const slice = rows.slice(st.page*size, st.page*size+size);
    const head = `<tr>${cols.map(c=>`<th>${c.h}</th>`).join('')}</tr>`;
    const body = slice.length ? slice.map(r=>`<tr ${opt.click?`class="click" onclick="${opt.click(r)}"`:''}>${cols.map(c=>`<td>${c.v(r)}</td>`).join('')}</tr>`).join('') : `<tr><td colspan="${cols.length}">${UI.empty(opt.empty||'لا توجد بيانات', opt.emptyIcon)}</td></tr>`;
    const pager = rows.length>size ? `<div class="pager"><span>${st.page*size+1}–${Math.min(rows.length,(st.page+1)*size)} من ${rows.length}</span><button class="btn sm" ${st.page?'':'disabled'} onclick="App.ui('${key}').page--;App.refresh()">السابق</button><button class="btn sm" ${st.page<pages-1?'':'disabled'} onclick="App.ui('${key}').page++;App.refresh()">التالي</button></div>` : '';
    return `<div class="tbl"><table><thead>${head}</thead><tbody>${body}</tbody></table></div>${pager}`;
  },
  search(key, ph='بحث…'){ const st=App.ui(key,{q:''}); return `<input class="inp" id="q-${key}" placeholder="${ph}" value="${esc(st.q||'')}" oninput="App.ui('${key}').q=this.value;App.ui('${key}').page=0;App.refreshKeepFocus()">`; },
  chips(key, opts, def){ const st=App.ui(key,{f:def}); return opts.map(([v,l])=>`<button class="chip ${st.f===v?'on':''}" onclick="App.ui('${key}').f='${v}';App.ui('${key}').page=0;App.refresh()">${l}</button>`).join(''); },
  match(q, ...fields){ q=(q||'').trim().toLowerCase(); return !q || fields.some(f=>String(f??'').toLowerCase().includes(q)); },
  tabs(key, opts, def){ const st=App.ui(key,{t:def}); return `<div class="tabs">${opts.map(([v,l])=>`<button class="${st.t===v?'on':''}" onclick="App.ui('${key}').t='${v}';App.refresh()">${l}</button>`).join('')}</div>`; },
  fakeQR(seed, size=120){ const n=25,c=size/n; let s=[...String(seed)].reduce((a,ch)=>a*31+ch.charCodeAt(0),7)%233280; const rnd=()=>(s=(s*9301+49297)%233280)/233280; let r='';
    const finder=(x,y)=>`<rect x="${x*c}" y="${y*c}" width="${7*c}" height="${7*c}" fill="#142D25"/><rect x="${(x+1)*c}" y="${(y+1)*c}" width="${5*c}" height="${5*c}" fill="#fff"/><rect x="${(x+2)*c}" y="${(y+2)*c}" width="${3*c}" height="${3*c}" fill="#142D25"/>`;
    for(let y=0;y<n;y++)for(let x=0;x<n;x++){ if((x<8&&y<8)||(x>16&&y<8)||(x<8&&y>16)) continue; if(rnd()>.52) r+=`<rect x="${x*c}" y="${y*c}" width="${c}" height="${c}" fill="#142D25"/>`; }
    return `<svg width="${size}" height="${size}" role="img" aria-label="رمز QR توضيحي">${r}${finder(0,0)}${finder(18,0)}${finder(0,18)}</svg>`; },
  barcode(code, w=160){ let x=0,r=''; [...String(code)].forEach((ch,i)=>{ const n=ch.charCodeAt(0); for(let k=0;k<4;k++){ const bw=((n>>k)&1)+1; if((i+k)%2===0) r+=`<rect x="${x}" y="0" width="${bw}" height="40" fill="#111"/>`; x+=bw+1; } }); return `<svg width="${w}" height="54" viewBox="0 0 ${x} 54" preserveAspectRatio="none"><rect width="${x}" height="54" fill="#fff"/>${r}<text x="${x/2}" y="52" font-size="9" text-anchor="middle" font-family="Inter">${esc(code)}</text></svg>`; },
  logo(sz=42, cls=''){ const l=S.settings.brand.logo; return `<div class="logo ${l?'has':''} ${cls}" style="width:${sz}px;height:${sz}px">${l?`<img src="${l}" alt="الشعار">`:`<span style="color:var(--gold)">${ORN(Math.round(sz*.6))}</span>`}</div>`; },
  shopName(){ return esc(S.settings.shopName) || 'اسم المحل'; },
  /* ضغط الصور داخل المتصفح (بديل مجاني عن Cloud Storage) */
  compress(file, maxKB=150, maxSide=480){ return new Promise((res,rej)=>{ if(!file) return rej(new Error('لا يوجد ملف')); if(!/^image\//.test(file.type)) return rej(new Error('الملف ليس صورة'));
    const img=new Image(); const url=URL.createObjectURL(file); img.onload=()=>{ let {width:w,height:h}=img; const k=Math.min(1,maxSide/Math.max(w,h)); w=Math.round(w*k); h=Math.round(h*k); const cv=document.createElement('canvas'); cv.width=w; cv.height=h; cv.getContext('2d').drawImage(img,0,0,w,h); URL.revokeObjectURL(url);
      let q=.82, out=cv.toDataURL('image/webp',q); while(out.length*0.75/1024>maxKB && q>.3){ q-=.12; out=cv.toDataURL('image/webp',q); } if(out.length*0.75/1024>maxKB) return rej(new Error('الصورة أكبر من الحد المسموح ('+maxKB+' KB) حتى بعد الضغط')); res({data:out, kb:Math.round(out.length*.75/1024)}); };
    img.onerror=()=>rej(new Error('تعذر قراءة الصورة')); img.src=url; }); },
  download(name, content, type='application/json'){ const a=document.createElement('a'); a.href=URL.createObjectURL(new Blob([content],{type})); a.download=name; a.click(); setTimeout(()=>URL.revokeObjectURL(a.href),2000); },
  csv(rows){ return '﻿'+rows.map(r=>r.map(c=>`"${String(c??'').replace(/"/g,'""')}"`).join(',')).join('\n'); },
  wa(text, phone=''){ const p=String(phone).replace(/\D/g,''); window.open('https://wa.me/'+p+'?text='+encodeURIComponent(text),'_blank','noopener'); UI.toast('فُتح واتساب — الإرسال يتم يدويًا من الموظف'); },
};

/* ---------- الموجّه والهيكل ---------- */
const ROUTES = [];
const route = r => ROUTES.push(r);
const U = {};
const App = {
  ui(key, def={}){ if(!U[key]) U[key]={...def}; return U[key]; },
  cur:null, params:{},
  match(hash){ const path=(hash||'').replace(/^#/,'')||'/welcome'; for(const r of ROUTES){ const ks=[]; const re=new RegExp('^'+r.path.replace(/:(\w+)/g,(_,k)=>{ks.push(k);return '([^/]+)';})+'$'); const m=path.match(re); if(m){ const p={}; ks.forEach((k,i)=>p[k]=decodeURIComponent(m[i+1])); return {r,p,path}; } } return null; },
  go(path){ location.hash = '#'+path; },
  start(){ Store.load(); App.sysScan(); setInterval(App.sysScan,60000); Pres.apply(); App.applyBrand(); window.addEventListener('hashchange',()=>App.render()); App.render(); Idle.start(); setInterval(()=>{ if(App.cur && App.cur.live) App.refresh(true); },30000); },
  /* فحوص آلية للنظام (المتأخرات) — معاملة ذرّية مثل أي عملية أخرى */
  sysScan(){ try{ if(D.tx(()=>D.scanOverdue())){ Store.save(); App.cur&&App.refresh(true); } }catch(e){ console.warn(e); } },
  applyBrand(){ const b=S.settings.brand, r=document.documentElement.style; r.setProperty('--primary',b.primary); r.setProperty('--gold',b.gold); document.title=(S.settings.shopName?S.settings.shopName+' — ':'')+'نظام إدارة محل العريس العُماني'; },
  render(){
    const m = App.match(location.hash) || App.match('#/dashboard');
    const me = Auth.me();
    if (!m.r.public && !me) { location.hash='#/login'; return; }
    if (me && me.status!=='ACTIVE'){ S.session=null; Store.save(); UI.toast('الحساب موقوف — تم تسجيل الخروج',true); location.hash='#/login'; return; }
    if (!m.r.public && m.r.perm && !Auth.can(m.r.perm)) { App.cur=m.r; App.params=m.p; App.shell(`<div class="card" style="max-width:560px;margin:40px auto">${UI.empty('ليست لديك صلاحية لفتح هذه الصفحة. الصلاحية المطلوبة: «'+[].concat(m.r.perm).map(k=>PERM_LABEL[k]||k).join('» أو «')+'»<br><br>في النظام الفعلي ترفض قواعد أمان Firestore القراءة أيضًا — إخفاء الصفحة ليس هو الحماية الوحيدة.','lock')}</div>`); return; }
    App.cur = m.r; App.params = m.p; App.path=m.path;
    if (m.r.bare) { document.body.innerHTML = `<div id="bare">${m.r.render(m.p)}</div>${App.overlays()}`; hydrate(); m.r.mount && m.r.mount(m.p); return; }
    App.shell(m.r.render(m.p)); m.r.mount && m.r.mount(m.p);
  },
  refresh(soft){ Pres.apply(); if(!App.cur) return; if(soft && document.activeElement && /INPUT|TEXTAREA|SELECT/.test(document.activeElement.tagName) && $('#modal.on')) return; const y=window.scrollY; const mm=$('#modal.on'); App.render(); window.scrollTo(0,y); if(mm && !soft){} },
  refreshKeepFocus(){ const a=document.activeElement; const id=a&&a.id, pos=a&&a.selectionStart; App.refresh(); if(id){ const el=document.getElementById(id); if(el){ el.focus(); try{el.setSelectionRange(pos,pos);}catch(e){} } } },
  overlays(){ return `<div class="modal" id="modal" onclick="if(event.target===this)UI.close()"></div><div class="scrim" id="scrim" onclick="Help.close()"></div><aside class="drawer" id="drawer" aria-label="كيف تعمل"></aside><div class="toast" id="toast"></div>`; },
  shell(content){
    const me=Auth.me(); const r=App.cur;
    const ORDER=['الرئيسية','المالك','المبيعات','الإيجار','المخزون','المصر والطابور','الولاء والهدايا','المالية','الصندوق','التقارير','الموظفون','الرقابة','النظام'];
    const groups=[]; ROUTES.filter(x=>x.nav && !x.public && (!x.perm||Auth.can(x.perm))).forEach(x=>{ let g=groups.find(g=>g.n===x.group); if(!g){g={n:x.group,items:[]};groups.push(g);} g.items.push(x); });
    groups.sort((a,b)=>ORDER.indexOf(a.n)-ORDER.indexOf(b.n));
    const pub=[['/queue/join','qr','الانضمام للطابور'],['/queue/track','clock','متابعة الدور'],['/loyalty/register','user','التسجيل في الولاء'],['/loyalty/card','star','بطاقة الولاء'],['/display/queue','tv','شاشة التلفاز']];
    const unread = Ntf.list(me).filter(n=>!Ntf.isRead(n,me)).length; if(App._unread!=null && unread>App._unread && Auth.can('owner.notifications.view') && typeof CPage!=='undefined') CPage.beep(); App._unread=unread;
    const day=Fin.curDay(); const dayB = !day? UI.badge('لم يُفتح يوم العمل','b-mute') : day.status==='OPEN'?UI.badge('المحل مفتوح','b-good'):day.status==='CLOSING_PENDING'?UI.badge('بانتظار اعتماد الإقفال','b-warn'):UI.badge('مُقفل','b-mute');
    const pill = k => k==='queue' ? S.queue.filter(q=>q.status==='WAITING').length : k==='approvals' ? S.approvals.filter(a=>a.status==='PENDING').length : 0;
    document.body.innerHTML = `
    <div class="demo"><span class="demo-dot"></span>نسخة عرض تجريبية · جميع البيانات توضيحية <a href="#/welcome">عن النظام</a></div>
    <div class="shell">
      <aside class="side">
        <div class="brand">${UI.logo(42)}<div><b>${UI.shopName()}</b><small>${S.settings.shopName?'نظام الإدارة':'يُضاف الاسم والشعار من الإعدادات'}</small></div></div>
        <nav class="nav">${groups.map(g=>{ const cur=g.items.some(x=>r&&r.key===x.key); const open=cur||Nav.isOpen(g.n); const cnt=sum(g.items,x=>pill(x.key));
          return `<button class="nav-g ${open?'open':''} ${cur?'cur':''}" onclick="Nav.toggle(this,'${g.n}')">${ic(GROUP_ICON[g.n]||'list',17)}<span>${g.n}</span>${cnt&&!open?`<span class="pill">${cnt}</span>`:''}<span class="chev">${ic('chev',14)}</span></button><div class="nav-items" ${open?'':'hidden'}>${g.items.map(x=>{const n=pill(x.key);return `<a href="#${x.path}" class="${r&&r.key===x.key?'on':''}" onclick="Nav.close()"><span>${x.title}</span>${n?`<span class="pill">${n}</span>`:''}</a>`;}).join('')}</div>`; }).join('')}
          <button class="nav-g ${Nav.isOpen('pub')?'open':''}" onclick="Nav.toggle(this,'pub')">${ic('phone',17)}<span>واجهات الزبون والمحل</span><span class="chev">${ic('chev',14)}</span></button><div class="nav-items" ${Nav.isOpen('pub')?'':'hidden'}>${pub.map(([p,i,t])=>`<a href="#${p}" target="_blank"><span>${t}</span>${ic('ext',12)}</a>`).join('')}</div></nav>
      </aside>
      <main>
        <header class="top">
          <button class="ibtn menu-btn" aria-label="القائمة" onclick="Nav.openDrawer()">${ic('menu')}</button>
          <div style="min-width:0"><h1>${r?r.title:''}</h1><div class="sub">${r&&r.sub?r.sub:''} ${Pres.on()?'':`<span class="route">${esc(App.path||'')}</span>`}</div></div>
          ${r&&r.help?`<button class="helpbtn" onclick="Help.open()" title="كيف تعمل هذه الشاشة؟">${ic('help',16)}<span class="t">كيف تعمل هذه الشاشة؟</span></button>`:'<span class="sp"></span>'}
          <span class="dayst">${dayB}</span>
          <button class="ibtn theme-btn" title="الوضع الداكن" onclick="App.theme()">${ic(document.documentElement.dataset.theme==='dark'?'sun':'moon')}</button>
          ${true?`<a class="ibtn" href="#${Auth.can('owner.notifications.view')?'/owner/notifications':'/notifications'}" title="الإشعارات">${ic('bell')}${unread?`<span class="dot">${unread}</span>`:''}</a>`:''}
          <div class="user" onclick="App.userMenu()"><div class="av">${esc(me.name[0])}</div><div><b style="font-size:13px">${esc(me.name)}</b><small>${Auth.roleOf(me).n}${Pres.on()?'':' · '+me.role}</small></div></div>
        </header>
        <div id="view">${content}</div>
      </main>
    </div><div class="nav-scrim" onclick="Nav.close()"></div>${App.overlays()}`;
    document.body.classList.remove('nav-open'); hydrate();
  },
  theme(){ const h=document.documentElement; h.dataset.theme = h.dataset.theme==='dark'?'light':'dark'; LS.setItem('ogs-theme',h.dataset.theme); App.refresh(); },
  userMenu(){ const me=Auth.me(); UI.modal(UI.mh('الحساب الحالي', esc(me.email))+`<div class="mb2"><dl class="kv"><dt>الاسم</dt><dd>${esc(me.name)}</dd><dt>الدور</dt><dd>${Auth.roleOf(me).n}</dd><dt>الصلاحيات</dt><dd class="num">${Auth.perms(me).size} من ${ALL_PERMS.length}</dd>${Pres.on()?'':`<dt>معرّف الجهاز</dt><dd class="mono small">${esc(S.session.deviceId)}</dd>`}<dt>تسجيل خروج تلقائي</dt><dd>بعد ${S.settings.inactivityMinutes} دقيقة خمول</dd></dl>
    ${UI.note('للتجربة: سجّل خروجًا ثم ادخل بدور آخر لترى كيف تتغير القوائم والأزرار حسب صلاحيات كل موظف.')}
    <div class="row wrap mt" style="gap:8px"><button class="btn sm" onclick="Pres.toggle()">${ic('settings',14)}${Pres.on()?'إظهار التفاصيل التقنية (للمطوّرين)':'إخفاء التفاصيل التقنية'}</button><button class="btn sm" onclick="UI.confirm('إعادة ضبط البيانات التجريبية','سيتم حذف كل ما أدخلته والعودة للبيانات التوضيحية الأصلية.','إعادة الضبط',Store.reset,true)">${ic('refresh',14)}إعادة ضبط البيانات التجريبية</button></div></div>
    <div class="mf"><button class="btn" onclick="UI.close();App.theme()">${ic(document.documentElement.dataset.theme==='dark'?'sun':'moon',16)}${document.documentElement.dataset.theme==='dark'?'الوضع الفاتح':'الوضع الداكن'}</button><a class="btn" href="#/attendance" onclick="UI.close()">${ic('clock',16)}الحضور</a><button class="btn pri" onclick="UI.close();Auth.logout()">${ic('logout',16)}تسجيل الخروج</button></div>`); },
};
Auth.logout = function(reason){ if(S.session){ D.log('AUTH_LOGOUT','user',S.session.uid, reason||''); } S.session=null; Store.save(); location.hash='#/login'; if(reason) setTimeout(()=>UI.toast(reason,true),100); };

/* قراءة الإشعارات: حالة القراءة منفصلة عن محتوى الإشعار الثابت */
const Ntf = {
  vis(n, u=Auth.me()){ if(!u) return false; if(n.recipientUserId) return n.recipientUserId===u.id; const r=n.recipientRole; if(r==='ALL') return true; if(r==='OWNER') return u.role==='SUPER_ADMIN'||Auth.can('owner.notifications.view',u); if(r==='MANAGERS') return Auth.can('register.variance.approve',u); return false; },
  list(u=Auth.me()){ return S.notifications.filter(n=>Ntf.vis(n,u)); },
  isRead(n, u=Auth.me()){ return !!S.notificationReadStates[n.id+'|'+u.id]; },
  mark(id){ const u=Auth.me(); const n=S.notifications.find(x=>x.id===id)||ERR('غير موجود'); if(!Ntf.vis(n,u)) ERR('غير مصرح'); if(n.recipientRole==='OWNER') Auth.need('owner.notifications.read'); S.notificationReadStates[id+'|'+u.id]=Core.now(); },
  markAll(ids){ const u=Auth.me(); ids.forEach(id=>{ const n=S.notifications.find(x=>x.id===id); if(n && !(n.recipientRole==='OWNER' && !Auth.can('owner.notifications.read'))) S.notificationReadStates[id+'|'+u.id]=Core.now(); }); },
};

/* القائمة الجانبية: مجموعات قابلة للطي + درج للجوال */
const GROUP_ICON = {'الرئيسية':'dash','المالك':'store','المبيعات':'cart','الإيجار':'shirt','المخزون':'boxes','المصر والطابور':'scissors','الولاء والهدايا':'star','المالية':'wallet','الصندوق':'cash','التقارير':'chart','الموظفون':'users','الرقابة':'shield','النظام':'settings'};
const Nav = {
  set(){ try{ return new Set(JSON.parse(LS.getItem('ogs-nav')||'["الرئيسية"]')); }catch(e){ return new Set(['الرئيسية']); } },
  isOpen(n){ return Nav.set().has(n); },
  toggle(btn, n){ const st=Nav.set(); const items=btn.nextElementSibling; const open=items.hasAttribute('hidden'); if(open){ items.removeAttribute('hidden'); st.add(n); } else { items.setAttribute('hidden',''); st.delete(n); } btn.classList.toggle('open',open); LS.setItem('ogs-nav',JSON.stringify([...st])); },
  openDrawer(){ document.body.classList.add('nav-open'); },
  close(){ document.body.classList.remove('nav-open'); },
};

/* خروج تلقائي عند الخمول */
const Idle = { last:Date.now(), start(){ ['click','keydown','mousemove','touchstart'].forEach(e=>window.addEventListener(e,()=>Idle.last=Date.now(),{passive:true})); setInterval(()=>{ if(S.session && App.cur && !App.cur.public && Date.now()-Idle.last > S.settings.inactivityMinutes*60000) Auth.logout('تم تسجيل الخروج تلقائيًا بسبب عدم النشاط'); },20000); } };

/* ---------- وضع العرض: يُخفي التفاصيل التقنية عن الزبون (مسارات، أكواد صلاحيات، أسماء مجموعات) ---------- */
const Pres = {
  on(){ return LS.getItem('ogs-tech')!=='1'; },
  toggle(){ LS.setItem('ogs-tech', Pres.on()?'1':'0'); UI.close(); App.refresh(); UI.toast(Pres.on()?'أُخفيت التفاصيل التقنية':'تظهر التفاصيل التقنية للمطوّرين'); },
  apply(){ document.body.classList.toggle('pres', Pres.on()); },
  /* استبدال أكواد الصلاحيات داخل النصوص بأسمائها العربية */
  txt(s){ return Pres.on() ? String(s).replace(/<code>([\w.]+)<\/code>/g,(m,k)=>PERM_LABEL[k]?'«'+PERM_LABEL[k]+'»':m) : s; },
};
const KEY_AR = {delta:'التغيير',pid:'المنتج',v:'المبلغ',m:'طريقة الدفع',recId:'السجل',field:'الحقل',value:'القيمة',variance:'الفروقات',qty:'الكمية',in:'وقت الحضور',out:'وقت الانصراف',cash:'النقد',card:'البطاقة',bank:'التحويل',allow:'منح',deny:'منع'};
/* عرض القيم بشكل مقروء بدل JSON */
const fmtVal = (o, k) => { if(o==null||o==='') return '—'; if(typeof o==='object') return Object.entries(o).map(([kk,v])=>`${KEY_AR[kk]||kk}: ${fmtVal(v,kk)}`).join(' · ');
  if(k==='pid') return esc((S.products.find(p=>p.id===o)||{}).nameAr||o); if(k==='m') return PAY_METHODS[o]||o; if(['v','cash','card','bank'].includes(k)) return omr(o)+' ر.ع';
  if(k==='field') return ({in:'الحضور',out:'الانصراف'})[o]||o; if(['value','in','out'].includes(k) && /^\d{4}-/.test(o)) return Core.dt(o); if(k==='delta') return (o>0?'+':'')+o; return esc(o); };

/* ---------- لوحة «كيف تعمل» ---------- */
const Help = {
  open(){ const r=App.cur; if(!r||!r.help) return; const h=r.help; const d=$('#drawer');
    d.innerHTML = `<div class="dh"><span style="position:absolute;inset-inline-end:-30px;top:-30px;opacity:.15;color:var(--gold)">${ORN(140)}</span><small>كيف تعمل هذه الشاشة</small><h3 style="margin:4px 0 0;font-size:18px">${r.title}</h3><div style="color:#CFC8B6;font-size:12.5px;margin-top:6px">${h.what||''}</div><button class="ibtn" style="position:absolute;top:14px;inset-inline-end:14px;background:transparent;border-color:rgba(255,255,255,.2);color:#fff" onclick="Help.close()">${ic('x',16)}</button></div>
    <div class="db">
      ${h.steps?`<h4>خطوات العمل</h4><ol>${h.steps.map(s=>`<li>${Pres.txt(s)}</li>`).join('')}</ol>`:''}
      ${h.rules?`<h4>ما يضمنه النظام</h4><ul>${h.rules.map(s=>`<li>${Pres.txt(s)}</li>`).join('')}</ul>`:''}
      ${h.perms?`<h4>من يستطيع استخدامها</h4><div class="row wrap" style="gap:6px">${h.perms.map(p=>Pres.on()?`<span class="badge b-mute">${esc(PERM_LABEL[p]||p)}</span>`:`<code title="${esc(PERM_LABEL[p]||'')}">${p}</code>`).join('')}</div><div class="faint small" style="margin-top:6px">يحدد المالك لكل موظف هذه الصلاحيات من شاشة «الصلاحيات الدقيقة».</div>`:''}
      ${h.limits?`<h4>ملاحظات</h4><ul>${h.limits.map(s=>`<li>${Pres.txt(s)}</li>`).join('')}</ul>`:''}
      ${h.try?`<h4>جرّب الآن</h4><ul>${h.try.map(s=>`<li>${Pres.txt(s)}</li>`).join('')}</ul>`:''}
      ${h.data&&!Pres.on()?`<h4>أين تُحفظ البيانات (Firestore)</h4><div class="row wrap" style="gap:6px">${h.data.map(p=>`<code>${p}</code>`).join('')}</div>`:''}
    </div>`;
    hydrate(d); d.classList.add('on'); $('#scrim').classList.add('on'); },
  close(){ $('#drawer').classList.remove('on'); $('#scrim').classList.remove('on'); },
};
document.addEventListener('keydown', e=>{ if(e.key==='Escape'){ UI.close(); Help.close(); } });
if (LS.getItem('ogs-theme')) document.documentElement.dataset.theme = LS.getItem('ogs-theme');
