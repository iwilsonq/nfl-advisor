import json,numpy as np
from model2 import *
# closing lines
close={}
for g in games:
    s=json.load(open(f'summ/{g["id"]}.json')); pc=s.get('pickcenter') or []
    if pc:
        p=pc[0]; ln=None
        try: ln=float(p['pointSpread']['home']['close']['line'])
        except Exception:
            ln=p.get('spread')
        close[g['id']]=dict(line=ln,total=p.get('overUnder'),provider=p['provider']['name'])
print('games with closing line',sum(1 for v in close.values() if v['line'] is not None))
modes=['flat','base','fac','cap']
res={m:dict(err=[],ats=[0,0,0],n=0) for m in modes}; mkt_err=[]
start=3
for k in range(start,14):
    train=[g for g in games if g['week']<k]; test=[g for g in games if g['week']==k]
    for mode in modes:
        M=fit(train,mode)
        for g in test:
            p=predict(M,g,mode); act=g['hs']-g['as_']
            res[mode]['err'].append(abs(p-act))
            c=close.get(g['id'])
            if c and c['line'] is not None:
                mk=-c['line']  # market expected home margin
                if abs(p-mk)<1e-9: continue
                side=1 if p>mk else -1
                cover=(act-mk)*side
                res[mode]['ats'][0 if cover>0 else 1 if cover<0 else 2]+=1
    for g in test:
        c=close.get(g['id'])
        if c and c['line'] is not None: mkt_err.append(abs(-c['line']-(g['hs']-g['as_'])))
for m in modes:
    e=np.array(res[m]['err']); w,l,p=res[m]['ats']
    print(f"{m:5s} n={len(e)} MAE={e.mean():.3f} RMSE={np.sqrt((e**2).mean()):.3f}  ATS {w}-{l}-{p} ({w/(w+l):.3f})")
print('market closing MAE',np.mean(mkt_err),len(mkt_err))
# full-season fits
for mode in modes:
    M=fit(games,mode); print(mode,'base',round(M['base'],2))
# also leave-one-week-out
print('LOWO')
for mode in modes:
    errs=[];ats=[0,0,0]
    for k in range(1,14):
        train=[g for g in games if g['week']!=k]; test=[g for g in games if g['week']==k]
        M=fit(train,mode)
        for g in test:
            p=predict(M,g,mode);act=g['hs']-g['as_'];errs.append(abs(p-act))
            c=close.get(g['id'])
            if c and c['line'] is not None:
                mk=-c['line'];side=1 if p>mk else -1;cv=(act-mk)*side
                ats[0 if cv>0 else 1 if cv<0 else 2]+=1
    print(f"{mode:5s} n={len(errs)} MAE={np.mean(errs):.3f} ATS {ats[0]}-{ats[1]}-{ats[2]}")
json.dump(close,open('closing.json','w'))

print('--- paired diffs (rolling) and factor signal')
P={m:[] for m in modes}; S=[];R=[]
for k in range(start,14):
    train=[g for g in games if g['week']<k]; test=[g for g in games if g['week']==k]
    Ms={m:fit(train,m) for m in modes}
    for g in test:
        act=g['hs']-g['as_']
        for m in modes: P[m].append(abs(predict(Ms[m],g,m)-act))
        if not g['neutral'] or True:
            S.append(FAC[g['id']]['home_pts']); R.append(act-predict(Ms['base'],g,'base'))
for a,b in (('fac','base'),('cap','base'),('flat','base'),('fac','flat')):
    d=np.array(P[a])-np.array(P[b]); print(a,'-',b,'MAE diff',round(d.mean(),3),'se',round(d.std(ddof=1)/np.sqrt(len(d)),3))
S=np.array(S);R=np.array(R); X=np.vstack([S,np.ones_like(S)]).T
beta,res_,_,_=np.linalg.lstsq(X,R,rcond=None); sig=np.sqrt(((R-X@beta)**2).sum()/(len(R)-2)); se=sig*np.sqrt(np.linalg.inv(X.T@X)[0,0])
print('residual ~ factor_sum slope',round(beta[0],2),'se',round(se,2),'(1.0 = book values exactly right, 0 = no signal)')
# in-sample whole season
Rf=[];Sf=[]
M=fit(games,'base')
for g in games: Sf.append(FAC[g['id']]['home_pts']); Rf.append(g['hs']-g['as_']-predict(M,g,'base'))
X=np.vstack([Sf,np.ones(len(Sf))]).T; b=np.linalg.lstsq(X,Rf,rcond=None)[0]; sig=np.sqrt(((np.array(Rf)-X@b)**2).sum()/(len(Rf)-2)); se=sig*np.sqrt(np.linalg.inv(X.T@X)[0,0])
print('in-sample slope',round(b[0],2),'se',round(se,2))
