# controls: same candle pattern away from any zone; and random entries
import sys; sys.path.insert(0,'/home/claude/PURE_SR_SYSTEM')
import numpy as np; from dataclasses import replace
from research.data import *; from research.setups import COLS; from research.lab import C,NAMES,TFS
from pure_sr.entry_engine import *; from pure_sr.configuration import StrategyParams
def one(sym):
    bars,spec,end=load(sym); out=[]
    for combo in ('D1/H4','D1/H1','H4/M15','H1/M5','H1/M1'):
        P,E=combo.split('/'); first,last=window(bars,E,end)
        cut={tf:b.cut(max(int(np.searchsorted(b.t,first))-(720 if tf==E else 100000),0),len(b)) for tf,b in bars.items()}
        ctx=SetupContext(sym,cut[P],cut[E],cut,replace(StrategyParams(),min_rr=-1e18),spec.point); b=ctx.entry
        # a zone from ANY parent timeframe counts as "at a zone"
        ctxs=[ctx]+[SetupContext(sym,cut[p],cut[E],cut,ctx.p,spec.point) for p in ('MN1','W1','D1','H4','H1','M15') if TF_SECONDS_[p]>TF_SECONDS_[E] and p!=P]
        rng=np.random.default_rng(hash(sym+combo)%2**32)
        def row(tag,j,buy,i):
            r=np.full(len(COLS),np.nan); r[C['sym']]=SYMBOLS.index(sym); r[C['combo']]=NAMES.index(combo); r[C['eng']]=tag; r[C['j']]=j; r[C['buy']]=buy; r[C['i']]=i; r[C['t']]=b.t[j]; r[C['when']]=b.close_t[j]; r[C['status']]=0
            r[C['ref']]=b.c[j]; r[C['atr']]=ctx.atr[j]; r[C['rej']]=b.l[i] if buy else b.h[i]; r[C['conf']]=b.l[i:j+1].min() if buy else b.h[i:j+1].max(); return r
        for j,side in ctx.candidates('A'):
            if not first<=b.close_t[j]<last or j+1>=len(b): continue
            buy=side==BUY; rej=ctx.rejection(side,'A')
            i=next((x for x in (j-1,j-2,j-3) if rej[x] and not (b.c[x+1:j+1].min()<b.l[x] if buy else b.c[x+1:j+1].max()>b.h[x])),None)
            if i is None: continue
            if not any(c._touched(i,side) for c in ctxs): out.append(row(10,j,buy,i))
        # random entry: random candle and side, stop at the extreme of a random number of last candles like a real setup
        js=rng.integers(800,len(b)-2,1500)
        for j in js:
            if first<=b.close_t[j]<last and ctx.atr[j]>0:
                buy=bool(rng.integers(2)); 
                r=row(11,j,buy,j-1); d=2.1*ctx.atr[j]; r[C['rej']]=r[C['conf']]=b.c[j]-d if buy else b.c[j]+d; out.append(r)
    return np.array(out)
from pure_sr.configuration import TF_SECONDS as TF_SECONDS_
if __name__=='__main__':
    from multiprocessing import Pool
    with Pool(2) as p: np.save('/tmp/ctrl.npy',np.vstack(p.map(one,SYMBOLS)))
