// Test de l'interface v8 dans jsdom (npm i jsdom ; Node 20+). Base fraîche + seed_demo, serveur : python manage.py runserver 8765 --noreload, puis : node tools/test_ui_v8.js
const {JSDOM,CookieJar,VirtualConsole}=require('jsdom');
const BASE='http://127.0.0.1:8765',sleep=ms=>new Promise(r=>setTimeout(r,ms)),errors=[];
(async()=>{
  const jar=new CookieJar(),vc=new VirtualConsole();
  vc.on('jsdomError',e=>{const m=e.detail&&e.detail.message||e.message;if(!/Could not load link|fonts\.g|Could not load img|Could not load image/.test(m))errors.push('jsdomError: '+m)});
  const dom=await JSDOM.fromURL(BASE+'/',{runScripts:'dangerously',resources:'usable',cookieJar:jar,pretendToBeVisual:true,virtualConsole:vc,
    beforeParse(w){w.matchMedia=()=>({matches:false});w.scrollTo=()=>{};w.confirm=()=>true;w.FormData=FormData;w.File=File;w.Blob=Blob;
      w.HTMLElement.prototype.getBoundingClientRect=function(){return {left:0,top:0,width:400,height:400*this.offsetHeight/(this.offsetWidth||1)||266.67,right:400,bottom:266.67}};
      w.addEventListener('error',e=>errors.push('window.error: '+e.message));
      w.addEventListener('unhandledrejection',e=>errors.push('unhandled: '+(e.reason&&e.reason.message)));
      w.fetch=async(u,o={})=>{const r=await fetch(new URL(u,BASE).href,{...o,headers:{...(o.headers||{}),cookie:jar.getCookieStringSync(BASE)}});(r.headers.getSetCookie?.()||[]).forEach(c=>jar.setCookieSync(c,BASE));return r}}});
  const w=dom.window,d=w.document,ev=c=>w.eval(c),txt=()=>(d.querySelector('#pgc')?.textContent||'').replace(/\s+/g,' '),toast=()=>d.querySelector('#toast').textContent,mtxt=()=>(d.querySelector('#modal')?.textContent||'').replace(/\s+/g,' ');
  const until=async(f,ms=8000)=>{const t=Date.now();while(Date.now()-t<ms){try{if(f())return true}catch(e){}await sleep(100)}return false};
  const ok=(c,m)=>{console.log((c?'  OK  ':'ÉCHEC ')+m);if(!c)errors.push('ÉCHEC: '+m)};
  const goto=async(p,a,need)=>{ev(`go('${p}'${a!==undefined?','+a:''})`);return until(()=>ev('pg')==p&&d.querySelector('#pgc')&&!d.querySelector('#pgc .sk')&&(need?txt().includes(need):true))};
  const login=async(u,p)=>{await sleep(600);ev("go('login')");await sleep(400);await until(()=>d.querySelector('#lg-u'));d.querySelector('#lg-u').value=u;d.querySelector('#lg-p').value=p;ev('login()');return until(()=>d.querySelector('#pgc')&&txt().includes('Good morning'))};
  const key=(k,o={})=>d.dispatchEvent(new w.KeyboardEvent('keydown',{key:k,bubbles:true,cancelable:true,...o}));
  const pdown=(el,x,y,o={})=>el.dispatchEvent(new w.MouseEvent('pointerdown',{clientX:x,clientY:y,bubbles:true,cancelable:true,button:0,...o}));
  const pup=()=>w.dispatchEvent(new w.MouseEvent('pointerup',{bubbles:true}));
  const pidx=n=>ev(`PR.findIndex(p=>p[0].startsWith(${JSON.stringify(n)}))`);
  await until(()=>d.querySelector('#lg-u'));

  // ============ ADMIN ============
  ok(await login('admin','admin123'),'connexion admin');
  ok(txt().includes('declared day(s) of tracking projects are not checked yet'),'bandeau : jours déclarés à contrôler');
  ok(await goto('perf',undefined,'Hours worked per day'),'page Performance');
  ok(d.querySelectorAll('#pgc svg path').length>10&&txt().includes('Items done per day')&&txt().includes('Quality per day'),'graphiques : data / heures / qualité par jour');
  ok(txt().includes('HOURS WORKED')&&txt().includes('ITEMS DONE')&&txt().includes('TIME PER ITEM')&&txt().includes('QUALITY'),'indicateurs clés');
  ok(txt().includes('Alerts')&&txt().includes('no activity since'),'alertes (annotateur inactif)');
  ok(txt().includes('Progress & forecast')&&/Late|On track/.test(txt()),'prévision de fin par projet');
  ok(d.querySelector('[data-tip]')&&/items|h/.test(d.querySelector('[data-tip]').getAttribute('data-tip')),'info-bulle au survol');
  ok(d.querySelector('a[href^="/api/performance/export/"]'),'bouton feuille de temps CSV');
  ev("pfSet({tab:'team'})");ok(await until(()=>d.querySelector('.hm')&&txt().includes('Activity (items per day)')),'onglet Annotators : carte d\'activité');
  const row=d.querySelector('#pgc tr.cl');row.dispatchEvent(new w.MouseEvent('click',{bubbles:true}));
  ok(await until(()=>mtxt().includes('Day by day')),'détail jour par jour d\'un annotateur');ev('closeM()');
  ev("pfSet({tab:'overview',days:7})");ok(await until(()=>ev('PERF.days.length')==7),'période 7 jours');
  const cvat=pidx('Street Scenes');ev(`pfSet({project:String(PID[${cvat}])})`);ok(await until(()=>ev('PERF.projects.length')==1&&ev('PERF.rows.length')==3),'filtre projet (suivi seul : 3 annotateurs)');
  ev("pfSet({tab:'qc',project:''})");ok(await until(()=>txt().includes('Waiting for check')&&d.querySelector('#pgc button.btn.p')),'onglet Declared days : jours à contrôler');
  [...d.querySelectorAll('#pgc button')].find(b=>b.textContent=='Check').click();
  ok(await until(()=>d.querySelector('#qc-c')),'fenêtre de contrôle qualité');
  d.querySelector('#qc-c').value='20';d.querySelector('#qc-o').value='19';ev("saveQc(WLS[0].id,'approved')");
  ok(await until(()=>/Day approved/.test(toast())),'jour approuvé (19/20)');

  // nouveau projet : déroulement + types
  ok(await goto('newproject',undefined,'Workflow'),'nouveau projet : choix du déroulement');
  ok(txt().includes('Annotate + review')&&txt().includes('Annotate only')&&txt().includes('Tracking only'),'3 déroulements proposés');
  ok(['Boxes','Polygons','Points','Classify','Tags','Transcribe'].every(t=>txt().includes(t)),'6 types d\'annotation pour les images');
  ev("npTask('polygon')");ok(txt().includes('Classes of regions')&&mtxt()==''&&d.querySelector('#np-c5').textContent.includes('IoU'),'polygones : aide classes + golden');
  ev("npType('text')");ok(!txt().includes('Polygons')&&txt().includes('Rewrite / translate'),'texte : types adaptés');
  ev("npWf('track')");ok(d.querySelector('#np-tv')&&d.querySelector('#np-c5').style.display=='none'&&d.querySelector('#np-tkh').style.display=='none','suivi seul : volume cible, ni import ni golden');
  d.querySelector('#np-name').value='Lidar in Segments.ai';d.querySelector('#np-tv').value='5000';d.querySelector('#np-dt').value='200';d.querySelector('#np-dh').value='6';
  const cb=s=>[...d.querySelectorAll(s)];cb('.np-rv')[0].checked=true;cb('.np-a')[0].checked=true;cb('.np-a')[1].checked=true;
  ev('createProject()');ok(await until(()=>ev('pg')=='project'&&txt().includes('TARGET VOLUME')&&txt().includes('Declared days'),10000),'projet en suivi seul créé : vue d\'ensemble dédiée');
  ok(txt().includes('📈 Tracking only'),'badge « Tracking only »');
  ev("projTab(arg,'settings')");ok(await until(()=>d.querySelector('#ps-tv')&&d.querySelector('#ps-dt').value=='200'),'réglages : volume et objectifs');
  const veh=pidx('Vehicle');ev(`projTab(${veh},'settings')`);ok(await until(()=>d.querySelector('#ps-rv')),'réglages : revue activable');
  d.querySelector('#ps-rv').checked=false;d.querySelector('#ps-dt').value='12';ev(`saveSettings8(${veh})`);
  ok(await until(()=>/Settings saved/.test(toast())&&ev(`PX[${veh}].every`)===0&&ev(`PX[${veh}].daily_target`)==12),'annotation seule : revue désactivée, objectif enregistré');
  ev(`projTab(${veh},'settings')`);await until(()=>d.querySelector('#ps-rv'));d.querySelector('#ps-rv').checked=true;d.querySelector('#ps-r').disabled=false;d.querySelector('#ps-r').value='6';ev(`saveSettings8(${veh})`);await until(()=>ev(`PX[${veh}].every`)==6);
  const bp=pidx('Building');ev(`projTab(${bp},'overview')`);ok(await until(()=>txt().includes('SPEED (7 DAYS)')&&txt().includes('EXPECTED END')),'projet : vitesse et date de fin prévue');
  ev(`projTab(${bp},'export')`);ok(await until(()=>d.querySelector('#pgc select')&&d.querySelector('#pgc select').textContent.includes('YOLO segmentation')),'export polygones : COCO, YOLO-seg, JSON, CSV');
  ev(`projTab(${bp},'data')`);ok(await until(()=>d.querySelector('#pgc .thumbs polygon')),'vignettes : polygones dessinés');

  // ============ ANNOTATEUR ============
  ok(await login('ann1','demo1234'),'connexion annotateur');
  ok(txt().includes('Today')&&txt().includes('Time worked'),'tableau de bord : objectifs du jour');
  ok(await goto('progress',undefined,'My items per day'),'page My Progress');
  ok(txt().includes('Rhythm')&&txt().includes('Streak')&&txt().includes('My declared days'),'rythme, série, jours déclarés');
  ev('logModal()');ok(await until(()=>d.querySelector('#lw-h')),'fenêtre « Log my work »');
  d.querySelector('#lw-h').value='6.5';d.querySelector('#lw-i').value='260';d.querySelector('#lw-n').value='job 140';ev('saveLog()');
  ok(await until(()=>/Day saved/.test(toast())),'journée déclarée');
  ok(await goto('work',undefined,'Log my work')||txt().includes('Edit today'),'My Work : projets en suivi seul');
  ok(txt().includes('260'),'My Work : déclaration du jour visible');
  // polygones
  const pp=pidx('Building');ok(await goto('annotate',pp,'Outline each object'),'éditeur de polygones');
  await sleep(300);const pv=d.querySelector('#pv');ok(pv&&d.querySelector('#shp'),'zone de dessin');
  const before=ev('BOXES.length');
  pdown(pv,40,40);pup();pdown(pv,160,40);pup();pdown(pv,160,160);pup();pdown(pv,40,160);pup();
  ok(ev('DRAFT.length')==4,'4 points posés');key('Enter');ok(ev('BOXES.length')==before+1&&ev('DRAFT.length')==0,'Entrée ferme le polygone');
  ok(d.querySelectorAll('#shp polygon').length>=1,'polygone affiché');
  pdown(pv,40,40);pup();pdown(pv,90,40);pup();key('Escape');ok(ev('DRAFT.length')==0,'Échap annule le polygone en cours');
  ev('SEL=BOXES.length-1');key('2');ok(ev('BOXES[BOXES.length-1].label')=='shed','touche 2 : change la classe du polygone sélectionné');
  key('ArrowRight');ok(ev('BOXES[BOXES.length-1].points[0][0]')>0.1,'flèches : déplacent le polygone');
  key('Enter');ok(await until(()=>/Annotation submitted/.test(toast())),'polygone soumis');await until(()=>ev('pg')=='annotate'&&ev('arg')==pp&&!d.querySelector('#pgc .sk'));await sleep(700);
  // tags
  const tg=pidx('Product Review');ok(await goto('annotate',tg,'Tick every tag'),'éditeur de tags (multi-labels)');
  key('1');key('3');ok(ev('BOXES.map(b=>b.label).join()')=='Price,Quality'&&txt().includes('2 tag(s)'),'touches 1 et 3 : deux tags');
  key('3');ok(ev('BOXES.length')==1,'touche 3 à nouveau : tag retiré');
  key('Enter');ok(await until(()=>/Annotation submitted/.test(toast())),'tags soumis');
  // pulsation
  ev("LASTIN=Date.now()");const hb=await w.eval(`api('/api/heartbeat/',{project:PID[${tg}],seconds:30})`);ok(hb.seconds>=30,'pulsation de temps actif');
  ok(await goto('progress',undefined,'My items per day')&&ev('PERF.rows[0].days.at(-1).items')>=260&&ev('PERF.rows[0].days.at(-1).hours')>=6.5,'My Progress : data et heures du jour mises à jour');

  // ============ REVIEWER ============
  ok(await login('reviewer1','demo1234'),'connexion reviewer');
  ok(/declared day\(s\) are waiting/.test(txt()),'tableau de bord : jours à contrôler');
  ok(await goto('perf',undefined,'Hours worked per day'),'reviewer : page Performance');
  ok(ev('PERF.rows.every(r=>/Ahmed|Youssef/.test(r.name))'),'reviewer : uniquement ses annotateurs');
  ev("pfSet({tab:'qc'})");ok(await until(()=>txt().includes('job 140')),'reviewer : voit la journée déclarée');
  const wid=ev("WLS.find(x=>x.note=='job 140').id");ev(`qcModal(${wid})`);await until(()=>d.querySelector('#qc-c'));
  d.querySelector('#qc-c').value='20';d.querySelector('#qc-o').value='12';d.querySelector('#qc-m').value='';ev(`saveQc(${wid},'rejected')`);
  ok(await until(()=>/explain why/.test(toast())),'refus sans commentaire impossible');
  d.querySelector('#qc-m').value='Too many missed cars';ev(`saveQc(${wid},'rejected')`);ok(await until(()=>/Day refused/.test(toast())),'jour refusé avec commentaire');
  ev("pfSet({tab:'overview'})");await sleep(800);

  console.log(errors.length?`\n${errors.length} problème(s) :\n`+errors.join('\n'):'\nTous les tests UI v8 passent.');
  process.exit(errors.length?1:0)
})().catch(e=>{console.log('CRASH',e);process.exit(1)});
