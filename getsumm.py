import json,requests,time,concurrent.futures as cf
ids=[]
for w in range(1,14):
    for e in json.load(open(f'wk{w}.json'))['events']: ids.append(e['id'])
def one(i):
    for t in range(4):
        try:
            r=requests.get(f"https://site.web.api.espn.com/apis/site/v2/sports/football/nfl/summary?event={i}",timeout=30); r.json()
            open(f'summ/{i}.json','w').write(r.text); return i,True
        except Exception: time.sleep(1)
    return i,False
with cf.ThreadPoolExecutor(6) as ex: res=list(ex.map(one,ids))
print(len(ids),sum(r[1] for r in res))
