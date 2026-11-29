"""Exact bidirectional state-envelope solver, with bounded resource use.
Diagnostic only: no inferred coordinates are injected into native playback.
"""
import argparse,bisect,collections,json,time
from pathlib import Path
from rpv_movement_reconstruction_v71 import evidence,position,packet_bytes,xyz,digest,write,in_region,DIRECTIONS
from rpv_geometry_candidates_v71 import expand_graph
from rpv_player_core_v53 import ReplaySession

ALL=255

def edge_blocked(wall,a,b,k):
    """Optional edge rule; existing endpoint-only clients retain their semantics."""
    return bool(wall and (wall.blocked(b,k) or (getattr(wall,'edge_blocked',None) and wall.edge_blocked(a,b,k))))
class Graph:
    def __init__(self,graph):
        self.out=collections.defaultdict(lambda:[[] for _ in range(8)])
        self.inc=collections.defaultdict(lambda:[[] for _ in range(8)])
        for a,bs in graph.items():
            for b in bs:
                h=DIRECTIONS.index((b[0]-a[0],b[1]-a[1]))
                if abs(b[2]-a[2])>5:raise ValueError('edge exceeds elevation model')
                self.out[a][h].append(b);self.inc[b][h].append(a)
    def solve(self,start,steps,end,*,start_facing=None,end_facing=None,max_offset=0,turn_required=True,wall=None,regions=None,max_layer_xyz=20000,max_total_xyz=1000000):
        """Backward reachable masks, then forward intersection. All feasible paths,
        not a beam search. Cap exhaustion explicitly distinguished from no path.
        Each mask encodes all possible facings at an XYZ in that layer.
        """
        regions=regions or {};n=len(steps);sc=ALL if start_facing is None else 1<<(start_facing&7);ec=ALL if end_facing is None else 1<<(end_facing&7)
        hs=[tuple(h for h in range(8) if min((h-s['direction'])%8,(s['direction']-h)%8)<=max_offset) for s in steps]
        # Reachable displacement envelope is an overapproximation that ignores facing and geometry.
        bounds=[(0,0,0,0)]
        for hh in hs:
            dx=[0]+[DIRECTIONS[h][0] for h in hh];dy=[0]+[DIRECTIONS[h][1] for h in hh];a,b,c,d=bounds[-1];bounds.append((a+min(dx),b+max(dx),c+min(dy),d+max(dy)))
        def allowed(q,i):
            a,b,c,d=bounds[i];x,y,z=q
            return a<=x-start[0]<=b and c<=y-start[1]<=d and abs(z-start[2])<=5*i and all(in_region(q,r) for r in regions.get(i-1,()))
        def result(status,**kw):return dict(status=status,positions=[],**kw)
        if not allowed(start,0) or not allowed(end,n):return result('no_path',backward_xyz=0)
        back=[None]*(n+1);back[n]={end:ec};total=1;peak=1
        for i in range(n-1,-1,-1):
            d=steps[i]['direction'];bit=1<<d;prev={}
            for q,mask in back[i+1].items():
                if allowed(q,i):prev[q]=prev.get(q,0)|(ALL if mask&bit else mask)
                if wall and wall.blocked(q,steps[i]['time_ms']):continue
                for h in hs[i]:
                    if not mask&(1<<h):continue
                    for a in self.inc.get(q,[()]*8)[h]:
                        if allowed(a,i) and not edge_blocked(wall,a,q,steps[i]['time_ms']):prev[a]=prev.get(a,0)|(bit if turn_required else ALL)
            total+=len(prev);peak=max(peak,len(prev))
            if len(prev)>max_layer_xyz or total>max_total_xyz:return result('resource_limit',backward_xyz=total,peak_layer_xyz=peak)
            if not prev:return result('no_path',backward_xyz=total,peak_layer_xyz=peak)
            back[i]=prev
        if not back[0].get(start,0)&sc:return result('no_path',backward_xyz=total,peak_layer_xyz=peak)
        cur={start:back[0][start]&sc};rows=[]
        for i,s in enumerate(steps):
            d=s['direction'];bit=1<<d;viable=back[i+1];nxt={};actions=set()
            def add(q,mask,action):
                mask&=viable.get(q,0)
                if mask:nxt[q]=nxt.get(q,0)|mask;actions.add(action)
            for q,mask in cur.items():
                add(q,mask,'hold')
                if mask&~bit:add(q,bit,'turn')
                if not turn_required or mask&bit:
                    for h in hs[i]:
                        for b in self.out.get(q,[()]*8)[h]:
                            if not edge_blocked(wall,q,b,s['time_ms']):add(b,1<<h,'move')
            assert nxt
            fm=0
            for m in nxt.values():fm|=m
            rows.append(dict(index=s.get('index'),time_ms=s['time_ms'],possible_xyz=sorted(nxt),possible_facing=[f for f in range(8) if fm&(1<<f)],possible_actions=sorted(actions)))
            cur=nxt
        return dict(status='reachable',positions=rows,backward_xyz=total,peak_layer_xyz=peak)

def audit(graph,anchors,commands,**kw):
    ids=[s['index'] for s in commands];rows=[];count=collections.Counter();elapsed=time.perf_counter()
    for a,b in zip(anchors,anchors[1:]):
        lo=bisect.bisect_right(ids,a['index']);hi=bisect.bisect_left(ids,b['index']);steps=commands[lo:hi]
        if not steps:continue
        r=graph.solve(a['xyz'],steps,b['xyz'],start_facing=a.get('direction'),**kw);count['intervals']+=1;count[r['status']+'_intervals']+=1;count['commands']+=len(steps)
        if r['status']=='reachable':
            single=sum(len(p['possible_xyz'])==1 for p in r['positions']);count['singleton_commands']+=single;count['ambiguous_commands']+=len(steps)-single
        else:count[r['status']+'_commands']+=len(steps)
        rows.append(dict(start=a,end=b,command_indices=[s['index'] for s in steps],**r))
    tail=len(commands)-count['commands'];count['unbracketed_commands']=tail;assert tail>=0
    return dict(count,elapsed_seconds=round(time.perf_counter()-elapsed,3)),rows

def evaluate(graph,anchors,cmd,tele,previous):
    ids=[a['index'] for a in cmd];tp={a['destination_index'] for a in tele};stats=collections.Counter();rows=[];t=time.perf_counter()
    # Replay the exact development benchmark and check every candidate position, not just totals.
    for a,b,c in zip(anchors,anchors[1:],anchors[2:]):
        if b['kind']!='0x77' or b['index'] in tp or c['index'] in tp:continue
        lo=bisect.bisect_right(ids,a['index']);mid=bisect.bisect_left(ids,b['index']);hi=bisect.bisect_left(ids,c['index'])
        if lo==mid or mid==hi:continue
        r=graph.solve(a['xyz'],cmd[lo:hi],c['xyz'],start_facing=a.get('direction'));opts=r['positions'][mid-lo-1]['possible_xyz'] if r['status']=='reachable' else []
        old=previous[len(rows)];assert old['withheld']['index']==b['index'];assert opts==[tuple(q) for q in old['predictions']['geometry_exact_no_end_facing']],b['index']
        stats['total']+=1;stats['includes_actual']+=b['xyz'] in opts;stats['singleton']+=len(opts)==1;stats['correct_singleton']+=len(opts)==1 and b['xyz'] in opts
        rows.append(dict(withheld=b,candidates=opts,status=r['status']))
    return dict(stats,elapsed_seconds=round(time.perf_counter()-t,3)),rows

def longer_holdout(graph,anchors,cmd,tele):
    """New non-overlapping windows, hide two consecutive 0x77 anchors.
    Same recording; not independent external validation; no tuning on these cases.
    """
    ids=[s['index'] for s in cmd];tp={a['destination_index'] for a in tele};counts=collections.Counter();rows=[];i=0
    while i+3<len(anchors):
        aa=anchors[i:i+4];a,b,c,d=aa;cuts=[bisect.bisect_left(ids,x['index']) for x in aa];cuts[0]=bisect.bisect_right(ids,a['index'])
        if b['kind']!='0x77' or c['kind']!='0x77' or any(x['index'] in tp for x in aa[1:]) or not all(x<y for x,y in zip(cuts,cuts[1:])):i+=1;continue
        i+=4;steps=cmd[cuts[0]:cuts[-1]];r=graph.solve(a['xyz'],steps,d['xyz'],start_facing=a.get('direction'));counts['windows']+=1;counts[r['status']]+=1;hit=[];pred=[]
        for x,cut in zip((b,c),cuts[1:3]):
            opts=r['positions'][cut-cuts[0]-1]['possible_xyz'] if r['status']=='reachable' else [];ok=x['xyz'] in opts;hit.append(ok);pred.append(dict(withheld=x,candidates=opts));counts['hidden_positions']+=1;counts['includes_actual']+=ok;counts['singleton']+=len(opts)==1;counts['correct_singleton']+=len(opts)==1 and ok
        counts['both_actual_included']+=all(hit);rows.append(dict(start=a,end=d,hidden=pred,status=r['status'],command_count=len(steps)))
    return dict(counts),rows

def constraint_audit(graph,intervals,commands,effects,interactions):
    """Soft evidence diagnostics. Evaluate each interaction independently; no playback output."""
    cmd={s['index']:s for s in commands};counts=collections.Counter();rows=[]
    for r in intervals:
        a,b=r['start'],r['end'];ids=r['command_indices']
        if r['status']=='no_path':
            dist=max(abs(a['xyz'][i]-b['xyz'][i]) for i in (0,1));kind='xy_exceeds_command_count' if dist>len(ids) else 'other_model_constraint';counts[kind+'_intervals']+=1;counts[kind+'_commands']+=len(ids)
        if r['status']!='reachable':continue
        for e in effects+interactions:
            if not a['index']<e['index']<b['index']:continue
            slot=bisect.bisect_left(ids,e['index'])-1
            if slot<0:opts=[a['xyz']]
            else:opts=r['positions'][slot]['possible_xyz']
            if e['kind']=='attached_effect':
                counts['attached_effects_checked']+=1;counts['attached_effect_exact_xyz_in_envelope']+=e['xyz'] in opts
                continue
            # A successful pickup constrains distance, not a known exact standing tile.
            hits=[q for q in opts if in_region(q,e)]
            rr=graph.solve(a['xyz'],[cmd[i] for i in ids],b['xyz'],start_facing=a.get('direction'),max_offset=1,turn_required=False,regions={slot:[e]})
            rows.append(dict(evidence=e,start=a,end=b,possible_xyz_before=len(opts),possible_xyz_in_pickup_region=len(hits),constrained_status=rr['status'],possible_xyz_after=rr['positions'][slot]['possible_xyz'] if slot>=0 and rr['status']=='reachable' else [a['xyz']] if rr['status']=='reachable' else []))
    return dict(counts),rows

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('rpv',type=Path);p.add_argument('original',type=Path);p.add_argument('base',type=Path);p.add_argument('assets',type=Path);p.add_argument('previous',type=Path);p.add_argument('output',type=Path);p.add_argument('--ctf-flag-art',type=lambda x:int(x,0));a=p.parse_args()
    s=ReplaySession(a.rpv);boot=json.loads((a.original/'bootstrap.json').read_text());raw=json.loads((a.original/'clip.json').read_text());base=json.loads((a.base/'clip.json').read_text())
    if s.sha256!=boot['recording_sha256'] or raw['bootstrap_sha256']!=digest(a.original/'bootstrap.json') or base['bootstrap_sha256']!=raw['bootstrap_sha256']:raise ValueError('Recording/bootstrap mismatch')
    _,anchors,cmd,fx,g,w,samples,_,_,_,_,tele,inter=evidence(s,boot,raw,base,a.ctf_flag_art)
    player=boot['world']['player_serial'];locations={xyz(m) for m in boot['world']['mobiles'] if m['serial']!=player and m['body'] in (400,401)}
    for ev in s.events[boot['packet_index']:]:
        v=position(packet_bytes(s,ev))
        if v and v[0]!=player and v[3] in (400,401):locations.add(v[1])
    expanded,geo=expand_graph(a.assets,boot['map_index'],g,locations);graph=Graph(expanded)
    parity,pr=evaluate(graph,anchors,cmd,tele,json.loads((a.previous/'holdout.json').read_text()));print('parity',parity,flush=True)
    longer,lr=longer_holdout(graph,anchors,cmd,tele);print('longer',longer,flush=True)
    direct,dr=audit(graph,anchors,cmd);print('direct',direct,flush=True)
    enhanced,er=audit(graph,sorted(anchors+tele,key=lambda x:x['index']),cmd);print('teleport',enhanced,flush=True)
    broad,br=audit(graph,sorted(anchors+tele,key=lambda x:x['index']),cmd,max_offset=1,turn_required=False);print('broad',broad,flush=True)
    # The broad envelope is a sensitivity analysis; it may contain physically impossible paths.
    for narrow,wide in zip(er,br):
        assert narrow['command_indices']==wide['command_indices']
        if narrow['status']==wide['status']=='reachable':
            for x,y in zip(narrow['positions'],wide['positions']):assert set(x['possible_xyz'])<=set(y['possible_xyz'])
    constraints,interaction_rows=constraint_audit(graph,br,cmd,fx,inter);print('constraints',constraints,flush=True)
    report=dict(recording_sha256=s.sha256,geometry=geo,development_benchmark=parity,longer_holdout=longer,direct_anchor_audit=direct,teleport_assisted_audit=enhanced,broad_teleport_assisted_audit=broad,constraint_audit=constraints,interaction_diagnostics=interaction_rows,movement_inference_applied=False,limitations=['Exact-heading turn-first conditional model, not a historical client implementation.','Absolute packets can reposition, not just confirm movement; paired teleport origin is inferred.','Modern geometry and remote observed transitions can be incorrect for historical local motion.','New holdout windows from same RPV, not external validation.'])
    a.output.mkdir(parents=True,exist_ok=True)
    for name,data in [('report',report),('parity',pr),('longer_holdout',lr),('direct_intervals',dr),('teleport_intervals',er),('broad_teleport_intervals',br)]:write(a.output/(name+'.json'),data)
if __name__=='__main__':main()
