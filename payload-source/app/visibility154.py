"""Conservative remote reintroduction visibility annotations (never change XYZ)."""
from collections import defaultdict
from pathlib import Path
import hashlib,json,shutil,tempfile,uuid

REVISION=154

def distance(a,b):return max(abs(a[0]-b[0]),abs(a[1]-b[1]))

def candidates(player,initial,events):
    # Require an absolute local pose (not pathfinder or reconstructed local XY),
    # a margin beyond the empirically observed 18-tile update range, a new
    # full remote introduction with a substantially different XY, and silence.
    last={s:(q,0,None) for s,q in initial.items() if s!=player}; result=[]
    for e in events:
        i,t,op=e['index'],e['time_ms'],e['op']
        for s in e.get('activity',()):
            if s in last:
                q,tm,_=last[s];last[s]=(q,tm,None)
        if op==0x1d:last.pop(e.get('serial'),None)
        if op not in (0x20,0x77,0x78):continue
        s,q=e['serial'],e['xyz']
        if s==player:
            for k,(old,tm,far) in last.items():
                d=distance(q,old)
                if far is None and d>=24:
                    last[k]=(old,tm,dict(index=i,time_ms=t,local_xyz=list(q),distance=d))
            continue
        prior=last.get(s)
        if prior and op==0x78:
            old,tm,far=prior
            if far is not None and i>far['index'] and t-tm>=2000 and t-far['time_ms']>=500 and distance(old,q)>=8:
                result.append(dict(serial=s,start_index=far['index'],end_index=i,start_ms=far['time_ms'],end_ms=t,last_pose_ms=tm,from_xyz=list(old),to_xyz=list(q),distance=far['distance'],local_xyz=far['local_xyz']))
        last[s]=(q,t,None)
    return result

def raw_candidates(path):
    from rpv_inspector import inspect,parse_events
    from offline_rpv import read_snapshot
    from rpv_movement_reconstruction_v71 import position
    from rpv_native_effects_v102 import OPCODES,decode as effect
    from rpv_status_text_v108 import OPS,decode as text
    info=inspect(path);stream=parse_events(info)
    if not info['md5_valid'] or not stream['complete'] or stream['error']:raise ValueError('Cannot audit invalid RPV')
    player,mobiles,_=read_snapshot(info['world']);raw=info['raw'];rows=[]
    for i,e in enumerate(stream['events']):
        o=e['raw_offset'];b=raw[o:o+e['packet_size']];op=b[0];r=dict(index=i,time_ms=e['time_ms'],op=op)
        if op in (0x20,0x77,0x78):
            a=position(b)
            if a is None:raise ValueError('Unsupported position format')
            r.update(serial=a[0],xyz=a[1])
        elif op==0x1d:r['serial']=int.from_bytes(b[1:5],'big')
        elif op==0x6e:r['activity']=[int.from_bytes(b[1:5],'big')]
        elif op in OPCODES:
            d=effect(b);r['activity']=[d.get('source_serial'),d.get('target_serial')]
        elif op in OPS and op!=0x11:
            _,d=text(b);r['activity']=[d.get('serial')]
        rows.append(r)
    return player,rows,candidates(player,{s:(m.x,m.y,m.z) for s,m in mobiles.items()},rows)

def annotate(clip,player,raw,proposals):
    events=clip['events'];existing=defaultdict(list);active={}
    if clip['initial_packet_index']!=0 or len(events)!=len(raw):raise ValueError('Visibility feed identity mismatch')
    for i,(e,r) in enumerate(zip(events,raw)):
        if (e['index'],e['time_ms'],e['packet_id'])!=(i,r['time_ms'],r['op']):raise ValueError('Visibility packet identity mismatch')
        d=e.get('visibility_v146',{})
        for s in d.get('show',()):
            if s not in active:raise ValueError('Unbalanced existing visibility show')
            existing[s].append((active.pop(s),i))
        for s in d.get('hide',()):
            if s in active or s==player:raise ValueError('Invalid existing visibility hide')
            active[s]=i
    if active:raise ValueError('Unclosed existing visibility interval')
    accepted=[]
    for p in proposals:
        s,a,b=p['serial'],p['start_index'],p['end_index']
        if s==player or not 0<=a<b<len(events):raise ValueError('Invalid proposal')
        if any(a<=end and start<=b for start,end in existing[s]):continue
        if not any(m['serial']==s and [m[k] for k in 'xyz']==p['to_xyz'] for m in events[b]['mobiles_upsert']):continue
        # No removal, new pose or existing hide/show is crossed.
        if any(s in e.get('mobiles_remove',()) or (e['packet_id'] in (0x20,0x77,0x78) and any(m['serial']==s for m in e.get('mobiles_upsert',()))) for e in events[a:b]):continue
        for idx,key in ((a,'hide'),(b,'show')):
            d=events[idx].setdefault('visibility_v146',dict(hide=[],show=[]));d[key].append(s)
        existing[s].append((a,b));accepted.append(p)
    return accepted

def refine(path,folder,report,progress):
    """Only mutate a fresh private staging directory, never the original or old cache."""
    from rpv_classicuo_feed_v55 import encode_line
    from rpv_classicuo_full_v148 import MAX_CLIP_BYTES
    progress('Checking remote-character visibility…')
    if hashlib.sha256(Path(path).read_bytes()).hexdigest()!=report['recording_sha256']:raise ValueError('Original RPV changed')
    player,rows,proposals=raw_candidates(path)
    if len(rows)!=report['packet_count']:raise ValueError('Visibility packet count mismatch')
    clip_path=folder/'clip.json';before=clip_path.read_bytes()
    if hashlib.sha256(before).hexdigest()!=report['clip_sha256']:raise ValueError('Visibility clip checksum mismatch')
    clip=json.loads(before);del before
    accepted=annotate(clip,player,rows,proposals)
    report=dict(report,visibility_revision=REVISION,remote_reintroduction_spans=accepted)
    if hashlib.sha256(Path(path).read_bytes()).hexdigest()!=report['recording_sha256']:raise ValueError('Original RPV changed during visibility audit')
    if accepted:
        data=encode_line(clip)
        if len(data)>MAX_CLIP_BYTES:raise ValueError('Refined clip exceeds renderer capacity')
        clip_path.write_bytes(data);report['clip_sha256']=hashlib.sha256(data).hexdigest()
    (folder/'prepared.json').write_bytes(encode_line(report))
    return report
