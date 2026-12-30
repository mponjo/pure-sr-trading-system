# New pure S&R ideas. Developed ONLY on the independent 2012-2021 data; Broker 2021-2026 is the untouched test.
import sys,pickle; sys.path[:0]=['/home/claude/PURE_SR_SYSTEM','/tmp']
import numpy as np, ext
from research.data import load,SYMBOLS; from research.sim import *; from research.lab import clustered
from pure_sr.configuration import StrategyParams; from pure_sr.support_resistance import build_zones; from pure_sr.conflict_resolution import BREAKOUT
P=StrategyParams(); SIM={'W1':'M15','D1':'M15','H4':'M15','H1':'M15'}
def events(sym,bars,point,spread):
    out=[]
    for par,sim in SIM.items():
        b=bars[sim]; zs,_=build_zones(bars[par],P); sp=np.maximum(b.spread,spread)*point; ct=bars[par].close_t
        for idea in('touch','retest','break'):
            rows=[]
            for z in zs:
                sup=z.support
                if idea=='touch': t0=z.available; until=min(z.expires,z.dead_at or z.expires); buy=sup; lim=z.top if sup else z.bottom; far=z.bottom if sup else z.top
                else:
                    tr=z.parent_track; k=next((i for i,s in enumerate(tr.states) if s==BREAKOUT),None)
                    if k is None: continue
                    t0=tr.times[k]; buy=not sup; lim=z.edge; far=z.top if sup else z.bottom
                    j=np.searchsorted(ct,t0)+20; until=ct[j] if j<len(ct) else 2**62
                k0=np.searchsorted(b.t,t0); k1=np.searchsorted(b.t,until)
                if k0>=len(b) or k0<20 or b.t[k0]-t0>5*86400: continue
                rows.append((k0,buy,lim,max(k1-k0,1),far,z.swing.atr,t0,z.touch_count(t0)))
            if not rows: continue
            r=np.array(rows,float); n=len(r); buy=r[:,1]>0
            for buf in(.1,.5):
                sl=r[:,4]+np.where(buy,-1,1)*buf*r[:,5]
                for rr in(1,2,3):
                    for cost in(1,0):
                        res=np.full((n,5),np.nan)
                        # each limit order has its own lifetime
                        for w in ([None] if idea=='break' else np.unique(r[:,3])):
                            m=np.ones(n,bool) if w is None else r[:,3]==w
                            big=np.where(buy[m],1e18,-1e18)
                            res[m]=simulate(b.o,b.h,b.l,b.c,sp*cost,r[m,0].astype(np.int64),buy[m],np.full(m.sum(),OPEN if idea=='break' else LIMIT),r[m,2],0 if w is None else int(w),sl[m],np.full(m.sum(),np.nan),float(rr),FIXED,2*point*cost,np.zeros(0,np.int64),np.zeros(0),np.zeros(0,np.int64),np.zeros(0),np.zeros(m.sum()),0.0,big)
                        ok=~np.isnan(res[:,0]); 
                        if cost: ok&=res[:,3]/res[:,2]<=.06
                        for q in np.flatnonzero(ok): out.append((sym,par,idea,buf,rr,cost,r[q,6],res[q,0],b.t[int(res[q,1])],buy[q]))
    return out
def ex(s): b,sp,_=load(s); return events(s,b,sp.point,float(np.median(b['H1'].spread[b['H1'].spread>0])))
def ee(s): b,sp,_=ext.loader(s); return events(s,b,sp.point,ext.spreads()[s])
if __name__=='__main__':
    from multiprocessing import Pool
    with Pool(2) as p: E=[x for r in p.map(ee,ext.SY) for x in r]; X=[x for r in p.map(ex,SYMBOLS) for x in r]
    pickle.dump((E,X),open('/tmp/n/ideas.pkl','wb'))
    def tab(D,cost,lim=None):
        g={}
        for x in D:
            if x[5]==cost and (lim is None or x[6]<lim): g.setdefault(x[1:5],[]).append((x[7],x[6]))
        return {k:clustered(np.array([a for a,_ in v]),np.array([b for _,b in v]),1500) for k,v in g.items()}
    cut=1625961600; d,g=tab(E,1,cut),tab(E,0,cut); T,TG=tab([x for x in X if x[6]>=cut],1),tab([x for x in X if x[6]>=cut],0)
    order=sorted(d,key=lambda k:-(d[k]['mean']/d[k]['se'] if d[k]['n']>=100 else -99))
    f=lambda s:f"{s['n']:>6} {s['mean']:+.3f} [{s['lo']:+.2f},{s['hi']:+.2f}]"
    for k in order: print(k,'DEV net',f(d[k]),'gross',f"{g[k]['mean']:+.3f}",'| BROKER net',f(T[k]) if k in T else '-','gross',f"{TG[k]['mean']:+.3f}" if k in TG else '')
