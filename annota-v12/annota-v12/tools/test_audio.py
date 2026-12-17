# Tests audio Annota : import, permissions, transcription, segments, diarisation simulée.
# Usage : migrate + seed_demo + PYTHONPATH=. python tools/test_audio.py
import io, json, os, wave, django
os.environ['DJANGO_SETTINGS_MODULE'] = 'annota.settings'
django.setup()
from django.test import Client
from django.core.cache import cache
from core.models import *

HOST='localhost'
def client(username,password):
    c=Client(HTTP_HOST=HOST); r=c.post('/api/login/',json.dumps({'username':username,'password':password}),content_type='application/json'); assert r.status_code==200,(r.status_code,r.content); return c
def post(c,url,data): return c.post(url,json.dumps(data),content_type='application/json')
def ok(v,msg):
    print(('  OK  ' if v else 'ÉCHEC ')+msg)
    if not v: raise SystemExit(1)

cache.clear(); admin=client('admin','admin123'); ann=client('ann1','demo1234'); rev=client('reviewer1','demo1234')
ids={u.username:u.id for u in User.objects.all()}
b=io.BytesIO()
with wave.open(b,'wb') as w:
    w.setnchannels(1); w.setsampwidth(2); w.setframerate(8000); w.writeframes(b'\0\0'*8000)
b.seek(0); b.name='call.wav'
project=admin.post('/api/projects/',{'name':'Audio Test','data_type':'audio','task':'transcribe','labels':'[]','annotators':[ids['ann1']],'reviewers':[ids['reviewer1']]})
ok(project.status_code==200,'création projet audio'); p=Project.objects.get(name='Audio Test')
r=admin.post(f'/api/projects/{p.id}/images/',{'images':[b]}); ok(r.status_code==200,'import WAV individuel'); stats=r.json()['stats']; ok(stats['added']==1,'WAV ajouté avec métadonnées')
admin.post(f'/api/projects/{p.id}/distribute/',{})
a=Assignment.objects.filter(image__project=p).first(); ok(a is not None,'audio attribué')
r=ann.get(f'/api/assignments/{a.id}/audio/'); ok(r.status_code==200 and r.json()['duration']==1.0,'API privée audio avec durée')
ok(admin.get(r.json()['url']).status_code==200,'admin peut lire le fichier privé')
ok(Client(HTTP_HOST=HOST).get(r.json()['url']).status_code==401,'anonyme ne peut pas lire le fichier')
job=post(ann,f'/api/assignments/{a.id}/audio/transcribe/',{'language':'fr'}); ok(job.status_code==200,'job Whisper créé sans blocage HTTP'); jobobj=TranscriptionJob.objects.get(pk=job.json()['id']); ok(jobobj.status=='queued','job reste asynchrone')
job2=post(ann,f'/api/assignments/{a.id}/audio/transcribe/',{'language':'fr'}); ok(job2.status_code==200 and job2.json()['queued']==False,'double transcription évitée')
r=post(ann,f'/api/assignments/{a.id}/audio/speakers/',{'name':'Speaker 1'}); ok(r.status_code==200,'création locuteur'); sid=r.json()['id']
r=post(ann,f'/api/assignments/{a.id}/audio/save/',{'language':'fr','corrected_text':'Bonjour, correction humaine.','segments':[{'start':0,'end':0.5,'text':'Bonjour','speaker_id':sid,'validated':True},{'start':0.5,'end':1,'text':'correction humaine','speaker_id':sid,'validated':False}]})
ok(r.status_code==200,'segments audio sauvegardés'); ok(AudioSegment.objects.filter(transcription__audio=a.image.audio).count()==2,'deux segments persistés')
t=AudioTranscription.objects.get(audio=a.image.audio); ok(t.corrected_text=='Bonjour, correction humaine.','texte corrigé conservé')
post(ann,f'/api/assignments/{a.id}/audio/save/',{'segments':[{'start':0,'end':2,'text':'hors durée','speaker_id':sid}]}); ok(AudioSegment.objects.filter(transcription=t).count()==2,'segment hors durée refusé')
post(ann,f'/api/assignments/{a.id}/audio/save/',{'segments':[{'start':0.8,'end':0.2,'text':'ordre invalide','speaker_id':sid}]}); ok(AudioSegment.objects.filter(transcription=t).count()==2,'temps incohérents refusés')
print('Tous les tests audio passent.')
