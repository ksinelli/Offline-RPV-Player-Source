"""Measure local camera translation from the original OBS reference. Requires OpenCV and NumPy; no video is distributed."""
import argparse
import cv2,numpy as np
p=argparse.ArgumentParser(description=__doc__);p.add_argument('video');p.add_argument('output');a=p.parse_args()
cv2.setNumThreads(2)
c=cv2.VideoCapture(a.video);c.set(cv2.CAP_PROP_POS_MSEC,7500);prev=None;cum=np.zeros(2);res=[]
while True:
 t=c.get(cv2.CAP_PROP_POS_MSEC);ok,f=c.read();
 if not ok or t>15000:break
 g=cv2.cvtColor(f[35:720,315:1230],cv2.COLOR_BGR2GRAY)
 if prev is None:prev=g;continue
 pts=cv2.goodFeaturesToTrack(prev,800,.015,8,blockSize=7)
 nxt,st,err=cv2.calcOpticalFlowPyrLK(prev,g,pts,None,winSize=(31,31),maxLevel=3,criteria=(3,20,.02));delta=(nxt-pts).reshape(-1,2);good=(st.ravel()==1)&(err.ravel()<18);delta=delta[good]
 med=np.median(delta,axis=0); good2=np.linalg.norm(delta-med,axis=1)<1.5;v=np.median(delta[good2],axis=0);cum+=v;res.append((t,*v,*cum,good2.sum(),len(delta)));prev=g
np.savetxt(a.output,res,delimiter=',',fmt='%.3f'); print('done',len(res))
