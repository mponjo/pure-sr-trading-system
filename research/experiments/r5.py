import sys,json,pickle; sys.path[:0]=['/home/claude/PURE_SR_SYSTEM','/tmp']
import numpy as np; from research.lab import *; import ext
R=np.load('/tmp/setups.npy'); L=Lab(R); W=R[:,C['when']]; E=np.load('/tmp/ext.npy'); LE=Lab(E,loader=ext.loader,spread=ext.spreads()); we=E[:,C['when']]
a=L.dedupe(np.flatnonzero((R[:,C['eng']]==0)&(R[:,C['status']]==0))); a=a[L.etf[a]>=3]; b=LE.dedupe(np.flatnonzero(E[:,C['status']]==0)); b=b[LE.etf[b]>=3]
x=L.run(a); y=LE.run(b); out={}
def show(n,v,w): s=clustered(v,w,5000); out[n]=s; print(f"{n:<48} n={s['n']:>5} {s['mean']:+.3f} [{s['lo']:+.3f},{s['hi']:+.3f}] p={s['p']:.4f}")
yr=lambda w:w.astype('datetime64[s]').astype('datetime64[Y]').astype(int)+1970
print('year | Broker n mean | external n mean')
ys={}
for Y in range(2012,2027):
    m=yr(W[a])==Y; k=yr(we[b])==Y; f=lambda v:(int((~np.isnan(v)).sum()),float(np.nanmean(v)) if (~np.isnan(v)).any() else None)
    ys[Y]=(f(x[m,0]),f(y[k,0])); print(Y,ys[Y])
common=np.isin(np.array(SYMBOLS)[L.sym[a]],ext.SY)
p1=(we[b]<1622505600); p=np.r_[x[:,0],y[p1,0]]; w=np.r_[W[a],we[b][p1]]; show('H1+ pooled, no gaps 2012-2026',p,w)
ov=(W[a]<1646438400)&common; show('H1+ same instruments 2018-22, Broker',x[ov,0],W[a][ov]); o2=(we[b]>=W[a].min()); show('H1+ same instruments 2018-22, external',y[o2,0],we[b][o2])
v=p[~np.isnan(p)]; t=np.sort(v); print('median',np.median(v),'top10 sum',t[-10:].sum(),'total',v.sum(),'without top 1%',t[:-len(t)//100].mean(), 'max',t[-1])
g=L.run(a,costs=False,tp='fix',rr=1,min_rr=0)[:,0]; show('H1+ gross 1R Broker',g,W[a]); g=LE.run(b,costs=False,tp='fix',rr=1,min_rr=0)[:,0]; show('H1+ gross 1R external',g,we[b]); 
for r_ in(2,4): g=np.r_[L.run(a,costs=False,tp='fix',rr=r_,min_rr=0)[:,0],LE.run(b[p1],costs=False,tp='fix',rr=r_,min_rr=0)[:,0]]; show(f'H1+ gross {r_}R pooled',g,w)
nt=np.r_[np.isin(L.sym[a],[1,11]),np.zeros(p1.sum(),bool)]; show('pooled crypto only',p[nt],w[nt]); show('pooled without crypto',p[~nt],w[~nt])
bu=np.r_[R[a,C['buy']],E[b[p1],C['buy']]]>0; show('pooled BUY',p[bu],w[bu]); show('pooled SELL',p[~bu],w[~bu])
sd=np.nanstd(p); print('sd',sd,'trades for 80% power at +0.10R',int((2.8*sd/.10)**2),'at +0.05',int((2.8*sd/.05)**2))
out['years']=ys
print('\n=== decomposition, original trades'); rows=pickle.load(open('/tmp/base.pkl','rb')); dec={}
for e in 'ABCD':
    T=sorted((q for q in rows if q[2]==e),key=lambda q:q[7]); r=np.array([q[4] for q in T]); w_=r[r>0]; l=r[r<=0]; cum=np.cumsum(r); dd=(np.maximum.accumulate(np.r_[0,cum])[1:]-cum).max(); be=-l.mean()/(w_.mean()-l.mean())
    cost=np.mean([q[10]+q[11] for q in T]); d=dict(n=len(r),aw=w_.mean(),al=l.mean(),mw=np.median(w_),ml=np.median(l),maxw=w_.max(),maxl=l.min(),win=len(w_)/len(r)*100,loss=len(l)/len(r)*100,exp=r.mean(),pf=w_.sum()/-l.sum(),dd=dd,net=r.sum(),be=be*100,cost=cost); dec[e]=d; print(e,{k:round(float(z),3) for k,z in d.items()})
json.dump(dict(out=out,dec=dec),open('/tmp/r5.json','w'),default=float)
