"""Raw-RPV relocation evidence; conditional strict prefixes only, no native changes."""
import argparse, collections, json, hashlib
from pathlib import Path
from rpv_portable_movement_v129 import extract, reconstruct
from rpv_inspector import inspect, parse_events
from rpv_movement_reconstruction_v71 import position, write
from rpv_movement_reconstruction_v78 import life
from rpv_shadow_timeline_v128 import strict_path
from rpv_sync_boundaries_v127 import stationary_pairs, pair_for_gap
from rpv_relocation_prefix_v123 import distance


def remote_jumps(info, player, max_age=250, min_jump=5):
    """0x77 -> 0x78 rapid discontinuities, without removal or body change."""
    last={}; result=[]
    for i,e in enumerate(parse_events(info)['events']):
        o=e['raw_offset']; b=info['raw'][o:o+e['packet_size']]; t=e['time_ms']
        if b[0]==0x1d: last.pop(int.from_bytes(b[1:5],'big'),None)
        if b[0] not in (0x20,0x77,0x78):continue
        s,q,d,body=position(b)
        if s==player:continue
        old=last.get(s);last[s]=(q,t,i,b[0],body)
        if old and b[0]==0x78 and old[3]==0x77 and old[4]==body and life(body)!='unknown' and 0<=t-old[1]<=max_age and distance(q,old[0])>=min_jump:
            result.append(dict(serial=s,source=list(old[0]),destination=list(q),life=life(body),source_index=old[2],arrival_index=i,age_ms=t-old[1]))
    return result


def next_living(local, end_pos, lag=40):
    e=local[end_pos]
    for a in local[end_pos+1:]:
        if a['time_ms']-e['time_ms']>lag or a['source']=='ack_prediction' or a['xyz']!=e['xyz']:return None
        if life(a['body'])=='living':return a
        if life(a['body'])!='ghost':return None
    return None


def classify(local, intervals, jumps, effects):
    """Only consider mismatching intervals; no broad distance-only teleport labels.
    Repeated ghost->living arrivals and nearby remote jumps are hypotheses.
    """
    by={r['index']:n for n,r in enumerate(local)}; candidates=[]; pending_resp=[]; pairs=stationary_pairs(effects)
    for iv in intervals:
        if iv['status']!='unresolved':continue
        s=local[by[iv['start_index']]]; ep=by[iv['end_index']]; e=local[ep]; cmds=local[by[s['index']]+1:ep]; path,_=strict_path(s,cmds)
        final=path[-1][0] if path else tuple(s['xyz'][:2]); residual=distance(final,e['xyz']); mode=life(s['body']); ev={}
        if residual>=5 and mode==life(e['body']) and mode!='unknown':
            # Only witnesses whose last observed departure is close to the predicted prefix.
            w=[r for r in jumps if r['destination']==e['xyz'] and r['life']==mode and distance(r['source'],final)<=1]
            if len({r['serial'] for r in w})>=3:ev['remote_departures']=w
            if mode=='ghost':
                a=next_living(local,ep)
                if a is not None:pending_resp.append((e['index'],tuple(e['xyz']),a))
        # Anonymous paired effects; require exact departure XY and exact arrival XYZ.
        # For moving prefixes, departure Z remains unverified, so only report a clue.
        if cmds and residual>=5 and mode==life(e['body']) and mode!='unknown':
            for t,ps in pairs:
                if not 0<=t-e['time_ms']<=40 or ps[0][0]<=e['index']:continue
                for _,q in ps:
                    if q[:2]!=final or tuple(e['xyz']) not in [v for _,v in ps]:continue
                    # Reuse stationary pair's post-anchor causality guard with a hypothetical source.
                    if pair_for_gap(dict(s,xyz=list(q)),e,pairs,local):ev.setdefault('moving_effect_clues',[]).append(dict(time_ms=t,departure=list(q),indices=[i for i,_ in ps]))
        candidates.append(dict(start_index=s['index'],end_index=e['index'],start_ms=s['time_ms'],end_ms=e['time_ms'],commands=len(cmds),strict_departure_xy=list(final),arrival_xyz=e['xyz'],residual_xy=residual,evidence=ev))
    groups=collections.defaultdict(list)
    for i,q,a in pending_resp:groups[q].append((i,a))
    pair_uses=collections.Counter(tuple(p['effect_indices']) for iv in intervals for p in iv.get('paired_effects',[]))
    pair_uses.update(tuple(p['indices']) for c in candidates for p in c['evidence'].get('moving_effect_clues',[]))
    for c in candidates:
        matches=groups[tuple(c['arrival_xyz'])]
        if len(matches)>=2:
            for i,a in matches:
                if i==c['end_index']:c['evidence']['recurring_ghost_arrival']=dict(living_index=a['index'],living_delay_ms=a['time_ms']-c['end_ms'],other_arrival_indices=[j for j,_ in matches if j!=i])
        ev=c['evidence']; clues=ev.get('moving_effect_clues',[])
        unique=len(clues)==1 and pair_uses[tuple(clues[0]['indices'])]==1
        c['classification']='corroborated_relocation_candidate' if 'remote_departures' in ev or 'recurring_ghost_arrival' in ev else 'conditional_moving_effect_candidate' if unique else 'unresolved'
    return candidates


def audit(path):
    info=inspect(path); local,edges,effects,census,n,player=extract(info)
    rows,intervals,counts=reconstruct(local,edges,effects); jumps=remote_jumps(info,player); cases=classify(local,intervals,jumps,effects)
    # Add conditional XY in a separate field; never overwrite v129 candidates, elevations or anchors.
    promoted={c['end_index']:c for c in cases if c['classification']!='unresolved'}
    for r in rows:
        if r['source']=='ack_prediction' and r['interval_end_index'] in promoted:
            r['conditional_relocation_xy']=r['strict_diagnostic_xy'];r['relocation_provenance']=list(promoted[r['interval_end_index']]['evidence'])
    result=dict(schema='offline-rpv-portable-relocations/1',recording_sha256=hashlib.sha256(Path(path).read_bytes()).hexdigest(),rows=rows,intervals=intervals,relocation_cases=cases,remote_jumps=jumps)
    report=dict(recording=Path(path).name,recording_sha256=result['recording_sha256'],packets=n,baseline=counts,remote_jump_candidates=len(jumps),corroborated_intervals=sum(c['classification']=='corroborated_relocation_candidate' for c in cases),moving_effect_intervals=sum(c['classification']=='conditional_moving_effect_candidate' for c in cases),conditional_prefix_commands=sum(c['commands'] for c in promoted.values()),unresolved_intervals=len(cases)-len(promoted),cases=cases,limits=['Conditional strict prefix only; no evidence of exact teleport trigger or timing.','Remote last-seen observations can reflect ordinary movement or packet visibility.','Repeated resurrection patterns corroborate relocation, not a fixed respawn timer.','Moving effect cues support only conditional XY, not departure Z or proven ownership.','No native playback changes or original position changes.'])
    return result,report


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('output',type=Path);p.add_argument('recordings',nargs='+',type=Path);a=p.parse_args();a.output.mkdir(parents=True,exist_ok=True);reports=[]
    for i,path in enumerate(a.recordings,1):
        result,report=audit(path);write(a.output/f'timeline_{i}.json',result);reports.append(report)
    write(a.output/'report.json',reports);print(json.dumps([{k:v for k,v in r.items() if k!='cases'} for r in reports],indent=2))
if __name__=='__main__':main()
