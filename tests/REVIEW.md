# Zappy server – review and test report

Branch `tests-and-review`. Reviewed against `en.subject.pdf` (v4.1) and the GFX protocol (RFC 4242 v1.1).

## How to run

```sh
make            # server (built with -fsanitize=address, as in the original Makefile)
make unit       # tests/unit/*.cpp  -> ./unit_tests   (white-box, links the server objects)
make integration# tests/integration/test_server.py   (starts ./server, simulates AI + GFX clients)
make test       # both + HTML report of the failures: test-results/report.html
./unit_tests expulse                                   # filter by name
python3 tests/integration/test_server.py graphic_      # filter by name
```

The report groups the failing tests by bug and shows, for each one, the test output, the
current code that broke (highlighted excerpts) and a possible fix. The bug knowledge it uses
is in `tests/report_bugs.py`: when you find a new bug, add an entry there.

Each run is also appended to `.test-history.json` (local, not versioned). From it the report
lists the tests fixed in the last 30 days (with the commits that touched the code in between)
and marks tests that passed in the previous run as `NEW` failures. Delete the file to start over.

Result at the time of the review: **unit 46 passed / 16 failed**, **integration 20 passed / 13 failed / 5 warnings**
(after merging `main` on 2026-12-10: unit 14 failed, integration 13 failed; `remove_incantation` and
stdin `POLLHUP` were fixed upstream).
Every failing test documents a bug below. No production code was changed.

## Critical (crash, freeze, or rule of the subject broken)

| # | Bug | Where | Test |
|---|-----|-------|------|
| 1 | **Remote crash**: a GUI sending `GRAPHIC\n<cmd>\n` in one packet. The command is parsed before the client is flagged graphic, so it becomes `Command::Unknown` (player enum); `g_handlers[Unknown]` is a null member pointer → SEGV. | `Game::handle_graphic_client`, `Player::add_command` | `graphic_handshake_and_command_in_same_packet` |
| 2 | **Remote crash**: a player sending `incantation_end` (internal pseudo-command exposed by `hashPlayer`) → null `p->incantation` dereference. `mort` is also accepted from clients. | `Messages.cpp:hashPlayer`, `Incantation.cpp:112` | `client_sends_internal_incantation_end`, `client_sends_internal_mort`, `clients_cannot_send_internal_commands` |
| 3 | **Active wait** (forbidden by the subject): `poll(..., 0)` in a tight loop, ~100% CPU while idle. | `TCPServer::inputOutputComms`, `main` | `no_active_wait` |
| 4 | **Whole server blocks** on one slow client: blocking `send()` of the full buffer (forbidden to use non-blocking sockets, so only send what `POLLOUT` allows and keep the rest). A GUI that does not read freezes everybody; new clients don't even get `BIENVENUE`. `send()` return value is ignored and the buffer is always cleared (data loss on partial send). | `TCPServer::inputOutputComms` | `slow_graphic_client_does_not_freeze_server` |
| 5 | **Handshake lost** when the team name and the first command arrive in different packets before the next tick: `readClientData` calls `pop_all_commands()` on every packet in Handshake state, so the next line is taken as team name → `ko` + kick. Same for `GRAPHIC`. | `TCPServer::readClientData` | `handshake_team_and_first_command_in_separate_packets`, `graphic_handshake_split_packets` |
| 6 | Server **exits at start-up when stdin is not a terminal** (`< /dev/null`, nohup, scripts): `read(0)` returns 0 → "Closing server". With a closed pipe it is the opposite: `POLLHUP` is never handled. | `TCPServer::readAdminData`, `inputOutputComms` | `server_runs_without_terminal`, `admin_stdin_eof_on_pipe` |
| 7 | `expulse` erases from the vector it iterates (range-for) → every 2nd player is skipped and the loop reads past the new `end()` (UB). | `Expulse.cpp:41-54` | `expulse_pushes_every_player_on_the_tile`, `expulse_pushes_everybody_with_number` |
| 8 | Missing deliverables: the subject requires binaries `client` and `gfx` and Makefile rules `client`, `server`, `gfx`. Only the server exists here. | `Makefile` | – |

## Game rules / protocol (subject not respected)

| # | Bug | Where | Test |
|---|-----|-------|------|
| 9 | `deplacement <K>` (ambiguous, warning only): the server sends an absolute letter `N/S/E/W`; a square number like broadcast is easier for the AI. | `Expulse.cpp` | `expulse_message_uses_direction_number` |
| 10 | On a 1-wide/1-high map, expelled players vanish from the tile list (added to the same tile, then removed) → invisible to `voir`/incantation. | `Expulse.cpp` | `expulse_on_1x1_map_keeps_players_on_tile`, `expulse_on_1x1_players_stay_visible` |
| 11 | Broadcast direction wrong in ~12% of cases: `dda()` truncates (`int(double)`) instead of rounding, so the "last square crossed" is sometimes the wrong neighbour (e.g. receiver (0,0) N, emitter (3,9) on 10x10 → 8 instead of 7). | `Broadcast.cpp:dda` | `sound_direction_exhaustive` |
| 12 | Incantation: subject says one player starts it and every player of that level on the tile is elevated. Here each participant must send `incantation` within 14/t, otherwise `ko`. | `Incantation.cpp` | `incantation_two_players_only_one_calls` |
| 13 | `elevation en cours` must be sent immediately; it is sent after a hidden 14/t delay and the ritual takes 314/t instead of 300/t. | `init_action_time_map`, `Player::IncantationStart` | `incantation_answers_elevation_en_cours_immediately`, `incantation_level1` |
| 14 | `Player::IncantationStart/End` do `send_buffer = ...` (overwrite) instead of appending → pending messages (broadcasts, etc.) are lost. | `Player/Handlers/Incantation.cpp` | `incantation_does_not_overwrite_pending_output` |
| 15 | `try2start_action` compares with `Command::Incantation_start` (GUI enum) instead of `Command::IncantationStart`: the shared incantation start time is never applied. | `Game.cpp:343` | `try2start_action_uses_incantation_start_time` |
| 16 | `Tile::remove_incantation` iterates by value (`auto inc`) so `&inc` never matches, and would `erase` from the **map** of levels, not from the list. Consequence: when the last player of an incantation dies, the empty incantation stays; the next caller joins it and skips the stone check (stones were already given back → free elevation / duplicated stones). | `Tile.cpp:88`, `Game::remove_player` | `tile_remove_incantation`, `dead_player_inside_incantation_cleans_tile` |
| 17 | Level 8 `incantation` reads `incantation_lvl_reqs[8]`: `operator[]` creates an `Incantation_Reqs` whose user-provided empty ctor leaves every field uninitialised (UB). | `Incantation.cpp`, `Incantation.hpp` | `incantation_at_max_level_is_ko` (passes only by luck) |
| 18 | A client connecting to a full team gets no answer at all and hangs (the answer code is commented out). | `Game::try2handshake` | `handshake_team_full_gets_answer`, `handshake_full_team_gets_an_answer` |
| 19 | `voir` separator is `,` instead of `, ` as in the subject (`{nourriture, player sibur, phiras phiras, }`); unborn eggs are shown with the non-standard word `egg`. | `Voir.cpp`, `Tile::voir_tile` | `voir_format_matches_subject`, `voir_level1_has_4_cells` |
| 20 | GUI receives `eht #n` for every normal connection (`handshake()` sets `was_forked = true`), also for eggs never announced with `enw`. | `Player::handshake`, `check_hatch_and_eat` | `initial_players_do_not_emit_egg_hatch_events`, `graphic_no_bogus_egg_hatch_for_normal_connections` |
| 21 | Duplicate team names (`-n A A`) accepted: the first `Team` is overwritten, its eggs leak and stay on the map. | `Game::init_teams`, `Parser::setTeams` | `team_duplicate_names`, `command_line_duplicate_team_names` |
| 22 | `-t` is mandatory but the subject says it defaults to 100. | `Parser::settersParser` | `command_line_default_time` (warning) |
| 23 | A disconnected player stays on the map as a ghost (keeps its slot, keeps eating and executing its queue) until it starves; nobody can take its place. | `Game::remove_player` | `reconnect_after_disconnect` (warning) |

## Robustness / code quality

- `_Mort` is called every tick until the socket is flushed → repeated `mort` / `pdi` (warning in `graphic_player_death_is_sent_once`).
- `POLLOUT` is handled in an `else if` after `POLLIN`: a client that keeps sending never gets its output flushed. `POLLHUP`/`POLLERR` ignored.
- No `MSG_NOSIGNAL`/`SIG_IGN` for `SIGPIPE`: writing to a peer that reset the connection kills the server (not reproduced reliably in tests, but there is no protection).
- `recv_buffer` grows without limit when no `\n` is received (memory DoS; 5 MB tested OK).
- `std::string(buffer)` stops at the first NUL byte; `\r\n` and double spaces are not tolerated (warnings).
- `players[fd]` (`operator[]`) inserts null entries for unknown fds.
- `run_tick` runs at most one tick per loop and sets `last_tick = now` → the game clock drifts.
- `Utils::random_between` creates a `std::random_device` per call and every generated item is printed to stderr: a 300x300 map takes ~6 s to start.
- `std::stoi` accepts `bct 1x 2y` (warning).
- `Inventory::is_empty` is inverted (true if *any* item is 0). Unused, like `Player::Eat`, `Messages()` random stub, incomplete `Player::operator=`.
- `Team` has a destructor that deletes players but default copy operations (rule of three): any copy of a non-empty team would double free.
- First food unit is eaten on the very first tick (`inventaire` shows 9 right after connecting) — total life is correct (1260/t).
