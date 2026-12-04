import json,datetime,numpy as np
teams=json.load(open('teams_out.json')); Q=json.load(open('qvals.json'))
games=json.load(open('games.json'))
L=round(sum(g['hs']+g['as_'] for g in games)/len(games)/2,2)
qn={'ARI':'QB1 Carson Beck (back) out Sun vs PHI; Kedon Slovis starts; Beck expected back after Wk 14 bye (ESPN/Cardinals, Dec 4)',
'ATL':'Michael Penix Jr. (back) questionable; Andy Dalton starts if he cannot go (ESPN, Dec 4)',
'BAL':'QB1 Lamar Jackson on IR after right thumb surgery; return to be evaluated over ~3 weeks (ESPN, Nov 30)',
'CIN':'Joe Burrow (ankle) expected to play (ESPN, Dec 4)',
'CLE':'Deshaun Watson on IR (season-ending knee); Shedeur Sanders starts (ESPN, Nov 30)',
'IND':'Colts released Daniel Jones Nov 20; Anthony Richardson Sr. starts (colts.com, Nov 20)',
'LAC':'Justin Herbert (concussion) questionable, full practice Fri; DJ Uiagalelei starts if he cannot clear (ESPN, Dec 4)',
'LAR':'Matthew Stafford (shoulder) questionable, imaging Fri (ESPN, Dec 4)',
'LV':'Fernando Mendoza starting since Wk 10',
'MIA':'Malik Willis on IR (groin/core); Kyle McCord starts (ESPN, Dec 4)',
'NE':'Drake Maye out (fractured right fibula), est. return Dec 27; Tommy DeVito starts (ESPN, Dec 4)',
'NO':'Tyler Shough (shoulder) out, uncertain for rest of season; Spencer Rattler starts (ESPN, Dec 2)',
'NYG':'J.J. McCarthy starts; Jameis Winston (hamstring) questionable; Jaxson Dart on IR (ESPN, Dec 3-4)',
'PHI':'Jalen Hurts on IR (blood clots), out for season; Joe Milton III starts (ESPN, Oct 19; NBC, Nov 25)',
'PIT':'Aaron Rodgers released Nov 25; Mason Rudolph starts (NBC Insider, Nov 25)',
'SEA':'Sam Darnold starts; Drew Lock on IR (elbow), unlikely to return in 2026 (ESPN, Dec 3)',
'SF':'Brock Purdy (ankle) and Mac Jones (ankle) both questionable; no Wk 13 starter confirmed as of Dec 3-4 (ESPN)'}
for t in teams:
    t['qb_note']=qn.get(t['abbr'],'')
    t['qb_status']=('questionable' if t['abbr'] in ('ATL','LAC','LAR','SF') else 'expected to play' if t['abbr']=='CIN' else 'starting')
    t.pop('qb_est',None)
teams.sort(key=lambda x:-x['overall'])
P=lambda p,t,pos,v,s,n:dict(player=p,team=t,position=pos,value_pts=v,status=s,note=n+' Value is Caitlyn\'s estimate.')
players=[
P('Lamar Jackson','BAL','QB',5.0,'Injured Reserve (thumb surgery)','vs Brissett; return to be evaluated over ~3 weeks (ESPN Nov 30).'),
P('Drake Maye','NE','QB',6.5,'Out (fractured right fibula)','vs DeVito; est. return Dec 27 (ESPN Dec 4).'),
P('Jalen Hurts','PHI','QB',5.5,'Injured Reserve (season)','Blood clots; out for season (ESPN Oct 19).'),
P('Carson Beck','ARI','QB',2.0,'Out Sun; expected back after Wk 14 bye','vs Slovis (Cardinals site via ESPN Dec 4).'),
P('Tyler Shough','NO','QB',1.0,'Out, uncertain this season','vs Rattler (ESPN Dec 2).'),
P('Deshaun Watson','CLE','QB',0.0,'Injured Reserve (season)','Season-ending knee injury; Sanders already the starter (ESPN Dec 1).'),
P('Justin Herbert','LAC','QB',4.5,'Questionable (concussion)','Full participant Fri; vs Uiagalelei (ESPN Dec 4).'),
P('Matthew Stafford','LAR','QB',4.5,'Questionable (shoulder)','Imaging Fri; vs Stetson Bennett IV (ESPN Dec 4).'),
P('Brock Purdy','SF','QB',5.0,'Questionable (ankle)','vs Mac Jones, who is also questionable (ESPN Dec 3).'),
P('Michael Penix Jr.','ATL','QB',2.5,'Questionable (back)','vs Dalton (ESPN Dec 4).'),
P('Myles Garrett','LAR','Edge',1.5,'Questionable (hamstring)','Left Thursday night game vs KC (ESPN Dec 4).'),
P('Micah Parsons','GB','Edge',1.5,'Questionable','ESPN Dec 2.'),
P('Danielle Hunter','HOU','Edge',1.0,'Doubtful (hamstring)','Missed last three games (ESPN Dec 2).'),
P('Nick Bosa','SF','Edge',1.5,'Active','Returned Wk 9 from knee injury (ESPN Dec 1).'),
P('T.J. Watt','PIT','Edge',1.5,'Active','No designation (ESPN Nov 29).'),
P('Maxx Crosby','LV','Edge',1.5,'Active','No designation on ESPN depth chart (Dec 4).'),
P('Aidan Hutchinson','DET','Edge',1.5,'Injured Reserve (season, torn ACL)','Season-ending; already reflected in season results (ESPN Nov 18).'),
P('Brian Burns','NYG','Edge',1.0,'Injured Reserve (season, torn ACL)','Season-ending since Wk 3 (ESPN Sep 29).'),
P('Rashawn Slater','LAC','LT',1.0,'Injured Reserve (since Wk 4)','High-ankle sprain surgery; Joe Alt playing LT, small chance of return (ESPN Dec 1).'),
P('Christian Darrisaw','MIN','LT',1.0,'Questionable','ESPN Dec 1.'),
P('Trent Williams','SF','LT',1.0,'Active','No designation (ESPN depth chart Dec 4).'),
P('Penei Sewell','DET','LT',1.0,'Active','Listed at LT on ESPN depth chart, no designation (Dec 4).'),
P('Pat Surtain II','DEN','CB1',1.0,'Active','No designation (ESPN depth chart Dec 4).'),
P('Sauce Gardner','IND','CB1',0.8,'Active','Full participant (ESPN Nov 26).'),
P('Jaycee Horn','CAR','CB1',0.8,'Injured Reserve (quad, since late Sept)','Could return to practice soon (ESPN Dec 1).'),
P('Quinyon Mitchell','PHI','CB1',0.8,'Active','No designation (ESPN depth chart Dec 4).'),
P('Puka Nacua','LAR','WR1',1.2,'Injured Reserve (season, MCL)','4-5 month timeline; already reflected in results since mid-Nov (ESPN Nov 22).'),
P("Ja'Marr Chase",'CIN','WR1',1.2,'Active','No designation (ESPN depth chart Dec 4).'),
P('Justin Jefferson','MIN','WR1',1.2,'Active','No designation (ESPN depth chart Dec 4).'),
P('CeeDee Lamb','DAL','WR1',1.0,'Active','No designation (ESPN depth chart Dec 4).'),
P('Jaxon Smith-Njigba','SEA','WR1',1.0,'Active','No designation (ESPN depth chart Dec 4).'),
P('Malik Nabers','NYG','WR1',0.8,'Questionable (heel)','Did not practice Wed or Thu (ESPN Dec 4).'),
P('A.J. Brown','NE','WR1',0.8,'Injured Reserve (hamstring)','Return not committed (ESPN Dec 3).'),
P('Terry McLaurin','WSH','WR1',0.8,'Injured Reserve (season, knee surgery)','Out for 2026 (ESPN Oct 30).'),
P('Davante Adams','LAR','WR',0.6,'Injured Reserve (hamstring)','Earliest return Wk 14 vs SF (ESPN Nov 28).'),
P('Tee Higgins','CIN','WR',0.6,'Questionable (hamstring)','Coach feels good about him playing (ESPN Dec 4).'),
P('DK Metcalf','PIT','WR1',0.6,'Questionable (groin)','Practiced Fri (ESPN Dec 4).'),
P('Mike Evans','SF','WR1',0.5,'Questionable (Achilles)','Played last two games (ESPN Dec 3).')]
src=[('https://site.api.espn.com/apis/site/v2/sports/football/nfl/scoreboard?seasontype=2 (weeks 1-13 results, home/away, neutral sites)','2026-12-04 11:40 PT'),
('https://site.web.api.espn.com/apis/site/v2/sports/football/nfl/summary (box scores, passers per game)','2026-12-04 11:40 PT'),
('https://site.api.espn.com/apis/site/v2/sports/football/nfl/injuries (feed timestamp 2026-12-04T19:36Z = 11:36 AM PT)','2026-12-04 11:40 PT'),
('https://site.web.api.espn.com/apis/site/v2/sports/football/nfl/teams/{id}/depthcharts','2026-12-04 11:40 PT'),
('https://www.rotowire.com/betting/nfl/win-totals.php (DraftKings closing win totals, pre-Week 1; preseason prior)','2026-12-04 11:40 PT'),
('https://rbsdm.com/stats.com (EPA/play weeks 1-13; cross-check only)','2026-12-04 11:40 PT'),
('https://sumersports.com/teams/offensive/ and /defensive/ (EPA/play, updated 12-04-2026 03:12 AM ET; cross-check only)','2026-12-04 11:40 PT'),
('https://pigskinnightly.com/epa (EPA/play weeks 1-13; cross-check only)','2026-12-04 11:40 PT'),
('https://www.nbc.com/nbc-insider/nfl-starting-quarterbacks-full-list (QB list updated Nov 25)','2026-12-04 11:40 PT'),
('https://deepmetricanalytics.com/nfl/starting-quarterbacks (QB1-QB4 and injury designations, read Dec 4 8:40 AM UTC)','2026-12-04 11:40 PT'),
('https://www.colts.com/news/colts-to-start-anthony-richardson-sr-at-quarterback-release-daniel-jones (Nov 20)','2026-12-04 11:40 PT'),
('https://www.espn.com/nfl/schedule/_/week/14/year/2026/seasontype/2 and profootballrankings.com/2026/lines/14 (market lines, comparison only)','2026-12-04 11:40 PT')]
method=dict(
summary='Ridge regression on this season\'s 180 completed games (weeks 1-13 through the Thu Dec 3 game), scoring each team\'s points as league mean + own offense - opponent defense + half the home edge, with each team\'s QB effect taken out first and a light preseason win-total prior.',
scale='Overall = expected margin vs a league-average team on a neutral field, in points. Offense/defense = points scored above / allowed below average (positive defense = better). Overall = offense + defense. Offense includes the current starting QB; ratings centered to mean 0.',
data='All 180 completed 2026 regular-season games (ESPN). Margins capped at 24 (excess removed symmetrically). 9 neutral-site games (international) get no home edge.',
prior='Preseason DraftKings win totals (RotoWire, pre-Week 1) converted at 2.1 pts of margin per win above the league mean; prior set net of the Week 1 starting QB. Ridge penalty = 6 games of pseudo-data per parameter, roughly 35% weight on the prior for a team with 11-12 games. Chosen by Caitlyn, not tuned.',
hfa='1.5 pts for every team; Denver 2.0 for altitude. The 2026 data alone shows a non-neutral home margin of +0.5 over 171 games (sd 13.4), which is noise-sized, so the 1.5 default is kept.',
qb='Each QB has an estimated value in points vs an average starter (Caitlyn\'s estimates from reputation, this season\'s net yards per attempt, and role). Per-game QB effect is attempt-weighted and removed before fitting; the current starter is added back to offense. QB value in the table = starter minus named backup. Unlisted backups default to -3.5.',
non_qb='Non-QB values (0.5 to 1.5) are Caitlyn\'s estimates. Season-long absences (Nacua, Hutchinson, Slater, McLaurin, Burns) are already in the results; apply value only to a change in availability from here.',
implied_spread='home overall - away overall + home HFA (+ availability adjustments: QB swap = starter value minus replacement value; non-QB per players list). Positive = home favored.',
implied_total='2 x league_avg_ppg + home offense - away defense + away offense - home defense. Crude: ignores pace, weather, and totals-specific QB effects; on the Dec 6 slate it ran about 2 pts above market on average.',
limits='Questionable QBs (ATL, LAC, LAR, SF) are rated at QB1; apply the scenario at pick time. QB values, non-QB values, and the prior conversion are estimates, not measured.')
res=dict(updated_at='2026-12-04 11:45 PT',method=method,league_avg_ppg=L,teams=teams,players=players,
 sources=[dict(url=u,seen_at=s) for u,s in src])
import os
os.makedirs('/home/box/agent-data/caitlyn',exist_ok=True)
json.dump(res,open('/home/box/agent-data/caitlyn/ratings.json','w'),indent=1,ensure_ascii=False)
json.dump(dict(record=dict(ats=dict(w=0,l=0,p=0),totals=dict(w=0,l=0,p=0)),picks=[]),open('/home/box/agent-data/caitlyn/picks.json','w'),indent=1)
print(L,len(players),len(teams))
