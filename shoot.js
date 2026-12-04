const {chromium}=require('/usr/local/lib/pnpm/5/.pnpm/playwright-core@1.59.1/node_modules/playwright-core/index.js');
(async()=>{
 const b=await chromium.launch({executablePath:'/usr/bin/google-chrome',args:['--no-sandbox']});
 const p=await b.newPage({viewport:{width:1440,height:1000}});
 const base='http://127.0.0.1:8788/';
 await p.goto(base); await p.waitForTimeout(1500);
 await p.screenshot({path:'screenshots/00-onboarding.png'});
 await p.evaluate(()=>{localStorage.agngOnboarded=1;document.querySelector('#modal').classList.add('hidden')});
  for(const t of ['overview','queue','dispatch','schedule','archive','files','accounts','lanes','mirror','routines','sops','help']){
   await p.evaluate(t=>go(t),t); await p.waitForTimeout(900);
   if(t=='sops'){await p.evaluate(()=>sop('sop/6-YouTube.md'));await p.waitForTimeout(500)}
   await p.screenshot({path:`screenshots/${t}.png`,fullPage:false});
 }
 await b.close();
})();
