"""Validate v84 predictions without using held-out effect coordinates to select paths.
Preserve every absolute packet and acknowledged command; no native playback changes.
"""
import argparse,bisect,collections,json
from pathlib import Path
from rpv_movement_reconstruction_v71 import packet_bytes,position,xyz,write
from rpv_movement_reconstruction_v78 import local_lifecycles,relocation_boundaries
from rpv_movement_reconstruction_v77 import projectile_evidence
from rpv_player_core_v53 import ReplaySession
from offline_rpv import decode_c0_effect


def classify_interval(row,boundaries,commands):
    a,b=row['start'],row['end']; p=row['predictions']['dynamic_witness_tile'][-1]
    if row['goal'] is not None:
        return 'position_endpoint' if row['goal']==b['xyz'] else 'paired_teleport_departure'
    if b['xyz'] is None:return 'unbracketed_tail'
    if b['index'] in boundaries:return boundaries[b['index']]
    if max(abs(x-y) for x,y in zip(a['xyz'][:2],b['xyz'][:2]))>len(commands):
        return 'displacement_exceeds_command_count'
    return 'unexplained_xy_disagreement'


def audit_effects(entries,effects,lag_ms=250):
    ids=[q['index'] for q in entries]; counts=collections.defaultdict(collections.Counter);out=[]
    for e in effects:
        slot=bisect.bisect_left(ids,e['index'])-1
        if slot<0:continue
        cur=entries[slot];q=e['xyz'];p=cur['xyz'];exact=q==p;xy=q[:2]==p[:2]
        # One previous state is admissible only if preceding transition is a command
        # and sufficiently recent. One next state only if next event is a command,
        # never cross an intervening authoritative relocation.
        adjacent=[]
        if cur['source']=='ack_prediction' and slot>0 and 0<=e['time_ms']-cur['time_ms']<=lag_ms:
            adjacent.append(entries[slot-1])
        if slot+1<len(entries) and entries[slot+1]['source']=='ack_prediction' and 0<=entries[slot+1]['time_ms']-e['time_ms']<=lag_ms:
            adjacent.append(entries[slot+1])
        neighbor=any(q==r['xyz'] for r in adjacent)
        for key in (e['kind'],'all','source_'+cur['source']):
            c=counts[key];c['total']+=1;c['exact_xyz']+=exact;c['exact_xy']+=xy;c['adjacent_command_match_only']+=not exact and neighbor;c['no_exact_or_adjacent_match']+=not exact and not neighbor
        out.append(dict(evidence=e,predicted=p,prediction_index=cur['index'],source=cur['source'],interval=cur.get('interval'),exact_xyz=exact,exact_xy=xy,adjacent_command_match_only=not exact and neighbor,adjacent_candidates=[r['xyz'] for r in adjacent]))
    return {k:dict(v) for k,v in counts.items()},out


def main():
    p=argparse.ArgumentParser(description=__doc__)
    for k in ('rpv','original','v83','v84','output'):p.add_argument(k,type=Path)
    a=p.parse_args();a.output.mkdir(parents=True,exist_ok=True);s=ReplaySession(a.rpv)
    boot=json.loads((a.original/'bootstrap.json').read_text());assert boot['recording_sha256']==s.sha256
    for folder in (a.v83,a.v84):assert json.loads((folder/'report.json').read_text())['recording_sha256']==s.sha256
    player=boot['world']['player_serial'];m=next(m for m in boot['world']['mobiles'] if m['serial']==player)
    anchors=[dict(index=boot['packet_index']-1,time_ms=0,xyz=list(xyz(m)),direction=m['direction'],body=m['body'],kind='bootstrap')];fx=[];cmd={}
    for k,e in enumerate(s.events[boot['packet_index']:],boot['packet_index']):
        b=packet_bytes(s,e);t=e['time_ms'];v=position(b)
        if v and v[0]==player:anchors.append(dict(index=k,time_ms=t,xyz=list(v[1]),direction=v[2],body=v[3],kind=f'0x{b[0]:02X}'))
        if b[0]==0x97:cmd[k]=dict(index=k,time_ms=t,direction=b[1]&7,raw_direction=b[1])
        if b[0]==0xc0 and len(b)==36:
            f=decode_c0_effect(b,t);q=(f.source_x,f.source_y,f.source_z)
            if f.kind==3 and f.source_serial==player and f.target_serial==0 and q==(f.target_x,f.target_y,f.target_z):fx.append(dict(index=k,time_ms=t,xyz=list(q),kind='attached_effect',graphic=f.graphic))
    fx.extend(dict(e,xyz=list(e['xyz'])) for e in projectile_evidence(s,player,boot['packet_index']));fx.sort(key=lambda e:e['index'])
    cycles=local_lifecycles(anchors,m['body']);boundaries,clusters=relocation_boundaries(anchors,cycles)
    rows=[r for r in json.loads((a.v84/'paths.json').read_text()) if r['label']=='full'];counts=collections.defaultdict(collections.Counter);entries=[dict(r,source='absolute_packet' if r['kind']!='bootstrap' else 'bootstrap') for r in anchors];disagreements=[]
    for r in rows:
        cc=[cmd[i] for i in r['indices']];kind=classify_interval(r,boundaries,cc);c=counts[kind];c['intervals']+=1;c['commands']+=len(cc)
        path=r['predictions']['dynamic_witness_tile'];assert len(path)==len(cc)
        if r['goal'] is not None:assert path[-1]==r['goal'], ('Endpoint mismatch',r['end'])
        entries.extend(dict(q,xyz=v,source='ack_prediction',interval=kind,end_anchor_index=r['end']['index']) for q,v in zip(cc,path))
        if r['goal'] is None:
            b=r['end'];p=path[-1];disagreements.append(dict(start=r['start'],end=b,kind=kind,commands=len(cc),predicted_end=p,delta_xyz=[y-x for x,y in zip(p,b['xyz'])] if b['xyz'] else None))
    entries.sort(key=lambda q:q['index']);assert len({q['index'] for q in entries})==len(entries)==len(cmd)+len(anchors)
    metrics,checks=audit_effects(entries,fx);report=dict(recording_sha256=s.sha256,interval_classification={k:dict(v) for k,v in counts.items()},absolute_packets=len(anchors)-1,commands=len(cmd),effect_validation=metrics,relocation_clusters=clusters,limitations=['Absolute packets reset position, no inferred path overwrites them.','Effect coordinates are proxy observations with possible timing or semantic differences. Adjacent match is not exact packet-order match.','Relocation classification identifies boundaries, not verified prefix paths.','v84 predictions unchanged; no footage or effects used to select new paths.','No native playback changes.'])
    for name,obj in [('report',report),('position_timeline',entries),('effect_validation',checks),('mismatches',disagreements)]:write(a.output/(name+'.json'),obj)
    print(json.dumps(report,indent=2))
if __name__=='__main__':main()
