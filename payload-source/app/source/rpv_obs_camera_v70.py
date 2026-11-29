import cv2,numpy as np
import argparse
p=argparse.ArgumentParser();p.add_argument('video');p.add_argument('output');args=p.parse_args()
cv2.setNumThreads(2);c=cv2.VideoCapture(args.video);c.set(cv2.CAP_PROP_POS_MSEC,403000);prev=None;cum=np.zeros(2);res=[]
while True:
 t=c.get(cv2.CAP_PROP_POS_MSEC);ok,f=c.read()
 if not ok or t>415500:break
 g=cv2.cvtColor(f[35:570,245:1050],cv2.COLOR_BGR2GRAY)
 if prev is None:prev=g;continue
 pts=cv2.goodFeaturesToTrack(prev,700,.014,8,blockSize=7);nxt,st,err=cv2.calcOpticalFlowPyrLK(prev,g,pts,None,winSize=(41,41),maxLevel=3,criteria=(3,20,.02));delta=(nxt-pts).reshape(-1,2);good=(st.ravel()==1)&(err.ravel()<20);delta=delta[good];med=np.median(delta,axis=0);good2=np.linalg.norm(delta-med,axis=1)<1.8;v=np.median(delta[good2],axis=0);cum+=v;res.append((t,*v,*cum,good2.sum(),len(delta)));prev=g
np.savetxt(args.output,res,delimiter=',',fmt='%.3f');print('done',len(res))
