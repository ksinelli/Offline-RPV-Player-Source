"""Independent-serial movement ranking, ambiguity margins, and dynamic wall audit.
No candidate is applied to playback; stress perturbations are synthetic.
"""
import argparse, collections, json, random
from pathlib import Path
from rpv_movement_reconstruction_v71 import evidence, segment_audit, xyz, write, digest, DIRECTIONS, in_region
from rpv_player_core_v53 import ReplaySession

def angle(a,b):return min((a-b)%8,(b-a)%8)
def heading(a,b):return DIRECTIONS.index((b[0]-a[0],b[1]-a[1]))

def rank(start,steps,target,graph,support=None,policy='baseline',wall=None,regions=None,max_states=20000,observed=None):
    """Keep top two distinct paths per state to obtain exact score margin.
    Scores are heuristic units, not probabilities. Never force a missing edge.
    """
    support=support or {};regions=regions or {};observed=graph if observed is None else observed
    if not all(in_region(start,r) for r in regions.get(-1,())):return None
    layers={start:[(0,())]}
    for i,s in enumerate(steps):
        remain=len(steps)-i-1;new={}
        for a,paths in layers.items():
            for b in set(graph.get(a,()))|{a}:
                if max(abs(b[0]-target[0]),abs(b[1]-target[1]))>remain or abs(b[2]-target[2])>5*remain:continue
                if not all(in_region(b,r) for r in regions.get(i,())):continue
                if a==b:cost=200
                else:
                    off=angle(heading(a,b),s['direction'])
                    if off>1:continue
                    cost=200*off+400*(b not in observed.get(a,()))
                    if policy=='witness':cost+=max(0,200-50*min(4,support.get((a,b),0)))
                    if wall and wall.blocked(b,s['time_ms']):cost+=400
                bucket=new.setdefault(b,[])
                for old,path in paths:bucket.append((old+cost,path+(b,)))
                bucket.sort();del bucket[2:]
        if not new or len(new)>max_states:return None
        layers=new
    if target not in layers:return None
    out=layers[target];margin=out[1][0]-out[0][0] if len(out)>1 else None
    return {'route':out[0][1],'margin':margin,'unique_best':margin is None or margin>0}

class WallTimeline:
    """Same-XYZ uncolored ground 0x80 intervals. Inferred removes are not proof.
    Timestamp ties are grouped; not a full collision-volume or LOS model.
    """
    def __init__(self,boot,feed):
        self.by_tile=collections.defaultdict(list);active={}
        def eligible(i):return i['art']==0x80 and i['parent']==0 and i['hue']==0
        def close(s,t):
            if s in active:
                q,born=active.pop(s)
                if t>born:self.by_tile[q].append((born,t,s))
        for i in boot['world']['items']:
            if eligible(i):active[i['serial']]=(xyz(i),0)
        for e in feed['events']:
            t=e['time_ms']
            for s in e['items_remove']:close(s,t)
            for i in e['items_upsert']:
                s=i['serial'];q=xyz(i)
                if s in active and (not eligible(i) or active[s][0]!=q):close(s,t)
                if eligible(i) and s not in active:active[s]=(q,t)
        for s in list(active):close(s,feed['end_ms']+1)
    def blocked(self,q,t):return any(a<=t<b for a,b,_ in self.by_tile.get(q,()))

def reverse_graph(graph):
    """Hypothesize reverse steps only on near-level observed edges. Not proof of passability."""
    out=collections.defaultdict(set,{a:set(bs) for a,bs in graph.items()})
    for a,bs in graph.items():
        for b in bs:
            if abs(a[2]-b[2])<=2:out[b].add(a)
    return out

def chunks(rows,n):
    run=[]
    for r in rows:
        if run and (r[0]!=run[-1][1] or r[3]-run[-1][3]>750):run=[]
        run.append(r)
        if len(run)==n:yield run;run=[]

def proxy(chunk,stress,seed):
    rng=random.Random(seed);steps=[];truth=[]
    for a,b,d,t in chunk:
        if stress and steps and t-steps[-1]['time_ms']>=2 and rng.random()<0.2:
            steps.append({'direction':rng.randrange(8),'time_ms':(t+steps[-1]['time_ms'])//2});truth.append(a)
        if stress and rng.random()<0.2:d=(d+rng.choice((-1,1)))%8
        steps.append({'direction':d,'time_ms':t});truth.append(b)
    return steps,truth

def tally(c,r,truth):
    c['total']+=1
    if r is None:return
    c['reachable']+=1
    if not r['unique_best']:return
    c['unique_ranked']+=1;match=r['route']==tuple(truth);c['exact']+=match
    c['correct_steps']+=sum(a==b for a,b in zip(r['route'],truth));c['ranked_steps']+=len(truth)
    for threshold in (100,200,400):
        if r['margin'] is None or r['margin']>=threshold:
            c[f'margin_{threshold}_selected']+=1;c[f'margin_{threshold}_exact']+=match

def benchmark(samples,witnesses,wall):
    result={}
    for n in (5,10):
        for stress in (False,True):
            counts={p:collections.Counter() for p in ('baseline','witness','witness_wall','reverse_fallback')}
            for serial,rows in sorted(samples.items()):
                graph=collections.defaultdict(set);support={}
                for (a,b),ids in witnesses.items():
                    k=len(ids-{serial})
                    if k:graph[a].add(b);support[a,b]=k
                rev=reverse_graph(graph)
                for i,chunk in enumerate(chunks(rows,n)):
                    steps,truth=proxy(chunk,stress,serial*100000+i+n)
                    for p,c in counts.items():
                        if p=='reverse_fallback':
                            r=rank(chunk[0][0],steps,truth[-1],graph)
                            if r is None:r=rank(chunk[0][0],steps,truth[-1],rev,observed=graph)
                        else:r=rank(chunk[0][0],steps,truth[-1],graph,support,policy='baseline' if p=='baseline' else 'witness',wall=wall if p=='witness_wall' else None)
                        tally(c,r,truth)
            result[f'{n}_steps_'+('synthetic_stress' if stress else 'observed')]={p:dict(c) for p,c in counts.items()}
    return result

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('rpv',type=Path);p.add_argument('original',type=Path);p.add_argument('base',type=Path);p.add_argument('output',type=Path);p.add_argument('--ctf-flag-art',type=lambda s:int(s,0));a=p.parse_args()
    s=ReplaySession(a.rpv);boot=json.loads((a.original/'bootstrap.json').read_text());raw=json.loads((a.original/'clip.json').read_text());base=json.loads((a.base/'clip.json').read_text())
    if s.sha256!=boot['recording_sha256'] or raw['bootstrap_sha256']!=digest(a.original/'bootstrap.json') or base['bootstrap_sha256']!=raw['bootstrap_sha256']:raise ValueError('Recording/bootstrap mismatch')
    _,anchors,commands,fx,graph,w,samples,restored,counts,maps,locations,teleport,interactions=evidence(s,boot,raw,base,a.ctf_flag_art)
    wall=WallTimeline(boot,base);raw_wall=WallTimeline(boot,raw);overlaps=[];raw_overlaps=0;offsets=collections.Counter()
    for serial,rows in samples.items():
        for q,b,d,t in rows:
            offsets[angle(heading(q,b),d)]+=1;raw_overlaps+=raw_wall.blocked(b,t)
            if wall.blocked(b,t):overlaps.append({'serial':serial,'time_ms':t,'xyz':b})
    bench=benchmark(samples,w,wall)
    rows=segment_audit(anchors,commands,fx+teleport,graph,interactions=interactions);by_idx={s['index']:s for s in commands};stats=collections.Counter();paths=[];support={k:len(v) for k,v in w.items()}
    for row in rows:
        out=row['result'];start=row['start'];end=row['end']
        if not end or not out['positions']:stats['unresolved_commands']+=row['commands'];continue
        steps=[by_idx[x['index']] for x in out['positions']]
        r=rank(start['xyz'],steps,end['xyz'],graph,support,policy='witness',wall=wall,regions=row['interaction_constraints'])
        if not r or not r['unique_best']:stats['unresolved_commands']+=len(steps);continue
        stats['unique_ranked_commands']+=len(steps)
        conflicts=[s['index'] for s,q in zip(steps,r['route']) if wall.blocked(q,s['time_ms'])];stats['ranked_commands_with_wall_overlap']+=len(conflicts)
        paths.append({'start':start,'end':end,'candidate_only':True,'score_margin':r['margin'],'wall_overlap_indices':conflicts,'steps':[dict(s,xyz=q) for s,q in zip(steps,r['route'])]})
    report={'recording_sha256':s.sha256,'direction_offset_counts':dict(offsets),'raw_wall_overlap_known_steps':raw_overlaps,'corrected_wall_overlap_known_steps':len(overlaps),'corrected_wall_overlap_examples':overlaps,'wall_tile_count':len(wall.by_tile),'wall_interval_count':sum(map(len,wall.by_tile.values())),'benchmark':bench,'local_candidate_counts':dict(stats),'movement_inference_applied':False,'limitations':['Other-mobile direction equals actual displacement; not a forced-command test.','Synthetic stress: 20% heading perturbation and 20% opportunities for holds; not historical probabilities.','Wall timeline uses corrected item feed, with some inferred removals potentially dependent on held-out player observations. Wall penalty is soft, not a hard filter.','Neither ranking nor margins establish historical accuracy. No Windows or native renderer changes.']}
    a.output.mkdir(parents=True,exist_ok=True);write(a.output/'report.json',report);write(a.output/'local_ranked_candidates.json',paths);print(json.dumps(report,indent=2))
if __name__=='__main__':main()
