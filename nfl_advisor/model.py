"""Adopted Dec 6 ratings fit.

Ridge on margins capped at 24. Quarterback effects come out before the fit
and the current starter is added back. Preseason win-total prior. Home edge
is a 1.5 prior shrunk with 48 pseudo-games. Situational points are capped at
±3. Totals shade is walk-forward from prior weeks only.
"""

from __future__ import annotations

import math

import numpy as np

from nfl_advisor.errors import OpsError

HOME_PRIOR = 1.5
HOME_PRIOR_N = 48
SITUATIONAL_CAP = 3.0
MARGIN_CAP = 24
RIDGE_LAMBDA = 6.0
PTS_PER_WIN = 2.1
SHADE_START_WEEK = 3
# fit.py writes the table and adopted.py sets this name, which is not in qvals.json.
TRUBISKY = ("Mitchell Trubisky", -2.0)

WIN_TOTALS = {
    "LAR": 11.5, "BAL": 11.5, "BUF": 10.5, "SEA": 10.5, "DET": 10.5, "PHI": 10.5,
    "KC": 10.5, "SF": 10.5, "NE": 10.5, "GB": 9.5, "HOU": 9.5, "DEN": 9.5,
    "LAC": 9.5, "CHI": 9.5, "CIN": 9.5, "DAL": 9.5, "JAX": 8.5, "TB": 8.5,
    "PIT": 8.5, "MIN": 8.5, "NYG": 7.5, "NO": 7.5, "CAR": 7.5, "WSH": 7.5,
    "IND": 7.5, "TEN": 6.5, "ATL": 6.5, "CLE": 6.5, "LV": 5.5, "NYJ": 5.5,
    "ARI": 4.5, "MIA": 4.5,
}


def cap_sit(home_pts, cap=SITUATIONAL_CAP):
    return max(-cap, min(cap, home_pts))


def capped_scores(game, cap=MARGIN_CAP):
    hs, away = int(game["hs"]), int(game["as_"])
    margin = hs - away
    if abs(margin) > cap:
        share = (abs(margin) - cap) / 2
        if margin > 0:
            hs -= share
            away += share
        else:
            hs += share
            away -= share
    return hs, away


def qb_table(raw):
    table = dict(raw)
    name, value = TRUBISKY
    table.setdefault(name, value)
    if "DEFAULT" not in table:
        raise OpsError("quarterback table has no DEFAULT value")
    return table


def team_order(teams):
    names = list(teams)
    if set(names) != set(WIN_TOTALS):
        raise OpsError(f"team list does not match the win-total prior: {set(names) ^ set(WIN_TOTALS)}")
    ordered = sorted(names)
    return ordered, {team: i for i, team in enumerate(ordered)}


def attempts(stat):
    if not stat or "/" not in str(stat):
        return 0
    return int(str(stat).split("/")[1])


def qbv(box, qvals, gid, abbr):
    passers = box[str(gid)][abbr]
    total = sum(attempts(pair[1]) for pair in passers) or 1
    return sum(attempts(pair[1]) * qvals.get(pair[0], qvals["DEFAULT"]) for pair in passers) / total


def prior_exqb(games, box, qvals, teams):
    """Preseason win totals at 2.1 points per win, net of the Week 1 starter, then centered."""
    ordered, _ = team_order(teams)
    mean_wins = float(np.mean([WIN_TOTALS[t] for t in ordered]))
    prior_total = {t: PTS_PER_WIN * (WIN_TOTALS[t] - mean_wins) for t in ordered}
    week1 = {}
    for game in sorted(games, key=lambda g: g["date"]):
        if int(game["week"]) != 1:
            continue
        for abbr in (game["home"], game["away"]):
            if abbr in week1:
                continue
            passers = box[str(game["id"])][abbr]
            week1[abbr] = max(passers, key=lambda pair: attempts(pair[1]))[0]
    missing = [t for t in ordered if t not in week1]
    if missing:
        raise OpsError(f"no Week 1 passer for {missing}")
    raw = {t: prior_total[t] - qvals.get(week1[t], qvals["DEFAULT"]) for t in ordered}
    center = float(np.mean(list(raw.values())))
    return {t: value - center for t, value in raw.items()}


def fit_base_home(games, box, factors, qvals, prior, teams, cap=SITUATIONAL_CAP,
                  home_prior=HOME_PRIOR, home_prior_n=HOME_PRIOR_N, lam=RIDGE_LAMBDA):
    """Joint ridge fit. home_prior_n=0 leaves the home edge unshrunk."""
    ordered, index = team_order(teams)
    n = len(ordered)
    width = 2 + 2 * n
    design, target = [], []
    for game in games:
        hs, away_score = capped_scores(game)
        home_i, away_i = index[game["home"]], index[game["away"]]
        if str(game["id"]) not in factors:
            raise OpsError(f"no situational factor row for {game['id']}")
        fixed = cap_sit(factors[str(game["id"])]["home_pts"], cap)
        bcol = 0.0 if game.get("neutral") else 0.5
        for side, opp, score, sign, abbr in (
            (home_i, away_i, hs, 1, game["home"]),
            (away_i, home_i, away_score, -1, game["away"]),
        ):
            row = np.zeros(width)
            row[0] = 1
            row[1 + side] = 1
            row[1 + n + opp] = -1
            row[-1] = sign * bcol
            design.append(row)
            target.append(score - qbv(box, qvals, game["id"], abbr) - sign * fixed / 2)
    penalty, penalty_target = [], []
    for i, team in enumerate(ordered):
        for col in (1 + i, 1 + n + i):
            row = np.zeros(width)
            row[col] = math.sqrt(lam)
            penalty.append(row)
            penalty_target.append(math.sqrt(lam) * prior[team] / 2)
    for sl in (slice(1, 1 + n), slice(1 + n, 1 + 2 * n)):
        row = np.zeros(width)
        row[sl] = 1e3
        penalty.append(row)
        penalty_target.append(0.0)
    if home_prior_n:
        weight = 0.5 * home_prior_n
        row = np.zeros(width)
        row[-1] = math.sqrt(weight)
        penalty.append(row)
        penalty_target.append(math.sqrt(weight) * home_prior)
    solution = np.linalg.lstsq(
        np.vstack([np.array(design), penalty]),
        np.concatenate([target, penalty_target]),
        rcond=None,
    )[0]
    league = float(np.mean([score for game in games for score in (game["hs"], game["as_"])]))
    latest = {}
    for game in games:
        for team in (game["home"], game["away"]):
            latest[team] = qbv(box, qvals, game["id"], team)
    mean_q = float(np.mean([latest.get(team, 0.0) for team in ordered]))
    return {
        "mu": solution[0],
        "o": solution[1:1 + n],
        "d": solution[1 + n:1 + 2 * n],
        "base": float(solution[-1]),
        "L": league,
        "mq": mean_q,
        "n_train": len(games),
        "teams": ordered,
    }


def predict_total(fit, game, box, qvals, index):
    home, away = index[game["home"]], index[game["away"]]
    qh = qbv(box, qvals, game["id"], game["home"])
    qa = qbv(box, qvals, game["id"], game["away"])
    return (
        2 * fit["L"]
        + (fit["o"][home] + qh - fit["mq"])
        - fit["d"][away]
        + (fit["o"][away] + qa - fit["mq"])
        - fit["d"][home]
    )


def walkforward_shade(games, box, factors, qvals, prior, teams, through_week,
                      cap=SITUATIONAL_CAP, home_prior=HOME_PRIOR, home_prior_n=HOME_PRIOR_N):
    """Shade = mean(raw total − actual) on weeks SHADE_START_WEEK..through_week.

    Each week is predicted from a fit that uses only earlier weeks.
    shaded_total = raw_total − shade.
    """
    history = []
    by_week = []
    for week in range(SHADE_START_WEEK, int(through_week) + 1):
        train = [g for g in games if int(g["week"]) < week]
        test = [g for g in games if int(g["week"]) == week]
        if not train or not test:
            continue
        fit = fit_base_home(
            train, box, factors, qvals, prior, teams,
            cap=cap, home_prior=home_prior, home_prior_n=home_prior_n,
        )
        _, index = team_order(teams)
        residuals = []
        for game in test:
            residual = predict_total(fit, game, box, qvals, index) - (game["hs"] + game["as_"])
            history.append(residual)
            residuals.append(residual)
        by_week.append({
            "week": week,
            "n": len(residuals),
            "week_mean": round(float(np.mean(residuals)), 3),
            "shade_after": round(float(np.mean(history)), 3),
        })
    shade = float(np.mean(history)) if history else 0.0
    return shade, {"n": len(history), "through_week": int(through_week), "by_week": by_week, "shade": round(shade, 3)}


def starters_from_ratings(ratings):
    out = {}
    for team in ratings["teams"]:
        out[team["abbr"]] = team["starting_qb"]
    return out


def publish_teams(fit, qvals, starters):
    """Centered offense (param + current starter) plus centered defense."""
    ordered = fit["teams"]
    missing = [team for team in ordered if starters.get(team) not in qvals]
    if missing:
        raise OpsError(f"current starter is not in the quarterback table: {missing}")
    current = np.array([qvals[starters[team]] for team in ordered])
    offense = fit["o"] + current
    offense = offense - offense.mean()
    defense = fit["d"] - fit["d"].mean()
    overall = offense + defense
    rows = []
    for i, team in enumerate(ordered):
        rows.append({
            "abbr": team,
            "starting_qb": starters[team],
            "qb_fit_value": qvals[starters[team]],
            "overall": float(overall[i]),
            "offense": float(offense[i]),
            "defense": float(defense[i]),
            "overall_rounded": round(float(overall[i]), 1),
            "offense_rounded": round(float(offense[i]), 1),
            "defense_rounded": round(float(defense[i]), 1),
        })
    rows.sort(key=lambda row: -row["overall"])
    return rows


def rerate(games, box, factors, qvals, teams, starters, through_week=None,
           home_prior=HOME_PRIOR, home_prior_n=HOME_PRIOR_N):
    from nfl_advisor.games import require_boxes

    require_boxes(games, box)
    if through_week is None:
        through_week = max(int(g["week"]) for g in games)
    prior = prior_exqb(games, box, qvals, teams)
    fit = fit_base_home(
        games, box, factors, qvals, prior, teams,
        home_prior=home_prior, home_prior_n=home_prior_n,
    )
    shade, detail = walkforward_shade(
        games, box, factors, qvals, prior, teams, through_week,
        home_prior=home_prior, home_prior_n=home_prior_n,
    )
    return {
        "n_games": len(games),
        "game_ids": sorted(str(g["id"]) for g in games),
        "neutral_games": sum(1 for g in games if g.get("neutral")),
        "base_home": round(fit["base"], 3),
        "base_home_unrounded": fit["base"],
        "situational_cap": SITUATIONAL_CAP,
        "home_prior": {"center": home_prior, "pseudo_games": home_prior_n},
        "league_avg_ppg": round(fit["L"], 2),
        "league_avg_ppg_unrounded": fit["L"],
        "totals_shade": {
            "pts": round(shade, 2),
            "pts_unrounded": shade,
            "n": detail["n"],
            "through_week": detail["through_week"],
            "by_week": detail["by_week"],
            "how": "walk-forward prior weeks only; shaded_total = raw_total - shade",
        },
        "teams": publish_teams(fit, qvals, starters),
        "method": "adopted_dec6_home_edge",
    }
