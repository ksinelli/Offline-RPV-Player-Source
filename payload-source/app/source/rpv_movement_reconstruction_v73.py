"""Facing-aware, uncertainty-preserving movement lattice. Diagnostic only.
Models are hypotheses, not historical client execution. No video input required.
"""
import argparse, bisect, collections, json
from pathlib import Path
from rpv_movement_reconstruction_v71 import evidence, position, packet_bytes, xyz, digest, write, DIRECTIONS, in_region
from rpv_movement_reconstruction_v72 import angle, heading, reverse_graph, chunks, proxy, rank
from rpv_player_core_v53 import ReplaySession


def lattice(start, steps, end, graph, *, start_facing=None, max_offset=1,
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
                    if angle(h,d)<=max_offset:options.add((b,h,'move'))
            good=[]
            for b,h,act in options:
                if max(abs(b[0]-end[0]),abs(b[1]-end[1]))>rem or abs(b[2]-end[2])>5*rem:continue
                if not all(in_region(b,r) for r in regions.get(i,())):continue
                nxt.add((b,h));good.append(((b,h),act))
            if good:arcs[q,f]=good
        if not nxt or len(nxt)>max_states:return None
        frontier=nxt;layers.append(arcs)
    viable={s for s in frontier if s[0]==end}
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


def collect_outcomes(session,boot):
    """Observed remote motion/turn outcomes, not local 0x97 acceptance labels."""
    p=boot['world']['player_serial'];last={m['serial']:(xyz(m),m['direction']&7,m['body'],0) for m in boot['world']['mobiles'] if m['serial']!=p};rows=collections.defaultdict(list);counts=collections.Counter()
    for idx in range(boot['packet_index'],len(session.events)):
        e=session.events[idx];b=packet_bytes(session,e);t=e['time_ms']
        if b[0]==0x1d and len(b)==5:last.pop(int.from_bytes(b[1:5],'big'),None)
        a=position(b)
        if not a:continue
        s,q,d,body=a;d&=7
        if s==p:continue
        old=last.get(s);last[s]=q,d,body,t
        if b[0]!=0x77 or not old or body not in (400,401) or old[2] not in (400,401) or not 0<=t-old[3]<=750:continue
        v,f,_,_=old
        if q==v:kind='turn' if d!=f else 'unchanged'
        elif (q[0]-v[0],q[1]-v[1]) in DIRECTIONS and abs(q[2]-v[2])<=5:kind='move_changed_facing' if d!=f else 'move_same_facing'
        else:counts['nonadjacent_or_vertical']+=1;continue
        counts[kind]+=1
        if kind!='unchanged':rows[s].append((v,q,d,t,f,kind))
    return rows,dict(counts)


def tally(c, env, truth):
    c['total']+=1;c['total_steps']+=len(truth)
    if env is None:return
    c['reachable']+=1;c['reachable_steps']+=len(truth)
    hit=[q in r['possible_xyz'] for r,q in zip(env,truth)];c['all_truth_in_envelope']+=all(hit);c['truth_in_envelope_steps']+=sum(hit)
    single=[len(r['possible_xyz'])==1 for r in env];c['singleton_steps']+=sum(single);c['singleton_correct_steps']+=sum(a and b for a,b in zip(single,hit));c['fully_singleton_sequences']+=all(single);c['fully_singleton_exact']+=all(single) and all(hit)


def benchmark(samples,witnesses,outcomes):
    result={}
    for n in (5,10):
        for mode in ('observed_moves','synthetic_stress','observed_turns_and_moves'):
            counts={p:collections.Counter() for p in ('exact_heading','relaxed_heading','turn_required','exact_turn_required','exact_turn_reverse','relaxed_reverse')}
            for serial,rs in sorted((outcomes if mode=='observed_turns_and_moves' else samples).items()):
                g=collections.defaultdict(set)
                for (a,b),ids in witnesses.items():
                    if ids-{serial}:g[a].add(b)
                rev=reverse_graph(g)
                for i,chunk in enumerate(chunks(rs,n)):
                    if mode=='observed_turns_and_moves':
                        if not any(r[5]=='turn' for r in chunk) or any(b[4]!=a[2] for a,b in zip(chunk,chunk[1:])):continue
                        steps=[{'direction':r[2],'time_ms':r[3]} for r in chunk];truth=[r[1] for r in chunk];f=chunk[0][4]
                    else:steps,truth=proxy(chunk,mode=='synthetic_stress',serial*100000+i+n);f=None
                    for p,c in counts.items():
                        env=lattice(chunk[0][0],steps,truth[-1],rev if p in ('relaxed_reverse','exact_turn_reverse') else g,start_facing=f,max_offset=0 if p in ('exact_heading','exact_turn_required','exact_turn_reverse') else 1,turn_required=p in ('turn_required','exact_turn_required','exact_turn_reverse'))
                        tally(c,env,truth)
            result[f'{n}_{mode}']={p:dict(c) for p,c in counts.items()}
    return result


def local_audit(anchors,cmd,effects,teleport,graph,interactions):
    aa=sorted(anchors+effects+teleport,key=lambda a:a['index']);i=0;rows=[];counts=collections.Counter();rev=reverse_graph(graph)
    for a,b in zip(aa,aa[1:]):
        steps=[]
        while i<len(cmd) and cmd[i]['index']<b['index']:
            if cmd[i]['index']>a['index']:steps.append(cmd[i])
            i+=1
        if not steps:continue
        regions=collections.defaultdict(list)
        for c in interactions:
            if a['index']<c['index']<b['index']:
                slot=max((j for j,s in enumerate(steps) if s['index']<c['index']),default=-1);regions[slot].append(c)
        # Compare narrow and broad envelopes; never infer missing paths as facts.
        kw=dict(start_facing=a.get('direction'),regions=regions)
        strict=lattice(a['xyz'],steps,b['xyz'],graph,max_offset=0,**kw)
        broad=lattice(a['xyz'],steps,b['xyz'],rev,**kw)
        turn=lattice(a['xyz'],steps,b['xyz'],rev,max_offset=0,turn_required=True,**kw)
        n=len(steps);counts['commands']+=n
        counts['exact_heading_reachable_commands']+=n if strict is not None else 0
        counts['exact_turn_reachable_commands']+=n if turn is not None else 0
        counts['exact_turn_singleton_commands']+=sum(len(r['possible_xyz'])==1 for r in turn or [])
        if max(abs(a['xyz'][0]-b['xyz'][0]),abs(a['xyz'][1]-b['xyz'][1]))>n:
            counts['xy_distance_exceeds_command_count']+=n
        if broad is None:counts['unsupported_commands']+=n;status='unsupported'
        else:
            status='conditional_envelope';counts['conditional_singleton_commands']+=sum(len(r['possible_xyz'])==1 for r in broad);counts['ambiguous_commands']+=sum(len(r['possible_xyz'])>1 for r in broad)
        rows.append({'start':a,'end':b,'status':status,'command_indices':[s['index'] for s in steps],'exact_heading_reachable':strict is not None,'exact_turn_reachable':turn is not None,'positions':broad or [],'turn_model_positions':turn or []})
    counts['tail_commands']=len(cmd)-i;counts['commands']+=len(cmd)-i
    return rows,dict(counts)


def local_anchor_holdout(anchors, commands, teleport, graph):
    """Hide middle actual local 0x77 XYZ, predict at its packet boundary.
    Known paired teleport destination packets excluded from middle/end;
    no local effects, hidden anchor coordinates, OBS or pickup used to fit.
    Overlapping triples are diagnostics, not independent statistical trials.
    """
    ids=[a['index'] for a in commands];tp={a['destination_index'] for a in teleport};rev=reverse_graph(graph)
    counts={p:collections.Counter() for p in ('v72_rank','exact_heading','relaxed_reverse','exact_turn_reverse','previous_anchor','next_anchor')};rows=[]
    for a,b,c in zip(anchors,anchors[1:],anchors[2:]):
        if b['kind']!='0x77' or b['index'] in tp or c['index'] in tp:continue
        lo=bisect.bisect_right(ids,a['index']);mid=bisect.bisect_left(ids,b['index']);hi=bisect.bisect_left(ids,c['index'])
        if lo==mid or mid==hi:continue
        steps=commands[lo:hi];split=mid-lo-1;out={}
        for p,ct in counts.items():
            ct['total']+=1
            if p in ('previous_anchor','next_anchor'):
                opts=[a['xyz'] if p=='previous_anchor' else c['xyz']];ct['reachable']+=1
            elif p=='v72_rank':
                r=rank(a['xyz'],steps,c['xyz'],graph)
                opts=[r['route'][split]] if r and r['unique_best'] else None
                ct['reachable']+=r is not None
            else:
                env=lattice(a['xyz'],steps,c['xyz'],graph if p=='exact_heading' else rev,start_facing=a.get('direction'),max_offset=1 if p=='relaxed_reverse' else 0,turn_required=p=='exact_turn_reverse')
                opts=env[split]['possible_xyz'] if env else None
                ct['reachable']+=env is not None
            if opts:
                ct['reported']+=1;ct['includes_actual']+=b['xyz'] in opts;ct['singleton']+=len(opts)==1;ct['singleton_correct']+=len(opts)==1 and b['xyz'] in opts
            out[p]=opts
        rows.append({'start':a,'withheld':b,'end':c,'commands_before':mid-lo,'commands_after':hi-mid,'predictions':out})
    return {k:dict(v) for k,v in counts.items()},rows


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('rpv',type=Path);p.add_argument('original',type=Path);p.add_argument('base',type=Path);p.add_argument('output',type=Path);p.add_argument('--ctf-flag-art',type=lambda x:int(x,0));a=p.parse_args()
    s=ReplaySession(a.rpv);boot=json.loads((a.original/'bootstrap.json').read_text());raw=json.loads((a.original/'clip.json').read_text());base=json.loads((a.base/'clip.json').read_text())
    if s.sha256!=boot['recording_sha256'] or raw['bootstrap_sha256']!=digest(a.original/'bootstrap.json') or base['bootstrap_sha256']!=raw['bootstrap_sha256']:raise ValueError('Recording/bootstrap mismatch')
    _,anchors,cmd,fx,g,w,samples,_,_,_,_,tele,inter=evidence(s,boot,raw,base,a.ctf_flag_art)
    outcomes,observed=collect_outcomes(s,boot);bench=benchmark(samples,w,outcomes);rows,counts=local_audit(anchors,cmd,fx,tele,g,inter);local_holdout,local_holdout_rows=local_anchor_holdout(anchors,cmd,tele,g)
    assert counts['commands']==len(cmd)==sum(counts.get(k,0) for k in ('conditional_singleton_commands','ambiguous_commands','unsupported_commands','tail_commands'))
    a.output.mkdir(parents=True,exist_ok=True);report={'recording_sha256':s.sha256,'observed_remote_outcomes':observed,'benchmark':bench,'local_counts':counts,'actual_local_anchor_holdout':local_holdout,'movement_inference_applied':False,'limitations':['Observed remote outcomes are not local command acceptance','Synthetic stress is arbitrary and not actual recorded rejected requests','Turn-required is a hypothesis, not a rule of the original client','No historical animation or queue consumption timings inferred','Envelope conditional on endpoint positions, incomplete observed graph and inferred reverse edges; singleton is not proof','No OBS used or native playback changed']};write(a.output/'report.json',report);write(a.output/'local_envelopes.json',rows);write(a.output/'local_anchor_holdout.json',local_holdout_rows);print(json.dumps(report,indent=2))
if __name__=='__main__':main()
