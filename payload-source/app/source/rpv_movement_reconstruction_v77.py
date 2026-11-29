"""Projectile evidence, new coordinate holdouts, open-ended relocation prefixes.
Diagnostic only; no playback changes."""
import argparse,bisect,collections,json
from pathlib import Path
from rpv_movement_reconstruction_v71 import evidence,position,packet_bytes,xyz,digest,write,in_region
from rpv_movement_reconstruction_v75 import Graph,ALL
from rpv_movement_reconstruction_v76 import aux_solve,union_at,holdout,longer_aux
from rpv_geometry_candidates_v71 import expand_graph
from rpv_player_core_v53 import ReplaySession
from offline_rpv import decode_c0_effect

def projectile_evidence(session,player,first):
    out=[]
    for i,e in enumerate(session.events[first:],first):
        b=packet_bytes(session,e)
        if b[0]!=0xc0 or len(b)!=36:continue
        f=decode_c0_effect(b,e['time_ms'])
        if f.kind!=0 or f.source_serial==f.target_serial:continue
        for side,s,q in [('source',f.source_serial,(f.source_x,f.source_y,f.source_z)),('target',f.target_serial,(f.target_x,f.target_y,f.target_z))]:
            if s==player:out.append(dict(index=i,time_ms=e['time_ms'],xyz=q,kind='projectile_'+side,graphic=f.graphic))
    return out

def open_prefix(graph,start,steps,*,start_facing=None,regions=None,max_offset=0,turn_required=True,max_total_xyz=1000000,max_layer_xyz=20000):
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
                    for b in graph.out.get(q,[()]*8)[h]:add(b,1<<h)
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
                if m&(1<<h):
                    for a in graph.inc.get(q,[()]*8)[h]:add(a,bit if turn_required else ALL)
        viable=prev
    assert viable.get(start,0)&sc
    return dict(status='reachable',positions=rows,forward_xyz=total)

def prefix_audit(graph,relocations,commands,fx):
    ids=[s['index'] for s in commands];out=[];stats=collections.Counter()
    for row in relocations:
        if row['classification']!='repeated_relocation_candidate':continue
        a,b=row['start'],row['end'];steps=commands[bisect.bisect_right(ids,a['index']):bisect.bisect_left(ids,b['index'])];si=[s['index'] for s in steps]
        ee=[e for e in fx if a['index']<e['index']<b['index']];kw=dict(start_facing=a.get('direction'),max_offset=1,turn_required=False)
        base=open_prefix(graph,tuple(a['xyz']),steps,**kw);sol=[]
        if ee and base['status']=='reachable':
            for lag in range(3):
                regions=collections.defaultdict(list)
                for e in ee:regions[max(-1,bisect.bisect_left(si,e['index'])-1-lag)].append(dict(xyz=e['xyz'],radius_xy=0,radius_z=0))
                r=open_prefix(graph,tuple(a['xyz']),steps,regions=regions,**kw)
                if r['status']=='reachable':sol.append((lag,r))
        st=base['status'];stats['intervals']+=1;stats[st+'_intervals']+=1;stats['commands']+=len(steps);stats[st+'_commands']+=len(steps);stats['effect_intervals']+=bool(ee);stats['compatible_effect_intervals']+=bool(sol)
        if st=='reachable':
            before=[len(x['possible_xyz']) for x in base['positions']];positions=[dict(index=s['index'],time_ms=s['time_ms'],possible_xyz=union_at(sol,i) if sol else base['positions'][i]['possible_xyz']) for i,s in enumerate(steps)];after=[len(x['possible_xyz']) for x in positions];stats['singleton_commands']+=sum(x==1 for x in after);stats['narrowed_commands']+=sum(y<x for x,y in zip(before,after));stats['ambiguous_commands']+=sum(x>1 for x in after)
        else:before=[];positions=[]
        out.append(dict(start=a,relocation=b,baseline_status=st,effects=ee,feasible_lags=[l for l,_ in sol],before_counts=before,positions=positions))
    return dict(stats),out

def novel_holdout(graph,anchors,cmd,tele,fx,projectiles,excluded):
    """New hidden targets, including windows with no command on one side."""
    ids=[s['index'] for s in cmd];tp={a['destination_index'] for a in tele};rows=[];counts=collections.defaultdict(collections.Counter)
    for a,b,c in zip(anchors,anchors[1:],anchors[2:]):
        if b['index'] in excluded or b['kind']!='0x77' or b['index'] in tp or c['index'] in tp:continue
        lo=bisect.bisect_right(ids,a['index']);mid=bisect.bisect_left(ids,b['index']);hi=bisect.bisect_left(ids,c['index'])
        if hi<=lo:continue
        steps=cmd[lo:hi];slot=mid-lo-1;pred={}
        for name,es in [('stationary',fx),('with_source',fx+[e for e in projectiles if e['kind']=='projectile_source']),('with_both',fx+projectiles)]:
            base,rs,n=aux_solve(graph,a,c,steps,es,lag=0)
            orig=([a['xyz']] if slot<0 else base['positions'][slot]['possible_xyz']) if base['status']=='reachable' else []
            if name=='stationary':pred['baseline']=orig
            pred[name]=(union_at(rs,slot) if slot>=0 and rs else orig) or orig
        for k,opts in pred.items():
            t=counts[k];t['total']+=1;t['contains_truth']+=b['xyz'] in opts;t['singleton']+=len(opts)==1;t['correct_singleton']+=len(opts)==1 and b['xyz'] in opts;t['candidate_count']+=len(opts)
        rows.append(dict(start=a,hidden=b,end=c,predictions=pred))
    return {k:dict(v) for k,v in counts.items()},rows

def projectile_audit(graph,rows,commands,fx,projectiles):
    cmd={s['index']:s for s in commands};stats=collections.defaultdict(collections.Counter);out=[]
    for r in rows:
        if r['status']!='reachable':continue
        a,b=[dict(x,xyz=tuple(x['xyz'])) for x in (r['start'],r['end'])];steps=[cmd[i] for i in r['command_indices']];ids=r['command_indices'];ee=[e for e in projectiles if a['index']<e['index']<b['index']]
        if not ee:continue
        base,rs,_=aux_solve(graph,a,b,steps,fx,max_offset=1,turn_required=False,lag=2)
        for e in ee:
            slot=bisect.bisect_left(ids,e['index'])-1;opts=([a['xyz']] if slot<0 else union_at(rs,slot) if rs else base['positions'][slot]['possible_xyz']);k=stats[e['kind']];k['checked']+=1;k['exact_in_stationary_envelope']+=e['xyz'] in opts
            k['same_boundary_duplicate']+=any(f['xyz']==e['xyz'] and bisect.bisect_left(ids,f['index'])-1==slot for f in fx if a['index']<f['index']<b['index']);out.append(dict(evidence=e,start=a,end=b,candidate_count=len(opts),exact_in_envelope=e['xyz'] in opts))
    return {k:dict(v) for k,v in stats.items()},out

def interaction_joint(graph,interactions,commands,fx,projectiles):
    ids=[s['index'] for s in commands];out=[]
    for row in interactions:
        a,b=[dict(x,xyz=tuple(x['xyz'])) for x in (row['start'],row['end'])];e=row['evidence'];steps=commands[bisect.bisect_right(ids,a['index']):bisect.bisect_left(ids,b['index'])];si=[s['index'] for s in steps];slot=bisect.bisect_left(si,e['index'])-1
        kw=dict(start_facing=a.get('direction'),max_offset=1,turn_required=False);solutions=[]
        # Treat interaction radius as a shard-specific hypothesis, not a confirmed LOS rule.
        for lag in range(3):
            regions=collections.defaultdict(list);regions[slot].append(e)
            for f in fx+projectiles:
                if a['index']<f['index']<b['index']:regions[max(-1,bisect.bisect_left(si,f['index'])-1-lag)].append(dict(xyz=f['xyz'],radius_xy=0,radius_z=0))
            r=graph.solve(a['xyz'],steps,b['xyz'],regions=regions,**kw)
            if r['status']=='reachable':solutions.append((lag,r))
        out.append(dict(evidence=e,start=a,end=b,previous_pickup_candidates=row['possible_xyz_after'],joint_pickup_candidates=union_at(solutions,slot) if slot>=0 and solutions else [a['xyz']] if solutions else [],feasible_lags=[l for l,r in solutions],status='reachable' if solutions else 'no_joint_path'))
    return out

def command_timeline(graph,rows,commands,fx,projectiles,prefix_rows):
    """Every command gets one conditional envelope record or explicit unresolved status.
    Strict and broad hypotheses are separate; no singleton is marked as observed XYZ.
    Projectile constraints reported separately; not used to silently overwrite v76.
    """
    cmd={s['index']:s for s in commands};out={};stats=collections.Counter()
    def put(index,**kw):
        assert index not in out;out[index]=dict(cmd[index],**kw);stats[kw['status']]+=1
    prefix={p['relocation']['index']:p for p in prefix_rows}
    for r in rows:
        a,b=[dict(x,xyz=tuple(x['xyz'])) for x in (r['start'],r['end'])];ii=r['command_indices'];steps=[cmd[i] for i in ii]
        if r['status']!='reachable':
            pre=prefix.get(b['index']);by_index={p['index']:p['possible_xyz'] for p in pre['positions']} if pre else {}
            for i in ii:put(i,status='relocation_prefix' if i in by_index else r['status'],candidate_xyz=by_index.get(i,[]),start_anchor_index=a['index'],end_anchor_index=b['index'])
            continue
        broad,bs,_=aux_solve(graph,a,b,steps,fx,max_offset=1,turn_required=False);strict,ss,_=aux_solve(graph,a,b,steps,fx);_,ps,_=aux_solve(graph,a,b,steps,fx+projectiles,max_offset=1,turn_required=False)
        for k,i in enumerate(ii):
            bo=union_at(bs,k) if bs else broad['positions'][k]['possible_xyz'];st=union_at(ss,k) if ss else strict['positions'][k]['possible_xyz'] if strict['status']=='reachable' else [];po=union_at(ps,k) if ps else []
            if st and not set(st)<=set(bo):stats['strict_aux_conflict_commands']+=1
            status='conditional_singleton' if len(bo)==1 else 'conditional_ambiguous';put(i,status=status,candidate_xyz=bo,strict_candidate_xyz=st,projectile_candidate_xyz=po,start_anchor_index=a['index'],end_anchor_index=b['index'],stationary_effect_lags=[l for l,_ in bs],projectile_effect_lags=[l for l,_ in ps]);stats['projectiles_narrowed_commands']+=bool(po and set(po)<set(bo));stats['strict_singletons']+=len(st)==1
    for i in cmd:
        if i not in out:put(i,status='unbracketed',candidate_xyz=[])
    assert len(out)==len(cmd)
    return dict(stats),[out[i] for i in sorted(out)]

def main():
    p=argparse.ArgumentParser(description=__doc__)
    for k in ('rpv','original','base','assets','v75','v76','output'):p.add_argument(k,type=Path)
    a=p.parse_args();s=ReplaySession(a.rpv);boot=json.loads((a.original/'bootstrap.json').read_text());raw=json.loads((a.original/'clip.json').read_text());base=json.loads((a.base/'clip.json').read_text())
    if s.sha256!=boot['recording_sha256'] or raw['bootstrap_sha256']!=digest(a.original/'bootstrap.json') or base['bootstrap_sha256']!=raw['bootstrap_sha256']:raise ValueError('Recording/bootstrap mismatch')
    for folder in (a.v75,a.v76):assert json.loads((folder/'report.json').read_text())['recording_sha256']==s.sha256
    _,anchors,cmd,fx,g,w,samples,_,_,_,_,tele,inter=evidence(s,boot,raw,base);player=boot['world']['player_serial'];locations={xyz(m) for m in boot['world']['mobiles'] if m['serial']!=player and m['body'] in (400,401)}
    for ev in s.events[boot['packet_index']:]:
        v=position(packet_bytes(s,ev))
        if v and v[0]!=player and v[3] in (400,401):locations.add(v[1])
    expanded,geo=expand_graph(a.assets,boot['map_index'],g,locations);graph=Graph(expanded);proj=projectile_evidence(s,player,boot['packet_index']);print('projectiles',collections.Counter(e['kind'] for e in proj),flush=True)
    pr,prows=projectile_audit(graph,json.loads((a.v75/'broad_teleport_intervals.json').read_text()),cmd,fx,proj);print('projectile audit',pr,flush=True)
    h,hr=holdout(graph,anchors,cmd,tele,fx+proj);print('standard with projectiles',h,flush=True)
    long,lr=longer_aux(graph,json.loads((a.v75/'longer_holdout.json').read_text()),cmd,fx+proj);print('long with projectiles',long,flush=True)
    excluded={r['hidden']['index'] for r in json.loads((a.v76/'effect_holdout.json').read_text())}|{x['hidden']['index'] for w in json.loads((a.v76/'longer_effect_holdout.json').read_text()) for x in w['hidden']}
    novel,nrows=novel_holdout(graph,anchors,cmd,tele,fx,proj,excluded);print('novel',novel,flush=True)
    pre,pre_rows=prefix_audit(graph,json.loads((a.v76/'relocation_candidates.json').read_text()),cmd,fx);print('relocation prefixes',pre,flush=True)
    prev=json.loads((a.v75/'report.json').read_text());joint=interaction_joint(graph,prev['interaction_diagnostics'],cmd,fx,proj);print('joint interaction',joint,flush=True)
    tl,trows=command_timeline(graph,json.loads((a.v75/'broad_teleport_intervals.json').read_text()),cmd,fx,proj,pre_rows);print('timeline',tl,flush=True)
    report=dict(timeline=tl,joint_interaction=joint,recording_sha256=s.sha256,projectile_counts=dict(collections.Counter(e['kind'] for e in proj)),projectile_audit=pr,standard_with_projectiles=h,longer_with_projectiles=long,novel_holdout=novel,excluded_previous_hidden_indices=len(excluded),relocation_prefix=pre,movement_inference_applied=False,limitations=['Projectile endpoints are hypotheses with possible asynchronous timing; not authoritative coordinates.','Novel targets distinct from previous tests but same recording/graph.','Open prefixes apply only to repeated relocation candidates; exact departure time unknown.','No native playback modifications.'])
    a.output.mkdir(parents=True,exist_ok=True)
    for name,val in [('report',report),('projectile_evidence',proj),('projectile_audit',prows),('standard_with_projectiles',hr),('longer_with_projectiles',lr),('novel_holdout',nrows),('relocation_prefix',pre_rows),('command_timeline',trows)]:write(a.output/(name+'.json'),val)
if __name__=='__main__':main()
