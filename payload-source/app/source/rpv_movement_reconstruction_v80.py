"""Typed obstacle lifetimes and vertical collision hypotheses. Diagnostic only.
A house-door exception requires explicit classification, not all ghosts/all doors.
Ground-item layer only; static/multi house doors require a later geometry adapter.
"""
from rpv_movement_reconstruction_v79 import *
from uo_equipment import TileDataBank

DOOR=0x20000000
IMPASSABLE=0x40

class ObstacleTimeline:
    def __init__(self,boot,feed,classify,explicit_only=False,retain_open_maze=False):
        self.tiles=collections.defaultdict(list);active={};self.counts=collections.Counter()
        def close(s,k):
            if s in active:
                q,kind,height,b=active.pop(s)
                if k>b:self.tiles[q[:2]].append((b,k,q[2],q[2]+height,kind));self.counts[kind]+=1
        def up(i,k):
            s=i['serial'];c=classify(i);v=(xyz(i),*c) if c else None
            if s in active and active[s][:3]!=v:close(s,k)
            if v and s not in active:active[s]=(*v,k)
        for i in boot['world']['items']:up(i,boot['packet_index']-1)
        for e in feed['events']:
            k=e['index']
            for s in e['items_remove']:close(s,k)
            for i in e['items_upsert']:up(i,k)
        if feed['events']:
            for s in list(active):
                if not explicit_only or (retain_open_maze and active[s][1]=='maze_wall'):close(s,feed['events'][-1]['index']+1)
    def view(self,body,*,volume=True,include_maze=True,clearance=0):
        return CollisionView(self,body,volume,include_maze,clearance)

class CollisionView:
    def __init__(self,timeline,body,volume,include_maze,clearance):
        self.timeline=timeline;self.ghost=life(body)=='ghost';self.volume=volume;self.maze=include_maze;self.clearance=clearance
    def blocked(self,q,k):
        for a,b,lo,hi,kind in self.timeline.tiles.get(q[:2],()):
            if not a<=k<b or (kind=='maze_wall' and not self.maze) or (kind=='house_door' and self.ghost):continue
            if self.volume:
                # Feet within wall volume; touching exact top is allowed. Optional
                # body clearance hypothesis, not historical client proof.
                if q[2]<hi and q[2]+max(1,self.clearance)>lo:return True
            elif q[2]==lo:return True
        return False

def classifier(tiles,*,ctf=False,house_door_art=()):
    confirmed=set(house_door_art)
    def classify(i):
        if i['parent']!=0:return None
        td=tiles.item(i['art'])
        if not td:return None
        if is_wall(i):return ('spell_wall',max(1,td.height)) if td.flags&IMPASSABLE else None
        if ctf and i['art'] in (0x80,0x3e) and i['hue'] and td.flags&IMPASSABLE:return ('maze_wall',max(1,td.height))
        if td.flags&DOOR and td.flags&IMPASSABLE:return ('house_door' if i['art'] in confirmed else 'unclassified_door',max(1,td.height))
        return None
    return classify

def remote_endpoints(s,boot):
    last={m['serial']:(xyz(m),m['body'],0) for m in boot['world']['mobiles']};player=boot['world']['player_serial'];out=[]
    for k,e in enumerate(s.events[boot['packet_index']:],boot['packet_index']):
        b=packet_bytes(s,e);t=e['time_ms'];v=position(b)
        if b[0]==0x1d and len(b)==5:last.pop(int.from_bytes(b[1:5],'big'),None)
        if not v:continue
        ss,q,d,body=v;prev=last.get(ss);last[ss]=(q,body,t)
        if ss!=player and b[0]==0x77 and prev and prev[1] in LIVING and body in LIVING and 0<=t-prev[2]<=750 and (q[0]-prev[0][0],q[1]-prev[0][1]) in DIRECTIONS and abs(q[2]-prev[0][2])<=5:
            out.append((k,t,ss,prev[0],q,body))
    return out

def main():
    p=argparse.ArgumentParser(description=__doc__)
    for k in ('rpv','original','base','assets','v75','v77','v79','output'):p.add_argument(k,type=Path)
    a=p.parse_args();s=ReplaySession(a.rpv);boot=json.loads((a.original/'bootstrap.json').read_text());raw=json.loads((a.original/'clip.json').read_text());base=json.loads((a.base/'clip.json').read_text());assert s.sha256==boot['recording_sha256'] and raw['bootstrap_sha256']==digest(a.original/'bootstrap.json')==base['bootstrap_sha256']
    for folder in (a.v75,a.v77,a.v79):assert json.loads((folder/'report.json').read_text())['recording_sha256']==s.sha256
    _,anchors,commands,fx,g,_,samples,_,_,_,_,tele,_=evidence(s,boot,raw,base);player=boot['world']['player_serial'];_,_,_,ghost_edges=packet_audit(s,boot,raw)
    loc={xyz(m) for m in boot['world']['mobiles'] if m['serial']!=player and m['body'] in LIVING}
    for e in s.events[boot['packet_index']:]:
        v=position(packet_bytes(s,e))
        if v and v[0]!=player and v[3] in LIVING:loc.add(v[1])
    expanded,_=expand_graph(a.assets,boot['map_index'],g,loc);graph,_=shared_graph(expanded,ghost_edges);tiles=TileDataBank(a.assets);classify=classifier(tiles,ctf=True);timeline=ObstacleTimeline(boot,base,classify);explicit=ObstacleTimeline(boot,raw,classify,True,retain_open_maze=True);effects=fx+projectile_evidence(s,player,boot['packet_index'])
    def views(t,body):return dict(exact_spell=t.view(body,volume=False,include_maze=False),volume_spell=t.view(body,include_maze=False),volume_maze=t.view(body),clearance15=t.view(body,clearance=15))
    observed=remote_endpoints(s,boot);violations={}
    for name,view in views(timeline,400).items():
        bad=[dict(index=k,time_ms=t,serial=ss,source=src,xyz=q) for k,t,ss,src,q,b in observed if view.blocked(q,k)];violations[name]=bad
    door_art=sorted({i['art'] for i in boot['world']['items'] if i['parent']==0 and tiles.item(i['art']) and tiles.item(i['art']).flags&DOOR}|{i['art'] for e in raw['events'] for i in e['items_upsert'] if i['parent']==0 and tiles.item(i['art']) and tiles.item(i['art']).flags&DOOR})
    cmd={c['index']:c for c in commands};old=json.loads((a.v79/'command_timeline.json').read_text());tl={r['index']:r for r in old};rows=json.loads((a.v79/'intervals.json').read_text());counts=collections.defaultdict(collections.Counter);conflicts=[]
    for r in rows:
        start,end=r['start'],r['end'];steps=[cmd[i] for i in r['command_indices']];body=402 if r['life_state']=='ghost' else 400
        for name,view in views(timeline,body).items():
            if name=='exact_spell':continue
            yes,rs,n=assisted(graph,start,end,steps,effects,prefix=r['prefix'],wall=view);k=counts[name];k['commands']+=len(steps);k['reachable_commands']+=len(steps) if yes['status']=='reachable' else 0
            if yes['status']!='reachable':
                if r['wall_status']=='reachable':k['lost_intervals']+=1;k['lost_commands']+=len(steps);conflicts.append(dict(model=name,start=start,end=end,count=len(steps),reason=yes['status']))
                continue
            k['effect_conflict_intervals']+=n>0 and not rs
            for i,c in enumerate(steps):
                row=tl[c['index']];pre=set(map(tuple,row.get('shared_collision_candidate_xyz',[])));w=set(map(tuple,opts(yes,[],i)));joint=set(map(tuple,opts(yes,rs,i)));assert joint<=w<=pre
                k['narrowed_wall_only_commands']+=w<pre;k['wall_only_memberships_removed']+=len(pre)-len(w);k['joint_singletons']+=len(joint)==1
                prev_joint=set(map(tuple,row.get('shared_collision_effect_candidate_xyz',[])));k['joint_candidate_growth_commands']+=bool(joint-prev_joint);k['joint_narrowed_commands']+=joint<prev_joint;k['joint_memberships_removed']+=len(prev_joint-joint)
                if name=='volume_maze':row['volume_collision_candidate_xyz']=sorted(w);row['volume_collision_effect_candidate_xyz']=sorted(joint)
    results={};detail={}
    for label,windows in [('standard',[(r['start'],r['end'],[r['hidden']]) for r in json.loads((a.v77/'standard_with_projectiles.json').read_text())]),('longer',[(r['start'],r['end'],[x['hidden'] for x in r['hidden']]) for r in json.loads((a.v77/'longer_with_projectiles.json').read_text())])]:
        results[label]={};detail[label]={}
        for name,view in views(explicit,400).items():
            h,hr=compare_holdout(graph,windows,commands,effects,view);results[label][name]=h['shared_explicit_walls'];detail[label][name]=hr
    report=dict(recording_sha256=s.sha256,door_flagged_ground_art=door_art,obstacle_intervals=dict(timeline.counts),remote_endpoints=len(observed),remote_conflicts={k:len(v) for k,v in violations.items()},full_recording={k:dict(v) for k,v in counts.items()},holdouts=results,movement_inference_applied=False,limitations=['Door exception only for explicitly classified impassable house door graphics; no house-door examples here, static and multi door support not implemented.','Colored CTF wall graphics only; foot-volume and head clearance are hypotheses. Touching top allowed.','Observed remote conflicts are diagnostic; corrected lifecycle data is not independent of movement observations.','Raw holdout includes closed spell lifetimes and open or closed colored maze wall lifetimes, no inferred spell removals.','No native changes.'])
    a.output.mkdir(parents=True,exist_ok=True)
    for name,value in [('report',report),('remote_conflicts',violations),('interval_conflicts',conflicts),('command_timeline',old),('holdout_details',detail)]:write(a.output/(name+'.json'),value)
    print(json.dumps(report,indent=2))
if __name__=='__main__':main()
