/* ===== Couche de connexion au back-end Django =====
   Remplace les données fictives de la maquette par les vraies données (/api/state/), branche chaque bouton
   sur l'API et ajoute les écrans « Accounts » et « Team ». Le HTML/CSS de la maquette n'est pas modifié. */
var TODAYS=0,PQC=0,ME={name:'',first:'',full:'',email:'',phone:'',role:'admin'},NOTIFS=[],TODAY=0,REVTODAY=0,RV={},PID=[],LBL=[],AID={},ACC=[],REVS=[],TEAM={},
    NPL=[],FILES=null,GFILE=null,CUR=null,BOXES=[],SKIP=[],T0=0,accQ='',PX=[],EVENTS=[],PTAB='overview',DATA={items:[],counts:{},page:1,pages:1,total:0},
    DQ={status:'',q:'',page:1},QC=0,FXC=0,FX={},SKO={},NAVPOS='',NPK='detect',FXI=null,NPT='image',EXP={},EXPP={fmt:'coco',images:false,golden:true,unreviewed:false,min_quality:80},ADDF=null,ADDG=null,SEL=-1,ZM=1,DR=null,CLOSED='';
const esc=s=>String(s==null?'':s).replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const raw=s=>{const t=document.createElement('textarea');t.innerHTML=s;return t.value};
const E=o=>{const r={};Object.entries(o||{}).forEach(([k,v])=>r[esc(k)]=v);return r};
const pcz=(v,n)=>n?v+'%':'–';
const cnt=(a,b)=>`<span class="lg">${a}/${b}</span>`;
const csrf=()=>(document.cookie.match(/csrftoken=([^;]+)/)||[])[1]||'';
async function api(url,body){
  const o={method:body===undefined?'GET':'POST',credentials:'same-origin',headers:{'X-CSRFToken':csrf()}};
  if(body instanceof FormData)o.body=body;else if(body!==undefined){o.headers['Content-Type']='application/json';o.body=JSON.stringify(body)}
  const r=await fetch(url,o);let d={};try{d=await r.json()}catch(e){}
  if(!r.ok){const e=new Error(d.error||'Something went wrong ('+r.status+').');e.status=r.status;throw e}
  return d}
const clearObj=o=>Object.keys(o).forEach(k=>delete o[k]);
async function refresh(){
  const d=await api('/api/state/');
  ME=d.me;['name','first','full','email','phone'].forEach(k=>ME[k]=esc(ME[k]));role=ME.role;
  PR.length=0;PID.length=0;LBL.length=0;PX=[];
  d.projects.forEach(p=>{PID.push(p.id);LBL.push(p.labels);PX.push({state:p.state,type:p.data_type||'image',task:p.task||'detect',instructions:p.instructions||'',every:p.review_every,unassigned:p.unassigned||0,mode:p.mode||'annotate',target_items:p.target_items||0,daily_target:p.daily_target||0,daily_hours:p.daily_hours||0});PR.push([esc(p.name),esc(p.client),p.status,p.start,p.end,p.target,p.done,p.qg,p.qr,p.annotators.map(esc),'OBJ'])});
  ANN.length=0;d.annotators.forEach(a=>{ANN.push(esc(a.name));AID[esc(a.name)]=a.id});
  [AP,TM,PTS,DEC,MY,RS].forEach(clearObj);
  Object.entries(d.ap).forEach(([i,o])=>AP[i]=E(o));Object.entries(d.tm).forEach(([i,o])=>TM[i]=E(o));
  Object.assign(PTS,E(d.pts));Object.assign(DEC,E(d.dec));Object.assign(MY,d.my);
  RV=d.reviews;Object.values(RV).forEach(L=>L.forEach(x=>{x.by=esc(x.by);x.seed=x;if(x.verdict)RS[x.id]={v:x.verdict,c:esc(x.comment||'')}}));
  ACC=(d.accounts||[]).map(a=>({...a,name:esc(a.name)}));REVS=(d.reviewers||[]).map(r=>({...r,name:esc(r.name)}));
  TEAM={};Object.entries(d.team||{}).forEach(([i,t])=>TEAM[i]={reviewers:t.reviewers.map(r=>({...r,name:esc(r.name)})),members:t.members.map(m=>({...m,name:esc(m.name),reviewer:esc(m.reviewer)}))});
  SKO=d.skipped_open||{};FX={};Object.entries(d.fixes||{}).forEach(([i,L])=>FX[i]=L.map(x=>({...x,by:esc(x.by)})));QC=d.queue_count||0;FXC=d.fix_count||0;
  NOTIFS=d.notifs.map(n=>[esc(n[0]),n[1],n[2]]);TODAY=d.today;REVTODAY=d.reviewed_today;TODAYS=d.today_seconds||0;PQC=d.pending_qc||0}

/* ----- navigation : on recharge l'état avant chaque page ----- */
IC.accounts=sv('<circle cx="9" cy="8" r="3.5"/><path d="M2.5 20c.6-3.6 3.2-5.5 6.5-5.5s5.9 1.9 6.5 5.5"/><path d="M18 8v6M15 11h6"/>');
NAV.admin.splice(3,0,['accounts','🔑','Accounts']);NAV.admin.splice(6,0,['activity','🕑','Activity']);
IC.activity=sv('<circle cx="12" cy="12" r="8.5"/><path d="M12 7v5l3.5 2"/>');
const _go=go;
go=async function(p,a){
  try{
    if(pg=='annotate'&&p!='annotate')sessPause();
    if(p=='newproject'){NPL=[];FILES=null;GFILE=null;NPT='image';NPK='detect';NPW='review'}
    if(p=='accounts')accQ='';
    if(p=='annotate'){SKIP=[];AMODE='annotate';BG='';sessEnter(a);await loadNext(a)}
    else if(p!='login'){await refresh();if(p=='project')await loadTab(a||0);if(p=='activity')EVENTS=(await api('/api/activity/')).events;if(p=='queue')await loadQueue()}
  }catch(e){if(e.status==401)return _go('login');toast(e.message)}
  _go(p,a)};
async function loadTab(i){
  if(PTAB=='data')DATA=await api(`/api/projects/${PID[i]}/data/?`+new URLSearchParams({status:DQ.status,q:DQ.q,page:DQ.page,size:24}));
  if(PTAB=='export'){normFmt(i);EXP=await api(`/api/projects/${PID[i]}/export/preview/?`+exQuery())}}
async function tabReload(i){try{await loadTab(i);render()}catch(e){toast(e.message)}}
function projTab(i,t){PTAB=t;DQ={status:'',q:'',page:1};go('project',i)}

/* ----- connexion / compte personnel ----- */
async function doLogin(){try{await api('/api/login/',{username:$('#lg-u').value.trim(),password:$('#lg-p').value});go('dash')}catch(e){toast(e.message)}}
function login(){doLogin()}
async function doLogout(){try{await api('/api/logout/',{})}catch(e){}go('login');toast('You have been signed out.')}
async function saveProfile(){try{await api('/api/profile/',{email:$('#pf-e').value,phone:$('#pf-p').value});toast('Profile updated');go('profile')}catch(e){toast(e.message)}}
function pwModal(){modal(`<h2>Change password</h2><label>Current password</label><input id="pw0" type="password"><label>New password (8+ characters)</label><input id="pw1" type="password"><div class="row sp" style="margin-top:14px"><button class="btn" onclick="closeM()">Cancel</button><button class="btn p" onclick="savePw()">Save password</button></div>`)}
async function savePw(){try{await api('/api/password/',{old:$('#pw0').value,new:$('#pw1').value});closeM();toast('Password updated')}catch(e){toast(e.message)}}
function allOut(){modal(`<h2>Log out everywhere?</h2><p class="sub">All active sessions will be closed.</p><div class="row sp"><button class="btn" onclick="closeM()">Cancel</button><button class="btn er" onclick="closeM();api('/api/logout-all/',{}).finally(doLogout)">Confirm</button></div>`)}
async function markRead(){try{await api('/api/notifications/read/',{});toast('All marked as read');go('notifs')}catch(e){toast(e.message)}}

/* ----- admin : comptes annotateurs / reviewers ----- */
const roleB=r=>r=='reviewer'?'<span class="b wa">Reviewer</span>':'<span class="b in">Annotator</span>';
function accBody(){const q=accQ.trim().toLowerCase(),L=ACC.filter(a=>(a.name+' '+a.username+' '+a.email).toLowerCase().includes(q));
  if(!L.length)return '<div class="c"><div class="em">No account found.</div></div>';
  return `<div class="c">${table(['Name','Username','Role','Projects','Status',''],L.map(a=>[`<b>${a.name}</b><div class="lg">${esc(a.email)}</div>`,esc(a.username),roleB(a.role),a.projects,a.active?'<span class="b ok">Active</span>':'<span class="b er">Disabled</span>',`<button class="btn" onclick="editAcc(${a.id})">Edit</button> <button class="btn" onclick="pwAcc(${a.id})">Reset password</button> <button class="btn ${a.active?'er':'ok'}" onclick="toggleAcc(${a.id})">${a.active?'Disable':'Enable'}</button>`]))}</div>`}
function filterAcc(v){accQ=v;$('#accb').innerHTML=accBody()}
V.accounts=()=>{const n=r=>ACC.filter(a=>a.role==r).length;
return `<h1>Accounts</h1><p class="sub">Create and manage annotator and reviewer accounts.</p>
<div class="g g3">${kpi('ANNOTATORS',n('annotator'))}${kpi('REVIEWERS',n('reviewer'))}${kpi('DISABLED',ACC.filter(a=>!a.active).length)}</div>
<div class="g g21"><div><div class="row"><input id="acs" type="search" placeholder="Search account…" value="${esc(accQ)}" oninput="filterAcc(this.value)" style="min-width:260px"></div><div id="accb">${accBody()}</div></div>
<div class="c f"><h2>Create an account</h2><label>First name</label><input id="ac-f"><label>Last name</label><input id="ac-l"><label>Username</label><input id="ac-u" autocomplete="off"><label>Email</label><input id="ac-e" type="email"><label>Phone</label><input id="ac-p"><label>Role</label><select id="ac-r"><option value="annotator">Annotator</option><option value="reviewer">Reviewer</option></select><label>Password</label><div style="display:flex;gap:8px"><input id="ac-pw" autocomplete="off"><button class="btn" onclick="genPw('ac-pw')">Generate</button></div><button class="btn p" style="width:100%;margin-top:14px" onclick="createAccount()">Create account</button></div></div>`};
function genPw(id){const c='abcdefghjkmnpqrstuvwxyzABCDEFGHJKLMNPQRSTUVWXYZ23456789',a=new Uint32Array(10);crypto.getRandomValues(a);$('#'+id).value=[...a].map(n=>c[n%c.length]).join('')}
async function createAccount(){const g=i=>$('#'+i).value.trim(),d={first_name:g('ac-f'),last_name:g('ac-l'),username:g('ac-u'),email:g('ac-e'),phone:g('ac-p'),role:$('#ac-r').value,password:$('#ac-pw').value};
  if(!d.first_name||!d.username||!d.password)return toast('First name, username and password are required');
  try{await api('/api/accounts/',d);await go('accounts');
    modal(`<h2>Account created</h2><p class="sub">Give these credentials to ${esc(d.first_name)}. The password cannot be shown again.</p><div class="c f" style="margin:0 0 14px"><label style="margin-top:0">Username</label><input readonly value="${esc(d.username)}"><label>Password</label><input readonly value="${esc(d.password)}"></div><div class="row sp"><span></span><button class="btn p" onclick="closeM()">Done</button></div>`)}catch(e){toast(e.message)}}
function editAcc(id){const a=ACC.find(x=>x.id==id);modal(`<h2>Edit account</h2><label>First name</label><input id="ed-f" value="${esc(a.first_name)}"><label>Last name</label><input id="ed-l" value="${esc(a.last_name)}"><label>Email</label><input id="ed-e" value="${esc(a.email)}"><label>Phone</label><input id="ed-p" value="${esc(a.phone)}"><div class="row sp" style="margin-top:14px"><button class="btn" onclick="closeM()">Cancel</button><button class="btn p" onclick="saveAcc(${id})">Save changes</button></div>`)}
async function saveAcc(id){try{await api(`/api/accounts/${id}/`,{first_name:$('#ed-f').value,last_name:$('#ed-l').value,email:$('#ed-e').value,phone:$('#ed-p').value});closeM();toast('Account updated');go('accounts')}catch(e){toast(e.message)}}
function pwAcc(id){const a=ACC.find(x=>x.id==id);modal(`<h2>Reset password</h2><p class="sub">New password for ${a.name}.</p><div style="display:flex;gap:8px"><input id="pa-pw" autocomplete="off"><button class="btn" onclick="genPw('pa-pw')">Generate</button></div><div class="row sp" style="margin-top:14px"><button class="btn" onclick="closeM()">Cancel</button><button class="btn p" onclick="savePwAcc(${id})">Save password</button></div>`)}
async function savePwAcc(id){const v=$('#pa-pw').value;try{await api(`/api/accounts/${id}/`,{password:v});modal(`<h2>Password reset</h2><p class="sub">Give this new password to the user. It cannot be shown again.</p><input readonly value="${esc(v)}"><div class="row sp" style="margin-top:14px"><span></span><button class="btn p" onclick="closeM()">Done</button></div>`)}catch(e){toast(e.message)}}
async function toggleAcc(id){const a=ACC.find(x=>x.id==id);if(!confirm((a.active?'Disable ':'Enable ')+raw(a.name)+'?'))return;
  try{await api(`/api/accounts/${id}/`,{active:!a.active});toast(a.active?'Account disabled.':'Account enabled.');go('accounts')}catch(e){toast(e.message)}}

/* ----- import par lots avec progression ----- */
function busy(title,msg,p){modal(`<h2>${title}</h2><div class="bar" style="margin:14px 0"><i id="pgb" style="width:${p}%"></i></div><p class="lg" id="pgt">${msg}</p>`)}
function busyUpd(msg,p){const b=$('#pgb'),t=$('#pgt');if(b)b.style.width=p+'%';if(t)t.textContent=msg}
async function uploadAll(pid,files,gfile){const L=[...files],B=25,tot={added:0,duplicates:0,skipped:0,golden:0};
  for(let i=0;i<L.length;i+=B){busyUpd(`Uploading ${Math.min(i+B,L.length)} / ${L.length} file(s)…`,Math.round(i/L.length*90));
    const f=new FormData();L.slice(i,i+B).forEach(x=>f.append('images',x));if(gfile)f.append('golden',gfile);
    const d=await api(`/api/projects/${pid}/images/`,f);Object.keys(tot).forEach(k=>tot[k]+=d.stats[k]||0)}
  busyUpd('Sharing the items between the annotators…',95);await api(`/api/projects/${pid}/distribute/`,{});return tot}
const upSummary=t=>`${t.added} item(s) added (${t.golden} golden)`+(t.duplicates?` · ${t.duplicates} duplicate(s) ignored`:'')+(t.skipped?` · ${t.skipped} invalid file(s) or text(s) ignored`:'');

/* ----- admin : nouveau projet (classes, consignes, images, golden, reviewers, annotateurs) ----- */
const chips=()=>NPL.map((l,i)=>`<span class="b in" style="margin:2px">${l} <a onclick="rmLabel(${i})" style="cursor:pointer">×</a></span>`).join('')||'<span class="lg">No class yet.</span>';
function addLabel(){const i=$('#np-l'),v=i.value.trim().replace(/[<>&"']/g,'');if(!v)return;if(NPL.some(x=>x.toLowerCase()==v.toLowerCase()))return toast('This class already exists');NPL.push(v);i.value='';$('#np-lb').innerHTML=chips()}
function rmLabel(i){NPL.splice(i,1);$('#np-lb').innerHTML=chips()}
/* ----- types de data : images · texte · audio ----- */
const DT={
 image:{name:'Images',icon:'🖼',noun:'image',accept:'image/*,.zip',pname:'e.g. Vehicle Detection',
  about:'Annotators draw boxes around objects in each image.',
  labelsTitle:'Objects to annotate',labelsHelp:'Classes the annotators can draw boxes for (e.g. truck, motorcycle, car).',
  importHelp:'Images or .zip archives (JPEG, PNG, WebP, BMP). You can also import later from the project\'s Data tab.',drop:'Click to import images',
  goldHelp:'Expert reference annotations, used to compute the automatic quality score. CSV: filename, class, x, y, width, height (one row per object, values between 0 and 1 or in pixels) or JSON.',
  gph:'e.g. One box per vehicle. Include partially visible vehicles if more than half is visible.'},
 text:{name:'Text',icon:'📝',noun:'text',accept:'.txt,.csv,.tsv,.json,.jsonl',pname:'e.g. Offensive Words Detection',
  about:'Annotators read each text, highlight the words that match a category (e.g. offensive words) and tag them. A text with nothing to flag is submitted without highlight.',
  labelsTitle:'Categories of words to flag',labelsHelp:'What the annotators must find in each text (e.g. Offensive, Insult, Threat). They highlight the matching words and choose the category.',
  importHelp:'.txt (one text per line), .csv (a “text” column, optional “id”), .json or .jsonl. You can also paste texts below, or import later from the project\'s Data tab.',drop:'Click to import text files',
  goldHelp:'Expert reference: the words that must be flagged in some texts. CSV: id, class, word (every occurrence is flagged) or id, class, start, end. A line with only an id means “nothing to flag”. JSON: {"id": [{"label": "Offensive", "word": "idiot"}]}. The id is the one of your text file (or file#line for .txt).',
  gph:'e.g. Highlight every insult or offensive word, only the word and not the whole sentence. If the text has none, submit without highlight.'},
 audio:{name:'Audio',icon:'🎧',noun:'audio',accept:'.mp3,.wav,.ogg,.m4a,.flac,.zip',pname:'e.g. Call Transcription',soon:false,
  about:'Annotators listen to recordings and classify, tag or transcribe them.',
  labelsTitle:'Classes',labelsHelp:'Classes used to annotate recordings (optional for transcription).',importHelp:'Audio files or a .zip archive (.mp3, .wav, .ogg, .m4a or .flac). Files are checked server-side and remain private.',drop:'Click to import audio files',goldHelp:'Reference data: JSON or CSV using the audio filename or its name without extension. Classification: id,label. Tags: id,label. Transcription: id,text.',gph:'e.g. Transcribe the dialogue or classify the call.'}};
const CL={image:{labelsTitle:'Labels for the images',labelsHelp:'The label choices for each image (e.g. Safe, Unsafe). The annotator picks exactly one label per image.',
  goldHelp:'Expert reference labels. CSV: filename, label (one row per image) or JSON {"image.jpg": "label"}.',gph:'e.g. Choose Unsafe if the image shows violence or nudity, otherwise Safe.'},
 text:{labelsTitle:'Labels for the texts',labelsHelp:'The label choices for each text (e.g. Offensive, Not offensive, or Positive, Neutral, Negative). The annotator picks exactly one label per text.',
  goldHelp:'Expert reference labels. CSV: id, label (one row per text) or JSON {"id": "label"}. The id is the one of your text file (or file#line for .txt).',gph:'e.g. Offensive = contains an insult, a threat or hate. Otherwise Not offensive.'}};
/* ----- v8 : déroulement du projet (annotation + revue · annotation seule · suivi seul) et 6 types d'annotation ----- */
var NPW='review';
const WF={review:['✎☑','Annotate + review','Annotators work in Annota; every N items one is checked by their reviewer. Golden + review quality.'],
 annotate:['✎','Annotate only','Annotators work in Annota without reviewer sampling. Quality comes from the golden standard. Reviewers still supervise skipped items.'],
 track:['📈','Tracking only','The work is done in another tool (CVAT, Label Studio…). Annotators declare their hours and items each day; reviewers check the quality. Annota tracks progress.']};
const TASKS={image:['detect','polygon','keypoint','classify','multilabel','transcribe'],text:['detect','classify','multilabel','transcribe'],audio:['classify','multilabel','transcribe']};
const TK={detect:'▭ Boxes',polygon:'⬠ Polygons',keypoint:'• Points',classify:'◉ Classify',multilabel:'☑ Tags',transcribe:'✎ Transcribe'};
const TKT={detect:'▭ Spot words',classify:'◉ Classify',multilabel:'☑ Tags',transcribe:'✎ Rewrite / translate'};
const TI={
 polygon:{labelsTitle:'Classes of regions',labelsHelp:'Classes the annotators outline with polygons (e.g. building, road, tumor).',
  goldHelp:'Reference polygons. JSON {"img.jpg": [{"label": "road", "points": [[x, y], …]}]} or CSV: filename, class, x1 y1 x2 y2 … (one row per polygon; values 0–1 or pixels). A polygon matches when IoU ≥ 0.5.',
  gph:'e.g. Outline each building precisely, following its roof edges. One polygon per building.',note:'Annotators click around each object to outline it with a polygon (segmentation).'},
 keypoint:{labelsTitle:'Points to place',labelsHelp:'The points the annotators place on each image (e.g. left eye, right eye, nose, or crack, defect).',
  goldHelp:'Reference points. CSV: filename, label, x, y (one row per point; 0–1 or pixels) or JSON {"img.jpg": [{"label", "x", "y"}]}. A point matches within 3% of the image size.',
  gph:'e.g. Place one point on the center of each eye and on the tip of the nose.',note:'Annotators click to place labelled points (landmarks, defects, counting).'},
 multilabel:{labelsTitle:'Tags',labelsHelp:'All the tags that can apply. The annotator ticks every tag that fits — none, one or several.',
  goldHelp:'Reference tags. CSV: id, tag (one row per tag; a row with only the id = no tag) or JSON {"id": ["tag1", "tag2"]}. Correct = exactly the same set of tags.',
  gph:'e.g. Tick every topic mentioned: Price, Delivery, Quality, Support.',note:'Annotators tick every tag that applies to the item (multi-label).'},
 transcribe:{labelsTitle:'Categories (optional)',labelsHelp:'Optional: a category the annotator may also choose. Leave empty for pure transcription.',
  goldHelp:'Reference texts. CSV: id, text or JSON {"id": "text"}. Correct = at least 90% similar (case and spaces ignored).',
  gph:'e.g. Type exactly the text visible on the sign, keeping the original spelling.',note:'Annotators type a free text: transcription (OCR), caption, translation or correction.'}};
const tk=()=>{const T=DT[NPT];if(T.soon)return T;if(TI[NPK])return {...T,...TI[NPK]};return NPK=='classify'?{...T,...CL[NPT]}:T};
const taskTabs=()=>NPW=='track'?'':(TASKS[NPT]||[]).map(k=>`<button class="${NPK==k?'on':''}" onclick="npTask('${k}')">${(NPT=='text'?TKT:TK)[k]}</button>`).join('');
const taskNote=()=>NPW=='track'?'':NPT=='audio'&&NPK=='transcribe'?'Transcribe and correct recordings with timed segments and optional speaker attribution.':TI[NPK]?TI[NPK].note:NPK=='classify'?'Annotators choose one label for the whole '+(NPT=='text'?'text':'recording')+'.':'Annotators select every tag that applies.';
const npSet=(id,h)=>{const e=$(id);if(e)e.innerHTML=h};
function npTask(k){NPK=k;npSet('#np-tasks',taskTabs());npSet('#np-tkn',taskNote());npSet('#np-c3',npLabels());npSet('#np-c5',npGold());const i=$('#np-i');if(i)i.placeholder=tk().gph}
const wfCards=()=>Object.keys(WF).map(k=>`<button class="btn ${NPW==k?'p':''}" style="flex:1;min-width:170px;display:block;text-align:left;white-space:normal;padding:12px" onclick="npWf('${k}')"><b>${WF[k][0]} ${WF[k][1]}</b><br><span style="font-size:12px;opacity:.8;font-weight:500">${WF[k][2]}</span></button>`).join('');
const npLabels=()=>{const T=tk();if(NPW=='track')return `<h2>3. Classes (optional)</h2><p class="lg" style="margin-top:0">For information only: the classes used in the external tool.</p><div style="display:flex;gap:8px"><input id="np-l" placeholder="Add a class and press Enter" onkeydown="if(event.key=='Enter'){addLabel();event.preventDefault()}"><button class="btn" onclick="addLabel()">Add</button></div><div id="np-lb" style="margin-top:10px">${chips()}</div>`;
  return `<h2>3. ${T.labelsTitle}</h2><p class="lg" style="margin-top:0">${T.labelsHelp}</p><div style="display:flex;gap:8px"><input id="np-l" placeholder="Add a ${NPT=='text'?'category':'class'} and press Enter" onkeydown="if(event.key=='Enter'){addLabel();event.preventDefault()}"><button class="btn" onclick="addLabel()">Add</button></div><div id="np-lb" style="margin-top:10px">${chips()}</div>`};
const npImport=()=>{const T=DT[NPT];if(NPW=='track')return `<h2>4. Target volume</h2><p class="lg" style="margin-top:0">How many items must be annotated in the external tool. Progress, speed and the expected end date are computed from the days declared by the annotators.</p><label>Items to annotate</label><input id="np-tv" type="number" min="1" placeholder="e.g. 20000">`;
  if(T.soon)return `<h2>4. Import project data</h2><p class="lg" style="margin-top:0">${T.about}</p>`;
  return `<h2>4. Import project data</h2><p class="lg" style="margin-top:0">${T.importHelp}</p><label class="drop"><input type="file" multiple accept="${T.accept}" onchange="FILES=this.files;$('#fc').textContent=FILES.length+' file(s) selected'">${UP}${T.drop}<br><b id="fc" style="color:var(--tx)">No file selected</b></label>${NPT=='text'?`<label>Or paste texts here (one text per line)</label><textarea id="np-paste" rows="4" placeholder="You are an idiot if you believe this seller.&#10;Thanks for the quick refund."></textarea>`:''}`};
const npGold=()=>{const T=tk();if(NPW=='track')return '';
  return `<h2>5. Golden Standard</h2><p class="lg" style="margin-top:0">${T.goldHelp}</p><label class="drop"><input type="file" accept=".csv,.json" onchange="GFILE=this.files[0];$('#gc').textContent=GFILE?GFILE.name:'No file selected'">${UP}Click to import the Golden Standard data<br><b id="gc" style="color:var(--tx)">No file selected</b></label>`};
const npTargets=()=>`<h2>Daily targets</h2><p class="lg" style="margin-top:0">Optional. Used on the Performance page to compare each annotator's day with the goal (0 = no target).</p><div class="g g2" style="margin:0"><div><label>Items per day, per annotator</label><input id="np-dt" type="number" min="0" placeholder="e.g. 300"></div><div><label>Hours per day</label><input id="np-dh" type="number" min="0" max="24" step="0.5" placeholder="e.g. 6"></div></div>`;
function npRefresh(){npSet('#np-types',typeTabs());npSet('#np-tn',NPW=='track'?'Type of data annotated in the external tool.':DT[NPT].about);npSet('#np-tasks',taskTabs());npSet('#np-tkn',taskNote());npSet('#np-c3',npLabels());npSet('#np-c4',npImport());npSet('#np-c5',npGold());npSet('#np-wf',wfCards());
  const g=$('#np-c5');if(g)g.style.display=NPW=='track'?'none':'';const r=$('#np-rw');if(r)r.style.display=NPW=='review'?'':'none';const h=$('#np-tkh');if(h)h.style.display=NPW=='track'?'none':'';
  const i=$('#np-i'),n=$('#np-name');if(i)i.placeholder=tk().gph;if(n)n.placeholder=DT[NPT].pname}
function npWf(k){NPW=k;if(k=='track'&&NPT=='audio')NPT='image';npRefresh()}
function npType(t){NPT=t;FILES=null;GFILE=null;if(t=='audio')NPK='transcribe';if(!(TASKS[t]||['detect']).includes(NPK))NPK=(t=='audio'?'transcribe':'detect');
  if(t=='text'&&!NPL.length)NPL=['Offensive'];else if(t!='text'&&NPL.length==1&&NPL[0]=='Offensive')NPL=[];npRefresh()}
V.newproject=()=>{const act=ACC.filter(a=>a.role=='annotator'&&a.active),ro=`<option value="">Auto</option>`+REVS.map(r=>`<option value="${r.id}">${r.name}</option>`).join('');
return `<h1>New Project</h1><p class="sub">Choose how the team works, the type of data, define the project and assign its team.</p>
<div class="c f" style="margin-bottom:16px"><h2>Workflow</h2><div class="row" id="np-wf" style="margin:0;align-items:stretch">${wfCards()}</div></div>
<div class="g g21"><div>
<div class="c f"><h2>1. Type of data</h2><div class="tabs" id="np-types">${typeTabs()}</div><p class="lg" id="np-tn" style="margin:0">${DT[NPT].about}</p><div id="np-tkh"><h2 style="margin-top:16px">Type of annotation</h2><div class="tabs" id="np-tasks">${taskTabs()}</div><p class="lg" id="np-tkn" style="margin:0">${taskNote()}</p></div></div>
<div class="c f"><h2>2. Project information</h2><label>Project name</label><input id="np-name" placeholder="${DT[NPT].pname}"><div class="g g2" style="margin:0"><div><label>Client</label><input id="np-c" placeholder="e.g. CityMobility"></div><div id="np-rw"><label>Send to reviewer every (items)</label><input id="np-n" type="number" min="1" value="6"></div></div><div class="g g2" style="margin:0"><div><label>Start date</label><input id="np-s" type="date" value="${new Date().toISOString().slice(0,10)}"></div><div><label>End date (deadline)</label><input id="np-e" type="date"></div></div><label>Annotation guidelines (shown to the annotators)</label><textarea id="np-i" rows="4" placeholder="${tk().gph}"></textarea></div>
<div class="c f">${npTargets()}</div>
<div class="c f" id="np-c3">${npLabels()}</div>
<div class="c f" id="np-c4">${npImport()}</div>
<div class="c f" id="np-c5">${npGold()}</div>
</div><div>
<div class="c f"><h2>6. Reviewers</h2><p class="lg" style="margin-top:0">Reviewers check the work of their annotators (samples, skipped items, declared days).</p>${REVS.map(r=>`<label class="ck"><input type="checkbox" class="np-rv" data-id="${r.id}">${r.name}</label>`).join('')||`<p class="lg">No reviewer account yet. <a onclick="go('accounts')">Create accounts</a></p>`}</div>
<div class="c f"><h2>7. Annotators</h2><p class="lg" style="margin-top:0">Select the annotators and the reviewer who checks each one (Auto = balanced).</p>${act.map(a=>`<div class="row" style="justify-content:space-between;flex-wrap:nowrap;gap:8px;margin-bottom:6px"><label class="ck" style="margin:0"><input type="checkbox" class="np-a" data-id="${a.id}">${a.name}</label><select class="np-r" data-a="${a.id}" style="width:auto;max-width:50%" aria-label="Reviewer of ${a.name}">${ro}</select></div>`).join('')||`<p class="lg">No annotator account yet. <a onclick="go('accounts')">Create accounts</a></p>`}</div>
<div class="row" style="justify-content:flex-end"><button class="btn" onclick="go('dash')">Cancel</button><button class="btn p" onclick="createProject()">Create project</button></div></div></div>`};
const dtOf=i=>(PX[i]&&PX[i].type)||'image';
const typeB=i=>{const t=DT[dtOf(i)]||DT.image,x=PX[i]||{};return `<span class="b in" style="font-size:11px;vertical-align:middle">${t.icon} ${t.name}${x.mode=='track'?'':' · '+({detect:dtOf(i)=='text'?'Spot words':'Boxes',polygon:'Polygons',keypoint:'Points',classify:'Classify',multilabel:'Tags',transcribe:'Transcribe'}[x.task]||'')}</span>${x.mode=='track'?' <span class="b wa" style="font-size:11px;vertical-align:middle">📈 Tracking only</span>':x.every===0?' <span class="b gr" style="font-size:11px;vertical-align:middle">No review</span>':''}`};
const typeTabs=()=>Object.keys(DT).map(k=>`<button class="${NPT==k?'on':''}" onclick="npType('${k}')">${DT[k].icon} ${DT[k].name}${DT[k].soon?' (soon)':''}</button>`).join('');
const pasteFile=id=>{const e=$(id),t=e?e.value.trim():'';return t?new File([t],'pasted.txt',{type:'text/plain'}):null};
async function createProject(){
  const n=$('#np-name').value.trim();if(!n)return toast('Please enter a project name');
  const track=NPW=='track';
  if(!NPL.length&&!track&&NPK!='transcribe')return toast(NPT=='text'?'Add at least one category':'Add at least one class');
  const tv=track?+(($('#np-tv')||{}).value||0):0;if(track&&!(tv>0))return toast('Enter the number of items to annotate');
  const q=s=>[...document.querySelectorAll(s)],an=q('.np-a:checked').map(x=>+x.dataset.id),rv=q('.np-rv:checked').map(x=>+x.dataset.id),assign={};
  q('.np-r').forEach(s=>{if(s.value&&an.includes(+s.dataset.a))assign[s.dataset.a]=+s.value});
  if(!an.length)return toast('Select at least one annotator');
  if(!rv.length&&!Object.keys(assign).length)return toast('Select at least one reviewer');
  const files=track?[]:[...(FILES||[])],pf=NPT=='text'&&!track?pasteFile('#np-paste'):null;if(pf)files.push(pf);
  const f=new FormData();f.append('name',n);f.append('data_type',NPT);f.append('task',track?'detect':NPK);f.append('mode',track?'track':'annotate');f.append('client',$('#np-c').value);f.append('start',$('#np-s').value);f.append('end',$('#np-e').value);f.append('instructions',$('#np-i').value);
  f.append('review_every',NPW=='review'?($('#np-n').value||6):0);f.append('labels',JSON.stringify(NPL));an.forEach(a=>f.append('annotators',a));rv.forEach(r=>f.append('reviewers',r));f.append('assign',JSON.stringify(assign));
  f.append('daily_target',$('#np-dt').value||0);f.append('daily_hours',$('#np-dh').value||0);if(track)f.append('target_items',tv);
  let d;try{d=await api('/api/projects/',f)}catch(e){return toast(e.message)}
  const has=files.length>0;
  if(has){busy('Importing data','Preparing…',0);try{const t=await uploadAll(d.id,files,GFILE);closeM();toast(upSummary(t))}catch(e){closeM();toast('Project created, but the import stopped: '+e.message)}}
  else toast(track?'Tracking project created. Annotators can now declare their work.':'Project created. Import the data from its Data tab.');
  PTAB=has||track?'overview':'data';DQ={status:'',q:'',page:1};await refresh();go('project',Math.max(PID.indexOf(d.id),0))}
async function setDec(id,v){const nm=raw(Object.keys(AID).find(k=>AID[k]==id)||'');try{await api(`/api/annotators/${id}/decision/`,{decision:v});toast(v=='valid'?nm+' continues with us.':nm+' has been rejected.');go('points')}catch(e){toast(e.message)}}

/* ----- admin : page projet à onglets (Overview · Data · Export · Settings) ----- */
const SB={validated:['Validated','ok'],in_review:['In review','in'],rework:['To fix','er'],unreviewed:['Not reviewed','wa'],todo:['To do','gr'],unassigned:['Not shared','gr'],skipped:['Skipped','wa'],with_reviewer:['With reviewer','in'],submitted:['Submitted','in']};
const sb=s=>`<span class="b ${(SB[s]||['',''])[1]}">${(SB[s]||[s])[0]}</span>`;
V.project=()=>{const i=arg||0,p=PR[i],tabs=(PX[i]||{}).mode=='track'?[['overview','Overview'],['declared','Declared days'],['settings','Settings']]:[['overview','Overview'],['data','Data'],['export','Export'],['settings','Settings']];
return `<p><a onclick="go('dash')">← Dashboard</a></p><div class="row sp"><h1>${p[0]} ${typeB(i)}</h1>${st(p[2])}</div><p class="sub">Client: ${p[1]||'–'} · ${p[3]||'–'} → ${p[4]||'–'}</p>
<div class="tabs">${tabs.map(t=>`<button class="${PTAB==t[0]?'on':''}" onclick="projTab(${i},'${t[0]}')">${t[1]}</button>`).join('')}</div>${PTAB=='declared'?declaredTab(i):PTAB=='data'?dataTab(i):PTAB=='export'?exportTab(i):PTAB=='settings'?settingsTab(i):overviewTab(i)}`};
function overviewTab(i){const p=PR[i],x=PX[i],T=TEAM[i]||{reviewers:[],members:[]},inP=new Set(T.members.map(m=>m.id)),inR=new Set(T.reviewers.map(r=>r.id)),
  freeA=ACC.filter(a=>a.role=='annotator'&&a.active&&!inP.has(a.id)),freeR=REVS.filter(r=>!inR.has(r.id)),
  ropt=s=>T.reviewers.map(r=>`<option value="${r.id}" ${r.id==s?'selected':''}>${r.name}</option>`).join('');
return `${x.unassigned?`<div class="c" style="margin-bottom:16px"><div class="row sp" style="margin:0"><span><b>${x.unassigned}</b> image(s) are not shared with the annotators yet.</span><button class="btn p" onclick="shareNow(${i})">Share now</button></div></div>`:''}
<div class="g g4">${kpi('Target volume',fmt(p[5]))}${kpi('Completed',fmt(p[6]),pct(p[6],p[5])+'%')}${kpi('Quality vs Golden',p[7]?p[7]+'%':'–')}${kpi('Quality vs Reviewer',p[8]?p[8]+'%':'–')}</div>
<div class="c" style="margin-bottom:16px"><h2>Annotator scores</h2>${table(['Annotator','Reviewer','Progress','Actual time · items done','To fix','Skipped','Golden score','Review score','Final quality'],T.members.map(m=>[`<b>${m.name}</b>`,m.reviewer,prog(m.done,m.assigned),timeCell(m.minutes,m.done),m.rework||'–',m.skipped||'–',`${pcz(m.gold,m.gold_total)} ${cnt(m.gold_ok,m.gold_total)}`,`${pcz(m.review,m.sent)} ${cnt(m.valid,m.sent)}`,pcz(m.final,m.gold_total+m.sent)]))}
<p class="lg">Actual time = time really spent on the items done (the number of items done in that time is shown next to it). Golden score = golden items correctly annotated ÷ golden items given to the annotator. Review score = images validated by the reviewer ÷ images sent to the reviewer (first check). Final quality = average of both.</p></div>
<div class="c f"><h2>Team</h2><label style="margin-top:0">Reviewers</label><div>${T.reviewers.map(r=>`<span class="b wa" style="margin:2px">${r.name} · ${r.annotators} annotator(s) <a style="cursor:pointer" onclick="rmRev(${i},${r.id})">×</a></span>`).join('')||'<span class="lg">No reviewer yet.</span>'}</div>
<div style="display:flex;gap:8px;margin-top:8px;flex-wrap:wrap"><select id="tm-r" style="width:auto"><option value="">Add a reviewer…</option>${freeR.map(r=>`<option value="${r.id}">${r.name}</option>`).join('')}</select><button class="btn" onclick="addRev(${i})">Add reviewer</button></div>
<label>Annotators</label>${table(['Annotator','Reviewer','Images',''],T.members.map(m=>[`<b>${m.name}</b>`,`<select onchange="setRev(${i},${m.id},this.value)" aria-label="Reviewer of ${m.name}">${ropt(m.reviewer_id)}</select>`,`${m.done} / ${m.assigned}`,`<button class="btn er" onclick="rmAnn(${i},${m.id})">Remove</button>`]))}
<div style="display:flex;gap:8px;margin-top:8px;flex-wrap:wrap"><select id="tm-a" style="width:auto"><option value="">Add an annotator…</option>${freeA.map(a=>`<option value="${a.id}">${a.name}</option>`).join('')}</select><select id="tm-ar" style="width:auto"><option value="">Reviewer: auto</option>${ropt()}</select><button class="btn" onclick="addAnn(${i})">Add annotator</button></div>
<p class="lg">When the team changes, the images not yet annotated are shared again equally.</p></div>`}
async function shareNow(i){try{const d=await api(`/api/projects/${PID[i]}/distribute/`,{});toast(d.message)}catch(e){toast(e.message)}go('project',i)}
async function teamOp(i,b,msg){try{await api(`/api/projects/${PID[i]}/team/`,b);toast(msg)}catch(e){toast(e.message)}go('project',i)}
const addRev=i=>{const v=$('#tm-r').value;if(!v)return toast('Choose a reviewer');teamOp(i,{op:'add_reviewers',ids:[+v]},'Reviewer added')};
const rmRev=(i,id)=>teamOp(i,{op:'remove_reviewer',reviewer:id},'Reviewer removed');
const setRev=(i,a,r)=>teamOp(i,{op:'set_reviewer',annotator:a,reviewer:+r},'Reviewer changed');
const addAnn=i=>{const v=$('#tm-a').value;if(!v)return toast('Choose an annotator');const r=$('#tm-ar').value;teamOp(i,{op:'add_annotators',ids:[+v],reviewer:r?+r:null},'Annotator added; remaining images shared again')};
const rmAnn=(i,id)=>confirm('Remove this annotator from the project? Their remaining images will be shared again.')&&teamOp(i,{op:'remove_annotator',annotator:id},'Annotator removed');

/* --- onglet Data : navigateur d'images, import, renvoi en correction --- */
const dItem=x=>({kind:x.kind,text:x.text,url:x.turl,w:x.w,h:x.h,boxes:x.boxes,golden:x.golden_boxes});
function dataTab(i){const D=DATA,T=DT[dtOf(i)]||DT.image,tabs=[['','All','all'],['validated','Validated'],['in_review','In review'],['rework','To fix'],['unreviewed','Not reviewed'],['todo','To do'],['skipped','Skipped'],['with_reviewer','With reviewer'],['golden','Golden'],['unassigned','Not shared']];
return `<div class="c" style="margin-bottom:16px"><h2>Add ${T.noun=='text'?'texts':'images'}</h2><p class="lg" style="margin-top:0">${T.noun=='text'?'.txt (one text per line), .csv, .json or .jsonl.':'Images or .zip archives.'} Duplicates and invalid files are ignored. New items are shared equally between the annotators.</p><div class="row" style="margin:0"><label class="drop" style="flex:1;margin:0"><input type="file" multiple accept="${T.accept}" onchange="ADDF=this.files;$('#af').textContent=ADDF.length+' file(s) selected'">${UP}Click to choose ${T.noun=='text'?'text files':'images'}<br><b id="af" style="color:var(--tx)">No file selected</b></label><label class="drop" style="flex:1;margin:0"><input type="file" accept=".csv,.json" onchange="ADDG=this.files[0];$('#ag').textContent=ADDG?ADDG.name:'No file selected'">${UP}Golden Standard (optional)<br><b id="ag" style="color:var(--tx)">No file selected</b></label><button class="btn p" onclick="addImages(${i})">Import</button></div>${T.noun=='text'?`<label class="lg" style="display:block;margin-top:12px">Or paste texts (one per line)</label><textarea id="ad-paste" rows="3" style="width:100%" placeholder="One text per line…"></textarea>`:''}</div>
<div class="tabs">${tabs.map(t=>`<button class="${DQ.status==t[0]?'on':''}" onclick="DQ.status='${t[0]}';DQ.page=1;tabReload(${i})">${t[1]} ${D.counts[t[2]||t[0]]||0}</button>`).join('')}</div>
<div class="row"><input type="search" id="dq" placeholder="Search by file name, then Enter…" value="${esc(DQ.q)}" onkeydown="if(event.key=='Enter'){DQ.q=this.value;DQ.page=1;tabReload(${i})}" style="max-width:340px"></div>
${D.items.length?`<div class="thumbs">${D.items.map((x,k)=>`<div class="th" onclick="viewItem(${k})">${thumb(dItem(x))}<div class="lg"><span>${esc(x.name)}</span>${sb(x.status)}</div><div class="lg" style="margin-top:2px"><span>${x.fix_by?'Reviewer: '+esc(x.fix_by):esc(x.annotator)||'–'}</span>${x.golden?'<span class="b wa">Golden</span>':''}</div></div>`).join('')}</div>`:'<div class="c"><div class="em">No image here.</div></div>'}
<div class="row sp" style="margin-top:14px"><span class="lg">${D.total} image(s) · page ${D.page} / ${D.pages}</span><span><button class="btn" ${D.page<=1?'disabled':''} onclick="DQ.page=${D.page-1};tabReload(${i})">← Previous</button> <button class="btn" ${D.page>=D.pages?'disabled':''} onclick="DQ.page=${D.page+1};tabReload(${i})">Next →</button></span></div>`}
async function addImages(i){const files=[...(ADDF||[])],pf=pasteFile('#ad-paste');if(pf)files.push(pf);if(!files.length)return toast('Choose a file first');busy('Importing data','Preparing…',0);
  try{const t=await uploadAll(PID[i],files,ADDG);ADDF=null;ADDG=null;closeM();toast(upSummary(t))}catch(e){closeM();toast(e.message)}go('project',i)}
function viewItem(k){const x=DATA.items[k];
  modal(`<div class="row sp" style="margin:0 0 10px"><h2 style="margin:0">${esc(x.name)}</h2>${sb(x.status)}</div>${realThumb({...dItem(x),url:x.url,full:true},'')}<p class="lg">${x.kind=='text'?'Colored highlights: flagged words':'Solid boxes: annotation'}${x.golden?(x.kind=='text'?' · dashed outline: golden standard':' · dashed boxes: golden standard'):''} · Annotator: ${esc(x.annotator)||'–'} · Reviewer: ${esc(x.reviewer)||'–'} · Submissions: ${x.attempts||0}${x.skips?' · Skipped '+x.skips+' time(s)':''}</p>${x.comment?`<p class="lg">Comment: ${esc(x.comment)}</p>`:''}
${x.aid&&!['todo','skipped','with_reviewer'].includes(x.status)?`<label>Send back to the annotator for correction</label><textarea id="ro-c" rows="2" placeholder="What must be corrected?"></textarea><div class="row sp" style="margin-top:10px"><button class="btn" onclick="closeM()">Close</button><button class="btn er" onclick="reopenItem(${x.aid})">Send back</button></div>`:`<div class="row sp"><span></span><button class="btn" onclick="closeM()">Close</button></div>`}`);
  const c=document.querySelector('#modal .c');if(c)c.style.width='min(860px,94vw)'}
async function reopenItem(aid){try{await api(`/api/assignments/${aid}/reopen/`,{comment:$('#ro-c').value});closeM();toast('Image sent back to the annotator.');tabReload(arg||0)}catch(e){toast(e.message)}}

/* --- onglet Export : jeu de données propre --- */
function normFmt(i){const ok=fmtList(i).map(f=>f[0]);if(!ok.includes(EXPP.fmt))EXPP.fmt=ok[0]}
const exQuery=()=>new URLSearchParams({fmt:EXPP.fmt,images:+EXPP.images,golden:+EXPP.golden,unreviewed:+EXPP.unreviewed,min_quality:EXPP.min_quality}).toString();
function exportTab(i){const e=EXP;
return `<div class="g g2 rv"><div class="c f"><h2>Export the clean dataset</h2><p class="lg" style="margin-top:0">Only reliable annotations are exported: images validated by a reviewer, the golden standard, and (optionally) images from annotators whose quality is high enough.</p>
<label>Format</label><select onchange="EXPP.fmt=this.value;tabReload(${i})">${fmtList(i).map(f=>`<option value="${f[0]}" ${EXPP.fmt==f[0]?'selected':''}>${f[1]}</option>`).join('')}</select>
<label class="ck"><input type="checkbox" ${EXPP.golden?'checked':''} onchange="EXPP.golden=this.checked;tabReload(${i})"> Include golden standard items (ground truth)</label>
<label class="ck"><input type="checkbox" ${EXPP.unreviewed?'checked':''} onchange="EXPP.unreviewed=this.checked;tabReload(${i})"> Include items not reviewed, from reliable annotators</label>
<label>Minimum annotator quality (%)</label><input type="number" min="0" max="100" value="${EXPP.min_quality}" ${EXPP.unreviewed?'':'disabled'} onchange="EXPP.min_quality=+this.value;tabReload(${i})">
${EXPP.fmt=='yolo'||EXPP.fmt=='voc'||EXPP.fmt=='yoloseg'?`<label class="ck"><input type="checkbox" ${EXPP.images?'checked':''} onchange="EXPP.images=this.checked;tabReload(${i})"> Include the image files in the archive</label>`:''}
<button class="btn p" style="width:100%;margin-top:14px" ${e.selected?'':'disabled'} onclick="location.href='/api/projects/${PID[i]}/export/?'+exQuery()">Download ${e.selected} item(s)</button></div>
<div class="c"><h2>What will be exported</h2>${table(['Status','Images'],[['Selected for export',`<b>${e.selected}</b> (${e.boxes} ${annNoun(i)})`],['Validated by a reviewer',e.validated],['Golden standard',e.golden],['Not reviewed · included',e.unreviewed_included],['Not reviewed · excluded',e.unreviewed_excluded],['In review (waiting)',e.in_review],['To fix (rejected)',e.rework],['Not annotated yet',e.todo+e.unassigned+(e.skipped||0)],['With a reviewer, to fix',e.with_reviewer||0]])}<p class="lg">Images in review, to fix or not annotated are never exported. A corrected image is exported only after a reviewer validates it again.</p></div></div>`}

/* --- onglet Settings : réglages, classes, état, suppression --- */
function settingsTab(i){const p=PR[i],x=PX[i];
return `<div class="g g2 rv"><div class="c f"><h2>Project settings</h2><label>Project name</label><input id="ps-n" value="${p[0]}"><label>Client</label><input id="ps-c" value="${p[1]}"><div class="g g2" style="margin:0"><div><label>Start date</label><input id="ps-s" type="date" value="${p[3]}"></div><div><label>End date</label><input id="ps-e" type="date" value="${p[4]}"></div></div><label>Send to reviewer every (images)</label><input id="ps-r" type="number" min="1" value="${x.every}"><label>Annotation guidelines</label><textarea id="ps-i" rows="6">${esc(x.instructions)}</textarea><button class="btn p" style="margin-top:14px" onclick="saveSettings(${i})">Save settings</button></div>
<div><div class="c f" style="margin-bottom:16px"><h2>Classes</h2><p class="lg" style="margin-top:0">Existing classes cannot be renamed or removed (annotations use them). You can add new ones.</p><div>${(LBL[i]||[]).map(l=>`<span class="b in" style="margin:2px">${l}</span>`).join('')}</div><div style="display:flex;gap:8px;margin-top:10px"><input id="ps-l" placeholder="New class" onkeydown="if(event.key=='Enter')addClass(${i})"><button class="btn" onclick="addClass(${i})">Add</button></div></div>
<div class="c f" style="margin-bottom:16px"><h2>Status</h2><p class="lg" style="margin-top:0">A paused or archived project gives no more images to the annotators.</p><div class="row" style="margin:0">${x.state=='active'?`<button class="btn" onclick="setState(${i},'paused')">Pause</button>`:`<button class="btn ok" onclick="setState(${i},'active')">Resume</button>`}${x.state!='archived'?`<button class="btn" onclick="setState(${i},'archived')">Archive</button>`:''}</div></div>
<div class="c f"><h2>Delete the project</h2><p class="lg" style="margin-top:0">Deletes the project, its images and all annotations. Export the data first. This cannot be undone.</p><button class="btn er" onclick="delModal(${i})">Delete this project…</button></div></div></div>`}
async function setting(i,b,msg){try{await api(`/api/projects/${PID[i]}/settings/`,b);toast(msg)}catch(e){toast(e.message)}go('project',i)}
const saveSettings=i=>setting(i,{name:$('#ps-n').value,client:$('#ps-c').value,start:$('#ps-s').value,end:$('#ps-e').value,review_every:$('#ps-r').value,instructions:$('#ps-i').value},'Settings saved');
const addClass=i=>{const v=$('#ps-l').value.trim();if(v)setting(i,{add_labels:[v]},'Class added')};
const setState=(i,s)=>setting(i,{state:s},s=='active'?'Project resumed':s=='paused'?'Project paused':'Project archived');
function delModal(i){modal(`<h2>Delete this project?</h2><p class="sub">This deletes <b>${PR[i][0]}</b>, its images and every annotation. Type the project name to confirm.</p><input id="dl-n" autocomplete="off"><div class="row sp" style="margin-top:14px"><button class="btn" onclick="closeM()">Cancel</button><button class="btn er" onclick="doDelete(${i})">Delete forever</button></div>`)}
async function doDelete(i){try{await api(`/api/projects/${PID[i]}/delete/`,{confirm:$('#dl-n').value});closeM();toast('Project deleted.');go('dash')}catch(e){toast(e.message)}}

/* ----- scores avec leurs décomptes (pages Annotators et My Quality) ----- */
function annBody(){const p=PR[selAnnP],q=annQ.trim().toLowerCase(),L=p[9].filter(a=>a.toLowerCase().includes(q));
  if(!L.length)return `<div class="c"><div class="em">No annotator found.</div></div>`;
  const rows=L.map(a=>{const s=AP[selAnnP][a]||[0,0,0,0,0,0,0,0,0];return [`<b>${a}</b>`,`${fmt(s[0])} / ${fmt(s[7])}`,timeCell((TM[selAnnP]||{})[a],s[0]),`${pcz(s[1],s[4])} ${cnt(s[3],s[4])}`,`${pcz(s[2],s[6])} ${cnt(s[5],s[6])}`,pcz(s[8],s[4]+s[6])]});
  return `<div class="c" style="margin-bottom:16px"><h2>Annotators of ${p[0]}</h2>${table(['Annotator','Annotations','Actual time · items done','Quality vs Golden Standard','Quality vs Reviewer','Final quality'],rows)}</div><div class="g g2 rv"><div class="c"><h2>Quality vs Golden Standard</h2>${hb(L.map(a=>[a.split(' ')[0],(AP[selAnnP][a]||[0,0])[1]]))}</div><div class="c"><h2>Quality vs Reviewer</h2>${hb(L.map(a=>[a.split(' ')[0],(AP[selAnnP][a]||[0,0,0])[2]]),'#7C5CFC')}</div></div>`}
V.myq=()=>{const ks=Object.keys(MY);
  return `<h1>My Quality</h1><p class="sub">Your quality per project, compared with the Golden Standard and with the Reviewer.</p>${ks.length?`<div class="g g2">${ks.map(i=>{const m=MY[i],x=m[4]||{};return `<div class="c"><h2>${PR[i][0]}</h2><div class="hb"><span>Golden</span><div class="bar"><i style="width:${m[2].at(-1)}%"></i></div><b>${m[2].at(-1)}%</b></div><div class="hb"><span>Reviewer</span><div class="bar"><i style="width:${m[3].at(-1)}%;background:#7C5CFC"></i></div><b>${m[3].at(-1)}%</b></div><div class="hb"><span>Final</span><div class="bar"><i style="width:${x.final||0}%;background:var(--ok)"></i></div><b>${x.final||0}%</b></div><p class="lg">Golden standard: ${x.gold_ok}/${x.gold_total} correct · Reviewer: ${x.valid}/${x.sent} validated</p></div>`}).join('')}</div>`:'<div class="c"><div class="em">No project yet.</div></div>'}`};

/* ----- éditeur de boîtes : dessiner, sélectionner, déplacer, redimensionner, supprimer, zoomer ----- */
const COL=['#A99BFF','#34D399','#F59E0B','#38BDF8','#F472B6','#F87171','#84CC16','#FB923C'];
const col=l=>COL[[...l].reduce((s,c)=>s+c.charCodeAt(0),0)%COL.length];
const clamp=(v,a,b)=>Math.max(a,Math.min(b,v));
const Hh_=()=>100*CUR.h/CUR.w;
const labBadge=bs=>{const l=(bs||[]).filter(b=>b.x===undefined&&b.start===undefined&&b.points===undefined&&b.label!==undefined),t=(bs||[]).find(b=>b.text!==undefined);return l.length||t?`<span style="position:absolute;left:6px;bottom:6px;z-index:2;right:6px;display:flex;flex-wrap:wrap;gap:3px">${l.map(b=>`<span class="b in">${esc(b.label)}</span>`).join('')}${t?`<span class="b gr" style="max-width:100%;overflow:hidden;text-overflow:ellipsis;white-space:nowrap">✎ ${esc(t.text||'(empty)')}</span>`:''}</span>`:''};
function boxSvg(bs,H,c,dash){return (bs||[]).filter(b=>b.w!==undefined).map(b=>`<rect x="${b.x*100}" y="${b.y*H}" width="${b.w*100}" height="${b.h*H}" fill="${c(b.label)}22" stroke="${c(b.label)}" stroke-width="1.2"${dash?' stroke-dasharray="3 2"':''}/><text x="${b.x*100+1}" y="${Math.max(3.6,b.y*H-1)}" font-size="3.4" font-weight="700" fill="${c(b.label)}">${b.label}</text>`).join('')}
function realThumb(x,cls){if(x.kind=='text')return textThumb(x,cls);if(x.kind=='audio')return `<div class="img ${cls}" style="display:flex;align-items:center;padding:12px"><span style="font-size:28px">🎧</span><div style="margin-left:8px"><b>${esc(x.name||x.code||'Audio')}</b><br><audio controls preload="none" src="${x.url||x.turl||''}" style="width:180px;max-width:100%"></audio></div>${labBadge(x.boxes)}</div>`;const H=100*x.h/x.w;return `<div class="img ${cls}"><svg viewBox="0 0 100 ${H}"><image href="${x.url}" x="0" y="0" width="100" height="${H}" preserveAspectRatio="none"/>${x.golden?boxSvg(x.golden,H,()=>'#fff',1):''}${boxSvg(x.boxes,H,col)}</svg>${labBadge(x.boxes)}</div>`}
function svgPt(e){const r=$('#cv').getBoundingClientRect(),H=Hh_();return[(e.clientX-r.left)/r.width*100,(e.clientY-r.top)/r.height*H]}
function drawBoxes(){if(CUR&&CUR.kind=='text')return drawSpans();if(!$('#bxs'))return;const H=Hh_(),hs=1.5;
  $('#bxs').innerHTML=BOXES.map((b,i)=>{const c=col(b.label),s=i==SEL;return `<rect data-i="${i}" x="${b.x*100}" y="${b.y*H}" width="${b.w*100}" height="${b.h*H}" fill="${c}${s?'55':'22'}" stroke="${c}" stroke-width="${s?1.8:1.1}" style="cursor:move"/><text x="${b.x*100+.8}" y="${Math.max(3.6,b.y*H-.8)}" font-size="3.4" font-weight="700" fill="${c}" style="pointer-events:none">${b.label}</text>`}).join('')
   +(SEL>=0&&BOXES[SEL]?(b=>[['nw',b.x*100,b.y*H],['ne',(b.x+b.w)*100,b.y*H],['sw',b.x*100,(b.y+b.h)*H],['se',(b.x+b.w)*100,(b.y+b.h)*H]].map(h=>`<rect data-h="${h[0]}" x="${h[1]-hs}" y="${h[2]-hs}" width="${hs*2}" height="${hs*2}" fill="#fff" stroke="${col(b.label)}" stroke-width=".6" style="cursor:${h[0]=='nw'||h[0]=='se'?'nwse':'nesw'}-resize"/>`).join(''))(BOXES[SEL]):'');
  $('#bxn').textContent=BOXES.length+' box(es)'+(SEL>=0&&BOXES[SEL]?' · selected: '+BOXES[SEL].label:'')}
function setLb(k){const l=(LBL[arg]||[])[k];if(!l)return;if(CUR&&CUR.task=='classify'){if(!CUR.readonly){BOXES=[{label:l}];render()}return}$('#lb').value=l;if(SEL>=0){BOXES[SEL].label=l;drawBoxes()}}
function lbChange(v){if(SEL>=0){BOXES[SEL].label=v;drawBoxes()}}
function delBox(){if(SEL>=0){BOXES.splice(SEL,1);SEL=-1}else BOXES.pop();drawBoxes()}
function zoom(d){ZM=d===0?1:clamp(ZM+d,1,6);applyZoom()}
function applyZoom(){const cv=$('#cv');if(!cv||!CUR)return;cv.style.width=`calc(min(100%,72vh*${CUR.w/CUR.h})*${ZM})`;cv.style.margin=ZM>1?'0':'0 auto';const z=$('#zl');if(z)z.textContent=Math.round(ZM*100)+'%'}
window.addEventListener('pointerdown',e=>{
  if(!CUR||CUR.readonly||(pg!='annotate'&&pg!='fixitem')||!e.target.closest||!e.target.closest('#cv')||e.button>0)return;
  e.stopImmediatePropagation();e.preventDefault();
  const H=Hh_(),[x,y]=svgPt(e),t=e.target,h=t.getAttribute&&t.getAttribute('data-h'),bi=t.getAttribute&&t.getAttribute('data-i');
  if(h&&SEL>=0)DR={m:'resize',h,o:{...BOXES[SEL]},x,y};
  else if(bi!==null&&bi!==undefined&&bi!==''){SEL=+bi;DR={m:'move',o:{...BOXES[SEL]},x,y};const l=BOXES[SEL].label;if($('#lb'))$('#lb').value=l}
  else{SEL=-1;DR={m:'new',x:clamp(x,0,100),y:clamp(y,0,H)}}
  drawBoxes()},true);
window.addEventListener('pointermove',e=>{
  if(!DR||!CUR)return;e.stopImmediatePropagation();const H=Hh_(),[px,py]=svgPt(e),o=DR.o;
  if(DR.m=='new'){const x=clamp(px,0,100),y=clamp(py,0,H),b=$('#bx');b.setAttribute('x',Math.min(DR.x,x));b.setAttribute('y',Math.min(DR.y,y));b.setAttribute('width',Math.abs(x-DR.x));b.setAttribute('height',Math.abs(y-DR.y))}
  else if(DR.m=='move'){const nx=clamp(o.x*100+(px-DR.x),0,100-o.w*100),ny=clamp(o.y*H+(py-DR.y),0,H-o.h*H);BOXES[SEL]={...o,x:nx/100,y:ny/H};drawBoxes()}
  else{const bx=o.x*100,by=o.y*H,bw=o.w*100,bh=o.h*H,fx=DR.h.includes('w')?bx+bw:bx,fy=DR.h.includes('n')?by+bh:by,mx=clamp(px,0,100),my=clamp(py,0,H),
      x0=Math.min(fx,mx),y0=Math.min(fy,my),w=Math.max(Math.abs(mx-fx),.5),h=Math.max(Math.abs(my-fy),.5);BOXES[SEL]={...o,x:x0/100,y:y0/H,w:w/100,h:h/H};drawBoxes()}},true);
window.addEventListener('pointerup',e=>{
  if(!DR||!CUR)return;e.stopImmediatePropagation();const d=DR;DR=null;
  if(d.m=='new'){const b=$('#bx'),H=Hh_(),x=+b.getAttribute('x'),y=+b.getAttribute('y'),w=+b.getAttribute('width'),h=+b.getAttribute('height');
    b.setAttribute('width',0);b.setAttribute('height',0);
    if(w>1.2&&h>1.2){BOXES.push({label:$('#lb').value,x:x/100,y:y/H,w:w/100,h:h/H});SEL=BOXES.length-1}}
  drawBoxes()},true);
/* raccourcis clavier : chiffres = classe, Suppr = effacer, Entrée = valider, flèches = déplacer, + / - / 0 = zoom, Échap = désélectionner ; reviewer : G / B */
document.addEventListener('keydown',e=>{
  if(e.ctrlKey||e.metaKey||e.altKey)return;const tg=e.target.tagName||'',k=e.key;
  if(pg=='reviewimg'&&tg!='TEXTAREA'&&tg!='INPUT'){const i=arg||0;
    if(k=='g')saveRev(i,'good');else if(k=='b'){const c=$('#rc');if(c&&c.value.trim())saveRev(i,'bad');else if(c){c.focus();e.preventDefault()}}
    else if(k=='ArrowRight'&&i<imgs(selRevP).length-1)go('reviewimg',i+1);else if(k=='ArrowLeft'&&i>0)go('reviewimg',i-1);return}
  if((pg!='annotate'&&pg!='fixitem')||!CUR||tg=='INPUT'||tg=='TEXTAREA')return;
  if(CUR.readonly&&k!='Escape')return;
  const L=LBL[arg]||[];
  if(/^[1-9]$/.test(k)&&L[+k-1]){e.preventDefault();setLb(+k-1)}
  else if(k=='Delete'||k=='Backspace'){e.preventDefault();delBox()}
  else if(k=='Enter'){e.preventDefault();pg=='fixitem'?submitFix(arg):nextItem(arg)}
  else if(k=='Escape'){SEL=-1;drawBoxes();syncLb()}
  else if(k=='+'||k=='='){zoom(.25)}else if(k=='-'){zoom(-.25)}else if(k=='0'){zoom(0)}
  else if((k=='ArrowRight'||k=='ArrowLeft')&&pg=='annotate'&&AMODE=='annotate'&&!(SEL>=0&&CUR.kind!='text'&&CUR.task!='classify')){e.preventDefault();navItem(arg,k=='ArrowRight'?'next':'prev')}
  else if(SEL>=0&&CUR.kind!='text'&&k.startsWith('Arrow')){e.preventDefault();const st=e.shiftKey?.01:.002,b=BOXES[SEL];
    if(k=='ArrowLeft')b.x=clamp(b.x-st,0,1-b.w);if(k=='ArrowRight')b.x=clamp(b.x+st,0,1-b.w);if(k=='ArrowUp')b.y=clamp(b.y-st,0,1-b.h);if(k=='ArrowDown')b.y=clamp(b.y+st,0,1-b.h);drawBoxes()}});

/* ----- annotateur : 4 actions (Annotate · Browse · Submit · Skip), temps réel de session, image suivante ----- */
var AMODE='annotate',BR={items:[],counts:{},total:0,page:1,pages:1},BG='',SESS={acc:0,since:0,n:0,p:null},ACNT={todo:0,skipped:0,rework:0},SNAP=true;
const clock=s=>{s=Math.max(0,Math.floor(s));const h=Math.floor(s/3600),m=Math.floor(s%3600/60);return(h?h+':':'')+String(m).padStart(h?2:1,'0')+':'+String(s%60).padStart(2,'0')};
const sessSecs=()=>SESS.acc+(SESS.since?(Date.now()-SESS.since)/1000:0);
function sessLine(){const s=sessSecs(),r=SESS.n&&s>=60?` · ${Math.round(SESS.n/(s/3600))}/h`:'';return `⏱ ${clock(s)} · ${SESS.n} item(s) done${r}`}
function sessEnter(i){if(SESS.p!==i)SESS={acc:0,since:Date.now(),n:0,p:i};else if(!SESS.since)SESS.since=Date.now()}
function sessPause(){if(SESS.since){SESS.acc+=(Date.now()-SESS.since)/1000;SESS.since=0}}
setInterval(()=>{const e=$('#sess');if(e&&pg=='annotate')e.textContent=sessLine()},1000);
const timeCell=(min,n)=>{const r=min>=1&&n?` · ${(n/(min/60)).toFixed(1)}/h`:'';return min?`${fmtT(min)} <span class="lg">· ${fmt(n||0)} item(s)${r}</span>`:`– <span class="lg">· ${fmt(n||0)} item(s)</span>`};
async function loadNext(i,id,nav){const d=await api(`/api/projects/${PID[i]}/next/`+(id?`?id=${id}`:nav&&CUR?`?nav=${nav}&cur=${CUR.id}`:''));CUR=d.item;NAVPOS=d.pos?`${d.pos} / ${d.open}`:'';CLOSED=d.closed||'';ACNT=d.counts||ACNT;
  BOXES=CUR&&(CUR.rework||CUR.readonly)?CUR.boxes.map(b=>({...b})):[];SEL=-1;ZM=1;T0=Date.now();AC=(MY[i]?MY[i][0]:0)+1}
const chk=()=>{if(typeof chk8=='function'){const r=chk8();if(r!==null)return r}if(CUR.task=='classify'){if(!BOXES.length){toast('Choose a label first');return false}return true}return BOXES.length||confirm(noneMsg())};
const noneMsg=()=>dtOf(arg)=='text'?'No word flagged in this text. Submit it as “nothing to flag”?':'No object drawn on this image. Submit it as “no object”?';
async function audioPrevNext(i,dir){if(!CUR||CUR.readonly||AMODE=='browse')return navItem(i,dir);try{const text=($('#aw-text')||{}).value||'';const language=($('#aw-lang')||{}).value||'';await api(`/api/assignments/${CUR.id}/audio/save/`,{language,corrected_text:text,segments:audioCollect()});await navItem(i,dir)}catch(e){toast(e.message)}}
async function nextItem(i){
  if(!CUR||CUR.readonly)return;
  try{
    if(!chk())return;
    const was=CUR.rework;await api(`/api/assignments/${CUR.id}/submit/`,{boxes:BOXES,seconds:Math.round((Date.now()-T0)/1000)});SESS.n++;toast(was?'Correction sent for re-check.':'Annotation submitted.');
    await refresh();await loadNext(i);AMODE='annotate';
    if(!CUR){toast(ACNT.skipped?`Batch completed. ${ACNT.skipped} skipped item(s) wait for the admin.`:'Batch completed!');go('work');return}
    _go('annotate',i)
  }catch(e){toast(e.message)}}
async function skipItem(i){
  if(!CUR||CUR.readonly||CUR.rework)return;
  try{await api(`/api/assignments/${CUR.id}/skip/`,{});toast('Skipped. The admin and your reviewer were notified.');await refresh();await loadNext(i);AMODE='annotate';_go('annotate',i)}catch(e){toast(e.message)}}
async function navItem(i,dir){if(!CUR||AMODE=='browse')return;try{await loadNext(i,null,dir);if(!CUR){go('work');return}AMODE='annotate';_go('annotate',i)}catch(e){toast(e.message)}}
async function setMode(i,m){AMODE=m;
  try{if(m=='browse')BR=await api(`/api/projects/${PID[i]}/mine/?`+new URLSearchParams({group:BG,page:BR.page||1}));else if(!CUR||CUR.readonly)await loadNext(i)}catch(e){return toast(e.message)}
  render()}
async function brFilter(i,g,pg_){BG=g;BR.page=pg_||1;await setMode(i,'browse')}
async function openItem(i,aid){try{await loadNext(i,aid);AMODE='annotate';_go('annotate',i)}catch(e){toast(e.message)}}
function actionBar(i){const none=!CUR||CUR.readonly,sk=none||CUR.rework||AMODE=='browse',sb=none||AMODE=='browse';
const submit=(CUR&&CUR.kind==='audio')?(CUR.rework?`submitFixAudio()`:`submitAudio()`):`nextItem(${i})`;
const previous=(CUR&&CUR.kind==='audio')?`audioPrevNext(${i},'prev')`:`navItem(${i},'prev')`;
const next=(CUR&&CUR.kind==='audio')?`audioPrevNext(${i},'next')`:`navItem(${i},'next')`;
return `<div class="row" role="toolbar" aria-label="Annotation actions"><button class="btn ${AMODE=='annotate'?'p':''}" onclick="setMode(${i},'annotate')">✎ Annotate</button><button class="btn ${AMODE=='browse'?'p':''}" onclick="setMode(${i},'browse')">☰ Browse</button><button class="btn" ${!CUR||AMODE=='browse'?'disabled':''} title="Save audio draft, then previous item · key ←" onclick="${previous}">◀ Previous</button><button class="btn" ${!CUR||AMODE=='browse'?'disabled':''} title="Save audio draft, then next item · key →" onclick="${next}">Next ▶</button><span class="lg">${NAVPOS}</span><span style="flex:1"></span><button class="btn wa" ${sk?'disabled':''} title="${CUR&&CUR.rework?'Corrections cannot be skipped':'Skip: the admin will decide who handles this item'}" onclick="skipItem(${i})">⏭ Skip</button><button class="btn ok" ${sb?'disabled':''} onclick="${submit}">✔ Submit (Enter)</button></div>`}
function browseView(i){const c=BR.counts||{},tabs=[['','All','all'],['todo','To do','todo'],['skipped','Skipped','skipped'],['rework','To fix','rework'],['submitted','Submitted','submitted']];
return `<div class="tabs">${tabs.map(t=>`<button class="${BG==t[0]?'on':''}" onclick="brFilter(${i},'${t[0]}')">${t[1]} ${c[t[2]]||0}</button>`).join('')}</div>
${BR.items.length?`<div class="thumbs">${BR.items.map(x=>`<div class="th" onclick="openItem(${i},${x.id})">${thumb({kind:x.kind,text:x.text,url:x.turl,w:x.w,h:x.h,boxes:x.boxes})}<div class="lg"><b>${esc(x.code)}</b>${sb(x.status)}</div></div>`).join('')}</div>`:'<div class="c"><div class="em">Nothing here.</div></div>'}
<div class="row sp" style="margin-top:14px"><span class="lg">${BR.total} item(s) · page ${BR.page} / ${BR.pages}</span><span><button class="btn" ${BR.page<=1?'disabled':''} onclick="brFilter(${i},BG,${BR.page-1})">← Previous</button> <button class="btn" ${BR.page>=BR.pages?'disabled':''} onclick="brFilter(${i},BG,${BR.page+1})">Next →</button></span></div>
<p class="lg">Click an item to open it. Skipped items can still be annotated by you until the admin decides who handles them; submitted items are read only.</p>`}
const itemTag=()=>`<span class="lg">${CUR.rework?'<span class="b er">To fix</span> ':''}${CUR.skipped?'<span class="b wa">Skipped</span> ':''}${CUR.readonly?'<span class="b gr">Read only</span> ':''}${esc(CUR.code||'')}</span>`;
const lblList=L=>L.map((l,k)=>`<div class="ck" style="cursor:pointer;margin:3px 0" onclick="setLb(${k})"><span style="width:12px;height:12px;border-radius:3px;background:${col(l)};display:inline-block"></span><b style="opacity:.6;min-width:12px">${k+1}</b> ${l}</div>`).join('');
const guide=x=>x.instructions?`<details style="margin-bottom:10px"><summary style="cursor:pointer;font-weight:600">Guidelines</summary><p class="lg" style="white-space:pre-wrap">${esc(x.instructions)}</p></details>`:'';
function imageEditor(i,mode){const m=MY[i]||[0,0],L=LBL[i]||[],x=PX[i]||{instructions:''},W=CUR.w,Hh=CUR.h,H=100*Hh/W,fixing=CUR.rework,ro=CUR.readonly;
return `<div class="g g21"><div class="c"><div class="row sp" style="margin:0 0 8px"><h2 style="margin:0">${ro?'Your annotation':'Draw a box around each object'}</h2>${itemTag()}</div>${fixing?`<p style="margin-top:0"><span class="b er">Reviewer's comment</span> ${esc(CUR.comment)}</p>`:''}
<div class="row" style="margin:0 0 8px"><button class="btn" onclick="zoom(-.25)" aria-label="Zoom out">−</button><span class="lg" id="zl">100%</span><button class="btn" onclick="zoom(.25)" aria-label="Zoom in">+</button><button class="btn" onclick="zoom(0)">Fit</button></div>
<div id="cvw" style="overflow:auto;max-height:72vh;border-radius:12px"><div class="img draw" id="cv" style="aspect-ratio:${W}/${Hh};width:calc(min(100%,72vh*${W/Hh})*${ZM});margin:0 auto;touch-action:none"><svg viewBox="0 0 100 ${H}"><image href="${CUR.url}" x="0" y="0" width="100" height="${H}" preserveAspectRatio="none"/><g id="bxs"></g><rect id="bx" x="0" y="0" width="0" height="0" fill="#2866E533" stroke="#A99BFF" stroke-width="1.2"/></svg></div></div>
<p class="lg">Pick a class, then drag on the image to draw a box. Click a box to select it: drag to move, drag a corner to resize, Delete to remove.</p></div>
<div class="c f"><h2>Annotation</h2>${guide(x)}<label style="margin-top:0">Class</label><select id="lb" onchange="lbChange(this.value)">${L.map(l=>`<option>${l}</option>`).join('')}</select><div style="margin:8px 0">${lblList(L)}</div>
<p class="lg" id="bxn">0 box(es)</p>${mode=='fix'?'':`<div class="bar" style="margin:12px 0 4px"><i style="width:${pct(AC,m[1])}%"></i></div><p class="lg">${pct(AC,m[1])}% of your batch</p>`}
<button class="btn" style="width:100%;margin-top:8px" ${ro?'disabled':''} onclick="delBox()">Delete box (Del)</button>${mode=='fix'?`<button class="btn ok" style="width:100%;margin-top:8px" onclick="submitFix(${i})">✔ Submit fix (Enter)</button>`:''}
<p class="lg" style="margin-top:10px">Keys: 1-9 class · Del delete · Enter submit · arrows nudge · + − 0 zoom</p></div></div>`}
function classifyEditor(i,mode){const m=MY[i]||[0,0],L=LBL[i]||[],x=PX[i]||{instructions:''},fixing=CUR.rework,ro=CUR.readonly,cur=(BOXES[0]||{}).label,txt=CUR.kind=='text';
const data=txt?`<div id="txt" class="tx">${esc(CUR.text)}</div>`:CUR.kind=='audio'?`<div class="c" style="text-align:center"><audio controls preload="metadata" src="${CUR.url}" style="width:100%"></audio><p class="lg">${esc(CUR.code)} · Listen before choosing a label</p></div>`:`<div class="img" style="aspect-ratio:${CUR.w}/${CUR.h};max-height:72vh;margin:0 auto"><svg viewBox="0 0 100 ${100*CUR.h/CUR.w}"><image href="${CUR.url}" x="0" y="0" width="100" height="${100*CUR.h/CUR.w}" preserveAspectRatio="none"/></svg></div>`;
return `<div class="g g21"><div class="c"><div class="row sp" style="margin:0 0 8px"><h2 style="margin:0">${ro?'Your label':'Choose the label of this '+(txt?'text':'image')}</h2>${itemTag()}</div>${fixing?`<p style="margin-top:0"><span class="b er">Reviewer's comment</span> ${esc(CUR.comment)}</p>`:''}${data}</div>
<div class="c f"><h2>Label</h2>${guide(x)}<div style="margin:8px 0">${L.map((l,k)=>`<button class="btn ${cur==l?'p':''}" style="display:block;width:100%;margin:6px 0;text-align:left" ${ro?'disabled':''} onclick="setLb(${k})"><b style="opacity:.6">${k+1}</b> &nbsp;${esc(l)}</button>`).join('')}</div>
<p class="lg">${cur?'Selected: <b>'+esc(cur)+'</b>':'No label chosen yet.'}</p>${mode=='fix'?'':`<div class="bar" style="margin:12px 0 4px"><i style="width:${pct(AC,m[1])}%"></i></div><p class="lg">${pct(AC,m[1])}% of your batch</p>`}${mode=='fix'?`<button class="btn ok" style="width:100%;margin-top:8px" onclick="submitFix(${i})">✔ Submit fix (Enter)</button>`:''}
<p class="lg" style="margin-top:10px">Keys: 1-9 choose the label · Enter submit · ← → previous / next item</p></div></div>`}
function textEditor(i,mode){const m=MY[i]||[0,0],L=LBL[i]||[],x=PX[i]||{instructions:''},fixing=CUR.rework,ro=CUR.readonly;
return `<div class="g g21"><div class="c"><div class="row sp" style="margin:0 0 8px"><h2 style="margin:0">${ro?'Your annotation':'Select the words to flag'}</h2>${itemTag()}</div>${fixing?`<p style="margin-top:0"><span class="b er">Reviewer's comment</span> ${esc(CUR.comment)}</p>`:''}
<div class="row" style="margin:0 0 8px"><label class="ck" style="margin:0;display:flex;gap:8px;align-items:center"><input type="checkbox" ${SNAP?'checked':''} onchange="SNAP=this.checked"> Snap to whole words</label><button class="btn" ${ro?'disabled':''} onclick="addSelection()">Flag selection</button></div>
<div id="txt" class="tx" onclick="txtClick(event)">${textHtml(CUR.text,BOXES,null,SEL)}</div>
<p class="lg">Pick a category, then select a word with the mouse (double-click selects a word). Click a highlighted word to change its category or remove it. If the text has nothing to flag, submit it without any highlight.</p></div>
<div class="c f"><h2>Annotation</h2>${guide(x)}<label style="margin-top:0">Category</label><select id="lb" onchange="lbChange(this.value)">${L.map(l=>`<option>${l}</option>`).join('')}</select><div style="margin:8px 0">${lblList(L)}</div>
<p class="lg" id="bxn">0 word(s) flagged</p><div id="spl"></div>${mode=='fix'?'':`<div class="bar" style="margin:12px 0 4px"><i style="width:${pct(AC,m[1])}%"></i></div><p class="lg">${pct(AC,m[1])}% of your batch</p>`}
<button class="btn" style="width:100%;margin-top:8px" ${ro?'disabled':''} onclick="delBox()">Remove selected (Del)</button>${mode=='fix'?`<button class="btn ok" style="width:100%;margin-top:8px" onclick="submitFix(${i})">✔ Submit fix (Enter)</button>`:''}
<p class="lg" style="margin-top:10px">Keys: 1-9 category · Del remove · Enter submit · Esc deselect</p></div></div>`}
V.annotate=()=>{const p=PR[arg],T=dtOf(arg);
  const head=`<p><a onclick="go('work')">← My Work</a></p><div class="row sp"><h1>${p[0]} ${typeB(arg)}</h1><span class="b gr" id="sess">${sessLine()}</span></div>${actionBar(arg)}`;
  if(AMODE=='browse')return head+browseView(arg);
  if(!CUR)return head+`<div class="c"><div class="em">${CLOSED?`This project is ${CLOSED}. Come back when it is resumed.`:ACNT.skipped?`No more items to annotate. You skipped ${ACNT.skipped} item(s): they wait for the admin's decision (open Browse to annotate them yourself).`:'No more items to annotate in this project.'}</div></div>`;
  return head+(CUR.task=='classify'?classifyEditor(arg):T=='text'?textEditor(arg):imageEditor(arg))};
const _render=render;render=function(s){_render(s);if((pg=='annotate'||pg=='fixitem')&&CUR){setTimeout(()=>{applyZoom();drawBoxes()},200)}};

/* ----- texte : surlignage, sélection de mots (positions en unités UTF-16, comme le serveur) ----- */
function textHtml(text,A,G,sel){A=(A||[]).filter(b=>b.start!==undefined);G=(G||[]).filter(b=>b.start!==undefined);const n=text.length,cuts=new Set([0,n]);
  [...A,...G].forEach(b=>{cuts.add(clamp(b.start,0,n));cuts.add(clamp(b.end,0,n))});const pts=[...cuts].sort((a,b)=>a-b);let h='';
  for(let k=0;k<pts.length-1;k++){const s=pts[k],e=pts[k+1],t=esc(text.slice(s,e)),ai=A.findIndex(b=>b.start<=s&&b.end>=e),g=G.find(b=>b.start<=s&&b.end>=e);
    if(ai<0&&!g){h+=t;continue}
    const b=A[ai],c=b?col(b.label):'',st=(b?`background:${c}${ai==sel?'77':'33'};border-bottom:2px solid ${c};`:'')+(g?`outline:1.5px dashed ${col(g.label)};`:'');
    h+=`<mark class="sp${ai==sel?' sel':''}" ${b?`data-i="${ai}"${b.start==s?` data-l="${esc(b.label)}"`:''}`:''} style="${st}">${t}</mark>`}
  return h}
function textThumb(x,cls){const t0=x.text||'',L=x.full?t0.length:200,t=t0.slice(0,L),cl=a=>(a||[]).filter(b=>b.start<L).map(b=>({...b,end:Math.min(b.end,L)}));
  return `<div class="txc ${x.full?'full':''} ${cls||''}">${textHtml(t,cl(x.boxes),cl(x.golden))}${!x.full&&t0.length>L?'…':''}${(l=>l?`<div style="margin-top:6px">${l.replace('position:absolute;left:6px;bottom:6px;z-index:2','')}</div>`:'')(labBadge(x.boxes))}</div>`}
function drawSpans(){const t=$('#txt');if(!t||!CUR)return;t.innerHTML=textHtml(CUR.text,BOXES,null,SEL);
  const n=$('#bxn');if(n)n.textContent=BOXES.length+' word(s) flagged'+(SEL>=0&&BOXES[SEL]?' · selected: '+BOXES[SEL].label:'');
  const l=$('#spl');if(l)l.innerHTML=BOXES.length?BOXES.map((b,k)=>`<span class="b ${k==SEL?'in':'gr'}" style="margin:2px;cursor:pointer" onclick="SEL=${k};drawSpans();syncLb()">${esc(CUR.text.slice(b.start,b.end))} · ${esc(b.label)} ${CUR.readonly?'':`<a onclick="event.stopPropagation();rmSpan(${k})" style="cursor:pointer">×</a>`}</span>`).join(''):'<span class="lg">Nothing flagged yet (= nothing to flag in this text).</span>'}
function syncLb(){if(SEL>=0&&BOXES[SEL]&&$('#lb'))$('#lb').value=BOXES[SEL].label}
function rmSpan(k){BOXES.splice(k,1);SEL=-1;drawSpans()}
const WRD=/[\p{L}\p{N}_]/u;
function selOffsets(){const s=getSelection(),box=$('#txt');if(!s||!s.rangeCount||s.isCollapsed||!box)return null;const r=s.getRangeAt(0);if(!box.contains(r.startContainer)||!box.contains(r.endContainer))return null;
  const pre=document.createRange();pre.selectNodeContents(box);pre.setEnd(r.startContainer,r.startOffset);const a=pre.toString().length;return[a,a+r.toString().length]}
function addSelection(){if(!CUR||CUR.kind!='text'||CUR.readonly)return;const o=selOffsets();if(!o)return;let[a,b]=o;const t=CUR.text;
  if(SNAP){while(a>0&&WRD.test(t[a-1])&&WRD.test(t[a]||''))a--;while(b<t.length&&WRD.test(t[b])&&WRD.test(t[b-1]||''))b++}
  while(a<b&&/\s/.test(t[a]))a++;while(b>a&&/\s/.test(t[b-1]))b--;
  getSelection().removeAllRanges();if(b-a<1)return;
  if(BOXES.some(x=>a<x.end&&b>x.start))return toast('This overlaps a highlighted word. Click it to change or remove it.');
  BOXES.push({label:$('#lb').value,start:a,end:b});BOXES.sort((x,y)=>x.start-y.start);SEL=BOXES.findIndex(x=>x.start==a&&x.end==b);drawSpans()}
function txtClick(e){const m=e.target.closest&&e.target.closest('mark[data-i]');if(m){SEL=+m.dataset.i;drawSpans();syncLb()}else if(!selOffsets()&&SEL>=0){SEL=-1;drawSpans()}}
document.addEventListener('mouseup',e=>{if(pg!='annotate'&&pg!='fixitem')return;if(!CUR||CUR.kind!='text'||CUR.readonly)return;if(!e.target.closest||!e.target.closest('#txt'))return;setTimeout(addSelection,0)});
document.addEventListener('touchend',e=>{if(pg!='annotate'&&pg!='fixitem')return;if(!CUR||CUR.kind!='text'||CUR.readonly)return;if(!e.target.closest||!e.target.closest('#txt'))return;setTimeout(addSelection,300)});

/* ----- reviewer : tableau de bord réel + enregistrement du verdict ----- */
async function saveRev(i,v){const x=imgs(selRevP)[i],c=$('#rc').value;
  try{await api(`/api/reviews/${x.tid}/`,{verdict:v,comment:c});RS[x.id]={v,c:esc(c)};x.verdict=v;toast(v=='good'?'Marked as Good':'Marked as Not good');
    const n=imgs(selRevP).length;setTimeout(()=>i<n-1?_go('reviewimg',i+1):go('review'),500)}catch(e){toast(e.message)}}
function reviewerDash(){const act=PR.map((_,i)=>i),pend=p=>imgs(p).filter(x=>!RS[x.id]).length,totP=act.reduce((t,p)=>t+pend(p),0),
  dec=Object.values(RS),good=dec.filter(r=>r.v=='good').length;
return `<h1>Good morning, ${ME.first}</h1><p class="sub">Your review workload.</p>${FXC?`<div class="c" style="margin-bottom:16px"><div class="row sp" style="margin:0"><span><b>${FXC}</b> item(s) were sent to you to fix.</span><button class="btn p" onclick="go('fixes')">Open Data to fix</button></div></div>`:''}
<div class="g g4">${kpi('ITEMS TO REVIEW',totP)}${kpi('REVIEWED TODAY',REVTODAY)}${kpi('VALIDATION RATE',dec.length?Math.round(good/dec.length*100)+'%':'–')}${kpi('DATA TO FIX',FXC)}</div>
<div class="c" style="margin-bottom:16px"><h2>My projects to review</h2>${table(['Project','Annotators','To review','Reviewed','Progress',''],act.map(p=>[`<b>${PR[p][0]}</b>`,PR[p][9].length,pend(p),imgs(p).length-pend(p),prog(imgs(p).length-pend(p),imgs(p).length),`<button class="btn p" onclick="selRevP=${p};go('review')">Review</button>`]))}</div>`}
['annotators'].forEach(k=>{const f=V[k];V[k]=()=>PR.length?f():`<h1>Annotators</h1><div class="c"><div class="em">No project yet. Create one from “New Project”.</div></div>`});
{const f=V.project;V.project=()=>PR.length?f():`<h1>Project</h1><div class="c"><div class="em">No project yet. Create one from “New Project”.</div></div>`}

/* ----- pages : My Work (corrections), Settings (uniquement des réglages fonctionnels), Activity ----- */
V.work=()=>`<h1>My Work</h1><p class="sub">Select a project and start annotating.</p><div class="g g2">${Object.keys(MY).map(i=>{const p=PR[i],m=MY[i],x=PX[i]||{state:'active'};
  return `<div class="c"><div class="row sp"><h2 style="margin:0">${p[0]} ${typeB(i)}</h2>${st(p[2])}</div><p class="sub" style="margin:0 0 12px">Client: ${p[1]||'–'} · Deadline: ${p[4]||'–'}</p>${prog(m[0],m[1])}<p class="lg">${m[0]} / ${m[1]} items annotated · ${Math.max(m[1]-m[0],0)} remaining${m[5]?` · <b>${m[5]} to fix</b>`:''}${(m[4]||{}).skipped?` · ${(m[4]||{}).skipped} skipped`:''}</p><p class="lg">Actual time: ${timeCell((m[4]||{}).minutes||0,m[0])}</p>${x.state!='active'?`<p class="lg">This project is ${x.state}.</p>`:`<button class="btn p" onclick="go('annotate',${i})">${PL}${m[5]?'Fix & annotate':'Start annotating'}</button>`}</div>`}).join('')||'<div class="c"><div class="em">No project assigned to you yet.</div></div>'}</div>`;
V.settings=()=>`<h1>Settings</h1><p class="sub">Appearance and security.</p><div class="g g2 rv"><div class="c f"><h2>Appearance</h2><label>Theme</label><select onchange="setTheme(this.value)"><option value="">System</option><option value="light" ${theme=='light'?'selected':''}>Light</option><option value="dark" ${theme=='dark'?'selected':''}>Dark</option></select>${role=='annotator'?`<h2 style="margin-top:22px">Keyboard shortcuts</h2><p class="lg">1-9 choose the class · Delete remove the box · Enter submit · arrows move the selected box · + − 0 zoom · Esc deselect</p>`:role=='reviewer'?`<h2 style="margin-top:22px">Keyboard shortcuts</h2><p class="lg">G Good · B Not good (needs a comment) · ← → previous / next image</p>`:''}</div><div class="c f"><h2>Security</h2><button class="btn" onclick="pwModal()">Change password</button> <button class="btn er" onclick="allOut()">Log out from all devices</button></div></div>`;
V.activity=()=>`<h1>Activity</h1><p class="sub">Who did what: accounts, projects, imports, exports and decisions.</p><div class="c">${EVENTS.length?table(['Time','Who','Action','Details'],EVENTS.map(e=>[esc(e.time),esc(e.who),`<span class="b gr">${esc(e.action.replace(/_/g,' '))}</span>`,esc(e.detail)])):'<div class="em">No activity yet.</div>'}</div>`;

/* ----- styles ajoutés (textes surlignés) ----- */
(()=>{const s=document.createElement('style');s.textContent=`.tx,.txc{font-size:16px;line-height:1.85;white-space:pre-wrap;word-break:break-word;border-radius:14px;background:var(--bg);border:1px solid var(--ln);padding:16px 18px}
.tx{min-height:140px;max-height:60vh;overflow:auto;user-select:text;cursor:text}.txc{font-size:13px;line-height:1.6;padding:10px 12px;max-height:9.5em;overflow:hidden;white-space:normal}
.txc.full{font-size:16px;line-height:1.85;max-height:none;white-space:pre-wrap;padding:16px 18px}
mark.sp{color:inherit;border-radius:5px;padding:1px 2px;cursor:pointer}mark.sp.sel{box-shadow:0 0 0 2px var(--vi)}
mark.sp[data-l]::after{content:attr(data-l);font-size:10px;font-weight:700;margin-left:4px;padding:0 6px;border-radius:99px;background:rgba(0,0,0,.2);vertical-align:middle;white-space:nowrap}`;document.head.appendChild(s)})();

/* ----- annotateur : tableau de bord avec temps réel + nombre de data faites ----- */
function annotatorDash(){const L=Object.values(MY),left=L.reduce((t,m)=>t+Math.max(m[1]-m[0],0),0),done=L.reduce((t,m)=>t+m[0],0),mins=L.reduce((t,m)=>t+((m[4]||{}).minutes||0),0),sk=L.reduce((t,m)=>t+((m[4]||{}).skipped||0),0);
return `<h1>Good morning, ${ME.first}</h1><p class="sub">Your personal summary.</p>
<div class="g g4">${kpi('ITEMS TO ANNOTATE',left)}${kpi('ANNOTATED TODAY',TODAY,'')}${kpi('ACTUAL TIME',fmtT(mins),done+' item(s) done in that time')}${kpi('SKIPPED',sk,'waiting for the admin')}</div>
<div class="c"><div class="row sp"><h2 style="margin:0">My projects</h2><button class="btn p" onclick="go('work')">Go to My Work</button></div>${table(['Project','Deadline','Progress','Actual time · items done'],Object.keys(MY).map(i=>[`<b>${PR[i][0]}</b> ${typeB(i)}`,PR[i][4],prog(MY[i][0],MY[i][1]),timeCell((MY[i][4]||{}).minutes||0,MY[i][0])]))}</div>`}

/* ----- admin : bandeau sur le tableau de bord + file « Skipped & Rejected » ----- */
{const _ad=adminDash;adminDash=function(){return (QC?`<div class="c" style="margin-bottom:16px"><div class="row sp" style="margin:0"><span><b>${QC}</b> item(s) skipped or not validated are waiting for your decision.</span><button class="btn p" onclick="go('queue')">Decide now</button></div></div>`:'')+_ad()}}
IC.queue=sv('<path d="M5 5l9 7-9 7z"/><path d="M18 5v14"/>');IC.fixes=sv('<path d="M14.7 6.3a4 4 0 0 0-5.4 5.4L3 18l3 3 6.3-6.3a4 4 0 0 0 5.4-5.4l-2.6 2.6-2.4-.6-.6-2.4z"/>');
NAV.admin.splice(NAV.admin.findIndex(n=>n[0]=='annotators')+1,0,['queue','⏭',{toString:()=>'Skipped & Rejected'+(QC?` (${QC})`:'')}]);
NAV.reviewer.splice(2,0,['fixes','🛠',{toString:()=>'Data to fix'+(FXC?` (${FXC})`:'')}]);PARENT.fixitem='fixes';
var Q={items:[],total:0,counts:{},projects:[],annotators:[],reviewers:[]},QF={project:'',reason:''},QS=new Set(),QT='',QA=0,QR='';
async function loadQueue(){Q=await api('/api/queue/?'+new URLSearchParams(QF));Q.items.forEach(x=>{x.annotator=esc(x.annotator);x.project=esc(x.project)});Q.annotators.forEach(a=>a.name=esc(a.name));Q.reviewers.forEach(r=>r.name=esc(r.name));QS=new Set([...QS].filter(id=>Q.items.some(x=>x.aid==id)))}
async function qReload(){try{await loadQueue();render()}catch(e){toast(e.message)}}
const pcs=v=>v==null?'<span class="b gr">–</span>':`<span class="b ${sc(v)}">${v}%</span>`;
function qUpd(){const e=$('#qpanel');if(e)e.innerHTML=qPanel()}
function qTog(id,on){on?QS.add(id):QS.delete(id);qUpd()}
function qAll(on){QS=new Set(on?Q.items.map(x=>x.aid):[]);document.querySelectorAll('.qk').forEach(c=>c.checked=on);qUpd()}
function qTarget(t){QT=t;qUpd()}
function qPanel(){const n=QS.size;if(!n)return `<h2>Decision</h2><p class="lg" style="margin:0">Select one or more items above, then choose who handles them.</p>`;
  const ready=QT=='reviewer'||(QT=='annotator'&&QA);
  const rv=`<label>Reviewer</label><select onchange="QR=this.value"><option value="">The usual reviewer of each item's annotator</option>${Q.reviewers.map(r=>`<option value="${r.id}" ${QR==r.id?'selected':''}>${r.name}</option>`).join('')}</select><p class="lg">The reviewer annotates / corrects these items himself: they appear in his “Data to fix” bar, and are validated once he submits them.</p>`;
  const an=`<p class="lg" style="margin:0 0 8px">One score per person, computed over all his previous projects (golden accuracy + reviewer validation rate). Click a row to choose. Rejected annotators are not listed.</p><div style="max-height:300px;overflow:auto">${table(['','Annotator','Global score','Golden','Review','Projects','Items done'],Q.annotators.map(a=>[QA==a.id?'●':'○',`<b>${a.name}</b>`,a.final==null?'<span class="b gr">New</span>':pcs(a.final),pcs(a.gold),pcs(a.review),a.projects,fmt(a.done)]),i=>`QA=${Q.annotators[i].id};qUpd()`)}</div><p class="lg">An annotator who is not in the project yet joins it automatically.</p>`;
  return `<h2>Send ${n} selected item(s) to…</h2><div class="row"><button class="btn ${QT=='reviewer'?'p':''}" onclick="qTarget('reviewer')">Reviewer</button><button class="btn ${QT=='annotator'?'p':''}" onclick="qTarget('annotator')">Annotator</button></div>${QT=='reviewer'?rv:QT=='annotator'?an:'<p class="lg">Choose a reviewer or an annotator.</p>'}<div class="row sp" style="margin-top:14px"><button class="btn" onclick="qAll(false)">Clear selection</button><button class="btn p" ${ready?'':'disabled'} onclick="qApply()">Apply</button></div>`}
async function qApply(){const b={ids:[...QS],target:QT};if(QT=='annotator'){if(!QA)return toast('Choose an annotator');b.annotator=QA}else b.reviewer=QR?+QR:null;
  try{const d=await api('/api/queue/dispatch/',b);toast(d.message);QS.clear();QA=0;await refresh();await loadQueue();render()}catch(e){toast(e.message)}}
V.queue=()=>{const C=Q.counts||{};
return `<h1>Skipped & Rejected</h1><p class="sub">Data skipped by annotators or not validated by a reviewer. Decide who handles each one: a reviewer, or an annotator with a good score.</p>
<div class="g g3">${kpi('WAITING',C.all||0)}${kpi('SKIPPED',C.skipped||0)}${kpi('NOT VALIDATED',C.rejected||0)}</div>
<div class="row"><b>Project</b><select onchange="QF.project=this.value;qReload()"><option value="">All projects</option>${Q.projects.filter(p=>p.count).map(p=>`<option value="${p.id}" ${QF.project==p.id?'selected':''}>${esc(p.name)} (${p.count})</option>`).join('')}</select></div>
<div class="tabs">${[['','All',C.all],['skipped','Skipped',C.skipped],['rejected','Not validated',C.rejected]].map(t=>`<button class="${QF.reason==t[0]?'on':''}" onclick="QF.reason='${t[0]}';qReload()">${t[1]} ${t[2]||0}</button>`).join('')}</div>
${Q.items.length?`<div class="c" style="margin-bottom:16px">${table([`<input type="checkbox" onchange="qAll(this.checked)" aria-label="Select all">`,'Data','Project','Reason','Current annotator','History','Reviewer comment'],Q.items.map(x=>[`<input type="checkbox" class="qk" ${QS.has(x.aid)?'checked':''} onchange="qTog(${x.aid},this.checked)">`,`<div style="width:150px;white-space:normal">${thumb({kind:x.kind,text:x.text,url:x.turl,w:x.w,h:x.h,boxes:x.boxes})}</div><div class="lg">${esc(x.code)}</div>`,x.project,x.reason=='rejected'?'<span class="b er">Not validated</span>':'<span class="b wa">Skipped</span>',x.annotator,x.reason=='rejected'?`${x.attempts} attempt(s)`:`${x.skips} skip(s)`,`<span style="white-space:normal">${esc(x.comment)||'–'}</span>`]))}${Q.total>Q.items.length?`<p class="lg">Showing the first ${Q.items.length} of ${Q.total}.</p>`:''}</div><div class="c f" id="qpanel">${qPanel()}</div>`:'<div class="c"><div class="em">Nothing is waiting for your decision.</div></div>'}`};

/* ----- reviewer : vue d'une data (texte ou image) + barre « Data to fix » ----- */
V.reviewimg=()=>{const L=imgs(selRevP),i=arg||0,x=L[i],cur=RS[x.id]||{},tx=x.kind=='text';
return `<p><a onclick="go('review')">← ${PR[selRevP][0]}</a></p><div class="row sp"><h1>${x.id}</h1><span class="lg">Item ${i+1} of ${L.length}</span></div>
<div class="g g21"><div class="c"><h2>Annotator result</h2>${tx?`<div class="txc full">${textHtml(x.text,x.boxes,x.golden)}</div>`:thumb(x.seed)}<p class="lg">Annotated by <b>${x.by}</b> · ${tx?'colored highlights: annotator · dashed outline: golden standard':'solid boxes: annotator · dashed boxes: golden standard'} · keys: G good, B not good, ← → navigate</p></div>
<div class="c f"><h2>Your review</h2><p class="lg" style="margin-top:0">Is this annotation correct?</p><div class="row"><button class="btn ok" onclick="saveRev(${i},'good')">${CK}Good</button><button class="btn er" onclick="saveRev(${i},'bad')">${XX}Not good</button></div>${cur.v?`<p>Current decision: ${st(cur.v=='good'?'Good':'Not good')}</p>`:''}<label>Comment</label><textarea id="rc" rows="5" placeholder="Add a comment for the annotator…">${cur.c||''}</textarea><div class="row sp" style="margin-top:12px"><button class="btn" ${i==0?'disabled':''} onclick="go('reviewimg',${i-1})">← Previous</button><button class="btn" ${i==L.length-1?'disabled':''} onclick="go('reviewimg',${i+1})">Next →</button></div></div></div>`};
V.fixes=()=>{const ks=Object.keys(FX).filter(i=>FX[i].length);
return `<h1>Data to fix</h1><p class="sub">Data the admin sent to you: skipped by an annotator or not validated. Open one, annotate or correct it, then submit: it is validated right away.</p>
${ks.length?ks.map(i=>`<div class="c" style="margin-bottom:16px"><div class="row sp"><h2 style="margin:0">${PR[i][0]} ${typeB(i)}</h2><span class="lg">${FX[i].length} item(s) to fix</span></div><div class="thumbs">${FX[i].map((x,k)=>`<div class="th" onclick="openFix(${i},${k})">${thumb({kind:x.kind,text:x.text,url:x.turl,w:x.w,h:x.h,boxes:x.boxes})}<div class="lg"><b>${esc(x.code)}</b>${x.reason=='rejected'?'<span class="b er">Not validated</span>':'<span class="b wa">Skipped</span>'}</div><div class="lg" style="margin-top:2px"><span>${x.by}</span></div></div>`).join('')}</div></div>`).join(''):'<div class="c"><div class="em">Nothing to fix right now.</div></div>'}`};
function openFix(i,k){const x=FX[i][k];CUR={id:x.aid,kind:x.kind,task:x.task,code:x.code,url:x.url,w:x.w,h:x.h,text:x.text,rework:false,readonly:false,comment:'',boxes:x.boxes};BOXES=(x.boxes||[]).map(b=>({...b}));SEL=-1;ZM=1;T0=Date.now();FXI={p:+i,k};_go('fixitem',+i)}
V.fixitem=()=>{const i=arg,p=PR[i],L=FX[i]||[],x=L[FXI&&FXI.k];if(!x||!CUR)return `<p><a onclick="go('fixes')">← Data to fix</a></p><div class="c"><div class="em">Nothing to fix.</div></div>`;
  const note=x.reason=='rejected'?`<span class="b er">Not validated</span> Reviewer's comment: ${esc(x.comment)||'–'} (annotator: ${x.by})`:`<span class="b wa">Skipped</span> by ${x.by}: nobody has annotated it yet.`;
  return `<p><a onclick="go('fixes')">← Data to fix</a></p><div class="row sp"><h1>${p[0]} ${typeB(i)}</h1><span class="lg">${esc(CUR.code)} · ${FXI.k+1} of ${L.length}</span></div><div class="c" style="margin-bottom:16px">${note}</div>${CUR.task=='classify'?classifyEditor(i,'fix'):dtOf(i)=='text'?textEditor(i,'fix'):imageEditor(i,'fix')}`};
async function submitFix(i){if(!CUR)return;try{if(!chk())return;await api(`/api/assignments/${CUR.id}/fix/`,{boxes:BOXES,seconds:Math.round((Date.now()-T0)/1000)});toast('Fixed and validated.');await refresh();if((FX[i]||[]).length)openFix(i,0);else go('fixes')}catch(e){toast(e.message)}}

/* ----- démarrage : session existante ou page de connexion ----- */
setTimeout(async()=>{try{await refresh();_go('dash')}catch(e){render()}},0);  // après le chargement de toutes les couches (v8)

/* ----- skip : fichier CSV pour l'admin et le reviewer ; le reviewer peut prendre la data et l'annoter lui-même ----- */
const skFile=`<a class="btn" href="/api/skipped/file/" download>⬇ Skipped items file (CSV)</a>`;
async function takeItem(aid){try{await api(`/api/assignments/${aid}/take/`,{});toast('Item added to your Data to fix.');await refresh();render()}catch(e){toast(e.message)}}
const skippedBox=()=>{const ks=Object.keys(SKO).filter(i=>(SKO[i]||[]).length);
  return `<div class="row sp" style="margin:0 0 12px"><span class="lg">Items your annotators found difficult and skipped. Take one to annotate it yourself.</span>${skFile}</div>`+(ks.length?ks.map(i=>`<div class="c" style="margin-bottom:16px"><div class="row sp"><h2 style="margin:0">${PR[i][0]} ${typeB(i)}</h2><span class="lg">${SKO[i].length} skipped item(s)</span></div><div class="thumbs">${SKO[i].map(x=>`<div class="th">${thumb({kind:x.kind,text:x.text,url:x.turl,w:x.w,h:x.h,boxes:[]})}<div class="lg"><b>${esc(x.code)}</b> <span class="b wa">Skipped</span></div><div class="lg" style="margin-top:2px">${esc(x.by)} · ${x.skips}×</div><button class="btn p" style="width:100%;margin-top:6px" onclick="takeItem(${x.aid})">Take it</button></div>`).join('')}</div></div>`).join(''):'')};
{const _f=V.fixes;V.fixes=()=>skippedBox()+_f()}
{const _q=V.queue;V.queue=()=>`<div class="row" style="justify-content:flex-end;margin-bottom:8px">${skFile}</div>`+_q()}
