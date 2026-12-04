import json,numpy as np,re
from model2 import *
import fit as F0
Q=F0.Q
cur={t['abbr']:(t['starting_qb'],t['backup_qb']) for t in json.load(open('/home/box/agent-data/caitlyn/ratings.json'))['teams']}
MODE='cap'
M=fit(games,MODE); base=float(M['base'])
qcur=np.array([Q[cur[t][0]] for t in T])
off=M['o']+qcur; off=off-off.mean(); dfn=M['d']; ovr=off+dfn
old={t['abbr']:t for t in json.load(open('/home/box/agent-data/caitlyn/ratings.json'))['teams']}
teams=[]
for i,t in enumerate(T):
    x=dict(old[t]); x.update(overall=round(float(ovr[i]),1),offense=round(float(off[i]),1),defense=round(float(dfn[i]),1),hfa=None,base_home=round(base,2),non_qb_overall=round(float(M['o'][i]+M['d'][i]),1))
    x.pop('hfa',None); teams.append(x)
teams.sort(key=lambda x:-x['overall'])
for x in teams: print(x['abbr'],x['overall'],x['offense'],x['defense'],'(old',old[x['abbr']]['overall'],')')
print('base',base)
json.dump(dict(teams=teams,base=base),open('teams_cap.json','w'),indent=1)
# Week 13 board
FAC=json.load(open('factors_by_game.json')); close=json.load(open('closing.json'))
TM={x['abbr']:x for x in teams}; L=23.05
now=json.load(open('wk13_now.json'))
board=[]
for e in sorted(now['events'],key=lambda e:e['date']):
    c=e['competitions'][0]
    h=[t for t in c['competitors'] if t['homeAway']=='home'][0];a=[t for t in c['competitors'] if t['homeAway']=='away'][0]
    H,A=h['team']['abbreviation'],a['team']['abbreviation']
    f=FAC[e['id']]; neutral=bool(c.get('neutralSite'))
    raw=TM[H]['overall']-TM[A]['overall']+(0 if neutral else base)
    s=max(-1.5,min(1.5,f['home_pts']))
    fin=raw+s
    tot=2*L+TM[H]['offense']-TM[A]['defense']+TM[A]['offense']-TM[H]['defense']
    o=(c.get('odds') or [{}])[0]
    if e['status']['type']['name']=='STATUS_FINAL':
        cl=close.get(e['id'],{}); mk_line=cl.get('line'); mk_tot=cl.get('total'); seen='DraftKings closing (ESPN game page)'
        mkt=f"{H} {mk_line:+g}" if mk_line is not None else None
    else:
        mkt=o.get('details'); mk_tot=o.get('overUnder'); seen='DraftKings via ESPN, seen Fri Dec 4 1:03 PM PT'
    items=[dict(id=i['id'],team=i['team'],to=i['benefits'],pts=i['pts'],note=i['note']) for i in f['items']]
    w=f['weather']
    board.append(dict(id=e['id'],game=f"{A} at {H}",kickoff_pt=f['kickoff_pt'],status='final' if e['status']['type']['name']=='STATUS_FINAL' else 'scheduled',
        score=f"{A} {a['score']}, {H} {h['score']}" if e['status']['type']['name']=='STATUS_FINAL' else None,
        raw_home_line=round(raw,1),situational_home_pts=round(f['home_pts'],2),situational_capped=round(s,2),implied_home_margin=round(fin,1),
        market_line=mkt,market_total=mk_tot,market_seen=seen,implied_total=round(tot,1),items=items,
        weather=None if (w is None or w.get('indoor')) else dict(temp_f=w['temp_f'],precip_mm_h=round(w['precip_mm_h'] or 0,2),wind_mph=w['wind_mph'],gust_mph=w['gust_mph'],snow_cm=w['snow_cm'],kind=w['kind']),
        indoor=bool(w and w.get('indoor'))))
json.dump(board,open('board13.json','w'),indent=1)
for b in board:
    print(b['game'],b['kickoff_pt'],'raw',b['raw_home_line'],'sit',b['situational_home_pts'],'->',b['situational_capped'],'final',b['implied_home_margin'],'| mkt',b['market_line'],'tot',b['implied_total'],b['market_total'],b['weather'])
    print('    ',[(i['id'],i['team'],i['to'],i['pts'],i['note']) for i in b['items']])
