import sys,itertools,json; sys.path[:0]=['/home/claude/PURE_SR_SYSTEM','/tmp']
import numpy as np; from research.lab import *; import ext
R=np.load('/tmp/setups.npy'); L=Lab(R); W=R[:,C['when']]; eng=R[:,C['eng']]; st=R[:,C['status']]
G=[dict(entry=e,sl=s,buf=b,tp=t,rr=r) for e in('open','big') for s,b in(('base',.1),('structure',.1),('structure',1.0)) for t,r in(('zone',0),('fix',2),('fix',3),('fix',4),('trail',2))]
name=lambda g:f"{'next open' if g['entry']=='open' else 'engulf body>=1 ATR'}, SL {g['sl']} +{g['buf']} ATR, TP {g['tp']}{g['rr'] or ''}"
def res(Lb,i,g):
    x=Lb.run(i,sl=g['sl'],buf=g['buf'],tp=g['tp'],rr=g['rr'] or 2,min_rr=1.5 if g['tp']=='zone' else 0)[:,0]
    if g['tp']=='zone': x=np.where(np.isnan(Lb.r[i,C['target']]),np.nan,x)
    return x if g['entry']=='open' else np.where(Lb.r[i,C['eng_body_atr']]>=1,x,np.nan)
B={'M1':[0],'M5':[1],'M15':[2],'H1 and above':[3,4,5]}
out={}; best=[]
allA=L.dedupe(np.flatnonzero((eng==0)&(st<2)))
for nm,tf in B.items():
    i=allA[np.isin(L.etf[allA],tf)&(L.split[allA]<2)]; w=W[i]; X=np.array([res(L,i,g) for g in G])
    ed=np.quantile(w,np.linspace(0,1,7)); ed[-1]+=1; oos=np.full(len(i),np.nan); picks=[]
    for k in range(1,6):
        tr=w<ed[k]; te=(w>=ed[k])&(w<ed[k+1]); sc=[]
        for x in X:
            s=clustered(x[tr],w[tr],400); sc.append(s['mean']/s['se'] if s['n']>=50 else -99)
        p=int(np.argmax(sc)); picks.append(p); oos[te]=X[p][te]
    s=clustered(oos,w); b=clustered(X[0][w>=ed[1]],w[w>=ed[1]]); print(f"WALK-FORWARD {nm}: OOS n={s['n']} {s['mean']:+.3f} [{s['lo']:+.3f},{s['hi']:+.3f}] | baseline same period {b['mean']:+.3f} n={b['n']} | picks:",*[name(G[p]) for p in picks],sep='\n    ')
    fold=[(float(np.nanmean(oos[(w>=ed[k])&(w<ed[k+1])])),int(np.sum(~np.isnan(oos[(w>=ed[k])&(w<ed[k+1])])))) for k in range(1,6)]; print('    folds',fold)
    full=[clustered(x,w,1000) for x in X]
    for g,s2 in zip(G,full): best.append((s2['mean']/s2['se'] if s2['n']>=100 else -99,nm,g,s2))
    out[nm]=dict(oos=s,base=b,folds=fold,picks=[name(G[p]) for p in picks],grid=[(name(g),s2) for g,s2 in zip(G,full)])
best.sort(key=lambda x:-x[0]); print('\nTOP on visible data (of 120)')
for t,nm,g,s in best[:8]: print(f"t={t:.2f} {nm}: {name(g)} n={s['n']} {s['mean']:+.3f} [{s['lo']:+.3f},{s['hi']:+.3f}]")
print('variants with positive mean',sum(b[3]['mean']>0 for b in best),'of',len(best),'; lower CI>0',sum(b[3]['lo']>0 for b in best))
E=np.load('/tmp/ext.npy'); sp=ext.spreads(); LE=Lab(E,loader=ext.loader,spread=sp); we=E[:,C['when']]
def show(n,x,w): s=clustered(x,w); print(f"{n:<60} n={s['n']:>5} {s['mean']:+.3f} [{s['lo']:+.3f},{s['hi']:+.3f}] p={s['p']:.4f}"); out[n]=s
print('\n=== LOCKED: opening the newest 20% once, and the independent 2012-2022 data')
t,nm,g,s=best[0]; tf=B[nm]
h=allA[np.isin(L.etf[allA],tf)&(L.split[allA]==2)]; show('1 best variant, sealed 20%',res(L,h,g),W[h])
allE=LE.dedupe(np.flatnonzero(E[:,C['status']]<2))
# keep only external time that this terminal's tests never touched
early=np.where(LE.etf==2,we<1.6e9*1.04,we<1514764800)
e=allE[np.isin(LE.etf[allE],tf)]; show('1 best variant, external (all 2012-2022)',res(LE,e,g),we[e]); e2=e[early[e]]; show('1 best variant, external non-overlapping',res(LE,e2,g),we[e2])
h=allA[(L.split[allA]==2)&(st[allA]==0)]; show('2 baseline A, sealed 20%',L.run(h)[:,0],W[h]); show('2 baseline A gross, sealed 20%',L.run(h,costs=False)[:,0],W[h]); show('2 baseline A 1R gross, sealed',L.run(h,costs=False,tp='fix',rr=1,min_rr=0)[:,0],W[h])
e=allE[E[allE,C['status']]==0]; show('2 baseline A, external',LE.run(e)[:,0],we[e]); show('2 baseline A gross, external',LE.run(e,costs=False)[:,0],we[e]); show('2 baseline A 1R gross, external',LE.run(e,costs=False,tp='fix',rr=1,min_rr=0)[:,0],we[e])
for a,b in((3,'H1+'),):
    q=e[LE.etf[e]>=3]; show('2 baseline A H1+, external',LE.run(q)[:,0],we[q]); q=h[L.etf[h]>=3]; show('2 baseline A H1+, sealed',L.run(q)[:,0],W[q])
w1=lambda Lb:PARENT[Lb.combo]=='W1'
i=np.flatnonzero((eng==0)&(st==0)&(L.split==2)&w1(L)); show('3 weekly zones, sealed 20%',L.run(i)[:,0],W[i]); i=np.flatnonzero((E[:,C['status']]==0)&w1(LE)); show('3 weekly zones, external',LE.run(i)[:,0],we[i]); j=i[early[i]]; show('3 weekly zones, external non-overlapping',LE.run(j)[:,0],we[j])
print('ext range',np.datetime64(int(we.min()),'s'),np.datetime64(int(we.max()),'s'))
out['best']=(nm,name(g),s); json.dump(out,open('/tmp/r4.json','w'),default=float)
