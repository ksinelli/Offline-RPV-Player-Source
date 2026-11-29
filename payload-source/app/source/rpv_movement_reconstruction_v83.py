"""RPV v4 acknowledged movement hypothesis. No changes to native playback.
Reference: archived Razor Core/PacketRec.cs ServerPacket, Core/Player.cs ProcessMove.
Exact historical binary unverified; conflicts preserved, not silently corrected.
"""
from rpv_movement_reconstruction_v82 import *

def acknowledged_xy(start,facing,steps):
    if facing is None:raise ValueError('Initial facing required')
    q=tuple(start[:2]);f=facing&7;rows=[]
    for s in steps:
        d=s['direction']&7;move=d==f
        if move:q=tuple(a+b for a,b in zip(q,DIRECTIONS[d]))
        rows.append((q,d,'move' if move else 'turn'));f=d
    return rows

def elevation_path(graph,start,path,end=None):
    layer={tuple(start)};links=[]
    for xy,d,action in path:
        edge={a:{b for b in ([a] if action=='turn' else graph.out.get(a,[()]*8)[d]) if b[:2]==xy} for a in layer}
        layer=set().union(*edge.values()) if edge else set()
        if not layer:return None
        links.append(edge)
    viable=layer if end is None else layer&{tuple(end)}
    if not viable:return None
    rows=[]
    for edge in reversed(links):
        rows.append(sorted(viable));viable={a for a,bs in edge.items() if bs&viable}
    assert tuple(start) in viable
    return list(reversed(rows))

def message_kind(b):
    if b[0]==0xc1 and len(b)>=50 and b[3:7]==b'\xff'*4:
        return {500109:'overload',500110:'fatigue',500111:'frozen',502643:'frozen_cast',1060164:'weapon_paralysis_received',1060163:'weapon_paralysis_delivered'}.get(int.from_bytes(b[14:18],'big'))
    if b[0]==0x1c and len(b)>=45 and b[14:44].split(b'\0',1)[0]==b'System':text=b[44:].split(b'\0',1)[0].decode('latin1').lower()
    elif b[0]==0xae and len(b)>=48 and b[18:48].split(b'\0',1)[0]==b'System':text=b[48:].decode('utf-16-be','replace').strip('\0').lower()
    else:return None
    if 'receive a paralyzing blow' in text:return 'weapon_paralysis_received'
    if 'deliver a paralyzing blow' in text:return 'weapon_paralysis_delivered'
    if 'frozen and cannot move' in text:return 'frozen'
    if 'frozen' in text and 'cast' in text:return 'frozen_cast'
    if 'fatigued to move' in text:return 'fatigue'
    if 'stunned' in text:return 'stun_text_unclassified'
    return None

def movement_lock(kind,*,damage=False,reflect=False,field_trigger=True,stamina=None,ghost=False):
    """User-described policy, only for a known active effect. No inferred duration."""
    if stamina==0 and not ghost:return 'blocked_fatigue'
    if kind=='paralyze_spell':return 'clear' if reflect or damage else 'blocked_magic'
    if kind=='paralyze_field':return 'clear' if damage or not field_trigger else 'blocked_magic'
    if kind in ('weapon_paralysis','stun'):return 'blocked_physical'
    return 'unknown'

def audit_status(s,boot):
    player=boot['world']['player_serial'];body=next(m['body'] for m in boot['world']['mobiles'] if m['serial']==player);obs=Observations(s,boot);counts=collections.Counter();messages=[];zeros=[];flags=[];ids=sorted(obs.commands)
    for k,e in enumerate(s.events):
        b=packet_bytes(s,e);a=position(b);t=e['time_ms'];op=b[0];counts[f'0x{op:02x}']+=1
        if a and a[0]==player:
            body=a[3];f=b[{0x20:10,0x77:15,0x78:17}[op]];flags.append(dict(index=k,time_ms=t,flags=f,body=body))
        msg=message_kind(b)
        if msg:
            j=bisect.bisect_left(ids,k);prev=ids[j-1] if j else None;nxt=ids[j] if j<len(ids) else None
            messages.append(dict(index=k,time_ms=t,kind=msg,opcode=op,previous_command=prev,next_command=nxt,previous_delay_ms=t-obs.commands[prev]['time_ms'] if prev is not None else None,next_delay_ms=obs.commands[nxt]['time_ms']-t if nxt is not None else None))
        if op==0x97 and obs.commands[k]['stamina'][0]==0:
            z=obs.commands[k]['stamina'];zeros.append(dict(index=k,time_ms=t,life=life(body),sample_age_ms=t-z[2],sample_index=z[3]))
    return dict(packet_counts=dict(counts),messages=messages,zero_stamina_commands=zeros,local_frozen_flag_updates=sum(bool(f['flags']&1) for f in flags),absolute_flag_updates=len(flags),message_counts=dict(collections.Counter(r['kind']+'_'+hex(r['opcode']) for r in messages)),zero_stamina_life_counts=dict(collections.Counter(r['life'] for r in zeros)))

def main():
    p=argparse.ArgumentParser(description=__doc__)
    for k in ('rpv','original','base','assets','v77','output'):p.add_argument(k,type=Path)
    a=p.parse_args();s=ReplaySession(a.rpv);boot=json.loads((a.original/'bootstrap.json').read_text());raw=json.loads((a.original/'clip.json').read_text());base=json.loads((a.base/'clip.json').read_text());assert s.sha256==boot['recording_sha256'] and raw['bootstrap_sha256']==digest(a.original/'bootstrap.json')==base['bootstrap_sha256']
    _,anchors,commands,fx,g,_,samples,_,_,_,_,tele,_=evidence(s,boot,raw,base);player=boot['world']['player_serial'];start=next(m for m in boot['world']['mobiles'] if m['serial']==player);anchors[0]['direction']=start['direction'];anchors[0]['body']=start['body'];_,_,_,ghost_edges=packet_audit(s,boot,raw)
    loc={xyz(m) for m in boot['world']['mobiles'] if m['serial']!=player and m['body'] in LIVING}
    for e in s.events:
        v=position(packet_bytes(s,e))
        if v and v[0]!=player and v[3] in LIVING:loc.add(v[1])
    expanded,_=expand_graph(a.assets,boot['map_index'],g,loc);graph,_=shared_graph(expanded,ghost_edges);ids=[c['index'] for c in commands];status=audit_status(s,boot);stats=collections.Counter();intervals=[];timeline=[];tp={r['destination_index']:r for r in tele}
    def between(x,y):return commands[bisect.bisect_right(ids,x['index']):bisect.bisect_left(ids,y['index'])]
    for x,y in zip(anchors,anchors[1:]+[dict(index=len(s.events),time_ms=s.events[-1]['time_ms'],kind='tail',xyz=None)]):
        steps=between(x,y)
        if not steps:continue
        path=acknowledged_xy(x['xyz'],x['direction'],steps);last=path[-1][0];end=y['xyz'];match=end is not None and tuple(end[:2])==last;origin=tp.get(y['index']);origin_match=bool(origin and tuple(origin['xyz'][:2])==last);goal=tuple(end) if match else tuple(origin['xyz']) if origin_match else None
        z=elevation_path(graph,x['xyz'],path,goal);intervals.append(dict(start=x,end=y,commands=len(steps),predicted_end_xy=last,xy_match=match,teleport_origin_match=origin_match,elevation_path_available=z is not None,conditioned_xyz_goal=goal))
        stats['intervals']+=1;stats['commands']+=len(steps);stats['xy_matched_intervals']+=match;stats['xy_matched_commands']+=len(steps)*match;stats['teleport_origin_matched_intervals']+=origin_match;stats['teleport_origin_matched_commands']+=len(steps)*origin_match;stats['z_path_intervals']+=z is not None;stats['z_path_commands']+=len(steps)*(z is not None);stats['unique_xyz_in_matched_intervals']+=sum(len(q)==1 for q in z) if z is not None and goal else 0
        for i,(c,(xy,d,action)) in enumerate(zip(steps,path)):
            stats[action]+=1;timeline.append(dict(**c,acknowledged_xy=xy,acknowledged_action=action,conditional_xyz=z[i] if z is not None else [],endpoint_compatible=bool(goal),end_anchor_index=y['index']))
    assert [r['index'] for r in timeline]==ids
    benchmarks={};a.output.mkdir(parents=True,exist_ok=True)
    for label in ('standard','longer'):
        cnt=collections.Counter();details=[]
        for r in json.loads((a.v77/(label+'_with_projectiles.json')).read_text()):
            x,y=r['start'],r['end'];steps=between(x,y);path=acknowledged_xy(x['xyz'],x['direction'],steps);z=elevation_path(graph,x['xyz'],path,tuple(y['xyz'])) if path and path[-1][0]==tuple(y['xyz'][:2]) else None
            hs=[r['hidden']] if label=='standard' else [h['hidden'] for h in r['hidden']]
            for h in hs:
                i=bisect.bisect_left([c['index'] for c in steps],h['index'])-1;q=path[i][0] if i>=0 else tuple(x['xyz'][:2]);truth=tuple(h['xyz']);opts=z[i] if z is not None and i>=0 else [];cnt['total']+=1;cnt['unconditioned_xy_correct']+=q==truth[:2];cnt['xyz_in_candidates']+=truth in opts;cnt['xyz_correct_singleton']+=len(opts)==1 and truth in opts;cnt['xyz_wrong_singleton']+=len(opts)==1 and truth not in opts;details.append(dict(hidden=h,predicted_xy=q,conditioned_xyz=opts))
        benchmarks[label]=dict(cnt);write(a.output/(label+'_holdout.json'),details)
    report=dict(recording_sha256=s.sha256,ack_model=dict(stats),status_audit=status,holdouts=benchmarks,movement_inference_applied=False,limitations=['Archived Razor v4 code supports acknowledgment interpretation; exact recording binary not verified.','XY can conflict with snapshots due to relocation, queue timing, omitted data or model mismatch.','Z candidates from graph, not original ZTop.','No hard stamina or freeze rejection of acknowledged commands.','No guessed stun duration. No changes to playback.'])
    for name,value in [('report',report),('intervals',intervals),('command_timeline',timeline)]:write(a.output/(name+'.json'),value)
    print(json.dumps({k:v for k,v in report.items() if k!='status_audit'},indent=2));print(status['message_counts'],status['zero_stamina_life_counts'],status['local_frozen_flag_updates'])
if __name__=='__main__':main()
