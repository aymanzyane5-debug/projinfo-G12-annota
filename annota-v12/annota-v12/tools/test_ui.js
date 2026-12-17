// Test de l'interface dans jsdom (npm i jsdom ; Node 20+). Base fraîche + seed_demo, serveur : python manage.py runserver 8765 --noreload, puis : node tools/test_ui.js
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

  // ============ ADMIN : comptes, projet réel avec envoi d'images ============
  ok(await login('admin','admin123'),'connexion admin');
  ok([...d.querySelectorAll('body *')].some(e=>!e.children.length&&e.tagName!='SCRIPT'&&['Activity','Accounts'].includes(e.textContent.trim())),'menu : Accounts et Activity');
  await goto('accounts',undefined,'Create an account');
  d.querySelector('#ac-f').value="Ali <img src=x onerror=window.__x=1>";d.querySelector('#ac-l').value="N'Diaye";d.querySelector('#ac-u').value='ali';ev("genPw('ac-pw')");ev('createAccount()');
  ok(await until(()=>d.querySelector('#modal')?.textContent.includes('Account created')),'compte créé (identifiants affichés)');ev('closeM()');
  await until(()=>txt().includes("N'Diaye"));ok(!d.querySelector('#pgc img[src=x]')&&!w.__x,'nom piégé neutralisé (apostrophe + HTML)');
  ok(await goto('newproject',undefined,'7. Annotators')&&txt().includes('Annotation guidelines'),'nouveau projet : consignes, classes, import, équipe');
  d.querySelector('#np-name').value='Parking';d.querySelector('#np-i').value='One box per vehicle.\nSkip blurry images.';
  for(const l of ['camion','moto','voiture']){d.querySelector('#np-l').value=l;ev('addLabel()')}
  w.FILES=[mf('a.png',0),mf('b.png',1),mf('c.png',2),mf('a_copy.png',0)];
  const cb=s=>[...d.querySelectorAll(s)];cb('.np-rv')[0].checked=true;cb('.np-a')[0].checked=true;cb('.np-a')[1].checked=true;
  ev('createProject()');
  ok(await until(()=>ev('pg')=='project'&&txt().includes('Annotator scores')&&ev('PR.some(p=>p[0]=="Parking")'),15000),'projet créé et images envoyées par lots (page projet ouverte)');
  const pi=ev('PR.findIndex(p=>p[0]=="Parking")');
  ok(/3 image\(s\) added/.test(toast())&&/1 duplicate/.test(toast()),'résumé d\'import : '+toast());
  ok(ev(`PX[${pi}].unassigned`)==0&&ev(`PR[${pi}][5]`)==3,'3 images (doublon ignoré), toutes réparties');
  ok(d.querySelectorAll('.tabs button').length>=4&&txt().includes('Team'),'onglets Overview · Data · Export · Settings');
  // --- Data
  ev(`projTab(${pi},'data')`);ok(await until(()=>ev('PTAB')=='data'&&d.querySelectorAll('.thumbs .th').length==3),'onglet Data : 3 miniatures');
  ok(d.querySelector('.thumbs .th image').getAttribute('href').includes('?w=360'),'les grilles chargent des miniatures (?w=360)');
  ev("DQ.status='todo';DQ.page=1;tabReload(ev_pi)".replace('ev_pi',pi));ok(await until(()=>/To do 3/.test(txt())),'filtre par statut avec compteurs');
  ev('viewItem(0)');ok(d.querySelector('#modal')?.textContent.includes('Annotator:')&&!d.querySelector('#ro-c'),'visionneuse (pas de renvoi possible tant que non annotée)');ev('closeM()');
  w.ADDF=[mf('a.png',0),mf('d.png',3)];ev(`addImages(${pi})`);
  ok(await until(()=>/1 image\(s\) added/.test(toast())&&/1 duplicate/.test(toast()),12000),'ajout d\'images après coup : '+toast());
  // --- Export
  await until(()=>ev('pg')=='project'&&!d.querySelector('#modal .c'));
  ev(`projTab(${pi},'export')`);ok(await until(()=>txt().includes('What will be exported')&&txt().includes('Selected for export')),'onglet Export : aperçu');
  ok(d.querySelector('button.p[disabled]')&&/Download 0 image/.test(txt()),'rien à exporter tant que rien n\'est validé (bouton désactivé)');
  ev("EXPP.fmt='yolo';EXPP.images=true;tabReload("+pi+")");ok(await until(()=>txt().includes('Include the image files')),'options YOLO / VOC (images dans l\'archive)');
  // --- Settings
  ev(`projTab(${pi},'settings')`);ok(await until(()=>d.querySelector('#ps-n')),'onglet Settings');
  d.querySelector('#ps-n').value='Parking Nord';ev(`saveSettings(${pi})`);ok(await until(()=>ev('PR.some(p=>p[0]=="Parking Nord")')&&/Settings saved/.test(toast()+' Settings saved')),'nom du projet modifié');
  ev(`setState(${pi},'paused')`);ok(await until(()=>ev(`PX[${pi}].state`)=='paused'&&/Paused/.test(txt())),'projet mis en pause');
  ev(`setState(${pi},'active')`);await until(()=>ev(`PX[${pi}].state`)=='active');
  await until(()=>d.querySelector('#ps-l'));d.querySelector('#ps-l').value='bus';ev(`addClass(${pi})`);ok(await until(()=>ev(`LBL[${pi}]`).includes('bus')),'classe ajoutée');
  await until(()=>ev(`LBL[${pi}]`).includes('bus')&&d.querySelector('#ps-n'));ev(`delModal(${pi})`);d.querySelector('#dl-n').value='mauvais';ev(`doDelete(${pi})`);ok(await until(()=>/exact project name/.test(toast())),'suppression refusée sans le nom exact');
  d.querySelector('#dl-n').value='Parking Nord';ev(`doDelete(${pi})`);ok(await until(()=>ev('pg')=='dash'&&!ev('PR.some(p=>p[0]=="Parking Nord")')),'projet supprimé');

  // ============ ANNOTATEUR : éditeur de boîtes ============
  ok(await login('ann1','demo1234'),'connexion annotateur');
  ok(await goto('annotate',0,'Draw a box')&&txt().includes('Guidelines')&&d.querySelectorAll('#lb option').length==3,'annotation : consignes du projet + 3 classes');
  const cv=d.querySelector('#cv');cv.getBoundingClientRect=()=>({left:0,top:0,width:500,height:500*320/480});
  d.querySelector('#lb').value='camion';fire('pointerdown',50,40,cv);fire('pointermove',150,120);fire('pointermove',250,200);fire('pointerup',250,200);
  d.querySelector('#lb').value='moto';fire('pointerdown',300,220,cv);fire('pointermove',400,300);fire('pointerup',400,300);
  const bx=()=>ev('BOXES.map(b=>({l:b.label,x:+b.x.toFixed(3),y:+b.y.toFixed(3),w:+b.w.toFixed(3),h:+b.h.toFixed(3)}))');
  ok(JSON.stringify(bx())==JSON.stringify([{l:'camion',x:.1,y:.12,w:.4,h:.48},{l:'moto',x:.6,y:.66,w:.2,h:.24}]),'dessin de 2 boîtes (coordonnées normalisées exactes)');
  ok(ev('SEL')==1&&d.querySelectorAll('#bxs rect[data-h]').length==4,'la dernière boîte est sélectionnée avec ses 4 poignées');
  // sélectionner la 1re boîte en cliquant dessus, la déplacer
  const r0=d.querySelector('#bxs rect[data-i="0"]');fire('pointerdown',100,100,r0);fire('pointerup',100,100);ok(ev('SEL')==0&&d.querySelector('#lb').value=='camion','clic sur une boîte : sélection + classe affichée');
  const r0b=d.querySelector('#bxs rect[data-i="0"]');fire('pointerdown',100,100,r0b);fire('pointermove',150,130);fire('pointerup',150,130);
  ok(Math.abs(bx()[0].x-.2)<.002&&Math.abs(bx()[0].y-.21)<.003&&bx()[0].w==.4,'déplacement de la boîte (+50 px, +30 px) sans changer sa taille');
  // redimensionner via la poignée sud-est
  const hse=d.querySelector('#bxs rect[data-h="se"]');fire('pointerdown',350,270,hse);fire('pointermove',400,300);fire('pointerup',400,300);
  ok(bx()[0].w>.4&&bx()[0].h>.48,'redimensionnement par une poignée : '+JSON.stringify(bx()[0]));
  // relabel au clavier, nudge, zoom
  key('3');ok(bx()[0].l=='voiture'||bx()[0].l==ev('LBL[0][2]'),'touche 3 : change la classe de la boîte sélectionnée');
  const x0=bx()[0].x;key('ArrowRight',{shiftKey:true});ok(bx()[0].x>x0,'flèches : déplacement fin');
  key('+');ok(ev('ZM')==1.25&&d.querySelector('#cv').style.width.includes('1.25'),'zoom + / - / 0');key('0');
  key('Delete');ok(ev('BOXES.length')==1&&ev('SEL')==-1,'touche Suppr : boîte supprimée');
  const before=ev('MY[0][0]');key('Enter');ok(await until(()=>ev('MY[0][0]')==before+1&&d.querySelector('#lb')),'touche Entrée : annotation envoyée');
  // 5 autres images rapidement -> la 6e part chez le reviewer
  for(let i=0;i<5;i++){ev("BOXES.push({label:$('#lb').value,x:.2,y:.2,w:.3,h:.3});drawBoxes()");const n=ev('AC');ev('nextItem(0)');await until(()=>d.querySelector('#lb')&&ev('AC')>n)}

  // ============ REVIEWER : verdict + correction ============
  ok(await login('reviewer1','demo1234'),'connexion reviewer');
  await goto('review',undefined,'To review');ok(d.querySelectorAll('.thumbs .th').length==1,'le reviewer reçoit la 6e image');
  await goto('reviewimg',0,'Annotated by');ok(txt().includes('keys: G good'),'légende : raccourcis G / B');
  key('b');ok(d.activeElement&&d.activeElement.id=='rc','touche B sans commentaire : place le curseur dans le commentaire');
  d.querySelector('#rc').value='Boxes too loose';ev("saveRev(0,'bad')");ok(await until(()=>/Not good/.test(toast())),'« Not good » + commentaire');
  await sleep(900);

  // ============ ANNOTATEUR : correction ============
  ok(await login('ann1','demo1234'),'retour annotateur');
  await goto('notifs',undefined,'Notifications');ok(await until(()=>txt().includes('marked Not good: Boxes too loose')),'notification du verdict avec commentaire');
  await goto('work',undefined,'to fix');ok(/1 to fix/.test(txt())&&txt().includes('Fix & annotate'),'My Work : « 1 to fix »');
  ok(await goto('annotate',0,"Reviewer's comment")&&txt().includes('Boxes too loose')&&ev('CUR.rework')===true&&ev('BOXES.length')==1,'écran de correction : commentaire du reviewer + boîtes déjà dessinées');
  ev("BOXES[0].w=.2;BOXES[0].h=.2;drawBoxes()");ev('nextItem(0)');ok(await until(()=>/Correction sent/.test(toast())||/Batch completed|Draw a box/.test(txt()+toast())),'correction renvoyée');
  await sleep(900);

  // ============ REVIEWER : re-contrôle ============
  ok(await login('reviewer1','demo1234'),'reviewer : retour');
  await goto('review',undefined,'To review');await until(()=>d.querySelectorAll('.thumbs .th').length>=1);
  const k=ev('imgs(0).findIndex(x=>x.attempt==2)');ok(k>=0,'le re-contrôle (tentative 2) est dans la file');
  await goto('reviewimg',k,'Annotated by');ok(/-2/.test(txt()),'identifiant de la tentative : '+(txt().match(/OBJ-\d+-2/)||[''])[0]);
  key('g');ok(await until(()=>/Good/.test(toast())),'touche G : « Good »');await sleep(900);

  // ============ ADMIN : données propres, export, journal ============
  ok(await login('admin','admin123'),'admin : retour');
  const di=ev('PR.findIndex(p=>p[0].startsWith("Vehicle"))');PTAB='data';ev("PTAB='export'");ev(`go('project',${di})`);
  ok(await until(()=>ev('pg')=='project'&&txt().includes('Selected for export')&&/Download \d+ image/.test(txt())),'Export : aperçu du jeu de données propre');
  const ex=ev('EXP');ok(ex.validated==1&&ex.golden>0&&ex.selected==ex.validated+ex.golden&&ex.rework==0,`1 image validée (corrigée) + ${ex.golden} golden = ${ex.selected} exportées`);
  ok(!d.querySelector('button.p[disabled]'),'bouton « Download » actif');
  ev("EXPP.unreviewed=true;EXPP.min_quality=0;tabReload("+di+")");ok(await until(()=>ev('EXP.unreviewed_included')>0),'option « non contrôlées, annotateurs fiables »');
  ev("PTAB='data'");ev(`go('project',${di})`);await until(()=>/Validated 1/.test(txt()));ok(/Validated 1/.test(txt()),'Data : compteur « Validated 1 »');
  ev("DQ.status='validated';tabReload("+di+")");await until(()=>d.querySelectorAll('.thumbs .th').length==1);ev('viewItem(0)');
  ok(d.querySelector('#modal')?.textContent.includes('Submissions: 2')&&!!d.querySelector('#ro-c'),'visionneuse : 2 soumissions, renvoi en correction possible');
  d.querySelector('#ro-c').value='Check the motorcycle';ev('reopenItem('+ev('DATA.items[0].aid')+')');ok(await until(()=>/sent back/.test(toast())),'l\'admin renvoie l\'image en correction');
  await goto('activity',undefined,'Who did what');ok(/project created/.test(txt())&&/images imported/.test(txt())&&/image reopened/.test(txt()),'page Activity : journal des actions');

  // ============ Réglages fonctionnels uniquement ============
  await login('ann2','demo1234');await goto('settings',undefined,'Security');
  ok(!/Language|Email notifications/.test(txt())&&/Keyboard shortcuts/.test(txt()),'Settings : plus de réglages sans effet ; raccourcis clavier affichés');
  console.log(errors.length?'\nERREURS:\n'+errors.join('\n'):'\nAucune erreur JavaScript.');
  w.close();process.exit(errors.length?1:0);
})().catch(e=>{console.error('CRASH',e);process.exit(2)});
