"""Read-only check of the specifically reported Arch Enemy teleport.
The graph is an ambiguity test, not a movement generator."""
import argparse, collections, json
from pathlib import Path
from rpv_player_core_v53 import ReplaySession
from offline_rpv import DIRECTIONS,decode_c0_effect

def audit(rpv,clip_path):
    session=ReplaySession(rpv)
    clip=json.loads(Path(clip_path).read_text())
    from hashlib import sha256
    if sha256(Path(clip_path).read_bytes()).hexdigest()!='cd61d253c76d2fcb57059332c1fd21c4ab2e5e1ddd6a2d9f4a8c9c4928baa012':raise ValueError('This audit targets the original v66 feed')
    p=session.world.player_serial
    raw=[]
    for e in session.events:
        t=e['time_ms'];o=e['raw_offset'];packet=session._raw[o:o+e['packet_size']]
        if 11139<=t<=13306 and packet[0] in (0x1c,0x20,0xc0,0x54,0x97):raw.append({'time_ms':t,'packet_hex':packet.hex()})
    effects=[r for r in raw if r['time_ms']==13305 and r['packet_hex'].startswith('c0')]
    def effect_xyz(r):
        b=bytes.fromhex(r['packet_hex']);return (int.from_bytes(b[12:14],'big'),int.from_bytes(b[14:16],'big'),int.from_bytes(b[16:17],'big',signed=True))
    # 0xC0 format: kind(1), source/target serials(8), art(2), x/y/z.
    assert len(effects)==2
    origin,target=map(effect_xyz,effects);assert origin==(5987,419,-22) and target==(5986,428,-8)
    steps=[(e['time_ms'],e['forced_direction']&7) for e in clip['events'] if 7911<e['time_ms']<13302 and e['packet_id']==0x97]
    prev={};edges=collections.defaultdict(set)
    for e in clip['events']:
        for s in e['mobiles_remove']:prev.pop(s,None)
        if e['packet_id'] not in (0x77,0x78,0x20):continue
        for m in e['mobiles_upsert']:
            s=m['serial'];q=(m['x'],m['y'],m['z']);old=prev.get(s);prev[s]=q
            if e['packet_id']==0x77 and s!=p and old and (q[0]-old[0],q[1]-old[1]) in DIRECTIONS and all(5983<=a[0]<=5995 and 405<=a[1]<=420 for a in (q,old)) and abs(q[2]-old[2])<=2:edges[old].add(q)
    start=(5993,405,-22);states={start:(0,1)}
    for t,d in steps:
        new={}
        for a,(cost,count) in states.items():
            for b in edges[a]|{a}:
                if a==b:pen=1
                else:
                    k=DIRECTIONS.index((b[0]-a[0],b[1]-a[1]));dist=min((k-d)%8,(d-k)%8)
                    if dist>1:continue
                    pen=dist
                n=cost+pen
                if b not in new or n<new[b][0]:new[b]=(n,count)
                elif n==new[b][0]:new[b]=(n,new[b][1]+count)
        states=new
    return {'recording_sha256':session.sha256,'player_serial':p,'likely_teleport_origin':origin,'teleport_destination':target,'forced_command_count':len(steps),'starting_authoritative_xyz':start,'native_v66_pre_teleport_xyz_from_log':[5985,414,-22],'graph_method':'Adjacent non-player 0x77 edges from full recording, remove lifecycle, Z change <=2; each command permits hold or exact/adjacent heading; equal cost 1 for hold or adjacent heading. This deliberately permissive ambiguity test is NOT historical collision/queue simulation.','minimum_penalty_and_route_count':states.get(origin),'raw_packet_evidence':raw,'movement_changed':False}
if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('rpv',type=Path);p.add_argument('clip',type=Path);p.add_argument('output',type=Path);a=p.parse_args();r=audit(a.rpv,a.clip);a.output.write_text(json.dumps(r,indent=2)+'\n');print({k:v for k,v in r.items() if k!='raw_packet_evidence'})
