"""Difficulty model: designed curve, bot formula v0 and their comparison.

Pure functions, no Streamlit and no database. Three sources stay separate:
  Designed  from the design rules and the JSON tag
  Bot       from the level JSON and the solver; never reads the tag
  Player    reserved for Play Log data, see player_difficulty()
"""
import hashlib
import json
import math
import random

from sim import Level, canonical

LEVELS = range(1, 51)
TAGS = ("Easy", "Hard", "SuperHard")
MECHANICS = ("arrow", "layer", "ice", "magic", "keylock")
GROUPS = {"S": "Cấu trúc", "G": "Logic", "M": "Mechanic", "T": "Áp lực thời gian"}
FLAG_MARGIN = 5  # rank points past the uncertainty band before a level is flagged

# Provisional rules of the designed curve. No level has a hand-typed score.
CURVE_V2 = dict(
    trend_start=20, trend_end=50, trend_power=1.25,
    valley_big=10, valley_hard=0, ramp_step=4, ramp_cap=25,
    main_peaks=[14, 24, 49], bumps=[6],
    peak_main=40, peak_superhard=35, peak_hard=15, peak_bump=12,
)
# Every number here is an assumption until Play Log data can calibrate it.
FORMULA_V0 = dict(
    weights=dict(S=25, G=25, M=25, T=25),
    mechanics=dict.fromkeys(MECHANICS, 1),
    seconds_per_move=2.5,
    ref_exits=24, ref_density=0.92, ref_colors=9, ref_detour=3,
)


def gameplay_fingerprint(data):
    """Identify a level version by what changes play; a new tag or note is not a new version."""
    parts = {k: data.get(k) for k in ("board", "blocks", "doors", "timeLimit")}
    return hashlib.sha256(json.dumps(parts, sort_keys=True).encode()).hexdigest()[:12]


def curve_errors(params):
    """Reasons why the curve parameters cannot be used."""
    errors = [k for k, v in params.items() if k not in ("main_peaks", "bumps")
              and not (isinstance(v, (int, float)) and math.isfinite(v) and v >= 0)]
    if set(params) != set(CURVE_V2):
        errors.append("thiếu hoặc thừa tham số")
    return errors


def designed_curve(tags, params=CURVE_V2):
    """Scores for levels 1-50. tags: {level: JSON tag}; a level without a tag counts as Easy."""
    p, scores, since, valley = params, {}, 0, params["valley_big"]
    for n in LEVELS:
        trend = p["trend_start"] + (p["trend_end"] - p["trend_start"]) * ((n - 1) / 49) ** p["trend_power"]
        tag = tags.get(n)
        if n in p["main_peaks"]:
            lift, after = p["peak_main"], p["valley_big"]
        elif tag == "SuperHard":
            lift, after = p["peak_superhard"], p["valley_big"]
        elif tag == "Hard":
            lift, after = p["peak_hard"], p["valley_hard"]
        elif n in p["bumps"]:
            lift, after = p["peak_bump"], p["valley_big"]
        else:
            scores[n] = trend - valley + min(p["ramp_cap"], p["ramp_step"] * since)
            since += 1
            continue
        scores[n], since, valley = trend + lift, 0, after
    return {n: round(min(100, max(0, s))) for n, s in scores.items()}


def level_facts(data):
    """Everything the formula needs from the level JSON alone."""
    level = Level(data)
    state = canonical(level.init)
    blocks, doors = data["blocks"], data["doors"]
    stuck = 0
    for i in range(len(blocks)):
        if not level.movable(i, state):
            stuck += 1
            continue
        reach = set(level.reachable(i, state, level.occupancy(i, state)))
        if not reach - {state[0][i][1]} and not level.exit_options(i, state):
            stuck += 1
    playable = level.W * level.H - len(level.blocked)
    return dict(
        tag=data.get("difficulty"), time_limit=level.time_limit, blocks=len(blocks),
        exits=len(blocks) + sum(bool(b.get("hasLayer")) for b in blocks),
        density=sum(len(b["cells"]) for b in blocks) / playable,
        colors=len({b["color"] for b in blocks} | {b["innerColor"] for b in blocks if b.get("hasLayer")}),
        stuck=stuck / len(blocks),
        mechanics=dict(
            arrow=sum(b.get("arrowAxis", "Free") != "Free" for b in blocks),
            layer=sum(bool(b.get("hasLayer")) for b in blocks),
            ice=sum(x.get("iceCount", 0) > 0 for x in blocks + doors),
            magic=sum(bool(x.get("isMagic")) for x in blocks + doors),
            keylock=sum(bool(b.get("isKey")) or b.get("lockId", 0) > 0 for b in blocks),
        ),
    )


def move_bounds(results, exits):
    """Tightest (lower, upper) over solver results of one level version. upper is None if unsolved."""
    lower, upper = exits, None
    for r in results:
        for key in ("moves_lower", "min_moves"):
            if r.get(key) is not None:
                lower = max(lower, int(r[key]))
        if r.get("solution_moves") is not None:
            upper = int(r["solution_moves"]) if upper is None else min(upper, int(r["solution_moves"]))
    return lower, upper


def breakdown(facts, moves, params=FORMULA_V0):
    """Four 0-1 groups and the 0-100 score for one move count."""
    clamp = lambda x: min(1.0, max(0.0, x))
    detour = max(0, moves - facts["exits"]) / facts["exits"]
    weight = params["mechanics"]
    top3 = sum(sorted(weight.values())[-3:])
    parts = dict(
        S=(clamp(facts["exits"] / params["ref_exits"]) + clamp(facts["density"] / params["ref_density"])
           + clamp(facts["colors"] / params["ref_colors"])) / 3,
        G=(clamp(math.log1p(detour) / math.log1p(params["ref_detour"])) + facts["stuck"]) / 2,
        M=clamp(sum(weight[k] for k in MECHANICS if facts["mechanics"][k]) / top3) if top3 else 0.0,
        T=clamp(moves * params["seconds_per_move"] / facts["time_limit"]),
    )
    total = sum(params["weights"].values())
    parts["score"] = 100 * sum(params["weights"][k] * parts[k] for k in GROUPS) / total
    return parts


def formula_errors(params):
    """Reasons why the formula parameters cannot be used."""
    errors = []
    numbers = [*params["weights"].values(), *params["mechanics"].values()]
    if any(not math.isfinite(x) or x < 0 for x in numbers):
        errors.append("Trọng số phải từ 0 trở lên.")
    if sum(params["weights"].values()) <= 0:
        errors.append("Cần ít nhất một nhóm có trọng số lớn hơn 0.")
    if any(params[k] <= 0 for k in ("seconds_per_move", "ref_exits", "ref_density", "ref_colors", "ref_detour")):
        errors.append("Số giây mỗi nước và các mốc chia thang phải lớn hơn 0.")
    return errors


def ranks(scores):
    """{level: score} -> {level: 0-100 rank among the scored levels}. Ties share a rank."""
    known = {n: s for n, s in scores.items() if s is not None}
    if len(known) < 2:
        return dict.fromkeys(known, 50.0)
    values = list(known.values())
    return {n: 100 * (sum(v < s for v in values) + (values.count(s) - 1) / 2) / (len(values) - 1)
            for n, s in known.items()}


def rank_among(score, values):
    """0-100 position of a score that is not itself part of values."""
    values = list(values)
    return 100 * (sum(v < score for v in values) + values.count(score) / 2) / len(values)


def rank_bands(facts, bounds, params=FORMULA_V0, samples=500, seed=7):
    """80% rank interval when weights, move counts and seconds per move are all uncertain."""
    if len(facts) < 2:
        return {}
    rng = random.Random(seed)
    seen = {n: [] for n in facts}

    def shares(keys):
        raw = {k: rng.gammavariate(1, 1) for k in keys}
        return {k: v / sum(raw.values()) for k, v in raw.items()}

    for _ in range(samples):
        trial = dict(params, weights=shares(GROUPS), mechanics=shares(MECHANICS),
                     seconds_per_move=rng.uniform(2, 4))
        scores = {n: breakdown(f, rng.uniform(*bounds[n]), trial)["score"] for n, f in facts.items()}
        for n, r in ranks(scores).items():
            seen[n].append(r)
    return {n: (sorted(v)[samples // 10], sorted(v)[9 * samples // 10]) for n, v in seen.items()}


def mismatch(designed_rank, band):
    """Text for a level whose designed rank is clearly outside the bot's uncertainty band."""
    if designed_rank is None or band is None:
        return ""
    if designed_rank < band[0] - FLAG_MARGIN:
        return "Bot thấy khó hơn thiết kế"
    if designed_rank > band[1] + FLAG_MARGIN:
        return "Bot thấy dễ hơn thiết kế"
    return ""


def player_difficulty():
    """Third source. Returns {level: score}; stays empty until real Play Log data is imported."""
    return {}
