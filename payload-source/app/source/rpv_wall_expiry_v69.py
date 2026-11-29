"""Recording-specific Wall of Stone lifetime inference; source event tape immutable.
Only uncolored ground graphic 0x80, and only lifecycles without a recorded end.
10.1s is a conservative observed bound for this recording, not universal UO rules.
"""
import argparse, bisect, collections, copy, hashlib, json, statistics
from pathlib import Path

BOUND_MS=10100
WATCHED=0x40dc072b

def is_wall(i):
    return i['art']==0x80 and i['parent']==0 and i['hue']==0

def census(boot,raw):
    # Snapshot ages unknown. Do not infer expiration for bootstrap-only walls.
    active={i['serial']:(None,i) for i in boot['world']['items'] if is_wall(i)}
    explicit=[]; max_refresh=0
    for e in raw['events']:
        t=e['time_ms']
        for s in e['items_remove']:
            prev=active.pop(s,None)
            if prev and prev[0] is not None:explicit.append((t-prev[0],s,prev[0],t))
        for i in e['items_upsert']:
            s=i['serial'];prev=active.get(s)
            if is_wall(i):
                if prev is None:active[s]=(t,i)
                elif prev[0] is not None:max_refresh=max(max_refresh,t-prev[0])
            else:active.pop(s,None)
    return explicit,active,max_refresh

def correct(boot,raw,baseline):
    explicit,unclosed,max_refresh=census(boot,raw)
    if not explicit or max(x[0] for x in explicit)>=BOUND_MS or max_refresh>=BOUND_MS:
        raise ValueError('Lifetime bound not supported by this tape; audit before use')
    result=copy.deepcopy(baseline); times=[e['time_ms'] for e in result['events']]; deadlines=collections.defaultdict(list)
    for s,(born,i) in unclosed.items():
        if born is None:continue
        idx=bisect.bisect_left(times,born+BOUND_MS)
        if idx<len(times):deadlines[idx].append((s,born,i))
    present={i['serial']:i for i in boot['world']['items']}; retired=[]
    for idx,e in enumerate(result['events']):
        for s in e['items_remove']:present.pop(s,None)
        # Removal applies before upserts in native reader. Never remove a refreshed item in same event.
        up={i['serial'] for i in e['items_upsert']}
        for s,born,i in deadlines.get(idx,[]):
            if s in up:raise ValueError('Unexpected refresh at inferred deadline')
            current=present.get(s)
            if not current or not is_wall(current):continue
            e['items_remove'].append(s);present.pop(s)
            retired.append({'serial':s,'first_seen_ms':born,'deadline_ms':born+BOUND_MS,'time_ms':e['time_ms'],'index':e['index'],'xyz':[i[k] for k in ('x','y','z')],'reason':'recording_specific_unclosed_wall_lifetime_bound'})
        for i in e['items_upsert']:present[i['serial']]=i
    assert len(result['events'])==len(baseline['events'])==len(raw['events'])
    for old,new in zip(baseline['events'],result['events']):
        assert all(old[k]==new[k] for k in old if k!='items_remove')
        assert new['items_remove'][:len(old['items_remove'])]==old['items_remove']
    ages=[x[0] for x in explicit]
    report={'explicit_lifetimes':len(ages),'min_ms':min(ages),'median_ms':statistics.median(ages),'max_ms':max(ages),'max_repeat_update_age_ms':max_refresh,'bound_ms':BOUND_MS,'unclosed_wall_lifecycles':len(unclosed),'added_removals':len(retired),'retirements':retired,'watched_removal':[x for x in retired if x['serial']==WATCHED]}
    return result,report

def write(path,obj):path.write_text(json.dumps(obj,sort_keys=True,separators=(',',':'))+'\n',encoding='utf-8')
def sha(path):return hashlib.sha256(path.read_bytes()).hexdigest()
def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('root',type=Path);a=p.parse_args();base=a.root/'classicuo_full_v68'; original=a.root/'classicuo_full_v66';out=a.root/'classicuo_full_v69';out.mkdir(exist_ok=True)
    boot=json.loads((base/'bootstrap.json').read_bytes());raw=json.loads((original/'clip.json').read_bytes());baseline=json.loads((base/'clip.json').read_bytes());assert sha(base/'bootstrap.json')==raw['bootstrap_sha256']==baseline['bootstrap_sha256']
    result,report=correct(boot,raw,baseline);(out/'bootstrap.json').write_bytes((base/'bootstrap.json').read_bytes());write(out/'clip.json',result);report.update(clip_sha256=sha(out/'clip.json'),baseline_sha256=sha(base/'clip.json'),raw_sha256=sha(original/'clip.json'),bootstrap_sha256=sha(out/'bootstrap.json'));write(out/'report.json',report);print({k:v for k,v in report.items() if k!='retirements'})
if __name__=='__main__':main()
