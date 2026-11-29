"""Presentation-only retirement for unclosed, observed temporary-wall lifetimes.
Not a universal expiry model; require a tight cluster of explicit removal ages.
Original packet deltas and their order are preserved except appended inferred removals.
"""
import bisect,collections,copy,math
from rpv_collision_evidence_v124 import WallIndex
from rpv_wall_expiry_v69 import is_wall

def retire(boot,clip):
    w=WallIndex(boot,clip)
    closed=[r for r in w.rows if r['start_ms'] is not None and r['end_reason']=='remove']
    ages=[r['end_ms']-r['start_ms'] for r in closed]
    groups=len({r['start_ms'] for r in closed})
    report=dict(lifecycles=len(w.rows),explicit_removals=len(closed),explicit_groups=groups,unclosed=sum(r['end_reason'] is None for r in w.rows),retirements=[])
    result=copy.deepcopy(clip)
    if len(ages)<30 or groups<10 or min(ages)<=0 or max(ages)-min(ages)>500:
        return result,report|dict(status='insufficient_cluster')
    # A conservative presentation grace period, not exact historical duration.
    bound=math.ceil(max(ages)/100)*100+100
    report.update(status='conditional',min_ms=min(ages),max_ms=max(ages),bound_ms=bound)
    events=result['events'];times=[e['time_ms'] for e in events];deadlines=collections.defaultdict(list)
    for r in w.active.values():
        start=r['start_ms']
        if start is None or r['last_ms'] is None or r['last_ms']>=start+bound:continue
        idx=bisect.bisect_left(times,start+bound)
        if idx<len(events):deadlines[idx].append(r)
    current={i['serial']:i for i in boot['world']['items']}
    for n,e in enumerate(events):
        original=e['items_remove'][:]
        for s in original:current.pop(s,None)
        updated={i['serial'] for i in e['items_upsert']}
        for r in deadlines.get(n,[]):
            s=r['serial'];i=current.get(s)
            if s in updated or not i or not is_wall(i) or tuple(i[k] for k in 'xyz')!=r['xyz']:continue
            e['items_remove'].append(s);current.pop(s)
            report['retirements'].append(dict(index=e['index'],time_ms=e['time_ms'],serial=s,xyz=list(r['xyz']),first_seen_ms=r['start_ms'],last_seen_ms=r['last_ms'],deadline_ms=r['start_ms']+bound))
        for i in e['items_upsert']:current[i['serial']]=i
    report['added_removals']=len(report['retirements'])
    return result,report
