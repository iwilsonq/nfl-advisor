import json,requests,concurrent.futures as cf
teams=json.load(open('teams.json'))
tid={}
d=requests.get("https://site.api.espn.com/apis/site/v2/sports/football/nfl/teams?limit=40").json()
for t in d['sports'][0]['leagues'][0]['teams']:
    tid[t['team']['abbreviation']]=t['team']['id']
json.dump(tid,open('tid.json','w'))
def get(u): return requests.get(u,timeout=30).json()
def one(ab):
    i=tid[ab]
    dc=get(f"https://sports.core.api.espn.com/v2/sports/football/leagues/nfl/seasons/2026/teams/{i}/depthcharts")
    out={}
    for item in dc['items']:
        if 'qb' in item['positions']:
            ath=item['positions']['qb']['athletes']
            names=[]
            for a in sorted(ath,key=lambda x:x['rank'])[:3]:
                r=get(a['athlete']['$ref'])
                names.append((a['rank'],r['displayName'],r.get('injuries',[{}])[0].get('status') if r.get('injuries') else None))
            out[item['name']]=names
    return ab,out
with cf.ThreadPoolExecutor(8) as ex:
    res=dict(ex.map(one,tid))
json.dump(res,open('qb_dc.json','w'),indent=1)
for k,v in sorted(res.items()): print(k,v)
