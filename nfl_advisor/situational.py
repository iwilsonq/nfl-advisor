"""Situational home-edge factors for NFL games (Caitlyn).

Values come from factors.json, transcribed from book pages p12-p15 (2022-23 values)
as Ian read them on Dec 4, 2026. Usage:
    from situational import Situational
    S = Situational(data_dir='/workspace/nfl')
    S.game_factors(event_id)  -> {'items': [...], 'home_pts': float, 'weather': {...}}
Each item: {id, team, benefits: 'home'|'away', units, group, pts}. home_pts is signed toward the home team (uncapped).
Apply cap_home_pts() for the board; the cap is ±3.0 as of Dec 6, 2026 (was ±1.5).
Data: ESPN week files wk1..wk18.json, summ/<id>.json, venues.json, weather cache in weather/.
Optional ratings= {abbr: overall} for bye tiers (defaults to ratings.json).
"""
import json, os, math, datetime as dt
from zoneinfo import ZoneInfo
import urllib.request, urllib.parse

HERE = os.path.dirname(os.path.abspath(__file__))
# Adopted Sun Dec 6, 2026: cap applies to the signed sum, not to game_factors() itself.
SITUATIONAL_CAP = 3.0


def cap_home_pts(home_pts, cap=None):
    """Clip the signed situational sum. Default cap is ratings.json, else SITUATIONAL_CAP."""
    if cap is None:
        rp = os.path.join(HERE, 'ratings.json')
        if os.path.exists(rp):
            cap = json.load(open(rp)).get('situational_cap', SITUATIONAL_CAP)
        else:
            cap = SITUATIONAL_CAP
    if cap is None:
        return home_pts
    return max(-cap, min(cap, home_pts))

DIV = {
 'AFC East': ['BUF','MIA','NE','NYJ'], 'AFC North': ['BAL','CIN','CLE','PIT'], 'AFC South': ['HOU','IND','JAX','TEN'], 'AFC West': ['DEN','KC','LV','LAC'],
 'NFC East': ['DAL','NYG','PHI','WSH'], 'NFC North': ['CHI','DET','GB','MIN'], 'NFC South': ['ATL','CAR','NO','TB'], 'NFC West': ['ARI','LAR','SF','SEA']}
TEAM_DIV = {t: d for d, ts in DIV.items() for t in ts}
ZONE_OF_TZ = {'America/New_York': 'E', 'America/Detroit': 'E', 'America/Indiana/Indianapolis': 'E', 'America/Chicago': 'C',
              'America/Denver': 'M', 'America/Phoenix': 'M', 'America/Los_Angeles': 'P'}
PT, ET = ZoneInfo('America/Los_Angeles'), ZoneInfo('America/New_York')
SEASON_GAMES = 17


def miles(a, b):
    la1, lo1, la2, lo2 = map(math.radians, (a[0], a[1], b[0], b[1]))
    h = math.sin((la2 - la1) / 2) ** 2 + math.cos(la1) * math.cos(la2) * math.sin((lo2 - lo1) / 2) ** 2
    return 3958.8 * 2 * math.asin(math.sqrt(h))


class Situational:
    def __init__(self, data_dir=None, factors_path=None, weeks=range(1, 19), fetch_weather=False):
        if data_dir is None:
            data_dir = os.path.abspath(os.path.join(HERE, '..'))
        if factors_path is None:
            factors_path = os.path.join(data_dir, 'data', 'config', 'factors.json')
        self.dir = data_dir
        cfg = json.load(open(factors_path))
        self.F = {f['id']: f for f in cfg['factors']}
        self.units = {k: v['pts_each'] for k, v in cfg['units'].items()}
        self.th = cfg['implementation_thresholds']
        self.V = json.load(open(os.path.join(data_dir, 'venues.json')))
        self.fetch_weather = fetch_weather
        self.ratings = {}
        rp = os.path.join(HERE, 'ratings.json')
        if os.path.exists(rp):
            self.ratings = {t['abbr']: t['overall'] for t in json.load(open(rp))['teams']}
        self.starters = {}
        if os.path.exists(rp):
            self.starters = {t['abbr']: t['starting_qb'] for t in json.load(open(rp))['teams']}
        self.games = []
        for w in weeks:
            p = os.path.join(data_dir, f'wk{w}.json')
            if not os.path.exists(p):
                continue
            for e in json.load(open(p))['events']:
                c = e['competitions'][0]
                h = [t for t in c['competitors'] if t['homeAway'] == 'home'][0]
                a = [t for t in c['competitors'] if t['homeAway'] == 'away'][0]
                final = e['status']['type']['name'] == 'STATUS_FINAL'
                stype = (json.load(open(p)).get('leagues') or [{}])[0].get('season', {}).get('type', {}).get('type')
                self.games.append(dict(id=e['id'], week=w, kick=dt.datetime.fromisoformat(e['date'].replace('Z', '+00:00')),
                    home=h['team']['abbreviation'], away=a['team']['abbreviation'], venue=c['venue']['id'],
                    neutral=bool(c.get('neutralSite')), final=final, ot=e['status']['type'].get('detail') == 'Final/OT',
                    hs=int(h['score']) if final else None, as_=int(a['score']) if final else None,
                    playoff=stype == 3))
        self.games.sort(key=lambda g: g['kick'])
        self.by_id = {g['id']: g for g in self.games}
        cnt = {}
        for g in self.games:
            if not g['neutral']:
                cnt.setdefault(g['home'], {}).setdefault(g['venue'], 0)
                cnt[g['home']][g['venue']] += 1
        self.home_venue = {t: max(v, key=v.get) for t, v in cnt.items()}

    def zone(self, team):
        return ZONE_OF_TZ[self.V[self.home_venue[team]]['tz']]

    def venue_zone_offset(self, venue, when):
        return ZoneInfo(self.V[venue]['tz']).utcoffset(when.replace(tzinfo=None)).total_seconds() / 3600

    def team_offset(self, team, when):
        return self.venue_zone_offset(self.home_venue[team], when)

    def is_home(self, g, team):
        return g['home'] == team and not g['neutral']

    def prev_games(self, team, g, n=None, finals_only=False):
        ps = [x for x in self.games if x['kick'] < g['kick'] and team in (x['home'], x['away']) and (x['final'] or not finals_only)]
        return ps[-n:] if n else ps

    def had_bye(self, last, g):
        """Regular-season bye: the team skipped at least one week number.

        Kickoff span is the wrong test. Monday night, then a bye, then a Sunday
        afternoon game can be under 13 whole days, and a Thanksgiving return
        after a bye can be 10 days. Thursday to the next Monday can be 11 days
        with no bye, so a lower day cutoff would also misfire.
        """
        if not last or g.get('playoff') or g['week'] <= 1:
            return False
        return g['week'] - last['week'] >= 2

    def prior_week(self, last, g):
        """True when the previous game was in the immediately previous NFL week."""
        return bool(last) and g['week'] == last['week'] + 1

    def margin(self, x, team):
        m = x['hs'] - x['as_']
        return m if x['home'] == team else -m

    def grass(self, venue):
        return bool(self.V[venue]['grass'])

    def indoor(self, venue):
        v = self.V[venue]
        return bool(v.get('indoor') or v.get('indoor_override'))

    def conf(self, t):
        return TEAM_DIV[t][:3]

    def zone_div(self, t):
        return TEAM_DIV[t]

    def pair_value(self, a, b):
        best = 0
        for p in self.F['regional_pairs']['pairs']:
            if a in p['teams'] and b in p['teams']:
                if len(p['teams']) == 2:
                    best = max(best, p['value'])
                elif best == 0:
                    best = p['value']
        return best

    def records_before(self, g):
        rec = {t: [0, 0, 0] for t in TEAM_DIV}
        for x in self.games:
            if x['kick'] >= g['kick'] or not x['final']:
                continue
            if x['hs'] > x['as_']:
                rec[x['home']][0] += 1; rec[x['away']][1] += 1
            elif x['hs'] < x['as_']:
                rec[x['away']][0] += 1; rec[x['home']][1] += 1
            else:
                rec[x['home']][2] += 1; rec[x['away']][2] += 1
        return rec

    def playoff_alive(self, team, rec):
        wins = rec[team][0]
        played = sum(rec[team])
        max_w = wins + (SEASON_GAMES - played)
        conf = self.conf(team)
        ahead = sum(1 for t, r in rec.items() if self.conf(t) == conf and t != team and r[0] > max_w)
        return ahead < 7

    def bye_units(self, team, away, ratings):
        ovr = ratings.get(team)
        if ovr is None:
            return 4 if not away else 5, 'rating missing; used below-average tier'
        if ovr < -2:
            return (5 if away else 4), f'below-average ({ovr:+.1f})'
        if ovr <= 4:
            return (6 if away else 5), f'average ({ovr:+.1f})'
        return (8 if away else 7), f'great ({ovr:+.1f})'

    def weather(self, g):
        if self.indoor(g['venue']):
            return dict(indoor=True)
        os.makedirs(os.path.join(self.dir, 'weather'), exist_ok=True)
        cp = os.path.join(self.dir, 'weather', f"{g['id']}.json")
        if os.path.exists(cp):
            return json.load(open(cp))
        if not self.fetch_weather:
            return None
        v = self.V[g['venue']]
        day = g['kick'].date()
        q = dict(latitude=v['lat'], longitude=v['lon'], start_date=str(day), end_date=str(day + dt.timedelta(days=1)),
                 hourly='temperature_2m,precipitation,snowfall,wind_speed_10m,wind_gusts_10m', temperature_unit='fahrenheit',
                 wind_speed_unit='mph', timezone='UTC')
        now = dt.datetime.now(dt.timezone.utc)
        bases = (['https://api.open-meteo.com/v1/forecast'] if g['kick'] > now - dt.timedelta(days=6)
                 else ['https://archive-api.open-meteo.com/v1/archive', 'https://api.open-meteo.com/v1/forecast'])
        for base in bases:
            try:
                r = json.load(urllib.request.urlopen(base + '?' + urllib.parse.urlencode(q), timeout=30))
                H = r['hourly']; t0 = g['kick'].replace(minute=0, tzinfo=None).isoformat(timespec='minutes')
                i = H['time'].index(t0)
                win = slice(i, i + 3)
                vals = dict(temp_f=H['temperature_2m'][i], precip_mm_h=None if None in H['precipitation'][win] else sum(H['precipitation'][win]) / 3,
                            snow_cm=None if None in H['snowfall'][win] else sum(H['snowfall'][win]), wind_mph=H['wind_speed_10m'][i],
                            gust_mph=H['wind_gusts_10m'][i], source=base, kind='forecast' if g['kick'] > now else 'observed/reanalysis',
                            fetched_at=now.isoformat())
                if vals['temp_f'] is None:
                    continue
                json.dump(vals, open(cp, 'w'))
                return vals
            except Exception:
                continue
        return None

    def game_factors(self, gid, use_weather=True, ratings=None, starters=None):
        g = self.by_id[gid]; F = self.F
        H, A = g['home'], g['away']; neutral = g['neutral']
        ratings = self.ratings if ratings is None else ratings
        starters = self.starters if starters is None else starters
        items = []

        def add(fid, team, benefits, units=None, pts=None, note=''):
            f = F[fid]; grp = f['group']
            if pts is None:
                pts = units * self.units[grp]
            items.append(dict(id=fid, team=team, benefits=benefits, group=grp, units=units, pts=round(pts, 3), note=note))

        other = {H: A, A: H}
        side = lambda t: 'home' if t == H else 'away'
        if not neutral:
            same = self.grass(self.home_venue[A]) == self.grass(g['venue'])
            add('turf_same', A, 'away', F['turf_same']['value']) if same else add('turf_opposite', H, 'home', F['turf_opposite']['value'])
            if self.zone_div(H) == self.zone_div(A):
                add('same_division', A, 'away', F['same_division']['value'])
            if self.conf(H) != self.conf(A):
                add('diff_conference', H, 'home', F['diff_conference']['value'])
        k_et = g['kick'].astimezone(ET); k_pt = g['kick'].astimezone(PT)
        night = k_et.hour >= 20 or (k_et.hour == 19 and k_et.minute >= 55)
        early = (k_pt.hour == 10 and k_pt.minute <= 30) or (k_pt.hour == 9 and k_pt.minute >= 55)
        if not neutral and night:
            wd = k_et.weekday()
            if wd == 3: add('home_tnf', H, 'home', F['home_tnf']['value'])
            elif wd == 6: add('home_snf', H, 'home', F['home_snf']['value'])
            elif wd == 0: add('home_mnf', H, 'home', F['home_mnf']['value'])
            # Saturday night is 0; nothing added
        sb = self.th['super_bowl_2025']
        for t in (H, A):
            prev = self.prev_games(t, g)
            last = prev[-1] if prev else None
            fin = self.prev_games(t, g, finals_only=True)
            opp = other[t]
            now_home = self.is_home(g, t)
            # Off-MNF is a prior-week short-rest penalty. A bye in between clears it.
            if last and self.prior_week(last, g):
                lk = last['kick'].astimezone(ET)
                if lk.weekday() == 0 and lk.hour >= 19:
                    was_home = self.is_home(last, t)
                    fid = {(True, True): 'off_mnf_home_home', (True, False): 'off_mnf_home_away',
                           (False, True): 'off_mnf_away_home', (False, False): 'off_mnf_away_away'}[(was_home, now_home)]
                    units = F[fid]['value']
                    if units:
                        add(fid, t, side(opp), units, note=f'{t} was {"home" if was_home else "away"} Mon {lk:%b %d}, now {"home" if now_home else "away"}')
            if last and last['final'] and last is (fin[-1] if fin else None):
                if last['ot']:
                    fid = 'off_ot_home' if self.is_home(last, t) else 'off_ot_away'
                    add(fid, t, side(opp), F[fid]['value'], note=f'{t} {"home" if self.is_home(last, t) else "away"} OT on {last["kick"].astimezone(ET):%b %d}')
                m = self.margin(last, t)
                if m <= -29: add('bounce_29', t, side(t), F['bounce_29']['value'], note=f'lost by {-m}')
                elif m <= -19: add('bounce_19', t, side(t), F['bounce_19']['value'], note=f'lost by {-m}')
                if len(fin) >= 2 and self.margin(fin[-1], t) < 0 and self.margin(fin[-2], t) < 0:
                    n = 0
                    for x in reversed(fin):
                        if self.margin(x, t) < 0: n += 1
                        else: break
                    add('losing_streak', t, side(t), F['losing_streak']['value'], note=f'{n}-game losing streak; direction is a guess')
            # bye (regular season); both teams can have one
            if self.had_bye(last, g):
                units, note = self.bye_units(t, not now_home, ratings)
                add('off_bye', t, side(t), units, note=note)
            # Super Bowl carryover: first regular-season game +4, games 2-4 +2
            if not g.get('playoff'):
                n_prior = len([x for x in prev if not x.get('playoff')])
                if t == sb['winner'] and n_prior < 4:
                    fid = 'sb_winner_first' if n_prior == 0 else 'sb_winner_first_four'
                    add(fid, t, side(t), F[fid]['value'], note=f'{t} Super Bowl winner, 2026 game {n_prior + 1}')
                if t == sb['loser'] and n_prior < 4:
                    fid = 'sb_loser_first' if n_prior == 0 else 'sb_loser_first_four'
                    add(fid, t, side(opp), F[fid]['value'], note=f'{t} Super Bowl loser, 2026 game {n_prior + 1}')
            # travel (not at its own stadium)
            if not now_home:
                d = miles((self.V[self.home_venue[t]]['lat'], self.V[self.home_venue[t]]['lon']), (self.V[g['venue']]['lat'], self.V[g['venue']]['lon']))
                if d >= 2000:
                    add('travel_2000', t, side(opp) if not neutral else 'home', F['travel_2000']['value'], note=f'{d:.0f} mi')
            # time zones: 10:00 a.m. PT window penalizes West/Mountain teams (home or away)
            z = self.zone(t)
            if early:
                if z == 'P': add('early_west', t, side(opp), F['early_west']['value'], note=f'{k_pt:%I:%M %p} PT kickoff')
                if z == 'M': add('early_mountain', t, side(opp), F['early_mountain']['value'], note=f'{k_pt:%I:%M %p} PT kickoff')
            # night: only when the venue is west of the team's home zone
            if night and self.venue_zone_offset(g['venue'], g['kick']) < self.team_offset(t, g['kick']) - 0.5:
                fid = {'E': 'night_east', 'C': 'night_central', 'M': 'night_mountain'}.get(z)
                if fid: add(fid, t, side(opp), F[fid]['value'], note=f'{k_et:%I:%M %p} ET kickoff, venue west of home zone')
            if last and not now_home:
                far = lambda x: abs(self.venue_zone_offset(x['venue'], x['kick']) - self.team_offset(t, x['kick'])) >= 2
                if far(g) and not self.is_home(last, t) and far(last):
                    add('second_trip_2tz', t, 'home', F['second_trip_2tz']['value'])
            p3 = self.prev_games(t, g)[-3:]
            if t == A and not neutral and not now_home and len(p3) == 3 and sum(not self.is_home(x, t) for x in p3) >= 2:
                add('third_away_in_four', t, 'home', F['third_away_in_four']['value'])
        if g.get('playoff') and not neutral:
            # home team had a playoff bye if it has not yet played a postseason game
            prior_ps = [x for x in self.prev_games(H, g) if x.get('playoff')]
            if not prior_ps:
                add('playoff_bye', H, 'home', F['playoff_bye']['value'], note='home team first playoff game (bye)')
        if not neutral:
            pv = self.pair_value(H, A)
            if pv: add('regional_pairs', A, 'away', pv)
        rec = self.records_before(g)
        aH, aA = self.playoff_alive(H, rec), self.playoff_alive(A, rec)
        if aH != aA and not g.get('playoff'):
            alive = H if aH else A
            add('playoff_stakes', alive, side(alive), F['playoff_stakes']['value'],
                note=f'{alive} still has playoff chances; {other[alive]} is mathematically out (win-out vs 7 conference teams already ahead)')
        wx = None
        if use_weather:
            wx = self.weather(g)
            indoor = bool(wx and wx.get('indoor')) or self.indoor(g['venue'])
            T = None if (not wx or indoor) else wx['temp_f']
            if T is not None:
                warm, cdome = self.th['warm_teams'], self.th['cold_dome_teams']
                if A in warm and T <= 35:
                    pts = 1.75 if T <= 10 else 1.25 if T <= 15 else 1.00 if T <= 20 else 0.75 if T <= 25 else 0.50 if T <= 30 else 0.25
                    add('warm_to_cold', A, 'home', pts=pts, note=f'{T:.0f}F')
                if A in cdome and T <= 30:
                    pts = 0.75 if T <= 10 else 0.50 if T <= 20 else 0.25
                    add('cold_dome_to_cold', A, 'home', pts=pts, note=f'{T:.0f}F')
                pr = wx.get('precip_mm_h') or 0
                if pr >= 2.5: add('hard_rain', A, 'away', pts=F['hard_rain']['value'], note=f'{pr:.1f} mm/h')
                elif pr >= 0.5: add('rain', A, 'away', pts=F['rain']['value'], note=f'{pr:.1f} mm/h')
            # QB W-factors: Josh Allen only (Rodgers is not on a 2026 roster)
            for team in (H, A):
                qb = starters.get(team)
                if qb == 'Josh Allen':
                    dome = indoor
                    hot = T is not None and T >= self.th['qb_w_hot_f']
                    cold = T is not None and T <= self.th['qb_w_cold_f']
                    if dome or hot:
                        add('qb_w_allen', team, side(team), 1, note='Allen +1 (dome)' if dome else f'Allen +1 (hot, {T:.0f}F)')
                    elif cold:
                        add('qb_w_allen', team, side(other[team]), 1, note=f'Allen -1 (cold, {T:.0f}F)')
        home_pts = sum(i['pts'] if i['benefits'] == 'home' else -i['pts'] for i in items)
        return dict(game=f"{A} at {H}", id=gid, kickoff_pt=g['kick'].astimezone(PT).strftime('%a %b %d %I:%M %p PT'),
                    neutral=neutral, items=items, home_pts=round(home_pts, 3), weather=wx)


if __name__ == '__main__':
    import sys
    S = Situational()
    for gid in sys.argv[1:]:
        print(json.dumps(S.game_factors(gid), indent=1, default=str))
