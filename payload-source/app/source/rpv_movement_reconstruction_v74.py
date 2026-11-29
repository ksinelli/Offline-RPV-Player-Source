"""Endpoint-facing and geometry constraints; diagnostic only."""
import argparse,bisect,collections,json
from pathlib import Path
from rpv_movement_reconstruction_v71 import evidence,position,packet_bytes,xyz,digest,write,in_region
from rpv_movement_reconstruction_v72 import angle,heading,reverse_graph,WallTimeline
from rpv_geometry_candidates_v71 import expand_graph
from rpv_player_core_v53 import ReplaySession

def lattice(start, steps, end, graph, *, start_facing=None, end_facing=None, wall=None, max_offset=1,
            turn_required=False, regions=None, max_states=20000):
    """All feasible XYZ/facing states and per-command action possibilities.
    A hold may be a rejected request (keep facing) or a turn (change facing).
    No artificial timestamps, same-tile elevation jumps, or multi-tile walks.
    Endpoint constraint is conditional; an absolute packet may itself relocate.
    Counts of unique XYZ are independent of number of facing/action histories.
    """
    regions=regions or {}
    if not all(in_region(start,r) for r in regions.get(-1,())):return None
    frontier={(start,f) for f in (range(8) if start_facing is None else [start_facing&7])}
    layers=[]
    for i,s in enumerate(steps):
        d=s['direction']; rem=len(steps)-i-1; nxt=set(); arcs={}
        for q,f in frontier:
            options={(q,f,'hold')}
            if d!=f:options.add((q,d,'turn'))
            if not turn_required or f==d:
                for b in graph.get(q,()):
                    h=heading(q,b)
                    if angle(h,d)<=max_offset and not (wall and wall.blocked(b,s["time_ms"])):options.add((b,h,'move'))
            good=[]
            for b,h,act in options:
                if max(abs(b[0]-end[0]),abs(b[1]-end[1]))>rem or abs(b[2]-end[2])>5*rem:continue
                if not all(in_region(b,r) for r in regions.get(i,())):continue
                nxt.add((b,h));good.append(((b,h),act))
            if good:arcs[q,f]=good
        if not nxt or len(nxt)>max_states:return None
        frontier=nxt;layers.append(arcs)
    viable={s for s in frontier if s[0]==end and (end_facing is None or s[1]==end_facing&7)}
    if not viable:return None
    out=[]
    for s,arcs in zip(reversed(steps),reversed(layers)):
        actions=set();prior=set()
        for prev,options in arcs.items():
            for dest,act in options:
                if dest in viable:prior.add(prev);actions.add(act)
        out.append({'index':s.get('index'),'time_ms':s['time_ms'],'possible_xyz':sorted({q for q,f in viable}),'possible_facing':sorted({f for q,f in viable}),'possible_actions':sorted(actions)})
        viable=prior
    return list(reversed(out))



def holdout(anchors,commands,tele,models):
    ids=[a['index'] for a in commands];tp={a['destination_index'] for a in tele};counts=collections.defaultdict(collections.Counter);rows=[]
    for a,b,c in zip(anchors,anchors[1:],anchors[2:]):
        if b['kind']!='0x77' or b['index'] in tp or c['index'] in tp:continue
        lo=bisect.bisect_right(ids,a['index']);mid=bisect.bisect_left(ids,b['index']);hi=bisect.bisect_left(ids,c['index'])
        if lo==mid or mid==hi:continue
        steps=commands[lo:hi];split=mid-lo-1;pred={}
        for name,(g,off,turn,finish,wall) in models.items():
            env=lattice(a['xyz'],steps,c['xyz'],g,start_facing=a.get('direction'),end_facing=c.get('direction') if finish else None,max_offset=off,turn_required=turn,wall=wall)
            pred[name]=env[split]['possible_xyz'] if env else []
            if name=='geometry_broad_wall':
                pred['queue_lag_envelope']=sorted({q for k in range(max(0,split-2),split+1) for q in env[k]['possible_xyz']}|({a['xyz']} if split<2 else set())) if env else []
        for name,opts in pred.items():
            ct=counts[name];ct['total']+=1;ct['reported']+=bool(opts);ct['includes_actual']+=b['xyz'] in opts;ct['singleton']+=len(opts)==1;ct['singleton_correct']+=len(opts)==1 and b['xyz'] in opts;ct['total_candidates']+=len(opts)
        rows.append({'start':a,'withheld':b,'end':c,'predictions':pred})
    return {k:dict(v) for k,v in counts.items()},rows

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('rpv',type=Path);p.add_argument('original',type=Path);p.add_argument('base',type=Path);p.add_argument('assets',type=Path);p.add_argument('output',type=Path);a=p.parse_args()
    session=ReplaySession(a.rpv);boot=json.loads((a.original/'bootstrap.json').read_text());raw=json.loads((a.original/'clip.json').read_text());base=json.loads((a.base/'clip.json').read_text())
    if session.sha256!=boot['recording_sha256'] or raw['bootstrap_sha256']!=digest(a.original/'bootstrap.json') or base['bootstrap_sha256']!=raw['bootstrap_sha256']:raise ValueError('Recording/bootstrap mismatch')
    _,anchors,cmd,fx,g,w,samples,_,_,_,_,tele,inter=evidence(session,boot,raw,base)
    player=boot['world']['player_serial'];locations={xyz(m) for m in boot['world']['mobiles'] if m['serial']!=player and m['body'] in (400,401)}
    for ev in session.events[boot['packet_index']:]:
        v=position(packet_bytes(session,ev))
        if v and v[0]!=player and v[3] in (400,401):locations.add(v[1])
    expanded,geo=expand_graph(a.assets,boot['map_index'],g,locations);wall=WallTimeline(boot,base);rev=reverse_graph(g)
    models={'v73_exact_turn_reverse':(rev,0,True,False,None),'v73_broad':(rev,1,False,False,None),'end_facing_exact':(rev,0,True,True,None),'end_facing_broad':(rev,1,False,True,None),'geometry_exact_no_end_facing':(expanded,0,True,False,None),'geometry_exact':(expanded,0,True,True,None),'geometry_broad':(expanded,1,False,True,None),'geometry_broad_wall':(expanded,1,False,True,wall)}
    benchmark,rows=holdout(anchors,cmd,tele,models)
    report={'recording_sha256':session.sha256,'geometry':geo,'remote_location_count':len(locations),'holdout':benchmark,'movement_inference_applied':False,'limitations':['Remote-only graph; no withheld local positions used in geometry expansion. Modern assets not verified historical geometry.','Wall lifecycle contains inferred removals dependent on observed movements, not fully independent.','End facing assumes no turn or reset at end packet.','Queue envelope unions up to two earlier command boundaries, not verified timing.','Same overlapping 51 triples as v73, not independent validation.']}
    a.output.mkdir(parents=True,exist_ok=True);write(a.output/'report.json',report);write(a.output/'holdout.json',rows);print(json.dumps(report,indent=2))
if __name__=='__main__':main()
