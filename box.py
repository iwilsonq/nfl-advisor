import json,requests,time,concurrent.futures as cf
games=json.load(open('games.json'))
def one(g):
    for tr in range(4):
        try:
            r=requests.get(f"https://site.web.api.espn.com/apis/site/v2/sports/football/nfl/summary?event={g['id']}",timeout=30).json()
            break
        except Exception: time.sleep(1); r=None
    if r is None: return g['id'],None
    out={}
    for tm in r['boxscore']['players']:
        ab=tm['team']['abbreviation']
        for cat in tm['statistics']:
            if cat['name']=='passing':
                out[ab]=[(a['athlete']['displayName'],a['stats'][0] if a['stats'] else None, dict(zip(cat['labels'],a['stats']))) for a in cat['athletes']]
    return g['id'],out
with cf.ThreadPoolExecutor(6) as ex:
    res=dict(ex.map(one,games))
json.dump(res,open('box_pass.json','w'))
print(sum(1 for v in res.values() if v is None))
