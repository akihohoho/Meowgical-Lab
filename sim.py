#!/usr/bin/env python3
"""Meowgical Blocks simulator. Door pos = first non-playable opening cell.
Exact minimum only under this discrete drag model. Time and player profiles are proxies.
Solution path: [zero-based block index, zero-based door index or null, [x,y]].
"""
import json, sys, os, random, heapq, glob, csv, itertools, time
import hashlib
from pathlib import Path
from collections import Counter
from functools import lru_cache

DIRS = {"Down": (0, -1), "Up": (0, 1), "Left": (-1, 0), "Right": (1, 0)}
RESULT_VERSION = "unity-v2"
REFERENCE_REPLAYS = Path(__file__).with_name("verified_replays.json")


def level_fingerprint(data):
    payload = json.dumps(data, sort_keys=True, separators=(",", ":")).encode()
    return hashlib.sha256(payload).hexdigest()

STEP = [(1, 0), (-1, 0), (0, 1), (0, -1)]


class Level:
    def __init__(self, data, rules="unity"):
        self.rules = rules
        self.name = data.get("name", "?")
        self.time_limit = data.get("timeLimit", 120)
        self.W = data["board"]["width"]
        self.H = data["board"]["height"]
        self.blocked = {(c["x"], c["y"]) for c in data["board"].get("blocked", [])}
        self.blocks = data["blocks"]
        self.doors = data["doors"]
        n = len(self.blocks)
        self.rel = [[(c["x"], c["y"]) for c in b["cells"]] for b in self.blocks]
        self.axis = [b.get("arrowAxis", "Free") for b in self.blocks]
        self.magic = [bool(b.get("isMagic")) for b in self.blocks]
        self.key = [int(b.get("keyId", 0)) for b in self.blocks]
        self.lockid = [int(b.get("lockId", 0)) for b in self.blocks]
        self.color0 = [b["color"] for b in self.blocks]
        self.inner = [b.get("innerColor", b["color"]) for b in self.blocks]
        init_pos = [(b["pos"]["x"], b["pos"]["y"]) for b in self.blocks]
        # state: (alive, pos, curColor, hasLayer, ice, lock) per block + door ice tuple
        blk = tuple(
            (True, init_pos[i], self.color0[i], bool(self.blocks[i].get("hasLayer")),
             int(self.blocks[i].get("iceCount", 0)), (
                 max(1, self.key.count(self.lockid[i])) if rules == "unity" and self.lockid[i] > 0
                 else int(self.blocks[i].get("lockCount", 0)) if rules == "level-tool" else 0
             ))
            for i in range(n))
        dice = tuple(int(d.get("iceCount", 0)) for d in self.doors)
        self.init = (blk, dice)
        # cua: truc va khoang
        self.dspan = []
        self.slots = {}
        self.stands = []
        self.steps = []
        for d in self.doors:
            dx, dy = DIRS[d["direction"]]
            if dx == 0:  # Up/Down: cua nam tren truc x
                lo = d["pos"]["x"]; self.dspan.append(("x", lo, lo + d["length"] - 1))
            else:
                lo = d["pos"]["y"]; self.dspan.append(("y", lo, lo + d["length"] - 1))

        for d, door in enumerate(self.doors):
            axis, lo, hi = self.dspan[d]
            for cross in range(lo, hi + 1):
                p = (cross, door["pos"]["y"]) if axis == "x" else (door["pos"]["x"], cross)
                self.slots.setdefault(p, d)
        for i, axis in enumerate(self.axis):
            steps = tuple((dx, dy) for dx, dy in STEP
                          if (axis != "Horizontal" or not dy) and (axis != "Vertical" or not dx))
            self.steps.append(steps)
            offsets = self.rel[i]
            stands = {}
            for x in range(-min(a for a, _ in offsets), self.W - max(a for a, _ in offsets)):
                for y in range(-min(b for _, b in offsets), self.H - max(b for _, b in offsets)):
                    cells = self.cells(i, (x, y))
                    if self.blocked.isdisjoint(cells):
                        stands[x, y] = self.mask(cells)
            self.stands.append(stands)
        self.routes = []
        for i in range(n):
            routes = {}
            for pos in self.stands[i]:
                for door in range(len(self.doors)):
                    if self.rules == "unity":
                        masks = self.door_contact_masks(i, door, pos)
                    else:
                        corridor = self.exit_corridor(i, door, pos)
                        masks = () if corridor is None else (self.mask(corridor),)
                    for mask in masks:
                        routes.setdefault(pos, []).append((door, mask))
            self.routes.append(routes)

    def mask(self, cells):
        return sum(1 << (x + y * self.W) for x, y in set(cells))

    def occupancy(self, i, st):
        mask = 0
        for j, b in enumerate(st[0]):
            if j != i and b[0]:
                mask |= self.stands[j][b[1]]
        return mask

    def cells(self, i, pos):
        return [(pos[0] + a, pos[1] + b) for a, b in self.rel[i]]

    def movable(self, i, st):
        alive, pos, col, lay, ice, lock = st[0][i]
        return alive and ice == 0 and lock == 0

    def reachable(self, i, st, others=None):
        start = st[0][i][1]
        if not self.movable(i, st):
            return {start}
        if others is None:
            others = self.occupancy(i, st)
        seen = {start}
        stack = [start]
        stands = self.stands[i]
        while stack:
            x, y = stack.pop()
            for dx, dy in self.steps[i]:
                q = x + dx, y + dy
                if q not in seen and q in stands and not stands[q] & others:
                    seen.add(q)
                    stack.append(q)
        return seen

    def can_pass(self, i, d, st):
        col = st[0][i][2]
        door = self.doors[d]
        if door["color"] != col or st[1][d] > 0:
            return False
        if self.magic[i] and not door.get("isMagic"):
            return False
        return True

    def exit_options(self, i, st, reach=None, others=None):
        if not self.movable(i, st):
            return []
        if others is None:
            others = self.occupancy(i, st)
        if reach is None:
            reach = self.reachable(i, st, others)
        return list(dict.fromkeys((d, p) for p in sorted(reach)
                                 for d, mask in self.routes[i].get(p, ())
                                 if not mask & others and self.can_pass(i, d, st)))

    def door_contact_masks(self, i, door_index, pos):
        axis, low, high = self.dspan[door_index]
        cross = 0 if axis == "x" else 1
        for dx, dy in self.steps[i]:
            cells = self.cells(i, (pos[0] + dx, pos[1] + dy))
            if any(not low <= cell[cross] <= high for cell in cells):
                continue
            inside = {q for q in cells
                      if 0 <= q[0] < self.W and 0 <= q[1] < self.H and q not in self.blocked}
            outside = set(cells) - inside
            if outside and all(self.slots.get(q) == door_index for q in outside):
                yield self.mask(inside)

    def exit_corridor(self, i, door_index, pos):
        door = self.doors[door_index]
        dx, dy = DIRS[door["direction"]]
        axis, low, high = self.dspan[door_index]
        cross = 0 if axis == "x" else 1
        forward = 1 - cross
        plane = door["pos"]["y" if dy else "x"]
        if (dx, dy) not in self.steps[i]:
            return None
        cells = self.cells(i, pos)
        if any(not low <= cell[cross] <= high for cell in cells):
            return None
        corridor = set()
        for cell in self.cells(i, pos):
            if not low <= cell[cross] <= high:
                return None
            x, y = cell[0] + dx, cell[1] + dy
            while 0 <= x < self.W and 0 <= y < self.H and (x, y) not in self.blocked:
                corridor.add((x, y))
                x, y = x + dx, y + dy
            if (x, y)[forward] != plane:
                return None
        return frozenset(corridor)

    def do_exit(self, i, d, p, st):
        blk = list(st[0])
        alive, pos, col, lay, ice, lock = blk[i]
        if lay:
            blk[i] = (True, p, self.inner[i], False, ice, lock)  # lo lop duoi, o lai
        else:
            blk[i] = (False, p, col, False, ice, lock)
        # dem bang / khoa
        for j, b in enumerate(blk):
            if j == i and not blk[i][0]:
                continue
            a2, p2, c2, l2, ic2, lk2 = b
            if a2:
                if ic2 > 0: ic2 -= 1
                if self.key[i] and not lay and self.lockid[j] == self.key[i] and lk2 > 0 and j != i:
                    lk2 -= 1
                blk[j] = (a2, p2, c2, l2, ic2, lk2)
        dice = tuple(max(0, v - 1) if v > 0 else 0 for v in st[1])
        return (tuple(blk), dice)

    def do_move(self, i, p, st):
        blk = list(st[0]); b = blk[i]
        blk[i] = (b[0], p, b[2], b[3], b[4], b[5])
        return (tuple(blk), st[1])

    def done(self, st):
        return not any(b[0] for b in st[0])

    def remaining(self, st):
        return sum(1 for b in st[0] if b[0])

    def all_exits(self, st):
        res = []
        for i in range(len(self.blocks)):
            if st[0][i][0]:
                for d, p in self.exit_options(i, st):
                    res.append((i, d, p))
        return res


def remaining_exits(st):
    return sum(1+int(b[3]) for b in st[0] if b[0])

def canonical(st):
    return (tuple(b if b[0] else (False,(0,0),"",False,0,0) for b in st[0]),st[1])

def actions(L,st):
    for i in range(len(L.blocks)):
        if not L.movable(i,st): continue
        others=L.occupancy(i,st)
        reach=L.reachable(i,st,others)
        for d,p in L.exit_options(i,st,reach,others):
            yield (i,d,p), canonical(L.do_exit(i,d,p,st))
        for p in sorted(reach):
            if p!=st[0][i][1]: yield (i,None,p), canonical(L.do_move(i,p,st))

def guide(L, st):
    occupied = [L.stands[i][block[1]] if block[0] else 0 for i, block in enumerate(st[0])]
    board = sum(occupied)
    nearest = []
    for i, (alive, pos, color, _, ice, lock) in enumerate(st[0]):
        if not alive or ice or lock:
            continue
        others = board ^ occupied[i]
        candidates = (
            abs(p[0] - pos[0]) + abs(p[1] - pos[1])
            + 3 * ((mask | L.stands[i][p]) & others).bit_count()
            for p, routes in L.routes[i].items() for d, mask in routes
            if L.can_pass(i, d, st)
            and (L.axis[i] != "Horizontal" or p[1] == pos[1])
            and (L.axis[i] != "Vertical" or p[0] == pos[0])
        )
        nearest.append(min(candidates, default=16))
    nearest.sort()
    return sum(cost / (1 << i) for i, cost in enumerate(nearest[:4]))


def forced_exits(L, st):
    """Apply every exit of a block without a layer left, as long as one is available.

    Such an exit never hurts under the game rules: the block leaves the board,
    ice and lock counters only go down, and no other block moves. Doing it at
    once therefore keeps every solution (and the shortest one) reachable, so
    the solver does not need to branch on it.
    """
    macro = []
    progress = True
    while progress:
        progress = False
        for i in range(len(L.blocks)):
            alive, pos, col, lay, ice, lock = st[0][i]
            if not alive or lay or not L.movable(i, st):
                continue
            options = L.exit_options(i, st)
            if options:
                d, p = options[0]
                macro.append((i, d, p))
                st = canonical(L.do_exit(i, d, p, st))
                progress = True
    return macro, st


def macro_actions(L, st):
    """Successors of a closed state: one free choice, then all forced exits."""
    for action, ns in actions(L, st):
        i, d, _ = action
        if d is not None and not st[0][i][3]:
            continue  # free exits are already applied by forced_exits
        forced, ns = forced_exits(L, ns)
        yield (action, *forced), ns


def blockers(L, st):
    """Blocks that stand on a cell some other movable block needs to reach a usable door."""
    alive = [b[0] for b in st[0]]
    occupied = [L.stands[i][b[1]] if b[0] else 0 for i, b in enumerate(st[0])]
    needed = 0
    for i, (a, pos, col, lay, ice, lock) in enumerate(st[0]):
        if not a:
            continue
        for p, routes in L.routes[i].items():
            for d, mask in routes:
                if L.can_pass(i, d, st):
                    needed |= mask | L.stands[i][p]
    return {j for j in range(len(st[0])) if alive[j] and occupied[j] & needed}


def solve(L, cap=60000, seconds=15):
    """Find a solution. Returns (moves, status, path).

    status: "exact"     shortest solution proven (A* with an admissible bound)
            "exhausted" every reachable board was tried: no solution exists
            "found"     a solution was found, but it may not be the shortest
            "search_limit" / "timeout": budget ran out, result unknown
    """
    deadline = time.monotonic() + seconds
    start_forced, start = forced_exits(L, canonical(L.init))
    if L.done(start):
        return len(start_forced), "exact", start_forced
    budget = [cap]

    exact_cap = max(1, int(cap * .45))
    result = astar(L, start, start_forced, exact_cap,
                   min(deadline, time.monotonic() + seconds * .45), budget)
    if result[1] in {"exact", "exhausted"}:
        return result
    for width in (30, 120, 400):
        if time.monotonic() >= deadline or budget[0] <= 0:
            break
        share = min(budget[0], max(1, cap // 6))
        beam = macro_beam(L, start, start_forced, share,
                          min(deadline, time.monotonic() + seconds * .15), width, budget)
        if beam[1] == "found":
            return beam
    if budget[0] > 0 and time.monotonic() < deadline:
        guided = astar(L, start, start_forced, budget[0], deadline, budget, weight=6)
        if guided[1] == "exact":
            return guided[0], "found", guided[2]
        if guided[1] == "found":
            return guided
    return None, ("timeout" if time.monotonic() >= deadline else "search_limit"), []


def astar(L, start, prefix, cap, deadline, budget, weight=0):
    """A* over closed states. weight=0: exact (cost + remaining exits).
    weight>0: greedy-leaning search that may return a longer solution."""
    serial = itertools.count()
    h0 = remaining_exits(start)
    heap = [(h0, 0, next(serial), start)]
    best = {start: 0}
    parent = {}
    expanded = 0
    while heap:
        _, g, _, st = heapq.heappop(heap)
        if best[st] != g:
            continue
        if L.done(st):
            path = []
            while st in parent:
                st, macro = parent[st]
                path[:0] = macro
            path = list(prefix) + path
            return len(path), ("exact" if weight == 0 else "found"), path
        if time.monotonic() >= deadline:
            return None, "timeout", []
        expanded += 1
        if weight:
            hot = blockers(L, st)
        for macro, ns in macro_actions(L, st):
            if weight and macro[0][1] is None and macro[0][0] not in hot and len(macro) == 1:
                continue  # sliding a block that is in nobody's way
            cost = g + len(macro)
            known = best.get(ns)
            if known is None:
                if len(best) >= cap or budget[0] <= 0:
                    return None, "search_limit", []
                budget[0] -= 1
            elif cost >= known:
                continue
            best[ns] = cost
            parent[ns] = st, macro
            h = remaining_exits(ns)
            rank = cost + h if not weight else cost + weight * h + guide(L, ns)
            heapq.heappush(heap, (rank, cost, next(serial), ns))
    if weight:
        return None, "search_limit", []
    return None, "exhausted", []


def macro_beam(L, start, prefix, cap, deadline, width, budget):
    frontier = [(start, ())]
    visited = {start}
    serial = itertools.count()
    while frontier:
        candidates = []
        for st, path in frontier:
            hot = blockers(L, st)
            for macro, ns in macro_actions(L, st):
                if time.monotonic() >= deadline:
                    return None, "timeout", []
                if macro[0][1] is None and macro[0][0] not in hot and len(macro) == 1:
                    continue
                if ns in visited:
                    continue
                next_path = path + macro
                if L.done(ns):
                    full = list(prefix) + list(next_path)
                    return len(full), "found", full
                if len(visited) >= cap or budget[0] <= 0:
                    return None, "search_limit", []
                visited.add(ns)
                budget[0] -= 1
                rank = 22 * remaining_exits(ns) + guide(L, ns) + .16 * len(next_path)
                candidates.append((rank, next(serial), ns, next_path))
        frontier = [(st, path) for _, _, st, path in heapq.nsmallest(width, candidates)]
    return None, "search_limit", []


def replay(L, path):
    state = canonical(L.init)
    for step, (i, d, pos) in enumerate(path, start=1):
        action = i, d, tuple(pos)
        next_state = next((ns for act, ns in actions(L, state) if act == action), None)
        if next_state is None:
            raise ValueError(f"Illegal replay move {step}: {action}")
        state = next_state
    if not L.done(state):
        raise ValueError("Replay does not clear the board")
    return state


def adapt_replay(L, path, width=50):
    """Keep the historical block order while adjusting door contact positions."""
    beam = [(0, canonical(L.init), ())]
    for block, door, pos in path:
        pos = tuple(pos)
        candidates = {}
        for cost, state, prefix in beam:
            if door is None and state[0][block][1] == pos:
                candidates.setdefault(state, (cost, state, prefix))
            for action, next_state in actions(L, state):
                i, d, q = action
                if i != block or (door is None) != (d is None):
                    continue
                rank = cost + abs(q[0] - pos[0]) + abs(q[1] - pos[1]) + 2 * (d != door)
                previous = candidates.get(next_state)
                if previous is None or rank < previous[0]:
                    candidates[next_state] = (rank, next_state, (*prefix, action))
        beam = heapq.nsmallest(width, candidates.values(), key=lambda item: item[0])
        if not beam:
            return None
    return next((list(prefix) for _, state, prefix in beam if L.done(state)), None)


def preview_moves(L, state, rng, visited, depth, sample_size, beam_width, exit_count):
    # Look at legal moves from the current board without using the solver's route.
    beam = [(state, (), 0.0)]
    best = None
    best_rank = float("-inf")
    remaining = remaining_exits(state)
    for lookahead in range(1, depth + 1):
        candidates = {}
        for board, route, penalty in beam:
            slides = []
            exits = []
            for action, next_board in actions(L, board):
                (slides if action[1] is None else exits).append(next_board)
            explored_slides = rng.sample(slides, min(sample_size, len(slides)))
            explored_exits = rng.sample(exits, min(sample_size, len(exits)))
            for next_board in explored_exits + explored_slides:
                if next_board == state:
                    continue
                next_route = (*route, next_board)
                next_remaining = remaining_exits(next_board)
                revisit_penalty = penalty + 3.0 * visited[next_board]
                rank = (10 * (remaining - next_remaining) + 1.5 * min(3, exit_count(next_board))
                        - 0.9 * lookahead - revisit_penalty + rng.random() * 1.4)
                if next_remaining == 0:
                    return next_route
                if rank > best_rank:
                    best_rank = rank
                    best = next_route
                if next_board not in candidates or rank > candidates[next_board][2]:
                    candidates[next_board] = next_route, revisit_penalty, rank
        if not candidates:
            break
        ranked = sorted(candidates.items(), key=lambda item: item[1][2], reverse=True)
        beam = [(board, route, penalty) for board, (route, penalty, _) in ranked[:beam_width]]
    return best


def bot_run(L, max_moves, rng, profile, exit_count=None):
    if exit_count is None:
        exit_count = lambda board: len({i for i, _, _ in L.all_exits(board)})
    state = canonical(L.init)
    choices = []
    visited = Counter()
    moves = 0
    depth, sample_size, beam_width = {
        "beginner": (1, 5, 1),
        "average": (2, 9, 2),
        "skilled": (3, 12, 2),
    }[profile]
    while moves < max_moves and not L.done(state):
        plan = preview_moves(L, state, rng, visited, min(depth, max_moves - moves),
                             sample_size, beam_width, exit_count)
        if not plan:
            choices.append(exit_count(state))
            return False, moves, choices, bool(next(actions(L, state), None))
        # Carry out a short plan instead of changing direction after every drag.
        for next_state in plan:
            choices.append(exit_count(state))
            visited[state] += 1
            state = next_state
            moves += 1
    return L.done(state), moves, choices, False


def analyse(path,runs=300,tact=2.5,seed=1,cap=60000,seconds=15,deep=False,prior_paths=()):
    with open(path,encoding="utf-8-sig") as f: data=json.load(f)
    L=Level(data); rng=random.Random(seed)
    if runs<1 or tact<=0: raise ValueError("runs and tact must be positive")
    occupied=set()
    for i,b in enumerate(L.blocks):
        cells=L.cells(i,L.init[0][i][1])
        if not cells or len(set(cells))!=len(cells) or any(c in occupied or c in L.blocked or not (0<=c[0]<L.W and 0<=c[1]<L.H) for c in cells): raise ValueError(f"Invalid block {i}")
        occupied.update(cells)
    if deep:
        cap, seconds = max(cap, 250000), max(seconds, 60)
    path_moves = None
    if REFERENCE_REPLAYS.is_file():
        with REFERENCE_REPLAYS.open(encoding="utf-8") as file:
            path_moves = json.load(file).get(level_fingerprint(data))
    if path_moves is None:
        for prior in prior_paths:
            path_moves = adapt_replay(L, prior)
            if path_moves is not None:
                break
    solution_moves, how, path_moves = ((len(path_moves), "replayed", path_moves)
                                      if path_moves is not None else solve(L, cap, seconds))
    if solution_moves is not None:
        replay(L, path_moves)
    mm=solution_moves if how=="exact" else None; limit=max(0,int(L.time_limit/tact)); B=L.blocks; D=L.doors
    colors=Counter(b["color"] for b in B); inner=Counter(b["innerColor"] for b in B if b.get("hasLayer")); doors=Counter(d["color"] for d in D)
    playable=L.W*L.H-len(L.blocked)
    r=dict(level=L.name,levelNumber=data.get("levelNumber"),blocks=len(B),doors=len(D),colors=len(colors.keys()|inner.keys()),board=f"{L.W}x{L.H}",width=L.W,height=L.H,playable_cells=playable,blocked_cells=len(L.blocked),occupied_cells=len(occupied),density=round(len(occupied)/playable,4),timeLimit=L.time_limit,solver=how,min_moves=mm,solution_moves=solution_moves,solution_path=json.dumps(path_moves) if solution_moves is not None else None,slack=round(L.time_limit/(mm*tact),2) if mm else None,required_exits=remaining_exits(L.init),layer=sum(bool(b.get("hasLayer")) for b in B),arrow_h=L.axis.count("Horizontal"),arrow_v=L.axis.count("Vertical"),ice_block=sum(b.get("iceCount",0)>0 for b in B),ice_door=sum(d.get("iceCount",0)>0 for d in D),ice_count=sum(b.get("iceCount",0) for b in B+D),magic=sum(bool(b.get("isMagic")) for b in B),magic_door=sum(bool(d.get("isMagic")) for d in D),key=sum(bool(b.get("isKey")) for b in B),lock=sum(b.get("lockCount",0)>0 for b in B),lock_count=sum(b.get("lockCount",0) for b in B),runs_per_profile=runs,tact=tact)
    r["arrow"]=r["arrow_h"]+r["arrow_v"]; r["ice"]=r["ice_block"]+r["ice_door"]
    for c in sorted(colors.keys()|inner.keys()|doors.keys()|set(["Red","Yellow","LightBlue","Purple","LightGreen","Orange","Blue","Green","Pink","Brown","White","Black"])):
        r["block_"+c]=colors[c]; r["layer_"+c]=inner[c]; r["door_"+c]=doors[c]
    @lru_cache(maxsize=4096)
    def exit_count(board):
        return len({i for i, _, _ in L.all_exits(board)})

    r["result_version"] = RESULT_VERSION
    r["bot_policy"] = "lookahead_v2"
    r["search_mode"] = "deep" if deep else "quick"
    any_win=False
    for profile in ("beginner","average","skilled"):
        wins=[]; choices=[]; dead=0
        for _ in range(runs):
            if solution_moves is None:
                break
            w,m,ch,d=bot_run(L,limit,rng,profile,exit_count); choices.extend(ch); dead+=d
            if w: wins.append(m)
        valid = runs - dead if solution_moves is not None else 0
        r[profile+"_valid_runs"] = valid
        r[profile+"_losses"] = valid - len(wins)
        r[profile+"_policy_failures"] = dead
        any_win|=bool(wins); avg=sum(wins)/len(wins) if wins else None
        r.update({profile+"_win":round(len(wins)/valid,4) if valid else None,profile+"_moves":round(avg,2) if avg is not None else None,profile+"_time":round(avg*tact,2) if avg is not None else None,profile+"_choice":round(sum(choices)/len(choices),2) if choices else None,profile+"_no_move_rate":round(dead/runs,4) if solution_moves is not None else None})
    r.update(solvable="SOLVABLE" if solution_moves is not None or any_win else "UNSOLVABLE" if how=="exhausted" else "UNKNOWN",mc_win=r["average_win"],mc_moves=r["average_moves"],choice_avg=r["average_choice"])
    return r

def main():
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("path")
    ap.add_argument("--runs", type=int, default=300)
    ap.add_argument("--tact", type=float, default=2.5, help="giay cho 1 thao tac (gia dinh, hieu chinh bang playtest)")
    ap.add_argument("--csv")
    ap.add_argument("--cap", type=int, default=60000)
    ap.add_argument("--seconds", type=float, default=15)
    ap.add_argument("--deep", action="store_true")
    a = ap.parse_args()
    files = sorted(glob.glob(os.path.join(a.path, "*.json"))) if os.path.isdir(a.path) else [a.path]
    rows = []
    for f in files:
        try:
            r = analyse(f, a.runs, a.tact, cap=a.cap, seconds=a.seconds, deep=a.deep)
        except Exception as e:
            r = {"level": os.path.basename(f), "error": str(e)}
        rows.append(r)
        print(r)
    if a.csv and rows:
        keys = []
        for r in rows:
            for k in r:
                if k not in keys: keys.append(k)
        with open(a.csv, "w", newline="", encoding="utf-8-sig") as fh:
            w = csv.DictWriter(fh, fieldnames=keys, delimiter=","); w.writeheader()
            w.writerows({k: (str(v).replace(".", ",") if isinstance(v, float) else v) for k, v in r.items()} for r in rows)


if __name__ == "__main__":
    main()
