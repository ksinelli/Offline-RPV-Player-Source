"""Prepare automatic, endpoint-bracketed acknowledged-XY presentation plans.
No recording classification, invented commands, or packet timing edits. Unknown Z stays
null in the plan. Native preview may use map-derived Z or a logged provisional hold-Z.
"""
import argparse, collections, hashlib, json
from pathlib import Path
from rpv_portable_evidence_v132 import audit
from rpv_inspector import inspect, parse_events
from rpv_portable_movement_v129 import extract
from rpv_shadow_timeline_v128 import strict_path
from offline_rpv import DIRECTIONS

def plan(local, timeline):
    by={r['index']:r for r in timeline['rows']}; out={}; stats=collections.Counter(); cases=[]
    if len(by)!=len(local):raise ValueError('timeline mismatch')
    for r in local:
        s=by[r['index']]
        if any(r[k]!=s[k] for k in ('index','time_ms','direction','source')) or (r['source']!='ack_prediction' and r['xyz']!=s['recorded_xyz']):raise ValueError('raw event mismatch')
    start=local[0]; pending=[]
    for end in local[1:]:
        if end['source']=='ack_prediction':pending.append(end);continue
        path,face=strict_path(start,pending)
        final=path[-1][0] if path else tuple(start['xyz'][:2])
        ok=final==tuple(end['xyz'][:2]) and face==end['direction']&7
        if pending:
            cases.append(dict(start_ms=start['time_ms'],end_ms=end['time_ms'],commands=len(pending),start_xyz=start['xyz'],end_xyz=end['xyz'],predicted_xy=list(final),xy_match=final==tuple(end['xyz'][:2]),facing_match=face==end['direction']&7,eligible=ok))
        if ok:
            prev=tuple(start['xyz'][:2]); facing=start['direction']&7
            for r,(xy,action) in zip(pending,path):
                d=r['direction']&7; z=by[r['index']].get('two_anchor_elevation'); q=z['xyz'] if z else None
                if q is not None and tuple(q[:2])!=xy:raise ValueError('elevation bound to wrong XY')
                out[r['index']]=dict(index=r['index'],time_ms=r['time_ms'],before_xy=list(prev),before_facing=facing,after_xy=list(xy),direction=d,action=action,z=q[2] if q is not None else None,anchor_index=end['index'])
                stats[action]+=1;stats['known_candidate_z']+=q is not None
                prev=xy;facing=d
        else:stats['withheld_commands']+=len(pending)
        start=end;pending=[]
    stats['withheld_commands']+=len(pending);stats['eligible_commands']=len(out)
    return out,dict(stats),cases

def annotate_clip(clip,bootstrap,local,timeline):
    rows,stats,cases=plan(local,timeline)
    if len(clip['events'])==0 or clip['start_ms']!=0 or clip['initial_packet_index']!=0:raise ValueError('full clip required')
    if bootstrap['world']['player_serial']<=0 or bootstrap['recording_sha256']!=timeline['recording_sha256']:raise ValueError('recording mismatch')
    by={r['index']:r for r in local[1:] if r['source']=='ack_prediction'}
    events=[]; seen=set()
    for i,e in enumerate(clip['events']):
        if e['index']!=i or 'ack_reconstruction' in e:raise ValueError('invalid event identity')
        if e['packet_id']==0x97:
            r=by.get(i)
            if r is None or (r['time_ms'],r['direction'])!=(e['time_ms'],e['forced_direction']):raise ValueError('direction event mismatch')
            seen.add(i)
        if i in rows:events.append(dict(e,ack_reconstruction=rows[i]))
        else:events.append(e)
    if seen!=set(by):raise ValueError('movement event coverage mismatch')
    return dict(clip,events=events),stats,cases

def rendering_audit(info,clip=None):
    _,_,_,_,_,_=extract(info)
    packets=parse_events(info)['events']; custom=[]
    for i,e in enumerate(packets):
        b=info['raw'][e['raw_offset']:e['raw_offset']+e['packet_size']]
        if b[0]==0xd8:
            if len(b)<13:raise ValueError('short custom house packet')
            custom.append(dict(index=i,time_ms=e['time_ms'],serial=int.from_bytes(b[5:9],'big'),revision=int.from_bytes(b[9:13],'big'),raw_hex=b.hex()))
    report=dict(custom_house_packets=custom)
    if clip is not None:
        multis={i['serial'] for e in clip['events'] for i in e['items_upsert'] if not i['parent'] and 0x4000<=i['art']<0x8000}
        report.update(legacy_multi_serials=len(multis),mount_layer_updates=sum(i['layer']==25 for e in clip['events'] for i in e['items_upsert']),custom_house_packets_with_no_item_delta=sum(not clip['events'][e['index']]['items_upsert'] and not clip['events'][e['index']]['items_remove'] for e in custom))
    return report

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('rpv',type=Path);p.add_argument('out',type=Path);p.add_argument('--clip',type=Path);p.add_argument('--bootstrap',type=Path);a=p.parse_args();a.out.mkdir(parents=True,exist_ok=True)
    t,_=audit(a.rpv);info=inspect(a.rpv);local,*_=extract(info);rows,stats,cases=plan(local,t);clip=None
    if a.clip or a.bootstrap:
        if not a.clip or not a.bootstrap:p.error('both clip and bootstrap required')
        clip=json.loads(a.clip.read_bytes());boot=json.loads(a.bootstrap.read_bytes())
        if clip['bootstrap_sha256']!=hashlib.sha256(a.bootstrap.read_bytes()).hexdigest():raise ValueError('bootstrap hash mismatch')
        enriched,_,_=annotate_clip(clip,boot,local,t);(a.out/'clip_ack_preview.json').write_text(json.dumps(enriched,separators=(',',':')))
    result=dict(schema='offline-rpv-ack-preview-plan/1',recording_sha256=t['recording_sha256'],stats=stats,intervals=cases,rendering=rendering_audit(info,clip),rows=list(rows.values()))
    (a.out/'plan.json').write_text(json.dumps(result,indent=2)+'\n'); print(json.dumps({k:v for k,v in result.items() if k not in ('rows','intervals')},indent=2))
if __name__=='__main__':main()
