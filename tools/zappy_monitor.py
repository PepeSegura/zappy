#!/usr/bin/env python3
"""
zappy_monitor: live state of a Zappy game in the terminal.

It connects to the server as a graphic client (GRAPHIC, RFC 4242 protocol) and
shows every team with its players: level, inventory, position, orientation and
what each one is doing. Only the Python standard library is used (Linux, macOS).

    tools/zappy_monitor.py [-h HOST] [-p PORT] [--refresh SEC] [--dead] [--once]

    make monitor HOST=127.0.0.1 PORT=4242

Team header "alive/seen": players alive now / players that ever connected
to that team. Inventory columns: food (nourriture), lin(emate), der(aumere),
sib(ur), men(diane), phi(ras), thy(stame).
Keys: none, it only watches. Ctrl+C to quit.
"""

import argparse
import select
import shutil
import socket
import sys
import time

RES = ["food", "lin", "der", "sib", "men", "phi", "thy"]
ORIENT = {1: "N", 2: "E", 3: "S", 4: "W"}
COLORS = [33, 36, 35, 32, 34, 31, 93, 96, 95, 92]


class Player:
    def __init__(self, pid, x, y, o, lvl, team):
        self.id, self.x, self.y, self.o, self.lvl, self.team = pid, x, y, o, lvl, team
        self.inv = None
        self.alive = True
        self.incanting = False
        self.status = "spawned"
        self.since = time.time()

    def set_status(self, s):
        self.status, self.since = s, time.time()


class Game:
    def __init__(self):
        self.w = self.h = 0
        self.t = 0
        self.teams = []
        self.players = {}
        self.eggs = {}          # egg id -> (team or None, x, y)
        self.tiles = {}
        self.incantations = {}  # (x, y) -> (level, [ids])
        self.winner = None
        self.messages = []      # last broadcasts / server messages
        self.events = 0
        self.connected_at = time.time()

    def num(self, s):
        return int(s.lstrip("#"))

    def note(self, text):
        self.messages.append((time.strftime("%H:%M:%S"), text))
        del self.messages[:-5]

    def handle(self, line):
        p = line.split()
        if not p:
            return
        self.events += 1
        cmd, a = p[0], p[1:]
        try:
            if cmd == "msz" and len(a) == 2:
                self.w, self.h = int(a[0]), int(a[1])
            elif cmd == "sgt" and len(a) == 1:
                self.t = int(a[0])
            elif cmd == "bct" and len(a) == 9:
                self.tiles[(int(a[0]), int(a[1]))] = list(map(int, a[2:]))
            elif cmd == "tna" and len(a) == 1:
                if a[0] not in self.teams:
                    self.teams.append(a[0])
            elif cmd == "pnw" and len(a) == 6:
                pid = self.num(a[0])
                self.players[pid] = Player(pid, int(a[1]), int(a[2]), int(a[3]), int(a[4]), a[5])
                if a[5] not in self.teams:
                    self.teams.append(a[5])
            elif cmd == "ppo" and len(a) == 4:
                pl = self.players.get(self.num(a[0]))
                if pl:
                    x, y, o = int(a[1]), int(a[2]), int(a[3])
                    if (x, y) != (pl.x, pl.y):
                        pl.set_status("moving")
                    elif o != pl.o:
                        pl.set_status("turning")
                    pl.x, pl.y, pl.o = x, y, o
            elif cmd == "plv" and len(a) == 2:
                pl = self.players.get(self.num(a[0]))
                if pl:
                    pl.lvl = int(a[1])
            elif cmd == "pin" and len(a) == 10:
                pl = self.players.get(self.num(a[0]))
                if pl:
                    pl.x, pl.y = int(a[1]), int(a[2])
                    pl.inv = list(map(int, a[3:10]))
            elif cmd == "pgt" and len(a) == 2:
                pl = self.players.get(self.num(a[0]))
                if pl:
                    pl.set_status("taking " + RES[int(a[1])] if 0 <= int(a[1]) < 7 else "taking")
            elif cmd == "pdr" and len(a) == 2:
                pl = self.players.get(self.num(a[0]))
                if pl:
                    pl.set_status("dropping " + RES[int(a[1])] if 0 <= int(a[1]) < 7 else "dropping")
            elif cmd == "pbc" and len(a) >= 1:
                pl = self.players.get(self.num(a[0]))
                msg = " ".join(a[1:])
                if pl:
                    pl.set_status("broadcasting")
                self.note(f"#{self.num(a[0])} says: {msg}")
            elif cmd == "pex" and len(a) == 1:
                pl = self.players.get(self.num(a[0]))
                if pl:
                    pl.set_status("expelling")
            elif cmd == "pfk" and len(a) == 1:
                pl = self.players.get(self.num(a[0]))
                if pl:
                    pl.set_status("laying an egg")
            elif cmd == "pic" and len(a) >= 4:
                x, y, lvl = int(a[0]), int(a[1]), int(a[2])
                ids = [self.num(i) for i in a[3:]]
                self.incantations[(x, y)] = (lvl, ids)
                for i in ids:
                    pl = self.players.get(i)
                    if pl:
                        pl.incanting = True
                        pl.set_status(f"incantating -> {lvl + 1}")
            elif cmd == "pie" and len(a) == 3:
                key = (int(a[0]), int(a[1]))
                lvl, ids = self.incantations.pop(key, (0, []))
                for i in ids:
                    pl = self.players.get(i)
                    if pl:
                        pl.incanting = False
                        pl.set_status("level up!" if a[2] == "1" else "incantation failed")
            elif cmd == "pdi" and len(a) == 1:
                pl = self.players.get(self.num(a[0]))
                if pl:
                    pl.alive = False
                    pl.incanting = False
                    pl.set_status("dead")
            elif cmd == "enw" and len(a) == 4:
                parent = self.players.get(self.num(a[1]))
                self.eggs[self.num(a[0])] = (parent.team if parent else None, int(a[2]), int(a[3]))
            elif cmd in ("ebo", "edi") and len(a) == 1:
                self.eggs.pop(self.num(a[0]), None)
            elif cmd == "seg" and a:
                self.winner = " ".join(a)
            elif cmd == "smg" and a:
                self.note("server: " + " ".join(a))
        except (ValueError, IndexError):
            pass


def color(text, code, on):
    return f"\033[{code}m{text}\033[0m" if on else text


def render(g, show_dead, use_color, width):
    out = []
    now = time.time()
    alive = [p for p in g.players.values() if p.alive]
    head = (f"ZAPPY  map {g.w}x{g.h}  t={g.t}  players {len(alive)}  eggs {len(g.eggs)}  "
            f"incantations {len(g.incantations)}  events {g.events}  up {int(now - g.connected_at)}s")
    out.append(color(head, "1", use_color))
    if g.winner:
        out.append(color(f"*** GAME OVER: {g.winner} ***", "1;32", use_color))
    out.append("")

    def team_key(t):
        ps = [p for p in g.players.values() if p.team == t and p.alive]
        return (-max([p.lvl for p in ps] or [0]), -sum(p.lvl for p in ps), t)

    inv_head = " ".join(f"{r:>4}" for r in RES)
    for ti, team in enumerate(sorted(g.teams, key=team_key)):
        c = COLORS[g.teams.index(team) % len(COLORS)]
        members = sorted((p for p in g.players.values() if p.team == team), key=lambda p: (-p.alive, -p.lvl, p.id))
        live = [p for p in members if p.alive]
        levels = {}
        for p in live:
            levels[p.lvl] = levels.get(p.lvl, 0) + 1
        lv = " ".join(f"L{k}x{v}" for k, v in sorted(levels.items(), reverse=True)) or "-"
        eggs = sum(1 for e in g.eggs.values() if e[0] == team)
        out.append(color(f"TEAM {team}  {len(live)}/{len(members)}", f"1;{c}", use_color)
                   + f"   levels: {lv}   max {max([p.lvl for p in live] or [0])}   "
                   f"level-8: {levels.get(8, 0)}/6   eggs: {eggs}")
        if not members:
            out.append("   (no players yet)")
        else:
            out.append(color(f"   {'id':>4} {'lvl':>3}  {inv_head}  {'pos':>9} dir  status", "2", use_color))
        for p in members:
            if not p.alive and not show_dead:
                continue
            inv = " ".join(f"{v:>4}" for v in p.inv) if p.inv else " ".join(f"{'?':>4}" for _ in RES)
            pos = f"({p.x},{p.y})"
            st = p.status if p.status in ("dead",) or now - p.since < 3 or p.incanting else "idle/waiting"
            line = f"   #{p.id:<3} {p.lvl:>3}  {inv}  {pos:>9}  {ORIENT.get(p.o, '?')}   {st}"
            if not p.alive:
                line = color(line, "2", use_color)
            elif p.incanting:
                line = color(line, "35", use_color)
            out.append(line[: width + 20] if use_color else line[:width])
        dead = len(members) - len(live)
        if dead and not show_dead:
            out.append(color(f"   + {dead} dead (use --dead to list them)", "2", use_color))
        out.append("")
    unknown = sum(1 for e in g.eggs.values() if e[0] is None)
    if unknown:
        out.append(f"eggs from the start of the game (team not announced by the protocol): {unknown}")
    if g.messages:
        out.append(color("last messages:", "1", use_color))
        for ts, m in g.messages:
            out.append(f"   {ts} {m}"[:width])
    return "\n".join(out)


def main():
    ap = argparse.ArgumentParser(description="Live Zappy game state (graphic protocol).", add_help=False)
    ap.add_argument("-h", "--host", default="127.0.0.1")
    ap.add_argument("-p", "--port", type=int, default=4242)
    ap.add_argument("--refresh", type=float, default=0.5, help="screen refresh, seconds")
    ap.add_argument("--pin", type=float, default=2.0, help="ask every player's inventory every N seconds (0: never)")
    ap.add_argument("--dead", action="store_true", help="also list dead players")
    ap.add_argument("--once", action="store_true", help="print one snapshot after 2 s and exit")
    ap.add_argument("--no-color", action="store_true")
    ap.add_argument("--help", action="help", help="show this help")
    a = ap.parse_args()

    try:
        s = socket.create_connection((a.host, a.port), 5)
    except OSError as e:
        sys.exit(f"zappy_monitor: cannot connect to {a.host}:{a.port}: {e}")
    s.setblocking(True)
    g = Game()
    buf = b""
    tty = sys.stdout.isatty() and not a.once
    use_color = sys.stdout.isatty() and not a.no_color
    greeted = False
    last_draw = last_pin = 0.0
    start = time.time()
    if tty:
        sys.stdout.write("\033[?1049h\033[?25l")  # alternate screen, hide cursor
    try:
        while True:
            r, _, _ = select.select([s], [], [], 0.1)
            if r:
                data = s.recv(65536)
                if not data:
                    g.note("server closed the connection")
                    break
                buf += data
                while b"\n" in buf:
                    raw, buf = buf.split(b"\n", 1)
                    line = raw.decode(errors="replace").rstrip("\r")
                    if not greeted and line == "BIENVENUE":
                        s.sendall(b"GRAPHIC\n")
                        greeted = True
                        continue
                    g.handle(line)
            now = time.time()
            if greeted and a.pin > 0 and now - last_pin > a.pin:
                req = "".join(f"pin {p.id}\n" for p in g.players.values() if p.alive)
                if req:
                    s.sendall(req.encode())
                last_pin = now
            if a.once:
                if now - start > 2.0:
                    break
                continue
            if now - last_draw > a.refresh:
                width = shutil.get_terminal_size((120, 40)).columns
                screen = render(g, a.dead, use_color, width)
                if tty:
                    sys.stdout.write("\033[H\033[2J" + screen + "\n")
                else:
                    sys.stdout.write(screen + "\n" + "-" * 40 + "\n")
                sys.stdout.flush()
                last_draw = now
    except KeyboardInterrupt:
        pass
    except OSError as e:
        g.note(f"connection error: {e}")
    finally:
        if tty:
            sys.stdout.write("\033[?25h\033[?1049l")
        s.close()
    print(render(g, a.dead, use_color and not a.once, shutil.get_terminal_size((120, 40)).columns))


if __name__ == "__main__":
    main()
