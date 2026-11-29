"""Diagonal edge constraints and observed-transition validation; diagnostic only."""
from rpv_movement_reconstruction_v80 import *
from functools import lru_cache

class CornerView:
    def __init__(self,graph,view,policy):
        if policy not in ('dynamic_both','dynamic_either','supported_both','supported_either'):raise ValueError(policy)
        self.graph=graph;self.view=view;self.policy=policy
    def blocked(self,q,k):return self.view.blocked(q,k)
    @lru_cache(maxsize=250000)
    def supports(self,a,b):
        """Two possible cardinal detours as a proxy for corner clearance."""
        dx,dy=b[0]-a[0],b[1]-a[1];out=[]
        for h in (DIRECTIONS.index((dx,0)),DIRECTIONS.index((0,dy))):
            out.append(tuple(c for c in self.graph.out.get(a,[()]*8)[h] if b in self.graph.out.get(c,[()]*8)[DIRECTIONS.index((b[0]-c[0],b[1]-c[1]))]))
        return tuple(out)
    def edge_blocked(self,a,b,k):
        dx,dy=b[0]-a[0],b[1]-a[1]
        if not dx or not dy:return False
        if self.policy.startswith('dynamic'):
            flags=[all(self.blocked((x,y,z),k) for z in {a[2],b[2]}) for x,y in ((b[0],a[1]),(a[0],b[1]))]
        else:flags=[not any(not self.blocked(c,k) for c in ss) for ss in self.supports(a,b)]
        return any(flags) if self.policy.endswith('either') else all(flags)

def main():
    p=argparse.ArgumentParser(description=__doc__)
    for k in ('rpv','original','base','assets','v77','v79','v80','output'):p.add_argument(k,type=Path)
    a=p.parse_args();s=ReplaySession(a.rpv);boot=json.loads((a.original/'bootstrap.json').read_text());raw=json.loads((a.original/'clip.json').read_text());base=json.loads((a.base/'clip.json').read_text());assert s.sha256==boot['recording_sha256'] and raw['bootstrap_sha256']==digest(a.original/'bootstrap.json')==base['bootstrap_sha256']
    for folder in (a.v77,a.v79,a.v80):assert json.loads((folder/'report.json').read_text())['recording_sha256']==s.sha256
    _,anchors,commands,fx,g,_,samples,_,_,_,_,tele,_=evidence(s,boot,raw,base);player=boot['world']['player_serial'];_,_,_,ghost_edges=packet_audit(s,boot,raw)
    loc={xyz(m) for m in boot['world']['mobiles'] if m['serial']!=player and m['body'] in LIVING}
    for e in s.events[boot['packet_index']:]:
        v=position(packet_bytes(s,e))
        if v and v[0]!=player and v[3] in LIVING:loc.add(v[1])
    expanded,_=expand_graph(a.assets,boot['map_index'],g,loc);graph,_=shared_graph(expanded,ghost_edges);tiles=TileDataBank(a.assets);classify=classifier(tiles,ctf=True);timeline=ObstacleTimeline(boot,base,classify);explicit=ObstacleTimeline(boot,raw,classify,True,retain_open_maze=True);effects=fx+projectile_evidence(s,player,boot['packet_index'])
    def views(t,body):return {name:CornerView(graph,t.view(body),name) for name in ('dynamic_both','dynamic_either','supported_both','supported_either')}
    observed=[r for r in remote_endpoints(s,boot) if r[3][0]!=r[4][0] and r[3][1]!=r[4][1]];violations={}
    for name,view in views(timeline,400).items():
        bad=[dict(index=k,time_ms=t,serial=ss,source=src,xyz=q) for k,t,ss,src,q,b in observed if view.edge_blocked(src,q,k)];violations[name]=bad
    door_art=sorted({i['art'] for i in boot['world']['items'] if i['parent']==0 and tiles.item(i['art']) and tiles.item(i['art']).flags&DOOR}|{i['art'] for e in raw['events'] for i in e['items_upsert'] if i['parent']==0 and tiles.item(i['art']) and tiles.item(i['art']).flags&DOOR})
    cmd={c['index']:c for c in commands};old=json.loads((a.v80/'command_timeline.json').read_text());tl={r['index']:r for r in old};rows=json.loads((a.v79/'intervals.json').read_text());counts=collections.defaultdict(collections.Counter);conflicts=[]
    print('remote diagonal',len(observed),{k:len(v) for k,v in violations.items()},flush=True)
    cached={(name,body):view for body in (400,402) for name,view in views(timeline,body).items()}
    for r in rows:
        start,end=r['start'],r['end'];steps=[cmd[i] for i in r['command_indices']];body=402 if r['life_state']=='ghost' else 400
        for name in ('dynamic_both','dynamic_either','supported_both','supported_either'):
            view=cached[name,body]
            yes,rs,n=assisted(graph,start,end,steps,effects,prefix=r['prefix'],wall=view);k=counts[name];k['commands']+=len(steps);k['reachable_commands']+=len(steps) if yes['status']=='reachable' else 0
            if yes['status']!='reachable':
                if r['wall_status']=='reachable':k['lost_intervals']+=1;k['lost_commands']+=len(steps);conflicts.append(dict(model=name,start=start,end=end,count=len(steps),reason=yes['status']))
                continue
            k['effect_conflict_intervals']+=n>0 and not rs
            for i,c in enumerate(steps):
                row=tl[c['index']];pre=set(map(tuple,row.get('volume_collision_candidate_xyz',[])));w=set(map(tuple,opts(yes,[],i)));joint=set(map(tuple,opts(yes,rs,i)));assert joint<=w<=pre
                k['narrowed_wall_only_commands']+=w<pre;k['wall_only_memberships_removed']+=len(pre)-len(w);k['joint_singletons']+=len(joint)==1
                prev_joint=set(map(tuple,row.get('volume_collision_effect_candidate_xyz',[])));k['joint_candidate_growth_commands']+=bool(joint-prev_joint);k['joint_narrowed_commands']+=joint<prev_joint;k['joint_memberships_removed']+=len(prev_joint-joint)
                if name=='dynamic_either':row['corner_dynamic_either_candidate_xyz']=sorted(w);row['corner_dynamic_either_effect_candidate_xyz']=sorted(joint)
    results={};detail={}
    for label,windows in [('standard',[(r['start'],r['end'],[r['hidden']]) for r in json.loads((a.v77/'standard_with_projectiles.json').read_text())]),('longer',[(r['start'],r['end'],[x['hidden'] for x in r['hidden']]) for r in json.loads((a.v77/'longer_with_projectiles.json').read_text())])]:
        results[label]={};detail[label]={}
        for name,view in views(explicit,400).items():
            h,hr=compare_holdout(graph,windows,commands,effects,view);results[label][name]=h['shared_explicit_walls'];detail[label][name]=hr
    report=dict(recording_sha256=s.sha256,door_flagged_ground_art=door_art,obstacle_intervals=dict(timeline.counts),remote_diagonal_steps=len(observed),remote_edge_conflicts={k:len(v) for k,v in violations.items()},full_recording={k:dict(v) for k,v in counts.items()},holdouts=results,movement_inference_applied=False,limitations=['Corner policies are competing hypotheses, not historical client proof.','Dynamic check tests both source and destination foot heights at each cardinal side.','Supported check requires a candidate two-cardinal-edge detour; missing geometry is not necessarily impassable.','Observed remote edges participate in building the graph; this audit is not independent.','No candidate paths promoted to native playback.'])
    a.output.mkdir(parents=True,exist_ok=True)
    for name,value in [('report',report),('remote_conflicts',violations),('interval_conflicts',conflicts),('command_timeline',old),('holdout_details',detail)]:write(a.output/(name+'.json'),value)
    print(json.dumps(report,indent=2))
if __name__=='__main__':main()
