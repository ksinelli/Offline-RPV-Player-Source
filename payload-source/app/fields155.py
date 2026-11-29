"""Recording-local upper-tail poison field lifetime evidence, presentation only.
Short explicit removals may be dispels or visibility departures. No external
shard duration, no deletion of permanent/colored art, no changed packet times.
"""
from collections import defaultdict
from bisect import bisect_left
from pathlib import Path
import hashlib,json,math
REVISION=155
POISON_ART={0x3915,0x3922}

def field_key(item):
    if item['art'] in POISON_ART and item['parent']==0 and item['hue']==0 and item.get('layer',0)==0:
        return tuple(item[k] for k in ('art','x','y','z'))
    return None

def lifetime_bound(samples):
    """Upper-tail cluster must include longest observed removal and multiple cohorts.
    Births spread over >=1s are a conservative proxy for independent casts.
    Never discard a long observed lifetime just to obtain a tighter cluster.
    """
    row=dict(explicit_removals=len(samples),cluster_count=0,cohorts=0)
    if not samples:return row
    maximum=max(age for age,born in samples)
    tail=[(age,born) for age,born in samples if age>=maximum-1000 and age>=1000]
    cohorts=[]
    for born in sorted({b for a,b in tail}):
        if not cohorts or born-cohorts[-1]>=1000:cohorts.append(born)
    row.update(max_observed_ms=maximum,cluster_count=len(tail),cohorts=len(cohorts))
    if len(tail)>=15 and len(cohorts)>=5 and len(tail)*5>=len(samples):
        # Round upward and leave an additional second of grace.
        row['bound_ms']=math.ceil(maximum/1000)*1000+1000
    return row

def annotate(boot,clip,raw_events):
    events=clip['events']; active={}; samples=[]
    if clip['initial_packet_index']!=0 or len(events)!=len(raw_events):raise ValueError('Field timeline identity mismatch')
    for item in boot['world']['items']:
        k=field_key(item)
        if k is not None:active[item['serial']]=(k,None,0)
    for i,(e,(op,t,explicit)) in enumerate(zip(events,raw_events)):
        if (e['index'],e['time_ms'],e['packet_id'])!=(i,t,op):raise ValueError('Field packet identity mismatch')
        # Train exclusively on real deletion packets, not any previously inferred removals.
        if explicit is not None:
            old=active.pop(explicit,None)
            if old is not None and old[1] is not None:samples.append((t-old[1],old[1]))
        for s in e['items_remove']:active.pop(s,None)
        for item in e['items_upsert']:
            s=item['serial']; k=field_key(item);old=active.get(s)
            if k is None:active.pop(s,None)
            elif old and old[0]==k:active[s]=(k,old[1],t)
            else:active[s]=(k,t,t)
    row=lifetime_bound(samples);row.update(unclosed=len(active),inferred_removals=0,withheld_late_refresh=0,initial_snapshot_removals=0)
    bound=row.get('bound_ms')
    if not bound:return row
    times=[e['time_ms'] for e in events]
    # Only terminal unclosed lifecycles; recorded removals and replacements remain untouched.
    for s,(k,born,last) in active.items():
        first=0 if born is None else born;deadline=first+bound
        if last>=deadline:
            row['withheld_late_refresh']+=1;continue
        idx=bisect_left(times,deadline)
        if idx==len(events):continue
        e=events[idx]
        if s in e['items_remove'] or any(item['serial']==s for item in e['items_upsert']):continue
        e['items_remove'].append(s);row['inferred_removals']+=1
        if born is None:row['initial_snapshot_removals']+=1
    return row

def refine(path,folder,report,progress):
    from rpv_inspector import inspect,parse_events
    from rpv_classicuo_feed_v55 import encode_line
    from rpv_classicuo_full_v148 import MAX_CLIP_BYTES
    sha=lambda data:hashlib.sha256(data).hexdigest()
    path=Path(path);folder=Path(folder)
    progress('Checking recorded poison-field lifetimes…')
    if sha(path.read_bytes())!=report['recording_sha256']:raise ValueError('Original recording changed')
    info=inspect(path);parsed=parse_events(info)
    if not info['md5_valid'] or not parsed['complete'] or parsed['error']:raise ValueError('Invalid RPV stream')
    raw=info['raw'];rows=[]
    for p in parsed['events']:
        o=p['raw_offset'];op=raw[o]
        rows.append((op,p['time_ms'],int.from_bytes(raw[o+1:o+5],'big')&0x7fffffff if op==0x1d else None))
    if len(rows)!=report['packet_count']:raise ValueError('Field packet count mismatch')
    clip_path=folder/'clip.json';boot_path=folder/'bootstrap.json'
    data=clip_path.read_bytes();b=boot_path.read_bytes()
    if sha(data)!=report['clip_sha256'] or sha(b)!=report['bootstrap_sha256']:raise ValueError('Prepared checksum mismatch')
    clip=json.loads(data);boot=json.loads(b);del data,b
    stats=annotate(boot,clip,rows)
    report=dict(report,field_revision=REVISION,poison_field_refinement=stats)
    if sha(path.read_bytes())!=report['recording_sha256']:raise ValueError('Original recording changed during audit')
    if stats['inferred_removals']:
        data=encode_line(clip)
        if len(data)>MAX_CLIP_BYTES:raise ValueError('Refined clip exceeds renderer limit')
        clip_path.write_bytes(data);report['clip_sha256']=sha(data)
    (folder/'prepared.json').write_bytes(encode_line(report))
    return report
