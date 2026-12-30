import sys,time; sys.path.insert(0,'/home/claude/PURE_SR_SYSTEM')
import numpy as np; from research.lab import *
R=np.load('/tmp/setups.npy'); t=time.time(); L=Lab(R); print('lab',time.time()-t, np.bincount(L.split))
W=R[:,C['when']]; eng=R[:,C['eng']]; st=R[:,C['status']]; sw=~np.isnan(R[:,C['sweep']])
vis=L.split<2
def show(n,x,i): 
    s=clustered(x,W[i]); v=x[~np.isnan(x)]; print(f"{n:<34} n={s['n']:>6} {s['mean']:+.3f}R [{s['lo']:+.3f},{s['hi']:+.3f}] win {100*(v>0).mean() if len(v) else 0:.1f}%")
A=L.dedupe(np.flatnonzero((eng==0)&(st==0)&vis))
print('--- baseline A dedup, net vs gross')
for e,nm in((0,'A'),(1,'B'),(2,'C')):
    i=L.dedupe(np.flatnonzero((eng==e)&(st==0)&vis)); 
    net=L.run(i); show(nm+' net',net[:,0],i); g=L.run(i,costs=False); show(nm+' gross all',g[:,0],i); g2=np.where(np.isnan(net[:,0]),np.nan,g[:,0]); show(nm+' gross same trades',g2,i)
i=A[sw[A]]; show('D net',L.run(i)[:,0],i); show('D gross',L.run(i,costs=False)[:,0],i)
print('--- A by entry TF: net / gross / cost'); n=L.run(A); g=L.run(A,costs=False)
for e in range(6):
    m=L.etf[A]==e; show(TFS[e]+' net',n[m,0],A[m]); show(TFS[e]+' gross',g[m,0],A[m]); print('   median spread/risk',np.nanmedian(n[m,3]/n[m,2]).round(3),'risk/ATR',np.nanmedian(n[m,2]/R[A[m],C['atr']]).round(2))
print('--- exits, same signals RR>=1.5')
for tp,rr in(('zone',0),('fix',1),('fix',2),('fix',3),('fix',4),('trail',2)): show(f'{tp}{rr} net',L.run(A,tp=tp,rr=rr)[:,0],A); show(f'{tp}{rr} gross',L.run(A,tp=tp,rr=rr,costs=False)[:,0],A)
