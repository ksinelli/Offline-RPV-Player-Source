"""Shared life-state collision audit; no native playback changes."""
from rpv_movement_reconstruction_v78 import *
from rpv_movement_reconstruction_v75 import ALL,edge_blocked
from rpv_movement_reconstruction_v71 import in_region
from rpv_movement_reconstruction_v77 import projectile_evidence
from rpv_movement_reconstruction_v76 import union_at

def open_prefix(graph,start,steps,*,start_facing=None,regions=None,max_offset=0,turn_required=True,wall=None,max_total_xyz=1000000,max_layer_xyz=20000):
    """Conditional envelope with unrestricted final XYZ, not relocation destination."""
    regions=regions or {};sc=ALL if start_facing is None else 1<<(start_facing&7)
    def allowed(q,i):return all(in_region(q,r) for r in regions.get(i-1,()))
    def fail(status):return dict(status=status,positions=[])
    if not allowed(start,0):return fail('no_path')
    layers=[{start:sc}];total=1
    hs=[tuple(h for h in range(8) if min((h-s['direction'])%8,(s['direction']-h)%8)<=max_offset) for s in steps]
    for i,s in enumerate(steps):
        bit=1<<s['direction'];nxt={}
        def add(q,m):
            if m and allowed(q,i+1):nxt[q]=nxt.get(q,0)|m
        for q,m in layers[-1].items():
            add(q,m|bit)
            if not turn_required or m&bit:
                for h in hs[i]:
                    for b in graph.out.get(q,[()]*8)[h]:
                        if not edge_blocked(wall,q,b,s['time_ms']):add(b,1<<h)
        if not nxt:return fail('no_path')
        total+=len(nxt)
        if len(nxt)>max_layer_xyz or total>max_total_xyz:return fail('resource_limit')
        layers.append(nxt)
    viable=layers[-1];rows=[None]*len(steps)
    for i in range(len(steps)-1,-1,-1):
        s=steps[i];bit=1<<s['direction'];prev={}
        rows[i]=dict(index=s['index'],time_ms=s['time_ms'],possible_xyz=sorted(viable))
        def add(q,m):
            m &= layers[i].get(q,0)
            if m:prev[q]=prev.get(q,0)|m
        for q,m in viable.items():
            add(q,ALL if m&bit else m)
            for h in hs[i]:
                if m&(1<<h) and not (wall and wall.blocked(q,s['time_ms'])):
                    for a in graph.inc.get(q,[()]*8)[h]:
                        if not edge_blocked(wall,a,q,s['time_ms']):add(a,bit if turn_required else ALL)
        viable=prev
    assert viable.get(start,0)&sc
    return dict(status='reachable',positions=rows,forward_xyz=total)

class OrderedWalls:
    """Exact XYZ occupancy in packet order, not full height or LOS collision."""
    def __init__(self,boot,feed,explicit_only=False):
        self.tiles=collections.defaultdict(list)
        active={i['serial']:(xyz(i),boot['packet_index']-1) for i in boot['world']['items'] if is_wall(i)}
        def close(s,k):
            if s in active:
                q,b=active.pop(s)
                if k>b:self.tiles[q].append((b,k))
        for e in feed['events']:
            k=e['index']
            for s in e['items_remove']:close(s,k)
            for i in e['items_upsert']:
                s=i['serial'];q=xyz(i)
                if s in active and (not is_wall(i) or active[s][0]!=q):close(s,k)
                if is_wall(i) and s not in active:active[s]=(q,k)
        if not explicit_only and feed['events']:
            for s in list(active):close(s,feed['events'][-1]['index']+1)
    def blocked(self,q,k):return any(a<=k<b for a,b in self.tiles.get(q,()))

def shared_graph(expanded,ghost_edges):
    g=collections.defaultdict(set,{q:set(bs) for q,bs in expanded.items()});added=0
    for q,bs in ghost_edges.items():
        for b in bs:
            if b not in g[q]:g[q].add(b);added+=1
    return Graph(g),added

def solve(graph,a,b,steps,*,prefix=False,wall=None,regions=None,strict=False):
    # Existing Graph collision API takes time_ms. Pass packet index internally
    # to disambiguate same-millisecond events, restore actual time on output.
    ss=[dict(c,time_ms=c['index']) for c in steps];kw=dict(start_facing=a.get('direction'),max_offset=0 if strict else 1,turn_required=strict,wall=wall,regions=regions)
    r=open_prefix(graph,tuple(a['xyz']),ss,**kw) if prefix else graph.solve(tuple(a['xyz']),ss,tuple(b['xyz']),**kw)
    for row,c in zip(r['positions'],steps):row['time_ms']=c['time_ms']
    return r

def assisted(graph,a,b,steps,effects,*,prefix=False,wall=None,strict=False):
    base=solve(graph,a,b,steps,prefix=prefix,wall=wall,strict=strict);ids=[c['index'] for c in steps];ee=[e for e in effects if a['index']<e['index']<b['index']];valid=[]
    if base['status']=='reachable' and ee:
        for lag in range(3):
            regions=collections.defaultdict(list)
            for e in ee:regions[max(-1,bisect.bisect_left(ids,e['index'])-1-lag)].append(dict(xyz=e['xyz'],radius_xy=0,radius_z=0))
            r=solve(graph,a,b,steps,prefix=prefix,wall=wall,regions=regions,strict=strict)
            if r['status']=='reachable':valid.append((lag,r))
    return base,valid,len(ee)

def opts(base,valid,i):
    if base['status']!='reachable':return []
    return union_at(valid,i) if valid else base['positions'][i]['possible_xyz']

def compare_holdout(graph,windows,commands,effects,wall):
    ids=[c['index'] for c in commands];stats=collections.defaultdict(collections.Counter);rows=[]
    for a,b,hidden in windows:
        lo=bisect.bisect_right(ids,a['index']);hi=bisect.bisect_left(ids,b['index']);steps=commands[lo:hi];result={}
        for name,w in [('shared_no_wall',None),('shared_explicit_walls',wall)]:
            base,rs,_=assisted(graph,a,b,steps,effects,wall=w,strict=True);result[name]=[]
            for h in hidden:
                slot=bisect.bisect_left(ids,h['index'])-lo-1;truth=tuple(h['xyz']);choices=opts(base,[(l,r) for l,r in rs if l==0],slot) if slot>=0 else [tuple(a['xyz'])] if base['status']=='reachable' else []
                k=stats[name];k['total']+=1;k['includes_truth']+=truth in choices;k['correct_singleton']+=len(choices)==1 and truth in choices;k['wrong_singleton']+=len(choices)==1 and truth not in choices;k['unresolved']+=not choices
                result[name].append(dict(hidden=h,candidates=choices))
        rows.append(dict(start=a,end=b,results=result))
    return {k:dict(v) for k,v in stats.items()},rows

def main():
    p=argparse.ArgumentParser(description=__doc__)
    for k in ('rpv','original','base','assets','v75','v77','v78','output'):p.add_argument(k,type=Path)
    a=p.parse_args();s=ReplaySession(a.rpv);boot=json.loads((a.original/'bootstrap.json').read_text());raw=json.loads((a.original/'clip.json').read_text());base=json.loads((a.base/'clip.json').read_text());assert s.sha256==boot['recording_sha256'] and raw['bootstrap_sha256']==digest(a.original/'bootstrap.json')==base['bootstrap_sha256']
    for folder in (a.v75,a.v77,a.v78):assert json.loads((folder/'report.json').read_text())['recording_sha256']==s.sha256
    _,anchors,commands,fx,g,_,samples,_,_,_,_,tele,_=evidence(s,boot,raw,base);player=boot['world']['player_serial'];body=next(m['body'] for m in boot['world']['mobiles'] if m['serial']==player)
    cycles=local_lifecycles(anchors,body);boundaries,_=relocation_boundaries(anchors,cycles);_,_,ghost_obs,ghost_edges=packet_audit(s,boot,raw)
    loc={xyz(m) for m in boot['world']['mobiles'] if m['serial']!=player and m['body'] in LIVING}
    for e in s.events[boot['packet_index']:]:
        v=position(packet_bytes(s,e))
        if v and v[0]!=player and v[3] in LIVING:loc.add(v[1])
    expanded,_=expand_graph(a.assets,boot['map_index'],g,loc);graph,added=shared_graph(expanded,ghost_edges);wall=OrderedWalls(boot,base);explicit=OrderedWalls(boot,raw,True);effects=fx+projectile_evidence(s,player,boot['packet_index'])
    cmd={c['index']:c for c in commands};old=json.loads((a.v78/'command_timeline_with_life_state.json').read_text());tl={r['index']:r for r in old};previous=json.loads((a.v75/'broad_teleport_intervals.json').read_text());stats=collections.defaultdict(collections.Counter);rows=[]
    for r in previous:
        start,end=r['start'],r['end'];steps=[cmd[i] for i in r['command_indices']];mode=tl[steps[0]['index']]['life_state_at_latest_absolute_anchor'];prefix=bool(boundaries.get(end['index'])) or (r['status']!='reachable' and any(tl[c['index']]['status']=='relocation_prefix' for c in steps));k=stats[mode];k['intervals']+=1;k['commands']+=len(steps)
        no=solve(graph,start,end,steps,prefix=prefix);yes,rs,n=assisted(graph,start,end,steps,effects,prefix=prefix,wall=wall);k['no_wall_reachable_commands']+=len(steps) if no['status']=='reachable' else 0;k['wall_reachable_commands']+=len(steps) if yes['status']=='reachable' else 0;k['wall_conflict_intervals']+=no['status']=='reachable' and yes['status']!='reachable';k['effect_conflict_intervals']+=yes['status']=='reachable' and n>0 and not rs
        if yes['status']=='reachable':
            for i,c in enumerate(steps):
                pre=set(opts(no,[],i));w=set(opts(yes,[],i));joint=set(opts(yes,rs,i));assert joint<=w<=pre
                row=tl[c['index']];row['shared_collision_candidate_xyz']=sorted(w);row['shared_collision_effect_candidate_xyz']=sorted(joint);k['wall_narrowed_commands']+=w<pre;k['effect_narrowed_commands']+=joint<w;k['joint_singletons']+=len(joint)==1;k['removed_wall_candidates']+=len(pre)-len(w);k['removed_effect_candidates']+=len(w)-len(joint)
                if not row['candidate_xyz'] and not row.get('life_aware_candidate_xyz'):k['newly_covered_commands']+=1
        rows.append(dict(start=start,end=end,life_state=mode,prefix=prefix,command_indices=r['command_indices'],no_wall_status=no['status'],wall_status=yes['status'],effect_count=n,feasible_lags=[l for l,_ in rs]))
    windows=[(r['start'],r['end'],[r['hidden']]) for r in json.loads((a.v77/'standard_with_projectiles.json').read_text())];h,hr=compare_holdout(graph,windows,commands,effects,explicit)
    longer=[(r['start'],r['end'],[x['hidden'] for x in r['hidden']]) for r in json.loads((a.v77/'longer_with_projectiles.json').read_text())];lh,lhr=compare_holdout(graph,longer,commands,effects,explicit)
    report=dict(recording_sha256=s.sha256,shared_ghost_edges_added=added,observed_ghost_edges=sum(map(len,ghost_edges.values())),by_life_state={k:dict(v) for k,v in stats.items()},standard_holdout=h,longer_holdout=lh,movement_inference_applied=False,limitations=['Same CTF movement rules for ghosts and living; no ghost-specific collision bypass.','Shared graph is permissive; modern asset geometry is not proof of historical static collision.','Exact XYZ wall occupancy only, not full height/diagonal collision. Corrected feed includes inferred removals; holdouts use only raw closed wall lifecycles.','Effect lag alternatives are hypotheses; failed constraints remain diagnostic.','No changes to native playback.'])
    a.output.mkdir(parents=True,exist_ok=True)
    for name,val in [('report',report),('intervals',rows),('command_timeline',old),('standard_holdout',hr),('longer_holdout',lhr)]:write(a.output/(name+'.json'),val)
    print(json.dumps(report,indent=2))
if __name__=='__main__':main()
