"""Known bugs used by tests/html_report.py.

Each bug lists the tests that detect it, where the broken code lives and a possible fix.
Code locations are found by *anchors* (a piece of the source line), not by line numbers,
so the report keeps pointing at the right place when the files change. When no anchor of a
bug is found any more, the report says so (the code was probably rewritten or fixed).

  scope: list of {file, anchors: [substring, ...], before, after, note}
  fix:   explanation (plain text)
  patch: suggested code (shown as-is, diff-like)
"""

BUGS = [
    # ------------------------------------------------------------------ P0
    {
        "id": "gfx-null-handler",
        "priority": "P0",
        "title": "GUI crash when GRAPHIC and a command arrive in the same packet",
        "tests": ["graphic_handshake_and_command_in_same_packet"],
        "why": "Commands are hashed when they are queued. `GRAPHIC\\nmsz\\n` queues `msz` while "
               "`graphic_client` is still false, so it is hashed as a player command (Unknown). "
               "After the handshake the queue is handled by `handle_graphic_client`, which calls "
               "`g_handlers[Unknown]`: a null member-function pointer -> SEGV.",
        "scope": [
            {"file": "srcs/Player/Player.cpp", "anchors": ["tmp.cmd = hashString(tmp.cmd_name, this->graphic_client);"],
             "note": "hashed with the flag that is still false"},
            {"file": "srcs/Game/Game.cpp", "anchors": ["p->set_graphic_client(true);"], "after": 7,
             "note": "becomes graphic but the queued commands keep their player hash"},
            {"file": "srcs/Game/Game.cpp", "anchors": ["(this->*g_handlers[cmd.cmd])(graphic_client)"],
             "note": "called without checking that the handler exists"},
        ],
        "fix": "Re-hash the queued commands when the client switches to graphic, and never call a "
               "missing handler.",
        "patch": """// Game::try2handshake, right after set_graphic_client(true) and pop_command():
p->rehash_queue();          // new helper: for each queued cmd: cmd.cmd = hashGraphic(cmd.cmd_name)

// Game::handle_graphic_client
auto h = g_handlers.find(cmd.cmd);
if (h == g_handlers.end() || h->second == nullptr)
    graphic_client->set_send_buffer("suc\\n");
else
    graphic_client->set_send_buffer((this->*(h->second))(graphic_client));""",
    },
    {
        "id": "internal-commands",
        "priority": "P0",
        "title": "Clients can send the internal commands incantation_end and mort",
        "tests": ["client_sends_internal_incantation_end", "client_sends_internal_mort",
                  "clients_cannot_send_internal_commands"],
        "why": "`hashPlayer` maps the network strings `incantation_end` and `mort` to internal "
               "commands. `incantation_end` then dereferences `p->incantation`, which is null -> SEGV.",
        "scope": [
            {"file": "srcs/Messages/Messages.cpp",
             "anchors": ['if (str == "incantation_end") return Command::IncantationEnd;',
                         'if (str == "mort") return Command::Mort;'],
             "note": "internal commands reachable from the network"},
            {"file": "srcs/Game/Handlers/Incantation.cpp",
             "anchors": ["for (Player *incantationPlayer : p->incantation->players)"],
             "note": "crash site (p->incantation == nullptr)"},
        ],
        "fix": "Remove both lines from `hashPlayer`. Internal commands are only queued by the server "
               "itself (it builds the Command_Data directly), so they must not have a network name.",
        "patch": """ Command hashPlayer(const std::string &str) {
     ...
     if (str == "incantation") return Command::IncantationBgn;
-    if (str == "incantation_end") return Command::IncantationEnd;
     if (str == "fork") return Command::Fork;
     if (str == "connect_nbr") return Command::ConnectNbr;
-    if (str == "mort") return Command::Mort;
     return Command::Unknown;
 }""",
    },
    {
        "id": "active-wait",
        "priority": "P0",
        "title": "Active wait: poll() with a 0 ms timeout burns a whole CPU",
        "tests": ["no_active_wait"],
        "why": "The main loop calls `run_tick()` and `poll(..., 0)` back to back forever. The subject "
               "forbids busy waiting.",
        "scope": [
            {"file": "srcs/TCPServer/TCPServer.cpp", "anchors": ["poll(pollFds.data(), pollFds.size(), 0)"],
             "note": "timeout 0 = return immediately"},
            {"file": "srcs/main.cpp", "anchors": ["while (!game.get_end())"], "after": 3},
        ],
        "fix": "Sleep inside poll() until the next tick is due.",
        "patch": """// Game: how long until the next tick
int Game::ms_until_next_tick() {
    auto left = (last_tick + tick_interval) - std::chrono::high_resolution_clock::now();
    auto ms = std::chrono::duration_cast<std::chrono::milliseconds>(left).count();
    return ms > 0 ? (int)ms : 0;
}

// TCPServer::inputOutputComms
int pollRet = poll(pollFds.data(), pollFds.size(), game.ms_until_next_tick());""",
    },
    {
        "id": "blocking-send",
        "priority": "P0",
        "title": "A client that does not read freezes the whole server",
        "tests": ["slow_graphic_client_does_not_freeze_server"],
        "why": "`send()` is called on a blocking socket with the whole buffer, its return value is "
               "ignored and the buffer is cleared. Once the kernel buffer of a client that does not "
               "read is full, `send()` blocks and no other client is served.",
        "scope": [
            {"file": "srcs/TCPServer/TCPServer.cpp",
             "anchors": ["send(pollFds[i].fd, players[pollFds[i].fd]->get_send_buffer().c_str()",
                         "players[pollFds[i].fd]->clear_send_buffer();"],
             "note": "return value ignored, buffer always cleared"},
            {"file": "srcs/TCPServer/TCPServer.cpp", "anchors": ["addToPoll(clientFd, POLLIN | POLLOUT);"],
             "note": "POLLOUT always requested"},
        ],
        "fix": "Sockets must stay blocking (subject), so only call send() when poll() reported "
               "POLLOUT, send a bounded chunk, and keep what was not sent. poll() guarantees that a "
               "send of at most the free space does not block; a chunk of a few KB is safe in practice.",
        "patch": """if (pollFds[i].revents & POLLOUT) {
    Player *pl = players.at(pollFds[i].fd);
    std::string &out = pl->get_send_buffer();          // return a reference
    if (!out.empty()) {
        size_t chunk = std::min<size_t>(out.size(), 4096);
        ssize_t n = send(pollFds[i].fd, out.data(), chunk, MSG_NOSIGNAL);
        if (n > 0)
            out.erase(0, n);                           // keep the unsent part
        else if (n < 0 && errno != EINTR)
            disconnectClient(&i);
    }
}
// and in every loop: pollFds[i].events = POLLIN | (buffer.empty() ? 0 : POLLOUT);""",
    },
    {
        "id": "handshake-split",
        "priority": "P0",
        "title": "Handshake lost when the client data arrives in several packets",
        "tests": ["handshake_team_and_first_command_in_separate_packets", "graphic_handshake_split_packets"],
        "why": "While the client is in the Handshake state, every received packet first empties its "
               "command queue. If the team name arrived in a previous packet and the tick has not "
               "processed it yet, it is thrown away and the client never gets an answer.",
        "scope": [
            {"file": "srcs/TCPServer/TCPServer.cpp",
             "anchors": ["players[pollFds[*idx].fd]->pop_all_commands();"], "before": 1, "after": 2},
        ],
        "fix": "Remove the `pop_all_commands()` call: the queue is consumed by `try2handshake()`.",
        "patch": """-        if (players[pollFds[*idx].fd]->get_state() == Player_States::Handshake) {
-            players[pollFds[*idx].fd]->pop_all_commands();
-        }
         players[pollFds[*idx].fd]->add_buffer_or_parse_msg(std::string(buffer, readBytes));""",
    },
    {
        "id": "expulse-iterator",
        "priority": "P0",
        "title": "expulse modifies the player list it is iterating",
        "tests": ["expulse_pushes_every_player_on_the_tile", "expulse_pushes_everybody_with_number",
                  "gfx_expulse_sends_pex_and_ppo"],
        # expulse_pushes_everybody_with_number also checks the message format (deplacement-number)
        "detail_re": r"was not pushed|must receive 'deplacement'|not told the new position",
        "why": "The range-for walks `old_tile.get_players_list()` (a reference) and erases from it with "
               "`remove_player_from_team`. Erasing shifts the vector: one player out of two is "
               "skipped and the loop can read past `end()`.",
        "scope": [
            {"file": "srcs/Game/Handlers/Expulse.cpp",
             "anchors": ["for (Player* player : old_tile.get_players_list())"], "after": 8},
        ],
        "fix": "Copy the list first, then move the players.",
        "patch": """std::vector<Player *> to_push = old_tile.get_players_list();   // copy
for (Player *player : to_push) {
    if (player == p || !player->get_handshake())                 // skip self and eggs
        continue;
    if (&old_tile != &new_tile) {                                 // 1-wide/1-high map
        old_tile.remove_player_from_team(player);
        new_tile.add_player_to_team(player);
    }
    ...
}""",
    },
    {
        "id": "stdin-not-tty",
        "priority": "P0",
        "title": "Server stops when stdin is not a terminal",
        "tests": ["server_runs_without_terminal", "admin_stdin_eof_on_pipe"],
        "why": "stdin is always added to poll() as the admin console. With `< /dev/null`, from a "
               "script or a service manager, read() returns 0 at once and the server shuts down "
               "('Ctrl + D').",
        "scope": [
            {"file": "srcs/TCPServer/Admin.cpp", "anchors": ["addToPoll(fd, POLLIN);"], "before": 2, "after": 4,
             "note": "stdin always polled"},
            {"file": "srcs/TCPServer/Admin.cpp", "anchors": ["if (readBytes <= 0) { // Ctrl + D"], "after": 4,
             "note": "EOF = shut down the server"},
        ],
        "fix": "Only use stdin as the admin console when it is a terminal. On EOF of a non-terminal "
               "stdin, stop polling it instead of closing the server.",
        "patch": """void TCPServer::addAdminToPoll() {
    if (!isatty(STDIN_FILENO))
        return;                                   // no admin console
    ...
}

// readAdminData: on EOF from a pipe, just stop listening to it
if (readBytes <= 0) {
    if (isatty(STDIN_FILENO)) { game.set_end(true); return false; }
    pollFds.erase(pollFds.begin() + *idx); --(*idx);
    return true;
}""",
    },
    {
        "id": "no-clean-shutdown",
        "priority": "P2",
        "title": "Ctrl+C / kill do not close the server cleanly",
        "tests": ["server_stops_cleanly_on_signals"],
        "why": "Without a handler, SIGINT/SIGTERM/SIGQUIT kill the process on the spot: sockets "
               "are not closed and nothing is freed. Ctrl+D only exists when stdin is a terminal.",
        "scope": [
            {"file": "srcs/main.cpp", "anchors": ["while (!game.get_end()"], "before": 2, "after": 4},
        ],
        "fix": "Install a handler (sigaction, without SA_RESTART so poll() returns EINTR) that "
               "only sets a flag, and leave the main loop when it is set.",
        "patch": """static volatile sig_atomic_t g_stop_signal = 0;
static void stop_handler(int sig) { g_stop_signal = sig; }

struct sigaction sa = {};
sa.sa_handler = stop_handler;            // sa_flags = 0: no SA_RESTART
sigaction(SIGINT, &sa, NULL);
sigaction(SIGTERM, &sa, NULL);

while (!game.get_end() && !g_stop_signal) { ... }""",
    },
    # ------------------------------------------------------------------ P1
    {
        "id": "deplacement-number",
        "priority": "P2",
        "title": "deplacement sends an absolute N/S/E/W (subject is ambiguous)",
        "tests": ["expulse_message_uses_direction_number", "expulse_pushes_everybody_with_number"],
        "detail_re": r"square number|deplacement \d",
        "why": "Not a hard requirement: the subject only says K is 'the direction of the square "
               "where the player comes from'. Same letter K as broadcast's square number, and a "
               "player never learns its absolute orientation (it hatches oriented at random), so "
               "an absolute N/S/E/W is hard for the AI to use. A number relative to the pushed "
               "player, like broadcast, is the safer reading.",
        "scope": [
            {"file": "srcs/Game/Handlers/Expulse.cpp",
             "anchors": ['comming_from = "S";', 'comming_from = "W";', 'coming_from = "S";', 'coming_from = "W";'],
             "note": "absolute letters"},
            {"file": "srcs/Game/Handlers/Expulse.cpp",
             "anchors": ['player->set_send_buffer("deplacement " + comming_from + "\\n");',
                         'player->set_send_buffer("deplacement " + coming_from + "\\n");']},
        ],
        "fix": "Compute the side the push comes from relative to each pushed player's orientation.",
        "patch": """// push direction of p (dy, dx); the pushed player was hit from the opposite side
static int push_square(char victim_dir, char pusher_dir) {
    const std::string order = "NWSE";        // counter-clockwise
    int from = (order.find(pusher_dir) + 2) % 4;        // side the push comes from
    int rel  = (from - (int)order.find(victim_dir) + 4) % 4;
    static const int square[4] = {1, 3, 5, 7};          // front, left, back, right
    return square[rel];
}
player->set_send_buffer("deplacement " + std::to_string(push_square(player->get_dir(), p->get_dir())) + "\\n");""",
    },
    {
        "id": "expulse-1x1",
        "priority": "P1",
        "title": "expulse on a 1-wide or 1-high map removes players from the map",
        "tests": ["expulse_on_1x1_map_keeps_players_on_tile", "expulse_on_1x1_players_stay_visible"],
        "why": "When the destination tile wraps around to the same tile, the player is added to "
               "`new_tile` (no-op, already there) and then removed from `old_tile`, the same tile. "
               "The player is no longer on any tile.",
        "scope": [
            {"file": "srcs/Game/Handlers/Expulse.cpp",
             "anchors": ["new_tile.add_player_to_team(player);", "old_tile.remove_player_from_team(player);"]},
        ],
        "fix": "Remove first and add after, or skip the move when `&old_tile == &new_tile`.",
        "patch": """old_tile.remove_player_from_team(player);
new_tile.add_player_to_team(player);   // works also when old_tile == new_tile""",
    },
    {
        "id": "broadcast-rounding",
        "priority": "P1",
        "title": "Broadcast direction is wrong for ~12% of positions",
        "tests": ["sound_direction_exhaustive", "broadcast_direction"],
        "why": "`dda()` walks the line towards the receiver with doubles and returns them as "
               "`std::pair<int,int>`: the conversion truncates towards zero, so negative or .5+ "
               "coordinates land on the wrong neighbour square.",
        "scope": [
            {"file": "srcs/Game/Handlers/Broadcast.cpp",
             "anchors": ["double inc_x = dx / (double)step;", "return (std::pair<int, int>(y, x));"],
             "before": 1, "after": 1},
        ],
        "fix": "Do not walk the line: take the shortest torus vector from the receiver to the "
               "emitter, pick the sector from its angle, and rotate by the receiver's orientation.",
        "patch": """int Game::sound_square(Player *from, Player *to) {
    int dx = from->get_x() - to->get_x(), dy = from->get_y() - to->get_y();
    if (dx == 0 && dy == 0) return 0;
    if (abs(dx) * 2 > map_width)  dx -= (dx > 0 ? map_width : -map_width);
    if (abs(dy) * 2 > map_height) dy -= (dy > 0 ? map_height : -map_height);
    // sector 0..7, counter-clockwise starting at north (y grows south)
    double a = atan2(-(double)dx, -(double)dy);           // 0 = north, + = west
    int sector = (int)std::lround(a / (M_PI / 4)) & 7;
    int facing = std::string("NWSE").find(to->get_dir()) * 2;
    return ((sector - facing + 8) % 8) + 1;               // 1 = front""",
    },
    {
        "id": "incantation-one-caller",
        "priority": "P1",
        "title": "Incantation needs every player to send 'incantation'",
        "tests": ["incantation_two_players_only_one_calls"],
        "why": "In the subject one player starts the ritual and every player of the same level on "
               "the tile is elevated. Here each player must join by sending `incantation` itself; "
               "otherwise the ritual fails because `players.size()` is smaller than required.",
        "scope": [
            {"file": "srcs/Game/Handlers/Incantation.cpp", "anchors": ["incantation.join(p);"],
             "note": "only the caller joins"},
            {"file": "srcs/Game/Handlers/Incantation.cpp",
             "anchors": ["if (p->incantation->players.size() != (size_t)p->incantation->requirements.nbr_of_players) { // incantation failed"]},
        ],
        "fix": "When the ritual starts, add every player of that level on the tile to it, and send "
               "them `elevation en cours` too.",
        "patch": """Incantation &inc = incantations.back();
for (Player *other : map[p->get_y()][p->get_x()].get_players_list())
    if (other->get_handshake() && other->get_level() == p->get_level() && !other->incantation) {
        inc.join(other);
        other->incantation = &inc;
        other->append_send_buffer("elevation en cours\\n");
    }""",
    },
    {
        "id": "incantation-en-cours",
        "priority": "P1",
        "title": "'elevation en cours' is not sent immediately; ritual lasts 314/t",
        "tests": ["incantation_answers_elevation_en_cours_immediately", "incantation_level1"],
        "why": "The immediate answer is commented out and only sent after an extra internal step "
               "of 14 ticks, so the ritual takes 14 + 300 ticks instead of 300.",
        "scope": [
            {"file": "srcs/Game/Game.cpp", "anchors": ["action_time_table[IncantationStart] = 14;"]},
            {"file": "srcs/Player/Handlers/Incantation.cpp",
             "anchors": ['//send_buffer = "elevation en cours\\n";', 'send_buffer = "elevation en cours\\n";']},
        ],
        "fix": "Answer `elevation en cours` in `IncantationBgn`, set the IncantationStart time to 0 "
               "(or merge the step) and keep IncantationEnd at 300.",
        "patch": """-    action_time_table[IncantationStart] = 14;
+    action_time_table[IncantationStart] = 0;

 void Player::IncantationBgn(Incantation &incantation) {
     ...
-    //send_buffer = "elevation en cours\\n";
+    send_buffer += "elevation en cours\\n";
 }
 void Player::IncantationStart() {
     ...
-    send_buffer = "elevation en cours\\n";
 }""",
    },
    {
        "id": "incantation-overwrite",
        "priority": "P1",
        "title": "Incantation answers overwrite pending output",
        "tests": ["incantation_does_not_overwrite_pending_output"],
        "why": "`send_buffer = ...` replaces whatever was waiting to be sent (e.g. the answer to the "
               "previous command, a broadcast message).",
        "scope": [
            {"file": "srcs/Player/Handlers/Incantation.cpp",
             "anchors": ['send_buffer = "elevation en cours\\n";',
                         'send_buffer = "niveau actuel : "+ std::to_string(level) +"\\n";']},
        ],
        "fix": "Append instead of assigning.",
        "patch": """-    send_buffer = "niveau actuel : "+ std::to_string(level) +"\\n";
+    send_buffer += "niveau actuel : " + std::to_string(level) + "\\n";""",
    },
    {
        "id": "try2start-enum",
        "priority": "P1",
        "title": "try2start_action compares with the GUI enum",
        "tests": ["try2start_action_uses_incantation_start_time"],
        "why": "`Command::Incantation_start` is the GUI command (`pic`), not the player's internal "
               "`IncantationStart`. The condition is never true, so the ritual timer starts at "
               "`now` for each player instead of the shared start time.",
        "scope": [
            {"file": "srcs/Game/Game.cpp", "anchors": ["Command::Incantation_start)"], "after": 1},
        ],
        "fix": "Use the right enum value.",
        "patch": """-    if (player->get_current_command().cmd == Command::Incantation_start)
+    if (player->get_current_command().cmd == Command::IncantationStart)""",
    },
    {
        "id": "remove-incantation",
        "priority": "P1",
        "title": "Tile::remove_incantation does not remove the ritual",
        "tests": ["tile_remove_incantation", "dead_player_inside_incantation_cleans_tile"],
        "why": "The old version copied each Incantation (so the address never matched) and erased "
               "from the map of levels. If this test still fails after the rewrite, check the "
               "caller: `remove_player` must also clear `p->incantation` of the remaining players "
               "and the empty ritual must not let new players join without the stone check.",
        "scope": [
            {"file": "srcs/Game/Tile.cpp", "anchors": ["void Tile::remove_incantation(Incantation *incantation)"],
             "after": 9},
            {"file": "srcs/Game/Game.cpp", "anchors": ["p->incantation->remove(p);"], "before": 1, "after": 7},
            {"file": "srcs/Game/Handlers/Incantation.cpp",
             "anchors": ["if (!incantation.isFilled() && !incantation.in_course) { //join available incantation"],
             "note": "joins without checking stones"},
        ],
        "fix": "Erase the exact element from `incantations[level]`, and after removing a dead "
               "player delete the ritual when it is empty.",
        "patch": """void Tile::remove_incantation(Incantation *inc) {
    IncantationList &list = incantations[inc->level];
    for (auto it = list.begin(); it != list.end(); ++it)
        if (&*it == inc) { list.erase(it); return; }
}""",
    },
    {
        "id": "full-team",
        "priority": "P1",
        "title": "Connecting to a full team: invalid answer or the client is lost",
        "tests": ["handshake_team_full_gets_answer", "handshake_full_team_gets_an_answer",
                  "handshake_full_team_waits_for_an_egg", "handshake_waiting_client_can_switch_team"],
        "why": "The subject does not say what to do when the team is full. Answering at once, closing, "
               "or keeping the client waiting until an egg hatches (this project's choice) are all "
               "fine; this fails when the answer is invalid, the team name is dropped, or the "
               "waiting client never gets in / cannot switch team.",
        "scope": [
            {"file": "srcs/Game/Game.cpp", "anchors": ["if (teams[p->get_current_command().cmd_name].get_avail_conns() > 0) {"]},
            {"file": "srcs/Game/Game.cpp", "anchors": ["/* if (!p->handshakeNotified) { // opcion 1 comentar"],
             "after": 5, "note": "answer commented out"},
        ],
        "fix": "Keep the team name queued and mark the client as waiting; only a client that is "
               "already waiting has its queue replaced by new data (a new team name).",
        "patch": """// Game::try2handshake, team full:
    p->handshakeNotified = true;      // waiting for a free slot

// TCPServer::readClientData:
    if (pl->get_state() == Player_States::Handshake && pl->handshakeNotified)
        pl->pop_all_commands();       // a new team name replaces the old one""",
    },
    {
        "id": "voir-format",
        "priority": "P1",
        "title": "voir: cells separated by ',' instead of ', '",
        "tests": ["voir_format_matches_subject", "voir_level1_has_4_cells"],
        "why": "The subject example is `{nourriture, player sibur, phiras phiras, }`: cells are "
               "separated by a comma and a space.",
        "scope": [
            {"file": "srcs/Game/Handlers/Voir.cpp",
             "anchors": ['content_tile += this->map[y_coord][x_coord].voir_tile(p) + ",";'], "before": 1, "after": 1},
            {"file": "srcs/Game/Handlers/Voir.cpp", "anchors": ["content_tile.erase(content_tile.end() - 1);"]},
        ],
        "fix": "Join the cells with `\", \"`.",
        "patch": """std::vector<std::string> cells;
... cells.push_back(map[y_coord][x_coord].voir_tile(p));
std::string out = "{";
for (size_t i = 0; i < cells.size(); ++i)
    out += (i ? ", " : "") + cells[i];
p->set_send_buffer(out + "}\\n");""",
    },
    {
        "id": "voir-eggs",
        "priority": "P1",
        "title": "voir shows unborn eggs as 'egg'",
        "tests": ["voir_shows_eggs_as_players_or_hides_them"],
        "why": "`egg` is not an object of the protocol; AI clients do not expect it.",
        "scope": [
            {"file": "srcs/Game/Tile.cpp", "anchors": ['content_tile += " egg";'], "before": 1, "after": 2},
        ],
        "fix": "Skip players that have not completed the handshake (or show them as `player`).",
        "patch": """-        if (!player->get_handshake())
-            content_tile += " egg";
-        else
-            content_tile += " player";
+        if (player->get_handshake())
+            content_tile += " player";""",
    },
    {
        "id": "bogus-eht",
        "priority": "P1",
        "title": "GUI receives 'eht' (egg hatched) for normal connections",
        "tests": ["initial_players_do_not_emit_egg_hatch_events",
                  "graphic_no_bogus_egg_hatch_for_normal_connections"],
        "why": "`Player::handshake` sets `was_forked = true` for every connection, so the first "
               "tick sends `eht #n` for players that were never forked.",
        "scope": [
            {"file": "srcs/Player/Player.cpp", "anchors": ["this->was_forked = true;"],
             "note": "set for every handshake"},
            {"file": "srcs/Player/Player.cpp", "anchors": ["if (is_hatched() && was_forked) {"], "after": 2},
        ],
        "fix": "Do not touch `was_forked` in `handshake()`; only `fork` sets it.",
        "patch": """-    this->was_forked = true;""",
    },
    {
        "id": "mort-repeated",
        "priority": "P1",
        "title": "mort / pdi sent again every tick until the client is gone",
        "tests": ["graphic_player_death_is_sent_once"],
        "why": "`run_tick` calls `_Mort` for every dead player on every tick until the socket is "
               "flushed and closed.",
        "scope": [
            {"file": "srcs/Game/Game.cpp", "anchors": ["_Mort(player);"], "before": 1, "after": 1},
        ],
        "fix": "Remember that the death was notified.",
        "patch": """if (player->get_dead()) {
    if (!player->death_notified) { player->death_notified = true; _Mort(player); }
    continue;
}""",
    },
    {
        "id": "duplicate-teams",
        "priority": "P1",
        "title": "Duplicate team names are accepted",
        "tests": ["team_duplicate_names", "command_line_duplicate_team_names"],
        "why": "`-n a a` creates the team twice: the second `Team` overwrites the first one in the "
               "map and the eggs of the first one leak.",
        "scope": [
            {"file": "srcs/Parser/Parser.cpp", "anchors": ["this->teams_names.push_back(flags->flags[pos_flag].args[i]);"],
             "before": 5},
            {"file": "srcs/Game/Game.cpp", "anchors": ["this->teams[name] = Team(name, parser->getTeamsMembersLimit(), this);"]},
        ],
        "fix": "Reject the command line when a name is repeated.",
        "patch": """std::string name = flags->flags[pos_flag].args[i];
if (std::find(teams_names.begin(), teams_names.end(), name) != teams_names.end()) {
    std::cerr << "server: duplicate team name \\"" << name << "\\"" << std::endl;
    cleanup_parser(flags);
    exit(EXIT_FAILURE);
}
this->teams_names.push_back(name);""",
    },
    {
        "id": "default-time",
        "priority": "P1",
        "title": "-t is mandatory (subject: optional, default 100)",
        "tests": ["command_line_default_time"],
        "why": "The parser exits with 'missing arguments' when `-t` is not given.",
        "scope": [
            {"file": "srcs/Parser/Parser.cpp", "anchors": ["this->time_freq == -1"], "before": 4, "after": 1},
        ],
        "fix": "Default to 100 instead of failing.",
        "patch": """+    if (this->time_freq == -1)
+        this->time_freq = 100;
     if (this->port == -1 || ... ||
-        this->teams_members_limit == -1 ||
-        this->time_freq == -1
+        this->teams_members_limit == -1
     ) {""",
    },
    {
        "id": "first-food",
        "priority": "P1",
        "title": "A food unit is eaten on the first tick",
        "tests": ["inventory_shows_10_food_at_start"],
        "why": "`ticks_until_eat` starts at 0, so the first tick eats one unit: `inventaire` right "
               "after connecting shows 9 food.",
        "scope": [
            {"file": "srcs/Player/Player.cpp", "anchors": ["this->ticks_until_eat = 0;"]},
            {"file": "srcs/Player/Player.cpp", "anchors": ["if (--ticks_until_eat <= 0) {"]},
        ],
        "fix": "Start with a full food period.",
        "patch": """-    this->ticks_until_eat = 0;
+    this->ticks_until_eat = FOOD_TICKS;""",
    },
    {
        "id": "ghost-players",
        "priority": "P1",
        "title": "Disconnected players stay in the game as ghosts",
        "tests": ["reconnect_after_disconnect"],
        "why": "A player that closes the connection is only flagged as disconnected: it keeps "
               "eating, keeps executing its queue, and its slot cannot be reused cleanly.",
        "scope": [
            {"file": "srcs/Game/Game.cpp", "anchors": ["p->set_disconnect(true); //set full players as disconnected to allow reconnect"],
             "before": 3},
        ],
        "fix": "Kill the player (send `pdi` to the GUI) or turn it back into an egg, and clear its "
               "command queue.",
        "patch": """} else {
    p->set_dead(true);          // handled by the normal death path
    p->clear_queue();
}""",
    },
    {
        "id": "gfx-welcome-eggs",
        "priority": "P1",
        "title": "GUI welcome does not list the eggs laid by fork",
        "tests": ["gfx_welcome_lists_laid_eggs"],
        "why": "The protocol's monitor connection ends with `enw #e #n X Y` for each egg. The "
               "welcome only lists 'players' that are disconnected *and* hatched: an egg laid by "
               "`fork` (not hatched for 600/t) is missing, a disconnected ghost player is listed "
               "as an egg, and #n is the egg's own number instead of the player that laid it.",
        "scope": [
            {"file": "srcs/Game/Game.cpp",
             "anchors": ["if (player->get_disconnected() && player->is_hatched()) {"], "before": 3, "after": 3},
        ],
        "fix": "List every egg that no client took yet (`!get_handshake()`), and remember the "
               "parent's number when `fork` creates the egg.",
        "patch": """// Player: int parent_id = -1;   set in Game::_Fork: egg->parent_id = p->get_id();
for (auto &[teamname, team] : teams)
    for (Player *egg : team.get_team_players())
        if (!egg->get_handshake() && !egg->get_dead())
            welcome += gr_egg_laid_by_player(egg->get_id(), egg->parent_id,
                                             egg->get_y(), egg->get_x());""",
    },
    {
        "id": "gfx-pfk-timing",
        "priority": "P2",
        "title": "pfk is sent at the end of the fork instead of the start",
        "tests": ["gfx_fork_egg_lifecycle"],
        "why": "The event table has two events: 'Fork' (`pfk #n`, when the player starts laying) "
               "and 'End of the fork' (`enw`, 42/t later). Both are sent together when the fork "
               "ends, so the monitor cannot show the player laying the egg.",
        "scope": [
            {"file": "srcs/Game/Handlers/Fork.cpp", "anchors": ["send2grclients(gr_player_fork(p->get_id()));"],
             "after": 1},
            {"file": "srcs/Game/Game.cpp", "anchors": ["void Game::try2start_action(Player *player) {"], "after": 7},
        ],
        "fix": "Send `pfk` when the fork action starts and keep `enw` in `_Fork`.",
        "patch": """// Game::try2start_action, when the action starts
if (player->get_current_command().cmd == Command::Fork)
    send2grclients(gr_player_fork(player->get_id()));

// Game::_Fork
-    send2grclients(gr_player_fork(p->get_id()));""",
    },
    # ------------------------------------------------------------------ P2
    {
        "id": "is-empty",
        "priority": "P2",
        "title": "Inventory::is_empty returns true when any item is missing",
        "tests": ["inventory_is_empty_semantics"],
        "why": "It returns true as soon as one resource is 0, so an inventory with only food is "
               "'empty'.",
        "scope": [
            {"file": "srcs/Inventory/Inventory.cpp", "anchors": ["bool	Inventory::is_empty() const"], "after": 17},
        ],
        "fix": "Empty means every resource is 0.",
        "patch": """bool Inventory::is_empty() const {
    return nourriture <= 0 && linemate <= 0 && deraumere <= 0 && sibur <= 0
        && mendiane <= 0 && phiras <= 0 && thystame <= 0;
}""",
    },
    {
        "id": "max-level",
        "priority": "P1",
        "title": "incantation at level 8 reads uninitialised requirements",
        "tests": ["incantation_at_max_level_is_ko"],
        "why": "`incantation_lvl_reqs[8]` does not exist: `operator[]` inserts a default "
               "`Incantation_Reqs` whose fields are not initialised.",
        "scope": [
            {"file": "inc/Game/Incantation.hpp", "anchors": ["Incantation_Reqs() {};"]},
            {"file": "srcs/Game/Handlers/Incantation.cpp",
             "anchors": ["Incantation_Reqs &requirements = incantation_lvl_reqs[p->get_level()];"]},
        ],
        "fix": "Answer `ko` at level 8 and zero-initialise the struct.",
        "patch": """Incantation_Reqs() : nbr_of_players(0), linemate_req(0), deraumere_req(0), sibur_req(0),
                     mendiane_req(0), phiras_req(0), thystame_req(0) {}

// Game::_IncantationBgn
if (incantation_lvl_reqs.find(p->get_level()) == incantation_lvl_reqs.end()) {
    p->set_send_buffer("ko\\n");
    return;
}""",
    },
    {
        "id": "expulse-eggs",
        "priority": "P1",
        "title": "expulse pushes eggs and answers ok when only eggs share the tile",
        "tests": ["expulse_does_not_push_eggs"],
        "why": "Eggs are Player objects that have not done the handshake. The loop only skips the "
               "caller, so eggs are moved and the answer is `ok` even if no player was pushed.",
        "scope": [
            {"file": "srcs/Game/Handlers/Expulse.cpp", "anchors": ["if (player != p)"], "before": 2, "after": 2},
        ],
        "fix": "Skip players that have not completed the handshake.",
        "patch": """-        if (player != p)
+        if (player != p && player->get_handshake())""",
    },
    {
        "id": "gui-number-parsing",
        "priority": "P2",
        "title": "GUI commands accept numbers with trailing garbage",
        "tests": ["graphic_ids_with_trailing_garbage"],
        "why": "`std::stoi` stops at the first non-digit, so `bct 1x 2y` is read as `bct 1 2` "
               "instead of answering `sbp`. Same pattern in the other GUI handlers that read numbers.",
        "scope": [
            {"file": "srcs/Game/GraphicHandlers/GrContent_tile.cpp",
             "anchors": ["x = std::stoi(splitted_args[0]);", "y = std::stoi(splitted_args[1]);"]},
        ],
        "fix": "Parse strictly: the whole argument must be a number.",
        "patch": """static bool parse_int(const std::string &s, int &out) {
    size_t used = 0;
    try { out = std::stoi(s, &used); } catch (...) { return false; }
    return used == s.size();
}
if (!parse_int(splitted_args[0], x) || !parse_int(splitted_args[1], y))
    return "sbp\\n";""",
    },
    {
        "id": "crlf-spaces",
        "priority": "P2",
        "title": "'\\r\\n' line endings and repeated spaces are not accepted",
        "tests": ["player_crlf_line_endings", "player_command_with_multiple_spaces"],
        "why": "Only `\\n` is stripped (`avance\\r` is unknown) and the command is split on the first "
               "space only.",
        "scope": [
            {"file": "srcs/Player/Player.cpp", "anchors": ["this->msg_to_parse.pop_back();"], "before": 1},
            {"file": "srcs/Player/Player.cpp", "anchors": ['size_t pos = trimmed_cmd.find(" ");'], "after": 5},
        ],
        "fix": "Strip a trailing `\\r` and trim the argument.",
        "patch": """while (!msg_to_parse.empty() && (msg_to_parse.back() == '\\n' || msg_to_parse.back() == '\\r'))
    msg_to_parse.pop_back();
...
tmp.args = trimmed_cmd.substr(trimmed_cmd.find_first_not_of(' ', pos));""",
    },
]


def by_test():
    """test name -> first bug that lists it"""
    out = {}
    for bug in BUGS:
        for t in bug["tests"]:
            out.setdefault(t, bug)
    return out


def bug_for(test, detail=""):
    """The bug behind a failure. A test can check several bugs: then the failure message
    decides, through the optional "detail_re" of each bug that lists the test."""
    import re
    candidates = [b for b in BUGS if test in b["tests"]]
    if len(candidates) > 1:
        for b in candidates:
            if b.get("detail_re") and re.search(b["detail_re"], detail or ""):
                return b
        plain = [b for b in candidates if not b.get("detail_re")]
        if plain:
            return plain[0]
    return candidates[0] if candidates else None
