#!/usr/bin/env python3
"""Meowgical Blocks simulator. Door pos = first non-playable opening cell.
Exact minimum only under this discrete drag model. Time and player profiles are proxies.
Solution path: [zero-based block index, zero-based door index or null, [x,y]].
"""
import json, sys, os, random, heapq, glob, csv, itertools, time
from collections import Counter
from functools import lru_cache

DIRS = {"Down": (0, -1), "Up": (0, 1), "Left": (-1, 0), "Right": (1, 0)}
STEP = [(1, 0), (-1, 0), (0, 1), (0, -1)]


class Level:
    def __init__(self, data):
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
        self.key = [int(b.get("keyId", 0)) if b.get("isKey") else 0 for b in self.blocks]
        self.lockid = [int(b.get("lockId", 0)) for b in self.blocks]
        self.color0 = [b["color"] for b in self.blocks]
        self.inner = [b.get("innerColor", b["color"]) for b in self.blocks]
        init_pos = [(b["pos"]["x"], b["pos"]["y"]) for b in self.blocks]
        # state: (alive, pos, curColor, hasLayer, ice, lock) per block + door ice tuple
        blk = tuple(
            (True, init_pos[i], self.color0[i], bool(self.blocks[i].get("hasLayer")),
             int(self.blocks[i].get("iceCount", 0)), int(self.blocks[i].get("lockCount", 0)))
            for i in range(n))
        dice = tuple(int(d.get("iceCount", 0)) for d in self.doors)
        self.init = (blk, dice)
        # cua: truc va khoang
        self.dspan = []
        for d in self.doors:
            dx, dy = DIRS[d["direction"]]
            if dx == 0:  # Up/Down: cua nam tren truc x
                lo = d["pos"]["x"]; self.dspan.append(("x", lo, lo + d["length"] - 1))
            else:
                lo = d["pos"]["y"]; self.dspan.append(("y", lo, lo + d["length"] - 1))

    def cells(self, i, pos):
        return [(pos[0] + a, pos[1] + b) for a, b in self.rel[i]]

    def movable(self, i, st):
        alive, pos, col, lay, ice, lock = st[0][i]
        return alive and ice == 0 and lock == 0

    def reachable(self, i, st):
        blk = st[0]
        others = set()
        for j, b in enumerate(blk):
            if j != i and b[0]:
                others.update(self.cells(j, b[1]))
        start = blk[i][1]
        if not self.movable(i, st):
            return {start}
        ax = self.axis[i]
        steps = [s for s in STEP if (ax == "Free" or (ax == "Horizontal" and s[1] == 0) or (ax == "Vertical" and s[0] == 0))]
        seen = {start}
        stack = [start]
        while stack:
            p = stack.pop()
            for dx, dy in steps:
                q = (p[0] + dx, p[1] + dy)
                if q in seen:
                    continue
                ok = True
                for c in self.cells(i, q):
                    if not (0 <= c[0] < self.W and 0 <= c[1] < self.H) or c in self.blocked or c in others:
                        ok = False; break
                if ok:
                    seen.add(q); stack.append(q)
        return seen

    def can_pass(self, i, d, st):
        col = st[0][i][2]
        door = self.doors[d]
        if door["color"] != col or st[1][d] > 0:
            return False
        if self.magic[i] and not door.get("isMagic"):
            return False
        return True

    def exit_options(self, i, st, reach=None):
        """tra ve list (door_index, pos) ma block i co the ra"""
        if not self.movable(i, st):
            return []
        reach = reach if reach is not None else self.reachable(i, st)
        others = {cell for j, block in enumerate(st[0]) if j != i and block[0]
                  for cell in self.cells(j, block[1])}
        out = []
        for door_index, door in enumerate(self.doors):
            if not self.can_pass(i, door_index, st):
                continue
            dx, dy = DIRS[door["direction"]]
            axis = self.axis[i]
            if (axis == "Horizontal" and dy) or (axis == "Vertical" and dx):
                continue
            for pos in sorted(reach):
                corridor = self.exit_corridor(i, door_index, pos)
                if corridor is not None and others.isdisjoint(corridor):
                    out.append((door_index, pos))
        return out

    @lru_cache(maxsize=16384)
    def exit_corridor(self, i, door_index, pos):
        """Match Level Tool Play: each lane must reach this door before leaving the board."""
        door = self.doors[door_index]
        dx, dy = DIRS[door["direction"]]
        axis, low, high = self.dspan[door_index]
        cross = 0 if axis == "x" else 1
        forward = 1 - cross
        plane = door["pos"]["y" if dy else "x"]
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
        reach=L.reachable(i,st)
        for d,p in L.exit_options(i,st,reach):
            yield (i,d,p), canonical(L.do_exit(i,d,p,st))
        for p in sorted(reach):
            if p!=st[0][i][1]: yield (i,None,p), canonical(L.do_move(i,p,st))

def solve(L, cap=60000, seconds=15):
    # Try the optimal search on small boards first. Reserve most of the budget for
    # finding a playable route when the number of equal-cost positions explodes.
    quick_cap = max(1, cap // 5)
    quick_seconds = seconds / 5
    moves, status, path = search(L, quick_cap, quick_seconds, exit_weight=1)
    if status != "cap":
        return moves, status, path
    return search(L, cap - quick_cap, seconds - quick_seconds, exit_weight=8)


def search(L, cap, seconds, exit_weight):
    start=canonical(L.init); serial=itertools.count(); heap=[(remaining_exits(start),0,next(serial),start)]
    best={start:0}; parent={}; expanded=0; deadline=time.monotonic()+seconds
    while heap:
        _,neg,_,st=heapq.heappop(heap); g=-neg
        if best[st]!=g: continue
        if L.done(st):
            path=[]
            while st in parent:
                st,act=parent[st]; path.append(act)
            return len(path), ("exact" if exit_weight == 1 else "found"), path[::-1]
        if expanded>=cap or time.monotonic()>deadline or len(best)>200000: return None,"cap",[]
        expanded+=1
        for act,ns in actions(L,st):
            if g+1<best.get(ns,float("inf")):
                best[ns]=g+1; parent[ns]=(st,act)
                heapq.heappush(heap,(g+1+exit_weight*remaining_exits(ns),-g-1,next(serial),ns))
    return None,"exhausted",[]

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
            return False, moves, choices, True
        # Carry out a short plan instead of changing direction after every drag.
        for next_state in plan:
            choices.append(exit_count(state))
            visited[state] += 1
            state = next_state
            moves += 1
    return L.done(state), moves, choices, False


def analyse(path,runs=300,tact=2.5,seed=1,cap=60000,seconds=15):
    with open(path,encoding="utf-8-sig") as f: data=json.load(f)
    L=Level(data); rng=random.Random(seed)
    if runs<1 or tact<=0: raise ValueError("runs and tact must be positive")
    occupied=set()
    for i,b in enumerate(L.blocks):
        cells=L.cells(i,L.init[0][i][1])
        if not cells or len(set(cells))!=len(cells) or any(c in occupied or c in L.blocked or not (0<=c[0]<L.W and 0<=c[1]<L.H) for c in cells): raise ValueError(f"Invalid block {i}")
        occupied.update(cells)
    solution_moves,how,path_moves=solve(L,cap,seconds); mm=solution_moves if how=="exact" else None; limit=max(0,int(L.time_limit/tact)); B=L.blocks; D=L.doors
    colors=Counter(b["color"] for b in B); inner=Counter(b["innerColor"] for b in B if b.get("hasLayer")); doors=Counter(d["color"] for d in D)
    playable=L.W*L.H-len(L.blocked)
    r=dict(level=L.name,levelNumber=data.get("levelNumber"),blocks=len(B),doors=len(D),colors=len(colors.keys()|inner.keys()),board=f"{L.W}x{L.H}",width=L.W,height=L.H,playable_cells=playable,blocked_cells=len(L.blocked),occupied_cells=len(occupied),density=round(len(occupied)/playable,4),timeLimit=L.time_limit,solver=how,min_moves=mm,solution_moves=solution_moves,solution_path=json.dumps(path_moves) if solution_moves is not None else None,slack=round(L.time_limit/(mm*tact),2) if mm else None,required_exits=remaining_exits(L.init),layer=sum(bool(b.get("hasLayer")) for b in B),arrow_h=L.axis.count("Horizontal"),arrow_v=L.axis.count("Vertical"),ice_block=sum(b.get("iceCount",0)>0 for b in B),ice_door=sum(d.get("iceCount",0)>0 for d in D),ice_count=sum(b.get("iceCount",0) for b in B+D),magic=sum(bool(b.get("isMagic")) for b in B),magic_door=sum(bool(d.get("isMagic")) for d in D),key=sum(bool(b.get("isKey")) for b in B),lock=sum(b.get("lockCount",0)>0 for b in B),lock_count=sum(b.get("lockCount",0) for b in B),runs_per_profile=runs,tact=tact)
    r["arrow"]=r["arrow_h"]+r["arrow_v"]; r["ice"]=r["ice_block"]+r["ice_door"]
    for c in sorted(colors.keys()|inner.keys()|doors.keys()|set(["Red","Yellow","LightBlue","Purple","LightGreen","Orange","Blue","Green","Pink","Brown","White","Black"])):
        r["block_"+c]=colors[c]; r["layer_"+c]=inner[c]; r["door_"+c]=doors[c]
    @lru_cache(maxsize=4096)
    def exit_count(board):
        return len({i for i, _, _ in L.all_exits(board)})

    r["bot_policy"] = "lookahead_v1"
    any_win=False
    for profile in ("beginner","average","skilled"):
        wins=[]; choices=[]; dead=0
        for _ in range(runs):
            w,m,ch,d=bot_run(L,limit,rng,profile,exit_count); choices.extend(ch); dead+=d
            if w: wins.append(m)
        any_win|=bool(wins); avg=sum(wins)/len(wins) if wins else None
        r.update({profile+"_win":round(len(wins)/runs,4),profile+"_moves":round(avg,2) if avg is not None else None,profile+"_time":round(avg*tact,2) if avg is not None else None,profile+"_choice":round(sum(choices)/len(choices),2) if choices else None,profile+"_no_move_rate":round(dead/runs,4)})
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
    a = ap.parse_args()
    files = sorted(glob.glob(os.path.join(a.path, "*.json"))) if os.path.isdir(a.path) else [a.path]
    rows = []
    for f in files:
        try:
            r = analyse(f, a.runs, a.tact, cap=a.cap, seconds=a.seconds)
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
