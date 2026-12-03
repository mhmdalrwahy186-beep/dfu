/* =====================================================================
   طبقة العمليات (Domain) — كل عملية تتحقق من: الهوية، الصلاحية، حالة
   يوم العمل، صحة المدخلات، الانتقالات المسموحة، ومنع التكرار.
   في النظام الفعلي تُنفّذ هذه القيود عبر Firestore Transactions +
   Security Rules (getAfter) أو أدوات Admin SDK محلية موثوقة.
   ===================================================================== */
'use strict';
const ERR = m => { throw new Error(m); };
const PRIV_ROLES = ['SUPER_ADMIN','MANAGER','ACCOUNTANT'];

const APPROVAL_TYPES = {
  SALE_CANCEL:      {n:'إلغاء فاتورة مبيعات', perm:'sales.cancel.approve', req:'sales.cancel.request', inv:true},
  RENTAL_CANCEL:    {n:'إلغاء حجز إيجار', perm:'rentals.reservations.cancel.approve', req:'rentals.reservations.cancel.request', inv:true},
  PAYMENT_REFUND:   {n:'استرداد مبلغ', perm:'payments.refund.approve', req:'payments.refund.request'},
  INVENTORY_ADJUST: {n:'تعديل كمية مخزون', perm:'inventory.adjust.approve', req:'inventory.adjust.request'},
  CLOSING_VARIANCE: {n:'فرق في الإقفال اليومي', perm:'register.variance.approve', req:'register.close'},
  DAY_REOPEN:       {n:'إعادة فتح يوم مُقفل', perm:'register.variance.approve', req:'register.reopen'},
  LOYALTY_REVERSE:  {n:'عكس ختم ولاء', perm:'loyalty.reverse.approve', req:'loyalty.reverse.request'},
  ATTENDANCE_CORRECT:{n:'تصحيح حضور', perm:'attendance.correct.approve', req:'attendance.correct.request'},
  GIFTCARD_CANCEL:  {n:'إلغاء بطاقة هدية', perm:'sales.cancel.approve', req:'giftcards.cancel.request'},
  EXPENSE_APPROVAL: {n:'مصروف كبير', perm:'finance.expenses.edit', req:'finance.expenses.create'},
  SALARY_ADJUST:    {n:'تعديل راتب', perm:'finance.salaries.manage', req:'finance.salaries.view'},
};
/* وصف مقروء للعنصر المرتبط بالطلب بدل المعرّف الداخلي */
const refLabel = a => ({INVENTORY_ADJUST:()=>(S.products.find(p=>p.id===a.ref)||{}).nameAr, LOYALTY_REVERSE:()=>{ const st=S.loyaltyStamps.find(x=>x.id===a.ref); return st?'ختم '+st.n+' · '+st.card:null; }, ATTENDANCE_CORRECT:()=>{ const r=S.attendance.find(x=>x.id===a.ref); return r?'حضور '+Auth.name(r.uid)+' · '+r.day:null; }, DAY_REOPEN:()=>'يوم العمل '+String(a.ref).split('_')[0], SALARY_ADJUST:()=>{ const s=S.salaries.find(x=>x.id===a.ref); return s?'راتب '+Auth.name(s.uid)+' · '+s.month:null; }, CLOSING_VARIANCE:()=>'إقفال '+String(a.ref).replace('CLS-','')}[a.type]||(()=>null))() || a.ref;
const EXPENSE_APPROVAL_LIMIT = 100000; // 100.000 ر.ع
const RENT_ACTIVE = ['RESERVED','READY_FOR_PICKUP','RENTED','PARTIALLY_RETURNED','OVERDUE'];
const RENT_ST = {RESERVED:['محجوز','b-info'],READY_FOR_PICKUP:['جاهز للاستلام','b-info'],RENTED:['مؤجَّر (لدى العميل)','b-warn'],PARTIALLY_RETURNED:['إرجاع جزئي','b-warn'],RETURNED:['مُرجع','b-good'],OVERDUE:['متأخر','b-bad'],CANCELLED:['ملغى','b-mute']};

/* فئات إشعارات المالك */
const NCAT = {SALES:'المبيعات',RENTALS:'الإيجار',MUSSAR:'المصر',LOYALTY:'الولاء',FINANCE:'المالية',REPORTS:'التقارير',EMPLOYEES:'الموظفون',INVENTORY:'المخزون',SECURITY:'الأمان',APPROVALS:'الموافقات',DAILY_CLOSING:'الإقفال اليومي'};
/* أحداث إشعارات المالك الإلزامية — لا يمكن لأي موظف تعطيلها */
const EVT = {
  SALE_INVOICE:{c:'SALES',ar:'فاتورة مبيعات جديدة',en:'New sales invoice'},
  RENTAL_RESERVATION_CREATED:{c:'RENTALS',ar:'حجز إيجار جديد وفاتورة إيجار',en:'New rental reservation & invoice'},
  RENTAL_RESERVATION_MODIFIED:{c:'RENTALS',ar:'تعديل حجز إيجار',en:'Rental reservation modified'},
  RENTAL_RESERVATION_CANCELLED:{c:'RENTALS',ar:'إلغاء حجز إيجار',en:'Rental reservation cancelled',p:'high'},
  RENTAL_DELIVERED:{c:'RENTALS',ar:'تسليم قطع إيجار',en:'Rental items delivered'},
  RENTAL_RETURNED:{c:'RENTALS',ar:'إرجاع قطع إيجار',en:'Rental items returned'},
  RENTAL_OVERDUE:{c:'RENTALS',ar:'قطع إيجار متأخرة',en:'Overdue rental',p:'high'},
  MUSSAR_INVOICE:{c:'MUSSAR',ar:'فاتورة خدمة مصر',en:'Mussar service invoice'},
  FREE_MUSSAR_INVOICE:{c:'MUSSAR',ar:'خدمة مصر مجانية (مكافأة ولاء)',en:'Free Mussar loyalty service'},
  EXPENSE_CREATED:{c:'FINANCE',ar:'مصروف جديد',en:'New expense'},
  DEBT_CREATED:{c:'FINANCE',ar:'دين مستحق جديد',en:'New outstanding debt'},
  DEBT_PAYMENT:{c:'FINANCE',ar:'تحصيل دين',en:'Debt payment received'},
  REFUND_RECORDED:{c:'FINANCE',ar:'تسجيل استرداد',en:'Refund recorded',p:'high'},
  CANCEL_REQUESTED:{c:'APPROVALS',ar:'طلب إلغاء فاتورة',en:'Invoice cancellation requested',p:'high'},
  CANCEL_APPROVED:{c:'APPROVALS',ar:'اعتماد إلغاء فاتورة',en:'Invoice cancellation approved',p:'high'},
  CANCEL_REJECTED:{c:'APPROVALS',ar:'رفض إلغاء فاتورة',en:'Invoice cancellation rejected'},
  LOYALTY_REVERSAL:{c:'LOYALTY',ar:'عكس ختم ولاء',en:'Loyalty stamp reversal',p:'high'},
  LOYALTY_REDEEMED:{c:'LOYALTY',ar:'استبدال مكافأة ولاء',en:'Loyalty reward redeemed'},
  GIFTCARD_ISSUED:{c:'FINANCE',ar:'إصدار بطاقة هدية',en:'Gift card issued'},
  GIFTCARD_REDEEMED:{c:'FINANCE',ar:'استخدام بطاقة هدية',en:'Gift card redeemed'},
  SALARY_PAID:{c:'EMPLOYEES',ar:'تسجيل دفع راتب',en:'Salary payment recorded'},
  COMMISSION_PAID:{c:'EMPLOYEES',ar:'تسجيل دفع عمولة',en:'Commission payment recorded'},
  DAY_OPENED:{c:'DAILY_CLOSING',ar:'فتح يوم العمل',en:'Daily shop opening'},
  DAY_CLOSED:{c:'DAILY_CLOSING',ar:'تقرير الإقفال اليومي',en:'Daily financial closing',p:'high'},
  VARIANCE_DETECTED:{c:'DAILY_CLOSING',ar:'فرق مالي في الإقفال',en:'Financial variance detected',p:'high'},
  DAY_REOPENED:{c:'DAILY_CLOSING',ar:'إعادة فتح يوم مُقفل',en:'Closed business day reopened',p:'high'},
  INVENTORY_ADJUSTED:{c:'INVENTORY',ar:'تعديل مخزون معتمد',en:'Inventory adjustment'},
  REPORT_GENERATED:{c:'REPORTS',ar:'تقرير جديد',en:'New report'},
  NEW_DEVICE:{c:'SECURITY',ar:'دخول من جهاز إداري جديد',en:'New administrative device',p:'high'},
  PERMISSION_CHANGED:{c:'SECURITY',ar:'تغيير صلاحيات موظف',en:'Employee permission changed',p:'high'},
};
const REPORT_TYPES = {FINANCIAL:{n:'مالي',notice:'تقرير مالي جديد'},SALES:{n:'مبيعات',notice:'تقرير مبيعات جديد'},RENTAL:{n:'إيجار',notice:'تقرير إيجار جديد'},INVENTORY:{n:'مخزون',notice:'تقرير مخزون جديد'},EMPLOYEE:{n:'موظفين',notice:'تقرير موظفين جديد'},ATTENDANCE:{n:'حضور',notice:'تقرير حضور جديد'},LOYALTY:{n:'ولاء',notice:'تقرير ولاء جديد'},CONTROL:{n:'رقابة',notice:'تقرير رقابي جديد'}};

/* محاكاة قواعد أمان Firestore عند الإيداع (getAfter): كل سجل جديد من هذه المجموعات
   يجب أن يُرافقه إشعار مالك بمعرّف حتمي، وإلا تُرفض المعاملة كاملة */
const Rules = {
  map:{ sales:[x=>x.no,x=>'SALE_INVOICE:'+x.no], rentals:[x=>x.no,x=>'RENTAL_RESERVATION_CREATED:'+x.no], services:[x=>x.id,x=>(x.free?'FREE_MUSSAR_INVOICE:':'MUSSAR_INVOICE:')+x.id],
    reportArchive:[x=>x.id,x=>'REPORT_GENERATED:'+x.id], expenses:[x=>x.id,x=>'EXPENSE_CREATED:'+x.id], refunds:[x=>x.id,x=>'REFUND_RECORDED:'+x.id], debtCollections:[x=>x.id,x=>'DEBT_PAYMENT:'+x.id],
    giftCards:[x=>x.code,x=>'GIFTCARD_ISSUED:'+x.code], loyaltyRedemptions:[x=>x.id,x=>'LOYALTY_REDEEMED:'+x.id], businessDays:[x=>x.id,x=>'DAY_OPENED:'+x.id],
    dailyClosings:[x=>x.id+'|'+x.status,x=>(x.status==='FINAL'?'DAY_CLOSED:':x.status==='PENDING_APPROVAL'?'VARIANCE_DETECTED:':'SKIP:')+x.id] },
  ids(){ const o={}; for(const k in Rules.map) o[k]=new Set((S[k]||[]).map(Rules.map[k][0])); o._n=new Map(S.notifications.filter(n=>n.mandatory).map(n=>[n.id,JSON.stringify(n)])); return o; },
  verify(b){ for(const k in Rules.map){ (S[k]||[]).forEach(x=>{ if(b[k].has(Rules.map[k][0](x))) return; const nid=Rules.map[k][1](x); if(nid.startsWith('SKIP:')) return; if(!S.notifications.some(n=>n.id===nid)) ERR('مرفوض من قواعد الأمان: سجل جديد في '+k+' بلا إشعار المالك الإلزامي ('+nid+')'); }); }
    b._n.forEach((json,id)=>{ const n=S.notifications.find(x=>x.id===id); if(!n) ERR('مرفوض من قواعد الأمان: لا يمكن حذف إشعار مالك'); if(JSON.stringify(n)!==json) ERR('مرفوض من قواعد الأمان: محتوى إشعار المالك غير قابل للتعديل'); }); },
};

/* ---------------- المحاسبة ---------------- */
const Fin = {
  curDay(){ return S.businessDays[S.businessDays.length-1] || null; },
  openDay(){ const d=Fin.curDay(); return d && d.status==='OPEN' ? d : null; },
  /* إحصاءات يوم محسوبة من السجلات الفعلية */
  compute(date){
    const sales = S.sales.filter(s=>s.day===date && s.status==='FINAL');
    const rentals = S.rentals.filter(r=>r.day===date && r.status!=='CANCELLED');
    const svcs = S.services.filter(s=>s.day===date);
    const pays = S.payments.filter(p=>p.day===date);
    const exps = S.expenses.filter(e=>e.day===date && e.status==='RECORDED');
    const by = m => sum(pays.filter(p=>p.m===m), p=>p.v);
    const retail = sum(sales, s=>s.sub-s.discount);
    const cogsKnown = sum(sales, s=>sum(s.lines, l=>l.cost==null?0:l.cost*l.q));
    const cogsMissing = sales.some(s=>s.lines.some(l=>l.cost==null));
    const rent = sum(rentals, r=>r.charges) + sum(S.rentals.filter(r=>r.returnDay===date), r=>r.damageFee||0);
    const mus = sum(svcs.filter(s=>!s.free), s=>s.price);
    const exp = sum(exps, e=>e.v);
    return {date, retail, rent, mus, revenue:retail+rent+mus, cogs:cogsKnown, cogsMissing,
      cash:by('CASH'), card:by('CARD_POS'), bank:by('BANK_TRANSFER'), giftUsed:sum(pays.filter(p=>p.m==='GIFT_CARD'),p=>p.amount),
      exp, cashExp:sum(exps.filter(e=>e.m==='CASH'),e=>e.v),
      paidSvc:svcs.filter(s=>!s.free).length, freeSvc:svcs.filter(s=>s.free).length,
      gross:retail+rent+mus-cogsKnown, net:retail+rent+mus-cogsKnown-exp,
      salesCount:sales.length, rentalsCount:rentals.length,
      newDebt: sum(S.receivables.filter(r=>r.day===date), r=>r.orig),
      collected: sum(pays.filter(p=>p.refType==='DEBT'), p=>p.v),
      deposits: sum(pays.filter(p=>p.refType==='RENTAL'), p=>p.depositPart||0) + sum(pays.filter(p=>p.refType==='DEPOSIT_REFUND'), p=>p.v),
      giftIssued: sum(pays.filter(p=>p.refType==='GIFTCARD_ISSUE'), p=>p.v),
    };
  },
  stats(date){ const live = S.businessDays.some(d=>d.date===date); if(live) return Fin.compute(date); const h=S.dailyStatistics.find(x=>x.date===date); return h ? {...h, revenue:h.retail+h.rent+h.mus, exp:h.exp, net:null, gross:null} : {date, retail:0,rent:0,mus:0,revenue:0,cash:0,card:0,bank:0,exp:0,paidSvc:0,freeSvc:0}; },
  series(n, end=Core.today()){ return Array.from({length:n},(_,i)=>Fin.stats(Core.addDays(end,i-n+1))); },
  expected(day){
    const st = Fin.compute(day.date);
    const mv = S.cashMovements.filter(c=>c.day===day.date);
    const add = sum(mv.filter(c=>c.type==='ADD'),c=>c.v), wd = sum(mv.filter(c=>c.type==='WITHDRAW'),c=>c.v);
    return { cash: day.opening + st.cash + add - wd - st.cashExp, card: st.card, bank: st.bank, add, wd, st };
  },
  outstanding(){ return sum(S.receivables.filter(r=>r.status==='OPEN'), r=>r.orig-r.paid); },
  giftLiability(){ return sum(S.giftCards.filter(g=>g.status==='ACTIVE'), g=>g.balance); },
  depositsHeld(){ return sum(S.rentals.filter(r=>RENT_ACTIVE.includes(r.status)), r=>r.depositHeld); },
};

/* ---------------- العمليات ---------------- */
const D = {
  me(){ return Auth.me() || ERR('يجب تسجيل الدخول'); },
  log(action, entity, id, detail='', extra={}){ const me=Auth.me(); S.audit.unshift({id:Core.uid('aud'), ts:Core.now(), uid:me?me.id:'anon', name:me?me.name:'زبون (هوية مجهولة)', action, entity, entityId:id, detail, device:S.session?S.session.deviceId:'', ...extra}); if(S.audit.length>600) S.audit.length=600; },
  /* إشعار للموظفين (طلبات الموافقة، المخزون المنخفض…) */
  notify(to, title, body, link='', kind='info', dedupe=null){ const id=dedupe||Core.uid('ntf'); if(S.notifications.some(n=>n.id===id)) return; const role=['OWNER','MANAGERS','ALL'].includes(to);
    S.notifications.unshift({id, recipientRole:role?to:null, recipientUserId:role?null:to, category:({approval:'APPROVALS',closing:'DAILY_CLOSING',security:'SECURITY',stock:'INVENTORY',loyalty:'LOYALTY'})[kind]||'FINANCE', eventType:'STAFF_'+String(kind).toUpperCase(), titleAr:title, titleEn:'', messageAr:body, messageEn:'', link, createdAt:Core.now(), priority:'normal', deliveryStatus:'IN_APP', idempotencyKey:id}); },
  /* إشعار المالك الإلزامي — معرّف حتمي (نوع الحدث:المعرّف) يمنع التكرار، ويُسجَّل معه نشاط المالك */
  own(evt, entityId, {msg='', link='', entityType='', invoiceNumber=null, reportId=null, data=null, priority}={}){
    const E=EVT[evt]||ERR('نوع إشعار غير معروف: '+evt); const id=evt+':'+entityId; if(D._req) D._req.push(id);
    if(S.notifications.some(n=>n.id===id)) return S.notifications.find(n=>n.id===id);
    const me=Auth.me(); const title=(data&&data.titleOverride)||E.ar;
    const n={id, recipientUserId:null, recipientRole:'OWNER', category:E.c, eventType:evt, titleAr:title, titleEn:E.en, messageAr:msg, messageEn:'', entityType, entityId:String(entityId), invoiceNumber, reportId, employeeId:me?me.id:'system', employeeName:me?me.name:'النظام (آلي)', createdAt:Core.now(), priority:priority||E.p||'normal', idempotencyKey:id, deliveryStatus: S.integrations.fcmLocal&&S.integrations.fcmLocal.status==='ENABLED'?'QUEUED_LOCAL_SENDER':'IN_APP', link, data, mandatory:true};
    S.notifications.unshift(n);
    if(n.deliveryStatus==='QUEUED_LOCAL_SENDER') S.notificationOutbox=(S.notificationOutbox||[]).concat([{id, status:'PENDING', createdAt:n.createdAt}]);
    S.ownerActivity.unshift({id, ts:n.createdAt, evt, title, employeeName:n.employeeName, ref:invoiceNumber||reportId||String(entityId), link, status:(data&&data.status)||'RECORDED'}); if(S.ownerActivity.length>800) S.ownerActivity.length=800;
    return n; },
  /* بيانات الفاتورة التي تُرفق بإشعار المالك */
  invData(kind, x){ const ref=x.no||x.id; const pays=S.payments.filter(p=>p.ref===ref && ['SALE','RENTAL','SERVICE','DEBT','REFUND','DEPOSIT_REFUND'].includes(p.refType)); const methods={}; pays.forEach(p=>{ methods[p.m]=(methods[p.m]||0)+p.amount; });
    const rcv=S.receivables.find(r=>r.ref===ref && r.status!=='CANCELLED'); const out=rcv?rcv.orig-rcv.paid:0; const cu=x.customerId?(S.customers.find(c=>c.id===x.customerId)||{}).name:null;
    const base={invoiceType:kind, invoiceNumber:ref, customer:cu||x.customerName||'عميل نقدي', received:sum(pays,p=>p.amount), outstanding:out, methods, employee:Auth.name(x.createdBy||x.uid), createdAt:x.ts||x.end, docId:ref};
    if(kind==='SALES') return {...base, total:x.total, status:x.status};
    if(kind==='RENTAL') return {...base, total:x.charges, deposit:x.deposit, status:x.status, items:x.items.map(i=>i.name+' ('+i.code+')'), pickup:x.from, ret:x.to};
    return {...base, total:x.price, status:'COMPLETED', stylist:Auth.name(x.stylist), ticket:x.ticket||'—', free:x.free, loyalty:x.free?'استبدال مكافأة (مجانية)':x.stamped?'أُضيف ختم ولاء':'بدون ولاء'}; },
  /* معاملة ذرّية + فحص يحاكي Security Rules/getAfter: لا تُحفظ العملية إلا إذا وُجد إشعار المالك الإلزامي لكل سجل جديد */
  tx(fn){ const snap=JSON.stringify(S); const before=Rules.ids(); D._req=[]; try{ const r=fn(); Rules.verify(before); D._req.forEach(id=>{ if(!S.notifications.some(n=>n.id===id)) ERR('لم يُسجَّل إشعار المالك — أُلغيت العملية'); }); return r; }catch(e){ const sess=S.session; S=JSON.parse(snap); S.session=sess; throw e; } finally { D._req=null; } },
  deleteNotification(){ ERR('إشعارات المالك سجلات دائمة — لا يمكن حذفها من أي مستخدم (القاعدة: allow delete: if false)'); },
  needOpen(){ return Fin.openDay() || ERR('يجب فتح يوم العمل أولًا (الصندوق مُقفل أو بانتظار اعتماد الإقفال)'); },
  idem(key, fn){ if(key && S.idem[key]) return S.idem[key]; const r=fn(); if(key) S.idem[key]=r; return r; },
  int(v, label){ if(!Number.isInteger(v) || v<0) ERR('قيمة غير صحيحة: '+label); return v; },

  /* ===== الدخول والأجهزة ===== */
  login(uid){
    const u=S.users.find(x=>x.id===uid) || ERR('المستخدم غير موجود');
    if(u.status==='SUSPENDED') ERR('هذا الحساب موقوف من قبل الإدارة');
    if(u.status==='INVITED') ERR('الحساب لم يُفعّل بعد (بانتظار قبول الدعوة)');
    let dev=LS.getItem('ogs-device'); if(!dev){ dev='dev-'+Math.random().toString(36).slice(2,10); LS.setItem('ogs-device',dev); }
    S.session={uid, deviceId:dev, at:Core.now()};
    const ua=navigator.userAgent; const browser=/Edg\//.test(ua)?'Edge':/Chrome\//.test(ua)?'Chrome':/Safari\//.test(ua)?'Safari':/Firefox\//.test(ua)?'Firefox':'متصفح'; const os=/iPhone|iPad/.test(ua)?'iOS':/Android/.test(ua)?'Android':/Mac/.test(ua)?'macOS':/Windows/.test(ua)?'Windows':/Linux/.test(ua)?'Linux':'—';
    const type=/Mobi|iPhone|Android/.test(ua)?'جوال':'كمبيوتر';
    S.securityEvents.unshift({id:Core.uid('sec'), ts:Core.now(), uid, type:'LOGIN', device:dev, browser, os});
    if(PRIV_ROLES.includes(u.role) && !S.devices.some(d=>d.uid===uid && d.deviceId===dev)){
      S.devices.push({uid, deviceId:dev, browser, os, type, first:Core.now(), last:Core.now(), trusted:false});
      const ev={id:Core.uid('sec'), ts:Core.now(), uid, type:'NEW_DEVICE', device:dev, browser, os}; S.securityEvents.unshift(ev);
      D.own('NEW_DEVICE', uid+'-'+dev, {msg:`${u.name} · ${browser} على ${os} (${type}) — معلومات يرسلها المتصفح وليست إثبات هوية`, link:'/security', entityType:'userDevice', data:{status:'UNRECOGNIZED'}});
    } else { const d=S.devices.find(d=>d.uid===uid && d.deviceId===dev); if(d) d.last=Core.now(); }
    D.log('AUTH_LOGIN','user',uid, browser+' · '+os);
  },
  /* ===== يوم العمل ===== */
  openDay(opening, note='', date=Core.today()){
    const me=D.me(); Auth.need('register.open'); D.int(opening,'رصيد الافتتاح');
    const cur=Fin.curDay(); if(cur && cur.status!=='CLOSED') ERR('يوجد يوم عمل مفتوح بالفعل لهذا الصندوق ('+cur.date+')');
    if(S.businessDays.some(d=>d.date===date && d.register==='MAIN')) ERR('يوم العمل '+date+' فُتح سابقًا. لإعادة فتحه استخدم طلب «إعادة فتح يوم» بموافقة الإدارة.');
    const d={id:date+'_MAIN', date, register:'MAIN', status:'OPEN', opening, note, openedBy:me.id, openedAt:Core.now()};
    S.businessDays.push(d); D.log('DAY_OPEN','businessDay',d.id,'رصيد افتتاح '+omr(opening));
    D.own('DAY_OPENED', d.id, {msg:`يوم العمل ${date} · رصيد الافتتاح ${omr(opening)} ر.ع · ${me.name}`, link:'/register/history', entityType:'businessDay', data:{status:'OPEN'}});
    return d;
  },
  /* ===== المبيعات ===== */
  createSale({customerId, lines, discount=0, payments, idem}){
    return D.idem(idem, ()=>{
      const me=D.me(); Auth.need('sales.create'); const day=D.needOpen();
      if(!lines||!lines.length) ERR('السلة فارغة');
      const L = lines.map(l=>{ const p=S.products.find(x=>x.id===l.pid)||ERR('منتج غير موجود'); if(!p.active) ERR('المنتج مؤرشف: '+p.nameAr);
        if(!Number.isInteger(l.q)||l.q<1) ERR('كمية غير صحيحة'); if(l.q>p.qty) ERR('المخزون غير كافٍ: '+p.nameAr+' (المتاح '+p.qty+')');
        const price = l.price==null ? p.price : l.price; if(price!==p.price) Auth.need('sales.price.override'); D.int(price,'السعر');
        return {pid:p.id, name:p.nameAr, nameEn:p.nameEn, q:l.q, price, cost:p.cost}; });
      const sub=sum(L,l=>l.price*l.q); D.int(discount,'الخصم'); if(discount>0) Auth.need('sales.discount.apply'); if(discount>sub) ERR('الخصم أكبر من المجموع');
      const vat = S.settings.vat.status==='REGISTERED' ? Math.round((sub-discount)*S.settings.vat.rateBp/10000) : 0;
      const total=sub-discount+vat;
      const P=D._pays(payments, true);
      const paid=sum(P,p=>p.v); if(paid>total) ERR('المبلغ المستلم أكبر من الإجمالي — سجّل الصافي بعد الباقي'); if(paid<total && !customerId) ERR('الدفع الجزئي (دين) يتطلب اختيار عميل');
      const no=Store.next('SAL','SAL-'); const ts=Core.now();
      const sale={no, ts, day:day.date, uid:me.id, createdBy:me.id, customerId:customerId||null, lines:L, sub, discount, vat, total, paid, status:'FINAL', shop:{name:S.settings.shopName, phone:S.settings.phone, address:S.settings.address}};
      S.sales.unshift(sale);
      L.forEach(l=>{ const p=S.products.find(x=>x.id===l.pid); p.qty-=l.q; S.inventoryMovements.unshift({id:Core.uid('mv'),ts,pid:p.id,type:'SALE',q:-l.q,ref:no,uid:me.id,after:p.qty}); if(p.qty<=p.min) D.notify('MANAGERS','مخزون منخفض',p.nameAr+' — المتبقي '+p.qty,'/inventory','stock','low-'+p.id+'-'+p.qty); });
      P.forEach(p=>{ S.payments.unshift({id:Store.next('PAY','PAY-'),ts,day:day.date,ref:no,refType:'SALE',m:p.m,v:p.m==='GIFT_CARD'?0:p.v,amount:p.v,uid:me.id,gc:p.gc?p.gc.code:null,refNo:p.refNo||null});
        if(p.gc){ p.gc.balance-=p.v; if(p.gc.balance===0) p.gc.status='USED'; S.giftCardTx.unshift({id:Core.uid('gct'),ts,code:p.gc.code,type:'REDEEM',v:-p.v,ref:no,uid:me.id});
          D.own('GIFTCARD_REDEEMED', no+'-'+p.gc.code, {msg:`${p.gc.code} · استُخدم ${omr(p.v)} ر.ع في ${no} · المتبقي ${omr(p.gc.balance)}`, link:'/sales/'+no, entityType:'giftCard', invoiceNumber:no}); } });
      let rcv=null; if(paid<total){ rcv={id:Core.uid('rcv'), ref:no, refType:'SALE', customerId, orig:total-paid, paid:0, status:'OPEN', day:day.date, ts}; S.receivables.unshift(rcv); }
      D.log('SALE_CREATE','salesInvoice',no,'إجمالي '+omr(total)+' · مستلم '+omr(paid));
      const data=D.invData('SALES',sale); D.own('SALE_INVOICE', no, {msg:`${data.customer} · الإجمالي ${omr(total)} · المستلم ${omr(paid)}${data.outstanding?' · متبقٍ '+omr(data.outstanding):''}`, link:'/sales/'+no, entityType:'salesInvoice', invoiceNumber:no, data});
      if(rcv) D.own('DEBT_CREATED', rcv.id, {msg:`${data.customer} · ${omr(rcv.orig)} ر.ع على ${no}`, link:'/finance/debts', entityType:'receivable', invoiceNumber:no});
      return sale;
    });
  },
  /* المدفوعات تُسجَّل يدويًا فقط بعد استلامها داخل المحل — لا معالجة دفع إلكتروني */
  _pays(payments, allowGift){ const P=(payments||[]).filter(p=>p.v); if(P.length) Auth.need('payments.record');
    P.forEach(p=>{ if(!PAY_METHODS[p.m]) ERR('طريقة دفع غير معروفة'); if(p.m==='GIFT_CARD'&&!allowGift) ERR('بطاقة الهدية غير مدعومة هنا'); D.int(p.v,'المبلغ');
      if(p.m==='GIFT_CARD'){ Auth.need('giftcards.redeem'); const g=S.giftCards.find(g=>g.code===(p.code||'').trim().toUpperCase()); if(!g) ERR('رمز بطاقة الهدية غير صحيح'); if(g.status!=='ACTIVE') ERR('بطاقة الهدية غير نشطة'); if(g.expiry && g.expiry<Core.today()) ERR('بطاقة الهدية منتهية'); if(g.balance<p.v) ERR('رصيد بطاقة الهدية غير كافٍ ('+omr(g.balance)+')'); p.gc=g; } });
    return P; },
  _refund(ref, m, v, why, approval){ const me=D.me(); const day=D.needOpen(); const ts=Core.now(); S.payments.unshift({id:Store.next('PAY','PAY-'),ts,day:day.date,ref,refType:'REFUND',m,v:-v,amount:-v,uid:me.id});
    const rf={id:Core.uid('rf'),ts,ref,m,v,why,approval,uid:me.id}; S.refunds.unshift(rf);
    D.own('REFUND_RECORDED', rf.id, {msg:`${ref} · ${omr(v)} ر.ع ${PAY_METHODS[m]} · ${why}`, link:'/payments', entityType:'refund', invoiceNumber:ref, data:{status:'REFUNDED'}}); return rf; },
  requestApproval(type, ref, reason, payload={}, prev=null){
    const me=D.me(); const T=APPROVAL_TYPES[type]||ERR('نوع طلب غير معروف'); Auth.need(T.req);
    if(!reason||!reason.trim()) ERR('السبب إلزامي');
    if(S.approvals.some(a=>a.type===type && a.ref===ref && a.status==='PENDING')) ERR('يوجد طلب معلّق مسبقًا لنفس العنصر');
    if(type==='PAYMENT_REFUND'){ const v=payload.v; D.int(v,'مبلغ الاسترداد'); if(!v) ERR('أدخل مبلغ الاسترداد'); const left=D.refundable(ref); if(v>left) ERR('الاسترداد أكبر من المبلغ المستلم القابل للرد ('+omr(left)+')'); if(!['CASH','CARD_POS','BANK_TRANSFER'].includes(payload.m)) ERR('طريقة رد غير صالحة'); }
    const a={id:Store.next('APR','APR-',4), type, ref, reason:reason.trim(), payload, prev, by:me.id, ts:Core.now(), status:'PENDING'};
    S.approvals.unshift(a); D.log('APPROVAL_REQUEST','approvalRequest',a.id,T.n+' · '+refLabel(a));
    D.notify('MANAGERS','طلب موافقة جديد',T.n+' — '+refLabel(a)+' (من '+me.name+')','/approvals','approval');
    if(T.inv) D.own('CANCEL_REQUESTED', a.id, {msg:`${T.n} — ${ref} · السبب: ${a.reason}`, link:'/approvals', entityType:'approvalRequest', invoiceNumber:ref, data:{status:'PENDING',approvalId:a.id}});
    return a;
  },
  refundable(ref){ const recv=sum(S.payments.filter(p=>p.ref===ref && ['SALE','RENTAL','SERVICE','DEBT'].includes(p.refType) && p.m!=='GIFT_CARD'),p=>p.amount); const back=sum(S.payments.filter(p=>p.ref===ref && p.refType==='REFUND'),p=>-p.amount); return Math.max(0,recv-back); },
  decide(id, approve, note=''){
    const me=D.me(); const a=S.approvals.find(x=>x.id===id)||ERR('الطلب غير موجود'); const T=APPROVAL_TYPES[a.type];
    if(a.status!=='PENDING') ERR('تمت معالجة هذا الطلب مسبقًا ('+a.status+')');
    if(a.by===me.id) ERR('لا يمكنك اعتماد طلب قدّمته بنفسك — يجب أن يعتمده شخص آخر مخوّل');
    Auth.need(T.perm);
    a.approver=me.id; a.decidedAt=Core.now(); a.note=note;
    if(!approve){ a.status='REJECTED'; D.log('APPROVAL_REJECT','approvalRequest',a.id,T.n); D.notify(a.by,'رُفض طلبك',T.n+' — '+a.ref,'/approvals','approval');
      if(T.inv) D.own('CANCEL_REJECTED', a.id, {msg:`${T.n} — ${a.ref} · رفضه ${me.name}`, link:'/approvals', entityType:'approvalRequest', invoiceNumber:a.ref, data:{status:'REJECTED',approvalId:a.id}}); return a; }
    a.status='APPROVED';
    try { a.result = D.execute(a) || 'تم'; a.status='EXECUTED'; a.executedAt=Core.now(); }
    catch(e){ a.result='فشل التنفيذ: '+e.message; D.log('APPROVAL_EXEC_FAIL','approvalRequest',a.id,e.message); throw e; }
    D.log('APPROVAL_EXECUTE','approvalRequest',a.id,T.n+' · '+a.ref,{approval:a.id});
    D.notify(a.by,'اعتُمد طلبك',T.n+' — '+a.ref,'/approvals','approval');
    if(T.inv) D.own('CANCEL_APPROVED', a.id, {msg:`${T.n} — ${a.ref} · اعتمده ${me.name} · ${a.result}`, link:'/approvals', entityType:'approvalRequest', invoiceNumber:a.ref, data:{status:'EXECUTED',approvalId:a.id}});
    return a;
  },
  execute(a){
    const me=D.me(), ts=Core.now();
    switch(a.type){
      case 'SALE_CANCEL': { const s=S.sales.find(x=>x.no===a.ref)||ERR('الفاتورة غير موجودة'); if(s.status!=='FINAL') ERR('الفاتورة ليست نهائية');
        D.needOpen(); s.status='CANCELLED'; s.cancelledBy=me.id; s.cancelApproval=a.id;
        s.lines.forEach(l=>{ const p=S.products.find(x=>x.id===l.pid); if(p){ p.qty+=l.q; S.inventoryMovements.unshift({id:Core.uid('mv'),ts,pid:p.id,type:'SALE_REVERSAL',q:l.q,ref:s.no,uid:me.id,after:p.qty}); } });
        const byM={}; S.payments.filter(p=>p.ref===s.no && ['SALE','DEBT','REFUND'].includes(p.refType)).forEach(p=>{ if(p.m==='GIFT_CARD'){ if(p.refType!=='SALE') return; const g=S.giftCards.find(g=>g.code===p.gc); if(g){ g.balance+=p.amount; g.status='ACTIVE'; S.giftCardTx.unshift({id:Core.uid('gct'),ts,code:g.code,type:'REVERSAL',v:p.amount,ref:s.no,uid:me.id}); } return; } byM[p.m]=(byM[p.m]||0)+p.amount; });
        Object.entries(byM).forEach(([m,v])=>{ if(v>0) D._refund(s.no,m,v,'إلغاء فاتورة معتمد',a.id); });
        S.receivables.filter(r=>r.ref===s.no && r.status==='OPEN').forEach(r=>r.status='CANCELLED');
        return 'أُلغيت الفاتورة وأُعيد المخزون وسُجّلت المرتجعات'; }
      case 'RENTAL_CANCEL': { const r=S.rentals.find(x=>x.no===a.ref)||ERR('الحجز غير موجود'); if(!['RESERVED','READY_FOR_PICKUP'].includes(r.status)) ERR('لا يُلغى إلا حجز لم يُسلّم بعد'); D.needOpen();
        r.status='CANCELLED'; D._releaseItems(r);
        const byM={}; S.payments.filter(p=>p.ref===r.no && ['RENTAL','DEBT','REFUND'].includes(p.refType)).forEach(p=>{ byM[p.m]=(byM[p.m]||0)+p.amount; });
        Object.entries(byM).forEach(([m,v])=>{ if(v>0) D._refund(r.no,m,v,'إلغاء حجز إيجار معتمد',a.id); });
        r.depositHeld=0; S.receivables.filter(x=>x.ref===r.no && x.status==='OPEN').forEach(x=>x.status='CANCELLED');
        D._rev(r,'CANCELLED','أُلغي الحجز بموافقة '+me.name);
        D.own('RENTAL_RESERVATION_CANCELLED', r.no, {msg:`${r.no} · ${D.invData('RENTAL',r).customer} · ${a.reason}`, link:'/rentals/'+r.no, entityType:'rentalReservation', invoiceNumber:r.no, data:D.invData('RENTAL',r)});
        return 'أُلغي الحجز وأُعيدت المبالغ'; }
      case 'INVENTORY_ADJUST': { const p=S.products.find(x=>x.id===a.payload.pid)||ERR('المنتج غير موجود'); if(p.qty+a.payload.delta<0) ERR('التعديل يجعل المخزون سالبًا'); p.qty+=a.payload.delta; S.inventoryMovements.unshift({id:Core.uid('mv'),ts,pid:p.id,type:'ADJUSTMENT',q:a.payload.delta,ref:a.id,uid:me.id,after:p.qty});
        D.own('INVENTORY_ADJUSTED', a.id, {msg:`${p.nameAr} · ${a.payload.delta>0?'+':''}${a.payload.delta} · الكمية الآن ${p.qty} · ${a.reason}`, link:'/inventory', entityType:'inventoryMovement'}); return 'تم تعديل الكمية إلى '+p.qty; }
      case 'CLOSING_VARIANCE': { const c=S.dailyClosings.find(x=>x.id===a.ref)||ERR('تقرير الإقفال غير موجود'); D._finalizeClosing(c, a.id); return 'تم اعتماد الفرق وإقفال اليوم'; }
      case 'DAY_REOPEN': { const d=S.businessDays.find(x=>x.id===a.ref)||ERR('اليوم غير موجود'); if(d.status!=='CLOSED') ERR('اليوم ليس مُقفلًا'); const cur=Fin.curDay(); if(cur!==d && cur.status!=='CLOSED') ERR('أقفل اليوم الحالي أولًا'); d.status='OPEN'; d.reopenedAt=ts; d.reopenApproval=a.id; const c=S.dailyClosings.find(x=>x.dayId===d.id && x.status==='FINAL'); if(c){ c.status='SUPERSEDED'; } S.businessDays.splice(S.businessDays.indexOf(d),1); S.businessDays.push(d);
        D.own('DAY_REOPENED', a.id, {msg:`يوم العمل ${d.date} أُعيد فتحه · السبب: ${a.reason} · اعتمده ${me.name} — تقرير الإقفال الأصلي محفوظ`, link:'/register/history', entityType:'businessDay', priority:'high'}); return 'أُعيد فتح اليوم — تقرير الإقفال الأصلي محفوظ كنسخة سابقة'; }
      case 'LOYALTY_REVERSE': { const st=S.loyaltyStamps.find(x=>x.id===a.ref)||ERR('الختم غير موجود'); if(st.status!=='ACTIVE') ERR('الختم معكوس مسبقًا'); const c=S.loyaltyCards.find(x=>x.id===st.card); let res;
        if(st.cycle<c.cycle){ st.status='REVERSED_FLAGGED'; D.notify('MANAGERS','حالة ولاء تحتاج مراجعة','الختم المعكوس استُخدم ضمن مكافأة مُستبدلة مسبقًا — '+c.id,'/loyalty/history','loyalty'); res='المكافأة استُبدلت مسبقًا — أُحيلت الحالة لمراجعة المدير'; }
        else { st.status='REVERSED'; c.count=Math.max(0,c.count-1); c.lifetimePaid=Math.max(0,c.lifetimePaid-1); const sv=S.services.find(s=>s.id===st.svc); if(sv) sv.stamped=null; res='عُكس الختم وحُدّثت الأهلية'; }
        D.own('LOYALTY_REVERSAL', a.id, {msg:`${c.id} · ختم ${st.n} (${st.svc}) · ${res}`, link:'/loyalty/history', entityType:'loyaltyStamp'}); return res; }
      case 'ATTENDANCE_CORRECT': { const r=S.attendance.find(x=>x.id===a.payload.recId)||ERR('السجل غير موجود'); r[a.payload.field]=a.payload.value; r.corrected=a.id; return 'تم تصحيح السجل'; }
      case 'GIFTCARD_CANCEL': { const g=S.giftCards.find(x=>x.code===a.ref)||ERR('البطاقة غير موجودة'); if(g.status!=='ACTIVE') ERR('البطاقة غير نشطة'); if(g.balance>0) D._refund(g.code,'CASH',g.balance,'إلغاء بطاقة هدية',a.id); S.giftCardTx.unshift({id:Core.uid('gct'),ts,code:g.code,type:'CANCEL',v:-g.balance,ref:a.id,uid:me.id}); g.balance=0; g.status='CANCELLED'; return 'أُلغيت البطاقة ورُدّ الرصيد نقدًا'; }
      case 'EXPENSE_APPROVAL': { const e=S.expenses.find(x=>x.id===a.ref)||ERR('المصروف غير موجود'); if(e.m==='CASH') D.needOpen(); e.status='RECORDED'; e.day=(Fin.openDay()||Fin.curDay()).date; return 'اعتُمد المصروف'; }
      case 'SALARY_ADJUST': { const s=S.salaries.find(x=>x.id===a.ref)||ERR('سجل الراتب غير موجود'); if(s.status==='PAID') ERR('الراتب مدفوع'); s.adjust=(s.adjust||0)+a.payload.delta; return 'عُدّل الراتب'; }
      case 'PAYMENT_REFUND': { const left=D.refundable(a.ref); if(a.payload.v>left) ERR('الاسترداد أكبر من المتبقي القابل للرد ('+omr(left)+')'); D._refund(a.ref,a.payload.m,a.payload.v,a.reason,a.id); return 'سُجّل استرداد '+omr(a.payload.v)+' ر.ع'; }
    }
    ERR('لا يوجد منفّذ لهذا النوع');
  },
  /* ===== الإيجار ===== */
  /* ===== الإيجار — داخلي فقط: لا يوجد أي مسار عام للحجز ===== */
  _effEnd(r){ return ['RENTED','PARTIALLY_RETURNED','OVERDUE'].includes(r.status) && r.to<Core.today() ? Core.today() : r.to; },
  clashes(itemId, from, to, exceptNo){ return S.rentals.find(r=>r.no!==exceptNo && RENT_ACTIVE.includes(r.status) && r.items.some(i=>i.rid===itemId && !i.returned) && !(to<r.from || from>D._effEnd(r))); },
  availability(itemId, from, to, exceptNo){ const ri=S.rentalItems.find(x=>x.id===itemId); if(!ri) return {ok:false,why:'غير موجودة'}; if(ri.status==='ARCHIVED') return {ok:false,why:'مؤرشفة'}; if(ri.status==='MAINTENANCE' && from<=Core.today()) return {ok:false,why:'في الصيانة'}; const c=D.clashes(itemId,from,to,exceptNo); return c?{ok:false,why:'محجوزة في '+c.no+' ('+c.from+' → '+c.to+')'}:{ok:true}; },
  _rev(r, ev, detail){ const me=Auth.me(); const e={id:'REV-'+(S.counters.EVT=(S.counters.EVT||0)+1), ts:Core.now(), no:r.no, ev, detail, uid:me?me.id:'system'}; S.rentalEvents.unshift(e); return e; },
  _releaseItems(r){ r.items.forEach(it=>{ const ri=S.rentalItems.find(x=>x.id===it.rid); if(ri && ri.status==='RESERVED' && !S.rentals.some(o=>o.no!==r.no && ['RESERVED','READY_FOR_PICKUP'].includes(o.status) && o.from<=Core.today() && o.items.some(i=>i.rid===it.rid))) ri.status='AVAILABLE'; }); },
  createRental({customerId, itemIds, from, to, deposit=0, discount=0, prices={}, payments, conds={}, photos={}, idem}){
    return D.idem(idem, ()=>{
      const me=D.me(); Auth.need('rentals.reservations.create'); const day=D.needOpen();
      if(!customerId || !S.customers.some(c=>c.id===customerId)) ERR('اختر العميل'); if(!itemIds||!itemIds.length) ERR('أضف قطعة واحدة على الأقل');
      if(!from||!to||to<from) ERR('تاريخ الاستلام والإرجاع غير صحيحين');
      const items=itemIds.map(id=>{ const ri=S.rentalItems.find(x=>x.id===id)||ERR('قطعة غير موجودة'); const av=D.availability(id,from,to); if(!av.ok) ERR('غير متاحة: '+ri.name+' ('+ri.code+') — '+av.why);
        const price = prices[id]==null ? ri.price : prices[id]; if(price!==ri.price) Auth.need('rentals.price.override'); D.int(price,'سعر الإيجار');
        return {rid:id, code:ri.code, name:ri.name, price, listPrice:ri.price, condOut:conds[id]||ri.cond, photosOut:photos[id]||0, returned:false}; });
      const gross=sum(items,i=>i.price); D.int(discount,'الخصم'); if(discount>0) Auth.need('rentals.price.override'); if(discount>gross) ERR('الخصم أكبر من مبلغ الإيجار');
      const charges=gross-discount; D.int(deposit,'التأمين');
      const P=D._pays(payments,false); const paid=sum(P,p=>p.v); if(paid>charges+deposit) ERR('المبلغ المستلم أكبر من المطلوب');
      const depositHeld=Math.min(paid,deposit);
      const no=Store.next('RNT','RNT-'), ts=Core.now();
      const r={no, ts, day:day.date, uid:me.id, createdBy:me.id, customerId, from, to, items, gross, discount, charges, deposit, depositHeld, paid, status:'RESERVED', terms:S.settings.rentalTerms, shop:{name:S.settings.shopName,phone:S.settings.phone,address:S.settings.address}};
      S.rentals.unshift(r);
      if(from<=Core.today()) items.forEach(i=>{ const ri=S.rentalItems.find(x=>x.id===i.rid); if(ri.status==='AVAILABLE') ri.status='RESERVED'; });
      let depLeft=depositHeld; P.forEach(p=>{ const dp=Math.min(depLeft,p.v); depLeft-=dp; S.payments.unshift({id:Store.next('PAY','PAY-'),ts,day:day.date,ref:no,refType:'RENTAL',m:p.m,v:p.v,amount:p.v,depositPart:dp,uid:me.id,refNo:p.refNo||null}); });
      const owed=charges-(paid-depositHeld); let rcv=null; if(owed>0){ rcv={id:Core.uid('rcv'),ref:no,refType:'RENTAL',customerId,orig:owed,paid:0,status:'OPEN',day:day.date,ts,due:to}; S.receivables.unshift(rcv); }
      D._rev(r,'CREATED','أنشأه '+me.name);
      D.log('RENTAL_CREATE','rentalReservation',no,items.map(i=>i.code).join('، ')+' · '+omr(charges));
      const data=D.invData('RENTAL',r); D.own('RENTAL_RESERVATION_CREATED', no, {msg:`${data.customer} · ${items.map(i=>i.name).join('، ')} · استلام ${from} · إرجاع ${to} · الإيجار ${omr(charges)} · التأمين ${omr(deposit)}`, link:'/rentals/'+no, entityType:'rentalInvoice', invoiceNumber:no, data});
      if(rcv) D.own('DEBT_CREATED', rcv.id, {msg:`${data.customer} · ${omr(rcv.orig)} ر.ع على ${no}`, link:'/finance/debts', entityType:'receivable', invoiceNumber:no});
      return r;
    });
  },
  editRental(no, {from, to}){ const me=D.me(); Auth.need('rentals.reservations.edit'); const r=S.rentals.find(x=>x.no===no)||ERR('الحجز غير موجود'); if(!['RESERVED','READY_FOR_PICKUP'].includes(r.status)) ERR('لا يُعدّل إلا حجز لم يُسلّم');
    if(!from||!to||to<from) ERR('التواريخ غير صحيحة'); r.items.forEach(i=>{ const av=D.availability(i.rid,from,to,no); if(!av.ok) ERR(i.code+': '+av.why); });
    const prev={from:r.from,to:r.to}; r.from=from; r.to=to; const e=D._rev(r,'MODIFIED',`${prev.from}→${prev.to} ⇐ ${from}→${to}`);
    D.log('RENTAL_EDIT','rentalReservation',no,e.detail,{prev,next:{from,to}});
    D.own('RENTAL_RESERVATION_MODIFIED', e.id, {msg:`${no} · التواريخ: ${prev.from} → ${prev.to} أصبحت ${from} → ${to}`, link:'/rentals/'+no, entityType:'rentalReservation', invoiceNumber:no, data:{...D.invData('RENTAL',r), status:r.status}}); return r; },
  markReady(no){ D.me(); Auth.need('rentals.reservations.edit'); const r=S.rentals.find(x=>x.no===no)||ERR('الحجز غير موجود'); if(r.status!=='RESERVED') ERR('الحالة الحالية '+r.status); r.status='READY_FOR_PICKUP'; const e=D._rev(r,'READY','جُهّزت القطع للاستلام');
    D.own('RENTAL_RESERVATION_MODIFIED', e.id, {msg:`${no} · الحالة: جاهز للاستلام`, link:'/rentals/'+no, entityType:'rentalReservation', invoiceNumber:no, data:{...D.invData('RENTAL',r)}}); return r; },
  deliverRental(no){ D.me(); Auth.need('rentals.deliver'); const r=S.rentals.find(x=>x.no===no)||ERR('الحجز غير موجود'); if(!['RESERVED','READY_FOR_PICKUP'].includes(r.status)) ERR('لا يمكن التسليم: الحالة '+r.status);
    r.items.forEach(i=>{ const ri=S.rentalItems.find(x=>x.id===i.rid); if(!['AVAILABLE','RESERVED'].includes(ri.status)) ERR(ri.code+' غير موجودة في المحل حاليًا ('+ri.status+')'); });
    r.status='RENTED'; r.deliveredAt=Core.now(); r.deliveredBy=Auth.me().id; r.items.forEach(i=>{ S.rentalItems.find(x=>x.id===i.rid).status='RENTED'; S.inventoryMovements.unshift({id:Core.uid('mv'),ts:r.deliveredAt,rid:i.rid,type:'RENTAL_DELIVERY',q:-1,ref:no,uid:Auth.me().id}); });
    D._rev(r,'DELIVERED','سُلّمت القطع'); D.log('RENTAL_DELIVER','rentalReservation',no);
    D.own('RENTAL_DELIVERED', no, {msg:`${no} · ${D.invData('RENTAL',r).customer} · ${r.items.map(i=>i.code).join('، ')} · الإرجاع ${r.to}`, link:'/rentals/'+no, entityType:'rentalReservation', invoiceNumber:no, data:D.invData('RENTAL',r)}); return r; },
  returnRental(no, rets, {refund=0, method='CASH', damageFee=0}={}){
    const me=D.me(); Auth.need('rentals.return'); const r=S.rentals.find(x=>x.no===no)||ERR('الحجز غير موجود'); if(!['RENTED','PARTIALLY_RETURNED','OVERDUE'].includes(r.status)) ERR('الحجز ليس في حالة تسليم');
    if(!rets.length) ERR('اختر قطعة واحدة على الأقل'); const ts=Core.now();
    rets.forEach(x=>{ const it=r.items.find(i=>i.rid===x.rid)||ERR('القطعة ليست ضمن الحجز'); if(it.returned) ERR('القطعة '+it.code+' مُرجعة مسبقًا'); it.returned=true; it.condIn=x.cond; it.photosIn=x.photos||0; it.returnedAt=ts;
      const ri=S.rentalItems.find(y=>y.id===x.rid); ri.status=x.maintenance?'MAINTENANCE':'AVAILABLE'; ri.cond=x.cond; S.inventoryMovements.unshift({id:Core.uid('mv'),ts,rid:ri.id,type:x.maintenance?'MAINTENANCE':'RENTAL_RETURN',q:1,ref:no,uid:me.id}); });
    const all=r.items.every(i=>i.returned); r.status=all?'RETURNED':(r.status==='OVERDUE'?'OVERDUE':'PARTIALLY_RETURNED');
    if(all){ D.int(refund,'المسترد'); D.int(damageFee,'رسوم التلف'); if(refund+damageFee>r.depositHeld) ERR('المسترد + الخصم أكبر من التأمين المحتجز ('+omr(r.depositHeld)+')');
      if(refund>0){ const day=D.needOpen(); S.payments.unshift({id:Store.next('PAY','PAY-'),ts,day:day.date,ref:no,refType:'DEPOSIT_REFUND',m:method,v:-refund,amount:-refund,uid:me.id}); const rf={id:Core.uid('rf'),ts,ref:no,m:method,v:refund,why:'رد تأمين إيجار',uid:me.id}; S.refunds.unshift(rf);
        D.own('REFUND_RECORDED', rf.id, {msg:`${no} · رد تأمين ${omr(refund)} ر.ع ${PAY_METHODS[method]}${damageFee?' · خصم تلف '+omr(damageFee):''}`, link:'/rentals/'+no, entityType:'refund', invoiceNumber:no, data:{status:'REFUNDED'}}); }
      if(damageFee>0){ r.damageFee=damageFee; r.returnDay=(Fin.openDay()||Fin.curDay()).date; }
      r.depositRefunded=refund; r.depositHeld=0; r.returnedAt=ts; }
    const e=D._rev(r, all?'RETURNED':'PARTIAL_RETURN', rets.map(x=>r.items.find(i=>i.rid===x.rid).code+': '+x.cond).join('، '));
    D.log('RENTAL_RETURN','rentalReturn',no,(all?'إرجاع كامل':'إرجاع جزئي')+' · '+rets.length+' قطعة');
    D.own('RENTAL_RETURNED', e.id, {msg:`${no} · ${all?'إرجاع كامل':'إرجاع جزئي'} · ${e.detail}`, link:'/rentals/'+no, entityType:'rentalReturn', invoiceNumber:no, data:{...D.invData('RENTAL',r)}}); return r; },
  /* فحص آلي للمتأخرات — يُنشئ إشعارًا واحدًا لكل حجز (معرّف حتمي) */
  scanOverdue(){ let n=0; S.rentals.filter(r=>['RENTED','PARTIALLY_RETURNED'].includes(r.status) && r.to<Core.today()).forEach(r=>{ r.status='OVERDUE'; D._rev(r,'OVERDUE','تجاوز تاريخ الإرجاع '+r.to); n++;
      D.own('RENTAL_OVERDUE', r.no, {msg:`${r.no} · ${D.invData('RENTAL',r).customer} · ${r.items.filter(i=>!i.returned).map(i=>i.name).join('، ')} · كان الإرجاع ${r.to}`, link:'/rentals/'+r.no, entityType:'rentalReservation', invoiceNumber:r.no, priority:'high', data:D.invData('RENTAL',r)}); }); return n; },
  /* ===== الديون والمصروفات والصندوق ===== */
  collectDebt(id, m, v, refNo){ const me=D.me(); Auth.need('finance.debts.collect'); Auth.need('payments.record'); const day=D.needOpen(); const r=S.receivables.find(x=>x.id===id)||ERR('الدين غير موجود'); if(r.status!=='OPEN') ERR('الدين ليس مفتوحًا');
    D.int(v,'المبلغ'); if(!v) ERR('أدخل مبلغًا'); if(v>r.orig-r.paid) ERR('المبلغ أكبر من المتبقي ('+omr(r.orig-r.paid)+') — لا يُسمح بالدفع الزائد'); if(!['CASH','CARD_POS','BANK_TRANSFER'].includes(m)) ERR('طريقة دفع غير صالحة');
    const ts=Core.now(); r.paid+=v; if(r.paid===r.orig) r.status='PAID';
    const pid=Store.next('PAY','PAY-'); S.payments.unshift({id:pid,ts,day:day.date,ref:r.ref,refType:'DEBT',m,v,amount:v,uid:me.id,refNo:refNo||null}); const dc={id:Core.uid('dc'),ts,rcv:id,ref:r.ref,m,v,uid:me.id,pay:pid}; S.debtCollections.unshift(dc);
    D.log('DEBT_COLLECT','receivable',r.ref,omr(v)+' · '+PAY_METHODS[m]);
    D.own('DEBT_PAYMENT', dc.id, {msg:`${(S.customers.find(c=>c.id===r.customerId)||{}).name||''} · ${omr(v)} ر.ع ${PAY_METHODS[m]} على ${r.ref} · المتبقي ${omr(r.orig-r.paid)}`, link:'/finance/debts', entityType:'debtCollection', invoiceNumber:r.ref, data:{status:r.status}}); return r; },
  addExpense({cat, desc, v, m, receipt=null}){ const me=D.me(); Auth.need('finance.expenses.create'); D.int(v,'المبلغ'); if(!v) ERR('أدخل المبلغ'); if(!cat) ERR('اختر الفئة'); if(!['CASH','CARD_POS','BANK_TRANSFER'].includes(m)) ERR('طريقة دفع غير صالحة');
    const day=m==='CASH'?D.needOpen():(Fin.openDay()||Fin.curDay()||ERR('لا يوجد يوم عمل'));
    const e={id:Store.next('EXP','EXP-',5), ts:Core.now(), day:day.date, cat, desc, v, m, uid:me.id, receipt, status: v>=EXPENSE_APPROVAL_LIMIT?'PENDING_APPROVAL':'RECORDED'};
    S.expenses.unshift(e); D.log('EXPENSE_CREATE','expense',e.id,cat+' · '+omr(v));
    if(e.status==='PENDING_APPROVAL'){ const T=APPROVAL_TYPES.EXPENSE_APPROVAL; S.approvals.unshift({id:Store.next('APR','APR-',4),type:'EXPENSE_APPROVAL',ref:e.id,reason:'مصروف يتجاوز '+omr(EXPENSE_APPROVAL_LIMIT)+' ر.ع: '+desc,payload:{},by:me.id,ts:Core.now(),status:'PENDING'}); D.notify('MANAGERS','طلب موافقة جديد',T.n+' — '+e.id,'/approvals','approval'); }
    D.own('EXPENSE_CREATED', e.id, {msg:`${cat} · ${desc||'—'} · ${omr(v)} ر.ع ${PAY_METHODS[m]}${e.status==='PENDING_APPROVAL'?' · بانتظار الموافقة':''}`, link:'/finance/expenses', entityType:'expense', data:{status:e.status}});
    return e; },
  cashMove(type, v, reason){ const me=D.me(); Auth.need('register.close'); const day=D.needOpen(); D.int(v,'المبلغ'); if(!v) ERR('أدخل المبلغ'); if(!reason) ERR('السبب إلزامي');
    if(type==='WITHDRAW'){ const ex=Fin.expected(day).cash; if(v>ex) ERR('السحب أكبر من النقد المتوقع في الصندوق ('+omr(ex)+')'); }
    const c={id:Core.uid('cm'),ts:Core.now(),day:day.date,type,v,reason,uid:me.id}; S.cashMovements.unshift(c); D.log('CASH_'+type,'cashMovement',c.id,omr(v)+' · '+reason); return c; },

  /* ===== الإقفال اليومي ===== */
  closeDay({cash, card, bank, explanation='', evidence=[]}){
    const me=D.me(); Auth.need('register.close'); const day=Fin.curDay(); if(!day||day.status!=='OPEN') ERR('لا يوجد يوم عمل مفتوح');
    [[cash,'النقد'],[card,'البطاقة'],[bank,'التحويل']].forEach(([v,l])=>{ if(v==null||Number.isNaN(v)) ERR('حقل '+l+' إلزامي — اكتب 0.000 إذا لم يُستخدم'); D.int(v,l); });
    const active=S.queue.filter(q=>['CALLED','IN_SERVICE'].includes(q.status)); if(active.length) ERR('لا يمكن الإقفال: توجد خدمات مصر جارية ('+active.map(q=>q.t).join('، ')+')');
    if(S.dailyClosings.some(c=>c.dayId===day.id && c.status==='PENDING_APPROVAL')) ERR('يوجد إقفال بانتظار الاعتماد');
    const ex=Fin.expected(day); const v={cash:cash-ex.cash, card:card-ex.card, bank:bank-ex.bank};
    const mismatch=v.cash||v.card||v.bank; if(mismatch && !explanation.trim()) ERR('يوجد فرق — التوضيح المكتوب إلزامي');
    const st=ex.st; const nth=S.dailyClosings.filter(c=>c.dayId===day.id).length;
    const c={id:'CLS-'+day.date+(nth?'-'+(nth+1):''), dayId:day.id, date:day.date, ts:Core.now(), uid:me.id, opening:day.opening,
      expected:{cash:ex.cash,card:ex.card,bank:ex.bank}, actual:{cash,card,bank}, variance:v, explanation, evidence,
      report:{retail:st.retail,rent:st.rent,mus:st.mus,revenue:st.revenue,cash:st.cash,card:st.card,bank:st.bank,exp:st.exp,cogs:st.cogs,cogsMissing:st.cogsMissing,gross:st.gross,net:st.net,paidSvc:st.paidSvc,freeSvc:st.freeSvc,outstanding:Fin.outstanding(),add:ex.add,wd:ex.wd},
      status: mismatch?'PENDING_APPROVAL':'FINAL'};
    S.dailyClosings.unshift(c);
    if(mismatch){ day.status='CLOSING_PENDING'; D.log('CLOSING_SUBMIT','dailyClosing',c.id,'بانتظار اعتماد الفرق'); S.approvals.unshift({id:Store.next('APR','APR-',4),type:'CLOSING_VARIANCE',ref:c.id,reason:explanation,payload:{variance:v},by:me.id,ts:Core.now(),status:'PENDING'}); D.notify('MANAGERS','طلب موافقة جديد','فرق في إقفال '+day.date+' — '+me.name,'/approvals','approval');
      D.own('VARIANCE_DETECTED', c.id, {msg:`${day.date} · فرق النقد ${omr(v.cash)} · البطاقة ${omr(v.card)} · التحويل ${omr(v.bank)} · التوضيح: ${explanation} · ${me.name}`, link:'/approvals', entityType:'dailyClosing', priority:'high', data:{status:'PENDING_APPROVAL'}}); }
    else D._finalizeClosing(c, null);
    return c; },
  _finalizeClosing(c, approvalId){ const day=S.businessDays.find(d=>d.id===c.dayId); c.status='FINAL'; c.finalAt=Core.now(); c.approval=approvalId; day.status='CLOSED'; day.closedBy=c.uid; day.closedAt=c.finalAt;
    const r=c.report; const i=S.dailyStatistics.findIndex(x=>x.date===c.date); const row={date:c.date,retail:r.retail,rent:r.rent,mus:r.mus,cash:r.cash,card:r.card,bank:r.bank,exp:r.exp,paidSvc:r.paidSvc,freeSvc:r.freeSvc}; if(i>=0) S.dailyStatistics[i]=row; else S.dailyStatistics.push(row);
    const fx=k=>[omr(c.expected[k]),omr(c.actual[k]),omr(c.variance[k])];
    const rep=D.archiveReport({key:'daily-closing', type:'FINANCIAL', title:'تقرير الإقفال اليومي '+c.date, from:c.date, to:c.date, system:true,
      head:['البند','القيمة / المتوقع','الفعلي','الفرق'], rows:[['إيراد التجزئة',omr(r.retail),'',''],['إيراد الإيجار',omr(r.rent),'',''],['إيراد المصر',omr(r.mus),'',''],['إجمالي الإيراد',omr(r.revenue),'',''],['المصروفات',omr(r.exp),'',''],['صافي الربح المسجل',omr(r.net),'',''],['النقد',...fx('cash')],['البطاقة POS',...fx('card')],['التحويل البنكي',...fx('bank')],['خدمات مصر مدفوعة / مجانية',r.paidSvc+' / '+r.freeSvc,'',''],['ديون مستحقة',omr(r.outstanding),'','']],
      summary:`الإيراد ${omr(r.revenue)} · نقد ${omr(c.actual.cash)} · بطاقة ${omr(c.actual.card)} · تحويل ${omr(c.actual.bank)} · مصروفات ${omr(r.exp)}`, closingId:c.id});
    c.reportId=rep.id;
    D.own('DAY_CLOSED', c.id+(c.finalAt?'':''), {msg:`${c.date} · الإيراد ${omr(r.revenue)} (تجزئة ${omr(r.retail)} · إيجار ${omr(r.rent)} · مصر ${omr(r.mus)}) · نقد ${omr(c.actual.cash)} · بطاقة ${omr(c.actual.card)} · تحويل ${omr(c.actual.bank)} · مصروفات ${omr(r.exp)} · ربح ${omr(r.net)} · ديون ${omr(r.outstanding)}${(c.variance.cash||c.variance.card||c.variance.bank)?' · فرق معتمد':''} · مصر ${r.paidSvc} مدفوعة/${r.freeSvc} مجانية — أقفله ${Auth.name(c.uid)}`, link:'/register/history', entityType:'dailyClosing', reportId:rep.id, data:{status:'CLOSED', reportId:rep.id}});
    D.log('CLOSING_FINAL','dailyClosing',c.id,'تم إقفال اليوم',{approval:approvalId}); },
  /* ===== الحضور ===== */
  attendance(action, uid){
    const me=D.me(); uid=uid||me.id; if(uid!==me.id) Auth.need('attendance.correct.approve');
    const rec=S.attendance.find(a=>a.uid===uid && !a.out); const st=S.stylists[uid]; const ts=Core.now();
    if(action==='IN'){ Auth.need('attendance.checkin'); if(rec) ERR('يوجد تسجيل حضور نشط بالفعل'); const h=+Core.t(ts).slice(0,2), m=+Core.t(ts).slice(3,5);
      const r={id:Core.uid('att'), uid, day:Core.today(), in:ts, out:null, breaks:[], late:(h*60+m)>(9*60+15)}; S.attendance.unshift(r); if(st) st.status='AVAILABLE'; D.log('ATT_IN','attendance',r.id,Auth.name(uid)); return r; }
    if(!rec) ERR('لا يوجد تسجيل حضور نشط');
    if(action==='BREAK_START'){ Auth.need('attendance.break'); if(rec.breaks.some(b=>!b.e)) ERR('الاستراحة بدأت مسبقًا'); if(st && st.status==='BUSY') ERR('أنهِ الخدمة الجارية قبل الاستراحة'); rec.breaks.push({s:ts,e:null}); if(st) st.status='ON_BREAK'; D.log('ATT_BREAK','attendance',rec.id,'بدء استراحة'); return rec; }
    if(action==='BREAK_END'){ Auth.need('attendance.break'); const b=rec.breaks.find(b=>!b.e)||ERR('لا توجد استراحة جارية'); b.e=ts; if(st) st.status='AVAILABLE'; D.log('ATT_BREAK_END','attendance',rec.id,'نهاية استراحة'); return rec; }
    if(action==='OUT'){ Auth.need('attendance.checkout'); if(st && st.status==='BUSY') ERR('لا يمكن الانصراف أثناء خدمة نشطة — يجب إنهاؤها أو حلّها من المدير'); const b=rec.breaks.find(b=>!b.e); if(b) b.e=ts; rec.out=ts; if(st) st.status='OFF_DUTY'; D.log('ATT_OUT','attendance',rec.id,Auth.name(uid)); return rec; }
  },

  /* ===== الطابور الموحّد ===== */
  queueJoin(name, phone, source='SELF', token=null){
    if(!name||!name.trim()) ERR('الاسم مطلوب');
    if(source==='RECEPTION'){ D.me(); Auth.need('queue.join'); }
    else { if(!token) ERR('تعذر إنشاء هوية مجهولة'); const dup=S.queue.find(q=>q.token===token && ['WAITING','CALLED','IN_SERVICE'].includes(q.status)); if(dup) ERR('لديك تذكرة نشطة بالفعل: '+dup.t); }
    const n=(S.counters.Q=(S.counters.Q||0)+1); const t='A'+String(n).padStart(3,'0');
    const q={t, name:name.trim(), phone:(phone||'').trim(), status:'WAITING', joinedAt:Core.now(), source, token:token||null, stylist:null};
    S.queue.push(q); S.queueEvents.unshift({ts:q.joinedAt,t,ev:'JOINED',by:source}); D.log('QUEUE_JOIN','queueTicket',t,source==='SELF'?'تسجيل ذاتي عبر QR':'من الاستقبال'); return q; },
  _actor(uid){ const me=D.me(); uid=uid||me.id; if(uid!==me.id) Auth.need('queue.manage'); const st=S.stylists[uid]||ERR('هذا الحساب ليس مصفف مصر'); return {uid, st}; },
  callNext(uid){ Auth.need('queue.call'); const {uid:u, st}=D._actor(uid);
    if(!S.attendance.some(a=>a.uid===u && !a.out)) ERR('المصفف لم يسجّل حضوره'); if(st.status!=='AVAILABLE') ERR('المصفف غير متاح ('+st.status+')');
    const next=S.queue.filter(q=>q.status==='WAITING').sort((a,b)=>a.joinedAt.localeCompare(b.joinedAt)||a.t.localeCompare(b.t))[0]; if(!next) ERR('لا يوجد زبائن في الانتظار');
    next.status='CALLED'; next.calledAt=Core.now(); next.stylist=u; st.status='BUSY'; st.ticket=next.t;
    S.queueEvents.unshift({ts:next.calledAt,t:next.t,ev:'CALLED',by:u}); D.log('QUEUE_CALL','queueTicket',next.t,'إلى '+Auth.name(u)); return next; },
  _myTicket(u){ return S.queue.find(q=>q.stylist===u && ['CALLED','IN_SERVICE'].includes(q.status)) || ERR('لا توجد تذكرة لدى هذا المصفف'); },
  startService(uid){ Auth.need('queue.start'); const {uid:u}=D._actor(uid); const q=D._myTicket(u); if(q.status!=='CALLED') ERR('الخدمة بدأت مسبقًا'); q.status='IN_SERVICE'; q.startedAt=Core.now(); S.queueEvents.unshift({ts:q.startedAt,t:q.t,ev:'STARTED',by:u}); D.log('QUEUE_START','queueTicket',q.t); return q; },
  completeService({uid, mode='PAID', method='CASH', loyaltyId=null, idem}={}){
    return D.idem(idem, ()=>{ Auth.need('queue.complete'); const {uid:u, st}=D._actor(uid); const q=D._myTicket(u); if(q.status!=='IN_SERVICE') ERR('ابدأ الخدمة أولًا');
      if(S.services.some(s=>s.ticket===q.t)) ERR('سُجّلت معاملة لهذه التذكرة مسبقًا');
      const day=D.needOpen(); const ts=Core.now(); let price=0, free=false, card=null;
      if(loyaltyId){ card=S.loyaltyCards.find(c=>c.id===loyaltyId)||ERR('بطاقة الولاء غير موجودة'); }
      if(mode==='FREE'){ Auth.need('loyalty.redeem'); if(!card) ERR('الخدمة المجانية تتطلب بطاقة ولاء مؤهلة'); if(card.count<2) ERR('البطاقة غير مؤهلة للمكافأة بعد'); free=true; }
      else { if(S.settings.mussarPrice==null) ERR('سعر خدمة المصر غير مُعدّ — حدّده من الإعدادات أولًا'); price=S.settings.mussarPrice; if(!['CASH','CARD_POS','BANK_TRANSFER'].includes(method)) ERR('طريقة دفع غير صالحة'); Auth.need('payments.record'); }
      const id=Store.next('SVC','SVC-'); const sv={id, ticket:q.t, customerName:q.name, customerId:card?card.customerId:null, stylist:u, uid:Auth.me().id, start:q.startedAt, end:ts, ts, minutes:Core.mins(q.startedAt,ts), price, free, method:free?null:method, day:day.date, stamped:null};
      S.services.unshift(sv);
      if(!free) S.payments.unshift({id:Store.next('PAY','PAY-'),ts,day:day.date,ref:id,refType:'SERVICE',m:method,v:price,amount:price,uid:Auth.me().id});
      q.status='COMPLETED'; q.doneAt=ts; st.status='AVAILABLE'; st.ticket=null;
      S.queueEvents.unshift({ts,t:q.t,ev:'COMPLETED',by:u}); D.log('SERVICE_COMPLETE','serviceTransaction',id,(free?'مجانية (مكافأة ولاء)':'مدفوعة '+omr(price))+' · '+q.t);
      if(free) D._redeem(card, id); else if(card && card.count<2 && Auth.can('loyalty.stamp')) D.addStamp(card.id, id);
      D._svcNotice(sv);
      return sv; }); },
  _svcNotice(sv){ const data=D.invData('MUSSAR',sv); D.own(sv.free?'FREE_MUSSAR_INVOICE':'MUSSAR_INVOICE', sv.id, {msg:`${data.customer} · المصفف ${data.stylist} · التذكرة ${data.ticket} · ${sv.free?'مجانية (مكافأة ولاء) — فاتورة بقيمة صفر':'مدفوعة '+omr(sv.price)+' ر.ع '+PAY_METHODS[sv.method]} · ${data.loyalty}`, link:'/services/'+sv.id, entityType:'serviceTransaction', invoiceNumber:sv.id, data}); },
  noShow(uid){ Auth.need('queue.skip'); const {uid:u, st}=D._actor(uid); const q=D._myTicket(u); if(q.status!=='CALLED') ERR('الزبون حضر وبدأت الخدمة');
    const waited=Core.mins(q.calledAt); if(waited<S.settings.graceMinutes && !Auth.can('queue.manage')) ERR('لم تنتهِ مهلة الحضور ('+S.settings.graceMinutes+' دقائق) — مضى '+waited+' دقيقة');
    q.status='NO_SHOW'; q.doneAt=Core.now(); st.status='AVAILABLE'; st.ticket=null; S.queueEvents.unshift({ts:q.doneAt,t:q.t,ev:'NO_SHOW',by:u}); D.log('QUEUE_NO_SHOW','queueTicket',q.t); return q; },
  cancelTicket(t, reason, token){ const q=S.queue.find(x=>x.t===t)||ERR('التذكرة غير موجودة'); if(q.status!=='WAITING') ERR('لا يمكن إلغاء تذكرة في حالة '+q.status);
    if(token){ if(q.token!==token) ERR('لا يمكنك إلغاء تذكرة شخص آخر'); } else { Auth.need('queue.cancel'); if(!reason) ERR('سبب الإلغاء إلزامي'); }
    q.status='CANCELLED'; q.doneAt=Core.now(); q.cancelReason=reason||'ألغاها الزبون'; S.queueEvents.unshift({ts:q.doneAt,t,ev:'CANCELLED',by:token?'CUSTOMER':Auth.me().id}); D.log('QUEUE_CANCEL','queueTicket',t,q.cancelReason); return q; },
  estimate(ahead){ const D0=S.settings.serviceMinutes; const working=Object.entries(S.stylists).filter(([u,s])=>['AVAILABLE','BUSY'].includes(s.status));
    if(!working.length) return null;
    const recent=S.services.slice(0,10).filter(s=>s.minutes>0); const avg=recent.length? Math.round((sum(recent,s=>s.minutes)/recent.length + D0)/2) : D0;
    const free=working.map(([u,s])=>{ if(s.status!=='BUSY') return 0; const q=S.queue.find(q=>q.stylist===u && ['CALLED','IN_SERVICE'].includes(q.status)); if(!q) return 0; return q.status==='CALLED'? avg : Math.max(2, avg-Core.mins(q.startedAt)); });
    for(let k=0;k<ahead;k++){ free.sort((a,b)=>a-b); free[0]+=avg; } free.sort((a,b)=>a-b); return free[0]; },

  /* ===== الولاء ===== */
  loyaltyRegister(customerId, {name, phone}={}, self=false){
    if(!self){ D.me(); Auth.need('loyalty.create'); }
    let cu = customerId ? S.customers.find(c=>c.id===customerId) : null;
    if(!cu){ if(!name||!name.trim()) ERR('الاسم مطلوب'); cu={id:Core.uid('cu'),name:name.trim(),phone:(phone||'').trim(),email:'',created:Core.today(),prefs:{wa:true},self}; S.customers.unshift(cu); }
    if(S.loyaltyCards.some(c=>c.customerId===cu.id && c.status==='ACTIVE')) ERR('لدى هذا العميل بطاقة ولاء بالفعل');
    const n=(S.counters.LC=(S.counters.LC||0)+1); const tok=Math.random().toString(36).slice(2,6).toUpperCase();
    const card={id:'LC-'+tok+'-'+n, customerId:cu.id, count:0, cycle:1, lifetimePaid:0, redeemed:0, status:'ACTIVE', created:Core.now(), recovery:Math.random().toString(36).slice(2,8).toUpperCase()};
    S.loyaltyCards.unshift(card); D.log('LOYALTY_REGISTER','loyaltyCard',card.id,cu.name+(self?' (تسجيل ذاتي)':'')); return card; },
  addStamp(cardId, svcId){ D.me(); Auth.need('loyalty.stamp'); const c=S.loyaltyCards.find(x=>x.id===cardId)||ERR('البطاقة غير موجودة'); if(c.status!=='ACTIVE') ERR('البطاقة غير نشطة');
    const sv=S.services.find(s=>s.id===svcId)||ERR('اختر خدمة مصر مكتملة'); if(sv.free||!sv.price) ERR('الخدمات المجانية لا تمنح أختامًا'); if(sv.stamped) ERR('هذه الخدمة مختومة مسبقًا (منع التكرار)');
    if(c.count>=2) ERR('البطاقة مؤهلة للمكافأة — يجب استبدالها قبل إضافة أختام جديدة');
    const st={id:Core.uid('stp'),ts:Core.now(),card:c.id,svc:sv.id,cycle:c.cycle,n:c.count+1,status:'ACTIVE',uid:Auth.me().id}; S.loyaltyStamps.unshift(st); sv.stamped=c.id; c.count++; c.lifetimePaid++;
    if(!sv.customerId) sv.customerId=c.customerId;
    D.log('LOYALTY_STAMP','loyaltyStamp',st.id,c.id+' · ختم '+st.n+' ← '+sv.id); return st; },
  _redeem(c, svcId){ const r={id:Core.uid('rdm'),ts:Core.now(),card:c.id,svc:svcId,cycle:c.cycle,uid:Auth.me().id}; S.loyaltyRedemptions.unshift(r); c.count=0; c.cycle++; c.redeemed++; D.log('LOYALTY_REDEEM','loyaltyRedemption',r.id,c.id+' — بدأت دورة جديدة');
    D.own('LOYALTY_REDEEMED', r.id, {msg:`${c.id} · ${(S.customers.find(x=>x.id===c.customerId)||{}).name||''} · خدمة ${svcId} مجانية — بدأت دورة جديدة`, link:'/loyalty/history', entityType:'loyaltyRedemption', invoiceNumber:svcId}); return r; },
  redeemAtCounter(cardId, stylistUid){ D.me(); Auth.need('loyalty.redeem'); const day=D.needOpen(); const c=S.loyaltyCards.find(x=>x.id===cardId)||ERR('البطاقة غير موجودة'); if(c.count<2) ERR('غير مؤهلة للمكافأة');
    const id=Store.next('SVC','SVC-'); const ts=Core.now(); const sv={id,ticket:null,customerName:(S.customers.find(x=>x.id===c.customerId)||{}).name,customerId:c.customerId,stylist:stylistUid||Auth.me().id,uid:Auth.me().id,start:ts,end:ts,ts,minutes:0,price:0,free:true,method:null,day:day.date,stamped:null}; S.services.unshift(sv);
    D.log('SERVICE_COMPLETE','serviceTransaction',id,'مجانية (مكافأة ولاء) — فاتورة بقيمة صفر'); const r=D._redeem(c,id); D._svcNotice(sv); return r; },

  /* ===== بطاقات الهدايا ===== */
  issueGiftCard({v, m, recipient='', expiry=''}){ const me=D.me(); Auth.need('giftcards.create'); Auth.need('payments.record'); const day=D.needOpen(); D.int(v,'القيمة'); if(v<1000) ERR('أقل قيمة 1.000 ر.ع'); if(!['CASH','CARD_POS','BANK_TRANSFER'].includes(m)) ERR('طريقة دفع غير صالحة');
    const n=(S.counters.GC=(S.counters.GC||0)+1); const code='GC-'+n+'-'+Math.random().toString(36).slice(2,6).toUpperCase(); const ts=Core.now();
    const g={code, initial:v, balance:v, status:'ACTIVE', recipient, expiry:expiry||null, ts, uid:me.id}; S.giftCards.unshift(g);
    S.giftCardTx.unshift({id:Core.uid('gct'),ts,code,type:'ISSUE',v,ref:null,uid:me.id}); S.payments.unshift({id:Store.next('PAY','PAY-'),ts,day:day.date,ref:code,refType:'GIFTCARD_ISSUE',m,v,amount:v,uid:me.id});
    D.log('GIFTCARD_ISSUE','giftCard',code,omr(v)+' — التزام وليس إيرادًا');
    D.own('GIFTCARD_ISSUED', code, {msg:`${code} · ${omr(v)} ر.ع ${PAY_METHODS[m]}${recipient?' · إلى '+recipient:''} — التزام وليس إيرادًا`, link:'/gift-cards', entityType:'giftCard'}); return g; },
  /* ===== المنتجات والمخزون ===== */
  saveProduct(p){ D.me(); const isNew=!p.id; Auth.need(isNew?'inventory.create':'inventory.edit');
    if(!p.nameAr) ERR('اسم المنتج بالعربي مطلوب'); if(!p.sku) ERR('SKU مطلوب'); D.int(p.price,'سعر البيع'); if(p.cost!=null) D.int(p.cost,'التكلفة'); D.int(p.min,'الحد الأدنى');
    if(S.products.some(x=>x.id!==p.id && (x.sku===p.sku || (p.barcode && x.barcode===p.barcode)))) ERR('SKU أو الباركود مستخدم لمنتج آخر');
    if(isNew){ D.int(p.qty,'الكمية'); const n={...p,id:Core.uid('p'),active:true}; S.products.unshift(n); if(n.qty) S.inventoryMovements.unshift({id:Core.uid('mv'),ts:Core.now(),pid:n.id,type:'PURCHASE',q:n.qty,ref:'رصيد أول',uid:Auth.me().id,after:n.qty}); D.log('PRODUCT_CREATE','product',n.id,n.nameAr); return n; }
    const o=S.products.find(x=>x.id===p.id); const prev={price:o.price,cost:o.cost}; const {qty, ...rest}=p; Object.assign(o,rest); D.log('PRODUCT_EDIT','product',o.id,o.nameAr,{prev,next:{price:o.price,cost:o.cost}}); return o; },
  receiveStock(pid, q, ref){ D.me(); Auth.need('inventory.edit'); const p=S.products.find(x=>x.id===pid)||ERR('غير موجود'); D.int(q,'الكمية'); if(!q) ERR('أدخل الكمية'); p.qty+=q; S.inventoryMovements.unshift({id:Core.uid('mv'),ts:Core.now(),pid,type:'PURCHASE',q,ref:ref||'استلام بضاعة',uid:Auth.me().id,after:p.qty}); D.log('STOCK_RECEIVE','product',pid,'+'+q); return p; },
  archiveProduct(pid, on){ D.me(); Auth.need('inventory.archive'); const p=S.products.find(x=>x.id===pid); p.active=!on; D.log(on?'PRODUCT_ARCHIVE':'PRODUCT_RESTORE','product',pid,p.nameAr); return p; },
  saveRentalItem(r){ D.me(); const isNew=!r.id; Auth.need(isNew?'inventory.create':'inventory.edit'); if(!r.name||!r.code) ERR('الاسم والرمز مطلوبان'); D.int(r.price,'سعر الإيجار'); if(r.cost!=null) D.int(r.cost,'التكلفة');
    if(S.rentalItems.some(x=>x.id!==r.id && (x.code===r.code || (r.barcode && x.barcode===r.barcode)))) ERR('الرمز أو الباركود مستخدم');
    if(isNew){ const n={...r,id:Core.uid('ri'),status:'AVAILABLE'}; S.rentalItems.unshift(n); D.log('RENTAL_ITEM_CREATE','rentalItem',n.id,n.code); return n; }
    const o=S.rentalItems.find(x=>x.id===r.id); const {status,...rest}=r; Object.assign(o,rest); D.log('RENTAL_ITEM_EDIT','rentalItem',o.id,o.code); return o; },
  setRentalStatus(id, status){ D.me(); Auth.need('inventory.edit'); const o=S.rentalItems.find(x=>x.id===id); const ok={AVAILABLE:['MAINTENANCE','ARCHIVED'],MAINTENANCE:['AVAILABLE','ARCHIVED'],ARCHIVED:['AVAILABLE']}; if(!(ok[o.status]||[]).includes(status)) ERR('انتقال غير مسموح: '+o.status+' ← '+status); o.status=status; D.log('RENTAL_ITEM_STATUS','rentalItem',id,status); return o; },
  saveCategory(c){ D.me(); Auth.need(c.id?'inventory.edit':'inventory.create'); if(!c.name) ERR('الاسم مطلوب'); if(S.categories.some(x=>x.id!==c.id && x.name===c.name && x.type===c.type)) ERR('الفئة موجودة'); if(c.id){ Object.assign(S.categories.find(x=>x.id===c.id),c); } else S.categories.push({...c,id:Core.uid('cat')}); D.log('CATEGORY_SAVE','category',c.id||'new',c.name); },

  /* ===== العملاء ===== */
  saveCustomer(c){ D.me(); Auth.need(c.id?'customers.edit':'customers.create'); if(!c.name) ERR('الاسم مطلوب');
    if(!c.id){ const dup=S.customers.find(x=>x.phone && x.phone.replace(/\D/g,'')===String(c.phone).replace(/\D/g,'')); if(dup && !c.force) ERR('يوجد عميل بنفس الرقم: '+dup.name+' — لن يُدمج تلقائيًا لأن الرقم غير موثّق'); const n={...c,id:Core.uid('cu'),created:Core.today(),prefs:{wa:true}}; delete n.force; S.customers.unshift(n); D.log('CUSTOMER_CREATE','customer',n.id,n.name); return n; }
    const o=S.customers.find(x=>x.id===c.id); Object.assign(o,c); D.log('CUSTOMER_EDIT','customer',o.id,o.name); return o; },

  /* ===== المستخدمون والصلاحيات ===== */
  createUser({name,email,role}){ D.me(); Auth.need('users.create'); if(!name||!email) ERR('الاسم والبريد مطلوبان'); if(role==='SUPER_ADMIN') ERR('لا يمكن إنشاء مالك آخر من الواجهة'); if(S.users.some(u=>u.email===email)) ERR('البريد مستخدم');
    const u={id:Core.uid('u'),name,email,role,status:'INVITED',allow:[],deny:[],phone:'',salary:0}; S.users.push(u); if(role==='MUSSAR_STYLIST') S.stylists[u.id]={status:'OFF_DUTY'}; D.log('USER_CREATE','user',u.id,name+' · '+role); return u; },
  setUserStatus(uid, status){ const me=D.me(); const u=S.users.find(x=>x.id===uid); if(u.protected) ERR('حساب المالك محمي — لا يمكن إيقافه أو تعديله'); if(uid===me.id) ERR('لا يمكنك تغيير حالة حسابك'); Auth.need(status==='SUSPENDED'?'users.suspend':'users.edit');
    const prev=u.status; u.status=status; if(status==='SUSPENDED' && S.stylists[uid]) S.stylists[uid].status='OFF_DUTY'; D.log('USER_STATUS','user',uid,prev+' ← '+status,{prev:{status:prev},next:{status}}); return u; },
  setUserRole(uid, role){ const me=D.me(); Auth.need('users.edit'); const u=S.users.find(x=>x.id===uid); if(u.protected) ERR('حساب المالك محمي'); if(uid===me.id) ERR('لا يمكنك تغيير دورك بنفسك'); if(role==='SUPER_ADMIN') ERR('لا يمكن منح دور المالك');
    const rp=(ROLE_TEMPLATES[role]||S.customRoles.find(r=>r.id===role)).perms; const mine=Auth.perms(me); const extra=rp.filter(k=>!mine.has(k)); if(extra.length) ERR('لا يمكنك إسناد دور يحتوي صلاحيات لا تملكها: '+extra.slice(0,3).join('، '));
    const prev=u.role; u.role=role; u.allow=[]; u.deny=[]; if(role==='MUSSAR_STYLIST' && !S.stylists[uid]) S.stylists[uid]={status:'OFF_DUTY'}; D.log('USER_ROLE','user',uid,prev+' ← '+role,{prev:{role:prev},next:{role}});
    D.own('PERMISSION_CHANGED', 'role-'+Core.uid('e'), {msg:`${u.name}: الدور ${prev} ← ${role} · بواسطة ${me.name}`, link:'/audit', entityType:'user'}); return u; },
  setUserPerms(uid, allow, deny){ const me=D.me(); Auth.need('users.permissions.manage'); const u=S.users.find(x=>x.id===uid); if(u.protected) ERR('حساب المالك محمي'); if(uid===me.id) ERR('لا يمكنك تعديل صلاحياتك بنفسك (منع تصعيد الصلاحيات)');
    const mine=Auth.perms(me); const bad=allow.filter(k=>!mine.has(k)); if(bad.length) ERR('لا يمكنك منح صلاحيات لا تملكها: '+bad.join('، '));
    const prev={allow:u.allow,deny:u.deny}; u.allow=[...new Set(allow)]; u.deny=[...new Set(deny)]; D.log('USER_PERMISSIONS','userPermissions',uid,'منح '+u.allow.length+' · منع '+u.deny.length,{prev,next:{allow:u.allow,deny:u.deny}});
    D.own('PERMISSION_CHANGED', 'perm-'+Core.uid('e'), {msg:`${u.name}: منح إضافي [${u.allow.join('، ')||'—'}] · منع [${u.deny.join('، ')||'—'}] · بواسطة ${me.name}`, link:'/audit', entityType:'userPermissions'}); return u; },
  saveRole(r){ const me=D.me(); Auth.need('users.permissions.manage'); if(!r.n) ERR('اسم الدور مطلوب'); const mine=Auth.perms(me); const bad=r.perms.filter(k=>!mine.has(k)); if(bad.length) ERR('الدور يحتوي صلاحيات لا تملكها');
    if(r.id){ Object.assign(S.customRoles.find(x=>x.id===r.id), r); } else S.customRoles.push({...r,id:'CUSTOM_'+Math.random().toString(36).slice(2,6).toUpperCase()}); D.log('ROLE_SAVE','role',r.id||'new',r.n);
    D.own('PERMISSION_CHANGED', 'role-def-'+Core.uid('e'), {msg:`الدور «${r.n}» · ${r.perms.length} صلاحية · بواسطة ${me.name}`, link:'/roles', entityType:'role'}); },
  /* ===== الإعدادات ===== */
  saveSettings(patch, label='الإعدادات'){ D.me(); Auth.need('settings.edit'); const prev=JSON.parse(JSON.stringify(S.settings)); Object.assign(S.settings, patch); D.log('SETTINGS_EDIT','shopSettings','main',label,{prev:Object.fromEntries(Object.keys(patch).map(k=>[k,prev[k]])), next:patch}); App.applyBrand(); },
  trustDevice(uid, dev, on){ D.me(); Auth.need('security.manage'); const d=S.devices.find(x=>x.uid===uid && x.deviceId===dev); d.trusted=on; D.log(on?'DEVICE_TRUST':'DEVICE_UNTRUST','userDevice',dev,Auth.name(uid)); },

  /* ===== الرواتب والعمولات ===== */
  genSalaries(month){ D.me(); Auth.need('finance.salaries.manage'); let n=0; S.users.filter(u=>u.salary>0 && u.status!=='INVITED').forEach(u=>{ if(!S.salaries.some(s=>s.uid===u.id && s.month===month)){ S.salaries.push({id:Core.uid('sal'),uid:u.id,month,base:u.salary,adjust:0,status:'PENDING'}); n++; } }); if(!n) ERR('سجلات هذا الشهر موجودة مسبقًا'); D.log('SALARY_GENERATE','salaries',month,n+' موظف'); return n; },
  paySalary(id, m){ const me=D.me(); Auth.need('finance.salaries.manage'); const s=S.salaries.find(x=>x.id===id); if(s.status==='PAID') ERR('الراتب مدفوع مسبقًا — منع الدفع المكرر'); const v=s.base+(s.adjust||0); const e=D.addExpense({cat:'رواتب',desc:'راتب '+Auth.name(s.uid)+' — '+s.month,v,m}); s.status='PAID'; s.paidAt=Core.now(); s.method=m; s.expense=e.id; D.log('SALARY_PAY','salary',id,omr(v));
    D.own('SALARY_PAID', id, {msg:`${Auth.name(s.uid)} · ${s.month} · ${omr(v)} ر.ع ${PAY_METHODS[m]}`, link:'/finance/salaries', entityType:'salary'}); return s; },
  approveCommissions(month){ D.me(); Auth.need('finance.commissions.manage'); const c=S.settings.commission; if(c.mode==='DISABLED') ERR('سياسة العمولات غير مُفعّلة'); let n=0;
    Object.keys(S.stylists).forEach(uid=>{ if(S.commissions.some(x=>x.uid===uid && x.month===month)) return; const svcs=S.services.filter(s=>s.stylist===uid && !s.free && s.day.slice(0,7)===month && !s.reversed); if(!svcs.length) return; const v=c.mode==='FIXED_AMOUNT'? svcs.length*c.value : Math.round(sum(svcs,s=>s.price)*c.value/10000); S.commissions.push({id:Core.uid('com'),uid,month,count:svcs.length,v,status:'APPROVED',ts:Core.now()}); n++; });
    if(!n) ERR('لا توجد عمولات جديدة لهذا الشهر (أو اعتُمدت مسبقًا)'); D.log('COMMISSION_APPROVE','commissions',month,n+' مصفف'); return n; },
  payCommission(id, m){ D.me(); Auth.need('finance.commissions.manage'); const c=S.commissions.find(x=>x.id===id)||ERR('غير موجودة'); if(c.status==='PAID') ERR('العمولة مدفوعة مسبقًا'); const e=D.addExpense({cat:'عمولات',desc:'عمولة '+Auth.name(c.uid)+' — '+c.month,v:c.v,m}); c.status='PAID'; c.paidAt=Core.now(); c.expense=e.id;
    D.own('COMMISSION_PAID', id, {msg:`${Auth.name(c.uid)} · ${c.month} · ${omr(c.v)} ر.ع ${PAY_METHODS[m]}`, link:'/finance/commissions', entityType:'commission'}); return c; },
  /* أرشيف التقارير: لقطة ثابتة لا تُعاد حسابها لاحقًا */
  archiveReport({key, title, type, from, to, head, rows, summary, system=false, closingId=null}){ const me=D.me(); if(!system) Auth.need('reports.generate');
    const id=Store.next('RPT','RPT-',5); const rep={id, key, title, type, from, to, by:me.id, byName:me.name, ts:Core.now(), head, rows, summary, rowCount:rows.length, closingId, period:from===to?from:from+' → '+to};
    S.reportArchive.unshift(rep); D.log('REPORT_GENERATE','reportArchive',id,title+' · '+rep.period);
    D.own('REPORT_GENERATED', id, {msg:`${title} · الفترة ${rep.period} · ${summary}`, link:'/owner/reports', entityType:'reportArchive', reportId:id, data:{titleOverride:REPORT_TYPES[type].notice, reportName:title, reportType:type, period:rep.period, by:me.name, ts:rep.ts, ref:id, summary}}); return rep; },
};
