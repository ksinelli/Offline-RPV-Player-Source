"""Recording-scoped presentation evidence, never a generic body/hue filter."""
import collections, hashlib, json
from pathlib import Path

CLIP_SHA = '55233a7048b36b3eb87c3b2a1a4b9084e3c2c3e49b932b83cbb0a20b632c1371'
GARBAGE = {38689:'Garbage Man',38697:'Hornets Garbage',38675:'Serpents Garbage',38703:'Garbage Man'}

def audit(clip):
    states=collections.defaultdict(list);labels=collections.defaultdict(list);spell=collections.Counter()
    for e in clip['events']:
        for m in e['mobiles_upsert']:
            if m['serial'] in GARBAGE:states[m['serial']].append((e['time_ms'],m))
        m=e.get('recorded_message',{})
        if m.get('type')==10:
            spell[m.get('text','<localized>')]+=1
        if m.get('serial') in GARBAGE and m.get('type')==6:
            if m.get('graphic')!=777 or m.get('name')!=GARBAGE[m['serial']] or m.get('text')!=m.get('name'):
                raise ValueError('Unexpected garbage identity label')
            labels[m['serial']].append(dict(index=e['index'],time_ms=e['time_ms'],name=m['name'],raw_hex=m['raw_hex']))
    out=[]
    for serial,name in sorted(GARBAGE.items()):
        rows=states[serial]
        if not rows or not labels[serial]:raise ValueError('Missing identity evidence')
        if any((m['body'],m['flags'],set(m['equipment']))!=(777,8,{'21'}) for _,m in rows):raise ValueError('Identity profile changed')
        out.append(dict(serial=serial,name=name,body=777,flags=8,observations=len(rows),first_ms=rows[0][0],last_ms=rows[-1][0],bounds={k:[min(m[k] for _,m in rows),max(m[k] for _,m in rows)] for k in 'xyz'},labels=labels[serial]))
    return dict(garbage_entities=out,total_labels=sum(map(len,labels.values())),spell_messages=sum(spell.values()),spell_text=dict(spell),visibility_source='user firsthand account; recorded identity labels; not an inferred hidden bit',spell_policy='recorded literal or localized text, no translation')

def rebind_observed_track(old_bytes,new_bytes,track_bytes):
    """The v106 sparse track was bound to v105 before v108 added text/status.
    Verify those are the only differences before reusing any observed phase.
    No new samples, offsets or times are produced.
    """
    from rpv_status_text_v108 import verify
    old,new,track=map(json.loads,(old_bytes,new_bytes,track_bytes))
    if track['clip_sha256']!=hashlib.sha256(old_bytes).hexdigest() or track['duration_ms']!=old['end_ms']:
        raise ValueError('Wrong original observed track binding')
    if hashlib.sha256(new_bytes).hexdigest()!=CLIP_SHA:
        raise ValueError('Wrong new feed')
    verify(old,new)
    track['clip_sha256']=CLIP_SHA
    return track

if __name__=='__main__':
    root=Path(__file__).resolve().parents[1];p=root/'analysis/movement_reconstruction_v108/clip_status_text.json';b=p.read_bytes()
    if hashlib.sha256(b).hexdigest()!=CLIP_SHA:raise ValueError('Wrong recording feed')
    report=audit(json.loads(b)); report['clip_sha256']=CLIP_SHA
    (root/'analysis/movement_reconstruction_v109/report.json').write_text(json.dumps(report,indent=2)+'\n')
    a=root/'analysis'; old=a/'movement_reconstruction_v105/clip_corpses.json'; phase=a/'movement_reconstruction_v106/observed_midpoints.json'
    track=rebind_observed_track(old.read_bytes(),b,phase.read_bytes()); out=a/'movement_reconstruction_v109/observed_midpoints.json'
    out.write_text(json.dumps(track,indent=2)+'\n'); print('Rebound track:',hashlib.sha256(out.read_bytes()).hexdigest())
    print('Label count:',report['total_labels'],'spell count:',report['spell_messages'])
    for e in report['garbage_entities']: print(e['serial'],e['name'],e['observations'],e['bounds'])
