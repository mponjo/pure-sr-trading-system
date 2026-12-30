# External history (2012-2022, other data source): setups from the unmodified engine
import sys; sys.path[:0]=['/home/claude/PURE_SR_SYSTEM','/tmp']
import numpy as np, pandas as pd, research.setups as S
from pure_sr.market_data import Bars,resample; from research.data import load as rl
H='/tmp/hist/historical-data/'; SY=['XAUUSD','EURUSD','GBPUSD','USDJPY','AUDUSD','USDCAD','USDCHF','EURJPY','GBPJPY']
def loader(s):
    _,spec,_=rl(s); scale={'XAUUSD':.01}.get(s,1e-3 if s.endswith('JPY') else 1e-5)
    df=pd.read_csv(f'{H}{s}/{s}m15.csv'); t=pd.to_datetime(df.Date).to_numpy().astype('datetime64[s]').astype(np.int64); o=np.argsort(t,kind='stable'); t=t[o]; keep=np.r_[True,np.diff(t)>0]
    g=lambda k:np.round(df[k].to_numpy(float)[o][keep])*scale
    z=np.zeros(keep.sum()); b=Bars('M15',t[keep],g('open'),g('high'),g('low'),g('close'),df.tick_volume.to_numpy(float)[o][keep],z,z.copy())
    return {'M15':b,**{x:resample(b,x) for x in('H1','H4','D1','W1','MN1')}},spec,int(b.close_t[-1])
SPREAD={}
def spreads():
    for s in SY:
        b,sp,_=rl(s); SPREAD[s]=float(np.median(b['M15'].spread))
    return SPREAD
S.window=lambda bars,e,end:(int(bars[e].t[800]),int(bars[e].close_t[-1]))
def one(s):
    d=loader(s); return np.vstack([S.extract(s,c,engines='A',data=d)[2] for c in ("/".join(c) for c in S.COMBOS) if c.split('/')[1] in('M15','H1','H4','D1')])
if __name__=='__main__':
    import subprocess
    for s in SY: 
        import os
        if not os.path.exists(f'{H}{s}/{s}m15.csv'): subprocess.run(['git','-C',H,'checkout','HEAD','--',s])
    p0=loader('XAUUSD')[0]['M15']; print('gold last',p0.c[-1], spreads())
    from multiprocessing import Pool
    with Pool(2) as p: r=np.vstack(p.map(one,SY))
    np.save('/tmp/ext.npy',r); print(len(r))
