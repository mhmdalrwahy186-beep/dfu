// اختبار ترحيل البيانات من الإصدار 1.0 (v3) إلى 1.1 (v4) — يستخرج نسخة 1.0 من git ويشغّلها أولًا
// التشغيل: node tests/run-migration.js
const {chromium}=require('playwright'); const {execSync}=require('child_process'); const fs=require('fs'), os=require('os'), path=require('path');
const OLD='f1ac521', ROOT=path.resolve(__dirname,'..'), REPO=path.resolve(ROOT,'..','..'), REL='prototype/oman-groom-shop';
(async()=>{
  const tmp=fs.mkdtempSync(path.join(os.tmpdir(),'ogs-v10-')); fs.mkdirSync(path.join(tmp,'assets'));
  const files=execSync(`git ls-tree --name-only -r ${OLD} -- ${REL}/index.html ${REL}/assets`,{cwd:REPO}).toString().trim().split('\n');
  files.forEach(f=>fs.writeFileSync(path.join(tmp,f.replace(REL+'/','')), execSync(`git show ${OLD}:${f}`,{cwd:REPO})));
  const b=await chromium.launch(); const ctx=await b.newContext(); const p=await ctx.newPage(); const errs=[]; p.on('pageerror',e=>errs.push(e.message));
  await p.goto('file://'+path.join(tmp,'index.html')+'#/login'); await p.waitForTimeout(700);
  const v3=await p.evaluate(()=>({v:S.v, rentals:S.rentals.map(r=>r.status), n:S.notifications.length, sales:S.sales.length}));
  await p.goto('file://'+path.join(ROOT,'index.html')+'#/login'); await p.waitForTimeout(700);
  const v4=await p.evaluate(()=>({v:S.v, from:S.migratedFrom, rentals:S.rentals.map(r=>r.status), n:S.notifications.length, sales:S.sales.length, shaped:S.notifications.every(n=>n.createdAt&&('recipientRole' in n)), arrays:['rentalEvents','reportArchive','ownerActivity'].every(k=>Array.isArray(S[k]))}));
  await p.evaluate(()=>Screens.login('u0')); 
  for(const r of await p.evaluate(()=>ROUTES.filter(r=>!r.path.includes(':')&&r.path!=='/login').map(r=>r.path))){ await p.evaluate(r=>location.hash='#'+r,r); await p.waitForTimeout(120); }
  const res=[['data was v3 before',v3.v===3],['now v4, migratedFrom 3',v4.v===4&&v4.from===3],['no records lost (sales/notifications)',v4.sales===v3.sales&&v4.n>=v3.n],
    ['rental statuses mapped (no DELIVERED/PARTIAL_RETURN)',!v4.rentals.some(s=>['DELIVERED','PARTIAL_RETURN'].includes(s))],['notifications reshaped',v4.shaped],['new collections created',v4.arrays],['all routes render after migration',!errs.length]];
  res.forEach(([n,ok])=>console.log((ok?'PASS ':'FAIL ')+n)); console.log('before:',JSON.stringify(v3.rentals),' after:',JSON.stringify(v4.rentals)); if(errs.length) console.log(errs.join('\n'));
  await b.close(); fs.rmSync(tmp,{recursive:true,force:true}); process.exit(res.some(r=>!r[1])?1:0);
})();
