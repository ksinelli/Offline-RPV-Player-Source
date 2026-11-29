"""Audit recorded house geometry and exact revision re-entry evidence.
No reconstruction of unrecorded components. Optional cached replay metadata
is separate from the original packet/delta and must be bound to active multi.
"""
import argparse, copy, hashlib, json
from pathlib import Path
from rpv_housing_v135 import decode_design
from rpv_inspector import inspect, parse_events
from offline_rpv import WorldState, read_snapshot


def completeness(d):
    planes=d['planes']; count=sum(p['nonempty'] for p in planes)
    slots=sum(p['slots'] for p in planes)
    declared=d['declared_tiles']
    # RunUO grid packing can overwrite coincident entries, so count differences
    # alone are not proof of truncation. Ground-only + count beyond even the
    # available slots is a distinct, conservative warning, not a universal rule.
    suspect=bool(planes) and all(p['mode']==2 and p['level']==0 for p in planes) and declared>slots
    return dict(decoded_tiles=count,available_slots=slots,declared_tiles=declared,
                ground_only_shortfall=suspect,cache_eligible=count==declared and not suspect)


def revision_notice(raw):
    if len(raw)==13 and raw[:5]==b'\xbf\x00\x0d\x00\x1d':
        return int.from_bytes(raw[5:9],'big'),int.from_bytes(raw[9:13],'big')
    return None


def identity(item):
    return (item.art,item.x,item.y,item.z)


def analyze(packets, initial=()):
    active={i.serial:identity(i) for i in initial if not i.parent and 0x4000<=i.art<0x8000}
    known={s:q for s,q in active.items()}; applied={}; cache={}; designs=[]; notices=[]; restorations=[]; unsupported=[]
    last=(-1,-1)
    for index,t,raw in packets:
        if index<=last[0] or t<last[1]:raise ValueError('unordered packets')
        last=(index,t)
        if raw[0]==0x1d and len(raw)==5:
            s=int.from_bytes(raw[1:5],'big');active.pop(s,None);applied.pop(s,None)
        elif raw[0]==0x1a:
            i=WorldState.decode_world_item(raw)
            if i is None:continue
            s=i.serial;q=identity(i)
            if s in known and (known[s]!=q or not 0x4000<=i.art<0x8000):
                cache={k:v for k,v in cache.items() if k[0]!=s};known.pop(s,None);applied.pop(s,None);active.pop(s,None)
            if 0x4000<=i.art<0x8000:
                active[s]=known[s]=q
        elif raw[0]==0xd8:
            try:d=decode_design(raw)
            except ValueError as exc:unsupported.append(dict(index=index,time_ms=t,reason=str(exc)));continue
            s,rev=d['serial'],d['revision'];q=active.get(s); c=completeness(d)
            row=dict(index=index,time_ms=t,serial=s,revision=rev,foundation=q,raw_hex=raw.hex(),**c)
            designs.append(row)
            if q is not None:
                # A later packet for the same revision supersedes the cache.
                k=(s,q,rev);cache[k]=row
                if not c['ground_only_shortfall']:applied[s]=rev
                else:applied.pop(s,None)
        elif (notice:=revision_notice(raw)) is not None:
            s,rev=notice;q=active.get(s);prev=cache.get((s,q,rev));status='no_matching_design'
            if prev is not None:
                if not prev['cache_eligible']:status='matching_design_not_complete'
                elif applied.get(s)==rev:status='already_applied'
                else:
                    status='restore_candidate';applied[s]=rev
                    restorations.append(dict(index=index,time_ms=t,serial=s,revision=rev,source_index=prev['index'],raw_hex=prev['raw_hex'],revision_notice_hex=raw.hex(),foundation=list(q)))
            notices.append(dict(index=index,time_ms=t,serial=s,revision=rev,status=status,source_index=prev['index'] if prev else None))
    return dict(designs=designs,revision_notices=notices,restorations=restorations,unsupported=unsupported)


def audit(path):
    info=inspect(path);parsed=parse_events(info)
    if info['format_version']!=4 or not info['md5_valid'] or not parsed['complete'] or parsed['error']:raise ValueError('validated complete v4 recording required')
    packets=[(n,e['time_ms'],info['raw'][e['raw_offset']:e['raw_offset']+e['packet_size']]) for n,e in enumerate(parsed['events'])]
    _,_,items=read_snapshot(info['world']); report=analyze(packets,items.values())
    report.update(packet_count=len(packets),recording_sha256=hashlib.sha256(Path(path).read_bytes()).hexdigest(),initial_multi_candidates=sum(not i.parent and 0x4000<=i.art<0x8000 for i in items.values()))
    return report


def annotate(clip,report):
    """Add explicit cached design metadata; leave all original deltas intact."""
    if len(clip['events'])!=report['packet_count'] or clip['start_ms']!=0 or clip['initial_packet_index']!=0:raise ValueError('complete matching clip required')
    out=copy.deepcopy(clip)
    for row in report['restorations']:
        i=row['index'];e=out['events'][i];source=out['events'][row['source_index']]
        if (e['index'],e['time_ms'],e['packet_id'])!=(i,row['time_ms'],0xbf) or 'recorded_house' in e or 'cached_house_v141' in e:raise ValueError('revision event mismatch')
        h=source.get('recorded_house',{})
        if (h.get('serial'),h.get('revision'),h.get('raw_hex'))!=(row['serial'],row['revision'],row['raw_hex']):raise ValueError('cached source mismatch')
        e['cached_house_v141']={k:row[k] for k in ('serial','revision','source_index','raw_hex','revision_notice_hex','foundation')}
    return out

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('rpv',type=Path);p.add_argument('out',type=Path);a=p.parse_args();r=audit(a.rpv);a.out.write_text(json.dumps(r,indent=2)+'\n');print({k:len(r[k]) for k in ('designs','revision_notices','restorations','unsupported')},r['packet_count'])
