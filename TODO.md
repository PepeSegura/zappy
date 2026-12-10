# TODO

Fixes needed to comply with the subject (v4.1) and the GFX protocol (RFC 4242 v1.1).
Details and reproduction for each item: `tests/REVIEW.md`. Run `make test` after each fix;
the test named under each item must go green.

Line numbers refer to commit `0c61a12` (`main` at the time of the review).

## P0 – Crashes and forbidden behaviour

- [ ] **GUI crash on `GRAPHIC\n<cmd>\n` in one packet.** Commands queued before the handshake are hashed as player commands → `g_handlers[Unknown]` is a null member pointer. Re-hash queued commands when the client becomes graphic, and never call a missing handler (`g_handlers.find`).
  - `srcs/Player/Player.cpp:319` (`hashString(..., this->graphic_client)` while still `false`)
  - `srcs/Game/Game.cpp:281-288` (switch to graphic without re-hashing the queue)
  - `srcs/Game/Game.cpp:361` (call through `g_handlers[cmd.cmd]` without checking)
  - Test: `graphic_handshake_and_command_in_same_packet`
- [ ] **Clients can send internal commands** `incantation_end` / `mort` (null `p->incantation` → SEGV). Remove them from `hashPlayer`; internal commands must not be reachable from the network.
  - `srcs/Messages/Messages.cpp:118`, `srcs/Messages/Messages.cpp:121`
  - crash site: `srcs/Game/Handlers/Incantation.cpp:112`
  - Tests: `client_sends_internal_incantation_end`, `client_sends_internal_mort`, `clients_cannot_send_internal_commands`
- [ ] **Active wait.** `poll(..., 0)` in a tight loop burns ~100% CPU. Use a timeout equal to the time until the next tick (or next action end).
  - `srcs/TCPServer/TCPServer.cpp:24`, main loop `srcs/main.cpp:18-21`
  - Test: `no_active_wait`
- [ ] **Blocking `send()` freezes the whole server** when a client does not read. Keep blocking sockets (subject), but only send when `POLLOUT` is set, send a bounded chunk, keep the unsent remainder (`send` return value), and enable `POLLOUT` only when the buffer is not empty.
  - `srcs/TCPServer/TCPServer.cpp:49-50` (return value ignored, buffer always cleared)
  - `srcs/TCPServer/TCPServer.cpp:68` (`POLLOUT` always requested)
  - Test: `slow_graphic_client_does_not_freeze_server`
- [ ] **Handshake lost when data arrives in several packets.** Remove `pop_all_commands()` from the read path.
  - `srcs/TCPServer/TCPServer.cpp:94-95`
  - Tests: `handshake_team_and_first_command_in_separate_packets`, `graphic_handshake_split_packets`
- [ ] **`expulse` modifies the vector it iterates** (skips players, reads past `end()`). Copy the list of players to push first, then move them.
  - `srcs/Game/Handlers/Expulse.cpp:41-48`
  - Tests: `expulse_pushes_every_player_on_the_tile`, `expulse_pushes_everybody_with_number`
- [ ] **Server exits when stdin is not a terminal** (`< /dev/null`, scripts). Only treat stdin as admin input if `isatty(0)`, and handle `POLLHUP` on it (EOF on a pipe is ignored and reported on every loop).
  - `srcs/TCPServer/Admin.cpp:104-107`, `srcs/TCPServer/Admin.cpp:3-9` (stdin always added to poll)
  - `srcs/TCPServer/TCPServer.cpp:39-43` (only `POLLIN` checked)
  - Tests: `server_runs_without_terminal`, `admin_stdin_eof_on_pipe`
- [ ] **Ignore `SIGPIPE`** (`signal(SIGPIPE, SIG_IGN)` or `MSG_NOSIGNAL`) and handle `POLLHUP` / `POLLERR` on client sockets.
  - `srcs/TCPServer/TCPServer.cpp:49` (`send(..., 0)`), `srcs/TCPServer/TCPServer.cpp:39-47`, `srcs/main.cpp:12`
- [ ] **Missing deliverables:** `client` and `gfx` binaries and the Makefile rules `client`, `server`, `gfx`.
  - `Makefile:3`, `Makefile:32`

## P1 – Game rules and protocol

- [ ] `deplacement <K>` (optional, subject is ambiguous): consider the square number (1–8, like broadcast, relative to the pushed player) instead of an absolute `N/S/E/W`, which the AI cannot use without knowing its orientation.
  - `srcs/Game/Handlers/Expulse.cpp:15-35` (`comming_from`), `srcs/Game/Handlers/Expulse.cpp:49`
  - Test: `expulse_message_uses_direction_number`
- [ ] `expulse` on a 1-wide or 1-high map: when source tile == destination tile, do not remove the player from the tile.
  - `srcs/Game/Handlers/Expulse.cpp:45-48`
  - Tests: `expulse_on_1x1_map_keeps_players_on_tile`, `expulse_on_1x1_players_stay_visible`
- [ ] `expulse` must not push eggs or answer `ok` when only eggs share the tile (filter `get_handshake()`).
  - `srcs/Game/Handlers/Expulse.cpp:43`
  - Test: `expulse_does_not_push_eggs`
- [ ] Broadcast direction: `dda()` truncates `double → int`; round instead (or compute the entry square directly). ~12% of directions are wrong.
  - `srcs/Game/Handlers/Broadcast.cpp:29-44` (truncation at `:44`)
  - Test: `sound_direction_exhaustive`
- [ ] Incantation: one player starts it and **every player of that level on the tile** is elevated; other players should not have to send `incantation`.
  - `srcs/Game/Handlers/Incantation.cpp:12-55` (join/create), `:73-90` and `:117-121` (fails if fewer players joined)
  - Test: `incantation_two_players_only_one_calls`
- [ ] Incantation: answer `elevation en cours` immediately; total ritual time must be 300/t (remove the extra 14/t `IncantationStart` step).
  - `srcs/Game/Game.cpp:95` (`IncantationStart = 14`)
  - `srcs/Player/Handlers/Incantation.cpp:14` (commented out), `srcs/Player/Handlers/Incantation.cpp:24`
  - Tests: `incantation_answers_elevation_en_cours_immediately`, `incantation_level1`
- [ ] `Player::IncantationStart/End`: append to `send_buffer` (`+=`), do not overwrite it.
  - `srcs/Player/Handlers/Incantation.cpp:24`, `srcs/Player/Handlers/Incantation.cpp:30`
  - Test: `incantation_does_not_overwrite_pending_output`
- [ ] `Game::try2start_action`: compare with `Command::IncantationStart`, not `Command::Incantation_start` (GUI enum).
  - `srcs/Game/Game.cpp:343`
  - Test: `try2start_action_uses_incantation_start_time`
- [ ] `Tile::remove_incantation`: iterate by reference and erase from `incantations[level]`, not from the map of levels. Then empty incantations will no longer let players skip the stone check.
  - `srcs/Game/Tile.cpp:91` (`for (auto inc : ...)` copies), `srcs/Game/Tile.cpp:100-102` (erases from the wrong container)
  - caller: `srcs/Game/Game.cpp:202-209`; join without stone check: `srcs/Game/Handlers/Incantation.cpp:15-21`
  - Tests: `tile_remove_incantation`, `dead_player_inside_incantation_cleans_tile`
- [ ] Level 8 `incantation`: answer `ko` without touching `incantation_lvl_reqs[8]`; zero-initialise `Incantation_Reqs` in its default constructor.
  - `inc/Game/Incantation.hpp:18`
  - `srcs/Game/Handlers/Incantation.cpp:41`, `srcs/Game/Handlers/Incantation.cpp:173-207` (`operator[]` on a missing level)
  - Test: `incantation_at_max_level_is_ko`
- [ ] Full team: answer the client (e.g. `0` / `ko`) and close, instead of leaving it waiting forever.
  - `srcs/Game/Game.cpp:300` (no `else`), `srcs/Game/Game.cpp:322-327` (answer commented out)
  - Tests: `handshake_team_full_gets_answer`, `handshake_full_team_gets_an_answer`
- [ ] Disconnected players: free the slot (kill the player or turn it back into an egg) instead of keeping a ghost that keeps eating and executing its queue.
  - `srcs/Game/Game.cpp:212-216`
  - Test: `reconnect_after_disconnect`
- [ ] `voir`: separate cells with `", "` as in the subject (`{nourriture, player sibur, phiras phiras, }`); do not show unborn eggs as `egg`.
  - `srcs/Game/Handlers/Voir.cpp:59`, `srcs/Game/Tile.cpp:49-50`
  - Tests: `voir_format_matches_subject`, `voir_level1_has_4_cells`, `voir_shows_eggs_as_players_or_hides_them`
- [ ] GUI: do not send `eht #n` on normal connections (`Player::handshake` must not set `was_forked`).
  - `srcs/Player/Player.cpp:358`, emitted at `srcs/Player/Player.cpp:366-369`
  - Tests: `initial_players_do_not_emit_egg_hatch_events`, `graphic_no_bogus_egg_hatch_for_normal_connections`
- [ ] `_Mort` must run once per death (no repeated `mort` / `pdi` every tick until flushed).
  - `srcs/Game/Game.cpp:238-241`, `srcs/Game/Handlers/Mort.cpp:7-11`
  - Test: `graphic_player_death_is_sent_once`
- [ ] Reject duplicate team names in `-n`.
  - `srcs/Parser/Parser.cpp:96`, `srcs/Game/Game.cpp:79` (second `Team` overwrites the first, its eggs leak)
  - Tests: `team_duplicate_names`, `command_line_duplicate_team_names`
- [ ] `-t` optional, default 100 (subject).
  - `srcs/Parser/Parser.cpp:161`
  - Test: `command_line_default_time`
- [ ] Do not eat the first food unit on the first tick (`inventaire` should show 10 right after connecting).
  - `srcs/Player/Player.cpp:32`, `srcs/Player/Player.cpp:65` (`ticks_until_eat = 0`), `srcs/Player/Player.cpp:374`
  - Test: `inventory_shows_10_food_at_start`

## P2 – Robustness and code quality

- [ ] Flush output even when the client keeps sending (`POLLOUT` is in an `else if` after `POLLIN`).
  - `srcs/TCPServer/TCPServer.cpp:47`
- [ ] Limit `recv_buffer` size when no `\n` arrives (disconnect or drop the line).
  - `srcs/Player/Player.cpp:114-117`
- [ ] Handle NUL bytes in received data (`std::string(buffer)` truncates; use `std::string(buffer, readBytes)`).
  - `srcs/TCPServer/TCPServer.cpp:97`
- [ ] Accept `\r\n` line endings and multiple spaces between command and argument.
  - `srcs/Player/Player.cpp:104-105` (only `\n` stripped), `srcs/Player/Player.cpp:312-317` (split on the first space)
  - Tests: `player_crlf_line_endings`, `player_command_with_multiple_spaces`
- [ ] Use `map.find()` instead of `players[fd]` (`operator[]` inserts null entries).
  - `srcs/TCPServer/TCPServer.cpp:48-51`, `srcs/TCPServer/TCPServer.cpp:94-97`, `srcs/TCPServer/TCPServer.cpp:103`
- [ ] `run_tick`: catch up on every elapsed tick and advance `last_tick += tick_interval` (no clock drift).
  - `srcs/Game/Game.cpp:232`, `srcs/Game/Game.cpp:261`
- [ ] Use one static `std::mt19937` instead of a new `std::random_device` per call; stop printing every generated item (a 300x300 map takes ~6 s to start).
  - `srcs/Utils/Utils.cpp:12-13`, `srcs/Game/Game.cpp:43`
- [ ] Strict number parsing in GUI commands (`bct 1x 2y` is accepted by `std::stoi`).
  - `srcs/Game/GraphicHandlers/GrContent_tile.cpp:22-23`, `GrPlayer_pos.cpp:56`, `GrPlayer_lvl.cpp:36`, `GrPlayer_inv.cpp:45`, `GrTime_unit_mod.cpp:19`
  - Test: `graphic_ids_with_trailing_garbage`
- [ ] `Team`: rule of three (it deletes players in its destructor but is copyable).
  - `inc/Team/Team.hpp:7-19`, `srcs/Team/Team.cpp:17-22`
- [ ] Remove dead or wrong code:
  - `Inventory::is_empty` inverted logic: `srcs/Inventory/Inventory.cpp:30-47` (test `inventory_is_empty_semantics`)
  - `Player::Eat`: `srcs/Player/Handlers/Eat.cpp:3`
  - random `Messages()` stub: `srcs/Messages/Messages.cpp:3-48`
  - incomplete `Player::operator=`: `srcs/Player/Player.cpp:74-100`
- [ ] Do not link with `-fsanitize=address` by default in the delivered Makefile (keep it in a debug rule).
  - `Makefile:8`, `Makefile:35`
