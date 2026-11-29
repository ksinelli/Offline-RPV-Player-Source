"""Stamina and mobile occupancy hypotheses. Diagnostic only; no native changes.
Rules from historical player's account; RunUO CheckShove corroborates the
full-stamina destination rule, not the exact Defiance regional configuration.
Raw observations are not proof of server-time occupancy or stamina.
"""
from rpv_movement_reconstruction_v81 import *
from rpv_inspector import parse_world_snapshot

SHOVE_IDS={1019042,1019043}

def stamina_packet(b,player):
    if b[0]==0xa3 and len(b)==9 and int.from_bytes(b[1:5],'big')==player:
        maximum,current=int.from_bytes(b[5:7],'big'),int.from_bytes(b[7:9],'big')
    elif b[0]==0x11 and len(b)>=58 and b[42] in (1,2,3,4,5,6) and int.from_bytes(b[3:7],'big')==player:
        current,maximum=int.from_bytes(b[50:52],'big'),int.from_bytes(b[52:54],'big')
    else:return None
    return (current,maximum) if 0<=current<=maximum and maximum>0 else None

def shove_message(b):
    return len(b)>=50 and b[0]==0xc1 and b[3:7]==b'\xff'*4 and int.from_bytes(b[14:18],'big') in SHOVE_IDS

def occupancy_rule(a,b,*,stamina,occupied,ruleset='unknown',mover_ghost=False):
    """Known occupancy only. None stamina/unknown rules => no hard rejection.
    occupied(q) excludes ghosts and unknown/nonblocking entities. The diagonal
    rule is limited to the user's explicit two-occupied-side example.
    Returns (allowed, extra_shove_cost, reason). Cost=None means unknown.
    Does not model general fatigue or regeneration.
    """
    if ruleset not in ('felucca','trammel','unknown'):raise ValueError(ruleset)
    if a==b:return True,0,'hold'
    if ruleset=='trammel' or mover_ghost:return True,0,'free_mobile_movement'
    dest=occupied(b);dx,dy=b[0]-a[0],b[1]-a[1]
    sides=bool(dx and dy and occupied((b[0],a[1],a[2])) and occupied((a[0],b[1],a[2])))
    if not dest and not sides:return True,0,'no_known_mobile_obstruction'
    if ruleset=='unknown' or stamina is None:return True,None,'uncertain_mobile_obstruction'
    current,maximum=stamina
    if current<maximum:return False,0,'not_full_destination' if dest else 'not_full_diagonal'
    return True,10 if dest else 0,'shove_destination' if dest else 'diagonal_clear_at_full'

class Observations:
    def __init__(self,s,boot,*,blocking_bodies=LIVING):
        player=boot['world']['player_serial'];self.player=player;self.commands={};self.vitals=[];self.shoves=[];self.body_counts=collections.Counter();self.blocking_bodies=set(blocking_bodies)-GHOSTS
        state={m['serial']:(xyz(m),m['body'],0,-1) for m in boot['world']['mobiles'] if m['serial']!=player}
        st=parse_world_snapshot(s.info)['player_start_stats'];latest=(st['stamina'],st['stamina_max'],0,-1,'snapshot');self.vitals.append(latest)
        for k,e in enumerate(s.events):
            b=packet_bytes(s,e);t=e['time_ms'];op=b[0];v=position(b)
            if v and v[0]!=player:
                ss,q,d,body=v;state[ss]=(q,body,t,k);self.body_counts[body]+=1
            if op==0x1d and len(b)==5:state.pop(int.from_bytes(b[1:5],'big'),None)
            if op==0xaf and len(b)==13:state.pop(int.from_bytes(b[1:5],'big'),None)
            val=stamina_packet(b,player)
            if val is not None:latest=(*val,t,k,hex(op));self.vitals.append(latest)
            if shove_message(b):self.shoves.append(dict(index=k,time_ms=t,cliloc=int.from_bytes(b[14:18],'big')))
            if op==0x97:
                self.commands[k]=dict(index=k,time_ms=t,direction=b[1]&7,stamina=latest,occupants=tuple((ss,q,body,t-when,j) for ss,(q,body,when,j) in state.items() if 0<=t-when<=1000))
        for r in self.shoves:
            k=r['index'];t=r['time_ms'];cmd=self.commands.get(k+1);r['immediate_command_index']=k+1 if cmd and cmd['time_ms']==t else None
            vs=[v for v in self.vitals if 0<=v[2]-t<=100 and v[3]>k];r['following_stamina']=vs[0] if vs else None
            r['ten_below_maximum']=bool(vs and vs[0][1]-vs[0][0]==10)
    def occupied(self,k,age):
        return frozenset(q for ss,q,body,ms,j in self.commands[k]['occupants'] if body in self.blocking_bodies and ms<=age)
    def stamina(self,k,age):
        c=self.commands[k];v=c['stamina'];return v[:2] if c['time_ms']-v[2]<=age else None

class OccupancyView:
    def __init__(self,corner,obs,body,age,*,ruleset='felucca'):
        self.corner=corner;self.obs=obs;self.body=body;self.age=age;self.ruleset=ruleset
        self.lookup={}
        for k in obs.commands:
            st=obs.stamina(k,age);occ=obs.occupied(k,age)
            if st is not None and st[0]<st[1] and occ:self.lookup[k]=(st,occ)
    def blocked(self,q,k):return self.corner.blocked(q,k)
    def edge_blocked(self,a,b,k):
        if self.corner.edge_blocked(a,b,k):return True
        if k not in self.lookup or self.ruleset!='felucca' or life(self.body)=='ghost':return False
        st,occupied=self.lookup[k]
        return not occupancy_rule(a,b,stamina=st,occupied=occupied.__contains__,ruleset=self.ruleset,mover_ghost=life(self.body)=='ghost')[0]

def main():
    p=argparse.ArgumentParser(description=__doc__)
    for k in ('rpv','original','base','assets','v77','v79','v81','output'):p.add_argument(k,type=Path)
    a=p.parse_args();s=ReplaySession(a.rpv);boot=json.loads((a.original/'bootstrap.json').read_text());raw=json.loads((a.original/'clip.json').read_text());base=json.loads((a.base/'clip.json').read_text());assert s.sha256==boot['recording_sha256'] and raw['bootstrap_sha256']==digest(a.original/'bootstrap.json')==base['bootstrap_sha256']
    for folder in (a.v77,a.v79,a.v81):assert json.loads((folder/'report.json').read_text())['recording_sha256']==s.sha256
    obs=Observations(s,boot);_,anchors,commands,fx,g,_,samples,_,_,_,_,tele,_=evidence(s,boot,raw,base);player=boot['world']['player_serial'];_,_,_,ghost_edges=packet_audit(s,boot,raw)
    loc={xyz(m) for m in boot['world']['mobiles'] if m['serial']!=player and m['body'] in LIVING}
    for e in s.events:
        v=position(packet_bytes(s,e))
        if v and v[0]!=player and v[3] in LIVING:loc.add(v[1])
    expanded,_=expand_graph(a.assets,boot['map_index'],g,loc);graph,_=shared_graph(expanded,ghost_edges);tiles=TileDataBank(a.assets);classify=classifier(tiles,ctf=True);timeline=ObstacleTimeline(boot,base,classify);explicit=ObstacleTimeline(boot,raw,classify,True,retain_open_maze=True);effects=fx+projectile_evidence(s,player,boot['packet_index'])
    old=json.loads((a.v81/'command_timeline.json').read_text());tl={r['index']:r for r in old};cmd={c['index']:c for c in commands};rows=json.loads((a.v79/'intervals.json').read_text());counts={};details={};holdouts={}
    ages=(100,250)
    for age in ages:
        views={b:OccupancyView(CornerView(graph,timeline.view(b),'dynamic_either'),obs,b,age) for b in (400,402)};k=collections.Counter();changed=[]
        k['fresh_stamina_commands']=sum(obs.stamina(c,age) is not None for c in cmd);k['fresh_nonfull_commands']=sum(v is not None and v[0]<v[1] for c in cmd if (v:=obs.stamina(c,age)) is not None);k['commands_with_fresh_living_occupant']=sum(bool(obs.occupied(c,age)) for c in cmd)
        for r in rows:
            steps=[cmd[i] for i in r['command_indices']];body=402 if r['life_state']=='ghost' else 400
            view=views[body];k['commands']+=len(steps)
            # No possible affected edge if all baseline destination layers
            # are more than one XY tile from fresh blocking occupants.
            relevant=False
            if body==400:
                for c in steps:
                    key=c['index']
                    if key not in view.lookup:continue
                    occ=view.lookup[key][1]
                    if any(max(abs(q[0]-o[0]),abs(q[1]-o[1]))<=1 for q in tl[key].get('corner_dynamic_either_candidate_xyz',[]) for o in occ):relevant=True;break
            if not relevant:
                if any(tl[c['index']].get('corner_dynamic_either_candidate_xyz') for c in steps):
                    k['reachable_commands']+=len(steps);k['conditional_singletons']+=sum(len(tl[c['index']].get('corner_dynamic_either_effect_candidate_xyz',[]))==1 for c in steps)
                continue
            yes,rs,n=assisted(graph,r['start'],r['end'],steps,effects,prefix=r['prefix'],wall=view)
            if yes['status']!='reachable':
                if any(tl[c['index']].get('corner_dynamic_either_candidate_xyz') for c in steps):k['lost_intervals']+=1;k['lost_commands']+=len(steps)
                continue
            k['reachable_commands']+=len(steps)
            for i,c in enumerate(steps):
                prev=set(map(tuple,tl[c['index']].get('corner_dynamic_either_effect_candidate_xyz',[])));now=set(map(tuple,opts(yes,rs,i)));k['candidate_growth_commands']+=bool(now-prev);k['narrowed_commands']+=now<prev;k['memberships_removed']+=len(prev-now);k['conditional_singletons']+=len(now)==1
                if now!=prev:changed.append(dict(index=c['index'],time_ms=c['time_ms'],candidates=sorted(now),before=len(prev)))
        view=OccupancyView(CornerView(graph,explicit.view(400),'dynamic_either'),obs,400,age);holdouts[str(age)]={}
        for label,windows in [('standard',[(r['start'],r['end'],[r['hidden']]) for r in json.loads((a.v77/'standard_with_projectiles.json').read_text())]),('longer',[(r['start'],r['end'],[x['hidden'] for x in r['hidden']]) for r in json.loads((a.v77/'longer_with_projectiles.json').read_text())])]:
            h,hr=compare_holdout(graph,windows,commands,effects,view);holdouts[str(age)][label]=h['shared_explicit_walls']
        counts[str(age)]=dict(k);details[str(age)]=changed;print(age,dict(k),holdouts[str(age)],flush=True)
    for r in obs.shoves:
        k=r['immediate_command_index'];pre=tl.get(k,{}).get('corner_dynamic_either_effect_candidate_xyz',[]);r['baseline_candidates']=len(pre);r['fresh_occupied_candidate_xyz']={str(age):sorted(set(map(tuple,pre))&obs.occupied(k,age)) for age in ages} if k else {};r['latest_prior_stamina']=obs.commands[k]['stamina'] if k else None
    report=dict(recording_sha256=s.sha256,stamina_observations_by_source=dict(collections.Counter(v[4] for v in obs.vitals)),shoves=obs.shoves,remote_bodies=dict(obs.body_counts),full_recording=counts,holdouts=holdouts,movement_inference_applied=False,limitations=['Mobile collision rules are configurable by region; unknown does not reject.','Only known living human bodies enabled in this CTF audit; animal classifiers must be configured for other recordings.','Freshness thresholds are sensitivity experiments, not guaranteed server-time state.','Ghost occupants never block; ghost mover free mobile traversal is a RunUO hypothesis; walls still block.','Only exact XYZ mobile occupancy; diagonal two side tiles at source elevation; other diagonals and Z overlap require validation.','No guessed stamina regeneration or per-step cost applied; 10-point destination cost is modeled as rule output, not integrated resource simulation.','No inferred paths promoted.'])
    a.output.mkdir(parents=True,exist_ok=True)
    for name,value in [('report',report),('changed_candidates',details),('stamina_observations',obs.vitals)]:write(a.output/(name+'.json'),value)
    print(json.dumps(report,indent=2))
if __name__=='__main__':main()
