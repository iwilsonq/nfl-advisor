import sys,json;sys.path.insert(0,'/home/box/agent-data/caitlyn')
from situational import Situational
S=Situational()
out={}
for g in S.games:
    if g['week']<=13:
        out[g['id']]=S.game_factors(g['id'])
json.dump(out,open('factors_by_game.json','w'),default=str)
nw=sum(1 for v in out.values() if v['weather'] is None)
print(len(out),'missing weather',nw)
