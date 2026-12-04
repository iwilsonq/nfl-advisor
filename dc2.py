import json,requests,time
tid=json.load(open('tid.json')) if __import__('os').path.exists('tid.json') else None
if not tid:
    d=requests.get("https://site.api.espn.com/apis/site/v2/sports/football/nfl/teams?limit=40").json()
    tid={t['team']['abbreviation']:t['team']['id'] for t in d['sports'][0]['leagues'][0]['teams']}
    json.dump(tid,open('tid.json','w'))
res={}
for ab,i in tid.items():
    for tr in range(3):
        try:
            r=requests.get(f"https://site.web.api.espn.com/apis/site/v2/sports/football/nfl/teams/{i}/depthcharts",timeout=30).json(); break
        except Exception as e: time.sleep(1); r=None
    json.dump(r,open(f'dc_{ab}.json','w'))
    out={}
    for ch in r['depthchart']:
        for pos,v in ch['positions'].items():
            out.setdefault(pos,[]).append([(a['displayName'],(a.get('injuries') or [{}])[0].get('status')) for a in v['athletes']][:4])
    res[ab]=out
json.dump(res,open('dc_summary.json','w'))
for ab in sorted(res):
    print(ab,res[ab].get('qb'))
