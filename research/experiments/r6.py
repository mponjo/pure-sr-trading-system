# is the backtest consistent with live execution rules? live refuses spread > X of risk
import sys; sys.path[:0]=['/home/claude/PURE_SR_SYSTEM','/tmp']
import numpy as np; from research.lab import *; import ext
R=np.load('/tmp/setups.npy'); L=Lab(R); W=R[:,C['when']]; E=np.load('/tmp/ext.npy'); LE=Lab(E,loader=ext.loader,spread=ext.spreads()); we=E[:,C['when']]
a=L.dedupe(np.flatnonzero((R[:,C['eng']]==0)&(R[:,C['status']]==0))); b=LE.dedupe(np.flatnonzero(E[:,C['status']]==0)); x=L.run(a); y=LE.run(b)
for sl in('base','structure'):
  x=L.run(a,sl=sl); y=LE.run(b,sl=sl)
  for c in(9,.2,.1,.06,.04,.03):
    o=[]
    for q,Lb,i,w,m in((x,L,a,W,L.split[a]<2),(x,L,a,W,L.split[a]==2),(y,LE,b,we,np.ones(len(b),bool))):
        v=np.where((q[:,3]/q[:,2]<=c)&m,q[:,0],np.nan); s=clustered(v,w[i]); o.append(f"{s['n']:>6} {s['mean']:+.3f} [{s['lo']:+.2f},{s['hi']:+.2f}]")
    print(sl,'spread<=',c,'| visible',o[0],'| sealed',o[1],'| external',o[2])
