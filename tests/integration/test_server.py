#!/usr/bin/env python3
"""
Black-box tests for the zappy server: they start ./server and talk to it over
TCP exactly like AI clients and the graphic client (GFX) would.

    python3 tests/integration/test_server.py            # every test
    python3 tests/integration/test_server.py voir       # tests whose name contains "voir"
    python3 tests/integration/test_server.py --json results.json   # also write a JSON report
    python3 tests/integration/test_server.py -j 1                  # one test at a time (default: in parallel)

Each test runs against a fresh server. After every test the harness also checks
that the server is still alive and that AddressSanitizer did not report anything.
Results: PASS / FAIL (bug against the subject or a crash) / WARN (robustness or
an ambiguous point of the subject).
"""

import argparse
import json
import os
import re
import select
import signal
import socket
import struct
import subprocess
import sys
import tempfile
import time
import traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SERVER = ROOT / "server"


class TestFailure(Exception):
    pass


class TestWarning(Exception):
    pass


def check(cond, msg):
    if not cond:
        raise TestFailure(msg)


def warn_if_not(cond, msg):
    if not cond:
        raise TestWarning(msg)


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


# --------------------------------------------------------------------------- server


class Server:
    def __init__(self, width=10, height=10, teams=("A", "B"), clients=2, freq=100,
                 extra_args=(), keep_stdin=True, wait=True):
        self.width, self.height = width, height
        for attempt in range(3):    # tests run in parallel: another server may grab the port
            self.port = free_port()
            self.logdir = tempfile.mkdtemp(prefix="zappy_it_")
            self.out = open(os.path.join(self.logdir, "stdout.log"), "wb")
            self.err_path = os.path.join(self.logdir, "stderr.log")
            self.err = open(self.err_path, "wb")
            args = [str(SERVER), "-p", str(self.port), "-x", str(width), "-y", str(height),
                    "-n", *teams, "-c", str(clients), "-t", str(freq), *extra_args]
            env = dict(os.environ, ASAN_OPTIONS="detect_leaks=0:abort_on_error=0")
            self.proc = subprocess.Popen(
                args, cwd=ROOT, env=env,
                stdin=subprocess.PIPE if keep_stdin else subprocess.DEVNULL,
                stdout=self.out, stderr=self.err)
            if not wait:
                return
            try:
                self.wait_ready()
                return
            except TestFailure:
                if attempt == 2 or self.alive() or "in use" not in self.stderr_text().lower():
                    raise

    def wait_ready(self, timeout=30):
        deadline = time.time() + timeout
        while time.time() < deadline:
            if self.proc.poll() is not None:
                raise TestFailure(f"server exited during start-up (code {self.proc.returncode})")
            try:
                s = socket.create_connection(("127.0.0.1", self.port), timeout=0.2)
                s.close()
                time.sleep(0.05)
                return
            except OSError:
                time.sleep(0.05)
        raise TestFailure("server did not start listening")

    def alive(self):
        return self.proc.poll() is None

    def stderr_text(self):
        self.err.flush()
        try:
            with open(self.err_path, "rb") as f:
                return f.read().decode(errors="replace")
        except OSError:
            return ""

    def asan_report(self):
        txt = self.stderr_text()
        m = re.search(r"(ERROR: AddressSanitizer.*?)(?:\n\n|\Z)", txt, re.S)
        if m:
            return "\n".join(m.group(1).splitlines()[:12])
        if "runtime error" in txt:
            return "\n".join(l for l in txt.splitlines() if "runtime error" in l)[:600]
        return None

    def cpu_seconds(self):
        # /proc is Linux-only; `ps -o time=` works on Linux and macOS ([[dd-]hh:]mm:ss[.cc])
        if os.path.exists(f"/proc/{self.proc.pid}/stat"):
            with open(f"/proc/{self.proc.pid}/stat") as f:
                fields = f.read().rsplit(")", 1)[1].split()
            ticks = os.sysconf(os.sysconf_names["SC_CLK_TCK"])
            return (int(fields[11]) + int(fields[12])) / ticks
        out = subprocess.run(["ps", "-o", "time=", "-p", str(self.proc.pid)],
                             capture_output=True, text=True).stdout.strip()
        days, _, clock = out.rpartition("-")
        seconds = 0.0
        for part in clock.split(":"):
            seconds = seconds * 60 + float(part)
        return seconds + (int(days) * 86400 if days else 0)

    def admin(self, line):
        self.proc.stdin.write((line + "\n").encode())
        self.proc.stdin.flush()

    def stop(self):
        if self.alive():
            try:
                self.proc.stdin and self.proc.stdin.close()   # Ctrl+D -> clean exit
            except OSError:
                pass
            try:
                # stdin is only the admin console on a terminal; otherwise SIGTERM
                # stops the server cleanly (see test server_stops_cleanly_on_signals).
                self.proc.wait(timeout=0.3)
            except subprocess.TimeoutExpired:
                self.proc.terminate()
                try:
                    self.proc.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    self.proc.kill()
                    self.proc.wait()
        self.out.close()
        self.err.close()

    def death_reason(self):
        rc = self.proc.returncode
        if rc is None:
            return None
        if rc < 0:
            return f"killed by signal {signal.Signals(-rc).name}"
        return f"exit code {rc}"


# --------------------------------------------------------------------------- clients


class Client:
    def __init__(self, server, nodelay=True):
        self.sock = socket.create_connection(("127.0.0.1", server.port), timeout=5)
        if nodelay:
            self.sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        self.buf = b""
        self.closed = False

    def send(self, data):
        if isinstance(data, str):
            data = data.encode()
        self.sock.sendall(data)

    def sendline(self, line):
        self.send(line + "\n")

    def _fill(self, timeout):
        r, _, _ = select.select([self.sock], [], [], max(timeout, 0))
        if not r:
            return False
        try:
            chunk = self.sock.recv(65536)
        except (ConnectionResetError, OSError):
            chunk = b""
        if not chunk:
            self.closed = True
            return False
        self.buf += chunk
        return True

    def readline(self, timeout=2.0):
        deadline = time.time() + timeout
        while b"\n" not in self.buf:
            remaining = deadline - time.time()
            if remaining <= 0 or self.closed:
                return None
            self._fill(remaining)
        line, self.buf = self.buf.split(b"\n", 1)
        return line.decode(errors="replace")

    def expect(self, expected, timeout=2.0, what=""):
        line = self.readline(timeout)
        check(line is not None, f"{what}: expected {expected!r}, got nothing (timeout/closed)")
        if isinstance(expected, re.Pattern):
            check(expected.fullmatch(line), f"{what}: expected /{expected.pattern}/, got {line!r}")
        else:
            check(line == expected, f"{what}: expected {expected!r}, got {line!r}")
        return line

    def read_all(self, duration):
        lines = []
        deadline = time.time() + duration
        while time.time() < deadline:
            line = self.readline(deadline - time.time())
            if line is None:
                if self.closed:
                    break
                continue
            lines.append(line)
        return lines

    def wait_closed(self, timeout=2.0):
        deadline = time.time() + timeout
        while not self.closed and time.time() < deadline:
            self._fill(deadline - time.time())
        return self.closed

    def close(self, rst=False):
        if rst:
            self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack("ii", 1, 0))
        self.sock.close()


def player(server, team="A"):
    c = Client(server)
    c.expect("BIENVENUE", what="welcome")
    c.sendline(team)
    nb = c.expect(re.compile(r"\d+"), what="nb-client")
    c.expect(f"{server.width} {server.height}", what="map size")
    c.nb_client = int(nb)
    return c


def graphic(server):
    c = Client(server)
    c.expect("BIENVENUE", what="welcome")
    c.sendline("GRAPHIC")
    return c


def cmd(c, line, timeout=3.0):
    c.sendline(line)
    resp = c.readline(timeout)
    check(resp is not None, f"no answer to {line!r}")
    return resp


VOIR_RE = re.compile(r"\{.*\}")
INV_RE = re.compile(r"\{nourriture \d+, linemate \d+, deraumere \d+, sibur \d+, "
                    r"mendiane \d+, phiras \d+, thystame \d+\}")

# --------------------------------------------------------------------------- tests

TESTS = []


def test(server_kwargs=None, start=True):
    def deco(fn):
        TESTS.append((fn.__name__, fn, server_kwargs or {}, start))
        return fn
    return deco


# ---- connection / handshake -------------------------------------------------------

@test(dict(width=10, height=8, clients=2))
def handshake_ok(srv):
    c = player(srv, "A")
    check(c.nb_client == 1, f"nb-client should be 1 after the first of 2 connections, got {c.nb_client}")
    c2 = player(srv, "A")
    check(c2.nb_client == 0, f"nb-client should be 0, got {c2.nb_client}")
    c3 = player(srv, "B")
    check(c3.nb_client == 1, "team B has its own slots")


@test()
def handshake_invalid_team_is_rejected(srv):
    c = Client(srv)
    c.expect("BIENVENUE")
    c.sendline("NOPE")
    line = c.readline(2)
    check(line is not None, "no answer to an unknown team name")
    check(c.wait_closed(2), "connection not closed after an unknown team name")


@test(dict(clients=1))
def handshake_team_full_gets_answer(srv):
    # The subject does not say what to do when the team is full. Valid: answer at once,
    # close the connection, or keep the client waiting (connection open) until a slot frees
    # up (handshake_full_team_waits_for_an_egg checks that the wait ends).
    a = player(srv, "A")
    c = Client(srv)
    c.expect("BIENVENUE")
    c.sendline("A")
    line = c.readline(1)
    if line is not None:
        check(re.fullmatch(r"\d+|ko", line), f"invalid answer to a full team: {line!r}")
    a.sendline("inventaire")
    check(INV_RE.fullmatch(a.readline(2) or ""), "other players are not served while a client waits")


def waits_on_full_team(srv, team):
    """Connects to a full team; True if the server keeps the client waiting (no answer)."""
    c = Client(srv)
    c.expect("BIENVENUE")
    c.sendline(team)
    waiting = c.readline(0.3) is None and not c.closed
    return c, waiting


@test(dict(clients=1, freq=1000))
def handshake_full_team_waits_for_an_egg(srv):
    # Design choice of this project: a client of a full team waits, without sending its team
    # name again, and gets in as soon as an egg of that team hatches (fork 42/t + 600/t).
    a = player(srv, "A")
    c, waiting = waits_on_full_team(srv, "A")
    if not waiting:
        warn_if_not(False, "the server does not keep clients of a full team waiting: test not applicable")
    check(cmd(a, "fork", 1) == "ok", "fork")
    nb = c.readline(2)
    check(nb is not None and re.fullmatch(r"\d+", nb),
          f"the waiting client did not get in when the egg hatched (got {nb!r})")
    check(c.readline(1) == f"{srv.width} {srv.height}", "map size after the wait")
    c.sendline("inventaire")
    check(INV_RE.fullmatch(c.readline(1) or ""), "the client that waited cannot play")


@test(dict(teams=("A", "B"), clients=1, freq=100))
def handshake_waiting_client_can_switch_team(srv):
    # While waiting on a full team, a new team name replaces the old one.
    player(srv, "A")
    c, waiting = waits_on_full_team(srv, "A")
    if not waiting:
        warn_if_not(False, "the server does not keep clients of a full team waiting: test not applicable")
    c.sendline("B")
    nb = c.readline(1)
    check(nb is not None and re.fullmatch(r"\d+", nb), f"switching to team B while waiting: got {nb!r}")
    check(c.readline(1) == f"{srv.width} {srv.height}", "map size after switching team")
    c.sendline("inventaire")
    check(INV_RE.fullmatch(c.readline(1) or ""), "the client cannot play after switching team")


@test(dict(freq=1))
def handshake_team_and_first_command_in_separate_packets(srv):
    # A normal client writes "<team>\n" and immediately its first commands.
    # readClientData() calls pop_all_commands() on every packet received while
    # the client is still in Handshake state, so the team name is discarded.
    c = Client(srv)
    c.expect("BIENVENUE")
    c.sendline("A")
    time.sleep(0.001)
    c.sendline("voir")
    first = c.readline(3)
    check(first is not None and first.isdigit(),
          f"team name lost when the first command arrives before the next tick (got {first!r})")


@test()
def handshake_team_and_commands_in_one_packet(srv):
    c = Client(srv)
    c.expect("BIENVENUE")
    c.send("A\nvoir\ninventaire\n")
    c.expect(re.compile(r"\d+"), what="nb-client")
    c.expect("10 10", what="map size")
    c.expect(VOIR_RE, what="voir")
    c.expect(INV_RE, what="inventaire")


@test()
def handshake_team_name_in_two_chunks(srv):
    c = Client(srv)
    c.expect("BIENVENUE")
    c.send("A")
    time.sleep(0.05)
    c.send("\n")
    c.expect(re.compile(r"\d+"), what="nb-client")


@test(dict(clients=1))
def reconnect_after_disconnect(srv):
    c = player(srv, "A")
    c.close()
    time.sleep(0.2)
    c2 = Client(srv)
    c2.expect("BIENVENUE")
    c2.sendline("A")
    line = c2.readline(2)
    warn_if_not(line is not None,
                "a disconnected player keeps its slot as a ghost (still on the map, still eating): "
                "no client of that team can connect until the ghost starves")


# ---- basic commands ---------------------------------------------------------------

@test()
def basic_commands(srv):
    c = player(srv, "A")
    check(cmd(c, "avance") == "ok", "avance")
    check(cmd(c, "droite") == "ok", "droite")
    check(cmd(c, "gauche") == "ok", "gauche")
    check(VOIR_RE.fullmatch(cmd(c, "voir")), "voir format")
    inv = cmd(c, "inventaire")
    check(INV_RE.fullmatch(inv), f"inventaire format: {inv!r}")
    check(cmd(c, "prend diamant") == "ko", "prend unknown object")
    check(cmd(c, "pose thystame") == "ko", "pose object we do not have")
    check(re.fullmatch(r"\d+", cmd(c, "connect_nbr")), "connect_nbr")
    check(cmd(c, "broadcast hi") == "ok", "broadcast")
    check(cmd(c, "expulse") in ("ok", "ko"), "expulse")
    check(cmd(c, "nimportequoi") == "ko", "unknown command")


@test()
def voir_level1_has_4_cells(srv):
    c = player(srv, "A")
    resp = cmd(c, "voir")
    check(resp.count(",") == 3, f"level 1 voir must have 4 cells: {resp!r}")
    warn_if_not(", " in resp or resp.count(",") == 0,
                f"voir cells are separated by ',' instead of ', ' as in the subject: {resp!r}")


@test(dict(freq=100))
def action_durations(srv):
    c = player(srv, "A")
    t0 = time.time()
    cmd(c, "avance")
    d = time.time() - t0
    check(0.06 <= d <= 0.2, f"avance should take 7/t = 0.07s, took {d:.3f}s")
    t0 = time.time()
    cmd(c, "inventaire")
    d = time.time() - t0
    check(d <= 0.06, f"inventaire should take 1/t = 0.01s, took {d:.3f}s")
    t0 = time.time()
    for _ in range(5):
        c.sendline("droite")
    for _ in range(5):
        check(c.readline(2) == "ok", "pipelined droite")
    d = time.time() - t0
    check(0.33 <= d <= 0.6, f"5 x droite should take ~0.35s, took {d:.3f}s")


@test(dict(freq=100))
def fork_takes_42_time_units(srv):
    c = player(srv, "A")
    t0 = time.time()
    check(cmd(c, "fork") == "ok", "fork")
    d = time.time() - t0
    check(0.40 <= d <= 0.6, f"fork should take 42/t = 0.42s, took {d:.3f}s")


@test(dict(freq=100))
def ten_pending_requests_max(srv):
    c = player(srv, "A")
    c.send("gauche\n" * 15)
    lines = c.read_all(1.6)
    oks = lines.count("ok")
    check(oks == 10, f"server must keep only 10 pending requests, answered {oks}")


@test(dict(width=1, height=1, clients=3))
def tiny_map_voir_sees_other_players(srv):
    a, b = player(srv, "A"), player(srv, "A")
    resp = cmd(a, "voir")
    check("player" in resp.split(",")[0], f"on a 1x1 map the other player must be visible: {resp!r}")
    del b


# ---- broadcast / expulse ----------------------------------------------------------

@test(dict(width=5, height=5))
def broadcast_is_received(srv):
    a, b = player(srv, "A"), player(srv, "B")
    a.sendline("broadcast hola que tal")
    msg = b.readline(2)
    check(msg is not None and re.fullmatch(r"message [0-8],hola que tal", msg), f"broadcast received as {msg!r}")
    check(a.readline(2) == "ok", "broadcast answer")


@test(dict(width=1, height=1, clients=3))
def expulse_pushes_everybody_with_number(srv):
    a, b, c = player(srv, "A"), player(srv, "A"), player(srv, "A")
    check(cmd(a, "expulse") == "ok", "expulse should be ok")
    got_b = b.readline(1)
    got_c = c.readline(1)
    check(got_b is not None and got_c is not None,
          f"every player on the tile must receive 'deplacement' (b={got_b!r}, c={got_c!r})")
    for got in (got_b, got_c):
        check(re.fullmatch(r"deplacement \S+", got), f"subject format is 'deplacement <K>': {got!r}")
    for got in (got_b, got_c):
        warn_if_not(re.fullmatch(r"deplacement [1-8]", got),
                    f"K is not a square number like broadcast: {got!r} (the subject does not say it must be)")


@test(dict(width=1, height=1, clients=3))
def expulse_on_1x1_players_stay_visible(srv):
    a, b = player(srv, "A"), player(srv, "A")
    cmd(a, "expulse")
    b.readline(0.5)
    resp = cmd(a, "voir")
    check("player" in resp.split(",")[0], f"expelled player vanished from the map: voir={resp!r}")


# ---- incantation ------------------------------------------------------------------

@test(dict(width=1, height=1, clients=1, freq=1000))
def incantation_level1(srv):
    a = player(srv, "A")      # 1x1 map: the tile always holds at least one linemate
    a.sendline("incantation")
    t0 = time.time()
    first = a.readline(2)
    d1 = time.time() - t0
    second = a.readline(2)
    check(first == "elevation en cours", f"first answer {first!r}")
    check(second == "niveau actuel : 2", f"second answer {second!r}")
    warn_if_not(d1 < 0.005 + 0.002, f"'elevation en cours' only sent after {d1*1000:.0f}ms (hidden 14/t delay)")


@test(dict(width=1, height=1, clients=1, freq=1000))
def client_sends_internal_incantation_end(srv):
    a = player(srv, "A")
    a.sendline("incantation_end")
    a.readline(1)
    time.sleep(0.2)
    check(srv.alive(), "a client sending 'incantation_end' crashes the server (null p->incantation)")


@test(dict(freq=1000))
def client_sends_internal_mort(srv):
    a = player(srv, "A")
    resp = cmd(a, "mort")
    check(resp == "ko", f"'mort' is internal; a client sending it gets {resp!r}")


# ---- eggs / fork ------------------------------------------------------------------

@test(dict(clients=1, freq=1000))
def fork_egg_hatches_and_accepts_client(srv):
    gfx = graphic(srv)
    gfx.read_all(0.3)
    a = player(srv, "A")
    check(cmd(a, "connect_nbr") == "0", "no free slot at first")
    check(cmd(a, "fork") == "ok", "fork")
    check(cmd(a, "connect_nbr") == "0", "egg not hatched yet")
    time.sleep(0.7)
    check(cmd(a, "connect_nbr") == "1", "egg hatched after 600/t")
    b = player(srv, "A")
    check(b.nb_client == 0, "nb-client after using the egg")
    events = gfx.read_all(0.3)
    check(any(e.startswith("pfk ") for e in events), "GUI missing pfk")
    check(any(e.startswith("enw ") for e in events), "GUI missing enw")
    check(any(e.startswith("eht ") for e in events), "GUI missing eht")
    check(any(e.startswith("ebo ") for e in events), "GUI missing ebo")


# ---- death ------------------------------------------------------------------------

@test(dict(freq=1000))
def player_dies_of_hunger(srv):
    a = player(srv, "A")
    t0 = time.time()
    lines = []
    while time.time() - t0 < 4:
        line = a.readline(4 - (time.time() - t0))
        if line is None:
            break
        lines.append(line)
        if line == "mort":
            break
    d = time.time() - t0
    check("mort" in lines, f"player never received 'mort' (got {lines[:5]})")
    check(1.1 <= d <= 1.6, f"10 food = 1260/t = 1.26s of life, died after {d:.2f}s")
    check(a.wait_closed(1), "connection should be closed after 'mort'")


# ---- graphic client ---------------------------------------------------------------

@test(dict(width=3, height=2, teams=("A", "B"), clients=1, freq=100))
def graphic_welcome_and_commands(srv):
    a = player(srv, "A")
    g = graphic(srv)
    lines = g.read_all(0.4)
    check(lines and lines[0] == "msz 3 2", f"first line {lines[:1]}")
    check("sgt 100" in lines, "sgt in welcome")
    check(sum(1 for l in lines if l.startswith("bct ")) == 6, "one bct per tile")
    check("tna A" in lines and "tna B" in lines, "tna lines")
    pnw = [l for l in lines if l.startswith("pnw ")]
    check(len(pnw) == 1, f"one pnw for the connected player: {pnw}")
    pid = pnw[0].split()[1]
    check(cmd(g, "msz") == "msz 3 2", "msz")
    check(re.fullmatch(r"bct 1 1( \d+){7}", cmd(g, "bct 1 1")), "bct")
    check(cmd(g, "bct 9 9") == "sbp", "bct out of map")
    check(cmd(g, "zzz") == "suc", "unknown command")
    check(re.fullmatch(rf"ppo {pid} \d \d [1-4]", cmd(g, f"ppo {pid}")), "ppo")
    check(cmd(g, f"plv {pid}") == f"plv {pid} 1", "plv")
    check(re.fullmatch(rf"pin {pid} \d \d( \d+){{7}}", cmd(g, f"pin {pid}")), "pin")
    check(cmd(g, "sst 500") == "sgt 500", "sst")
    check(cmd(g, "sgt") == "sgt 500", "sgt after sst")
    a.sendline("avance")
    ev = g.read_all(0.3)
    check(any(e.startswith(f"ppo {pid} ") for e in ev), f"GUI not told about the move: {ev}")
    b = player(srv, "B")
    ev = g.read_all(0.3)
    check(any(e.startswith("pnw ") for e in ev), "GUI not told about the new player")
    del b


@test(dict(freq=100))
def graphic_handshake_and_command_in_same_packet(srv):
    # "GRAPHIC" + a command in the same packet: the command is parsed while the
    # client is not yet flagged graphic -> Command::Unknown (player enum) ->
    # g_handlers[Unknown] is a null member pointer -> SEGV in handle_graphic_client.
    c = Client(srv)
    c.expect("BIENVENUE")
    c.send("GRAPHIC\nmsz\n")
    lines = c.read_all(0.5)
    check(srv.alive(), f"server crashed ({srv.death_reason()})")
    check(lines.count("msz 10 10") >= 2, f"msz should be answered after the welcome: {lines[:3]}")


@test(dict(freq=1))
def graphic_handshake_split_packets(srv):
    c = Client(srv)
    c.expect("BIENVENUE")
    c.sendline("GRAPHIC")
    time.sleep(0.001)
    c.sendline("msz")
    lines = c.read_all(2.5)
    check(lines and lines[0] == "msz 10 10", f"GUI handshake lost when the first command arrives in another packet: {lines[:2]}")


@test(dict(clients=1, freq=100))
def graphic_no_bogus_egg_hatch_for_normal_connections(srv):
    g = graphic(srv)
    g.read_all(0.3)
    player(srv, "A")
    ev = g.read_all(0.3)
    check(not any(e.startswith("eht ") for e in ev),
          f"GUI got an 'eht' for a normal (non-forked) connection: {[e for e in ev if e.startswith(('eht', 'ebo', 'pnw'))]}")


# ---- GFX protocol (protocol-gfx.pdf, RFC 4242 v1.1) -------------------------------
# Every line the server sends to a monitor must match one of these messages.
# #n / #e: the '#' is optional (the PDF writes it, most servers send the bare number).

GFX_MESSAGES = {
    "msz": ("msz X Y", r"msz \d+ \d+"),
    "bct": ("bct X Y q q q q q q q", r"bct \d+ \d+( \d+){7}"),
    "tna": ("tna N", r"tna \S+"),
    "pnw": ("pnw #n X Y O L N", r"pnw #?\d+ \d+ \d+ [1-4] [1-8] \S+"),
    "ppo": ("ppo #n X Y O", r"ppo #?\d+ \d+ \d+ [1-4]"),
    "plv": ("plv #n L", r"plv #?\d+ [1-8]"),
    "pin": ("pin #n X Y q q q q q q q", r"pin #?\d+ \d+ \d+( \d+){7}"),
    "pex": ("pex #n", r"pex #?\d+"),
    "pbc": ("pbc #n M", r"pbc #?\d+ .*"),
    "pic": ("pic X Y L #n #n ...", r"pic \d+ \d+ [1-8]( #?\d+)+"),
    "pie": ("pie X Y R", r"pie \d+ \d+ [01]"),
    "pfk": ("pfk #n", r"pfk #?\d+"),
    "pdr": ("pdr #n i", r"pdr #?\d+ [0-6]"),
    "pgt": ("pgt #n i", r"pgt #?\d+ [0-6]"),
    "pdi": ("pdi #n", r"pdi #?\d+"),
    "enw": ("enw #e #n X Y", r"enw #?\d+ #?\d+ \d+ \d+"),
    "eht": ("eht #e", r"eht #?\d+"),
    "ebo": ("ebo #e", r"ebo #?\d+"),
    "edi": ("edi #e", r"edi #?\d+"),
    "sgt": ("sgt T", r"sgt \d+"),
    "seg": ("seg N", r"seg \S+"),
    "smg": ("smg M", r"smg .*"),
    "suc": ("suc", r"suc"),
    "sbp": ("sbp", r"sbp"),
}
# position of X and Y in the message (word index), to check they are inside the map
GFX_XY = {"bct": 1, "pnw": 2, "ppo": 2, "pin": 2, "pic": 1, "pie": 1, "enw": 3}
GFX_ORIENT = {"N": 1, "E": 2, "S": 3, "W": 4}


def gfx_violations(lines, srv):
    """Lines that are not valid GFX messages (unknown, malformed, coordinates off the map)."""
    bad = []
    for line in lines:
        kind = line.split(" ", 1)[0]
        if kind not in GFX_MESSAGES:
            bad.append(f"unknown message {line!r}")
            continue
        fmt, pattern = GFX_MESSAGES[kind]
        if not re.fullmatch(pattern, line):
            bad.append(f"{line!r} does not match '{fmt}'")
            continue
        if kind in GFX_XY:
            w = line.split()
            x, y = int(w[GFX_XY[kind]]), int(w[GFX_XY[kind] + 1])
            if not (0 <= x < srv.width and 0 <= y < srv.height):
                bad.append(f"{line!r}: X Y outside the {srv.width}x{srv.height} map")
    return bad


def gfx_num(s):
    return s.lstrip("#")


@test(dict(width=6, height=5, teams=("A", "B"), clients=3, freq=100))
def gfx_every_message_matches_the_protocol(srv):
    # A short game with every kind of action; everything the monitor receives (welcome,
    # events and answers to its own requests) must follow the PDF's message formats.
    g = graphic(srv)
    lines = g.read_all(0.3)
    a, b = player(srv, "A"), player(srv, "B")
    for c, line in ((a, "avance"), (a, "droite"), (a, "gauche"), (a, "voir"), (a, "inventaire"),
                    (a, "pose nourriture"), (a, "prend nourriture"), (a, "broadcast hi there"),
                    (b, "fork"), (b, "expulse"), (b, "connect_nbr"), (b, "incantation")):
        c.sendline(line)
    lines += g.read_all(1.0)
    pid = None
    for l in lines:
        if l.startswith("pnw "):
            pid = gfx_num(l.split()[1])
    for req in ("msz", "bct 0 0", "bct 5 4", "mct", "tna", "sgt", "sst 100", "bct 6 0", "ppo",
                "nonsense", f"ppo {pid}", f"plv {pid}", f"pin {pid}"):
        g.sendline(req)
    lines += g.read_all(0.5)
    bad = gfx_violations(lines, srv)
    check(not bad, f"{len(bad)} invalid messages out of {len(lines)}:\n      " + "\n      ".join(bad[:8]))
    seen = {l.split(" ", 1)[0] for l in lines}
    missing = [k for k in ("msz", "sgt", "bct", "tna", "pnw", "ppo", "pdr", "pgt", "pin", "pbc", "pfk",
                           "enw", "suc", "sbp") if k not in seen]
    check(not missing, f"the monitor never received: {', '.join(missing)}")


@test(dict(width=4, height=3, teams=("A", "B"), clients=2, freq=100))
def gfx_welcome_follows_the_protocol(srv):
    # BIENVENUE, msz, sgt, bct (every tile), tna (every team), pnw (every player), enw (eggs)
    a = player(srv, "A")
    g = graphic(srv)
    lines = g.read_all(0.4)
    bad = gfx_violations(lines, srv)
    check(not bad, "invalid welcome lines:\n      " + "\n      ".join(bad[:5]))
    order = ["msz", "sgt", "bct", "tna", "pnw", "enw"]
    kinds = [l.split(" ", 1)[0] for l in lines]
    check(kinds[:2] == ["msz", "sgt"], f"welcome must start with msz, sgt: {lines[:2]}")
    ranks = [order.index(k) if k in order else -1 for k in kinds]
    check(-1 not in ranks, f"unexpected message in the welcome: {lines[ranks.index(-1)] if -1 in ranks else ''!r}")
    check(ranks == sorted(ranks), f"welcome blocks out of order (expected {' '.join(order)}): {kinds}")
    tiles = {tuple(l.split()[1:3]) for l in lines if l.startswith("bct ")}
    check(len(tiles) == 12, f"expected one bct for each of the 12 tiles, got {len(tiles)}")
    check(sorted(l for l in lines if l.startswith("tna ")) == ["tna A", "tna B"], "one tna per team")
    check(sum(l.startswith("pnw ") for l in lines) == 1, "one pnw for the connected player")
    a.sendline("inventaire")
    check(INV_RE.fullmatch(a.readline(2) or ""), "player still answered")


@test(dict(width=5, height=5, clients=1, freq=100))
def gfx_events_match_the_player_actions(srv):
    # ppo after avance/droite/gauche with the right values, pdr/pgt with resource number 0,
    # pin/bct with the values after the action, pbc with the message.
    g = graphic(srv)
    g.read_all(0.3)
    a = player(srv, "A")
    ev = g.read_all(0.3)
    pnw = [l for l in ev if l.startswith("pnw ")]
    check(pnw, "no pnw for the new player")
    _, n, x, y, o, lvl, team = pnw[0].split()
    n, x, y, o = gfx_num(n), int(x), int(y), int(o)
    check(lvl == "1" and team == "A", f"pnw level/team: {pnw[0]!r}")

    def step(line):
        check(cmd(a, line) == "ok", f"{line} failed")
        return g.read_all(0.15)

    dx, dy = {1: (0, -1), 2: (1, 0), 3: (0, 1), 4: (-1, 0)}[o]
    ev = step("avance")
    x, y = (x + dx) % 5, (y + dy) % 5
    check(f"ppo {n} {x} {y} {o}" in [l.replace("#", "") for l in ev], f"avance: expected 'ppo {n} {x} {y} {o}', got {ev}")
    ev = step("droite")
    o = o % 4 + 1
    check(f"ppo {n} {x} {y} {o}" in [l.replace("#", "") for l in ev], f"droite: expected 'ppo {n} {x} {y} {o}', got {ev}")
    ev = step("gauche")
    o = (o - 2) % 4 + 1
    check(f"ppo {n} {x} {y} {o}" in [l.replace("#", "") for l in ev], f"gauche: expected 'ppo {n} {x} {y} {o}', got {ev}")

    g.sendline(f"bct {x} {y}")
    tile = [int(v) for v in g.expect(re.compile(rf"bct {x} {y}( \d+){{7}}"), what="bct").split()[3:]]
    inv = re.findall(r"\d+", cmd(a, "inventaire"))
    food = int(inv[0])
    ev = [l.replace("#", "") for l in step("pose nourriture")]
    check(f"pdr {n} 0" in ev, f"pose: expected 'pdr {n} 0', got {ev}")
    pin = [l.split()[2:5] for l in ev if l.startswith(f"pin {n} ")]
    check([str(x), str(y), str(food - 1)] in pin or [str(x), str(y), str(food - 2)] in pin,  # a tick may eat one
          f"pose: pin must show the new inventory ({food - 1} food) at {x} {y}: {pin}")
    bct = [l for l in ev if l.startswith(f"bct {x} {y} ")]
    check(bct and int(bct[0].split()[3]) == tile[0] + 1, f"pose: bct must show the new tile food {tile[0] + 1}: {bct}")
    ev = [l.replace("#", "") for l in step("prend nourriture")]
    check(f"pgt {n} 0" in ev, f"prend: expected 'pgt {n} 0', got {ev}")
    check(any(l.startswith(f"bct {x} {y} {tile[0]} ") for l in ev), f"prend: bct must show the tile food {tile[0]}: {ev}")
    ev = [l.replace("#", "") for l in step("broadcast zappy rocks")]
    check(f"pbc {n} zappy rocks" in ev, f"broadcast: expected 'pbc {n} zappy rocks', got {ev}")


@test(dict(width=5, height=5, clients=1, freq=1000))
def gfx_fork_egg_lifecycle(srv):
    # fork -> pfk #n (at the start of the fork) ... enw #e #n X Y (end, 42/t)
    # -> eht #e (egg hatched) -> new player in the egg: ebo #e, pnw #e X Y O 1 N
    g = graphic(srv)
    g.read_all(0.2)
    a = player(srv, "A")
    pnw = [l for l in g.read_all(0.2) if l.startswith("pnw ")]
    check(pnw, "no pnw")
    n, x, y = gfx_num(pnw[0].split()[1]), pnw[0].split()[2], pnw[0].split()[3]
    t0 = time.time()
    a.sendline("fork")
    pfk_at = enw_at = None
    egg = None
    deadline = time.time() + 1.0
    while time.time() < deadline and enw_at is None:
        l = g.readline(deadline - time.time())
        if l is None:
            break
        l = l.replace("#", "")
        if l == f"pfk {n}" and pfk_at is None:
            pfk_at = time.time() - t0
        if l.startswith("enw "):
            enw_at = time.time() - t0
            _, egg, parent, ex, ey = l.split()
            check(parent == n and (ex, ey) == (x, y), f"enw must be 'enw #e {n} {x} {y}', got {l!r}")
    check(pfk_at is not None, "no 'pfk' for the fork")
    check(enw_at is not None, "no 'enw' at the end of the fork")
    check(egg != n, "the egg reuses the number of its parent")
    ev = [l.replace("#", "") for l in g.read_all(0.9)]    # 600/t = 0.6s
    check(f"eht {egg}" in ev, f"no 'eht {egg}' when the egg hatched (600/t): {ev[:6]}")
    b = player(srv, "A")                                   # only free slot: the egg
    ev = [l.replace("#", "") for l in g.read_all(0.2)]
    check(f"ebo {egg}" in ev, f"no 'ebo {egg}' when a player connects through the egg: {ev}")
    new = [l for l in ev if l.startswith(f"pnw {egg} {x} {y} ")]
    check(new and ev.index(f"ebo {egg}") < ev.index(new[0]), f"expected 'ebo {egg}' then 'pnw {egg} {x} {y} O 1 A': {ev}")
    del b
    warn_if_not(pfk_at < 0.035, f"'pfk' is only sent at the end of the fork ({pfk_at * 1000:.0f}ms, fork = 42ms): "
                                "the event table lists 'Fork' (pfk) and 'End of the fork' (enw) separately")


@test(dict(width=5, height=5, clients=1, freq=1000))
def gfx_player_death_sends_pdi(srv):
    g = graphic(srv)
    g.read_all(0.2)
    a = player(srv, "A")
    pnw = [l for l in g.read_all(0.2) if l.startswith("pnw ")]
    check(pnw, "no pnw")
    n = gfx_num(pnw[0].split()[1])
    ev = [l.replace("#", "") for l in g.read_all(1.6)]    # 10 food = 1260/t = 1.26s
    check(f"pdi {n}" in ev, f"no 'pdi {n}' when the player starved (got {[l for l in ev if l[:3] in ('pdi', 'edi')]})")
    check(ev.count(f"pdi {n}") == 1, f"'pdi {n}' sent {ev.count(f'pdi {n}')} times")
    del a


@test(dict(clients=2, freq=100))
def gfx_every_monitor_gets_the_events(srv):
    g1, g2 = graphic(srv), graphic(srv)
    g1.read_all(0.3)
    g2.read_all(0.1)
    a = player(srv, "A")
    a.sendline("droite")
    e1 = [l for l in g1.read_all(0.3) if l.startswith(("pnw ", "ppo "))]
    e2 = [l for l in g2.read_all(0.1) if l.startswith(("pnw ", "ppo "))]
    check(e1 and e1 == e2, f"both monitors must get the same events: {e1} / {e2}")


@test(dict(clients=2, freq=100))
def gfx_messages_never_reach_ai_clients(srv):
    g = graphic(srv)
    g.read_all(0.2)
    a, b = player(srv, "A"), player(srv, "A")
    for line in ("avance", "droite", "pose nourriture", "prend nourriture", "fork"):
        a.sendline(line)
    got = a.read_all(0.8) + b.read_all(0.1)
    leaked = [l for l in got if l.split(" ", 1)[0] in GFX_MESSAGES]
    check(not leaked, f"AI clients received monitor messages: {leaked[:5]}")


@test(dict(clients=1, freq=100))
def gfx_sst_changes_the_game_speed(srv):
    # sst T -> "sgt T" and the actions now take their time in units of 1/T
    g = graphic(srv)
    a = player(srv, "A")
    g.read_all(0.3)                                        # welcome + events of the connection
    resp = cmd(g, "sst 20")
    check(resp == "sgt 20", f"sst 20 must answer 'sgt 20', got {resp!r}")
    t0 = time.time()
    check(cmd(a, "avance") == "ok", "avance")
    d = time.time() - t0
    check(0.3 <= d <= 0.6, f"avance takes 7/t: 0.35s at t=20, took {d:.2f}s")
    g.sendline("sgt")
    got = g.read_all(0.3)                                  # the ppo of the avance comes first
    check("sgt 20" in got, f"sgt after sst 20 must answer 'sgt 20': {got}")


# ---- robustness -------------------------------------------------------------------

@test()
def garbage_and_binary_input(srv):
    c = Client(srv)
    c.expect("BIENVENUE")
    c.send(b"\x00\xff\xfe garbage \x00\n\n\n")
    a = player(srv, "A")
    a.send(b"\x00\x01\x02\n" + b"\xff" * 100 + b"\n" + b"\n" * 5)
    a.read_all(0.3)
    check(srv.alive(), "server died on binary input")
    check(cmd(a, "inventaire").startswith("{"), "server still answers")


@test()
def huge_line_without_newline(srv):
    a = player(srv, "A")
    chunk = b"A" * 65536
    for _ in range(80):   # ~5 MB without '\n'
        a.send(chunk)
    time.sleep(0.3)
    check(srv.alive(), "server died receiving a 5MB line")
    b = player(srv, "B")
    check(cmd(b, "inventaire").startswith("{"), "server still answers other clients")


@test(dict(clients=10, freq=100))
def abrupt_disconnects(srv):
    for _ in range(40):
        c = Client(srv)
        c.readline(1)
        c.send("A\nvoir\nvoir\nvoir\ninventaire\n")
        c.close(rst=True)
    for _ in range(10):
        a = player(srv, "B")
        a.send("voir\n" * 10)
        time.sleep(0.02)
        a.close(rst=True)
    time.sleep(1.0)
    check(srv.alive(), f"server died after abrupt disconnects ({srv.death_reason()})")


@test(dict(clients=40, freq=100))
def peer_closed_while_server_has_pending_output(srv):
    # The server never uses MSG_NOSIGNAL / SIG_IGN: writing to a socket closed by
    # the peer raises SIGPIPE and kills the whole server.
    for _ in range(20):
        a = player(srv, "A")
        a.send("voir\n" * 10)
        a.sock.shutdown(socket.SHUT_RD)
        a.close()
        time.sleep(0.05)
        if not srv.alive():
            break
    time.sleep(0.5)
    check(srv.alive(), f"server died ({srv.death_reason()})")


@test(dict(width=300, height=300, clients=2, freq=100))
def slow_graphic_client_does_not_freeze_server(srv):
    # Blocking sockets + send() of the whole buffer: a GUI that does not read
    # (here: initial map of 300x300 tiles ~2.5MB) blocks the whole server.
    g = Client(srv)
    g.readline(2)
    g.sock.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 4096)
    g.sendline("GRAPHIC")
    time.sleep(1.0)                # let the handshake happen on its own tick
    g.send("mct\n" * 40)     # ~40 x 2.5MB of map content that is never read
    time.sleep(1.0)
    check(srv.alive(), f"server died ({srv.death_reason()})")
    a = player(srv, "A")
    t0 = time.time()
    a.sendline("inventaire")
    resp = a.readline(3)
    d = time.time() - t0
    g.close()
    check(resp is not None, "player gets no answer while a GUI does not read (server blocked in send())")
    check(d < 1.0, f"answer took {d:.2f}s")


@test(dict(freq=100))
def no_active_wait(srv):
    time.sleep(0.3)
    c0 = srv.cpu_seconds()
    time.sleep(2.0)
    used = srv.cpu_seconds() - c0
    check(used < 0.5, f"idle server burns {used/2*100:.0f}% CPU (poll() with timeout 0 = active wait)")


@test(dict(keep_stdin=False), start=True)
def server_runs_without_terminal(srv):
    time.sleep(1.0)
    check(srv.alive(), "server exits immediately when stdin is not a terminal "
                       "(e.g. './server ... < /dev/null' or launched from a script)")


@test(dict(freq=100))
def admin_stdin_eof_on_pipe(srv):
    # When stdin is not a terminal it is not the admin console (Ctrl+D only means
    # "close the server" on a terminal): closing the pipe must neither stop nor
    # break the server.
    srv.proc.stdin.close()
    time.sleep(0.5)
    check(srv.alive(), f"server stopped when its stdin pipe was closed ({srv.death_reason()})")
    c = player(srv, "A")
    c.sendline("inventaire")
    check(INV_RE.fullmatch(c.readline(3) or ""), "server stops answering after its stdin pipe was closed")


@test(dict(freq=100))
def server_stops_cleanly_on_signals(srv):
    # Ctrl+C (SIGINT), kill (SIGTERM) and Ctrl+\ (SIGQUIT) must close the server like
    # Ctrl+D on the admin console: leave the main loop and exit with code 0.
    results = []
    for sig in (signal.SIGINT, signal.SIGTERM, signal.SIGQUIT):
        s = srv if sig == signal.SIGINT else Server(freq=100)
        try:
            player(s, "A")                       # with a connected client
            t0 = time.time()
            s.proc.send_signal(sig)
            try:
                s.proc.wait(timeout=3)
            except subprocess.TimeoutExpired:
                results.append(f"{sig.name}: still running after 3s")
                continue
            if s.proc.returncode != 0:
                results.append(f"{sig.name}: {s.death_reason()}")
            elif time.time() - t0 > 1.0:
                results.append(f"{sig.name}: took {time.time() - t0:.1f}s to stop")
            report = s.asan_report()
            if report:
                results.append(f"{sig.name}: sanitizer error on exit\n{report}")
        finally:
            if s is not srv:
                s.stop()
    check(not results, "server does not stop cleanly on signals:\n      " + "\n      ".join(results))


@test(dict(clients=60, freq=100))
def many_clients(srv):
    clients = [player(srv, "A") for _ in range(60)]
    for c in clients:
        c.sendline("inventaire")
    for c in clients:
        check(INV_RE.fullmatch(c.readline(3) or ""), "every client gets an answer")


# ---- command line -----------------------------------------------------------------

@test(dict(clients=3))
def monitor_shows_teams_levels_inventories(srv):
    """tools/zappy_monitor.py (graphic protocol) lists every team with its players."""
    a1, a2, b1 = player(srv, "A"), player(srv, "A"), player(srv, "B")
    time.sleep(0.2)
    r = subprocess.run([sys.executable, str(ROOT / "tools" / "zappy_monitor.py"), "-p", str(srv.port), "--once"],
                       capture_output=True, text=True, timeout=15)
    out = r.stdout
    check(r.returncode == 0, f"monitor exit code {r.returncode}: {r.stderr[-300:]}")
    check(re.search(r"TEAM A\s+2/2", out), "monitor does not show 'TEAM A 2/2':\n" + out)
    check(re.search(r"TEAM B\s+1/1", out), "monitor does not show 'TEAM B 1/1':\n" + out)
    rows = re.findall(r"^\s+#\d+\s+(\d+)((?:\s+\d+){7})\s+\(\d+,\d+\)", out, re.M)
    check(len(rows) == 3, "expected 3 player rows (level + 7 inventory numbers):\n" + out)
    check(all(lvl == "1" for lvl, _ in rows), "every player should be level 1:\n" + out)
    for c in (a1, a2, b1):
        c.close()


def run_server_args(args, timeout=3):
    env = dict(os.environ, ASAN_OPTIONS="detect_leaks=0")
    try:
        p = subprocess.run([str(SERVER), *args], cwd=ROOT, env=env, stdin=subprocess.PIPE,
                           capture_output=True, timeout=timeout)
        return p.returncode, (p.stdout + p.stderr).decode(errors="replace")
    except subprocess.TimeoutExpired:
        return None, ""


@test(start=False)
def command_line_errors(_):
    port = str(free_port())
    bad = [
        [],
        ["-p", "abc", "-x", "10", "-y", "10", "-n", "A", "-c", "1", "-t", "100"],
        ["-p", "70000", "-x", "10", "-y", "10", "-n", "A", "-c", "1", "-t", "100"],
        ["-p", port, "-x", "0", "-y", "10", "-n", "A", "-c", "1", "-t", "100"],
        ["-p", port, "-x", "10", "-y", "-3", "-n", "A", "-c", "1", "-t", "100"],
        ["-p", port, "-x", "10", "-y", "10", "-n", "-c", "1", "-t", "100"],
        ["-p", port, "-x", "10", "-y", "10", "-n", "A", "-c", "0", "-t", "100"],
        ["-p", port, "-x", "10", "-y", "10", "-n", "A", "-c", "1", "-t", "0"],
        ["-p", port, "-x", "10", "-y", "10", "-n", "GRAPHIC", "-c", "1", "-t", "100"],
        ["-p", port, "-x", "10", "-x", "20", "-y", "10", "-n", "A", "-c", "1", "-t", "100"],
        ["-p", port, "-x", "10", "-y", "10", "-n", "A", "-c", "1", "-t", "100", "-z"],
        ["-p", port, "-x", "10", "-y", "10", "-n", "A", "-c", "1", "-t", "100", "extra"],
        ["-p", port, "-x", "99999999999", "-y", "10", "-n", "A", "-c", "1", "-t", "100"],
    ]
    problems = []
    for args in bad:
        rc, out = run_server_args(args)
        if rc is None:
            problems.append(f"{args}: server started (expected an error)")
        elif rc <= 0 or "AddressSanitizer" in out:
            problems.append(f"{args}: rc={rc}")
    check(not problems, "bad command lines accepted or crashed:\n      " + "\n      ".join(problems))


@test(start=False)
def command_line_duplicate_team_names(_):
    rc, out = run_server_args(["-p", str(free_port()), "-x", "5", "-y", "5", "-n", "A", "A", "-c", "1", "-t", "100"], timeout=1.5)
    check(rc not in (None, 0) or "AddressSanitizer" in out,
          "duplicate team names ('-n A A') are accepted (first team silently overwritten, its eggs leak on the map)")


@test(start=False)
def command_line_default_time(_):
    rc, _ = run_server_args(["-p", str(free_port()), "-x", "5", "-y", "5", "-n", "A", "-c", "1"], timeout=1.5)
    warn_if_not(rc is None, "subject: 't' defaults to 100, but -t is mandatory ('missing arguments')")


@test(start=False)
def command_line_port_in_use(_):
    with socket.socket() as s:
        s.bind(("0.0.0.0", 0))
        s.listen()
        port = s.getsockname()[1]
        rc, out = run_server_args(["-p", str(port), "-x", "5", "-y", "5", "-n", "A", "-c", "1", "-t", "100"])
    check(rc not in (None, 0) and "AddressSanitizer" not in out, f"port already used: rc={rc}")


# --------------------------------------------------------------------------- runner


# Tests that measure durations or CPU time: under the load of the parallel run they may
# fail without a real bug, so a failure or warning of these is confirmed by running the
# test again alone, after the others.
TIMING_TESTS = {
    "action_durations", "fork_takes_42_time_units", "incantation_level1", "player_dies_of_hunger",
    "gfx_fork_egg_lifecycle", "handshake_full_team_waits_for_an_egg", "gfx_sst_changes_the_game_speed", "gfx_player_death_sends_pdi",
    "slow_graphic_client_does_not_freeze_server", "no_active_wait", "server_stops_cleanly_on_signals",
}
SERVER_MAY_EXIT = ("server_runs_without_terminal", "server_stops_cleanly_on_signals")


def run_one(index):
    name, fn, kwargs, start = TESTS[index]
    srv = None
    status, detail = "PASS", ""
    t0 = time.time()
    try:
        if start:
            srv = Server(**kwargs)
        fn(srv)
    except TestFailure as e:
        status, detail = "FAIL", str(e)
    except TestWarning as e:
        status, detail = "WARN", str(e)
    except Exception as e:   # unexpected exception in the test = failure
        status, detail = "FAIL", f"{type(e).__name__}: {e}\n" + traceback.format_exc(limit=2)
    if srv is not None:
        alive = srv.alive()
        asan = srv.asan_report()
        if not alive and name not in SERVER_MAY_EXIT:
            status = "FAIL"
            detail = (detail + "\n      " if detail else "") + f"server died: {srv.death_reason()}"
        if asan:
            status = "FAIL"
            detail = (detail + "\n      " if detail else "") + "sanitizer report:\n" + asan
        srv.stop()
    return {"name": name, "status": status, "detail": detail, "seconds": round(time.time() - t0, 2)}


def print_result(r, note=""):
    print(f"[{r['status']}] {r['name']} ({r['seconds']:.1f}s){note}")
    for line in r["detail"].splitlines():
        print(f"      {line}")
    sys.stdout.flush()


def main():
    if not SERVER.exists():
        print(f"{SERVER} not found: run 'make' first")
        return 2
    ap = argparse.ArgumentParser(description="zappy server integration tests")
    ap.add_argument("filter", nargs="?", help="only run tests whose name contains this text")
    ap.add_argument("--json", help="write a JSON report to this file")
    ap.add_argument("--list", action="store_true", help="print the test names (matching the filter) and exit")
    ap.add_argument("-j", "--jobs", type=int, default=int(os.environ.get("JOBS", 0)) or min(8, os.cpu_count() or 1),
                    help="tests run at the same time (default: number of CPUs, at most 8; -j 1 = one by one)")
    opts = ap.parse_args()
    flt = opts.filter
    if opts.list:
        print("\n".join(name for name, *_ in TESTS if not flt or flt in name))
        return 0
    selected = [i for i, (name, *_) in enumerate(TESTS) if not flt or flt in name]
    t_start = time.time()
    by_index = {}
    if opts.jobs <= 1 or len(selected) <= 1:
        for i in selected:
            by_index[i] = run_one(i)
            print_result(by_index[i])
    else:
        import concurrent.futures
        import multiprocessing
        ctx = multiprocessing.get_context("fork")
        with concurrent.futures.ProcessPoolExecutor(max_workers=opts.jobs, mp_context=ctx) as pool:
            # the timing tests are the slowest ones: start them first so the run ends sooner
            order = sorted(selected, key=lambda i: TESTS[i][0] not in TIMING_TESTS)
            futures = {pool.submit(run_one, i): i for i in order}
            for fut in concurrent.futures.as_completed(futures):
                i = futures[fut]
                try:
                    by_index[i] = fut.result()
                except Exception as e:   # the worker process itself died
                    by_index[i] = {"name": TESTS[i][0], "status": "FAIL", "seconds": 0,
                                   "detail": f"test runner process failed: {type(e).__name__}: {e}"}
                print_result(by_index[i])
        recheck = [i for i in selected if TESTS[i][0] in TIMING_TESTS and by_index[i]["status"] != "PASS"]
        if recheck:
            # again without the load of the other tests (only these few run at the same time)
            print(f"\n---- {len(recheck)} timing test(s) did not pass under load: running them again without the others")
            with concurrent.futures.ProcessPoolExecutor(max_workers=len(recheck), mp_context=ctx) as pool:
                futures = {pool.submit(run_one, i): i for i in recheck}
                for fut in concurrent.futures.as_completed(futures):
                    i = futures[fut]
                    try:
                        by_index[i] = fut.result()
                    except Exception:
                        pass   # keep the first result
                    print_result(by_index[i], "  (rerun)")
    report = [by_index[i] for i in selected]
    results = {"PASS": [], "FAIL": [], "WARN": []}
    for r in report:
        results[r["status"]].append(r["name"])
    print(f"\n==== Integration tests: {len(results['PASS'])} passed, "
          f"{len(results['WARN'])} warnings, {len(results['FAIL'])} failed "
          f"({time.time() - t_start:.1f}s, {max(1, opts.jobs)} jobs) ====")
    for n in results["FAIL"]:
        print(f"  failed: {n}")
    for n in results["WARN"]:
        print(f"  warning: {n}")
    if opts.json:
        with open(opts.json, "w") as f:
            json.dump({"suite": "integration", "tests": report}, f, indent=1)
    return 1 if results["FAIL"] else 0


if __name__ == "__main__":
    sys.exit(main())
