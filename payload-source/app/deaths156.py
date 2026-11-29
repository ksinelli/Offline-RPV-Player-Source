"""Conservative remote death visibility correction. No invented ghost/body data."""
import hashlib,json
from pathlib import Path
from collections import defaultdict
REVISION=156
LIVING={400,401}

def pose(m):return tuple(m[k] for k in ('body','x','y','z'))

def annotate(boot,clip,raw):
    events=clip['events'];player=boot['world']['player_serial']
    if clip['initial_packet_index']!=0 or len(events)!=len(raw):raise ValueError('Death feed identity mismatch')
    mobs={m['serial']:m for m in boot['world']['mobiles']};items={a['serial']:a for a in boot['world']['items']}
    births={};hits={};pending={};proposals=[];existing=defaultdict(list);hidden={}
    for i,(e,(op,t,b)) in enumerate(zip(events,raw)):
        if (e['index'],e['time_ms'],e['packet_id'])!=(i,t,op):raise ValueError('Death packet identity mismatch')
        d=e.get('visibility_v146',{})
        for s in d.get('show',()):
            if s not in hidden:raise ValueError('Unbalanced existing visibility')
            existing[s].append((hidden.pop(s),i))
        for s in d.get('hide',()):
            if s in hidden or s==player:raise ValueError('Invalid existing hide')
            hidden[s]=i
        # Exact raw server health update, not an inferred health value.
        if op==0xa1 and len(b)==9:
            s=int.from_bytes(b[1:5],'big');maximum=int.from_bytes(b[5:7],'big');current=int.from_bytes(b[7:9],'big')
            if maximum:
                hits[s]=(current,t)
                if current>0:pending.pop(s,None)
        if op==0x11:
            st=e.get('recorded_status',{});s=st.get('serial');h=st.get('hits');mx=st.get('hits_max')
            if isinstance(h,int) and isinstance(mx,int) and mx>0:
                hits[s]=(h,t)
                if h>0:pending.pop(s,None)
        # A new pose, activity or full introduction after a corpse disappears is
        # evidence against automatically hiding this mobile. Before disappearance,
        # allow only the same living body/XYZ in the death batch.
        for m in e['mobiles_upsert']:
            s=m['serial'];p=pending.get(s)
            if p and ('start_index' in p or op==0x78 or pose(m)!=p['pose'] or t!=p['death_ms']):pending.pop(s,None)
            mobs[s]=m
        if op==0x6e and len(b)>=5:pending.pop(int.from_bytes(b[1:5],'big'),None)
        for s in e['mobiles_remove']:
            p=pending.pop(s,None)
            if p and 'start_index' in p and op==0x1d and len(b)==5 and int.from_bytes(b[1:5],'big')==s and t-p['start_ms']>=500:
                proposals.append(dict(p,end_index=i,end_ms=t))
            mobs.pop(s,None);hits.pop(s,None)
        for s in e['items_remove']:
            old=items.pop(s,None);births.pop(s,None)
            for mob,p in list(pending.items()):
                if s!=p['corpse_serial']:continue
                if 'start_index' not in p and old and op==0x1d and len(b)==5 and int.from_bytes(b[1:5],'big')==s and 0<=t-p['death_ms']<=100:
                    p.update(start_index=i,start_ms=t)
                else:pending.pop(mob,None)
        for a in e['items_upsert']:
            s=a['serial'];old=items.get(s);items[s]=a
            if a['art']==0x2006 and a['parent']==0:
                if not old or old['art']!=0x2006:births[s]=t
            else:births.pop(s,None)
            # Reappearance or reuse of the corpse invalidates the candidate.
            for mob,p in list(pending.items()):
                if p['corpse_serial']==s:pending.pop(mob,None)
        if op==0xaf and len(b)==13:
            s=int.from_bytes(b[1:5],'big');cs=int.from_bytes(b[5:9],'big');pending.pop(s,None)
            m=mobs.get(s);a=items.get(cs);h=hits.get(s)
            if s==player or not m or m['body'] not in LIVING or not a or a['art']!=0x2006 or a['parent']!=0 or a['amount']!=m['body']:continue
            if tuple(a[k] for k in 'xyz')!=tuple(m[k] for k in 'xyz') or not h or h[0]!=0 or not 0<=t-h[1]<=2000 or not 0<=t-births.get(cs,-100000)<=100:continue
            pending[s]=dict(serial=s,corpse_serial=cs,death_index=i,death_ms=t,pose=pose(m))
    if hidden:raise ValueError('Unclosed existing visibility')
    accepted=[]
    for p in proposals:
        s,a,b=p['serial'],p['start_index'],p['end_index']
        if any(a<=end and start<=b for start,end in existing[s]):continue
        for idx,key in ((a,'hide'),(b,'show')):
            events[idx].setdefault('visibility_v146',dict(hide=[],show=[]))[key].append(s)
        existing[s].append((a,b));accepted.append(p)
    return accepted

def refine(path,folder,report,progress):
    from rpv_inspector import inspect,parse_events
    from rpv_classicuo_feed_v55 import encode_line
    from rpv_classicuo_full_v148 import MAX_CLIP_BYTES
    sha=lambda data:hashlib.sha256(data).hexdigest()
    path=Path(path);folder=Path(folder);progress('Checking remote death visibility…')
    if sha(path.read_bytes())!=report['recording_sha256']:raise ValueError('Original recording changed')
    info=inspect(path);parsed=parse_events(info)
    if not info['md5_valid'] or not parsed['complete'] or parsed['error']:raise ValueError('Invalid RPV stream')
    raw=info['raw'];rows=[]
    for p in parsed['events']:
        o=p['raw_offset'];b=raw[o:o+p['packet_size']];rows.append((b[0],p['time_ms'],b))
    if len(rows)!=report['packet_count']:raise ValueError('Death packet count mismatch')
    cp=folder/'clip.json';data=cp.read_bytes();bd=(folder/'bootstrap.json').read_bytes()
    if sha(data)!=report['clip_sha256'] or sha(bd)!=report['bootstrap_sha256']:raise ValueError('Prepared checksum mismatch')
    clip=json.loads(data);boot=json.loads(bd);del data,bd
    accepted=annotate(boot,clip,rows)
    report=dict(report,death_revision=REVISION,remote_death_visibility_spans=accepted)
    if sha(path.read_bytes())!=report['recording_sha256']:raise ValueError('Original recording changed during audit')
    if accepted:
        data=encode_line(clip)
        if len(data)>MAX_CLIP_BYTES:raise ValueError('Refined clip exceeds renderer limit')
        cp.write_bytes(data);report['clip_sha256']=sha(data)
    (folder/'prepared.json').write_bytes(encode_line(report));return report
