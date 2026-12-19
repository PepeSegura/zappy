#!/usr/bin/env python3
"""
zappy_monitor: live state of a Zappy game in the terminal.

It connects to the server as a graphic client (GRAPHIC, RFC 4242 protocol) and
shows every team with its players: level, inventory, position, orientation and
what each one is doing. Only the Python standard library is used (Linux, macOS).

    tools/zappy_monitor.py [-h HOST] [-p PORT] [--refresh SEC] [--pin SEC] [--dead] [--once]

    make monitor HOST=127.0.0.1 PORT=4242

Team header "alive/seen": players alive now / players that ever connected
to that team. Inventory columns: food (nourriture), lin(emate), der(aumere),
sib(ur), men(diane), phi(ras), thy(stame). Ctrl+C to quit.
"""

import argparse
import select
import shutil
import socket
import sys
import time

RESOURCES = ["food", "lin", "der", "sib", "men", "phi", "thy"]
ORIENTATIONS = {1: "N", 2: "E", 3: "S", 4: "W"}
TEAM_COLORS = [33, 36, 35, 32, 34, 31, 93, 96, 95, 92]
STATUS_TIMEOUT = 3.0      # seconds an action stays on screen before "idle/waiting"
MAX_MESSAGES = 5
WIN_LEVEL, WIN_PLAYERS = 8, 6


# --------------------------------------------------------------------------- game state


class Player:
    def __init__(self, pid, x, y, orientation, level, team):
        self.id = pid
        self.x, self.y = x, y
        self.orientation = orientation
        self.level = level
        self.team = team
        self.inventory = None     # unknown until the first pin
        self.alive = True
        self.incanting = False
        self.status = "spawned"
        self.status_time = time.time()

    def set_status(self, status):
        self.status = status
        self.status_time = time.time()

    def current_status(self, now):
        if not self.alive or self.incanting or now - self.status_time < STATUS_TIMEOUT:
            return self.status
        return "idle/waiting"


def player_id(token):
    return int(token.lstrip("#"))


def resource_name(token):
    index = int(token)
    return RESOURCES[index] if 0 <= index < len(RESOURCES) else "?"


class Game:
    """Game state rebuilt from the graphic protocol, one handler per command."""

    def __init__(self):
        self.width = self.height = 0
        self.time_unit = 0
        self.teams = []
        self.players = {}           # id -> Player
        self.eggs = {}              # egg id -> team (None when the protocol does not say)
        self.incantations = {}      # (x, y) -> [player ids]
        self.winner = None
        self.messages = []          # (time, text), newest last
        self.event_count = 0
        self.start_time = time.time()
        # command -> (handler, number of arguments, or None for "at least one")
        self.handlers = {
            "msz": (self.on_map_size, 2),
            "sgt": (self.on_time_unit, 1),
            "sst": (self.on_time_unit, 1),
            "tna": (self.on_team_name, 1),
            "pnw": (self.on_new_player, 6),
            "ppo": (self.on_position, 4),
            "plv": (self.on_level, 2),
            "pin": (self.on_inventory, 10),
            "pgt": (self.on_take, 2),
            "pdr": (self.on_drop, 2),
            "pbc": (self.on_broadcast, None),
            "pex": (self.on_expulse, 1),
            "pfk": (self.on_fork, 1),
            "pic": (self.on_incantation_start, None),
            "pie": (self.on_incantation_end, 3),
            "pdi": (self.on_death, 1),
            "enw": (self.on_egg_laid, 4),
            "ebo": (self.on_egg_gone, 1),
            "edi": (self.on_egg_gone, 1),
            "seg": (self.on_game_end, None),
            "smg": (self.on_server_message, None),
        }

    # ---- dispatch

    def handle(self, line):
        parts = line.split()
        if not parts or parts[0] not in self.handlers:
            return
        handler, nargs = self.handlers[parts[0]]
        args = parts[1:]
        if (nargs is None and not args) or (nargs is not None and len(args) != nargs):
            return
        self.event_count += 1
        try:
            handler(args)
        except (ValueError, IndexError):
            pass    # malformed line: ignore it

    def player(self, token):
        return self.players.get(player_id(token))

    def set_player_status(self, token, status):
        p = self.player(token)
        if p:
            p.set_status(status)

    def note(self, text):
        self.messages.append((time.strftime("%H:%M:%S"), text))
        del self.messages[:-MAX_MESSAGES]

    # ---- map and teams

    def on_map_size(self, args):
        self.width, self.height = int(args[0]), int(args[1])

    def on_time_unit(self, args):
        self.time_unit = int(args[0])

    def on_team_name(self, args):
        self.add_team(args[0])

    def add_team(self, name):
        if name not in self.teams:
            self.teams.append(name)

    # ---- players

    def on_new_player(self, args):
        pid, x, y, orientation, level = (int(a.lstrip("#")) for a in args[:5])
        self.players[pid] = Player(pid, x, y, orientation, level, args[5])
        self.add_team(args[5])

    def on_position(self, args):
        p = self.player(args[0])
        if not p:
            return
        x, y, orientation = int(args[1]), int(args[2]), int(args[3])
        if (x, y) != (p.x, p.y):
            p.set_status("moving")
        elif orientation != p.orientation:
            p.set_status("turning")
        p.x, p.y, p.orientation = x, y, orientation

    def on_level(self, args):
        p = self.player(args[0])
        if p:
            p.level = int(args[1])

    def on_inventory(self, args):
        p = self.player(args[0])
        if p:
            p.x, p.y = int(args[1]), int(args[2])
            p.inventory = [int(q) for q in args[3:10]]

    def on_take(self, args):
        self.set_player_status(args[0], "taking " + resource_name(args[1]))

    def on_drop(self, args):
        self.set_player_status(args[0], "dropping " + resource_name(args[1]))

    def on_broadcast(self, args):
        self.set_player_status(args[0], "broadcasting")
        self.note(f"#{player_id(args[0])} says: {' '.join(args[1:])}")

    def on_expulse(self, args):
        self.set_player_status(args[0], "expelling")

    def on_fork(self, args):
        self.set_player_status(args[0], "laying an egg")

    def on_death(self, args):
        p = self.player(args[0])
        if p:
            p.alive = False
            p.incanting = False
            p.set_status("dead")

    # ---- incantations

    def on_incantation_start(self, args):
        x, y, level = int(args[0]), int(args[1]), int(args[2])
        ids = [player_id(a) for a in args[3:]]
        self.incantations[(x, y)] = ids
        for pid in ids:
            p = self.players.get(pid)
            if p:
                p.incanting = True
                p.set_status(f"incantating -> {level + 1}")

    def on_incantation_end(self, args):
        ids = self.incantations.pop((int(args[0]), int(args[1])), [])
        result = "level up!" if args[2] == "1" else "incantation failed"
        for pid in ids:
            p = self.players.get(pid)
            if p:
                p.incanting = False
                p.set_status(result)

    # ---- eggs and game

    def on_egg_laid(self, args):
        parent = self.player(args[1])
        self.eggs[player_id(args[0])] = parent.team if parent else None

    def on_egg_gone(self, args):
        self.eggs.pop(player_id(args[0]), None)

    def on_game_end(self, args):
        self.winner = " ".join(args)

    def on_server_message(self, args):
        self.note("server: " + " ".join(args))

    # ---- queries used by the view

    def team_members(self, team):
        return [p for p in self.players.values() if p.team == team]

    def alive_players(self, team=None):
        return [p for p in self.players.values() if p.alive and (team is None or p.team == team)]

    def team_eggs(self, team):
        return sum(1 for owner in self.eggs.values() if owner == team)

    def teams_by_rank(self):
        def rank(team):
            alive = self.alive_players(team)
            return (-max((p.level for p in alive), default=0), -sum(p.level for p in alive), team)
        return sorted(self.teams, key=rank)


# --------------------------------------------------------------------------- view


class View:
    """Turns a Game into text. Every method returns a list of lines."""

    def __init__(self, show_dead, use_color):
        self.show_dead = show_dead
        self.use_color = use_color

    def color(self, text, code):
        return f"\033[{code}m{text}\033[0m" if self.use_color else text

    def render(self, game, width):
        now = time.time()
        lines = self.header(game, now)
        for team in game.teams_by_rank():
            lines += self.team_block(game, team, now)
        lines += self.unknown_eggs(game)
        lines += self.messages(game)
        return "\n".join(line[:width] if not self.use_color else line for line in lines)

    # ---- sections

    def header(self, game, now):
        title = (f"ZAPPY  map {game.width}x{game.height}  t={game.time_unit}  "
                 f"players {len(game.alive_players())}  eggs {len(game.eggs)}  "
                 f"incantations {len(game.incantations)}  events {game.event_count}  "
                 f"up {int(now - game.start_time)}s")
        lines = [self.color(title, "1")]
        if game.winner:
            lines.append(self.color(f"*** GAME OVER: {game.winner} ***", "1;32"))
        return lines + [""]

    def team_block(self, game, team, now):
        members = sorted(game.team_members(team), key=lambda p: (not p.alive, -p.level, p.id))
        lines = [self.team_title(game, team, members)]
        if not members:
            return lines + ["   (no players yet)", ""]
        lines.append(self.color(self.column_titles(), "2"))
        lines += [self.player_row(p, now) for p in members if p.alive or self.show_dead]
        dead = sum(1 for p in members if not p.alive)
        if dead and not self.show_dead:
            lines.append(self.color(f"   + {dead} dead (use --dead to list them)", "2"))
        return lines + [""]

    def team_title(self, game, team, members):
        alive = [p for p in members if p.alive]
        counts = {}
        for p in alive:
            counts[p.level] = counts.get(p.level, 0) + 1
        levels = " ".join(f"L{lvl}x{n}" for lvl, n in sorted(counts.items(), reverse=True)) or "-"
        code = TEAM_COLORS[game.teams.index(team) % len(TEAM_COLORS)]
        name = self.color(f"TEAM {team}  {len(alive)}/{len(members)}", f"1;{code}")
        return (f"{name}   levels: {levels}   max {max((p.level for p in alive), default=0)}   "
                f"level-{WIN_LEVEL}: {counts.get(WIN_LEVEL, 0)}/{WIN_PLAYERS}   eggs: {game.team_eggs(team)}")

    @staticmethod
    def column_titles():
        inventory = " ".join(f"{r:>4}" for r in RESOURCES)
        return f"   {'id':>4} {'lvl':>3}  {inventory}  {'pos':>9} dir  status"

    def player_row(self, p, now):
        if p.inventory:
            inventory = " ".join(f"{q:>4}" for q in p.inventory)
        else:
            inventory = " ".join(f"{'?':>4}" for _ in RESOURCES)
        position = f"({p.x},{p.y})"
        row = (f"   #{p.id:<3} {p.level:>3}  {inventory}  {position:>9}  "
               f"{ORIENTATIONS.get(p.orientation, '?')}   {p.current_status(now)}")
        if not p.alive:
            return self.color(row, "2")
        if p.incanting:
            return self.color(row, "35")
        return row

    @staticmethod
    def unknown_eggs(game):
        count = sum(1 for owner in game.eggs.values() if owner is None)
        if not count:
            return []
        return [f"eggs from the start of the game (team not announced by the protocol): {count}"]

    def messages(self, game):
        if not game.messages:
            return []
        return [self.color("last messages:", "1")] + [f"   {t} {text}" for t, text in game.messages]


# --------------------------------------------------------------------------- terminal


class Screen:
    """Full-screen output on a terminal, plain snapshots otherwise."""

    def __init__(self, fullscreen):
        self.fullscreen = fullscreen

    def __enter__(self):
        if self.fullscreen:
            sys.stdout.write("\033[?1049h\033[?25l")  # alternate screen, hide cursor
        return self

    def __exit__(self, *exc):
        if self.fullscreen:
            sys.stdout.write("\033[?25h\033[?1049l")
            sys.stdout.flush()
        return False

    def show(self, text):
        if self.fullscreen:
            sys.stdout.write("\033[H\033[2J" + text + "\n")
        else:
            sys.stdout.write(text + "\n" + "-" * 40 + "\n")
        sys.stdout.flush()


def terminal_width():
    return shutil.get_terminal_size((120, 40)).columns


# --------------------------------------------------------------------------- connection


class Monitor:
    """Graphic client: reads events into a Game, asks inventories, redraws."""

    def __init__(self, sock, options):
        self.sock = sock
        self.options = options
        self.game = Game()
        self.buffer = b""
        self.greeted = False
        self.last_pin = 0.0
        self.last_draw = 0.0

    def run(self, screen, view):
        start = time.time()
        while self.read_events():
            now = time.time()
            self.request_inventories(now)
            if self.options.once:
                if now - start > 2.0:
                    return
            elif now - self.last_draw > self.options.refresh:
                screen.show(view.render(self.game, terminal_width()))
                self.last_draw = now

    def read_events(self):
        """Reads what the server sent within 0.1 s. False once the server is gone."""
        ready, _, _ = select.select([self.sock], [], [], 0.1)
        if not ready:
            return True
        data = self.sock.recv(65536)
        if not data:
            self.game.note("server closed the connection")
            return False
        self.buffer += data
        while b"\n" in self.buffer:
            raw, self.buffer = self.buffer.split(b"\n", 1)
            self.handle_line(raw.decode(errors="replace").rstrip("\r"))
        return True

    def handle_line(self, line):
        if not self.greeted and line == "BIENVENUE":
            self.sock.sendall(b"GRAPHIC\n")
            self.greeted = True
        else:
            self.game.handle(line)

    def request_inventories(self, now):
        """pin is only pushed on take/drop/eat: ask it regularly so food stays fresh."""
        if not self.greeted or self.options.pin <= 0 or now - self.last_pin < self.options.pin:
            return
        request = "".join(f"pin {p.id}\n" for p in self.game.alive_players())
        if request:
            self.sock.sendall(request.encode())
        self.last_pin = now


# --------------------------------------------------------------------------- main


def parse_args():
    ap = argparse.ArgumentParser(description="Live Zappy game state (graphic protocol).", add_help=False)
    ap.add_argument("-h", "--host", default="127.0.0.1")
    ap.add_argument("-p", "--port", type=int, default=4242)
    ap.add_argument("--refresh", type=float, default=0.5, help="screen refresh, seconds")
    ap.add_argument("--pin", type=float, default=2.0, help="ask every player's inventory every N seconds (0: never)")
    ap.add_argument("--dead", action="store_true", help="also list dead players")
    ap.add_argument("--once", action="store_true", help="print one snapshot after 2 s and exit")
    ap.add_argument("--no-color", action="store_true")
    ap.add_argument("--help", action="help", help="show this help")
    return ap.parse_args()


def connect(host, port):
    try:
        return socket.create_connection((host, port), 5)
    except OSError as e:
        sys.exit(f"zappy_monitor: cannot connect to {host}:{port}: {e}")


def main():
    options = parse_args()
    is_tty = sys.stdout.isatty()
    view = View(options.dead, use_color=is_tty and not options.no_color)
    monitor = Monitor(connect(options.host, options.port), options)
    try:
        with Screen(fullscreen=is_tty and not options.once) as screen:
            monitor.run(screen, view)
    except KeyboardInterrupt:
        pass
    except OSError as e:
        monitor.game.note(f"connection error: {e}")
    finally:
        monitor.sock.close()
    view.use_color = view.use_color and not options.once
    print(view.render(monitor.game, terminal_width()))


if __name__ == "__main__":
    main()
