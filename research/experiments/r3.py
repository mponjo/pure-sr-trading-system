import sys; sys.path.insert(0,'/home/claude/PURE_SR_SYSTEM')
import numpy as np; from research.lab import *
R=np.load('/tmp/setups.npy'); L=Lab(R); W=R[:,C['when']]; eng=R[:,C['eng']]; st=R[:,C['status']]; f=lambda k:R[:,C[k]]; vis=L.split<2
A0=np.flatnonzero((eng==0)&(st==0)&vis); A=L.dedupe(A0)
n=L.run(A); g=L.run(A,costs=False)[:,0]; q=~np.isnan(n[:,0]); rows=[]
def dim(name,lab,idx=A,N=n[:,0],G=g):
    lab=np.asarray(lab)
    for v in dict.fromkeys(lab.tolist()) if lab.dtype.kind in'OU' else np.unique(lab):
        m=(lab==v)
        if np.sum(m&~np.isnan(N))<30: continue
        a=clustered(N[m],W[idx][m]); b=clustered(G[m],W[idx][m]); sp=L.split[idx]
        d=np.nanmean(N[m&(sp==0)]) if (m&(sp==0)).any() else np.nan; va=np.nanmean(N[m&(sp==1)]) if (m&(sp==1)).any() else np.nan
        rows.append((name,str(v),a,b,d,va)); print(f"{name:<14}{str(v):<16} n={a['n']:>5} net {a['mean']:+.3f} [{a['lo']:+.2f},{a['hi']:+.2f}] p={a['p']:.4f} gross {b['mean']:+.3f} [{b['lo']:+.2f},{b['hi']:+.2f}] dev {d:+.2f} val {va:+.2f}")
dim('instrument',[SYMBOLS[s] for s in L.sym[A]])
n2=L.run(A0); g2=L.run(A0,costs=False)[:,0]
dim('parent',PARENT[L.combo[A0]],A0,n2[:,0],g2); dim('pair',np.array(NAMES)[L.combo[A0]],A0,n2[:,0],g2)
dim('entry TF',np.array(TFS)[L.etf[A]]); dim('side',np.where(f('buy')[A]>0,'BUY','SELL'))
h=(W[A]//3600%24); dim('session',np.select([h<7,h<13,h<21],['Asia','London','New York'],'Late'))
def cut(name,x,edges):
    lab=np.full(len(x),'',object)
    for a,b in zip(edges,edges[1:]): lab[(x>=a)&(x<b)]=f'{a:g}-{b:g}'
    m=lab!=''; 
    idx=A[m]; dim(name,lab[m].astype(str),idx,n[m,0],g[m])
cut('rvol',f('rvol')[A],[1.5,2,2.5,3.5,1e9]); cut('wick/body',f('wick_body')[A],[1,1.5,2.5,5,1e9]); cut('wick/range',f('wick_rng')[A],[0,.4,.5,.6,1.01])
cut('engulf body',f('eng_body_atr')[A],[0,.3,.6,1,99]); dim('opp colour',f('opp')[A]); dim('beyond range',f('rng_eng')[A])
cut('touches',f('touches')[A],[1,2,3,99]); dim('major',f('major')[A]); cut('swing size',f('prom')[A],[1,2,3,5,99]); cut('zone age bars',f('zage')[A],[0,20,75,150,999])
dim('sweep',~np.isnan(f('sweep')[A])); cut('volatility pct',f('vol_pct')[A],[0,.25,.5,.75,1.01]); 
cut('spread/risk',n[:,3]/n[:,2],[0,.03,.06,.1,.2,.4,99])
ps=np.array([r[2]['p'] for r in rows]); o=np.argsort(ps); m=len(ps); k=0
for i,j in enumerate(o,1):
    if ps[j]<=.10*i/m:k=i
print('cells',m,'positive after 10% FDR:',[(rows[j][0],rows[j][1]) for j in o[:k]])
import pickle; pickle.dump(rows,open('/tmp/break.pkl','wb'))
