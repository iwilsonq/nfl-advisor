import json,numpy as np,collections
games=json.load(open('games.json')); box=json.load(open('box_pass.json')); teams=json.load(open('teams.json'))
# QB estimates: points vs an average NFL starter (Caitlyn's estimates; this-season NY/A used as a light check)
Q={'Josh Allen':3.5,'Patrick Mahomes':3.5,'Joe Burrow':3.5,'Lamar Jackson':3.5,'Brock Purdy':3.0,'Drake Maye':3.0,'Trevor Lawrence':2.5,'Jared Goff':2.5,
'Dak Prescott':2.0,'Jalen Hurts':2.0,'Matthew Stafford':1.5,'Justin Herbert':1.0,'Jordan Love':1.5,'C.J. Stroud':1.5,'Caleb Williams':1.0,'Jayden Daniels':1.5,
'Bryce Young':0.5,'Bo Nix':-0.5,'Sam Darnold':0.0,'Baker Mayfield':0.0,'Michael Penix Jr.':0.5,'Geno Smith':0.0,'Kirk Cousins':0.5,'Kyler Murray':0.0,
'J.J. McCarthy':0.5,'Cam Ward':-1.0,'Tyler Shough':-1.0,'Deshaun Watson':-1.5,'Shedeur Sanders':-1.5,'Anthony Richardson Sr.':-2.0,'Daniel Jones':-2.0,
'Fernando Mendoza':-1.5,'Aaron Rodgers':0.0,'Mason Rudolph':-2.5,'Jacoby Brissett':-1.5,'Tyler Huntley':-2.5,'Joe Fagnano':-4.0,'Joe Milton III':-3.5,
'Tanner McKee':-2.5,'Tommy DeVito':-3.5,'Carson Wentz':-2.5,'Jameis Winston':-1.5,'Jaxson Dart':-1.0,'Malik Willis':-0.5,'Kyle McCord':-3.5,'Carson Beck':-1.5,
'Kedon Slovis':-3.5,'Josh Johnson':-3.5,'Gardner Minshew II':-2.5,'Cooper Rush':-2.5,'Andy Dalton':-2.0,'Case Keenum':-2.5,'Tyson Bagent':-3.5,'Drew Lock':-1.0,
'Mac Jones':-2.0,'Marcus Mariota':-2.5,'Athan Kaliakmanis':-4.0,'Jalon Daniels':-3.5,'DJ Uiagalelei':-3.5,'Cade Klubnik':-3.5,'Spencer Rattler':-2.0,
'Joe Flacco':-2.0,'Justin Fields':-2.0,'Tyrod Taylor':-2.0,'Jarrett Stidham':-2.5,'Davis Mills':-2.0,'Quinn Ewers':-3.5,'Jalen Milroe':-3.5,'Nick Mullens':-3.0,
'Will Howard':-3.5,'Dillon Gabriel':-3.0,'Kyle Allen':-3.0,'Sam Howell':-2.5,'Joshua Dobbs':-3.0,'Riley Leonard':-3.0,'Aidan O\'Connell':-2.5,'Stetson Bennett IV':-3.0,
'Behren Morton':-3.5,'Brady Cook':-3.5,'Zach Wilson':-3.0,'Kenny Pickett':-2.5,'Easton Stick':-3.5,'Max Brosmer':-3.5,'Kurtis Rourke':-3.0,'Drew Allar':-3.5,'DEFAULT':-3.5}
json.dump(Q,open('qvals.json','w'),indent=1)
T=sorted(teams); ix={t:i for i,t in enumerate(T)}; n=32
# per-game QB value (attempt-weighted)
def qbv(gid,ab):
    pl=box[gid][ab]; tot=sum(int(p[1].split('/')[1]) for p in pl if p[1]) or 1
    return sum(int(p[1].split('/')[1])*Q.get(p[0],Q['DEFAULT']) for p in pl if p[1])/tot
# preseason prior from DK win totals
W={'LAR':11.5,'BAL':11.5,'BUF':10.5,'SEA':10.5,'DET':10.5,'PHI':10.5,'KC':10.5,'SF':10.5,'NE':10.5,'GB':9.5,'HOU':9.5,'DEN':9.5,'LAC':9.5,'CHI':9.5,'CIN':9.5,'DAL':9.5,
'JAX':8.5,'TB':8.5,'PIT':8.5,'MIN':8.5,'NYG':7.5,'NO':7.5,'CAR':7.5,'WSH':7.5,'IND':7.5,'TEN':6.5,'ATL':6.5,'CLE':6.5,'LV':5.5,'NYJ':5.5,'ARI':4.5,'MIA':4.5}
assert set(W)==set(T),set(T)^set(W)
PTS_PER_WIN=2.1
wm=np.mean(list(W.values()))
prior_total={t:PTS_PER_WIN*(W[t]-wm) for t in T}
wk1={}
for g in sorted(games,key=lambda x:x['date']):
    for ab in (g['home'],g['away']):
        if ab not in wk1: wk1[ab]=max(box[g['id']][ab],key=lambda p:int(p[1].split('/')[1]) if p[1] else 0)[0]
prior_exqb={t:prior_total[t]-Q.get(wk1[t],Q['DEFAULT']) for t in T}
pm=np.mean(list(prior_exqb.values())); prior_exqb={t:v-pm for t,v in prior_exqb.items()}
HFA=1.5; CAP=24
rows=[]
for g in games:
    hs,as_=g['hs'],g['as_']; m=hs-as_
    if abs(m)>CAP:
        sh=(abs(m)-CAP)/2; 
        if m>0: hs-=sh; as_+=sh
        else: hs+=sh; as_-=sh
    rows.append((g,hs,as_))
def fit(lam,hfa_of,use_prior=True):
    # params: mu, o[32], d[32]; points_i = mu + o_i + qb_i - d_j + hfa_split
    A=[];y=[]
    for g,hs,as_ in rows:
        h,a=ix[g['home']],ix[g['away']]; hh=0 if g['neutral'] else hfa_of[g['home']]
        for (tm,opp,sc,sgn,qa) in ((h,a,hs,+1,qbv(g['id'],g['home'])),(a,h,as_,-1,qbv(g['id'],g['away']))):
            r=np.zeros(1+2*n); r[0]=1; r[1+tm]=1; r[1+n+opp]=-1
            A.append(r); y.append(sc-qa-sgn*hh/2)
    A=np.array(A);y=np.array(y)
    P=np.zeros((2*n,1+2*n)); pv=np.zeros(2*n)
    for i,t in enumerate(T):
        P[i,1+i]=np.sqrt(lam);P[n+i,1+n+i]=np.sqrt(lam)
        if use_prior: pv[i]=np.sqrt(lam)*prior_exqb[t]/2; pv[n+i]=np.sqrt(lam)*prior_exqb[t]/2
    AA=np.vstack([A,P]);yy=np.concatenate([y,pv])
    # soft sum-to-zero for o and d (priors centered)
    c=np.zeros(1+2*n);c[1:1+n]=1e3;AA=np.vstack([AA,c]);yy=np.append(yy,0)
    c=np.zeros(1+2*n);c[1+n:]=1e3;AA=np.vstack([AA,c]);yy=np.append(yy,0)
    # unpenalized mu: only through data
    sol=np.linalg.lstsq(AA,yy,rcond=None)[0]
    return sol[0],sol[1:1+n],sol[1+n:]
if __name__=='__main__':
    hfa_of={t:1.5 for t in T}; hfa_of['DEN']=2.0
    # data-only home field estimate
    hm=[g['hs']-g['as_'] for g in games if not g['neutral']]
    print('mean home margin (non-neutral)',np.mean(hm),len(hm), 'sd',np.std(hm))
    for lam in (0.0001,6):
        mu,o,d=fit(lam,hfa_of,use_prior=(lam>1))
        ov=o+d
        order=np.argsort(-ov)
        print('lam',lam,'mu',round(mu,2))
        print([ (T[i],round(ov[i],1)) for i in order])
