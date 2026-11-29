"""Packet-evidence movement audit and native-feed anchor repair, without OBS.
Observed graph is not a collision map: candidates are conditional on its coverage.
No inferred path is silently presented as a recorded position.
"""
import argparse, collections, copy, dataclasses, hashlib, json
from pathlib import Path
from rpv_player_core_v53 import ReplaySession
from offline_rpv import decode_c0_effect, DIRECTIONS

ABS = {0x20, 0x77, 0x78}
LIVING = {400,401}
def xyz(m): return (m['x'],m['y'],m['z'])
def digest(path): return hashlib.sha256(path.read_bytes()).hexdigest()
def write(path,data): path.write_text(json.dumps(data,sort_keys=True,separators=(',',':'))+'\n',encoding='utf-8')

def position(b):
    """Decode absolute coordinates from actual packet bytes, never delta estimates."""
    op=b[0]
    if op==0x20 and len(b)==19: ss,xx,yy,zz,dd,bb=1,11,13,18,17,5
    elif op==0x77 and len(b)==17: ss,xx,yy,zz,dd,bb=1,7,9,11,12,5
    elif op==0x78 and len(b)>=23: ss,xx,yy,zz,dd,bb=3,9,11,13,14,7
    else: return None
    u=lambda n,k:int.from_bytes(b[n:n+k],'big')
    return u(ss,4),(u(xx,2),u(yy,2),int.from_bytes(b[zz:zz+1],'big',signed=True)),b[dd],u(bb,2)

def packet_bytes(session,event):
    o=event['raw_offset'];return session._raw[o:o+event['packet_size']]

def evidence(session, boot, original, base, flag_art=None):
    p=boot['world']['player_serial']; session.reset(); session.seek(0); start=next(m for m in boot['world']['mobiles'] if m['serial']==p)
    first=original['initial_packet_index']
    if first!=session.index or first!=base['initial_packet_index'] or first!=boot['packet_index'] or session.world.player_serial!=p or len(session.events)-first!=len(original['events']) or len(original['events'])!=len(base['events']):raise ValueError('Inconsistent bootstrap or event indices')
    if (session.world.player.x,session.world.player.y,session.world.player.z)!=xyz(start):raise ValueError('Bootstrap player position mismatch')
    out=copy.deepcopy(base); anchors=[{'index':first-1,'time_ms':0,'xyz':xyz(start),'kind':'bootstrap'}]; commands=[]; restored=[]; counts=collections.Counter(); edges=collections.defaultdict(set); witnesses=collections.defaultdict(set); last={}; samples=collections.defaultdict(list); map_changes=[]; effect_candidates=[]; locations=set(); static_effects=collections.defaultdict(list); recent_deletes=collections.deque(); interactions=[]
    for m in boot['world']['mobiles']:
        if m['serial']!=p:last[m['serial']]=(xyz(m),0,m['body'])
    for idx in range(first,len(session.events)):
        ev=session.events[idx];b=packet_bytes(session,ev); t=ev['time_ms']; op=b[0]; raw=original['events'][idx-first]; dst=out['events'][idx-first]
        assert raw['index']==dst['index']==idx and raw['time_ms']==dst['time_ms']==t and raw['packet_id']==dst.get('recorded_packet_id',dst['packet_id'])==op
        # Capture the item before the deletion changes world state.
        if flag_art is not None and op==0x1d and len(b)==5:
            item=session.world.items.get(int.from_bytes(b[1:5],'big'))
            if item and item.parent==0 and item.art==flag_art:
                recent_deletes.append((idx,t,item.serial,(item.x,item.y,item.z)))
        while recent_deletes and t-recent_deletes[0][1]>50:recent_deletes.popleft()
        if flag_art is not None and op==0xae and len(b)>=48 and b[18:48].split(b'\x00',1)[0]==b'System' and session.world.decode_chat(b).lower()=='system: you got the enemy flag!' and len(recent_deletes)==1:
            i,when,serial,q=recent_deletes.pop()
            interactions.append({'index':idx,'time_ms':t,'xyz':q,'kind':'ctf_pickup_assumption','serial':serial,'delete_index':i,'radius_xy':2,'radius_z':8})
        session.world.apply(b,t)
        if op==0xbf and len(b)>=6 and b[3:5]==b'\x00\x08':map_changes.append((idx,t,b[5]))
        if op==0x1d and len(b)==5:last.pop(int.from_bytes(b[1:5],'big'),None)
        a=position(b)
        if a:
            s,q,d,body=a
            if body in LIVING:locations.add(q)
            if s==p:
                counts[f'0x{op:02X}']+=1;anchors.append({'index':idx,'time_ms':t,'xyz':q,'kind':f'0x{op:02X}','direction':d,'body':body})
                m=next((m for m in dst['mobiles_upsert'] if m['serial']==p),None)
                if m is None:
                    m=json.loads(json.dumps(dataclasses.asdict(session.world.mobiles[p])))
                    dst['mobiles_upsert'].append(m);restored.append({'index':idx,'time_ms':t,'xyz':q,'opcode':op})
                assert xyz(m)==q and m['direction']==d, (idx,q,m)
            else:
                old=last.get(s)
                if op==0x77 and old and old[2] in LIVING and body in LIVING and 0<=t-old[1]<=750:
                    v=old[0];delta=(q[0]-v[0],q[1]-v[1]);
                    if delta in DIRECTIONS and abs(q[2]-v[2])<=5:
                        edges[v].add(q);witnesses[(v,q)].add(s);samples[s].append((v,q,d&7,t))
                last[s]=(q,t,body)
        elif op==0x97:
            assert len(b)==2;commands.append({'index':idx,'time_ms':t,'direction':b[1]&7,'raw_direction':b[1]})
        elif op==0xc0 and len(b)==36:
            f=decode_c0_effect(b,t)
            if f.kind==3 and f.source_serial==p and f.target_serial==0 and (f.source_x,f.source_y,f.source_z)==(f.target_x,f.target_y,f.target_z):
                effect_candidates.append({'index':idx,'time_ms':t,'xyz':(f.source_x,f.source_y,f.source_z),'kind':'attached_effect','graphic':f.graphic})
            if f.kind==2 and f.source_serial==f.target_serial==0 and f.graphic==0x3728 and (f.source_x,f.source_y,f.source_z)==(f.target_x,f.target_y,f.target_z):
                static_effects[t].append((idx,(f.source_x,f.source_y,f.source_z)))
    # Facet transition would invalidate the graph; do not silently pool coordinates.
    if any(f!=boot['map_index'] for _,_,f in map_changes):raise ValueError('Multi-facet graph not implemented; split the recording by facet first')
    # A paired stationary teleport effect is associated only if one endpoint
    # matches a recent local absolute update. The departure anchor sorts just
    # before the first update at that destination. It is a hypothesis, not raw XYZ.
    teleport=[]
    for t,fx in sorted(static_effects.items()):
        if len(fx)!=2 or fx[0][1]==fx[1][1]:continue
        matches=[a for a in anchors if 0<=t-a['time_ms']<=40 and a['index']<fx[0][0] and a['xyz'] in [q for _,q in fx]]
        if not matches or len({a['xyz'] for a in matches})!=1:continue
        a=matches[0];origin=next(q for _,q in fx if q!=a['xyz'])
        teleport.append({'index':a['index']-0.5,'time_ms':a['time_ms'],'xyz':origin,'kind':'paired_teleport_origin','effect_indices':[i for i,_ in fx],'destination_index':a['index']})
    return out,anchors,commands,effect_candidates,edges,witnesses,samples,restored,counts,map_changes,locations,teleport,interactions

def candidates(start,steps,target,graph,max_states=20000,heading_limit=1,observed=None,regions=None):
    """Forward/backward feasible sets. Holds and one-tile moves within 45 degrees.
    Counts saturated at 1e12. A unique sequence is only unique in this model.
    """
    observed=graph if observed is None else observed
    regions={} if regions is None else regions
    layers=[{start:1}];trans=[];limit=10**12
    if any(not in_region(start,r) for r in regions.get(-1,())):return {'status':'unsupported','paths':0,'positions':[]}
    scores={start:(0,1)};backs=[]
    for step in steps:
        d=step['direction'];new={};arcs={};nscores={};back={}
        for a,n in layers[-1].items():
            dest={a}
            for b in graph.get(a,()):
                k=DIRECTIONS.index((b[0]-a[0],b[1]-a[1]));
                if min((k-d)%8,(d-k)%8)<=heading_limit:dest.add(b)
            # Endpoint reachability bound; cannot close more than one XY tile per command.
            rem=len(steps)-len(trans)-1
            dest={b for b in dest if max(abs(b[0]-target[0]),abs(b[1]-target[1]))<=rem and abs(b[2]-target[2])<=5*rem}
            dest={b for b in dest if all(in_region(b,r) for r in regions.get(len(trans),()))}
            if dest:arcs[a]=dest
            for b in dest:
                new[b]=min(limit,new.get(b,0)+n)
                if a==b:pen=2
                else:
                    k=DIRECTIONS.index((b[0]-a[0],b[1]-a[1]));pen=2*min((k-d)%8,(d-k)%8)+4*(b not in observed.get(a,()))
                oldcost,oldcount=scores[a];cost=oldcost+pen
                if b not in nscores or cost<nscores[b][0]:nscores[b]=(cost,oldcount);back[b]=a
                elif cost==nscores[b][0]:nscores[b]=(cost,min(limit,nscores[b][1]+oldcount))

        if len(new)>max_states:return {'status':'state_limit','paths':None,'positions':[]}
        if not new:return {'status':'unsupported','paths':0,'positions':[]}
        trans.append(arcs);layers.append(new);scores=nscores;backs.append(back)
    if target not in layers[-1]:return {'status':'unsupported','paths':0,'positions':[]}
    viable={target};result=[viable]
    for arcs in reversed(trans):
        viable={a for a,bs in arcs.items() if bs&viable};result.append(viable)
    result.reverse();count=layers[-1][target]
    best_cost,best_count=scores[target];path=[]
    if best_count==1:
        q=target
        for back in reversed(backs):path.append(q);q=back[q]
        path.reverse()
    return {'status':'unique_in_model' if count==1 else 'ambiguous','paths':count,'paths_saturated':count==limit,'best_model_cost':best_cost,'best_model_ties':best_count,'unique_best_model_route':path if best_count==1 else None,'positions':[{'index':s['index'],'time_ms':s['time_ms'],'possible_xyz':sorted(q),'candidate_count':len(q)} for s,q in zip(steps,result[1:])]}

def in_region(q,r):
    x,y,z=r['xyz'];return max(abs(q[0]-x),abs(q[1]-y))<=r['radius_xy'] and abs(q[2]-z)<=r['radius_z']

def segment_audit(anchors,commands,effects,graph,heading_limit=1,observed=None,interactions=()):
    # Direct packets are hard reset boundaries. Attached effects are candidate
    # observational anchors, not a guarantee about the client's queued phase.
    all_anchors=sorted(anchors+effects,key=lambda a:a['index']);rows=[];j=0
    for a,b in zip(all_anchors,all_anchors[1:]):
        steps=[]
        while j<len(commands) and commands[j]['index']<b['index']:
            if commands[j]['index']>a['index']:steps.append(commands[j])
            j+=1
        if not steps:continue
        regions=collections.defaultdict(list)
        for c in interactions:
            if a['index']<c['index']<b['index']:
                slot=max((k for k,s in enumerate(steps) if s['index']<c['index']),default=-1);regions[slot].append(c)
        r=candidates(a['xyz'],steps,b['xyz'],graph,heading_limit=heading_limit,observed=observed,regions=regions)
        rows.append({'start':a,'end':b,'commands':len(steps),'interaction_constraints':dict(regions),'endpoint_constraint':'hypothesis: no additional motion at next anchor; absolute packets may themselves reposition','result':r})
    if j<len(commands):rows.append({'start':all_anchors[-1],'end':None,'commands':len(commands)-j,'result':{'status':'unbounded_tail','paths':None,'positions':[]}})
    return rows

def holdout(samples,witnesses):
    """One-step cross-validation: no edge from held-out serial may train graph.
    Tests graph coverage, not historical local-player decisions."""
    n=covered=unique=correct=0
    for serial,ss in samples.items():
        graph=collections.defaultdict(set)
        for (a,b),ids in witnesses.items():
            if ids-{serial}:graph[a].add(b)
        for a,b,d,t in ss:
            n+=1; opts=set()
            for q in graph.get(a,()):
                k=DIRECTIONS.index((q[0]-a[0],q[1]-a[1]));
                if min((k-d)%8,(d-k)%8)<=1:opts.add(q)
            covered+=b in opts
            if len(opts)==1:unique+=1;correct+=b in opts
    return {'held_out_observed_moving_steps':n,'true_destination_in_graph_candidates':covered,'single_moving_candidate':unique,'single_moving_candidate_correct':correct,'note':'holds excluded in this test because sample is observed movement; conditional graph coverage, not local-player ground truth'}

def sequence_holdout(samples,witnesses):
    """Hide a non-player's intermediate positions, train without that serial.
    Contiguous observed movements are proxies for local directional commands;
    this is NOT a validation of forced-walk acceptance or queue timing.
    """
    counts=collections.Counter()
    for serial,ss in samples.items():
        graph=collections.defaultdict(set)
        for (a,b),ids in witnesses.items():
            if ids-{serial}:graph[a].add(b)
        runs=[];run=[]
        for row in ss:
            if run and (row[0]!=run[-1][1] or row[3]-run[-1][3]>750):
                runs.append(run);run=[]
            run.append(row)
        if run:runs.append(run)
        for run in runs:
            for pos in range(0,len(run)-4,5):
                chunk=run[pos:pos+5];truth=[r[1] for r in chunk];steps=[{'direction':r[2],'time_ms':r[3],'index':i} for i,r in enumerate(chunk)]
                r=candidates(chunk[0][0],steps,truth[-1],graph)
                counts['five_step_sequences']+=1
                if not r['positions']:continue
                counts['endpoint_reachable']+=1
                contains=all(q in {tuple(x) for x in row['possible_xyz']} for q,row in zip(truth,r['positions']))
                counts['all_true_positions_in_envelopes']+=contains
                if r.get('best_model_ties')==1:
                    counts['unique_best_sequences']+=1
                    match=sum(q==v for q,v in zip(truth,r['unique_best_model_route']))
                    counts['unique_best_exact_sequences']+=match==len(chunk)
                    counts['unique_best_correct_steps']+=match
    return dict(counts)

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('rpv',type=Path);p.add_argument('original',type=Path,help='v66 or unmodified export_full directory');p.add_argument('output',type=Path);p.add_argument('--base',type=Path,help='Optional lifecycle-corrected feed directory with same original event indices');p.add_argument('--assets',type=Path,help='Optional map0 reference assets for an expanded candidate model');p.add_argument('--ctf-flag-art',type=lambda x:int(x,0),help='Optional shard-specific flag interaction evidence');a=p.parse_args()
    boot=json.loads((a.original/'bootstrap.json').read_text());raw=json.loads((a.original/'clip.json').read_text());base=json.loads(((a.base or a.original)/'clip.json').read_text());s=ReplaySession(a.rpv)
    if s.sha256!=boot['recording_sha256'] or raw['bootstrap_sha256']!=digest(a.original/'bootstrap.json') or base['bootstrap_sha256']!=raw['bootstrap_sha256']:raise ValueError('Recording/bootstrap mismatch')
    fixed,anchors,cmd,fx,g,w,samples,restored,counts,maps,locations,teleport,interactions=evidence(s,boot,raw,base,a.ctf_flag_art)
    rows=segment_audit(anchors,cmd,fx+teleport,g,interactions=interactions);stats=collections.Counter();steps=collections.Counter()
    for r in rows:status=r['result']['status'];stats[status]+=1;steps[status]+=r['commands']
    assert sum(steps.values())==len(cmd)
    a.output.mkdir(parents=True,exist_ok=True);(a.output/'bootstrap.json').write_bytes((a.original/'bootstrap.json').read_bytes());write(a.output/'clip_anchor_repaired.json',fixed);write(a.output/'segments.json',rows)
    report={'recording_sha256':s.sha256,'total_packets':len(s.events),'post_bootstrap_events':len(raw['events']),'absolute_local_packet_counts':dict(counts),'restored_anchor_count':len(restored),'restored_anchors':restored,'direct_anchors_including_bootstrap':len(anchors),'candidate_attached_effects':len(fx),'candidate_paired_teleport_origins':teleport,'candidate_interactions':interactions,'directional_commands':len(cmd),'graph_edges':len(w),'graph_witness_serials':len(samples),'facet_packets':maps,'segment_counts':dict(stats),'command_counts_by_segment_status':dict(steps),'holdout':holdout(samples,w),'sequence_holdout':sequence_holdout(samples,w),'clip_sha256':digest(a.output/'clip_anchor_repaired.json'),'original_clip_sha256':digest(a.original/'clip.json'),'movement_inference_applied':False,'limitations':['Empirical graph can miss valid paths and include historical edges blocked at other times.','Strict graph assumes one tile or hold per packet and heading within one octant; expanded within two; historical queue not modeled.','Candidate rankings use penalties 2 per hold, 2 per heading octant, 4 per inferred edge; not calibrated probabilities.','Attached-effect coordinates are observational constraints only; absolute anchor can itself relocate player.','No inferred paths applied. Native animation timing and Windows playback not verified.']}
    if a.assets:
        from rpv_geometry_candidates_v71 import expand_graph
        eg,geometry=expand_graph(a.assets,boot['map_index'],g,locations|{x['xyz'] for x in anchors+fx+teleport})
        expanded=segment_audit(anchors,cmd,fx+teleport,eg,heading_limit=2,observed=g,interactions=interactions);write(a.output/'expanded_segments.json',expanded)
        ec=collections.Counter();es=collections.Counter()
        for r in expanded:ec[r['result']['status']]+=1;es[r['result']['status']]+=r['commands']
        geometry.update(segment_counts=dict(ec),command_counts_by_segment_status=dict(es),heading_limit_octants=2);report['expanded_geometry_model']=geometry
    write(a.output/'report.json',report);print(json.dumps({k:v for k,v in report.items() if k!='restored_anchors'},indent=2))
if __name__=='__main__':main()
