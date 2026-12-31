"""Fair win, cover, and over probabilities from our implied numbers.

NFL margins bunch on key numbers, so a normal curve is a poor default.
When the exchange lists a ladder, that ladder is the market distribution.
Our fair survival is the market survival shifted by the gap between the
sportsbook number and our number:

    fair P(home by > k) = market P(home by > k + (market_margin - our_margin))

Totals use the same shift on the over ladder. Queries past the last rung
are extrapolated from the end slope and clamped. A labeled normal fallback
is used only when the ladder has fewer than three usable rungs.
"""

from __future__ import annotations

import math

DEFAULT_MARGIN_SD = 13.5
DEFAULT_TOTAL_SD = 10.0
MIN_LADDER_RUNGS = 3
PROB_FLOOR = 0.01
PROB_CEILING = 0.99

LADDER_SHIFT = "ladder_shift"
NORMAL_FALLBACK = "normal_fallback"


def _clamp_prob(value):
    return max(PROB_FLOOR, min(PROB_CEILING, float(value)))


def _norm_sf(z):
    """P(Z > z) for a standard normal."""
    return 0.5 * (1.0 - math.erf(float(z) / math.sqrt(2.0)))


def normal_margin_sf(threshold, mean, sd=DEFAULT_MARGIN_SD):
    """P(margin > threshold) under Normal(mean, sd)."""
    if sd is None or float(sd) <= 0:
        raise ValueError("standard deviation must be positive")
    return _clamp_prob(_norm_sf((float(threshold) - float(mean)) / float(sd)))


def _sorted_rungs(rungs):
    cleaned = []
    for threshold, prob in rungs or []:
        if threshold is None or prob is None:
            continue
        cleaned.append((float(threshold), float(prob)))
    cleaned.sort(key=lambda item: item[0])
    deduped = []
    for threshold, prob in cleaned:
        if deduped and abs(deduped[-1][0] - threshold) < 1e-9:
            deduped[-1] = (threshold, prob)
        else:
            deduped.append((threshold, prob))
    return deduped


def interpolate_survival(rungs, threshold):
    """Read P(X > threshold) off a survival ladder.

    Inside the ladder the value is linear in the threshold. Past either end
    the last slope is continued and the probability is clamped to (0.01, 0.99).
    Returns (probability, extrapolated).
    """
    points = _sorted_rungs(rungs)
    if not points:
        return None, False
    k = float(threshold)
    if len(points) == 1:
        return _clamp_prob(points[0][1]), abs(k - points[0][0]) > 1e-9
    if k <= points[0][0]:
        left, right = points[0], points[1]
        extrapolated = k < points[0][0] - 1e-12
    elif k >= points[-1][0]:
        left, right = points[-2], points[-1]
        extrapolated = k > points[-1][0] + 1e-12
    else:
        extrapolated = False
        left = right = None
        for index in range(len(points) - 1):
            if points[index][0] <= k <= points[index + 1][0]:
                left, right = points[index], points[index + 1]
                break
        if left is None:
            return None, False
    span = right[0] - left[0]
    if abs(span) < 1e-12:
        value = left[1]
    else:
        weight = (k - left[0]) / span
        value = left[1] + weight * (right[1] - left[1])
    return _clamp_prob(value), extrapolated


def ladder_is_usable(rungs, minimum=MIN_LADDER_RUNGS):
    return len(_sorted_rungs(rungs)) >= minimum


def fair_from_ladder(rungs, threshold, shift):
    """Shift the market survival by `shift` and read it at `threshold`."""
    market_p, extrapolated = interpolate_survival(rungs, float(threshold) + float(shift))
    if market_p is None:
        return None
    return {
        "fair": round(market_p, 4),
        "method": LADDER_SHIFT,
        "shift": round(float(shift), 4),
        "market_threshold": round(float(threshold) + float(shift), 4),
        "extrapolated": extrapolated,
        "ladder_rungs": len(_sorted_rungs(rungs)),
    }


def fair_from_normal(threshold, mean, sd, kind):
    fair = normal_margin_sf(threshold, mean, sd)
    return {
        "fair": round(fair, 4),
        "method": NORMAL_FALLBACK,
        "fallback": NORMAL_FALLBACK,
        "normal_sd": float(sd),
        "normal_mean": float(mean),
        "normal_kind": kind,
        "note": (
            f"Ladder thinner than {MIN_LADDER_RUNGS} rungs; "
            f"fair uses Normal(mean={float(mean):.2f}, sd={float(sd):.2f})."
        ),
    }


def fair_home_exceeds(rungs, threshold, market_margin, our_margin, margin_sd=DEFAULT_MARGIN_SD):
    """Fair P(home margin > threshold). Ladder shift, else labeled normal."""
    if our_margin is None:
        return None
    if market_margin is not None and ladder_is_usable(rungs):
        shift = float(market_margin) - float(our_margin)
        result = fair_from_ladder(rungs, threshold, shift)
        if result is not None:
            return result
    return fair_from_normal(threshold, float(our_margin), margin_sd, "margin")


def fair_over(rungs, threshold, market_total, our_total, total_sd=DEFAULT_TOTAL_SD):
    """Fair P(total > threshold). Ladder shift, else labeled normal."""
    if our_total is None:
        return None
    if market_total is not None and ladder_is_usable(rungs):
        shift = float(market_total) - float(our_total)
        result = fair_from_ladder(rungs, threshold, shift)
        if result is not None:
            return result
    return fair_from_normal(threshold, float(our_total), total_sd, "total")


def fair_home_win(spread_rungs, moneyline_home_mid, market_margin, our_margin,
                  margin_sd=DEFAULT_MARGIN_SD):
    """Fair P(home wins). Prefer the spread ladder at k=0; else shift the moneyline mid."""
    if our_margin is None:
        return None
    if market_margin is not None and ladder_is_usable(spread_rungs):
        result = fair_home_exceeds(
            spread_rungs, 0.0, market_margin, our_margin, margin_sd=margin_sd
        )
        if result is not None:
            result = dict(result)
            result["moneyline_source"] = "spread_ladder"
            return result
    if moneyline_home_mid is not None and market_margin is not None:
        # No usable ladder: treat the moneyline as P(home by > 0) and shift
        # that one point with a normal tail of the given SD.
        shift = float(market_margin) - float(our_margin)
        market_p = float(moneyline_home_mid)
        # Convert the market moneyline into an implied normal mean, then
        # reprice at our mean. This stays labeled as the thin-ladder fallback.
        implied_market_mean = _implied_mean_from_win_prob(market_p, margin_sd)
        our_fair = normal_margin_sf(0.0, implied_market_mean - shift, margin_sd)
        return {
            "fair": round(our_fair, 4),
            "method": NORMAL_FALLBACK,
            "fallback": NORMAL_FALLBACK,
            "normal_sd": float(margin_sd),
            "shift": round(shift, 4),
            "moneyline_source": "moneyline_mid",
            "note": (
                f"Spread ladder thinner than {MIN_LADDER_RUNGS} rungs; "
                f"moneyline fair uses Normal(sd={float(margin_sd):.2f}) around the shifted market price."
            ),
        }
    return fair_from_normal(0.0, float(our_margin), margin_sd, "margin")


def _implied_mean_from_win_prob(prob, sd):
    """Mean margin whose Normal win probability matches `prob`. Ties ignored."""
    p = min(PROB_CEILING, max(PROB_FLOOR, float(prob)))
    # binary search on mean in [-40, 40]
    low, high = -40.0, 40.0
    for _ in range(60):
        mid = (low + high) / 2.0
        # margin ~ N(mean, sd), P(margin > 0) = Φ(mean/sd)
        win = 0.5 * (1.0 + math.erf((mid / float(sd)) / math.sqrt(2.0)))
        if win < p:
            low = mid
        else:
            high = mid
    return (low + high) / 2.0
