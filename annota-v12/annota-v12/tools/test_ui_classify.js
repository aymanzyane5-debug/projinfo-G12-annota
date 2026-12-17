// Test UI des nouveautés (classification, flèches, skip, fichier, reviewer). Base fraîche + seed_demo, serveur sur 8765, puis : node tools/test_ui_classify.js
const {JSDOM,CookieJar,VirtualConsole}=require('jsdom');
const BASE='http://127.0.0.1:8765',sleep=ms=>new Promise(r=>setTimeout(r,ms)),errors=[],IMGS=require('./test_images.json');
(async()=>{
  const jar=new CookieJar(),vc=new VirtualConsole();
  vc.on('jsdomError',e=>{const m=e.detail&&e.detail.message||e.message;if(!/Could not load link|fonts\.g/.test(m))errors.push('jsdomError: '+m)});
  const dom=await JSDOM.fromURL(BASE+'/',{runScripts:'dangerously',resources:'usable',cookieJar:jar,pretendToBeVisual:true,virtualConsole:vc,
    beforeParse(w){w.matchMedia=()=>({matches:false});w.scrollTo=()=>{};w.confirm=()=>true;w.FormData=FormData;w.File=File;w.Blob=Blob;
      w.addEventListener('error',e=>errors.push('window.error: '+e.message));
      w.addEventListener('unhandledrejection',e=>errors.push('unhandled: '+(e.reason&&e.reason.message)));
      w.fetch=async(u,o={})=>{const r=await fetch(new URL(u,BASE).href,{...o,headers:{...(o.headers||{}),cookie:jar.getCookieStringSync(BASE)}});(r.headers.getSetCookie?.()||[]).forEach(c=>jar.setCookieSync(c,BASE));return r}}});
  const w=dom.window,d=w.document,ev=c=>w.eval(c),txt=()=>(d.querySelector('#pgc')?.textContent||'').replace(/\s+/g,' '),toast=()=>d.querySelector('#toast').textContent;
  const until=async(f,ms=8000)=>{const t=Date.now();while(Date.now()-t<ms){try{if(f())return true}catch(e){}await sleep(100)}return false};
  const ok=(c,m)=>{console.log((c?'  OK  ':'ÉCHEC ')+m);if(!c)errors.push('ÉCHEC: '+m)};
  const goto=async(p,a,need)=>{ev(`go('${p}'${a!==undefined?','+a:''})`);return until(()=>ev('pg')==p&&d.querySelector('#pgc')&&!d.querySelector('#pgc .sk')&&(need?txt().includes(need):true))};
  const login=async(u,p)=>{await sleep(900);ev("go('login')");await sleep(500);await until(()=>d.querySelector('#lg-u'));d.querySelector('#lg-u').value=u;d.querySelector('#lg-p').value=p;ev('login()');return until(()=>d.querySelector('#pgc')&&txt().includes('Good morning'))};
  const mf=(n,i)=>new File([Buffer.from(IMGS[i],'base64')],n,{type:'image/png'});
  const fire=(t,x,y,el)=>(el||d).dispatchEvent(new w.MouseEvent(t,{clientX:x,clientY:y,bubbles:true,cancelable:true,button:0}));
  const key=(k,o={})=>d.dispatchEvent(new w.KeyboardEvent('keydown',{key:k,bubbles:true,cancelable:true,...o}));
  await until(()=>d.querySelector('#lg-u'));
  const cb=s=>[...d.querySelectorAll(s)];
  // ---- admin : nouveau projet de classification
  ok(await login('admin','admin123'),'connexion admin');
  ok(await goto('newproject',undefined,'7. Annotators')&&txt().includes('Type of annotation'),'nouveau projet : choix du type d\'annotation');
  ev("npType('text')");ev("npTask('classify')");await sleep(200);
  ok(txt().includes('Labels for the texts')&&txt().includes('exactly one label'),'classification : libellés adaptés');
  d.querySelector('#np-name').value='UIClass';for(const l of ['Positive','Negative']){d.querySelector('#np-l').value=l;ev('addLabel()')}
  d.querySelector('#np-paste').value='great product\nterrible service\nit was ok';
  cb('.np-rv')[0].checked=true;cb('.np-a')[0].checked=true;
  ev('createProject()');
  ok(await until(()=>ev('PR.some(p=>p[0]=="UIClass")'),15000),'projet de classification créé via l\'interface');
  const ui=ev('PR.findIndex(p=>p[0]=="UIClass")');ok(ev(`PX[${ui}].task`)=='classify'&&ev(`PX[${ui}].type`)=='text','projet : texte + classification');
  await goto('queue',undefined,'Skipped');ok(txt().includes('Skipped items file'),'admin : bouton du fichier des skips');
  // ---- annotateur : éditeur de classification, flèches, skip
  await login('ann3','demo1234');await goto('work');
  const ci=ev('PR.findIndex(p=>p[0].startsWith("Offensive or Not"))');ok(ci>=0,'projet de démo de classification visible');
  ok(await goto('annotate',ci,'Choose the label of this text'),'éditeur de classification (texte)');
  ok(d.querySelectorAll('#pgc .btn').length>=6&&/Previous/.test(txt())&&/Next/.test(txt())&&/Skip/.test(txt()),'flèches Previous / Next + Skip + Submit');
  const first=ev('CUR.id');
  key('Enter');await sleep(300);ok(/Choose a label first/.test(toast()),'sans label : soumission refusée');
  key('2');await sleep(300);ok(ev('BOXES[0].label')=='Not offensive'&&/Selected: Not offensive/.test(txt()),'touche 2 : label « Not offensive »');
  ev(`navItem(${ci},'next')`);ok(await until(()=>ev('CUR&&CUR.id')!=first),'flèche suivante : autre data (rien soumis)');
  ok(await until(()=>/\d+ \/ \d+/.test(txt())),'position affichée (k / n)');
  key('ArrowLeft');ok(await until(()=>ev('CUR&&CUR.id')==first),'touche ← : retour à la data précédente');
  ev(`skipItem(${ci})`);ok(await until(()=>/reviewer were notified/.test(toast())),'skip : admin et reviewer prévenus');
  const second=ev('CUR&&CUR.id');ok(second&&second!=first,'on passe à la data suivante');
  key('1');await sleep(300);key('Enter');ok(await until(()=>ev('CUR&&CUR.id')!=second),'label + Entrée : data soumise, suivante affichée');
  // ---- reviewer : fichier des skips + prise en charge
  await login('reviewer2','demo1234');await goto('fixes',undefined,'skipped');
  ok(/Skipped items file/.test(txt())&&/Take it/.test(txt()),'reviewer : fichier + bouton « Take it »');
  const aid=ev('Object.values(SKO).flat()[0].aid');ev(`takeItem(${aid})`);
  ok(await until(()=>/Data to fix|to fix/.test(txt())&&ev('Object.values(FX).flat().some(x=>x.aid=='+aid+')')),'la data passée est dans « Data to fix »');
  ev(`openFix(${ev('Object.keys(FX).find(k=>FX[k].some(x=>x.aid=='+aid+'))')},${ev('(()=>{const k=Object.keys(FX).find(k=>FX[k].some(x=>x.aid=='+aid+'));return FX[k].findIndex(x=>x.aid=='+aid+')})()')})`);
  ok(await until(()=>/Choose the label/.test(txt())),'le reviewer ouvre l\'éditeur de classification');
  key('1');await sleep(300);ev(`submitFix(${ev('FXI.p')})`);ok(await until(()=>/Fixed and validated/.test(toast())),'le reviewer annote lui-même : validée');
  console.log(errors.length?'\nERREURS:\n'+errors.join('\n'):'\nAucune erreur JavaScript.');
  w.close();process.exit(errors.length?1:0);
})().catch(e=>{console.error('CRASH',e);process.exit(2)});
