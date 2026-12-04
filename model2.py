import json,numpy as np
import fit as F0
from fit import T,ix,n,W,PTS_PER_WIN,qbv,prior_exqb
games=json.load(open('games.json'))
FAC=json.load(open('factors_by_game.json'))
F0.Q['Mitchell Trubisky']=-2.0
CAP=24
def capped(g):
    hs,as_=g['hs'],g['as_'];m=hs-as_
    if abs(m)>CAP:
        sh=(abs(m)-CAP)/2
        if m>0: hs-=sh;as_+=sh
        else: hs+=sh;as_-=sh
    return hs,as_
FLAT={t:1.5 for t in T}; FLAT['DEN']=2.0
def sit(g,mode):
    if mode in('flat','base'): return 0.0
    s=FAC[g['id']]['home_pts']
    if mode=='cap': s=max(-1.5,min(1.5,s))
    return s
def fit(train,mode,lam=6.0):
    # params: mu, o[n], d[n], base  ; home score gets +edge/2, away -edge/2
    A=[];y=[]
    for g in train:
        hs,as_=capped(g); h,a=ix[g['home']],ix[g['away']]
        fixed = (0 if g['neutral'] else FLAT[g['home']]) if mode=='flat' else sit(g,mode)
        bcol = 0 if (mode=='flat' or g['neutral']) else 0.5
        for tm,opp,sc,sgn,qa in ((h,a,hs,1,qbv(g['id'],g['home'])),(a,h,as_,-1,qbv(g['id'],g['away']))):
            r=np.zeros(2+2*n); r[0]=1; r[1+tm]=1; r[1+n+opp]=-1; r[-1]=sgn*bcol
            A.append(r); y.append(sc-qa-sgn*fixed/2)
    A=np.array(A);y=np.array(y)
    P=[];pv=[]
    for i,t in enumerate(T):
        for j in (1+i,1+n+i):
            r=np.zeros(2+2*n); r[j]=np.sqrt(lam); P.append(r); pv.append(np.sqrt(lam)*prior_exqb[t]/2)
    for sl in (slice(1,1+n),slice(1+n,1+2*n)):
        r=np.zeros(2+2*n); r[sl]=1e3; P.append(r); pv.append(0)
    if mode=='flat':
        r=np.zeros(2+2*n); r[-1]=1e3; P.append(r); pv.append(0)
    sol=np.linalg.lstsq(np.vstack([A,P]),np.concatenate([y,pv]),rcond=None)[0]
    return dict(mu=sol[0],o=sol[1:1+n],d=sol[1+n:1+2*n],base=sol[-1])
def predict(m,g,mode):
    h,a=ix[g['home']],ix[g['away']]
    edge = ((0 if g['neutral'] else FLAT[g['home']]) if mode=='flat' else (0 if g['neutral'] else m['base'])+sit(g,mode))
    return (m['o'][h]+m['d'][h]+qbv(g['id'],g['home']))-(m['o'][a]+m['d'][a]+qbv(g['id'],g['away']))+edge
