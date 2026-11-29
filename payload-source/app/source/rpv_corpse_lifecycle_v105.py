"""Packet-world corpse lifecycle and render links. No decay timer or CTF assumption.
An observed removal may mean out-of-range, not actual server destruction.
"""
import argparse, copy, hashlib, json
from collections import Counter
from pathlib import Path
CORPSE=0x2006
BONES=range(0xECA,0xED3)
BACKPACK=21
KEY='corpse_layer_links'

def bind(clip,boot):
    active={i['serial']:i for i in boot['world']['items']}
    open_corpses={}; layers={}; bound={}; observations=[]; links=[]; missing=0
    def start(i,n,t):
        r=dict(serial=i['serial'],body=i['amount'],first_index=n,first_ms=t,origin='bootstrap' if n<0 else 'upsert')
        observations.append(r);open_corpses[i['serial']]=r
    def end(s,n,t,reason):
        r=open_corpses.pop(s,None);layers.pop(s,None)
        if r is not None:r.update(last_index=n,last_ms=t,observed_ms=t-r['first_ms'],end=reason)
    for i in active.values():
        if i['art']==CORPSE and i['parent']==0:start(i,-1,boot['time_ms'])
    for e in clip['events']:
        if KEY in e:raise ValueError('already enriched')
        n,t=e['index'],e['time_ms']; touched=set(); previously=bound.copy()
        for s in e['items_remove']:
            old=active.pop(s,None);end(s,n,t,'observed_remove')
            if old and old['parent'] in layers:layers[old['parent']].pop(s,None)
            # Explicit removal also invalidates pending references.
            for m in layers.values():m.pop(s,None)
        for i in e['items_upsert']:
            s=i['serial'];old=active.get(s);active[s]=i
            if s in open_corpses and (i['art']!=CORPSE or i['parent']!=0 or i['amount']!=open_corpses[s]['body']):
                end(s,n,t,'converted_to_bones' if i['art'] in BONES else 'changed_item')
            if i['art']==CORPSE and i['parent']==0 and s not in open_corpses:start(i,n,t)
            for cs,m in layers.items():
                if s in m:
                    if i['parent']!=cs:m.pop(s)
                    else:touched.add((cs,s))
            # Existing equipment links survive updates to the corpse itself.
            if s in layers:touched.update((s,x) for x in layers[s])
        if 'recorded_corpse_equipment' in e:
            p=e['recorded_corpse_equipment'];cs=p['corpse_serial']
            if cs in open_corpses:
                m=layers.setdefault(cs,{})
                for r in p['layers']:
                    s,l=r['serial'],r['layer']
                    if l==BACKPACK:continue
                    # Do not steal live items from another owner or invent an appearance.
                    if s in active and active[s]['parent']!=cs:missing+=1;continue
                    if s not in active:missing+=1
                    # Explicit replacement of the same equipment layer.
                    for old in [x for x,y in m.items() if y==l and x!=s]:m.pop(old)
                    m[s]=l;touched.add((cs,s))
        # Recompute only explicit live child bindings. A superseded layer is
        # cleared without removing the item or changing container ownership.
        bound={(cs,s):l for cs,m in layers.items() for s,l in m.items()
               if s in active and active[s]['parent']==cs}
        rows=[]
        for (cs,s),l in sorted(previously.items()):
            if (cs,s) not in bound and cs in open_corpses and s in active and active[s]['parent']==cs:
                rows.append(dict(corpse_serial=cs,serial=s,layer=l,op='clear'))
        for cs,s in sorted(touched | {pair for pair,l in bound.items() if previously.get(pair)!=l}):
            i=active.get(s);l=layers.get(cs,{}).get(s)
            if cs in open_corpses and i is not None and i['parent']==cs and l is not None:
                rows.append(dict(corpse_serial=cs,serial=s,layer=l,op='link'))
        if rows:e[KEY]=rows;links.extend(dict(index=n,time_ms=t,**r) for r in rows)
    for r in open_corpses.values():r.update(last_ms=clip['end_ms'],observed_ms=clip['end_ms']-r['first_ms'],end='recording_end_censored')
    return dict(observations=observations,links=links,unavailable_at_equipment=missing)

def verify(base,out):
    if {k:v for k,v in base.items() if k!='events'}!={k:v for k,v in out.items() if k!='events'} or len(base['events'])!=len(out['events']):raise ValueError('metadata changed')
    if any(a!={k:v for k,v in b.items() if k!=KEY} for a,b in zip(base['events'],out['events'])):raise ValueError('persistent delta changed')

def main():
    p=argparse.ArgumentParser();p.add_argument('base',type=Path);p.add_argument('bootstrap',type=Path);p.add_argument('out',type=Path);a=p.parse_args();a.out.mkdir(parents=True,exist_ok=True)
    base=json.loads(a.base.read_bytes());clip=copy.deepcopy(base);m=bind(clip,json.loads(a.bootstrap.read_bytes()));verify(base,clip)
    data=(json.dumps(clip,separators=(',',':'),sort_keys=True)+'\n').encode();(a.out/'clip_corpses.json').write_bytes(data);(a.out/'corpse_lifecycle.json').write_text(json.dumps(m,indent=2)+'\n')
    r=dict(packets=len(clip['events']),observed_corpses=len(m['observations']),end_reasons=dict(Counter(x['end'] for x in m['observations'])),observed_ms=[x['observed_ms'] for x in m['observations']],layer_links=len(m['links']),unavailable_at_equipment=m['unavailable_at_equipment'],clip_sha256=hashlib.sha256(data).hexdigest(),base_sha256=hashlib.sha256(a.base.read_bytes()).hexdigest());(a.out/'report.json').write_text(json.dumps(r,indent=2)+'\n');print(r)
if __name__=='__main__':main()
