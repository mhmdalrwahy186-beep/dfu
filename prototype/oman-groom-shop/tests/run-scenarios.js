// اختبارات سيناريوهات قواعد العمل داخل المتصفح — التشغيل: node tests/run-scenarios.js (يتطلب playwright)
const {chromium}=require('playwright');
(async()=>{const b=await chromium.launch();const p=await b.newPage({viewport:{width:1300,height:900}});
const errs=[];p.on('pageerror',e=>errs.push('PAGEERR '+e.message));
await p.goto('file://'+require('path').resolve(__dirname,'..','index.html')+'#/login');await p.waitForTimeout(600);
const res=await p.evaluate(()=>{
 const out=[]; const as=u=>{S.session={uid:u,deviceId:'t'}}; const ok=(n,f)=>{try{const r=f();out.push('PASS '+n);return r;}catch(e){out.push('FAIL '+n+' :: '+e.message);}}; const no=(n,f,re)=>{try{f();out.push('FAIL(no error) '+n);}catch(e){out.push((re&&!re.test(e.message)?'FAIL(wrong msg) ':'PASS ')+n+' :: '+e.message);}};
 as('u3');
 no('salesperson discount',()=>D.createSale({lines:[{pid:'p3',q:1}],discount:500,payments:[{m:'CASH',v:14500}]}),/صلاحية/);
 no('price override',()=>D.createSale({lines:[{pid:'p3',q:1,price:1000}],payments:[{m:'CASH',v:1000}]}),/صلاحية/);
 no('partial w/o customer',()=>D.createSale({lines:[{pid:'p3',q:1}],payments:[{m:'CASH',v:1000}]}),/عميل/);
 no('overpay',()=>D.createSale({lines:[{pid:'p3',q:1}],payments:[{m:'CASH',v:99000}]}),/أكبر/);
 no('stock exceed',()=>D.createSale({lines:[{pid:'p2',q:99}],payments:[{m:'CASH',v:1}]}),/المخزون/);
 const q0=S.products.find(x=>x.id==='p3').qty;
 const s=ok('sale mixed',()=>D.createSale({customerId:'cu1',lines:[{pid:'p3',q:2}],payments:[{m:'CASH',v:10000},{m:'CARD_POS',v:20000}],idem:'k1'}));
 const s2=D.createSale({customerId:'cu1',lines:[{pid:'p3',q:2}],payments:[{m:'CASH',v:10000},{m:'CARD_POS',v:20000}],idem:'k1'});
 out.push((s2.no===s.no?'PASS':'FAIL')+' idempotent same invoice '+s.no);
 out.push((S.products.find(x=>x.id==='p3').qty===q0-2?'PASS':'FAIL')+' stock decreased once');
 ok('request cancel',()=>D.requestApproval('SALE_CANCEL',s.no,'خطأ'));
 const a=S.approvals[0];
 no('self approve (salesperson lacks perm or self)',()=>D.decide(a.id,true));
 as('u1'); ok('manager approves cancel',()=>D.decide(a.id,true));
 out.push((S.sales.find(x=>x.no===s.no).status==='CANCELLED'&&S.products.find(x=>x.id==='p3').qty===q0?'PASS':'FAIL')+' cancelled+stock restored');
 out.push((S.payments.filter(p=>p.ref===s.no&&p.refType==='REFUND').length===2?'PASS':'FAIL')+' refunds recorded per method');
 no('duplicate execution',()=>D.decide(a.id,true),/مسبقًا/);
 ok('manager requests adjust',()=>D.requestApproval('INVENTORY_ADJUST','p1','جرد',{pid:'p1',delta:-1}));
 no('manager self-approve',()=>D.decide(S.approvals[0].id,true),/بنفسك/);
 no('manager edits own perms',()=>D.setUserPerms('u1',[],[]),/بنفسك/);
 no('manager grants perm he lacks',()=>D.setUserPerms('u3',['finance.salaries.manage'],[]),/لا تملكها/);
 no('suspend owner',()=>D.setUserStatus('u0','SUSPENDED'),/محمي/);
 no('assign SUPER_ADMIN',()=>D.setUserRole('u3','SUPER_ADMIN'));
 // queue
 as('u6'); no('stylist on break calls',()=>D.callNext(),/غير متاح/);
 as('u4'); const card=S.loyaltyCards[0]; const c0=card.count;
 ok('u4 completes paid w/ loyalty',()=>D.completeService({mode:'PAID',method:'CASH',loyaltyId:card.id}));
 out.push((card.count===c0+1?'PASS':'FAIL')+' stamp added -> '+card.count);
 ok('u4 call next',()=>D.callNext()); no('no-show before grace',()=>D.noShow(),/مهلة/); ok('start',()=>D.startService());
 no('free before eligible?',()=>{ if(card.count>=2) throw new Error('skip eligible'); D.completeService({mode:'FREE',loyaltyId:card.id}); });
 if(card.count>=2){ ok('free redemption',()=>D.completeService({mode:'FREE',loyaltyId:card.id})); out.push((card.count===0&&card.cycle===2?'PASS':'FAIL')+' cycle reset'); }
 const svc=S.services.find(x=>x.stamped); no('duplicate stamp',()=>D.addStamp(card.id,svc.id),/مسبقًا/);
 const free=S.services.find(x=>x.free); if(free) no('stamp on free',()=>D.addStamp(card.id,free.id),/المجانية/);
 // rental overlap
 as('u3'); no('rent reserved item',()=>D.createRental({customerId:'cu2',itemIds:['ri1'],from:Core.today(),to:Core.today(),payments:[]}),/غير متاحة|تداخل/);
 // gift card
 const g=ok('issue gc',()=>D.issueGiftCard({v:20000,m:'CASH'}));
 no('gc overspend',()=>D.createSale({lines:[{pid:'p1',q:1}],payments:[{m:'GIFT_CARD',v:28000,code:g.code}]}),/غير كافٍ/);
 ok('gc partial use',()=>D.createSale({lines:[{pid:'p5',q:1}],payments:[{m:'GIFT_CARD',v:6500,code:g.code}]}));
 out.push((g.balance===13500?'PASS':'FAIL')+' gc balance '+g.balance);
 // closing
 // finish active services
 as('u5'); try{D.startService()}catch(e){} try{D.completeService({mode:'PAID',method:'CARD_POS'})}catch(e){}
 as('u2'); const day=Fin.curDay(); const ex=Fin.expected(day);
 no('close missing field',()=>D.closeDay({cash:ex.cash,card:ex.card,bank:null}),/إلزامي/);
 no('close w/o explanation',()=>D.closeDay({cash:ex.cash-2000,card:ex.card,bank:ex.bank}),/التوضيح/);
 const active=S.queue.filter(q=>['CALLED','IN_SERVICE'].includes(q.status)).map(q=>q.t).join(',');
 out.push('active services: '+(active||'none'));
 const c=ok('close with variance',()=>D.closeDay({cash:ex.cash-2000,card:ex.card+2000,bank:ex.bank,explanation:'نقص'}));
 out.push((day.status==='CLOSING_PENDING'?'PASS':'FAIL')+' day pending; variance cash '+(c&&c.variance.cash)+' card '+(c&&c.variance.card));
 no('accountant self-approve variance',()=>D.decide(S.approvals[0].id,true));
 as('u1'); ok('manager approves variance',()=>D.decide(S.approvals.find(a=>a.type==='CLOSING_VARIANCE').id,true));
 out.push((day.status==='CLOSED'?'PASS':'FAIL')+' day closed');
 out.push((S.notifications.some(n=>n.to==='OWNER'&&n.title.includes('الإقفال'))?'PASS':'FAIL')+' owner notified');
 as('u3'); no('sale after close',()=>D.createSale({customerId:'cu1',lines:[{pid:'p3',q:1}],payments:[{m:'CASH',v:15000}]}),/يوم العمل/);
 no('reopen same date',()=>D.openDay(0,'',day.date),/سابقًا/);
 ok('open next day',()=>D.openDay(0,'',Core.addDays(day.date,1)));
 no('suspended login',()=>D.login('u7'),/موقوف/);
 Store.save();
 return out;});
console.log(res.join('\n'));
// UI flows
await p.evaluate(()=>{S.session=null;Store.save();});
await p.goto('file://'+require('path').resolve(__dirname,'..','index.html')+'#/queue/join');await p.waitForTimeout(400);
await p.fill('#j-n','زبون اختبار');await p.fill('#j-p','92345678');await p.check('#j-c');await p.click('text=انضم للطابور');await p.waitForTimeout(400);
console.log('after join hash',await p.evaluate(()=>location.hash), await p.evaluate(()=>document.querySelector('.tk .no')&&document.querySelector('.tk .no').textContent));
await p.goto('file://'+require('path').resolve(__dirname,'..','index.html')+'#/queue/join');await p.waitForTimeout(300);
console.log('dup join shows', await p.evaluate(()=>document.querySelector('.tk .muted').textContent));
console.log(errs.join('\n')||'no page errors');await b.close();})();
