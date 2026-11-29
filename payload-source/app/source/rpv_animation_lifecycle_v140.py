"""Raw 0x6E census and modeled motion-interruption candidates. Diagnostic only."""
import argparse,collections,json
from pathlib import Path
from rpv_inspector import inspect,parse_events
from rpv_native_animations_v103 import decode
from rpv_animation_preemption_candidates_v37 import analyze

def audit(path,clip):
    info=inspect(path);parsed=parse_events(info)
    if not info['md5_valid'] or not parsed['complete'] or parsed['error']:raise ValueError('incomplete input')
    rows=[]
    for i,e in enumerate(parsed['events']):
        start=e['raw_offset'];raw=info['raw'][start:start+e['packet_size']]
        if raw[0]==0x6e:rows.append(dict(index=i,time_ms=e['time_ms'],**decode(raw)))
    actual=[dict(index=e['index'],time_ms=e['time_ms'],**e['recorded_animation']) for e in clip['events'] if 'recorded_animation' in e]
    if rows!=actual:raise ValueError('animation feed does not match raw packets')
    evidence=analyze(info,parsed)
    return dict(packets=len(parsed['events']),commands=len(rows),finite=sum(r['repeat_count']>0 for r in rows),finite_return=sum(r['repeat_count']>0 and r['repeat']!=0 for r in rows),zero_count=sum(r['repeat_count']==0 for r in rows),raw_feed_parity=True,modeled_interruption_candidates=evidence['first_candidate_interruptions'],candidate_sources=evidence['candidates_by_packet'],return_rows=[r for r in rows if r['repeat_count']>0 and r['repeat']],candidate_rows=evidence['candidates'],limits=evidence['interpretation_limits'])

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('rpv',type=Path);p.add_argument('clip',type=Path);p.add_argument('output',type=Path);a=p.parse_args();r=audit(a.rpv,json.loads(a.clip.read_text()));a.output.write_text(json.dumps(r,indent=2)+'\n');print({k:v for k,v in r.items() if k not in ('return_rows','candidate_rows','limits')})
