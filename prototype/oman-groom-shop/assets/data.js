/* =====================================================================
   سجل الصلاحيات + قوالب الأدوار + البيانات التوضيحية الأولية
   (في النظام الفعلي: مجموعات permissions / roles / userPermissions في Firestore)
   ===================================================================== */
'use strict';

/* [المفتاح، الاسم بالعربي، حساس؟] — "حساس" = يتطلب موافقة أو لا يُمنح إلا بحذر */
const PERM_MODULES = [
  {m:'لوحة التحكم', p:[['dashboard.view','عرض لوحة التحكم'],['dashboard.revenue.view','رؤية الإيرادات في اللوحة'],['dashboard.profit.view','رؤية الأرباح في اللوحة',1]]},
  {m:'المبيعات', p:[['sales.create','إنشاء بيع'],['sales.view','عرض المبيعات'],['sales.draft.edit','تعديل المسودات'],['sales.discount.apply','تطبيق خصم'],['sales.price.override','تعديل السعر',1],['sales.cancel.request','طلب إلغاء فاتورة'],['sales.cancel.approve','اعتماد إلغاء فاتورة',1],['sales.invoice.print','طباعة الفاتورة'],['sales.invoice.share','مشاركة الفاتورة']]},
  {m:'الإيجارات (داخلي فقط)', p:[['rentals.reservations.create','إنشاء حجز إيجار'],['rentals.reservations.view','عرض الحجوزات'],['rentals.reservations.edit','تعديل حجز / تجهيز للاستلام'],['rentals.reservations.cancel.request','طلب إلغاء حجز'],['rentals.reservations.cancel.approve','اعتماد إلغاء حجز',1],['rentals.calendar.view','تقويم الإيجار الداخلي'],['rentals.deliver','تسليم القطع'],['rentals.return','استلام المرتجع'],['rentals.photos.upload','رفع صور الحالة'],['rentals.price.override','تعديل سعر الإيجار / خصم',1]]},
  {m:'تسجيل المدفوعات (يدوي)', p:[['payments.record','تسجيل مبلغ مستلم'],['payments.refund.request','طلب استرداد'],['payments.refund.approve','اعتماد استرداد',1]]},
  {m:'المخزون', p:[['inventory.view','عرض المخزون'],['inventory.create','إضافة منتج/قطعة'],['inventory.edit','تعديل منتج/قطعة'],['inventory.archive','أرشفة'],['inventory.cost.view','رؤية سعر التكلفة',1],['inventory.adjust.request','طلب تعديل كمية'],['inventory.adjust.approve','اعتماد تعديل كمية',1]]},
  {m:'العملاء', p:[['customers.view','عرض العملاء'],['customers.create','إضافة عميل'],['customers.edit','تعديل عميل']]},
  {m:'الولاء', p:[['loyalty.view','عرض بطاقات الولاء'],['loyalty.create','تسجيل عضو'],['loyalty.scan','مسح QR'],['loyalty.stamp','إضافة ختم'],['loyalty.redeem','استبدال المكافأة'],['loyalty.reverse.request','طلب عكس ختم'],['loyalty.reverse.approve','اعتماد عكس ختم',1]]},
  {m:'بطاقات الهدايا', p:[['giftcards.create','إصدار بطاقة هدية'],['giftcards.view','عرض البطاقات'],['giftcards.redeem','الدفع ببطاقة هدية'],['giftcards.cancel.request','طلب إلغاء بطاقة']]},
  {m:'الطابور', p:[['queue.view','عرض الطابور'],['queue.join','تسجيل زبون'],['queue.call','نداء التالي'],['queue.start','بدء الخدمة'],['queue.complete','إنهاء الخدمة'],['queue.skip','تخطي غائب'],['queue.cancel','إلغاء تذكرة'],['queue.manage','إدارة الطابور']]},
  {m:'الحضور', p:[['attendance.checkin','تسجيل حضور'],['attendance.checkout','تسجيل انصراف'],['attendance.break','الاستراحة'],['attendance.view.own','عرض حضوري'],['attendance.view.all','عرض حضور الجميع'],['attendance.correct.request','طلب تصحيح'],['attendance.correct.approve','اعتماد تصحيح',1]]},
  {m:'المالية', p:[['finance.revenue.view','رؤية الإيرادات'],['finance.profit.view','رؤية الأرباح',1],['finance.expenses.create','تسجيل مصروف'],['finance.expenses.view','عرض المصروفات'],['finance.expenses.edit','تعديل مصروف',1],['finance.debts.view','عرض الديون'],['finance.debts.collect','تحصيل الديون'],['finance.salaries.view','رؤية الرواتب',1],['finance.salaries.manage','إدارة الرواتب',1],['finance.commissions.manage','إدارة العمولات',1]]},
  {m:'الصندوق', p:[['register.open','فتح يوم العمل'],['register.close','إقفال يوم العمل'],['register.closing.view','عرض تقارير الإقفال'],['register.variance.approve','اعتماد فروقات الإقفال',1],['register.reopen','طلب إعادة فتح يوم',1]]},
  {m:'التقارير', p:[['reports.view','عرض التقارير'],['reports.generate','إنشاء تقرير رسمي (أرشفة)'],['reports.export','تصدير التقارير',1],['reports.archive.view','أرشيف التقارير',1]]},
  {m:'المالك', p:[['owner.notifications.view','إشعارات المالك',1],['owner.notifications.read','تعليم إشعارات المالك كمقروءة',1],['owner.activity.view','سجل نشاط المالك',1],['owner.monitoring.view','متابعة المالك عن بُعد',1]]},
  {m:'المستخدمون', p:[['users.create','إنشاء مستخدم',1],['users.view','عرض المستخدمين'],['users.edit','تعديل مستخدم',1],['users.suspend','إيقاف مستخدم',1],['users.permissions.manage','إدارة الصلاحيات',1]]},
  {m:'النظام', p:[['settings.view','عرض الإعدادات'],['settings.edit','تعديل الإعدادات',1],['security.manage','إدارة الأمان',1],['audit.view','عرض سجل التدقيق'],['notifications.manage','إدارة الإشعارات'],['backup.export','تصدير نسخة احتياطية',1],['backup.restore','استعادة نسخة',1]]},
];
const ALL_PERMS = PERM_MODULES.flatMap(m => m.p.map(p => p[0]));
const PERM_LABEL = Object.fromEntries(PERM_MODULES.flatMap(m => m.p.map(p => [p[0], p[1]])));

const ROLE_TEMPLATES = {
  SUPER_ADMIN:{n:'المالك', d:'كل الصلاحيات — حساب محمي', perms:ALL_PERMS},
  MANAGER:{n:'مدير', d:'إدارة يومية واعتماد الطلبات', perms:ALL_PERMS.filter(k=>!['finance.salaries.manage','backup.restore','users.create','security.manage'].includes(k) && !k.startsWith('owner.'))},
  ACCOUNTANT:{n:'محاسب', d:'المالية والتقارير والإقفال', perms:['dashboard.view','dashboard.revenue.view','dashboard.profit.view','sales.view','rentals.reservations.view','rentals.calendar.view','inventory.view','inventory.cost.view','customers.view','giftcards.view','payments.record','payments.refund.request','finance.revenue.view','finance.profit.view','finance.expenses.create','finance.expenses.view','finance.debts.view','finance.debts.collect','finance.salaries.view','register.open','register.close','register.closing.view','reports.view','reports.generate','reports.export','reports.archive.view','attendance.checkin','attendance.checkout','attendance.break','attendance.view.own','attendance.correct.request','notifications.manage']},
  SALESPERSON:{n:'موظف مبيعات', d:'نقطة البيع والإيجار والعملاء', perms:['dashboard.view','sales.create','sales.view','sales.draft.edit','sales.cancel.request','sales.invoice.print','sales.invoice.share','rentals.reservations.create','rentals.reservations.view','rentals.reservations.edit','rentals.reservations.cancel.request','rentals.calendar.view','rentals.deliver','rentals.return','rentals.photos.upload','payments.record','payments.refund.request','inventory.view','inventory.adjust.request','customers.view','customers.create','customers.edit','loyalty.view','loyalty.create','loyalty.scan','giftcards.create','giftcards.view','giftcards.redeem','queue.view','queue.join','register.open','register.close','finance.debts.view','finance.debts.collect','finance.expenses.create','attendance.checkin','attendance.checkout','attendance.break','attendance.view.own','attendance.correct.request']},
  MUSSAR_STYLIST:{n:'مصفف مصر', d:'الطابور والولاء', perms:['payments.record','queue.view','queue.call','queue.start','queue.complete','queue.skip','loyalty.view','loyalty.scan','loyalty.stamp','loyalty.redeem','loyalty.reverse.request','customers.view','attendance.checkin','attendance.checkout','attendance.break','attendance.view.own','attendance.correct.request']},
  CUSTOM:{n:'مخصص', d:'بدون صلاحيات افتراضية', perms:[]},
};

const PAY_METHODS = {CASH:'نقدًا', CARD_POS:'بطاقة / POS', BANK_TRANSFER:'تحويل بنكي', GIFT_CARD:'بطاقة هدية'};
const PAY_ICON = {CASH:'cash', CARD_POS:'card', BANK_TRANSFER:'bank', GIFT_CARD:'gift'};
const EXPENSE_CATS = ['إيجار المحل','كهرباء','ماء','إنترنت','مصروفات موظفين','مستلزمات','صيانة','مواصلات','رواتب','عمولات','أخرى'];

function seedBase(){
  const today = Core.today();
  const d = n => Core.addDays(today, n);
  return {
    v: 4,
    session: null,
    settings: {
      shopName:'', phone:'', address:'', crNo:'',
      country:'Oman', currency:'OMR', timezone:'Asia/Muscat', lang:'ar',
      mussarPrice: 3000,           // قيمة تجريبية — يحددها المالك
      mussarPriceDemo: true,
      serviceMinutes: 15, graceMinutes: 5, inactivityMinutes: 30,
      vat: {status:'NOT_CONFIGURED', rateBp:0},
      commission: {mode:'DISABLED', value:0},
      loyaltyRule: 'TWO_PAID_THIRD_FREE',
      rentalTerms: 'تُعاد القطع بنفس الحالة في الموعد المحدد. يُسترد التأمين بعد الفحص. أي تلف يُخصم وفق التقييم.',
      thankYou: 'شكرًا لزيارتكم — نتمنى لكم مناسبة سعيدة',
      welcome: 'أهلًا وسهلًا بكم — امسح رمز QR عند المدخل للانضمام إلى الطابور',
      brand: {primary:'#142D25', gold:'#C7A66B', logo:null},
      displaySound: true,
    },
    users: [
      {id:'u0', name:'صاحب المحل', email:'owner@example.com', role:'SUPER_ADMIN', status:'ACTIVE', allow:[], deny:[], phone:'', salary:0, protected:true},
      {id:'u1', name:'سعيد الهنائي', email:'manager@example.com', role:'MANAGER', status:'ACTIVE', allow:[], deny:[], phone:'+968 9100 0001', salary:450000},
      {id:'u2', name:'علي المعمري', email:'accountant@example.com', role:'ACCOUNTANT', status:'ACTIVE', allow:[], deny:[], phone:'+968 9100 0002', salary:400000},
      {id:'u3', name:'محمد الرواحي', email:'sales@example.com', role:'SALESPERSON', status:'ACTIVE', allow:[], deny:[], phone:'+968 9100 0003', salary:330000},
      {id:'u4', name:'سالم الحارثي', email:'salem@example.com', role:'MUSSAR_STYLIST', status:'ACTIVE', allow:[], deny:[], phone:'+968 9100 0004', salary:300000},
      {id:'u5', name:'خالد البلوشي', email:'khalid@example.com', role:'MUSSAR_STYLIST', status:'ACTIVE', allow:[], deny:[], phone:'+968 9100 0005', salary:300000},
      {id:'u6', name:'ناصر الكندي', email:'nasser@example.com', role:'MUSSAR_STYLIST', status:'ACTIVE', allow:[], deny:[], phone:'+968 9100 0006', salary:300000},
      {id:'u7', name:'حمد الشكيلي', email:'hamad@example.com', role:'MUSSAR_STYLIST', status:'SUSPENDED', allow:[], deny:[], phone:'+968 9100 0007', salary:280000},
    ],
    customRoles: [],
    stylists: { u4:{status:'OFF_DUTY'}, u5:{status:'OFF_DUTY'}, u6:{status:'OFF_DUTY'}, u7:{status:'OFF_DUTY'} },
    categories: [
      {id:'c1',name:'مصار',type:'RETAIL'},{id:'c2',name:'دشاديش',type:'RETAIL'},{id:'c3',name:'كمم',type:'RETAIL'},
      {id:'c4',name:'إكسسوارات',type:'RETAIL'},{id:'c5',name:'عطور وبخور',type:'RETAIL'},
      {id:'r1',name:'بشت',type:'RENTAL'},{id:'r2',name:'خنجر',type:'RENTAL'},{id:'r3',name:'سيف',type:'RENTAL'},{id:'r4',name:'مصر',type:'RENTAL'},{id:'r5',name:'أخرى',type:'RENTAL'},
    ],
    products: [
      {id:'p1',sku:'MS-001',barcode:'6291000000011',nameAr:'مصر كشميري فاخر',nameEn:'Premium Kashmiri Mussar',cat:'c1',cost:17000,price:28000,qty:12,min:4,active:true,img:null},
      {id:'p2',sku:'MS-002',barcode:'6291000000028',nameAr:'مصر ترمة',nameEn:'Tirma Mussar',cat:'c1',cost:11000,price:18500,qty:3,min:5,active:true,img:null},
      {id:'p3',sku:'DS-001',barcode:'6291000000035',nameAr:'دشداشة عُمانية',nameEn:'Omani Dishdasha',cat:'c2',cost:8000,price:15000,qty:24,min:6,active:true,img:null},
      {id:'p4',sku:'KM-001',barcode:'6291000000042',nameAr:'كمة مطرزة يدويًا',nameEn:'Hand-embroidered Kumma',cat:'c3',cost:6000,price:12000,qty:30,min:8,active:true,img:null},
      {id:'p5',sku:'AC-001',barcode:'6291000000059',nameAr:'عصا (خيزرانة)',nameEn:'Cane (Khaizarana)',cat:'c4',cost:3000,price:6500,qty:18,min:5,active:true,img:null},
      {id:'p6',sku:'PF-001',barcode:'6291000000066',nameAr:'عطر عود 50 مل',nameEn:'Oud Perfume 50ml',cat:'c5',cost:12000,price:22000,qty:9,min:4,active:true,img:null},
      {id:'p7',sku:'PF-002',barcode:'6291000000073',nameAr:'بخور مجموعة',nameEn:'Bakhoor Set',cat:'c5',cost:null,price:8750,qty:15,min:5,active:true,img:null},
      {id:'p8',sku:'AC-002',barcode:'6291000000080',nameAr:'حزام خنجر',nameEn:'Khanjar Belt',cat:'c4',cost:4500,price:9000,qty:7,min:3,active:true,img:null},
    ],
    rentalItems: [
      {id:'ri1',code:'RB-0012',barcode:'2900000000123',name:'بشت مطرّز ذهبي',cat:'r1',cost:180000,price:35000,status:'AVAILABLE',cond:'ممتازة',img:null},
      {id:'ri2',code:'RB-0007',barcode:'2900000000079',name:'بشت كشميري أسود',cat:'r1',cost:160000,price:30000,status:'AVAILABLE',cond:'ممتازة',img:null},
      {id:'ri3',code:'RB-0003',barcode:'2900000000031',name:'بشت بني ملكي',cat:'r1',cost:150000,price:30000,status:'AVAILABLE',cond:'جيدة',img:null},
      {id:'ri4',code:'RK-0004',barcode:'2900000000048',name:'خنجر سعيدي فضة',cat:'r2',cost:220000,price:25000,status:'AVAILABLE',cond:'ممتازة',img:null},
      {id:'ri5',code:'RK-0009',barcode:'2900000000093',name:'خنجر صوري',cat:'r2',cost:140000,price:20000,status:'AVAILABLE',cond:'جيدة',img:null},
      {id:'ri6',code:'RS-0002',barcode:'2900000000024',name:'سيف عُماني تقليدي',cat:'r3',cost:90000,price:15000,status:'MAINTENANCE',cond:'تحتاج تلميع',img:null},
      {id:'ri7',code:'RM-0006',barcode:'2900000000062',name:'مصر كشميري للمناسبات',cat:'r4',cost:40000,price:10000,status:'AVAILABLE',cond:'ممتازة',img:null},
      {id:'ri8',code:'RS-0005',barcode:'2900000000055',name:'سيف بغمد فضي',cat:'r3',cost:120000,price:18000,status:'AVAILABLE',cond:'ممتازة',img:null},
    ],
    customers: [
      {id:'cu1',name:'أحمد بن سعيد',phone:'+968 9221 4412',email:'',created:d(-60),prefs:{wa:true}},
      {id:'cu2',name:'خالد بن علي',phone:'+968 9330 2291',email:'',created:d(-75),prefs:{wa:true}},
      {id:'cu3',name:'ماجد السيابي',phone:'+968 9611 0870',email:'majid@example.com',created:d(-20),prefs:{wa:false}},
      {id:'cu4',name:'سيف العبري',phone:'+968 9744 1203',email:'',created:d(-9),prefs:{wa:true}},
      {id:'cu5',name:'يوسف الحبسي',phone:'+968 9152 7730',email:'',created:d(-3),prefs:{wa:true}},
    ],
    sales:[], saleItems:[], rentals:[], payments:[], refunds:[], receivables:[], debtCollections:[],
    inventoryMovements:[], expenses:[], cashMovements:[], services:[],
    queue:[], queueEvents:[],
    loyaltyCards:[], loyaltyStamps:[], loyaltyRedemptions:[],
    giftCards:[], giftCardTx:[],
    attendance:[], salaries:[], commissions:[],
    businessDays:[], dailyClosings:[],
    approvals:[], audit:[], notifications:[], notificationReadStates:{}, ownerActivity:[], devices:[], securityEvents:[], idem:{},
    rentalEvents:[], reportArchive:[],
    counters:{SAL:127, RNT:42, SVC:401, Q:13, GC:1004, APR:0, LC:2290, EXP:0, PAY:0, RPT:0, EVT:0},
    /* إحصاءات يومية مجمّعة للأيام السابقة (مجموعة dailyStatistics) */
    dailyStatistics: [
      {date:d(-6),retail:210500,rent:320000,mus:57000,cash:240000,card:290000,bank:57500,exp:12000,paidSvc:19,freeSvc:3},
      {date:d(-5),retail:160000,rent:410000,mus:72000,cash:221000,card:350000,bank:71000,exp:5500,paidSvc:24,freeSvc:5},
      {date:d(-4),retail:120250,rent:180000,mus:48000,cash:150250,card:160000,bank:38000,exp:0,paidSvc:16,freeSvc:2},
      {date:d(-3),retail:98500,rent:95000,mus:39000,cash:110500,card:90000,bank:32000,exp:20000,paidSvc:13,freeSvc:2},
      {date:d(-2),retail:132000,rent:140000,mus:45000,cash:150000,card:120000,bank:47000,exp:3000,paidSvc:15,freeSvc:4},
      {date:d(-1),retail:175750,rent:210000,mus:54000,cash:190750,card:200000,bank:49000,exp:7500,paidSvc:18,freeSvc:3},
    ],
    integrations: {
      firebase:{status:'REQUIRES_EXTERNAL_CONFIGURATION'},
      appCheck:{status:'REQUIRES_EXTERNAL_CONFIGURATION'},
      fcm:{status:'DISABLED_NO_TRUSTED_SENDER'},
      whatsappLinks:{status:'ENABLED'},
      whatsappApi:{status:'DISABLED'},
      appleWallet:{status:'EXTERNAL_SETUP_REQUIRED'},
      googleWallet:{status:'EXTERNAL_SETUP_REQUIRED'},
      liveActivities:{status:'EXTERNAL_SETUP_REQUIRED'},
      fcmLocal:{status:'DISABLED'},
      onlinePayments:{status:'NOT_USED_BY_DESIGN'},
    },
  };
}

/* يُنشئ عمليات اليوم التوضيحية عبر طبقة العمليات نفسها، لتكون الأرقام متسقة */
function seedToday(){
  const as = uid => { S.session = {uid, deviceId:'seed'}; };
  as('u3');
  D.openDay(20000, 'افتتاح تجريبي');
  ['u4','u5','u6'].forEach(u=>{ as(u); D.attendance('IN'); });
  as('u6'); D.attendance('BREAK_START');
  as('u3');
  D.createSale({customerId:'cu3', lines:[{pid:'p1',q:1},{pid:'p4',q:1}], discount:0, payments:[{m:'CARD_POS',v:40000}]});
  D.createSale({customerId:null, lines:[{pid:'p6',q:1},{pid:'p7',q:2}], discount:0, payments:[{m:'CASH',v:39500}]});
  as('u1');
  D.createSale({customerId:'cu4', lines:[{pid:'p3',q:2},{pid:'p5',q:1}], discount:1500, payments:[{m:'CASH',v:20000},{m:'BANK_TRANSFER',v:5000}]});
  as('u3');
  const r = D.createRental({customerId:'cu1', itemIds:['ri1','ri4'], from:Core.today(), to:Core.addDays(Core.today(),2), deposit:20000, conds:{}, payments:[{m:'CARD_POS',v:60000},{m:'CASH',v:20000}]});
  D.deliverRental(r.no);
  const r2 = D.createRental({customerId:'cu3', itemIds:['ri5'], from:Core.addDays(Core.today(),-3), to:Core.addDays(Core.today(),-1), deposit:10000, conds:{}, payments:[{m:'CASH',v:30000}]});
  D.deliverRental(r2.no);
  D.createRental({customerId:'cu4', itemIds:['ri2','ri8'], from:Core.addDays(Core.today(),3), to:Core.addDays(Core.today(),5), deposit:15000, conds:{}, payments:[{m:'BANK_TRANSFER',v:20000}]});
  const r4 = D.createRental({customerId:'cu5', itemIds:['ri3'], from:Core.addDays(Core.today(),1), to:Core.addDays(Core.today(),2), deposit:0, conds:{}, payments:[{m:'CASH',v:30000}]});
  D.markReady(r4.no);
  D.addExpense({cat:'مستلزمات', desc:'أكياس تغليف وشماعات', v:8000, m:'CASH'});
  // بطاقة ولاء لعميل
  const lc = D.loyaltyRegister('cu2');
  // طابور
  as('u3');
  [['يوسف','+968 9000 1111'],['حمد',''],['مازن',''],['عبدالله',''],['خالد بن علي','+968 9330 2291'],['سعود',''],['طلال','']].forEach(([n,p])=>D.queueJoin(n,p,'RECEPTION'));
  as('u4'); D.callNext(); D.startService();
  as('u5'); D.callNext(); D.startService(); D.completeService({mode:'PAID', method:'CASH', loyaltyId:lc.id});
  as('u5'); D.callNext();
  // طلب موافقة تجريبي
  as('u3'); D.requestApproval('INVENTORY_ADJUST','p2','قطعتان تالفتان من الشحنة',{pid:'p2',delta:-2});
  D.scanOverdue();
  as('u2'); const g=REPORTS.fin.list[0]; const R=g[3](Core.today(),Core.today()); D.archiveReport({key:g[0],title:g[1],type:g[2],from:Core.today(),to:Core.today(),...R});
  S.audit.forEach(a=>a.seed=true);
  S.session = null;
}
