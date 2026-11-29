"""Relocation diagnostics and joint auxiliary position constraints; no playback mutations."""
import argparse,bisect,collections,json
from pathlib import Path
from rpv_movement_reconstruction_v71 import evidence,position,packet_bytes,xyz,digest,write
from rpv_geometry_candidates_v71 import expand_graph
from rpv_player_core_v53 import ReplaySession
from rpv_movement_reconstruction_v75 import Graph

def classify(rows):
    def distance(r):return max(abs(x-y) for x,y in zip(r['start']['xyz'][:2],r['end']['xyz'][:2]))
    clusters=collections.Counter(tuple(r['end']['xyz']) for r in rows if r['end']['kind']=='0x20' and distance(r)>len(r['command_indices']))
    repeated={q for q,c in clusters.items() if c>=2};out=[]
    for r in rows:
        if r['status']!='no_path':continue
        a,b=r['start'],r['end'];n=len(r['command_indices']);d=distance(r)
        if b['kind']=='paired_teleport_origin':kind='teleport_origin_hypothesis'
        elif b['kind']=='0x20' and tuple(b['xyz']) in repeated and d>n:kind='repeated_relocation_candidate'
        elif d>n:kind='displacement_exceeds_command_count'
        else:kind='other_model_failure'
        out.append(dict(start=a,end=b,command_count=n,xy_distance=d,minimum_extra_tiles=max(0,d-n),classification=kind))
    return out,{str(q):clusters[q] for q in sorted(repeated)}

def aux_solve(graph,a,b,steps,effects,*,max_offset=0,turn_required=True,lag=2):
    """Test all effects jointly at a shared command-boundary lag. Not a scheduler simulation."""
    ids=[s['index'] for s in steps];kw=dict(start_facing=a.get('direction'),max_offset=max_offset,turn_required=turn_required)
    baseline=graph.solve(a['xyz'],steps,b['xyz'],**kw)
    ee=[e for e in effects if a['index']<e['index']<b['index']]
    if baseline['status']!='reachable' or not ee:return baseline,[],len(ee)
    results=[]
    for l in range(lag+1):
        regions=collections.defaultdict(list)
        for e in ee:
            i=max(-1,bisect.bisect_left(ids,e['index'])-1-l)
            regions[i].append(dict(xyz=e['xyz'],radius_xy=0,radius_z=0))
        r=graph.solve(a['xyz'],steps,b['xyz'],regions=regions,**kw)
        if r['status']=='reachable':results.append((l,r))
    return baseline,results,len(ee)

def union_at(results,i):return sorted({tuple(x) for _,r in results for x in r['positions'][i]['possible_xyz']})

def holdout(graph,anchors,cmd,tele,fx):
    ids=[s['index'] for s in cmd];tp={a['destination_index'] for a in tele};counts=collections.defaultdict(collections.Counter);rows=[]
    for a,b,c in zip(anchors,anchors[1:],anchors[2:]):
        if b['kind']!='0x77' or b['index'] in tp or c['index'] in tp:continue
        lo=bisect.bisect_right(ids,a['index']);mid=bisect.bisect_left(ids,b['index']);hi=bisect.bisect_left(ids,c['index'])
        if lo==mid or mid==hi:continue
        slot=mid-lo-1;base,rs,n=aux_solve(graph,a,c,cmd[lo:hi],fx)
        orig=base['positions'][slot]['possible_xyz'] if base['status']=='reachable' else []
        pred={'baseline':orig,'same_boundary':union_at([(l,r) for l,r in rs if l==0],slot) or orig,'lag_union':union_at(rs,slot) or orig}
        for name,opts in pred.items():
            k=counts[name];k['total']+=1;k['contains_truth']+=b['xyz'] in opts;k['singleton']+=len(opts)==1;k['correct_singleton']+=len(opts)==1 and b['xyz'] in opts;k['candidate_count']+=len(opts);k['with_aux_evidence']+=bool(n);k['changed']+=set(opts)!=set(orig)
        rows.append(dict(start=a,hidden=b,end=c,effect_count=n,feasible_lags=[l for l,r in rs],predictions=pred))
    return {k:dict(v) for k,v in counts.items()},rows

def longer_aux(graph,windows,commands,effects):
    ids=[s['index'] for s in commands];counts=collections.defaultdict(collections.Counter);out=[]
    for w in windows:
        a,b=[dict(x,xyz=tuple(x['xyz'])) for x in (w['start'],w['end'])]
        lo=bisect.bisect_right(ids,a['index']);hi=bisect.bisect_left(ids,b['index']);steps=commands[lo:hi]
        base,rs,n=aux_solve(graph,a,b,steps,effects);pred=[]
        for hidden in w['hidden']:
            x=hidden['withheld'];slot=bisect.bisect_left(ids,x['index'])-lo-1;truth=tuple(x['xyz'])
            orig=base['positions'][slot]['possible_xyz'] if base['status']=='reachable' else []
            assert orig==[tuple(q) for q in hidden['candidates']]
            choices={'baseline':orig,'same_boundary':union_at([(l,r) for l,r in rs if l==0],slot) or orig,'lag_union':union_at(rs,slot) or orig}
            for name,opts in choices.items():
                k=counts[name];k['total']+=1;k['contains_truth']+=truth in opts;k['singleton']+=len(opts)==1;k['correct_singleton']+=len(opts)==1 and truth in opts;k['candidate_count']+=len(opts)
            pred.append(dict(hidden=x,predictions=choices))
        out.append(dict(start=a,end=b,effect_count=n,feasible_lags=[l for l,r in rs],hidden=pred))
    return {k:dict(v) for k,v in counts.items()},out

def full_aux(graph,rows,commands,effects):
    cmd={s['index']:s for s in commands};counts=collections.Counter();out=[]
    for r in rows:
        if r['status']!='reachable':continue
        a,b=r['start'],r['end'];steps=[cmd[i] for i in r['command_indices']]
        if not any(a['index']<e['index']<b['index'] for e in effects):continue
        a=dict(a,xyz=tuple(a['xyz']));b=dict(b,xyz=tuple(b['xyz']))
        base,rs,n=aux_solve(graph,a,b,steps,effects,max_offset=1,turn_required=False)
        assert base['status']=='reachable'
        counts['intervals_with_effects']+=1;counts['effects']+=n;counts['commands']+=len(steps)
        if not rs:counts['contradictory_intervals']+=1;continue
        counts['compatible_intervals']+=1;counts['same_boundary_compatible']+=any(l==0 for l,_ in rs)
        before=[len(x['possible_xyz']) for x in base['positions']];after=[len(union_at(rs,i)) for i in range(len(steps))]
        assert all(y<=x for x,y in zip(before,after))
        counts['reduced_commands']+=sum(y<x for x,y in zip(before,after));counts['new_singletons']+=sum(x>1 and y==1 for x,y in zip(before,after));counts['before_candidate_total']+=sum(before);counts['after_candidate_total']+=sum(after)
        out.append(dict(start=a,end=b,effect_count=n,feasible_lags=[l for l,_ in rs],before=before,after=after,command_indices=r['command_indices']))
    return dict(counts),out

def main():
    p=argparse.ArgumentParser(description=__doc__)
    for k in ['rpv','original','base','assets','previous','output']:p.add_argument(k,type=Path)
    a=p.parse_args();s=ReplaySession(a.rpv);boot=json.loads((a.original/'bootstrap.json').read_text());raw=json.loads((a.original/'clip.json').read_text());base=json.loads((a.base/'clip.json').read_text())
    if s.sha256!=boot['recording_sha256'] or raw['bootstrap_sha256']!=digest(a.original/'bootstrap.json') or base['bootstrap_sha256']!=raw['bootstrap_sha256']:raise ValueError('Recording/bootstrap mismatch')
    assert json.loads((a.previous/'report.json').read_text())['recording_sha256']==s.sha256
    _,anchors,cmd,fx,g,w,samples,_,_,_,_,tele,inter=evidence(s,boot,raw,base)
    player=boot['world']['player_serial'];locations={xyz(m) for m in boot['world']['mobiles'] if m['serial']!=player and m['body'] in (400,401)}
    for ev in s.events[boot['packet_index']:]:
        v=position(packet_bytes(s,ev))
        if v and v[0]!=player and v[3] in (400,401):locations.add(v[1])
    expanded,geo=expand_graph(a.assets,boot['map_index'],g,locations);graph=Graph(expanded)
    previous=json.loads((a.previous/'broad_teleport_intervals.json').read_text());reloc,clusters=classify(previous)
    deaths=[]
    for i,ev in enumerate(s.events):
        b=packet_bytes(s,ev)
        if b[0]==0xaf and len(b)>=9 and int.from_bytes(b[1:5],'big')==player:deaths.append((i,ev['time_ms']))
    for r in reloc:
        r['prior_local_death_packets']=[dict(index=i,time_ms=t) for i,t in deaths if 0<=r['end']['time_ms']-t<=15000]
        r['body_transition']=[r['start'].get('body'),r['end'].get('body')]
    h,hr=holdout(graph,anchors,cmd,tele,fx);print('holdout',h,flush=True)
    long,lr=longer_aux(graph,json.loads((a.previous/'longer_holdout.json').read_text()),cmd,fx);print('longer',long,flush=True)
    fa,fr=full_aux(graph,previous,cmd,fx);print('full',fa,flush=True)
    count=collections.Counter(r['classification'] for r in reloc);print('classifications',count,clusters,flush=True)
    report=dict(recording_sha256=s.sha256,relocation_classification=dict(count),repeated_destination_candidates=clusters,holdout=h,longer_holdout=long,full_effect_constraints=fa,local_death_packets=deaths,movement_inference_applied=False,limitations=['Repeated relocation candidates inferred from packet geometry, not a server teleport identity.','Attached effects may be asynchronous.','Lag alternatives are shared command-boundary sensitivity checks, not historical queue simulation.','Same-recording holdout; not independent validation.','No native playback changes.'])
    a.output.mkdir(parents=True,exist_ok=True)
    for name,val in [('report',report),('relocation_candidates',reloc),('effect_holdout',hr),('effect_intervals',fr),('longer_effect_holdout',lr)]:write(a.output/(name+'.json'),val)
if __name__=='__main__':main()
