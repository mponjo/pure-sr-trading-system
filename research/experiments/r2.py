import sys; sys.path.insert(0,'/home/claude/PURE_SR_SYSTEM')
import numpy as np; from research.lab import *
R=np.load('/tmp/setups.npy'); L=Lab(R); W=R[:,C['when']]; eng=R[:,C['eng']]; st=R[:,C['status']]; f=lambda k:R[:,C[k]]; vis=L.split<2
def show(n,x,w): 
    s=clustered(x,w); v=x[~np.isnan(x)]; print(f"{n:<44} n={s['n']:>6} {s['mean']:+.3f}R [{s['lo']:+.3f},{s['hi']:+.3f}] win {100*(v>0).mean() if len(v) else 0:.1f}%")
K=np.load('/tmp/ctrl.npy'); LK=Lab(K); wk=K[:,C['when']]
print('=== Fixed 2R gross & net, min_rr off (win 33.3% = no information)')
def pair(n,Lb,i,w,**k):
    show(n+' gross',Lb.run(i,costs=False,min_rr=0,**k)[:,0],w[i]); show(n+' net',Lb.run(i,min_rr=0,**k)[:,0],w[i])
main=np.isin(L.combo,[NAMES.index(x) for x in('D1/H4','D1/H1','H4/M15','H1/M5','H1/M1')])
def P(tp,rr):
    print('-- tp',tp,rr)
    for nm,q in (('A signals',(eng==0)&(st<2)),('A, blocked by HTF conflict rule',(eng==0)&(st==2)),('B no volume',(eng==1)&(st<2)),('B low volume only (<1.5)',(eng==1)&(st<2)&(f('rvol')<1.5)),('C no engulfing',(eng==2)&(st<2)),('A with sweep (D)',(eng==0)&(st<2)&~np.isnan(f('sweep'))),('A without sweep',(eng==0)&(st<2)&np.isnan(f('sweep')))):
        i=L.dedupe(np.flatnonzero(q&vis)); pair(nm,L,i,W,tp=tp,rr=rr)
    v=LK.split<2
    pair('CONTROL same candles, NOT at a zone',LK,np.flatnonzero((K[:,C['eng']]==10)&v),wk,tp=tp,rr=rr); pair('CONTROL random entries',LK,np.flatnonzero((K[:,C['eng']]==11)&v),wk,tp=tp,rr=rr)
P('fix',2); P('fix',1)
A=L.dedupe(np.flatnonzero((eng==0)&(st==0)&vis))
print('=== ENTRY (zone TP, RR>=1.5)')
for nm,kw,sub in (('close of engulfing',dict(entry='close'),None),('next open (baseline)',{},None),('retrace 50% within 6',dict(entry='retrace'),None),('retrace 38% within 6',dict(entry='retrace',retrace=.38),None),('selective: beyond prev range',{},'rng_eng'),('selective: opposite colour',{},'opp'),('selective: body>=1 ATR',{},'big')):
    i=A if sub is None else A[(f('eng_body_atr')[A]>=1) if sub=='big' else f(sub)[A]>0]
    show(nm+' net',L.run(i,**kw)[:,0],W[i]); show(nm+' gross',L.run(i,costs=False,**kw)[:,0],W[i]); show(nm+' 2R net',L.run(i,tp='fix',**kw)[:,0],W[i])
# selection effect of missed retracements
b=L.run(A)[:,0]; r=L.run(A,entry='retrace')[:,0]; miss=np.isnan(r)&~np.isnan(b); print('baseline result of trades the retrace missed',np.nanmean(b[miss]).round(3),miss.sum(),' of those it caught',np.nanmean(b[~miss]).round(3))
# engulf late? entry at rejection close (same setups)
print('=== STOP (zone TP rr>=1.5 / fixed2)')
for sl in('rejection','base','sweep','structure'):
    for buf in (0,.1,.5,1.0):
        x=L.run(A,sl=sl,buf=buf); show(f'{sl} buf {buf} zone net',x[:,0],W[A]); g=L.run(A,sl=sl,buf=buf,costs=False,tp='fix',min_rr=0); y=L.run(A,sl=sl,buf=buf,tp='fix',min_rr=0); show(f'{sl} buf {buf} 2R net',y[:,0],W[A]); 
        if buf in(.1,1.0): show(f'{sl} buf {buf} 2R gross',g[:,0],W[A])
z=f('zbot')[A]; inside=np.where(f('buy')[A]>0, np.fmin(f('conf'),f('sweep'))[A]-.1*f('atr')[A]>f('zbot')[A], np.fmax(f('conf'),f('sweep'))[A]+.1*f('atr')[A]<f('ztop')[A]); print('share of stops INSIDE the zone',inside.mean()); x=L.run(A)[:,0]; show('stop inside zone',x[inside],W[A][inside]); show('stop beyond zone',x[~inside],W[A][~inside])
print('=== TP full'); 
for tp,rr in(('zone',0),('fix',1),('fix',2),('fix',3),('fix',4),('trail',2)):
    for mr in(1.5,0): show(f'{tp}{rr} minRR{mr} net',L.run(A,tp=tp,rr=rr,min_rr=mr)[:,0],W[A]); 
x=L.run(A)
print('=== by planned RR'); 
for a,bb in((1.5,2),(2,3),(3,5),(5,10),(10,999)):
    m=(x[:,4]>=a)&(x[:,4]<bb); g=L.run(A,costs=False)[:,0]; show(f'planned {a}-{bb} net',x[m,0],W[A][m]); show('   gross',g[m],W[A][m])
