import json,collections,math,numpy as np
import argparse
p=argparse.ArgumentParser();p.add_argument('original_clip');p.add_argument('trace');p.add_argument('output');args=p.parse_args()
r=json.load(open(args.original_clip));prev={};edges=collections.defaultdict(set);D=[(0,-1),(1,-1),(1,0),(1,1),(0,1),(-1,1),(-1,0),(-1,-1)];nodes=set()
for e in r['events']:
 for s in e['mobiles_remove']:prev.pop(s,None)
 if e['packet_id'] not in [32,119,120]:continue
 for m in e['mobiles_upsert']:
  s=m['serial'];q=tuple(m[k] for k in ('x','y','z'));a=prev.get(s);prev[s]=q
  if s!=523245 and 5900<=q[0]<=5920 and 450<=q[1]<=500:nodes.add(q)
  if s!=523245 and e['packet_id']==119 and a and (q[0]-a[0],q[1]-a[1]) in D and abs(q[2]-a[2])<=5 and all(5900<=v[0]<=5920 and 450<=v[1]<=500 for v in (q,a)):edges[a].add(q);edges[q].add(a)
steps=[(e['index'],e['time_ms'],e['forced_direction']&7) for e in r['events'] if 419656<e['time_ms']<=431280 and e['packet_id']==151]
start=(5912,456,0);mid=(5916,487,-22);nodes|={start,mid};byxy=collections.defaultdict(set)
for q in nodes:byxy[q[:2]].add(q)
# after teleport; missing flow frame likely ~11/22 px; calibrate mid effect not end.
trace=np.loadtxt(args.trace,delimiter=',');trace=trace[trace[:,0]>403133];cum=np.cumsum(np.nan_to_num(trace[:,1:3]),axis=0)
def at(t):return np.array([np.interp(t,trace[:,0],cum[:,k]) for k in range(2)])
def screen(q):x,y,z=[q[i]-start[i] for i in range(3)];return np.array([22*(y-x),-22*(x+y)+4*z])
for vm in [410700,410800,410900,411000]:
 for ve in [412900,413000,413100,413200,413300]:
  states={start:(0.,[])};off=screen(mid)-at(vm)
  for idx,t,d in steps:
   if t<=427845: v=403133+(t-419656)/(427972-419656)*(vm-403133);f=(t-419656)/(427972-419656)
   else:v=vm+(t-427972)/(431280-427972)*(ve-vm);f=1
   measured=at(v)+f*off;new={}
   for a,(cost,path) in sorted(states.items()):
    choices={a}|edges[a]
    for dx,dy in D:
     choices|={q for q in byxy[(a[0]+dx,a[1]+dy)] if abs(q[2]-a[2])<=5}
    for q in sorted(choices):
     if q==a:pen=1
     else:
      k=D.index((q[0]-a[0],q[1]-a[1]));pen=min((k-d)%8,(d-k)%8)
      if pen>2:continue
      if q not in edges[a]:pen+=3
     n=cost+np.sum((screen(q)-measured)**2)/484+pen
     if q not in new or n<new[q][0]:new[q]=(n,path+[(idx,t,d,a,q,q in edges[a] or q==a)])
   states=new
   if t==427845:states={q:v for q,v in states.items() if q==mid}
  final=sorted((v[0],q,v[1]) for q,v in states.items() if max(abs(q[0]-5905),abs(q[1]-493))<=2 and abs(q[2]-3)<=8)
  if vm==410800 and ve==413000:print("reachable",sorted((v[0],q) for q,v in states.items())[:15])
  if final:print(vm,ve,round(final[0][0],2),final[0][1],sum(not a[-1] for a in final[0][2]));
  if vm==410800 and ve==413000 and final:json.dump(final[0][2],open(args.output,'w'));print(final[0][2][-15:])
