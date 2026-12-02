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
  SALE_CANCEL:      {n:'إلغاء فاتورة مبيعات', perm:'sales.cancel.approve', req:'sales.cancel.request'},
  RENTAL_CANCEL:    {n:'إلغاء عقد إيجار', perm:'rentals.cancel.approve', req:'rentals.cancel.request'},
  INVENTORY_ADJUST: {n:'تعديل كمية مخزون', perm:'inventory.adjust.approve', req:'inventory.adjust.request'},
  CLOSING_VARIANCE: {n:'فرق في الإقفال اليومي', perm:'register.variance.approve', req:'register.close'},
  DAY_REOPEN:       {n:'إعادة فتح يوم مُقفل', perm:'register.variance.approve', req:'register.reopen'},
  LOYALTY_REVERSE:  {n:'عكس ختم ولاء', perm:'loyalty.reverse.approve', req:'loyalty.reverse.request'},
  ATTENDANCE_CORRECT:{n:'تصحيح حضور', perm:'attendance.correct.approve', req:'attendance.correct.request'},
  GIFTCARD_CANCEL:  {n:'إلغاء بطاقة هدية', perm:'sales.cancel.approve', req:'giftcards.cancel.request'},
  EXPENSE_APPROVAL: {n:'مصروف كبير', perm:'finance.expenses.edit', req:'finance.expenses.create'},
  SALARY_ADJUST:    {n:'تعديل راتب', perm:'finance.salaries.manage', req:'finance.salaries.view'},
};
const EXPENSE_APPROVAL_LIMIT = 100000; // 100.000 ر.ع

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
  depositsHeld(){ return sum(S.rentals.filter(r=>['RESERVED','DELIVERED','PARTIAL_RETURN'].includes(r.status)), r=>r.depositHeld); },
};

/* ---------------- العمليات ---------------- */
const D = {
  me(){ return Auth.me() || ERR('يجب تسجيل الدخول'); },
  log(action, entity, id, detail='', extra={}){ const me=Auth.me(); S.audit.unshift({id:Core.uid('aud'), ts:Core.now(), uid:me?me.id:'anon', name:me?me.name:'زبون (هوية مجهولة)', action, entity, entityId:id, detail, device:S.session?S.session.deviceId:'', ...extra}); if(S.audit.length>600) S.audit.length=600; },
  notify(to, title, body, link='', kind='info', dedupe=null){ if(dedupe && S.notifications.some(n=>n.dedupe===dedupe)) return; S.notifications.unshift({id:Core.uid('ntf'), ts:Core.now(), to, title, body, link, kind, read:false, dedupe}); },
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
      S.securityEvents.unshift({id:Core.uid('sec'), ts:Core.now(), uid, type:'NEW_DEVICE', device:dev, browser, os});
      D.notify('OWNER','دخول من جهاز جديد', `${u.name} · ${browser} على ${os} (${type})`, '/security', 'security');
    } else { const d=S.devices.find(d=>d.uid===uid && d.deviceId===dev); if(d) d.last=Core.now(); }
    D.log('AUTH_LOGIN','user',uid, browser+' · '+os);
  },

  /* ===== يوم العمل ===== */
  openDay(opening, note='', date=Core.today()){
    const me=D.me(); Auth.need('register.open'); D.int(opening,'رصيد الافتتاح');
    const cur=Fin.curDay(); if(cur && cur.status!=='CLOSED') ERR('يوجد يوم عمل مفتوح بالفعل لهذا الصندوق ('+cur.date+')');
    if(S.businessDays.some(d=>d.date===date && d.register==='MAIN')) ERR('يوم العمل '+date+' فُتح سابقًا. لإعادة فتحه استخدم طلب «إعادة فتح يوم» بموافقة الإدارة.');
    const d={id:date+'_MAIN', date, register:'MAIN', status:'OPEN', opening, note, openedBy:me.id, openedAt:Core.now()};
    S.businessDays.push(d); D.log('DAY_OPEN','businessDay',d.id,'رصيد افتتاح '+omr(opening)); return d;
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
      const P=(payments||[]).filter(p=>p.v); P.forEach(p=>{ if(!PAY_METHODS[p.m]) ERR('طريقة دفع غير معروفة'); D.int(p.v,'المبلغ'); if(p.m==='GIFT_CARD'){ Auth.need('giftcards.redeem'); const g=S.giftCards.find(g=>g.code===(p.code||'').trim().toUpperCase()); if(!g) ERR('رمز بطاقة الهدية غير صحيح'); if(g.status!=='ACTIVE') ERR('بطاقة الهدية غير نشطة'); if(g.expiry && g.expiry<Core.today()) ERR('بطاقة الهدية منتهية'); if(g.balance<p.v) ERR('رصيد بطاقة الهدية غير كافٍ ('+omr(g.balance)+')'); p.gc=g; } });
      const paid=sum(P,p=>p.v); if(paid>total) ERR('المبلغ المستلم أكبر من الإجمالي — سجّل الصافي بعد الباقي'); if(paid<total && !customerId) ERR('الدفع الجزئي (دين) يتطلب اختيار عميل');
      const no=Store.next('SAL','SAL-'); const ts=Core.now();
      const sale={no, ts, day:day.date, uid:me.id, customerId:customerId||null, lines:L, sub, discount, vat, total, paid, status:'FINAL', shop:{name:S.settings.shopName, phone:S.settings.phone, address:S.settings.address}};
      S.sales.unshift(sale);
      L.forEach(l=>{ const p=S.products.find(x=>x.id===l.pid); p.qty-=l.q; S.inventoryMovements.unshift({id:Core.uid('mv'),ts,pid:p.id,type:'SALE',q:-l.q,ref:no,uid:me.id,after:p.qty}); if(p.qty<=p.min) D.notify('MANAGERS','مخزون منخفض',p.nameAr+' — المتبقي '+p.qty,'/inventory','stock','low-'+p.id+'-'+p.qty); });
      P.forEach(p=>{ S.payments.unshift({id:Store.next('PAY','PAY-'),ts,day:day.date,ref:no,refType:'SALE',m:p.m,v:p.m==='GIFT_CARD'?-0:p.v,amount:p.v,uid:me.id, gc:p.gc?p.gc.code:null});
        if(p.gc){ p.gc.balance-=p.v; if(p.gc.balance===0) p.gc.status='USED'; S.giftCardTx.unshift({id:Core.uid('gct'),ts,code:p.gc.code,type:'REDEEM',v:-p.v,ref:no,uid:me.id}); } });
      // دفعات بطاقة الهدية لا تُحسب كمقبوضات جديدة (استهلاك التزام)
      S.payments.filter(x=>x.ref===no && x.m==='GIFT_CARD').forEach(x=>{ x.v=0; });
      if(paid<total) S.receivables.unshift({id:Core.uid('rcv'), ref:no, refType:'SALE', customerId, orig:total-paid, paid:0, status:'OPEN', day:day.date, ts});
      D.log('SALE_CREATE','salesInvoice',no,'إجمالي '+omr(total)+' · مستلم '+omr(paid));
      return sale;
    });
  },
  requestApproval(type, ref, reason, payload={}, prev=null){
    const me=D.me(); const T=APPROVAL_TYPES[type]||ERR('نوع طلب غير معروف'); Auth.need(T.req);
    if(!reason||!reason.trim()) ERR('السبب إلزامي');
    if(S.approvals.some(a=>a.type===type && a.ref===ref && a.status==='PENDING')) ERR('يوجد طلب معلّق مسبقًا لنفس العنصر');
    const a={id:Store.next('APR','APR-',4), type, ref, reason:reason.trim(), payload, prev, by:me.id, ts:Core.now(), status:'PENDING'};
    S.approvals.unshift(a); D.log('APPROVAL_REQUEST','approvalRequest',a.id,T.n+' · '+ref);
    D.notify('MANAGERS','طلب موافقة جديد',T.n+' — '+ref+' (من '+me.name+')','/approvals','approval'); return a;
  },
  decide(id, approve, note=''){
    const me=D.me(); const a=S.approvals.find(x=>x.id===id)||ERR('الطلب غير موجود'); const T=APPROVAL_TYPES[a.type];
    if(a.status!=='PENDING') ERR('تمت معالجة هذا الطلب مسبقًا ('+a.status+')');
    if(a.by===me.id) ERR('لا يمكنك اعتماد طلب قدّمته بنفسك — يجب أن يعتمده شخص آخر مخوّل');
    Auth.need(T.perm);
    a.approver=me.id; a.decidedAt=Core.now(); a.note=note;
    if(!approve){ a.status='REJECTED'; D.log('APPROVAL_REJECT','approvalRequest',a.id,T.n); D.notify(a.by,'رُفض طلبك',T.n+' — '+a.ref,'/approvals','approval'); return a; }
    a.status='APPROVED';
    try { a.result = D.execute(a) || 'تم'; a.status='EXECUTED'; a.executedAt=Core.now(); }
    catch(e){ a.result='فشل التنفيذ: '+e.message; D.log('APPROVAL_EXEC_FAIL','approvalRequest',a.id,e.message); throw e; }
    D.log('APPROVAL_EXECUTE','approvalRequest',a.id,T.n+' · '+a.ref,{approval:a.id});
    D.notify(a.by,'اعتُمد طلبك',T.n+' — '+a.ref,'/approvals','approval'); return a;
  },
  execute(a){
    const me=D.me(), ts=Core.now();
    switch(a.type){
      case 'SALE_CANCEL': { const s=S.sales.find(x=>x.no===a.ref)||ERR('الفاتورة غير موجودة'); if(s.status!=='FINAL') ERR('الفاتورة ليست نهائية');
        const day=D.needOpen(); s.status='CANCELLED'; s.cancelledBy=me.id; s.cancelApproval=a.id;
        s.lines.forEach(l=>{ const p=S.products.find(x=>x.id===l.pid); if(p){ p.qty+=l.q; S.inventoryMovements.unshift({id:Core.uid('mv'),ts,pid:p.id,type:'SALE_REVERSAL',q:l.q,ref:s.no,uid:me.id,after:p.qty}); } });
        S.payments.filter(p=>p.ref===s.no && p.refType==='SALE').forEach(p=>{ if(p.m==='GIFT_CARD'){ const g=S.giftCards.find(g=>g.code===p.gc); if(g){ g.balance+=p.amount; g.status='ACTIVE'; S.giftCardTx.unshift({id:Core.uid('gct'),ts,code:g.code,type:'REVERSAL',v:p.amount,ref:s.no,uid:me.id}); } return; }
          S.payments.unshift({id:Store.next('PAY','PAY-'),ts,day:day.date,ref:s.no,refType:'REFUND',m:p.m,v:-p.v,amount:-p.v,uid:me.id}); S.refunds.unshift({id:Core.uid('rf'),ts,ref:s.no,m:p.m,v:p.v,approval:a.id}); });
        S.receivables.filter(r=>r.ref===s.no && r.status==='OPEN').forEach(r=>r.status='CANCELLED');
        return 'أُلغيت الفاتورة وأُعيد المخزون وسُجّلت المرتجعات'; }
      case 'RENTAL_CANCEL': { const r=S.rentals.find(x=>x.no===a.ref)||ERR('العقد غير موجود'); if(r.status!=='RESERVED') ERR('لا يُلغى إلا عقد لم يُسلّم بعد'); const day=D.needOpen();
        r.status='CANCELLED'; r.items.forEach(it=>{ const ri=S.rentalItems.find(x=>x.id===it.rid); if(ri && ri.status==='RESERVED') ri.status='AVAILABLE'; });
        S.payments.filter(p=>p.ref===r.no && p.refType==='RENTAL').forEach(p=>{ S.payments.unshift({id:Store.next('PAY','PAY-'),ts,day:day.date,ref:r.no,refType:'REFUND',m:p.m,v:-p.v,amount:-p.v,uid:me.id}); });
        r.depositHeld=0; S.receivables.filter(x=>x.ref===r.no && x.status==='OPEN').forEach(x=>x.status='CANCELLED'); return 'أُلغي العقد وأُعيدت المبالغ'; }
      case 'INVENTORY_ADJUST': { const p=S.products.find(x=>x.id===a.payload.pid)||ERR('المنتج غير موجود'); if(p.qty+a.payload.delta<0) ERR('التعديل يجعل المخزون سالبًا'); p.qty+=a.payload.delta; S.inventoryMovements.unshift({id:Core.uid('mv'),ts,pid:p.id,type:'ADJUSTMENT',q:a.payload.delta,ref:a.id,uid:me.id,after:p.qty}); return 'تم تعديل الكمية إلى '+p.qty; }
      case 'CLOSING_VARIANCE': { const c=S.dailyClosings.find(x=>x.id===a.ref)||ERR('تقرير الإقفال غير موجود'); D._finalizeClosing(c, a.id); return 'تم اعتماد الفرق وإقفال اليوم'; }
      case 'DAY_REOPEN': { const d=S.businessDays.find(x=>x.id===a.ref)||ERR('اليوم غير موجود'); if(d.status!=='CLOSED') ERR('اليوم ليس مُقفلًا'); const cur=Fin.curDay(); if(cur!==d && cur.status!=='CLOSED') ERR('أقفل اليوم الحالي أولًا'); d.status='OPEN'; d.reopenedAt=ts; d.reopenApproval=a.id; const c=S.dailyClosings.find(x=>x.dayId===d.id && x.status==='FINAL'); if(c){ c.status='SUPERSEDED'; } S.businessDays.splice(S.businessDays.indexOf(d),1); S.businessDays.push(d); return 'أُعيد فتح اليوم — تقرير الإقفال الأصلي محفوظ كنسخة سابقة'; }
      case 'LOYALTY_REVERSE': { const st=S.loyaltyStamps.find(x=>x.id===a.ref)||ERR('الختم غير موجود'); if(st.status!=='ACTIVE') ERR('الختم معكوس مسبقًا'); const c=S.loyaltyCards.find(x=>x.id===st.card);
        if(st.cycle<c.cycle){ st.status='REVERSED_FLAGGED'; D.notify('MANAGERS','حالة ولاء تحتاج مراجعة','الختم المعكوس استُخدم ضمن مكافأة مُستبدلة مسبقًا — '+c.id,'/loyalty/history','loyalty'); return 'المكافأة استُبدلت مسبقًا — أُحيلت الحالة لمراجعة المدير'; }
        st.status='REVERSED'; c.count=Math.max(0,c.count-1); c.lifetimePaid=Math.max(0,c.lifetimePaid-1); const sv=S.services.find(s=>s.id===st.svc); if(sv) sv.stamped=null; return 'عُكس الختم وحُدّثت الأهلية'; }
      case 'ATTENDANCE_CORRECT': { const r=S.attendance.find(x=>x.id===a.payload.recId)||ERR('السجل غير موجود'); r[a.payload.field]=a.payload.value; r.corrected=a.id; return 'تم تصحيح السجل'; }
      case 'GIFTCARD_CANCEL': { const g=S.giftCards.find(x=>x.code===a.ref)||ERR('البطاقة غير موجودة'); if(g.status!=='ACTIVE') ERR('البطاقة غير نشطة'); const day=D.needOpen(); if(g.balance>0) S.payments.unshift({id:Store.next('PAY','PAY-'),ts,day:day.date,ref:g.code,refType:'REFUND',m:'CASH',v:-g.balance,amount:-g.balance,uid:me.id}); S.giftCardTx.unshift({id:Core.uid('gct'),ts,code:g.code,type:'CANCEL',v:-g.balance,ref:a.id,uid:me.id}); g.balance=0; g.status='CANCELLED'; return 'أُلغيت البطاقة ورُدّ الرصيد نقدًا'; }
      case 'EXPENSE_APPROVAL': { const e=S.expenses.find(x=>x.id===a.ref)||ERR('المصروف غير موجود'); if(e.m==='CASH') D.needOpen(); e.status='RECORDED'; e.day=(Fin.openDay()||Fin.curDay()).date; return 'اعتُمد المصروف'; }
      case 'SALARY_ADJUST': { const s=S.salaries.find(x=>x.id===a.ref)||ERR('سجل الراتب غير موجود'); if(s.status==='PAID') ERR('الراتب مدفوع'); s.adjust=(s.adjust||0)+a.payload.delta; return 'عُدّل الراتب'; }
    }
    ERR('لا يوجد منفّذ لهذا النوع');
  },

  /* ===== الإيجار ===== */
  createRental({customerId, itemIds, from, to, deposit=0, payments, conds={}, photos={}, idem}){
    return D.idem(idem, ()=>{
      const me=D.me(); Auth.need('rentals.create'); const day=D.needOpen();
      if(!customerId) ERR('اختر العميل'); if(!itemIds||!itemIds.length) ERR('أضف قطعة واحدة على الأقل');
      if(!from||!to||to<from) ERR('فترة الإيجار غير صحيحة');
      const items=itemIds.map(id=>{ const ri=S.rentalItems.find(x=>x.id===id)||ERR('قطعة غير موجودة');
        if(ri.status!=='AVAILABLE') ERR('القطعة غير متاحة: '+ri.name+' ('+ri.code+')');
        const clash=S.rentals.find(r=>['RESERVED','DELIVERED','PARTIAL_RETURN'].includes(r.status) && r.items.some(i=>i.rid===id && !i.returned) && !(to<r.from || from>r.to));
        if(clash) ERR('تداخل حجز: '+ri.code+' محجوزة في '+clash.no);
        return {rid:id, code:ri.code, name:ri.name, price:ri.price, condOut:conds[id]||ri.cond, photosOut:photos[id]||0, returned:false}; });
      const charges=sum(items,i=>i.price); D.int(deposit,'التأمين');
      const P=(payments||[]).filter(p=>p.v); P.forEach(p=>{ if(!PAY_METHODS[p.m]||p.m==='GIFT_CARD') ERR('طريقة دفع غير مدعومة في الإيجار'); D.int(p.v,'المبلغ'); });
      const paid=sum(P,p=>p.v); if(paid>charges+deposit) ERR('المبلغ المستلم أكبر من المطلوب');
      const depositHeld=Math.min(paid,deposit);
      const no=Store.next('RNT','RNT-'), ts=Core.now();
      const r={no, ts, day:day.date, uid:me.id, customerId, from, to, items, charges, deposit, depositHeld, paid, status:'RESERVED', terms:S.settings.rentalTerms, shop:{name:S.settings.shopName,phone:S.settings.phone,address:S.settings.address}};
      S.rentals.unshift(r);
      items.forEach(i=>{ const ri=S.rentalItems.find(x=>x.id===i.rid); ri.status='RESERVED'; });
      let depLeft=depositHeld; P.forEach(p=>{ const dp=Math.min(depLeft,p.v); depLeft-=dp; S.payments.unshift({id:Store.next('PAY','PAY-'),ts,day:day.date,ref:no,refType:'RENTAL',m:p.m,v:p.v,amount:p.v,depositPart:dp,uid:me.id}); });
      const owed=charges-(paid-depositHeld); if(owed>0) S.receivables.unshift({id:Core.uid('rcv'),ref:no,refType:'RENTAL',customerId,orig:owed,paid:0,status:'OPEN',day:day.date,ts,due:to});
      D.log('RENTAL_CREATE','rentalInvoice',no,items.map(i=>i.code).join('، ')+' · '+omr(charges));
      return r;
    });
  },
  deliverRental(no){ D.me(); Auth.need('rentals.deliver'); const r=S.rentals.find(x=>x.no===no)||ERR('العقد غير موجود'); if(r.status!=='RESERVED') ERR('لا يمكن التسليم: حالة العقد '+r.status);
    r.status='DELIVERED'; r.deliveredAt=Core.now(); r.items.forEach(i=>{ S.rentalItems.find(x=>x.id===i.rid).status='RENTED'; S.inventoryMovements.unshift({id:Core.uid('mv'),ts:r.deliveredAt,rid:i.rid,type:'RENTAL_DELIVERY',q:-1,ref:no,uid:Auth.me().id}); });
    D.log('RENTAL_DELIVER','rentalInvoice',no); return r; },
  returnRental(no, rets, {refund=0, method='CASH', damageFee=0}={}){
    const me=D.me(); Auth.need('rentals.return'); const r=S.rentals.find(x=>x.no===no)||ERR('العقد غير موجود'); if(!['DELIVERED','PARTIAL_RETURN'].includes(r.status)) ERR('العقد ليس في حالة تسليم');
    if(!rets.length) ERR('اختر قطعة واحدة على الأقل'); const ts=Core.now();
    rets.forEach(x=>{ const it=r.items.find(i=>i.rid===x.rid)||ERR('القطعة ليست ضمن العقد'); if(it.returned) ERR('القطعة '+it.code+' مُرجعة مسبقًا'); it.returned=true; it.condIn=x.cond; it.photosIn=x.photos||0; it.returnedAt=ts;
      const ri=S.rentalItems.find(y=>y.id===x.rid); ri.status=x.maintenance?'MAINTENANCE':'AVAILABLE'; ri.cond=x.cond; S.inventoryMovements.unshift({id:Core.uid('mv'),ts,rid:ri.id,type:x.maintenance?'MAINTENANCE':'RENTAL_RETURN',q:1,ref:no,uid:me.id}); });
    const all=r.items.every(i=>i.returned); r.status=all?'RETURNED':'PARTIAL_RETURN';
    if(all){ D.int(refund,'المسترد'); D.int(damageFee,'رسوم التلف'); if(refund+damageFee>r.depositHeld) ERR('المسترد + الخصم أكبر من التأمين المحتجز ('+omr(r.depositHeld)+')');
      if(refund>0){ const day=D.needOpen(); S.payments.unshift({id:Store.next('PAY','PAY-'),ts,day:day.date,ref:no,refType:'DEPOSIT_REFUND',m:method,v:-refund,amount:-refund,uid:me.id}); }
      if(damageFee>0){ r.damageFee=damageFee; r.returnDay=(Fin.openDay()||Fin.curDay()).date; }
      r.depositRefunded=refund; r.depositHeld=0; r.returnedAt=ts; }
    D.log('RENTAL_RETURN','rentalReturn',no,(all?'إرجاع كامل':'إرجاع جزئي')+' · '+rets.length+' قطعة'); return r; },

  /* ===== الديون والمصروفات والصندوق ===== */
  collectDebt(id, m, v){ const me=D.me(); Auth.need('finance.debts.collect'); const day=D.needOpen(); const r=S.receivables.find(x=>x.id===id)||ERR('الدين غير موجود'); if(r.status!=='OPEN') ERR('الدين ليس مفتوحًا');
    D.int(v,'المبلغ'); if(!v) ERR('أدخل مبلغًا'); if(v>r.orig-r.paid) ERR('المبلغ أكبر من المتبقي ('+omr(r.orig-r.paid)+') — لا يُسمح بالدفع الزائد'); if(!['CASH','CARD_POS','BANK_TRANSFER'].includes(m)) ERR('طريقة دفع غير صالحة');
    const ts=Core.now(); r.paid+=v; if(r.paid===r.orig) r.status='PAID';
    const pid=Store.next('PAY','PAY-'); S.payments.unshift({id:pid,ts,day:day.date,ref:r.ref,refType:'DEBT',m,v,amount:v,uid:me.id}); S.debtCollections.unshift({id:Core.uid('dc'),ts,rcv:id,ref:r.ref,m,v,uid:me.id,pay:pid});
    D.log('DEBT_COLLECT','receivable',r.ref,omr(v)+' · '+PAY_METHODS[m]); return r; },
  addExpense({cat, desc, v, m, receipt=null}){ const me=D.me(); Auth.need('finance.expenses.create'); D.int(v,'المبلغ'); if(!v) ERR('أدخل المبلغ'); if(!cat) ERR('اختر الفئة'); if(!['CASH','CARD_POS','BANK_TRANSFER'].includes(m)) ERR('طريقة دفع غير صالحة');
    const day=m==='CASH'?D.needOpen():(Fin.openDay()||Fin.curDay()||ERR('لا يوجد يوم عمل'));
    const e={id:Store.next('EXP','EXP-',5), ts:Core.now(), day:day.date, cat, desc, v, m, uid:me.id, receipt, status: v>=EXPENSE_APPROVAL_LIMIT?'PENDING_APPROVAL':'RECORDED'};
    S.expenses.unshift(e); D.log('EXPENSE_CREATE','expense',e.id,cat+' · '+omr(v));
    if(e.status==='PENDING_APPROVAL'){ const T=APPROVAL_TYPES.EXPENSE_APPROVAL; S.approvals.unshift({id:Store.next('APR','APR-',4),type:'EXPENSE_APPROVAL',ref:e.id,reason:'مصروف يتجاوز '+omr(EXPENSE_APPROVAL_LIMIT)+' ر.ع: '+desc,payload:{},by:me.id,ts:Core.now(),status:'PENDING'}); D.notify('MANAGERS','طلب موافقة جديد',T.n+' — '+e.id,'/approvals','approval'); }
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
    const st=ex.st;
    const c={id:'CLS-'+day.date, dayId:day.id, date:day.date, ts:Core.now(), uid:me.id, opening:day.opening,
      expected:{cash:ex.cash,card:ex.card,bank:ex.bank}, actual:{cash,card,bank}, variance:v, explanation, evidence,
      report:{retail:st.retail,rent:st.rent,mus:st.mus,revenue:st.revenue,cash:st.cash,card:st.card,bank:st.bank,exp:st.exp,cogs:st.cogs,cogsMissing:st.cogsMissing,gross:st.gross,net:st.net,paidSvc:st.paidSvc,freeSvc:st.freeSvc,outstanding:Fin.outstanding(),add:ex.add,wd:ex.wd},
      status: mismatch?'PENDING_APPROVAL':'FINAL'};
    S.dailyClosings.unshift(c);
    if(mismatch){ day.status='CLOSING_PENDING'; D.log('CLOSING_SUBMIT','dailyClosing',c.id,'بانتظار اعتماد الفرق'); S.approvals.unshift({id:Store.next('APR','APR-',4),type:'CLOSING_VARIANCE',ref:c.id,reason:explanation,payload:{variance:v},by:me.id,ts:Core.now(),status:'PENDING'}); D.notify('MANAGERS','طلب موافقة جديد','فرق في إقفال '+day.date+' — '+me.name,'/approvals','approval'); }
    else D._finalizeClosing(c, null);
    return c; },
  _finalizeClosing(c, approvalId){ const day=S.businessDays.find(d=>d.id===c.dayId); c.status='FINAL'; c.finalAt=Core.now(); c.approval=approvalId; day.status='CLOSED'; day.closedBy=c.uid; day.closedAt=c.finalAt;
    const r=c.report; const i=S.dailyStatistics.findIndex(x=>x.date===c.date); const row={date:c.date,retail:r.retail,rent:r.rent,mus:r.mus,cash:r.cash,card:r.card,bank:r.bank,exp:r.exp,paidSvc:r.paidSvc,freeSvc:r.freeSvc}; if(i>=0) S.dailyStatistics[i]=row; else S.dailyStatistics.push(row);
    D.notify('OWNER','تقرير الإقفال اليومي — '+c.date, `الإيراد ${omr(r.revenue)} · نقد ${omr(c.actual.cash)} · بطاقة ${omr(c.actual.card)} · تحويل ${omr(c.actual.bank)}${(c.variance.cash||c.variance.card||c.variance.bank)?' · يوجد فرق معتمد':''} — أقفله ${Auth.name(c.uid)}`, '/register/history', 'closing', 'close-'+c.id+'-'+(c.finalAt));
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
      else { if(S.settings.mussarPrice==null) ERR('سعر خدمة المصر غير مُعدّ — حدّده من الإعدادات أولًا'); price=S.settings.mussarPrice; if(!['CASH','CARD_POS','BANK_TRANSFER'].includes(method)) ERR('طريقة دفع غير صالحة'); }
      const id=Store.next('SVC','SVC-'); const sv={id, ticket:q.t, customerName:q.name, customerId:card?card.customerId:null, stylist:u, uid:Auth.me().id, start:q.startedAt, end:ts, minutes:Core.mins(q.startedAt,ts), price, free, method:free?null:method, day:day.date, stamped:null};
      S.services.unshift(sv);
      if(!free) S.payments.unshift({id:Store.next('PAY','PAY-'),ts,day:day.date,ref:id,refType:'SERVICE',m:method,v:price,amount:price,uid:Auth.me().id});
      q.status='COMPLETED'; q.doneAt=ts; st.status='AVAILABLE'; st.ticket=null;
      S.queueEvents.unshift({ts,t:q.t,ev:'COMPLETED',by:u}); D.log('SERVICE_COMPLETE','serviceTransaction',id,(free?'مجانية (مكافأة ولاء)':'مدفوعة '+omr(price))+' · '+q.t);
      if(free) D._redeem(card, id); else if(card && card.count<2 && Auth.can('loyalty.stamp')) D.addStamp(card.id, id);
      return sv; }); },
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
  _redeem(c, svcId){ const r={id:Core.uid('rdm'),ts:Core.now(),card:c.id,svc:svcId,cycle:c.cycle,uid:Auth.me().id}; S.loyaltyRedemptions.unshift(r); c.count=0; c.cycle++; c.redeemed++; D.log('LOYALTY_REDEEM','loyaltyRedemption',r.id,c.id+' — بدأت دورة جديدة'); return r; },
  redeemAtCounter(cardId, stylistUid){ D.me(); Auth.need('loyalty.redeem'); const day=D.needOpen(); const c=S.loyaltyCards.find(x=>x.id===cardId)||ERR('البطاقة غير موجودة'); if(c.count<2) ERR('غير مؤهلة للمكافأة');
    const id=Store.next('SVC','SVC-'); const ts=Core.now(); S.services.unshift({id,ticket:null,customerName:(S.customers.find(x=>x.id===c.customerId)||{}).name,customerId:c.customerId,stylist:stylistUid||Auth.me().id,uid:Auth.me().id,start:ts,end:ts,minutes:0,price:0,free:true,method:null,day:day.date,stamped:null});
    D.log('SERVICE_COMPLETE','serviceTransaction',id,'مجانية (مكافأة ولاء) — فاتورة بقيمة صفر'); return D._redeem(c,id); },

  /* ===== بطاقات الهدايا ===== */
  issueGiftCard({v, m, recipient='', expiry=''}){ const me=D.me(); Auth.need('giftcards.create'); const day=D.needOpen(); D.int(v,'القيمة'); if(v<1000) ERR('أقل قيمة 1.000 ر.ع'); if(!['CASH','CARD_POS','BANK_TRANSFER'].includes(m)) ERR('طريقة دفع غير صالحة');
    const n=(S.counters.GC=(S.counters.GC||0)+1); const code='GC-'+n+'-'+Math.random().toString(36).slice(2,6).toUpperCase(); const ts=Core.now();
    const g={code, initial:v, balance:v, status:'ACTIVE', recipient, expiry:expiry||null, ts, uid:me.id}; S.giftCards.unshift(g);
    S.giftCardTx.unshift({id:Core.uid('gct'),ts,code,type:'ISSUE',v,ref:null,uid:me.id}); S.payments.unshift({id:Store.next('PAY','PAY-'),ts,day:day.date,ref:code,refType:'GIFTCARD_ISSUE',m,v,amount:v,uid:me.id});
    D.log('GIFTCARD_ISSUE','giftCard',code,omr(v)+' — التزام وليس إيرادًا'); return g; },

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
    const prev=u.role; u.role=role; u.allow=[]; u.deny=[]; if(role==='MUSSAR_STYLIST' && !S.stylists[uid]) S.stylists[uid]={status:'OFF_DUTY'}; D.log('USER_ROLE','user',uid,prev+' ← '+role,{prev:{role:prev},next:{role}}); return u; },
  setUserPerms(uid, allow, deny){ const me=D.me(); Auth.need('users.permissions.manage'); const u=S.users.find(x=>x.id===uid); if(u.protected) ERR('حساب المالك محمي'); if(uid===me.id) ERR('لا يمكنك تعديل صلاحياتك بنفسك (منع تصعيد الصلاحيات)');
    const mine=Auth.perms(me); const bad=allow.filter(k=>!mine.has(k)); if(bad.length) ERR('لا يمكنك منح صلاحيات لا تملكها: '+bad.join('، '));
    const prev={allow:u.allow,deny:u.deny}; u.allow=[...new Set(allow)]; u.deny=[...new Set(deny)]; D.log('USER_PERMISSIONS','userPermissions',uid,'منح '+u.allow.length+' · منع '+u.deny.length,{prev,next:{allow:u.allow,deny:u.deny}}); return u; },
  saveRole(r){ D.me(); Auth.need('users.permissions.manage'); if(!r.n) ERR('اسم الدور مطلوب'); const mine=Auth.perms(Auth.me()); const bad=r.perms.filter(k=>!mine.has(k)); if(bad.length) ERR('الدور يحتوي صلاحيات لا تملكها');
    if(r.id){ Object.assign(S.customRoles.find(x=>x.id===r.id), r); } else S.customRoles.push({...r,id:'CUSTOM_'+Math.random().toString(36).slice(2,6).toUpperCase()}); D.log('ROLE_SAVE','role',r.id||'new',r.n); },

  /* ===== الإعدادات ===== */
  saveSettings(patch, label='الإعدادات'){ D.me(); Auth.need('settings.edit'); const prev=JSON.parse(JSON.stringify(S.settings)); Object.assign(S.settings, patch); D.log('SETTINGS_EDIT','shopSettings','main',label,{prev:Object.fromEntries(Object.keys(patch).map(k=>[k,prev[k]])), next:patch}); App.applyBrand(); },
  trustDevice(uid, dev, on){ D.me(); Auth.need('security.manage'); const d=S.devices.find(x=>x.uid===uid && x.deviceId===dev); d.trusted=on; D.log(on?'DEVICE_TRUST':'DEVICE_UNTRUST','userDevice',dev,Auth.name(uid)); },

  /* ===== الرواتب والعمولات ===== */
  genSalaries(month){ D.me(); Auth.need('finance.salaries.manage'); let n=0; S.users.filter(u=>u.salary>0 && u.status!=='INVITED').forEach(u=>{ if(!S.salaries.some(s=>s.uid===u.id && s.month===month)){ S.salaries.push({id:Core.uid('sal'),uid:u.id,month,base:u.salary,adjust:0,status:'PENDING'}); n++; } }); if(!n) ERR('سجلات هذا الشهر موجودة مسبقًا'); D.log('SALARY_GENERATE','salaries',month,n+' موظف'); return n; },
  paySalary(id, m){ const me=D.me(); Auth.need('finance.salaries.manage'); const s=S.salaries.find(x=>x.id===id); if(s.status==='PAID') ERR('الراتب مدفوع مسبقًا — منع الدفع المكرر'); const v=s.base+(s.adjust||0); const e=D.addExpense({cat:'رواتب',desc:'راتب '+Auth.name(s.uid)+' — '+s.month,v,m}); s.status='PAID'; s.paidAt=Core.now(); s.method=m; s.expense=e.id; D.log('SALARY_PAY','salary',id,omr(v)); return s; },
  approveCommissions(month){ D.me(); Auth.need('finance.commissions.manage'); const c=S.settings.commission; if(c.mode==='DISABLED') ERR('سياسة العمولات غير مُفعّلة'); let n=0;
    Object.keys(S.stylists).forEach(uid=>{ if(S.commissions.some(x=>x.uid===uid && x.month===month)) return; const svcs=S.services.filter(s=>s.stylist===uid && !s.free && s.day.slice(0,7)===month && !s.reversed); if(!svcs.length) return; const v=c.mode==='FIXED_AMOUNT'? svcs.length*c.value : Math.round(sum(svcs,s=>s.price)*c.value/10000); S.commissions.push({id:Core.uid('com'),uid,month,count:svcs.length,v,status:'APPROVED',ts:Core.now()}); n++; });
    if(!n) ERR('لا توجد عمولات جديدة لهذا الشهر (أو اعتُمدت مسبقًا)'); D.log('COMMISSION_APPROVE','commissions',month,n+' مصفف'); return n; },
};
