"""Add reversible draw-only intervals to a verified preview, not packet-world deletions.
Only far epochs with a later matching 0x78 are eligible. No age timeout.
"""
import copy, collections

def annotate(clip, evidence):
    out=copy.deepcopy(clip); events=out['events']; player=evidence['player']
    if len(events)!=evidence['packet_events'] or out['initial_packet_index']!=0: raise ValueError('Recording identity mismatch')
    far={(r['serial'],r['index']):r for r in evidence['eligible_far_epochs']}
    spans=[]; scheduled=collections.defaultdict(lambda:dict(hide=[],show=[]))
    for r in evidence['fresh_position_after_far']:
        s=r['serial']; a=r['prior_far']['index']; b=r['index']; f=far.get((s,a))
        if s==player or not f or not 0<=a<b<len(events) or r['packet_id']!=0x78 or f['distance']<32 or f['local_quality'] not in ('recorded','conditional'):continue
        ea,eb=events[a],events[b]
        if ea['index']!=a or eb['index']!=b or ea['time_ms']!=f['time_ms'] or eb['time_ms']!=r['time_ms'] or eb['packet_id']!=0x78 or not any(m['serial']==s and [m[k] for k in 'xyz']==r['xyz'] for m in eb['mobiles_upsert']):raise ValueError('Visibility event binding mismatch')
        # Do not hide across explicit removal or a fresh pose of the same actor.
        for e in events[a:b]:
            if s in e['mobiles_remove'] or (e['packet_id'] in (0x20,0x77,0x78) and any(m['serial']==s for m in e['mobiles_upsert'])):raise ValueError('Visibility epoch crosses a pose/removal')
        # Recorded combat, speech or effects involving this actor are contrary evidence.
        if any(s in (e.get(k,{}).get('serial'),e.get(k,{}).get('source_serial'),e.get(k,{}).get('target_serial')) for e in events[a:b] for k in ('recorded_message','recorded_animation','recorded_effect')):continue
        scheduled[a]['hide'].append(s);scheduled[b]['show'].append(s)
        spans.append(dict(serial=s,start_index=a,end_index=b,start_ms=ea['time_ms'],end_ms=eb['time_ms'],local_quality=f['local_quality']))
    active=set()
    for i,d in sorted(scheduled.items()):
        if len(set(d['hide']))!=len(d['hide']) or len(set(d['show']))!=len(d['show']) or not set(d['show'])<=active or set(d['hide'])&(active-set(d['show'])):raise ValueError('Overlapping visibility spans')
        active.difference_update(d['show']);active.update(d['hide']);events[i]['visibility_v146']=d
    if active:raise ValueError('Unclosed visibility span')
    return out,dict(spans=spans,annotated_events=len(scheduled),policy='conditional draw/mouse-selection only; retain packet-derived identity, equipment and status')
