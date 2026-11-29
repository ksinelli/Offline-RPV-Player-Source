#!/usr/bin/env python3
"""Report RPV 0x97 packet-arrival bursts, not accepted client queue entries.

The client's 76ms gate is a minimum elapsed threshold, not a fixed timer.
76 synthetic phase bins are *sensitivity experiments*, not a queue simulation.
"""
from __future__ import annotations
import argparse
import collections
import csv
import hashlib
import json
from pathlib import Path
from rpv_inspector import inspect,parse_events

PERIOD=76


def max_arrivals_in_open_window(arrivals:list[int], period:int=PERIOD)->dict:
    """Max arrivals with last-first < period (window [a,a+period))."""
    if period<=0:raise ValueError('positive period required')
    if any(x<0 or not isinstance(x,int) for x in arrivals):raise ValueError('nonnegative integer timestamps required')
    if arrivals!=sorted(arrivals):raise ValueError('timestamps must be ordered')
    lo=0;best={'max_packets':0,'first_time_ms':None,'last_time_ms':None,'first_index':None,'last_index':None}
    for hi,t in enumerate(arrivals):
        while t-arrivals[lo]>=period:lo+=1
        n=hi-lo+1
        if n>best['max_packets']:
            best={'max_packets':n,'first_time_ms':arrivals[lo],'last_time_ms':t,
                  'first_index':lo,'last_index':hi}
    return best


def phase_bins(arrivals:list[int], phase:int, period:int=PERIOD)->dict:
    if not isinstance(phase,int) or not 0<=phase<period:raise ValueError('phase out of range')
    if period<=0:raise ValueError('positive period required')
    if arrivals!=sorted(arrivals):raise ValueError('timestamps must be ordered')
    groups=collections.defaultdict(list)
    for i,t in enumerate(arrivals):groups[(t-phase)//period].append((i,t))
    hist=collections.Counter(len(v) for v in groups.values())
    packed=[]
    for b,v in sorted(groups.items()):
        if len(v)>=3:
            packed.append({'bin_start_ms':phase+b*period,'bin_end_exclusive_ms':phase+(b+1)*period,
                           'packet_count':len(v),'first_time_ms':v[0][1],'last_time_ms':v[-1][1],
                           'first_arrival_index':v[0][0], 'last_arrival_index':v[-1][0]})
    return {'phase_ms':phase,'max_packets_in_a_bin':max(hist,default=0),
            'bins_with_two_or_more':sum(n for k,n in hist.items() if k>=2),
            'bins_with_three_or_more':sum(n for k,n in hist.items() if k>=3),
            'bins_with_four_or_more':sum(n for k,n in hist.items() if k>=4),
            'bins_with_five_or_more':sum(n for k,n in hist.items() if k>=5),
            'dense_bins':packed}


def analyze(info:dict,parsed:dict)->dict:
    if not info.get('md5_valid') or not parsed.get('complete') or parsed.get('error'):
        raise ValueError('RPV checksum or packet stream incomplete')
    arrivals=[e['time_ms'] for e in parsed['events'] if e['packet_id']=='0x97']
    maxima=max_arrivals_in_open_window(arrivals)
    phases=[phase_bins(arrivals,p) for p in range(PERIOD)]
    summary=[{k:v for k,v in x.items() if k!='dense_bins'} for x in phases]
    return {'rpv_filename':Path(info['file']).name,
            'sha256':hashlib.sha256(Path(info['file']).read_bytes()).hexdigest(),
            'parsed_packets':len(parsed['events']), 'raw_0x97_packet_arrivals':len(arrivals),
            'fixed_bin_period_ms_hypothesis':PERIOD,
            'rolling_window_maximum':maxima,
            'phase_bin_summary':summary,
            'dense_phase_bins':[{'phase_ms':p['phase_ms'],**b} for p in phases for b in p['dense_bins']],
            'five_or_more_packet_bins_in_any_phase':sum(x['bins_with_five_or_more'] for x in phases),
            'maximum_fixed_bin_count_across_phases':max(x['max_packets_in_a_bin'] for x in phases),
            'limits':[
                'These numbers count RPV 0x97 packets, NOT admitted queue slots or executed steps.',
                'The original client can reject a packet before insertion, reset a full queue, or later trim its entries.',
                'The 76ms interval is an original-client MINIMUM update threshold, not a guaranteed periodic timer.',
                'Any queue backlog from earlier periods is unknown; no five-packet burst does not prove queue capacity was available.',
                'Exactly-on-boundary ordering and Windows update jitter are not recorded in the RPV.',
                'No changes to existing video movement or animation are implied.'
            ]}


def write_outputs(result:dict,out:Path)->None:
    out.mkdir(parents=True,exist_ok=True)
    (out/'queue_bursts_v40.json').write_text(json.dumps(result,indent=2)+'\n',encoding='utf-8')
    with (out/'phase_bins_v40.csv').open('w',newline='',encoding='utf-8') as f:
        w=csv.DictWriter(f,fieldnames=list(result['phase_bin_summary'][0]));w.writeheader();w.writerows(result['phase_bin_summary'])
    with (out/'dense_0x97_bins_v40.csv').open('w',newline='',encoding='utf-8') as f:
        cols=['phase_ms','bin_start_ms','bin_end_exclusive_ms','packet_count','first_time_ms','last_time_ms','first_arrival_index','last_arrival_index']
        w=csv.DictWriter(f,fieldnames=cols);w.writeheader();w.writerows(result['dense_phase_bins'])
    rr=result['rolling_window_maximum']; ph=result['phase_bin_summary']
    lines=['# v0.40: 0x97 arrival bursts, not client queue acceptance','',
           f"Recording: `{result['rpv_filename']}`; {result['parsed_packets']:,} total packets; {result['raw_0x97_packet_arrivals']:,} raw 0x97 packets.", '',
           f"- Largest number of 0x97 packets within any interval shorter than {PERIOD} ms: **{rr['max_packets']}** (from {rr['first_time_ms']} to {rr['last_time_ms']} ms).",
           f"- Among {PERIOD} modeled fixed-bin epochs, maximum per-bin arrivals: **{result['maximum_fixed_bin_count_across_phases']}**.",
           f"- Bins containing five or more 0x97 arrivals across all modeled epochs: **{result['five_or_more_packet_bins_in_any_phase']}**.",
           f"- For a given phase, bins with 4+ arrivals range from **{min(x['bins_with_four_or_more'] for x in ph)} to {max(x['bins_with_four_or_more'] for x in ph)}**.",
           '', '**No client-side queue-acceptance or animation-interruption count is inferred from these packet bursts.**', '',
           '## Interpretation limits',''] + ['- '+x for x in result['limits']]
    (out/'queue_bursts_v40.md').write_text('\n'.join(lines)+'\n',encoding='utf-8')


def main(argv=None):
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('rpv',type=Path);ap.add_argument('--out',type=Path,default=Path('analysis/queue_bursts_v40'))
    args=ap.parse_args(argv)
    info=inspect(args.rpv);result=analyze(info,parse_events(info));write_outputs(result,args.out)
    print(json.dumps({k:v for k,v in result.items() if k not in ('phase_bin_summary','dense_phase_bins')},indent=2))
    return 0

if __name__=='__main__':raise SystemExit(main())
