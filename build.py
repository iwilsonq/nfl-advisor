import json,numpy as np,datetime
import fit as F
from fit import *
F.Q['Mitchell Trubisky']=-2.0
Q=F.Q; json.dump(Q,open('qvals.json','w'),indent=1)
hfa_of={t:1.5 for t in T}; hfa_of['DEN']=2.0
mu,o,d=fit(6,hfa_of)
cur={ # team: (starter, backup)
'ARI':('Kedon Slovis','Josh Johnson'),'ATL':('Michael Penix Jr.','Andy Dalton'),'BAL':('Jacoby Brissett','Joe Fagnano'),'BUF':('Josh Allen','Kyle Allen'),
'CAR':('Bryce Young','Kenny Pickett'),'CHI':('Caleb Williams','Tyson Bagent'),'CIN':('Joe Burrow','Joe Flacco'),'CLE':('Shedeur Sanders','Dillon Gabriel'),
'DAL':('Dak Prescott','Sam Howell'),'DEN':('Bo Nix','Jarrett Stidham'),'DET':('Jared Goff','Joshua Dobbs'),'GB':('Jordan Love','Tyrod Taylor'),
'HOU':('C.J. Stroud','Davis Mills'),'IND':('Anthony Richardson Sr.','Riley Leonard'),'JAX':('Trevor Lawrence','Quinn Ewers'),'KC':('Patrick Mahomes','Justin Fields'),
'LAC':('Justin Herbert','DJ Uiagalelei'),'LAR':('Matthew Stafford','Stetson Bennett IV'),'LV':('Fernando Mendoza',"Aidan O'Connell"),'MIA':('Kyle McCord','Brady Cook'),
'MIN':('Kirk Cousins','Kyler Murray'),'NE':('Tommy DeVito','Behren Morton'),'NO':('Spencer Rattler','Zach Wilson'),'NYG':('J.J. McCarthy','Jameis Winston'),
'NYJ':('Geno Smith','Cade Klubnik'),'PHI':('Joe Milton III','Tanner McKee'),'PIT':('Mason Rudolph','Will Howard'),'SEA':('Sam Darnold','Jalen Milroe'),
'SF':('Brock Purdy','Mac Jones'),'TB':('Baker Mayfield','Jalon Daniels'),'TEN':('Cam Ward','Mitchell Trubisky'),'WSH':('Jayden Daniels','Marcus Mariota')}
qcur=np.array([Q[cur[t][0]] for t in T])
off=o+qcur; dfn=d
ovr=off+dfn
# center offense/overall so league mean is 0 (defense already ~0)
off=off-off.mean(); ovr=off+dfn
rec={t:[0,0,0] for t in T}; pf={t:0 for t in T}; pa={t:0 for t in T}
for g in games:
    h,a=g['home'],g['away']; pf[h]+=g['hs'];pa[h]+=g['as_'];pf[a]+=g['as_'];pa[a]+=g['hs']
    if g['hs']>g['as_']: rec[h][0]+=1;rec[a][1]+=1
    elif g['hs']<g['as_']: rec[a][0]+=1;rec[h][1]+=1
    else: rec[h][2]+=1;rec[a][2]+=1
def rs(r): return f"{r[0]}-{r[1]}"+(f"-{r[2]}" if r[2] else "")
exqb=(o+d)
out=[]
for i,t in enumerate(T):
    out.append(dict(team=teams[t],abbr=t,record=rs(rec[t]),games=sum(rec[t]),point_diff=pf[t]-pa[t],overall=round(float(ovr[i]),1),offense=round(float(off[i]),1),defense=round(float(dfn[i]),1),
        hfa=hfa_of[t],starting_qb=cur[t][0],backup_qb=cur[t][1],qb_value_pts=round(Q[cur[t][0]]-Q[cur[t][1]],1),non_qb_overall=round(float(exqb[i]),1),qb_est=Q[cur[t][0]]))
json.dump(out,open('teams_out.json','w'),indent=1)
out.sort(key=lambda x:-x['overall'])
for x in out: print(x['abbr'],x['record'],x['point_diff'],x['overall'],x['offense'],x['defense'],x['starting_qb'],x['qb_value_pts'])
print('mu',mu, 'league ppg', sum(g['hs']+g['as_'] for g in games)/len(games)/2, 'lam fit mu', mu)
