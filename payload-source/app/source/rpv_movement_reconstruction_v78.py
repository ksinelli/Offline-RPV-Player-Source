"""Life-state and wall placement diagnostics. No native playback changes.
CTF assumptions are explicit and must be verified per recording/shard.
"""
import argparse,bisect,collections,json,statistics
from pathlib import Path
from rpv_movement_reconstruction_v71 import evidence,position,packet_bytes,xyz,digest,write,DIRECTIONS
from rpv_geometry_candidates_v71 import expand_graph
from rpv_movement_reconstruction_v75 import Graph
from rpv_movement_reconstruction_v77 import open_prefix
from rpv_player_core_v53 import ReplaySession
from rpv_wall_expiry_v69 import is_wall

LIVING={400,401}; GHOSTS={402,403,607,608}
def life(body):return 'living' if body in LIVING else 'ghost' if body in GHOSTS else 'unknown'

def local_lifecycles(anchors,boot_body,*,respawn_window=(9000,11500),arrival_window=100):
    """Use observed living->ghost->living, never force ten-second timer or fixed map coordinates.
    Require ghost arrival and living update at identical XYZ for return signature.
    """
    state=life(boot_body);dead=None;prev=None;rows=[]
    for a in anchors:
        mode=life(a.get('body',boot_body if a['kind']=='bootstrap' else None))
        if mode=='ghost' and state=='living':dead=a
        elif mode=='living' and state=='ghost' and dead:
            dt=a['time_ms']-dead['time_ms'];arrival=None
            if prev and life(prev.get('body'))=='ghost' and prev['xyz']==a['xyz'] and 0<=a['time_ms']-prev['time_ms']<=arrival_window:arrival=prev
            rows.append(dict(death=dead,arrival=arrival,resurrection=a,observed_ghost_ms=dt,timer_compatible=respawn_window[0]<=dt<=respawn_window[1],arrival_signature=bool(arrival)))
            dead=None
        elif mode=='unknown':dead=None
        state=mode;prev=a
    # Collapse repeated same-coordinate ghost arrival packets back to first at that location.
    for r in rows:
        if not r['arrival']:continue
        j=next(i for i,a in enumerate(anchors) if a['index']==r['arrival']['index'])
        while j and anchors[j-1]['index']>=r['death']['index'] and anchors[j-1]['xyz']==r['arrival']['xyz'] and life(anchors[j-1].get('body'))=='ghost' and r['resurrection']['time_ms']-anchors[j-1]['time_ms']<=arrival_window:j-=1
        r['arrival']=anchors[j];r['arrival_to_resurrection_ms']=r['resurrection']['time_ms']-anchors[j]['time_ms'];r['death_to_arrival_ms']=anchors[j]['time_ms']-r['death']['time_ms']
    return rows

def relocation_boundaries(anchors,cycles):
    """Recognize repeated respawn destination and its recurring 0x20 arena entry.
    No inference that a living return to supply room was a death.
    """
    counts=collections.Counter(tuple(r['arrival']['xyz']) for r in cycles if r['timer_compatible'] and r['arrival_signature']);supply={q for q,n in counts.items() if n>=2}
    arrivals={r['arrival']['index']:r for r in cycles if r['arrival_signature'] and r['timer_compatible'] and tuple(r['arrival']['xyz']) in supply}
    candidates=[]
    for a,b in zip(anchors,anchors[1:]):
        if life(a.get('body'))=='living' and life(b.get('body'))=='living' and tuple(a['xyz']) in supply and tuple(b['xyz']) not in supply and b['kind']=='0x20':candidates.append((a,b))
    nc=collections.Counter(tuple(b['xyz']) for a,b in candidates);entry={q for q,n in nc.items() if n>=2}
    boundaries={idx:'ctf_respawn_return' for idx in arrivals}
    for a,b in candidates:
        if tuple(b['xyz']) in entry:boundaries[b['index']]='ctf_arena_entry_candidate'
    for a,b in zip(anchors,anchors[1:]):
        if b['index'] not in boundaries and tuple(b['xyz']) in supply and a['xyz']!=b['xyz'] and life(a.get('body'))==life(b.get('body'))=='living' and b['kind']=='0x20':boundaries[b['index']]='living_supply_return_candidate'
    return boundaries,dict(supply=[dict(xyz=q,observations=counts[q]) for q in sorted(supply)],entry=[dict(xyz=q,observations=nc[q]) for q in sorted(entry)])

def gap_options(points):
    """Two same-Z collinear tiles from a possible 3-tile cast. Adjacent pair
    leaves two possible ends; separated by two leaves one midpoint.
    A packet batch need not be one cast; absence is not proof of a blocker.
    """
    if len(points)!=2:return []
    a,b=sorted(points);d=tuple(y-x for x,y in zip(a,b));n=max(abs(d[0]),abs(d[1]))
    if d[2] or n not in (1,2) or any(abs(x) not in (0,n) for x in d[:2]):return []
    if n==2:return [tuple((x+y)//2 for x,y in zip(a,b))]
    return [tuple(x-y for x,y in zip(a,d)),tuple(x+y for x,y in zip(b,d))]

def packet_audit(s,boot,raw):
    player=boot['world']['player_serial'];last={m['serial']:dict(index=-1,time_ms=0,xyz=xyz(m),body=m['body'],direction=m['direction']) for m in boot['world']['mobiles']};active={i['serial']:i for i in boot['world']['items'] if is_wall(i)};groups=collections.defaultdict(list);snap={};ghost_edges=collections.defaultdict(set);stats=collections.Counter();ghost_obs=[];local_move_index=-1
    for i,e in enumerate(s.events[boot['packet_index']:],boot['packet_index']):
        b=packet_bytes(s,e);t=e['time_ms'];a=position(b);r=raw['events'][i-boot['packet_index']];assert r['index']==i and r['time_ms']==t and r['packet_id']==b[0]
        if b[0]==0x97:local_move_index=i
        if b[0]==0x1d and len(b)==5:last.pop(int.from_bytes(b[1:5],'big'),None)
        if a:
            serial,q,d,body=a;old=last.get(serial);rec=dict(index=i,time_ms=t,xyz=q,body=body,direction=d);last[serial]=rec
            if life(body)=='ghost':
                ghost_obs.append(dict(serial=serial,**rec));stats['ghost_position_packets']+=1
                if old and life(old['body'])=='ghost' and q!=old['xyz'] and (q[0]-old['xyz'][0],q[1]-old['xyz'][1]) in DIRECTIONS and abs(q[2]-old['xyz'][2])<=5 and 0<=t-old['time_ms']<=750:
                    stats['local_adjacent_ghost_updates' if serial==player else 'other_adjacent_ghost_updates']+=1
                    if serial!=player:ghost_edges[old['xyz']].add(q)
        for serial in r['items_remove']:active.pop(serial,None)
        for it in r['items_upsert']:
            serial=it['serial'];old=active.get(serial)
            if not is_wall(it):active.pop(serial,None);continue
            if old is None or xyz(old)!=xyz(it):
                groups[t].append(dict(index=i,serial=serial,xyz=xyz(it)))
                # Most recent observed mobile locations at this packet, not cached reconstruction.
                snap[t]=[(ss,v) for ss,v in last.items() if 0<=t-v['time_ms']<=500 and (ss!=player or v['index']>local_move_index)]
            active[serial]=it
    rows=[]
    for t,items in sorted(groups.items()):
        q=gap_options({tuple(a['xyz']) for a in items}) if len(items)==2 else []
        if not q:continue
        hits=[dict(serial=ss,age_ms=t-v['time_ms'],**v) for ss,v in snap[t] if v['xyz'] in q]
        rows.append(dict(time_ms=t,received_tiles=items,possible_missing_xyz=q,fresh_ghost_matches=[r for r in hits if life(r['body'])=='ghost'],fresh_living_matches=[r for r in hits if life(r['body'])=='living']))
    stats['wall_birth_batches']=len(groups);stats['two_tile_gap_candidates']=len(rows);stats['gap_with_fresh_ghost']=sum(bool(r['fresh_ghost_matches']) for r in rows);stats['gap_with_fresh_living']=sum(bool(r['fresh_living_matches']) for r in rows);stats['other_ghost_edges']=sum(map(len,ghost_edges.values()))
    return dict(stats),rows,ghost_obs,ghost_edges

def main():
    p=argparse.ArgumentParser(description=__doc__)
    for k in ('rpv','original','base','assets','v75','v77','output'):p.add_argument(k,type=Path)
    a=p.parse_args();s=ReplaySession(a.rpv);boot=json.loads((a.original/'bootstrap.json').read_text());raw=json.loads((a.original/'clip.json').read_text());base=json.loads((a.base/'clip.json').read_text());assert s.sha256==boot['recording_sha256'] and raw['bootstrap_sha256']==digest(a.original/'bootstrap.json')==base['bootstrap_sha256']
    for folder in (a.v75,a.v77):assert json.loads((folder/'report.json').read_text())['recording_sha256']==s.sha256
    _,anchors,commands,fx,g,_,_,_,_,_,_,_,_=evidence(s,boot,raw,base);player=boot['world']['player_serial'];body=next(m['body'] for m in boot['world']['mobiles'] if m['serial']==player)
    cycles=local_lifecycles(anchors,body);boundaries,clusters=relocation_boundaries(anchors,cycles);stats,gaps,ghost_obs,ghost_edges=packet_audit(s,boot,raw)
    loc={xyz(m) for m in boot['world']['mobiles'] if m['serial']!=player and m['body'] in LIVING}
    for e in s.events[boot['packet_index']:]:
        v=position(packet_bytes(s,e))
        if v and v[0]!=player and v[3] in LIVING:loc.add(v[1])
    expanded,_=expand_graph(a.assets,boot['map_index'],g,loc);normal=Graph(expanded);ghost_graph=collections.defaultdict(set,{q:set(bs) for q,bs in expanded.items()})
    for q,bs in ghost_edges.items():ghost_graph[q].update(bs)
    ghost=Graph(ghost_graph);cmd={c['index']:c for c in commands};previous=json.loads((a.v75/'broad_teleport_intervals.json').read_text());timeline=json.loads((a.v77/'command_timeline.json').read_text());assert set(cmd)=={r['index'] for r in timeline};tl={r['index']:r for r in timeline};rows=[];metrics=collections.Counter()
    anchor_indices=[a['index'] for a in anchors]
    def mode_at(index):
        k=bisect.bisect_right(anchor_indices,index)-1
        if k<0:return life(body)
        a=anchors[k];return life(a.get('body',body if a['kind']=='bootstrap' else None))
    for row in timeline:row['life_state_at_latest_absolute_anchor']=mode_at(row['index'])
    for r in previous:
        start,end=r['start'],r['end'];mode=mode_at(start['index']);kind=boundaries.get(end['index']);steps=[cmd[i] for i in r['command_indices']];graph=ghost if mode=='ghost' else normal
        if mode=='ghost' or kind:
            kw=dict(start_facing=start.get('direction'),max_offset=1,turn_required=False)
            aa=tuple(start['xyz']);bb=tuple(end['xyz']);sol=open_prefix(graph,aa,steps,**kw) if kind else graph.solve(aa,steps,bb,**kw)
            metrics['intervals']+=1;metrics['commands']+=len(steps);metrics['ghost_commands']+=len(steps) if mode=='ghost' else 0;metrics['relocation_intervals']+=bool(kind)
            if sol['status']=='reachable':
                metrics['reachable_commands']+=len(steps);metrics['newly_covered_commands']+=sum(not tl[c['index']]['candidate_xyz'] for c in steps)
                for pos in sol['positions']:tl[pos['index']]['life_aware_candidate_xyz']=pos['possible_xyz']
            rows.append(dict(start=start,end=end,life_state=mode,relocation_kind=kind,previous_status=r['status'],command_indices=r['command_indices'],result=sol))
        for c in steps:tl[c['index']]['life_state_at_start_anchor']=mode;tl[c['index']]['relocation_kind_at_end_anchor']=kind
    # State labels are anchored observations, not proof of the exact instant of change.
    report=dict(recording_sha256=s.sha256,local_lifecycles=cycles,clusters=clusters,relocation_counts=dict(collections.Counter(boundaries.values())),packet_audit=stats,life_aware_model=dict(metrics),movement_inference_applied=False,limitations=['CTF ten-second rule tested against this recording; not applied as a universal timer.','Ghost wall placement gaps are hypotheses; no missing tiles invented, no wall removals inferred solely from gaps.','Ghost graph adds only observed other-ghost transitions to permissive living geometry; no proven ghost collision semantics.','Open prefixes have no forced departure coordinate; auxiliary constraints not applied to this diagnostic alternative.'])
    a.output.mkdir(parents=True,exist_ok=True)
    for name,val in [('report',report),('wall_gap_candidates',gaps),('ghost_observations',ghost_obs),('life_aware_intervals',rows),('command_timeline_with_life_state',timeline)]:write(a.output/(name+'.json'),val)
    print(json.dumps(report,indent=2))
if __name__=='__main__':main()
