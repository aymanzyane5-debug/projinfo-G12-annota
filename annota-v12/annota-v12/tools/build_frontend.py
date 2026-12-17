"""Génère core/frontend/app.html à partir de la maquette d'origine (frontend_src/) : le design n'est pas modifié,
seules les données et actions fictives sont branchées sur l'API Django (tools/annota-api.js)."""
import re
from pathlib import Path

root = Path(__file__).resolve().parent.parent
src = (root / "frontend_src" / "annota-maquette-design-v2.html").read_text(encoding="utf-8")
api_js = (root / "tools" / "annota-api.js").read_text(encoding="utf-8")
v8_js = (root / "tools" / "annota-v8.js").read_text(encoding="utf-8")  # v8 : nouveaux types, modes, suivi

R = [  # (ancien, nouveau, occurrences attendues)
 ("function thumb(seed,cls='',extra=''){", "function thumb(seed,cls='',extra=''){if(seed&&typeof seed=='object')return realThumb(seed,cls);", 1),
 ("{admin:'Admin Chairi',reviewer:'Sarah Berrada',annotator:'Ahmed Hamdi'}[role]", "ME.full", 2),
 ('<span class="dot">3</span>', '${NOTIFS.some(n=>!n[2])?`<span class="dot">${NOTIFS.filter(n=>!n[2]).length}</span>`:\'\'}', 1),
 ("Good morning, Admin", "Good morning, ${ME.first}", 1),
 ("Good morning, Ahmed", "Good morning, ${ME.first}", 1),
 ("'+8.4% vs last month'", "''", 1),
 ("kpi('ANNOTATED TODAY',42,'+8 vs yesterday')", "kpi('ANNOTATED TODAY',TODAY,'')", 1),
 ("TM[i]['Ahmed Hamdi']", "(TM[i]||{})[ME.name]", 1),
 ("const me='Ahmed Hamdi',d=DEC[me]", "const me=ME.name,d=DEC[me]", 1),
 ('<input value="${role}@annota.io">', '<input id="pf-e" value="${ME.email}">', 1),
 ('<input value="+212 6 12 34 56 78">', '<input id="pf-p" value="${ME.phone||\'\'}">', 1),
 ("onclick=\"toast('Profile updated')\"", 'onclick="saveProfile()"', 1),
 ("onclick=\"toast('Password change email sent')\"", 'onclick="pwModal()"', 1),
 ("onclick=\"confirmM('Log out everywhere?','All active sessions will be closed.','Logged out from all devices','er')\"", 'onclick="allOut()"', 1),
 ("onclick=\"toast('All marked as read')\"", 'onclick="markRead()"', 1),
 ('<input value="admin@annota.io">', '<input id="lg-u" placeholder="Username or email" autocomplete="username">', 1),
 ('<input type="password" value="••••••••">', '<input id="lg-p" type="password" placeholder="••••••••" autocomplete="current-password" onkeydown="if(event.key==\'Enter\')login()">', 1),
 ('<label>Demo role</label><select id="lr"><option value="admin">Administrator</option><option value="reviewer">Reviewer</option><option value="annotator">Annotator</option></select>', '', 1),
 ("toast('Reset link sent to your email')", "toast('Please contact your administrator to reset your password')", 1),
 ("onclick=\"closeM();go('login');toast('You have been signed out.')\"", 'onclick="closeM();doLogout()"', 1),
 ('selRevP,[0,1,2])', 'selRevP,PR.map((_,i)=>i))', 1),
 ('Annotated by <b>${x.by}</b></p>', 'Annotated by <b>${x.by}</b> · solid boxes: annotator · dashed boxes: golden standard · keys: G good, B not good, ← → navigate</p>', 1),
 # ids plutôt que noms dans les boutons de décision (noms avec apostrophe)
 ("onclick=\"setDec('${a}','valid')\"", 'onclick="setDec(${AID[a]},\'valid\')"', 1),
 ("onclick=\"setDec('${a}','rejected')\"", 'onclick="setDec(${AID[a]},\'rejected\')"', 1),
]
for old, new, n in R:
    assert src.count(old) == n, (src.count(old), old[:70])
    src = src.replace(old, new)
src, k1 = re.subn(r"const imgs=p=>Array\.from\(.*?\n", "var imgs=p=>(RV[p]||[]);\n", src)
src, k2 = re.subn(r"N=\{admin:\[\[.*?\}\[role\]\.filter\(", "N=NOTIFS.filter(", src, flags=re.S)
assert (k1, k2) == (1, 1), (k1, k2)
tail = "render();\n</script>"
assert src.count(tail) == 1
src = src.replace(tail, api_js + "\n" + v8_js + "\n</script>")
(root / "core" / "frontend" / "app.html").write_text(src, encoding="utf-8")
print("app.html généré :", len(src), "octets")
