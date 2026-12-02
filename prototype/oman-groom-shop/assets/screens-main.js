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
route({path:'/login', key:'login', title:'تسجيل الدخول', public:true, bare:true,
  render(){
    const users=S.users;
    return `<div class="demo">نموذج أولي تفاعلي — البيانات توضيحية ومحفوظة في متصفحك فقط</div>
    <div class="login">
      <div class="art"><span class="orn">${ORN(520)}</span>
        <div class="row">${UI.logo(52)}<div><b style="font-size:18px">${UI.shopName()}</b><div style="color:var(--gold);font-size:12.5px">نظام إدارة محل العريس العُماني</div></div></div>
        <div><h2 style="font-size:30px;line-height:1.4;margin:0 0 10px">بيع وتأجير وطابور مصر وولاء…<br>في نظام واحد.</h2>
          <p style="color:#CFC8B6;max-width:440px">يعمل بالكامل على خطة Firebase المجانية (Spark): لا اشتراكات ولا خوادم مدفوعة. كل عملية محمية بالصلاحيات وقواعد الأمان وسجل تدقيق.</p></div>
        <div class="row wrap" style="gap:8px">${['نقطة البيع','الإيجارات','طابور موحّد FIFO','بطاقة ولاء 2+1','إقفال يومي إلزامي','متابعة المالك عن بُعد'].map(t=>`<span class="badge" style="background:rgba(199,166,107,.15);color:var(--gold)">${t}</span>`).join('')}</div>
      </div>
      <div class="frm"><div>
        <h2 style="margin:0 0 4px">تسجيل الدخول</h2><p class="muted" style="margin:0 0 18px">لكل موظف حساب مستقل. لا يوجد تسجيل عام للمالك.</p>
        <label class="f">البريد الإلكتروني</label><input class="inp ltr" id="lg-email" placeholder="name@example.com" style="margin-bottom:10px">
        <label class="f">كلمة المرور</label><input class="inp ltr" id="lg-pass" type="password" placeholder="••••••••" style="margin-bottom:12px">
        <button class="btn pri block" onclick="Screens.loginEmail()">دخول</button>
        <div class="row" style="margin:8px 0 0;font-size:12.5px"><a href="javascript:UI.toast('في النظام الفعلي: رابط إعادة تعيين آمن يُرسل عبر Firebase Auth')">نسيت كلمة المرور؟</a><span class="sp"></span><a href="javascript:UI.toast('Google Sign-In متاح مجانًا في Firebase Auth — يُفعّل عند الإعداد')">الدخول عبر Google</a></div>
        <div style="margin:22px 0 10px" class="row"><span style="flex:1;height:1px;background:var(--line)"></span><span class="faint small">دخول تجريبي سريع حسب الدور</span><span style="flex:1;height:1px;background:var(--line)"></span></div>
        <div class="rolepick">${users.map(u=>`<button onclick="Screens.login('${u.id}')"><b>${esc(u.name)} ${u.status!=='ACTIVE'?UI.badge(u.status==='SUSPENDED'?'موقوف':'مدعو','b-bad'):''}</b><small>${Auth.roleOf(u).n} · ${u.role}</small></button>`).join('')}</div>
        <div class="mt">${UI.note('جرّب الدخول بأدوار مختلفة: ستتغير القوائم والأزرار المتاحة. الحساب الموقوف يُرفض دخوله.')}</div>
        <div class="row wrap mt" style="gap:6px"><span class="faint small">واجهات عامة:</span><a class="btn sm" href="#/queue/join">${ic('qr',14)}الانضمام للطابور</a><a class="btn sm" href="#/loyalty/card">${ic('star',14)}بطاقة الولاء</a><a class="btn sm" href="#/display/queue">${ic('tv',14)}شاشة التلفاز</a></div>
      </div></div>
    </div>`; },
});
const Screens = {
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
    const overdue=S.rentals.filter(r=>['DELIVERED','PARTIAL_RETURN'].includes(r.status) && r.to<Core.today());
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
      ${UI.card('بانتظار موافقتك', pend.length? pend.slice(0,4).map(a=>`<div class="list-row"><div class="thumb" style="color:var(--warn)">${ic('shield',18)}</div><div class="sp"><b style="font-size:13px">${APPROVAL_TYPES[a.type].n}</b><div class="muted small">${esc(a.ref)} · ${esc(Auth.name(a.by))}${a.by===me.id?' (أنت)':''}</div></div><a class="btn sm" href="#/approvals">مراجعة</a></div>`).join('') : UI.empty('لا توجد طلبات معلّقة','check'), pend.length?UI.badge(pend.length,'b-warn'):'', false)}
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

/* ---------- متابعة المالك عن بُعد ---------- */
route({path:'/owner', key:'owner', nav:true, group:'الرئيسية', icon:'phone', title:'متابعة المالك', sub:'واجهة جوال مختصرة للمتابعة من أي مكان', perm:['dashboard.profit.view'], live:true,
  help:{what:'نسخة جوال مختصرة من اللوحة يفتحها المالك من الآيفون أو الأندرويد ويثبّتها على الشاشة الرئيسية (PWA).',
    steps:['افتح الرابط على جوالك وسجّل دخولك بحساب المالك.','من قائمة المتصفح اختر «إضافة إلى الشاشة الرئيسية».','تتحدث الأرقام مباشرة عبر مستمعات Firestore دون تحديث الصفحة.'],
    rules:['لا تظهر إلا لمن يملك صلاحية رؤية الأرباح.','الإشعارات داخل التطبيق فورية؛ الإشعارات والمتصفح مغلق تتطلب مُرسلًا موثوقًا (غير مفعّل في الخطة المجانية).'],
    data:['dailyStatistics','queuePublicState','notifications','dailyClosings']},
  render(){ const day=Fin.curDay(), st=day?Fin.compute(day.date):Fin.compute(Core.today());
    const stys=Object.entries(S.stylists).filter(([u])=>S.users.find(x=>x.id===u).status==='ACTIVE');
    const cls=S.dailyClosings[0]; const pend=S.approvals.filter(a=>a.status==='PENDING').length; const sec=S.securityEvents.filter(e=>e.type==='NEW_DEVICE').length;
    const mini=(l,v)=>`<div style="background:var(--surface);border:1px solid var(--line);border-radius:14px;padding:11px"><div class="muted small">${l}</div><div class="num" style="font-weight:600;font-size:16px">${v}</div></div>`;
    return `<div class="phones"><div><div class="phone"><div class="scr"><div class="notch"></div>
      <div class="c-head" style="text-align:start;padding:50px 18px 20px"><div class="row">${UI.logo(40)}<div><b>${UI.shopName()}</b><br><small>${day?(day.status==='OPEN'?'● مفتوح الآن':day.status==='CLOSED'?'مُقفل':'بانتظار اعتماد الإقفال'):'لم يُفتح اليوم'}</small></div></div>
        <div style="margin-top:14px;color:#CFC8B6;font-size:12px">إيراد اليوم</div><div class="num" style="font-size:30px;font-weight:600">${omr(st.revenue)} <small style="font-size:13px;color:var(--gold)">ر.ع</small></div>
        <div style="color:#CFC8B6;font-size:12px">صافي الربح ${omr(st.net)}${st.cogsMissing?' · تكلفة غير مكتملة':''}</div></div>
      <div class="c-body">
        <div class="grid g2" style="gap:8px">${mini('التجزئة',omr(st.retail))}${mini('الإيجار',omr(st.rent))}${mini('المصر',omr(st.mus))}${mini('المصروفات',omr(st.exp))}${mini('نقد',omr(st.cash))}${mini('بطاقة',omr(st.card))}${mini('تحويل',omr(st.bank))}${mini('ديون مستحقة',omr(Fin.outstanding()))}</div>
        <div class="msg">${ic('users')}<div><b>${S.queue.filter(q=>q.status==='WAITING').length}</b> بالانتظار · ${stys.map(([u,s])=>`${esc(Auth.name(u).split(' ')[0])}: ${({AVAILABLE:'متاح',BUSY:'مشغول',ON_BREAK:'استراحة',OFF_DUTY:'خارج'})[s.status]}`).join(' · ')}</div></div>
        <div class="msg">${ic('clock')}<div>الحضور: ${S.attendance.filter(a=>a.day===Core.today()&&!a.out).length} موظف حاضر الآن</div></div>
        <div class="msg">${ic('shirt')}<div>قطع مؤجّرة: ${S.rentalItems.filter(r=>r.status==='RENTED').length} · متأخرة: ${S.rentals.filter(r=>['DELIVERED','PARTIAL_RETURN'].includes(r.status)&&r.to<Core.today()).length}</div></div>
        <a class="msg" href="#/approvals" style="text-decoration:none">${ic('shield')}<div>طلبات موافقة معلّقة: <b>${pend}</b></div></a>
        <a class="msg" href="#/security" style="text-decoration:none">${ic('alert')}<div>تنبيهات أمان (أجهزة جديدة): <b>${sec}</b></div></a>
        <a class="msg" href="#/register/history" style="text-decoration:none">${ic('lock')}<div>آخر إقفال: ${cls?`${cls.date} · ${cls.status==='FINAL'?'نهائي':cls.status==='PENDING_APPROVAL'?'بانتظار الاعتماد':'سابق'}`:'—'}</div></a>
      </div></div></div><div class="phone-cap">هكذا تظهر للمالك على الجوال</div></div>
      <div style="max-width:380px">${UI.card('تثبيت على الجوال', `<ol style="margin:0;padding-inline-start:18px;line-height:2;font-size:13px"><li><b>آيفون (Safari):</b> زر المشاركة ← «إضافة إلى الشاشة الرئيسية».</li><li><b>أندرويد (Chrome):</b> القائمة ⋮ ← «تثبيت التطبيق».</li><li>افتح الأيقونة الجديدة وسجّل دخولك مرة واحدة.</li></ol>${UI.note('التحديث المباشر يعمل والتطبيق مفتوح. الإشعارات في الخلفية تحتاج مُرسلًا موثوقًا (FCM) — مُعطّلة في الخطة المجانية ولا ندّعي عملها.','w')}`)}</div></div>`; },
});

/* ---------- الإشعارات ---------- */
route({path:'/notifications', key:'notifications', nav:true, group:'الرقابة', icon:'bell', title:'الإشعارات', sub:'مركز الإشعارات داخل التطبيق', perm:null, live:true,
  help:{what:'كل الأحداث المهمة تصل هنا فورًا: طلبات الموافقة، تقارير الإقفال، الأجهزة الجديدة، المخزون المنخفض.',
    rules:['كل إشعار موجّه لشخص أو فئة (المالك / المدراء / الكل) ولا يراه غيرهم.','إشعار تقرير الإقفال يُنشأ مرة واحدة فقط لكل إقفال (منع التكرار).','لا نقول إن الإشعار «وصل للجوال» ما لم يكن الإرسال في الخلفية مُعدًّا ومجربًا.'],
    data:['notifications','notificationPreferences','notificationOutbox']},
  render(){ const me=Auth.me(); const f=App.ui('ntf',{f:'all'}).f;
    const mine=S.notifications.filter(n=>n.to==='ALL'||n.to===me.id||(n.to==='OWNER'&&me.role==='SUPER_ADMIN')||(n.to==='MANAGERS'&&Auth.can('register.variance.approve')));
    const rows=mine.filter(n=>f==='all'||!n.read);
    const kindI={approval:'shield',closing:'lock',security:'alert',stock:'box',loyalty:'star',info:'info'};
    return UI.sec('الإشعارات', mine.filter(n=>!n.read).length+' غير مقروءة', `${UI.chips('ntf',[['all','الكل'],['unread','غير المقروءة']],'all')}<button class="btn sm" onclick="Screens.readAll()">تعليم الكل كمقروء</button>`)
      + `<div class="card">${rows.length? rows.map(n=>`<div class="list-row" style="${n.read?'':'background:rgba(199,166,107,.07)'}"><div class="thumb">${ic(kindI[n.kind]||'info',18)}</div><div class="sp"><b style="font-size:13.5px">${esc(n.title)}</b> ${n.read?'':UI.badge('جديد','b-info')}<div class="muted small">${esc(n.body)}</div><div class="faint small num">${Core.dt(n.ts)}</div></div>${n.link?`<button class="btn sm" onclick="Screens.openNtf('${n.id}')">فتح</button>`:''}${n.read?'':`<button class="btn sm ghost" onclick="Screens.readNtf('${n.id}')">${ic('check',14)}</button>`}</div>`).join('') : UI.empty('لا توجد إشعارات','bell')}</div>`; },
});
Screens.readNtf = id => { S.notifications.find(n=>n.id===id).read=true; Store.save(); App.refresh(); };
Screens.openNtf = id => { const n=S.notifications.find(n=>n.id===id); n.read=true; Store.save(); App.go(n.link); };
Screens.readAll = () => { const me=Auth.me(); S.notifications.forEach(n=>{ if(n.to==='ALL'||n.to===me.id||(n.to==='OWNER'&&me.role==='SUPER_ADMIN')||(n.to==='MANAGERS'&&Auth.can('register.variance.approve'))) n.read=true; }); Store.save(); App.refresh(); };

/* ---------- دليل سير العمل ---------- */
const FLOWS = [
  {t:'البيع في المحل', d:'من مسح المنتج حتى الفاتورة', s:[
    ['فتح يوم العمل','رصيد افتتاح الصندوق','/register/open'],['مسح المنتج','باركود USB أو الكاميرا','/pos'],['السلة والعميل','خصم/تعديل سعر بصلاحية فقط','/pos'],['الدفع المختلط','نقد + بطاقة + تحويل + هدية','/pos'],['الفاتورة SAL','A4 أو 80mm أو PDF أو واتساب','/sales'],['دين؟','الجزء غير المدفوع يُسجّل دينًا','/finance/debts']]},
  {t:'تأجير ملابس العريس', d:'بشت · خنجر · سيف · مصر', s:[
    ['العميل والقطع','مسح باركود كل قطعة','/rentals/new'],['الفترة والحالة','منع تداخل الحجوزات + صور قبل','/rentals/new'],['الدفع والتأمين','التأمين التزام لا إيراد','/rentals/new'],['التسليم','القطع تصبح «مؤجّرة»','/rentals'],['الإرجاع','كامل أو جزئي + صور بعد','/rentals/returns'],['رد التأمين','كامل أو بخصم تلف','/rentals/returns']]},
  {t:'طابور المصر والولاء', d:'بدون مواعيد وبدون اختيار مصفف', s:[
    ['الزبون يمسح QR','اسم + هاتف + موافقة','/queue/join'],['تذكرة A0xx','يرى من أمامه والوقت التقديري','/queue/track'],['نداء التالي','أول مصفف متاح يأخذ الأقدم (FIFO)','/queue'],['بدء وإنهاء','تُسجّل معاملة خدمة واحدة','/queue'],['الدفع أو المكافأة','مدفوعة = ختم · الثالثة مجانية','/loyalty/scan'],['شاشة التلفاز','تتحدث فورًا','/display/queue']]},
  {t:'اليوم المالي', d:'فتح ← عمليات ← إقفال إلزامي ← تقرير للمالك', s:[
    ['فتح اليوم','رصيد افتتاح','/register/open'],['العمليات','بيع، إيجار، خدمات، مصروفات','/finance'],['الإقفال','إدخال النقد والبطاقة والتحويل الفعلي','/register/close'],['مطابقة كل طريقة','فرق؟ توضيح + موافقة مدير آخر','/approvals'],['قفل اليوم','لا تعديل بعده إلا بإعادة فتح معتمدة','/register/history'],['تقرير للمالك','إشعار + PDF + واتساب يدوي','/notifications']]},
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
      ${UI.card('حدود الخطة المجانية (للشفافية)', `<ul style="margin:0;padding-inline-start:18px;line-height:1.9;font-size:13px"><li>Firestore: نحو 50,000 قراءة و20,000 كتابة يوميًا و1 GiB تخزين — كافية لمحل واحد مع تصميم موفّر.</li><li>الإشعارات والمتصفح مغلق تحتاج مُرسلًا موثوقًا: مُعطّلة حاليًا، والإشعارات داخل التطبيق تعمل.</li><li>Apple Wallet / Google Wallet / Live Activities: مُجهّزة كواجهات مستقبلية وتتطلب حسابات مطوّر — البديل المجاني بطاقة PWA.</li><li>رسائل SMS للتحقق مدفوعة — لا نستخدمها، ورقم الهاتف لا يُعتبر هوية موثّقة.</li><li>واتساب: روابط wa.me مجانية والإرسال يدوي من الموظف.</li></ul>`)}
    </div>
    <div class="card mt"><div class="card-h"><h3>فهرس الشاشات (${ROUTES.filter(r=>r.nav||r.index).length})</h3></div>${UI.table('guide-idx',[{h:'الشاشة',v:r=>`<a href="#${r.path}">${r.title}</a>`},{h:'المسار',v:r=>`<span class="mono small">${r.path}</span>`},{h:'المجموعة',v:r=>r.group||'—'},{h:'الصلاحية',v:r=>r.public?UI.badge('عامة للزبون','b-info'):r.perm?`<code class="mono small">${[].concat(r.perm)[0]}</code>`:UI.badge('كل الموظفين','b-mute')},{h:'متاحة لك',v:r=>r.public||!r.perm||Auth.can(r.perm)?UI.badge('نعم','b-good'):UI.badge('لا','b-bad')}],ROUTES.filter(r=>r.nav||r.index),{size:60})}</div>`; },
});
