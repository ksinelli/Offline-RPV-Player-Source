"""Read-only partial model of legacy Razor's playback-side XY state.
Not a client emulator: map Z, calibration, outgoing traffic, range filtering,
clock and native DLL behavior are not modeled. Never changes the recording.
"""
from pathlib import Path
from collections import Counter
from dataclasses import dataclass
import argparse, csv, json
import calibration_rpv_reader_v185 as r

OFFSETS=((0,-1),(1,-1),(1,0),(1,1),(0,1),(-1,1),(-1,0),(-1,-1))
@dataclass
class Pose:
    x:int
    y:int
    facing:int
    def command(self, direction):
        heading=direction&7
        stepped=heading==(self.facing&7)
        if stepped:
            dx,dy=OFFSETS[heading]; self.x+=dx; self.y+=dy
        self.facing=direction
        return stepped

def anchor(packet, serial, facing):
    op=packet[0]
    if op==0x76:
        return int.from_bytes(packet[1:3],'big'),int.from_bytes(packet[3:5],'big'),facing
    if op not in (0x20,0x77,0x78): return None
    start=3 if op==0x78 else 1
    if int.from_bytes(packet[start:start+4],'big')!=serial: return None
    xoff={0x20:11,0x77:7,0x78:9}[op]
    doff={0x20:17,0x77:12,0x78:14}[op]
    return int.from_bytes(packet[xoff:xoff+2],'big'),int.from_bytes(packet[xoff+2:xoff+4],'big'),packet[doff]

def audit(path, output=None):
    d=r.inspect(path); parsed=r.parse_events(d)
    if not d['md5_valid'] or not parsed['complete']: raise ValueError('Recording checksum or complete parse failed')
    p=r.parse_world_snapshot(d)['player_start']; serial=int(p['serial'],16)
    modes={'all_self_position_packets':Pose(p['x'],p['y'],p['direction']), 'only_0x20':Pose(p['x'],p['y'],p['direction'])}
    counts=Counter(); steps=Counter(); checkpoints=[]; trace=[]; data=d['raw']
    for i,e in enumerate(parsed['events']):
        o=e['raw_offset']; op=data[o]; b=data[o:o+19]; t=e['time_ms']
        if op==0x97:
            state=modes['all_self_position_packets']; before=(state.x,state.y,state.facing)
            for name,pose in modes.items(): steps[name]+=pose.command(b[1])
            trace.append([i,t,*before,b[1],state.x,state.y,state.facing]); counts['0x97']+=1
        else:
            a=anchor(b,serial,modes['all_self_position_packets'].facing)
            if a is None: continue
            counts[f'0x{op:02x}']+=1
            x,y,direction=a
            if op==0x20:
                checkpoints.append({'index':i,'t_ms':t,'recorded_xy':[x,y],**{name:{'xy':[pose.x,pose.y],'tile_error':max(abs(x-pose.x),abs(y-pose.y))} for name,pose in modes.items()}})
            modes['all_self_position_packets']=Pose(x,y,direction)
            if op==0x20: modes['only_0x20']=Pose(x,y,direction)
    if output:
        with open(output,'w',newline='') as f:
            w=csv.writer(f);w.writerow(['recorded_index','recorded_time_ms','generated_pre_x_candidate','generated_pre_y_candidate','pre_facing','recorded_direction','post_x_candidate','post_y_candidate','post_facing']);w.writerows(trace)
    return {'recording':Path(path).name,'complete':True,'recorded_packets':len(parsed['events']), 'counts':dict(counts),'projected_generated_pre_updates':counts['0x97'],'modeled_steps':dict(steps),'first_checkpoints':checkpoints[:2], 'mean_chebyshev_checkpoint_error_tiles':{name:round(sum(c[name]['tile_error'] for c in checkpoints)/len(checkpoints),3) if checkpoints else None for name in modes},'limitations':'XY-only source model assumes self 0x78 accepted; no historical map/Z/calibration, client response or range logic; neither path is proof of gameplay.'}
if __name__=='__main__':
    ap=argparse.ArgumentParser();ap.add_argument('recordings',nargs='+',type=Path);ap.add_argument('--out',type=Path,default=Path('.'));args=ap.parse_args();args.out.mkdir(exist_ok=True,parents=True)
    results=[audit(p,args.out/f'trace_{i+1}.csv') for i,p in enumerate(args.recordings)]
    (args.out/'audit_results.json').write_text(json.dumps(results,indent=2)+'\n');print(json.dumps(results,indent=2))
