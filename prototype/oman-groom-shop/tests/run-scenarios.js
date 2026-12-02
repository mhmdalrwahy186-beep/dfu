// اختبارات سيناريوهات قواعد العمل داخل المتصفح — التشغيل: node tests/run-scenarios.js (يتطلب playwright)
// كل عملية تمر عبر D.tx (نفس مسار الواجهة) فتُطبّق محاكاة قواعد الأمان عند الإيداع.
const {chromium}=require('playwright');
const path=require('path');
const URL='file://'+path.resolve(__dirname,'..','index.html');
(async()=>{
  const b=await chromium.launch(); const p=await b.newPage({viewport:{width:1300,height:900}});
  const errs=[]; p.on('pageerror',e=>errs.push('PAGEERR '+e.message));
  await p.goto(URL+'#/login'); await p.waitForTimeout(600);
  const out=await p.evaluate(()=>{
    const out=[]; const as=u=>{ S.session=u?{uid:u,deviceId:'t'}:null; };
    const T=f=>D.tx(f);
    const ok=(n,f)=>{ try{ const r=T(f); out.push('PASS '+n); return r; }catch(e){ out.push('FAIL '+n+' :: '+e.message); } };
    const no=(n,f,re)=>{ try{ T(f); out.push('FAIL(no error) '+n); }catch(e){ out.push((re&&!re.test(e.message)?'FAIL(wrong msg) ':'PASS ')+n+' :: '+e.message); } };
    const chk=(n,c,extra='')=>out.push((c?'PASS ':'FAIL ')+n+(extra?' :: '+extra:''));
    const hasN=id=>S.notifications.some(n=>n.id===id && n.recipientRole==='OWNER');
    const T0=Core.today(), d=k=>Core.addDays(T0,k);

    /* ---------- V1.1: الإيجار داخلي فقط ---------- */
    chk('no public rental route', !ROUTES.some(r=>r.public && /rental/.test(r.path)), ROUTES.filter(r=>r.public).map(r=>r.path).join(' '));
    as(null);
    no('customer cannot create reservation',()=>D.createRental({customerId:'cu1',itemIds:['ri7'],from:d(10),to:d(11),payments:[]}),/تسجيل الدخول/);
    no('customer cannot modify reservation',()=>D.editRental(S.rentals[0].no,{from:d(20),to:d(21)}),/تسجيل الدخول/);
    no('customer cannot create sale',()=>D.createSale({lines:[{pid:'p3',q:1}],payments:[{m:'CASH',v:15000}]}),/تسجيل الدخول/);
    no('customer cannot record debt payment',()=>D.collectDebt(S.receivables[0].id,'CASH',1000),/تسجيل الدخول/);
    as('u4'); no('stylist cannot manage rentals',()=>D.createRental({customerId:'cu1',itemIds:['ri7'],from:d(10),to:d(11),payments:[]}),/صلاحية/);
    as('u3');
    const r1=ok('employee creates future reservation',()=>D.createRental({customerId:'cu1',itemIds:['ri7'],from:d(10),to:d(12),deposit:5000,payments:[{m:'CASH',v:5000},{m:'CARD_POS',v:5000,refNo:'POS-7781'}]}));
    chk('reservation records creator+time', r1 && r1.createdBy==='u3' && !!r1.ts);
    chk('owner notified: reservation/invoice', r1 && hasN('RENTAL_RESERVATION_CREATED:'+r1.no));
    no('overlapping reservation rejected',()=>D.createRental({customerId:'cu2',itemIds:['ri7'],from:d(11),to:d(13),payments:[]}),/محجوزة/);
    ok('non-overlapping reservation accepted',()=>D.createRental({customerId:'cu2',itemIds:['ri7'],from:d(13),to:d(14),payments:[]}));
    no('edit into overlap rejected',()=>D.editRental(r1.no,{from:d(12),to:d(14)}),/محجوزة/);
    ok('edit reservation dates',()=>D.editRental(r1.no,{from:d(8),to:d(9)}));
    chk('owner notified: modified', S.notifications.some(n=>n.eventType==='RENTAL_RESERVATION_MODIFIED'&&n.invoiceNumber===r1.no));
    no('salesperson discount on rental',()=>D.createRental({customerId:'cu1',itemIds:['ri3'],from:d(30),to:d(31),discount:1000,payments:[]}),/صلاحية/);
    // ملاحظة: المعاملة المرفوضة تستعيد المخزن كاملًا من اللقطة، لذا نعيد قراءة السجلات بعد كل خطوة
    const R1=()=>S.rentals.find(x=>x.no===r1.no);
    ok('ready for pickup',()=>D.markReady(r1.no)); chk('status READY_FOR_PICKUP', R1().status==='READY_FOR_PICKUP');
    ok('deliver',()=>D.deliverRental(r1.no)); chk('status RENTED + owner notified', R1().status==='RENTED' && hasN('RENTAL_DELIVERED:'+r1.no));
    no('duplicate delivery',()=>D.deliverRental(r1.no),/لا يمكن التسليم/);
    const rr=S.rentals.find(r=>r.items.length>=2 && r.status==='RENTED');
    ok('partial return',()=>D.returnRental(rr.no,[{rid:rr.items[0].rid,cond:'كما سُلّمت'}])); chk('status PARTIALLY_RETURNED + owner notified', rr.status==='PARTIALLY_RETURNED' && S.notifications.some(n=>n.eventType==='RENTAL_RETURNED'&&n.invoiceNumber===rr.no));
    no('duplicate return rejected',()=>D.returnRental(rr.no,[{rid:rr.items[0].rid,cond:'x'}]),/مسبقًا/);
    const od=S.rentals.find(r=>r.status==='OVERDUE'); chk('overdue detected + notified', od && hasN('RENTAL_OVERDUE:'+od.no), od&&od.no);

    /* ---------- V1.1: تسجيل المدفوعات يدويًا ---------- */
    const sale=(n,pays,c)=>ok(n,()=>D.createSale({customerId:c||'cu1',lines:[{pid:'p3',q:2}],payments:pays}));
    const s1=sale('manual cash',[{m:'CASH',v:30000}]); const s2=sale('manual card POS',[{m:'CARD_POS',v:30000,refNo:'R1'}]); const s3=sale('manual bank transfer',[{m:'BANK_TRANSFER',v:30000,refNo:'TRX9'}]);
    const s4=sale('mixed 10/15/5 = 30.000',[{m:'CASH',v:10000},{m:'CARD_POS',v:15000},{m:'BANK_TRANSFER',v:5000}]);
    chk('mixed: received 30.000, outstanding 0', s4 && s4.paid===30000 && !S.receivables.some(r=>r.ref===s4.no));
    chk('no card data stored', !JSON.stringify(S).match(/cvv|cardNumber|expiry"?:"?\d\d\/\d\d/i));
    as('u4'); no('stylist cannot sell',()=>D.createSale({lines:[{pid:'p3',q:1}],payments:[{m:'CASH',v:15000}]}),/صلاحية/);
    as('u3'); const u3=S.users.find(u=>u.id==='u3'); u3.deny=['payments.record'];
    no('payment without payments.record',()=>D.createSale({customerId:'cu1',lines:[{pid:'p3',q:1}],payments:[{m:'CASH',v:15000}]}),/تسجيل مبلغ/); u3.deny=[];

    /* ---------- V1.1: إشعارات المالك الإلزامية ---------- */
    [s1,s2,s3,s4].forEach(s=>chk('sale invoice notified '+s.no, hasN('SALE_INVOICE:'+s.no)));
    const n4=S.notifications.find(n=>n.id==='SALE_INVOICE:'+s4.no).data;
    chk('notification content (type/no/customer/total/received/outstanding/methods/employee/status)', n4.invoiceType==='SALES'&&n4.invoiceNumber===s4.no&&n4.customer&&n4.total===30000&&n4.received===30000&&n4.outstanding===0&&n4.methods.CASH===10000&&n4.methods.CARD_POS===15000&&n4.employee&&n4.status==='FINAL');
    const before=S.notifications.length; D.own('SALE_INVOICE', s4.no, {msg:'x'}); chk('duplicate notification prevented (deterministic id)', S.notifications.length===before);
    no('bypass: invoice written without notification',()=>{ S.sales.unshift({...s1, no:'SAL-999999'}); },/بلا إشعار المالك/);
    chk('bypass rolled back', !S.sales.some(s=>s.no==='SAL-999999'));
    no('employee cannot delete owner notification',()=>D.deleteNotification(S.notifications[0].id),/لا يمكن حذفها/);
    no('direct removal rejected by rules',()=>{ S.notifications.splice(S.notifications.findIndex(n=>n.mandatory),1); },/لا يمكن حذف/);
    no('direct edit rejected by rules',()=>{ S.notifications.find(n=>n.mandatory).messageAr='changed'; },/غير قابل للتعديل/);
    as('u3'); no('employee cannot mark owner notification read',()=>Ntf.mark('SALE_INVOICE:'+s1.no),/غير مصرح|صلاحية/);
    chk('salesperson cannot see owner notifications', !Ntf.list(S.users.find(u=>u.id==='u3')).some(n=>n.recipientRole==='OWNER'));
    chk('manager cannot see owner notifications by default', !Ntf.list(S.users.find(u=>u.id==='u1')).some(n=>n.recipientRole==='OWNER'));
    as('u0'); ok('owner marks read',()=>Ntf.mark('SALE_INVOICE:'+s1.no)); chk('read state separate, notification intact', Ntf.isRead(S.notifications.find(n=>n.id==='SALE_INVOICE:'+s1.no)) && hasN('SALE_INVOICE:'+s1.no) && S.sales.some(s=>s.no===s1.no));

    /* ---------- خدمات المصر والولاء (لا تزال تعمل) ---------- */
    as('u3'); const q=ok('customer queue registration',()=>D.queueJoin('زبون','+968 9111 2222','SELF','anon-test')); no('duplicate active ticket',()=>D.queueJoin('زبون','','SELF','anon-test'),/تذكرة نشطة/);
    const card=S.loyaltyCards[0]; const c0=card.count;
    as('u4'); ok('u4 complete paid',()=>D.completeService({mode:'PAID',method:'CASH',loyaltyId:card.id}));
    const sv=S.services[0]; chk('Mussar invoice notified (stylist/ticket/paid/loyalty)', hasN('MUSSAR_INVOICE:'+sv.id) && S.notifications.find(n=>n.id==='MUSSAR_INVOICE:'+sv.id).data.stylist==='سالم الحارثي');
    chk('loyalty stamp still works', card.count===c0+1, 'count '+card.count);
    ok('call',()=>D.callNext()); ok('start',()=>D.startService());
    if(card.count>=2){ ok('free third service',()=>D.completeService({mode:'FREE',loyaltyId:card.id})); const fs=S.services[0]; chk('free Mussar invoice + redemption notified', fs.free && hasN('FREE_MUSSAR_INVOICE:'+fs.id) && S.notifications.some(n=>n.eventType==='LOYALTY_REDEEMED')); chk('cycle reset', card.count===0); }
    else out.push('FAIL free third: card not eligible');

    /* ---------- التقارير والأرشيف ---------- */
    as('u2'); const g=REPORTS.fin.list[0]; const R=g[3](T0,T0);
    const rep=ok('formal report generation',()=>D.archiveReport({key:g[0],title:g[1],type:g[2],from:T0,to:T0,...R}));
    chk('report notified to owner', hasN('REPORT_GENERATED:'+rep.id));
    const nb=S.notifications.length; Arch.view(rep.id); UI.close(); chk('viewing archived report creates no notification', S.notifications.length===nb);
    const snap=JSON.stringify(rep.rows); as('u0'); T(()=>D.saveProduct({...S.products.find(x=>x.id==='p3'),price:99000})); chk('historical report unchanged after price change', JSON.stringify(S.reportArchive.find(x=>x.id===rep.id).rows)===snap);
    as('u3'); no('salesperson cannot archive reports',()=>D.archiveReport({key:'x',title:'x',type:'SALES',from:T0,to:T0,head:[],rows:[],summary:''}),/صلاحية/);
    chk('unauthorized users cannot access owner reports', !Auth.can('reports.archive.view',S.users.find(u=>u.id==='u3')) && !Auth.can('reports.archive.view',S.users.find(u=>u.id==='u4')));
    chk('owner can view invoices & reports remotely', Auth.can('owner.notifications.view',S.users.find(u=>u.id==='u0')) && Auth.can('reports.archive.view',S.users.find(u=>u.id==='u0')) && Auth.can('owner.monitoring.view',S.users.find(u=>u.id==='u0')));

    /* ---------- الاسترداد والإلغاء ---------- */
    as('u3'); ok('refund request',()=>D.requestApproval('PAYMENT_REFUND',s4.no,'إرجاع جزئي',{v:5000,m:'CASH'}));
    no('refund over received',()=>D.requestApproval('PAYMENT_REFUND',s3.no,'x',{v:999000,m:'CASH'}),/أكبر/);
    no('self-approve refund',()=>D.decide(S.approvals.find(a=>a.type==='PAYMENT_REFUND').id,true));
    as('u1'); ok('manager approves refund',()=>D.decide(S.approvals.find(a=>a.type==='PAYMENT_REFUND').id,true));
    chk('refund notified', S.notifications.some(n=>n.eventType==='REFUND_RECORDED'&&n.invoiceNumber===s4.no));
    as('u3'); ok('cancel request',()=>D.requestApproval('SALE_CANCEL',s1.no,'خطأ')); chk('cancel request notified', S.notifications.some(n=>n.eventType==='CANCEL_REQUESTED'&&n.invoiceNumber===s1.no));
    as('u1'); ok('cancel approved',()=>D.decide(S.approvals.find(a=>a.type==='SALE_CANCEL'&&a.ref===s1.no).id,true)); chk('cancel approved notified', S.notifications.some(n=>n.eventType==='CANCEL_APPROVED'&&n.invoiceNumber===s1.no));

    /* ---------- صلاحيات قائمة ---------- */
    no('manager edits own perms',()=>D.setUserPerms('u1',[],[]),/بنفسك/);
    ok('manager changes salesperson perms',()=>D.setUserPerms('u3',[],['sales.discount.apply'])); chk('permission change notified', S.notifications.some(n=>n.eventType==='PERMISSION_CHANGED'));
    no('manager grants owner perm',()=>D.setUserPerms('u3',['owner.notifications.view'],[]),/لا تملكها/);

    /* ---------- الإقفال اليومي ---------- */
    as('u4'); try{D.tx(()=>{D.callNext();D.startService();D.completeService({mode:'PAID',method:'CASH'})})}catch(e){}
    as('u5'); try{D.tx(()=>{D.startService();D.completeService({mode:'PAID',method:'CARD_POS'})})}catch(e){}
    as('u2'); const day=Fin.curDay(); const ex=Fin.expected(day);
    no('closing explicit zero required',()=>D.closeDay({cash:ex.cash,card:ex.card,bank:null}),/إلزامي/);
    const c=ok('closing with variance',()=>D.closeDay({cash:ex.cash-2000,card:ex.card+2000,bank:ex.bank,explanation:'نقص'}));
    chk('variance notified', c && hasN('VARIANCE_DETECTED:'+c.id));
    no('self-approve variance',()=>D.decide(S.approvals.find(a=>a.type==='CLOSING_VARIANCE').id,true));
    as('u1'); ok('manager approves variance',()=>D.decide(S.approvals.find(a=>a.type==='CLOSING_VARIANCE').id,true));
    const DY=S.businessDays.find(x=>x.id===day.id), C=S.dailyClosings.find(x=>x.id===c.id);
    chk('day closed + closing report archived + owner notified', DY.status==='CLOSED' && C.reportId && S.reportArchive.some(r=>r.id===C.reportId) && hasN('DAY_CLOSED:'+c.id) && hasN('REPORT_GENERATED:'+C.reportId));
    as('u3'); no('no sale after close',()=>D.createSale({customerId:'cu1',lines:[{pid:'p4',q:1}],payments:[{m:'CASH',v:12000}]}),/يوم العمل/);
    ok('open next day',()=>D.openDay(0,'',d(1))); chk('opening notified', hasN('DAY_OPENED:'+d(1)+'_MAIN'));
    as('u1'); ok('reopen request',()=>D.requestApproval('DAY_REOPEN',day.id,'تصحيح'));

    /* ---------- تغطية شاملة: كل فاتورة لها إشعار ---------- */
    chk('every sales invoice has owner notification', S.sales.every(s=>hasN('SALE_INVOICE:'+s.no)));
    chk('every rental invoice has owner notification', S.rentals.every(r=>hasN('RENTAL_RESERVATION_CREATED:'+r.no)));
    chk('every service invoice has owner notification', S.services.every(s=>hasN((s.free?'FREE_MUSSAR_INVOICE:':'MUSSAR_INVOICE:')+s.id)));
    chk('every archived report has owner notification', S.reportArchive.every(r=>hasN('REPORT_GENERATED:'+r.id)));
    chk('mandatory notification ids unique', new Set(S.notifications.map(n=>n.id)).size===S.notifications.length);
    Store.save(); return out;
  });
  console.log(out.join('\n'));
  // واجهة الزبون: الانضمام للطابور فقط
  await p.evaluate(()=>{ S.session=null; Store.save(); });
  await p.goto(URL+'#/queue/join'); await p.waitForTimeout(400);
  await p.fill('#j-n','زبون اختبار'); await p.fill('#j-p','92345678'); await p.check('#j-c'); await p.click('text=انضم للطابور'); await p.waitForTimeout(400);
  console.log((await p.evaluate(()=>location.hash))==='#/queue/track'?'PASS public queue join UI':'FAIL public queue join UI');
  await p.goto(URL+'#/rentals/new'); await p.waitForTimeout(300);
  console.log((await p.evaluate(()=>location.hash))==='#/login'?'PASS public user redirected away from rental booking':'FAIL rental page reachable without login');
  const failed=out.filter(l=>!l.startsWith('PASS')).length;
  console.log(errs.join('\n')||'no page errors'); console.log(`\n${out.filter(l=>l.startsWith('PASS')).length} passed, ${failed} failed`);
  await b.close(); process.exit(failed||errs.length?1:0);
})();
