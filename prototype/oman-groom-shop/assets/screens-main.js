/* الدخول · لوحة التحكم · متابعة المالك · الإشعارات · دليل سير العمل */
'use strict';

/* ---------- رسم بياني بأعمدة مكدسة (لون حسب النشاط، تلميح عند المرور، بديل جدولي) ---------- */
const SERIES = [{k:'retail',n:'التجزئة',c:'--s1'},{k:'rent',n:'الإيجار',c:'--s2'},{k:'mus',n:'المصر',c:'--s3'}];
const Charts = {
  cssv(n){ return getComputedStyle(document.documentElement).getPropertyValue(n).trim(); },
  stacked(id, rows){
    const svg=document.getElementById(id); if(!svg) return; const wrap=svg.parentNode; const tip=wrap.querySelector('.tip');
    const W=svg.clientWidth||700, H=+svg.getAttribute('height'), pl=46, pr=8, pt=10, pb=30; const c=Charts.cssv;
    const tot=r=>SERIES.reduce((a,s)=>a+(r[s.k]||0),0);
    const raw=Math.max(1000,...rows.map(tot)); const step=Math.pow(10,Math.floor(Math.log10(raw/4))); const max=Math.ceil(raw/4/step)*step*4;
    const iw=W-pl-pr, ih=H-pt-pb, slot=iw/rows.length, bw=Math.max(6,Math.min(44,slot*.56)); const y=v=>pt+ih-v/max*ih;
    let g='';
    for(let i=0;i<=4;i++){ const v=max/4*i, yy=y(v); g+=`<line x1="${pl}" x2="${W-pr}" y1="${yy}" y2="${yy}" stroke="${c('--line-2')}"/><text x="${pl-8}" y="${yy+4}" text-anchor="end" font-size="11" fill="${c('--faint')}" font-family="Inter">${(v/1000).toLocaleString('en')}</text>`; }
    const every=Math.ceil(rows.length/10);
    rows.forEach((r,i)=>{ const cx=W-pr-(i+.5)*slot; let acc=0; const segs=SERIES.filter(s=>r[s.k]>0);
      segs.forEach((s,j)=>{ const v=r[s.k]; const y0=y(acc), y1=y(acc+v); const top=j===segs.length-1; const x=cx-bw/2; const gap=j?2:0;
        g+= top ? `<path d="M${x} ${y0-gap}V${Math.min(y0-gap,y1+4)}a4 4 0 0 1 4-4h${bw-8}a4 4 0 0 1 4 4V${y0-gap}z" fill="${c(s.c)}"/>` : `<rect x="${x}" y="${y1}" width="${bw}" height="${Math.max(0,y0-y1-gap)}" fill="${c(s.c)}"/>`; acc+=v; });
      if(i%every===0) g+=`<text x="${cx}" y="${H-10}" text-anchor="middle" font-size="11" fill="${c('--muted')}">${r.label}</text>`;
      g+=`<rect class="hit" data-i="${i}" x="${cx-slot/2}" y="${pt}" width="${slot}" height="${ih}" fill="transparent"/>`; });
    svg.innerHTML=g;
    $$('.hit',svg).forEach(h=>{ h.onmousemove=e=>{ const r=rows[+h.dataset.i]; h.setAttribute('fill',c('--line-2')); h.setAttribute('fill-opacity','.45');
      tip.innerHTML=`<b>${r.full||r.label}</b>`+SERIES.map(s=>`<div class="tr"><span><i style="background:var(${s.c})"></i>${s.n}</span><span class="num">${omr(r[s.k]||0)}</span></div>`).join('')+`<div class="tr" style="border-top:1px solid var(--line);margin-top:4px;padding-top:4px"><b>الإجمالي</b><b class="num">${omr(tot(r))}</b></div>`;
      const b=wrap.getBoundingClientRect(); let x=e.clientX-b.left+14; if(x>b.width-190) x=e.clientX-b.left-190; tip.style.left=x+'px'; tip.style.top=Math.max(0,e.clientY-b.top-30)+'px'; tip.style.opacity=1; };
      h.onmouseleave=()=>{ tip.style.opacity=0; h.setAttribute('fill','transparent'); }; });
  },
  block(id, rows, key){ const st=App.ui(key,{tbl:false});
    return `<div class="legend" style="margin-bottom:10px">${SERIES.map(s=>`<span><i style="background:var(${s.c})"></i>${s.n}</span>`).join('')}<span class="sp"></span><button class="btn sm ghost" onclick="App.ui('${key}').tbl=!App.ui('${key}').tbl;App.refresh()">${st.tbl?'عرض كرسم':'عرض كجدول'}</button></div>
      ${st.tbl ? UI.table(key+'-t',[{h:'الفترة',v:r=>r.full||r.label},...SERIES.map(s=>({h:s.n,v:r=>money(r[s.k]||0,false)})),{h:'الإجمالي',v:r=>`<b>${money(SERIES.reduce((a,s)=>a+(r[s.k]||0),0),false)}</b>`}],rows,{size:12})
      : `<div class="chart-wrap"><svg id="${id}" width="100%" height="240"></svg><div class="tip"></div></div>`}`; },
  rows(range){
    if(range==='year'){ const all=[...S.dailyStatistics.map(d=>d.date), ...S.businessDays.map(d=>d.date)]; const months=[...new Set(all.map(d=>d.slice(0,7)))].sort();
      return months.map(m=>{ const days=[...new Set(all.filter(d=>d.startsWith(m)))]; const st=days.map(Fin.stats); return {label:m.slice(5)+'/'+m.slice(2,4), full:m, retail:sum(st,s=>s.retail), rent:sum(st,s=>s.rent), mus:sum(st,s=>s.mus)}; }); }
    const n=range==='month'?30:7; return Fin.series(n).map(s=>({label:n>7? s.date.slice(8) : Core.dayName(s.date), full:s.date+' · '+Core.dayName(s.date), retail:s.retail, rent:s.rent, mus:s.mus}));
  },
};

/* ---------- الدخول ---------- */
/* ---------- الصفحة التعريفية (أول ما يراه الزبون) ---------- */
const FEATS = [
  ['cart','نقطة البيع','بيع سريع بالباركود، ودفع مختلط نقدًا وبالبطاقة والتحويل، وفاتورة عربية وإنجليزية جاهزة للطباعة.','/pos'],
  ['shirt','إيجار ملابس العريس','بشت وخنجر وسيف ومصر: حجز داخلي، تقويم، منع تعارض الحجوزات، تأمين وتسليم وإرجاع.','/rentals/calendar'],
  ['users','طابور المصر الموحّد','الزبون يمسح QR وينضم للدور ويتابعه من جواله، وأول مصفف متاح يناديه بالترتيب.','/queue'],
  ['star','بطاقة ولاء رقمية','خدمتان مدفوعتان والثالثة مجانًا، ببطاقة على جوال الزبون تُختم بمسح QR.','/loyalty/scan'],
  ['lock','الإقفال اليومي','مطابقة النقد والبطاقة والتحويل كلًا على حدة قبل إغلاق المحل، وأي فرق يحتاج موافقة.','/register/close'],
  ['bell','إشعارات المالك','كل فاتورة وكل تقرير وكل عملية حساسة تصل للمالك فورًا، مع التفاصيل وروابط الطباعة.','/owner/notifications'],
  ['shield','صلاحيات وموافقات','حساب لكل موظف بصلاحيات محددة، والعمليات الحساسة تحتاج موافقة شخص آخر.','/permissions'],
  ['chart','تقارير وأرشيف','تقارير مالية ومخزون وموظفين، تُحفظ في أرشيف ثابت وتُصدّر Excel و PDF.','/owner/reports'],
];
route({path:'/welcome', key:'welcome', title:'نظام إدارة محل العريس', public:true, bare:true,
  render(){ const me=Auth.me(); const name=UI.shopName();
    return `<div class="wl">
    <div class="wl-top">${UI.logo(40)}<div><b>${name}</b><div style="color:var(--gold);font-size:12px">نظام إدارة محل العريس العُماني</div></div><span class="sp"></span>
      <span class="badge hide-m" style="background:rgba(199,166,107,.15);color:var(--gold)">نسخة عرض تجريبية</span>
      ${me?`<a class="btn gold" href="#/dashboard">العودة للنظام</a>`:`<a class="btn gold" href="#/login">${ic('user',16)}دخول النظام</a>`}</div>
    <section class="wl-hero"><span class="orn">${ORN(560)}</span><div class="wl-wrap" style="position:relative">
      <h1>كل ما يحتاجه محل العريس… <span>في نظام واحد</span> يعمل من جوالك.</h1>
      <p>البيع، وتأجير البشت والخنجر والسيف، وطابور المصر، وبطاقة الولاء، والحسابات اليومية، ومتابعة المحل عن بُعد — بتصميم عربي أنيق يناسب هوية المحل العُمانية.</p>
      <div class="wl-cta"><button class="btn gold" onclick="Screens.demo('u0','/dashboard')">${ic('dash',16)}جرّب النظام كصاحب المحل</button><button class="btn out" onclick="Screens.demo('u0','/owner')">${ic('phone',16)}شاشة المالك على الجوال</button><a class="btn out" href="#/queue/join">${ic('qr',16)}تجربة الزبون</a></div>
    </div></section>
    <div class="wl-strip">${[['45','وحدة في النظام'],['عربي','واجهة من اليمين لليسار'],['جوال · تابلت · كمبيوتر','يعمل على كل الأجهزة'],['0.000 ر.ع','اشتراك شهري للخادم']].map(([b,s])=>`<div><b>${b}</b><span>${s}</span></div>`).join('')}</div>
    <section class="wl-sec"><div class="wl-wrap"><h2>ماذا يقدّم النظام؟</h2><p>اضغط على أي بطاقة لتفتح الشاشة نفسها وتجرّبها.</p>
      <div class="wl-feat">${FEATS.map(([i,t,d,l])=>`<button class="wl-f" onclick="Screens.demo('u0','${l}')"><div class="ic">${ic(i,22)}</div><b>${t}</b><small>${d}</small><span class="go">شاهد الشاشة ←</span></button>`).join('')}</div></div></section>
    <section class="wl-sec"><div class="wl-wrap"><h2>لكل شخص واجهته</h2><p>كل موظف يرى فقط ما يخصه، والزبون لا يرى إلا دوره وبطاقته.</p>
      <div class="wl-roles">
        <div class="wl-role"><div class="row">${ic('store',20)}<b>صاحب المحل</b></div><small class="muted">كل شيء: المبيعات والأرباح والتقارير والصلاحيات، والإشعارات فورًا على الجوال.</small><button class="btn sm pri" onclick="Screens.demo('u0','/owner')">جرّب</button></div>
        <div class="wl-role"><div class="row">${ic('cart',20)}<b>الموظفون</b></div><small class="muted">موظف المبيعات للبيع والإيجار، والمصفف للطابور والولاء، والمحاسب للحسابات والإقفال.</small><a class="btn sm" href="#/login">اختر موظفًا</a></div>
        <div class="wl-role"><div class="row">${ic('phone',20)}<b>الزبون</b></div><small class="muted">ينضم لطابور المصر بمسح QR ويتابع دوره، ويحمل بطاقة الولاء على جواله.</small><div class="row"><a class="btn sm" href="#/queue/join">الطابور</a><a class="btn sm" href="#/loyalty/card">بطاقة الولاء</a><a class="btn sm" href="#/display/queue">شاشة المحل</a></div></div>
      </div></div></section>
    <section class="wl-sec"><div class="wl-wrap"><h2>كيف تتصفح هذه النسخة؟</h2><p>دقيقتان تكفيان لرؤية الفكرة كاملة.</p>
      <div class="wl-steps">${[['ادخل كصاحب المحل','من الزر الذهبي أعلاه، تصل مباشرة للوحة التحكم.'],['اضغط «كيف تعمل هذه الشاشة؟»','زر في أعلى كل صفحة يشرح خطوات العمل وما يضمنه النظام.'],['جرّب عملية كاملة','بِع منتجًا من نقطة البيع، ثم افتح «إشعارات المالك» لترى الفاتورة وصلت.']].map((x,i)=>`<div class="wl-step"><div class="n">0${i+1}</div><b style="display:block;margin:8px 0 4px">${x[0]}</b><small class="muted">${x[1]}</small></div>`).join('')}</div>
      <div class="mt">${UI.note('هذه نسخة عرض: الأسماء والأرقام والأسعار توضيحية، وما تدخله يبقى في متصفحك فقط. اسم المحل وشعاره وألوانه تُضبط من الإعدادات.','i')}</div></div></section>
    <div class="wl-foot">${name} · نظام إدارة محل العريس العُماني · نسخة عرض تجريبية</div></div>`; },
});

/* ---------- الدخول ---------- */
route({path:'/login', key:'login', title:'تسجيل الدخول', public:true, bare:true,
  render(){
    const grp=(t,list)=>`<div class="faint small" style="margin:14px 0 6px">${t}</div><div class="rolepick">${list.map(u=>`<button onclick="Screens.login('${u.id}')" ${u.status!=='ACTIVE'?'style="opacity:.7"':''}><div class="av ${u.role==='SUPER_ADMIN'?'':'soft'}">${esc(u.name[0])}</div><div><b>${esc(u.name)} ${u.status==='SUSPENDED'?UI.badge('موقوف','b-bad'):u.status==='INVITED'?UI.badge('مدعو','b-warn'):''}</b><small style="font-family:var(--font)">${Auth.roleOf(u).n}</small></div></button>`).join('')}</div>`;
    const U=S.users;
    return `<div class="demo"><span class="demo-dot"></span>نسخة عرض تجريبية · جميع البيانات توضيحية <a href="#/welcome">عن النظام</a></div>
    <div class="login">
      <div class="art"><span class="orn">${ORN(520)}</span>
        <div class="row">${UI.logo(52)}<div><b style="font-size:18px">${UI.shopName()}</b><div style="color:var(--gold);font-size:12.5px">نظام إدارة محل العريس العُماني</div></div></div>
        <div><h2 style="font-size:30px;line-height:1.4;margin:0 0 10px">بيع وتأجير وطابور مصر وولاء…<br>في نظام واحد.</h2>
          <p style="color:#CFC8B6;max-width:440px">لكل موظف حساب مستقل وصلاحيات محددة، وكل عملية تصل لصاحب المحل فورًا.</p></div>
        <div class="row wrap" style="gap:8px">${['نقطة البيع','الإيجار','طابور المصر','بطاقة الولاء','الإقفال اليومي','متابعة المالك'].map(t=>`<span class="badge" style="background:rgba(199,166,107,.15);color:var(--gold)">${t}</span>`).join('')}</div>
      </div>
      <div class="frm"><div>
        <a href="#/welcome" class="small muted" style="text-decoration:none">→ عن النظام</a>
        <h2 style="margin:8px 0 4px">تسجيل الدخول</h2><p class="muted" style="margin:0 0 18px">أدخل بريدك وكلمة المرور.</p>
        <label class="f">البريد الإلكتروني</label><input class="inp ltr" id="lg-email" placeholder="name@example.com" style="margin-bottom:10px">
        <label class="f">كلمة المرور</label><input class="inp ltr" id="lg-pass" type="password" placeholder="••••••••" style="margin-bottom:12px">
        <button class="btn pri block" onclick="Screens.loginEmail()">دخول</button>
        <div class="row" style="margin:8px 0 0;font-size:12.5px"><a href="javascript:UI.toast('يصل رابط إعادة تعيين كلمة المرور إلى البريد المسجّل')">نسيت كلمة المرور؟</a><span class="sp"></span><a href="javascript:UI.toast('الدخول عبر Google يُفعّل عند تشغيل النظام الفعلي')">الدخول عبر Google</a></div>
        <div style="margin:22px 0 4px" class="row"><span style="flex:1;height:1px;background:var(--line)"></span><span class="faint small">أو ادخل مباشرة بحساب تجريبي</span><span style="flex:1;height:1px;background:var(--line)"></span></div>
        ${grp('الإدارة',U.filter(u=>['SUPER_ADMIN','MANAGER','ACCOUNTANT'].includes(u.role)))}
        ${grp('الموظفون',U.filter(u=>!['SUPER_ADMIN','MANAGER','ACCOUNTANT'].includes(u.role)))}
        <div class="mt faint small">الحساب الموقوف يُرفض دخوله — جرّبه لترى.</div>
      </div></div>
    </div>`; },
});
const Screens = {
  demo(uid, path){ if(!(Auth.me()&&Auth.me().id===uid)){ try{ D.login(uid); Store.save(); }catch(e){ return UI.toast(e.message,true); } } App.go(path); },
  login(uid){ try{ D.login(uid); Store.save(); const u=Auth.me(); location.hash = Auth.can('dashboard.view') ? '#/dashboard' : Auth.can('queue.view') ? '#/queue' : '#/attendance'; setTimeout(()=>UI.toast('مرحبًا '+u.name),50); }catch(e){ UI.toast(e.message,true); } },
  loginEmail(){ const e=$('#lg-email').value.trim().toLowerCase(); const u=S.users.find(x=>x.email===e); if(!e||!$('#lg-pass').value) return UI.toast('أدخل البريد وكلمة المرور',true); if(!u) return UI.toast('بيانات الدخول غير صحيحة',true); Screens.login(u.id); },
};

/* ---------- لوحة التحكم ---------- */
route({path:'/dashboard', key:'dashboard', nav:true, group:'الرئيسية', icon:'dash', title:'لوحة التحكم', sub:'متابعة مباشرة لأنشطة المحل', perm:'dashboard.view', live:true,
  help:{what:'ملخص حيّ لكل ما يحدث في المحل، مبني من سجلات العمليات الفعلية وليس أرقامًا ثابتة.',
    steps:['تظهر البطاقات حسب صلاحياتك: الإيرادات لمن يملك <code>dashboard.revenue.view</code> والأرباح لمن يملك <code>dashboard.profit.view</code>.','الرسم البياني يجمع إيراد التجزئة والإيجار والمصر لكل يوم؛ مرّر الفأرة لرؤية التفاصيل أو اعرضه كجدول.','بطاقة «بانتظار موافقتك» تفتح شاشة الموافقات مباشرة.'],
    rules:['الإيراد ≠ المقبوضات: الدين غير المحصّل إيراد وليس نقدًا، وتأمين الإيجار نقد وليس إيرادًا، وإصدار بطاقة هدية التزام وليس إيرادًا.','الربح الإجمالي = الإيراد − تكلفة البضاعة المسجلة؛ إن كانت تكلفة منتج مفقودة يظهر تنبيه «تكلفة غير مكتملة».','لا تظهر أرقام مختلقة: إن لم توجد بيانات تظهر حالة فارغة.'],
    data:['dailyStatistics','salesInvoices','payments','serviceTransactions','queuePublicState'],
    limits:['اللوحة تقرأ ملخصات يومية مجمّعة بدل مسح كل السجلات لتبقى ضمن 50,000 قراءة يوميًا.'],
    try:['ادخل كـ «مصفف مصر» ولاحظ أن اللوحة لا تظهر أصلًا، وادخل كـ «محاسب» لترى الإيرادات والأرباح.']},
  render(){
    const me=Auth.me(), day=Fin.curDay(), st=day?Fin.compute(day.date):null, rv=Auth.can('dashboard.revenue.view'), pf=Auth.can('dashboard.profit.view');
    const range=App.ui('dash',{r:'week'}).r;
    const waiting=S.queue.filter(q=>q.status==='WAITING').length;
    const stys=Object.entries(S.stylists).filter(([u])=>S.users.find(x=>x.id===u).status==='ACTIVE');
    const overdue=S.rentals.filter(r=>r.status==='OVERDUE');
    const low=S.products.filter(p=>p.active && p.qty<=p.min);
    const pend=S.approvals.filter(a=>a.status==='PENDING' && Auth.can(APPROVAL_TYPES[a.type].perm));
    const recent=[...S.sales.map(s=>({ts:s.ts,t:'بيع',ref:s.no,v:s.total,l:'/sales/'+s.no,c:s.status==='CANCELLED'})),...S.rentals.map(r=>({ts:r.ts,t:'إيجار',ref:r.no,v:r.charges,l:'/rentals/'+r.no})),...S.services.map(s=>({ts:s.end,t:s.free?'مصر مجاني':'مصر',ref:s.id,v:s.price}))].sort((a,b)=>b.ts.localeCompare(a.ts)).slice(0,7);
    const hero = !day ? `<div class="hero"><span class="orn">${ORN(150)}</span><div class="ic">${ic('store',22)}</div><div><b>لم يُفتح يوم العمل بعد</b><small>لا يمكن تسجيل عمليات مالية قبل فتح اليوم</small></div><span class="sp"></span>${Auth.can('register.open')?`<a class="btn gold" href="#/register/open">فتح اليوم</a>`:''}</div>`
      : `<div class="hero"><span class="orn">${ORN(150)}</span><div class="ic">${ic('store',22)}</div><div><b>${day.status==='OPEN'?'المحل مفتوح':day.status==='CLOSING_PENDING'?'الإقفال بانتظار الاعتماد':'اليوم مُقفل'}</b><small>يوم العمل ${day.date} · فتحه ${esc(Auth.name(day.openedBy))} ${Core.t(day.openedAt)}</small><small>رصيد الافتتاح ${omr(day.opening)} ر.ع</small></div><span class="sp"></span>
        ${day.status==='OPEN'&&Auth.can('register.close')?`<a class="btn gold" href="#/register/close">${ic('lock',16)}الإقفال اليومي</a>`:''}${day.status==='CLOSED'&&Auth.can('register.open')?`<a class="btn gold" href="#/register/open">فتح يوم جديد</a>`:''}</div>`;
    return `
    <div class="mb">${hero}</div>
      <div class="grid g4 mb">
        ${rv&&st?UI.kpi('مبيعات التجزئة',money(st.retail),st.salesCount+' فاتورة','bag'):UI.kpi('بالانتظار في الطابور',`<span class="num">${waiting}</span>`,'زبون','users')}
        ${rv&&st?UI.kpi('إيراد الإيجار',money(st.rent),st.rentalsCount+' عقد · بدون التأمينات','shirt'):UI.kpi('مصففون متاحون',`<span class="num">${stys.filter(([,s])=>s.status==='AVAILABLE').length}</span>`,'من '+stys.length,'scissors')}
        ${rv&&st?UI.kpi('إيراد المصر',money(st.mus),st.paidSvc+' مدفوعة · '+st.freeSvc+' مجانية','scissors'):UI.kpi('قطع مؤجّرة',`<span class="num">${S.rentalItems.filter(r=>r.status==='RENTED').length}</span>`,overdue.length+' متأخرة','shirt')}
        ${pf&&st?UI.kpi('صافي الربح اليوم',money(st.net),st.cogsMissing?'<span style="color:var(--warn)">⚠ تكلفة بعض المنتجات غير مسجلة</span>':'بعد التكلفة والمصروفات','trend'):rv?UI.kpi('ديون مستحقة',money(Fin.outstanding()),S.receivables.filter(r=>r.status==='OPEN').length+' عميل','alert'):UI.kpi('مخزون منخفض',`<span class="num">${low.length}</span>`,'منتج','box')}
      </div>
    ${rv?`<div class="grid g21 mb">
      ${UI.card('الإيرادات حسب النشاط', Charts.block('dchart', Charts.rows(range), 'dash-c'), `<button class="chip ${range==='week'?'on':''}" onclick="App.ui('dash').r='week';App.refresh()">أسبوعي</button><button class="chip ${range==='month'?'on':''}" onclick="App.ui('dash').r='month';App.refresh()">شهري</button><button class="chip ${range==='year'?'on':''}" onclick="App.ui('dash').r='year';App.refresh()">سنوي</button>`)}
      ${UI.card('المقبوضات اليوم حسب طريقة الدفع', st? Screens.payBreak(st) : UI.empty('لا يوجد يوم عمل','cash'))}
    </div>`:''}
    <div class="grid g3">
      ${UI.card('المصففون الآن', stys.map(([u,s])=>{ const q=S.queue.find(q=>q.stylist===u&&['CALLED','IN_SERVICE'].includes(q.status)); return `<div class="list-row"><div class="av soft sm">${esc(Auth.name(u)[0])}</div><div class="sp"><b style="font-size:13px">${esc(Auth.name(u))}</b><div class="faint small">${q?(q.status==='CALLED'?'نادى ':'يخدم ')+`<span class="ticket">${q.t}</span>`:'—'}</div></div>${Screens.stBadge(s.status)}</div>`; }).join('') || UI.empty('لا يوجد مصففون'), `<a class="badge b-info" href="#/queue">${waiting} بالانتظار</a>`, false)}
      ${UI.card('بانتظار موافقتك', pend.length? pend.slice(0,4).map(a=>`<div class="list-row"><div class="thumb" style="color:var(--warn)">${ic('shield',18)}</div><div class="sp"><b style="font-size:13px">${APPROVAL_TYPES[a.type].n}</b><div class="muted small">${esc(refLabel(a))} · ${esc(Auth.name(a.by))}${a.by===me.id?' (أنت)':''}</div></div><a class="btn sm" href="#/approvals">مراجعة</a></div>`).join('') : UI.empty('لا توجد طلبات معلّقة','check'), pend.length?UI.badge(pend.length,'b-warn'):'', false)}
      ${UI.card('تنبيهات', [
        ...overdue.map(r=>`<div class="list-row">${UI.badge('متأخر','b-bad')}<div class="sp small">${r.items.filter(i=>!i.returned).map(i=>esc(i.name)).join('، ')} <span class="mono faint">${r.no}</span><div class="muted">الإرجاع كان ${r.to}</div></div><a class="btn sm" href="#/rentals/returns">إرجاع</a></div>`),
        ...low.map(p=>`<div class="list-row">${UI.badge('مخزون','b-warn')}<div class="sp small">${esc(p.nameAr)} — متبقٍ <b class="num">${p.qty}</b><div class="muted">الحد الأدنى ${p.min}</div></div></div>`),
        ...(Auth.can('security.manage')?S.securityEvents.filter(e=>e.type==='NEW_DEVICE').slice(0,2).map(e=>`<div class="list-row">${UI.badge('أمان','b-info')}<div class="sp small">جهاز جديد: ${esc(Auth.name(e.uid))}<div class="muted">${e.browser} · ${e.os} · ${Core.dt(e.ts)}</div></div><a class="btn sm" href="#/security">عرض</a></div>`):[]),
      ].join('') || UI.empty('لا توجد تنبيهات','check'), '', false)}
    </div>
    ${rv?`<div class="grid g2 mt">
      ${UI.card('آخر العمليات', UI.table('dash-rec',[{h:'النوع',v:r=>r.t},{h:'المرجع',v:r=>`<span class="mono">${r.ref}</span>${r.c?' '+UI.badge('ملغاة','b-bad'):''}`},{h:'الوقت',v:r=>`<span class="num faint">${Core.t(r.ts)}</span>`},{h:'المبلغ',v:r=>money(r.v,false)}],recent,{empty:'لا توجد عمليات بعد',click:r=>r.l?`App.go('${r.l}')`:''}),'',false)}
      ${UI.card('حضور اليوم', UI.table('dash-att',[{h:'الموظف',v:a=>esc(Auth.name(a.uid))},{h:'حضور',v:a=>`<span class="num">${Core.t(a.in)}</span>${a.late?' '+UI.badge('متأخر','b-warn'):''}`},{h:'الحالة',v:a=>a.out?UI.badge('انصرف','b-mute'):a.breaks.some(b=>!b.e)?UI.badge('استراحة','b-mute'):UI.badge('حاضر','b-good')}],S.attendance.filter(a=>a.day===Core.today()),{empty:'لم يسجّل أحد حضوره'}),`<a class="btn sm" href="#/attendance">الحضور</a>`,false)}
    </div>`:''}`;
  },
  mount(){ if(Auth.can('dashboard.revenue.view')) Charts.stacked('dchart', Charts.rows(App.ui('dash').r)); },
});
Screens.stBadge = s => ({AVAILABLE:UI.badge('متاح','b-good'),BUSY:UI.badge('مشغول','b-warn'),ON_BREAK:UI.badge('استراحة','b-mute'),OFF_DUTY:UI.badge('خارج الدوام','b-mute')}[s]||UI.badge(s));
Screens.payBreak = st => { const rows=[['CASH',st.cash],['CARD_POS',st.card],['BANK_TRANSFER',st.bank]]; const tot=Math.max(1,sum(rows,r=>Math.max(0,r[1])));
  return rows.map(([m,v])=>`<div style="margin-bottom:13px"><div class="row" style="margin-bottom:5px"><span style="color:var(--gold-ink)">${ic(PAY_ICON[m],16)}</span><span>${PAY_METHODS[m]}</span><span class="sp"></span><b class="num">${omr(v)}</b><span class="faint num small" style="width:34px;text-align:end">${Math.round(Math.max(0,v)/tot*100)}%</span></div><div class="prog" style="height:6px"><i style="width:${Math.max(0,v)/tot*100}%"></i></div></div>`).join('')
   + `<div class="tot big" style="font-size:14px"><span>إجمالي المقبوضات</span><span class="num">${omr(st.cash+st.card+st.bank)}</span></div>
   <div class="faint small" style="margin-top:6px">منها: تأمينات إيجار ${omr(st.deposits)} · تحصيل ديون ${omr(st.collected)} · إصدار بطاقات هدايا ${omr(st.giftIssued)} — وهي ليست إيرادًا.</div>`; };

/* ---------- دليل سير العمل ---------- */
const FLOWS = [
  {t:'البيع في المحل', d:'من مسح المنتج حتى الفاتورة', s:[
    ['فتح يوم العمل','رصيد افتتاح الصندوق','/register/open'],['مسح المنتج','باركود USB أو الكاميرا','/pos'],['السلة والعميل','خصم/تعديل سعر بصلاحية فقط','/pos'],['تسجيل يدوي للمبالغ','نقد + جهاز POS + تحويل + هدية — لا دفع إلكتروني','/pos'],['الفاتورة SAL','A4 أو 80mm أو PDF أو واتساب','/sales'],['دين؟','الجزء غير المدفوع يُسجّل دينًا','/finance/debts']]},
  {t:'تأجير ملابس العريس (داخلي فقط)', d:'الزبون لا يحجز بنفسه — الموظف المخوّل يدير كل شيء', s:[
    ['التقويم والتوفر','فحص القطعة للفترة المطلوبة','/rentals/calendar'],['حجز جديد','العميل + القطع + الاستلام والإرجاع','/rentals/new'],['السعر والتأمين','خصم بصلاحية · التأمين التزام','/rentals/new'],['تجهيز وتسليم','محجوز ← جاهز ← مؤجَّر','/rentals'],['الإرجاع','كامل أو جزئي · متأخر آليًا','/rentals/returns'],['إشعار المالك','عند كل حجز وتعديل وتسليم وإرجاع','/owner/notifications']]},
  {t:'طابور المصر والولاء', d:'بدون مواعيد وبدون اختيار مصفف', s:[
    ['الزبون يمسح QR','اسم + هاتف + موافقة','/queue/join'],['تذكرة A0xx','يرى من أمامه والوقت التقديري','/queue/track'],['نداء التالي','أول مصفف متاح يأخذ الأقدم (FIFO)','/queue'],['بدء وإنهاء','تُسجّل معاملة خدمة واحدة','/queue'],['الدفع أو المكافأة','مدفوعة = ختم · الثالثة مجانية','/loyalty/scan'],['شاشة التلفاز','تتحدث فورًا','/display/queue']]},
  {t:'اليوم المالي', d:'فتح ← عمليات ← إقفال إلزامي ← تقرير للمالك', s:[
    ['فتح اليوم','رصيد افتتاح','/register/open'],['العمليات','بيع، إيجار، خدمات، مصروفات','/finance'],['الإقفال','إدخال النقد والبطاقة والتحويل الفعلي','/register/close'],['مطابقة كل طريقة','فرق؟ توضيح + موافقة مدير آخر','/approvals'],['قفل اليوم','لا تعديل بعده إلا بإعادة فتح معتمدة','/register/history'],['تقرير للمالك','أرشيف + إشعار + PDF + واتساب يدوي','/owner/reports']]},
  {t:'إشعارات المالك الإلزامية', d:'كل فاتورة وكل تقرير يصل للمالك أيًا كان الموظف', s:[
    ['عملية','بيع، إيجار، مصر، مصروف، تقرير…','/pos'],['معاملة ذرّية','العملية + المخزون + الدفع + التدقيق + الإشعار','/guide'],['فحص القواعد','بلا إشعار ← تُرفض العملية كاملة','/guide'],['مركز المالك','تفاصيل + عرض + PDF + واتساب','/owner/notifications'],['الأرشيف','فواتير وتقارير ثابتة','/owner/invoices'],['المتابعة عن بُعد','من الجوال مباشرة','/owner']]},
  {t:'الموافقات الحساسة', d:'لا أحد يعتمد طلبه بنفسه', s:[
    ['طلب','إلغاء فاتورة، تعديل مخزون، فرق إقفال…','/approvals'],['إشعار للمدراء','فوري داخل التطبيق','/notifications'],['مراجعة','القيم السابقة والمقترحة','/approvals'],['اعتماد / رفض','بصلاحية ومن شخص مختلف','/approvals'],['تنفيذ مرة واحدة','منع التنفيذ المكرر','/approvals'],['سجل التدقيق','من، ماذا، متى','/audit']]},
  {t:'الموظفون والصلاحيات', d:'كل موظف بحساب وصلاحيات مستقلة', s:[
    ['أداة محلية','إنشاء المالك والموظفين عبر Admin SDK','/users'],['الدور','قالب صلاحيات جاهز','/roles'],['تخصيص','منح أو منع صلاحية لموظف بعينه','/permissions'],['الحضور','حضور، استراحة، انصراف','/attendance'],['الرواتب','بدون خصم تلقائي إلا بسياسة معتمدة','/finance/salaries'],['الأمان','تنبيه عند جهاز جديد','/security']]},
];
route({path:'/guide', key:'guide', nav:true, group:'الرئيسية', icon:'flow', title:'كيف يعمل النظام', sub:'خرائط سير العمل والبنية المجانية', perm:null,
  help:{what:'صفحة شرح للزبون: كيف تترابط الشاشات، وأين تُحفظ البيانات، ولماذا التكلفة صفر.', try:['اضغط على أي خطوة في المخطط للانتقال لشاشتها.','زر «كيف تعمل هذه الشاشة؟» أعلى كل صفحة يشرح قواعدها وصلاحياتها.']},
  render(){
    return UI.sec('كيف يعمل النظام','كل خطوة قابلة للنقر وتنقلك للشاشة المعنية. كل الشاشات مترابطة: البيع يُنقص المخزون ويظهر في الإقفال، وإنهاء خدمة المصر يضيف ختم الولاء ويحدّث شاشة التلفاز.')
    + FLOWS.map((f,i)=>`<div class="card mb"><div class="card-h"><span class="badge b-info">${i+1}</span><h3>${f.t}</h3><span class="muted small">${f.d}</span></div><div class="card-b"><div class="flow">${f.s.map((s,j)=>`<a class="fs" href="#${s[2]}" style="text-decoration:none;color:inherit"><span class="n">${String(j+1).padStart(2,'0')}</span><b>${s[0]}</b><small>${s[1]}</small></a>`).join('')}</div></div></div>`).join('')
    + `<div class="grid g2">
      ${UI.card('البنية التقنية — تكلفة شهرية 0.000 ر.ع', `<div class="arch">
        <div class="bx"><b>المتصفح / تطبيق PWA</b>React + TypeScript · يعمل على الآيفون والأندرويد والتابلت والكمبيوتر</div><div class="ar">⟵</div>
        <div class="bx"><b>Firebase (خطة Spark المجانية)</b>Authentication · Firestore + Security Rules · Hosting على <span class="mono">PROJECT_ID.web.app</span></div><div class="ar">⟵</div>
        <div class="bx"><b>أدوات محلية موثوقة</b>إنشاء المالك والموظفين، النسخ الاحتياطي والاستعادة، إلغاء الجلسات (Admin SDK على جهاز المالك)</div></div>
        <div class="mt">${UI.note('بدون Blaze، بدون بطاقة ائتمان، بدون Cloud Functions أو Cloud Storage. الصور تُضغط في المتصفح وتُحفظ صغيرة داخل Firestore.','g')}</div>`)}
      ${UI.card('حدود الخطة المجانية (للشفافية)', `<ul style="margin:0;padding-inline-start:18px;line-height:1.9;font-size:13px"><li>Firestore: نحو 50,000 قراءة و20,000 كتابة يوميًا و1 GiB تخزين — كافية لمحل واحد مع تصميم موفّر.</li><li>الإشعارات والمتصفح مغلق تحتاج مُرسلًا موثوقًا: مُعطّلة حاليًا، والإشعارات داخل التطبيق تعمل.</li><li>Apple Wallet / Google Wallet / Live Activities: مُجهّزة كواجهات مستقبلية وتتطلب حسابات مطوّر — البديل المجاني بطاقة PWA.</li><li>رسائل SMS للتحقق مدفوعة — لا نستخدمها، ورقم الهاتف لا يُعتبر هوية موثّقة.</li><li>واتساب: روابط wa.me مجانية والإرسال يدوي من الموظف.</li><li><b>لا يوجد دفع إلكتروني إطلاقًا</b> (لا Stripe ولا PayPal ولا ثواني ولا Apple Pay/Google Pay): كل المبالغ تُستلم داخل المحل وتُسجّل يدويًا، ولا تُخزَّن أي بيانات بطاقات.</li><li><b>الإيجار داخلي فقط:</b> لا يحجز الزبون ولا يختار تواريخ عبر الموقع.</li></ul>`)}
    </div>
    <div class="card mt"><div class="card-h"><h3>فهرس الشاشات (${ROUTES.filter(r=>r.nav||r.index).length})</h3></div>${UI.table('guide-idx',[{h:'الشاشة',v:r=>`<a href="#${r.path}">${r.title}</a>`},...(Pres.on()?[]:[{h:'المسار',v:r=>`<span class="mono small">${r.path}</span>`}]),{h:'المجموعة',v:r=>r.group||'—'},{h:'من يستخدمها',v:r=>r.public?UI.badge('الزبون','b-info'):r.perm?esc(PERM_LABEL[[].concat(r.perm)[0]]||''):UI.badge('كل الموظفين','b-mute')},{h:'متاحة لك',v:r=>r.public||!r.perm||Auth.can(r.perm)?UI.badge('نعم','b-good'):UI.badge('لا','b-bad')}],ROUTES.filter(r=>r.nav||r.index),{size:60})}</div>`; },
});
