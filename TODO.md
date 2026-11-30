# TODO

Fixes needed to comply with the subject (v4.1) and the GFX protocol (RFC 4242 v1.1).
Details and reproduction for each item: `tests/REVIEW.md`. Run `make test` after each fix;
the test named in brackets must go green.

## P0 – Crashes and forbidden behaviour

- [ ] **GUI crash on `GRAPHIC\n<cmd>\n` in one packet.** Commands queued before the handshake are hashed as player commands → `g_handlers[Unknown]` is a null member pointer. Re-hash queued commands when the client becomes graphic, and never call a missing handler (`g_handlers.find`). [`graphic_handshake_and_command_in_same_packet`]
- [ ] **Clients can send internal commands** `incantation_end` / `mort` (null `p->incantation` → SEGV). Remove them from `hashPlayer`; internal commands must not be reachable from the network. [`client_sends_internal_incantation_end`, `client_sends_internal_mort`, `clients_cannot_send_internal_commands`]
- [ ] **Active wait.** `poll(..., 0)` in a tight loop burns ~100% CPU. Use a timeout equal to the time until the next tick (or next action end). [`no_active_wait`]
- [ ] **Blocking `send()` freezes the whole server** when a client does not read. Keep blocking sockets (subject), but only send when `POLLOUT` is set, send a bounded chunk, keep the unsent remainder (`send` return value), and enable `POLLOUT` only when the buffer is not empty. [`slow_graphic_client_does_not_freeze_server`]
- [ ] **Handshake lost when data arrives in several packets.** Remove `pop_all_commands()` from `TCPServer::readClientData`. [`handshake_team_and_first_command_in_separate_packets`, `graphic_handshake_split_packets`]
- [ ] **`expulse` modifies the vector it iterates** (skips players, reads past `end()`). Copy the list of players to push first, then move them. [`expulse_pushes_every_player_on_the_tile`, `expulse_pushes_everybody_with_number`]
- [ ] **Server exits when stdin is not a terminal** (`< /dev/null`, scripts). Only treat stdin as admin input if `isatty(0)`, and handle `POLLHUP` on it (EOF on a pipe is currently ignored and reported on every loop). [`server_runs_without_terminal`, `admin_stdin_eof_on_pipe`]
- [ ] **Ignore `SIGPIPE`** (`signal(SIGPIPE, SIG_IGN)` or `MSG_NOSIGNAL`) and handle `POLLHUP` / `POLLERR` on client sockets.
- [ ] **Missing deliverables:** `client` and `gfx` binaries and the Makefile rules `client`, `server`, `gfx`.

## P1 – Game rules and protocol

- [ ] `deplacement <K>`: send the square number (1–8, same numbering as broadcast, relative to the pushed player's orientation) instead of `N/S/E/W`. [`expulse_message_uses_direction_number`]
- [ ] `expulse` on a 1-wide or 1-high map: when source tile == destination tile, do not remove the player from the tile. [`expulse_on_1x1_map_keeps_players_on_tile`, `expulse_on_1x1_players_stay_visible`]
- [ ] `expulse` must not push eggs or answer `ok` when only eggs share the tile. [`expulse_does_not_push_eggs`]
- [ ] Broadcast direction: `dda()` truncates `double → int`; round instead (or compute the entry square directly). ~12% of directions are wrong. [`sound_direction_exhaustive`]
- [ ] Incantation: one player starts it and **every player of that level on the tile** is elevated; other players should not have to send `incantation`. [`incantation_two_players_only_one_calls`]
- [ ] Incantation: answer `elevation en cours` immediately; total ritual time must be 300/t (remove the extra 14/t `IncantationStart` step). [`incantation_answers_elevation_en_cours_immediately`, `incantation_level1`]
- [ ] `Player::IncantationStart/End`: append to `send_buffer` (`+=`), do not overwrite it. [`incantation_does_not_overwrite_pending_output`]
- [ ] `Game::try2start_action`: compare with `Command::IncantationStart`, not `Command::Incantation_start` (GUI enum). [`try2start_action_uses_incantation_start_time`]
- [ ] `Tile::remove_incantation`: iterate by reference and erase from `incantations[level]`, not from the map of levels. Then empty incantations will no longer let players skip the stone check. [`tile_remove_incantation`, `dead_player_inside_incantation_cleans_tile`]
- [ ] Level 8 `incantation`: answer `ko` without touching `incantation_lvl_reqs[8]`; zero-initialise `Incantation_Reqs` in its default constructor. [`incantation_at_max_level_is_ko`]
- [ ] Full team: answer the client (e.g. `0` / `ko`) and close, instead of leaving it waiting forever. [`handshake_full_team_gets_answer`, `handshake_full_team_gets_an_answer`]
- [ ] Disconnected players: free the slot (kill the player or turn it back into an egg) instead of keeping a ghost that keeps eating and executing its queue. [`reconnect_after_disconnect`]
- [ ] `voir`: separate cells with `", "` as in the subject (`{nourriture, player sibur, phiras phiras, }`); do not show unborn eggs as `egg`. [`voir_format_matches_subject`, `voir_level1_has_4_cells`, `voir_shows_eggs_as_players_or_hides_them`]
- [ ] GUI: do not send `eht #n` on normal connections (`Player::handshake` must not set `was_forked`). [`initial_players_do_not_emit_egg_hatch_events`, `graphic_no_bogus_egg_hatch_for_normal_connections`]
- [ ] `_Mort` must run once per death (no repeated `mort` / `pdi` every tick until flushed). [`graphic_player_death_is_sent_once`]
- [ ] Reject duplicate team names in `-n`. [`team_duplicate_names`, `command_line_duplicate_team_names`]
- [ ] `-t` optional, default 100 (subject). [`command_line_default_time`]
- [ ] Do not eat the first food unit on the first tick (`inventaire` should show 10 right after connecting). [`inventory_shows_10_food_at_start`]

## P2 – Robustness and code quality

- [ ] Flush output even when the client keeps sending (`POLLOUT` is in an `else if` after `POLLIN`).
- [ ] Limit `recv_buffer` size when no `\n` arrives (disconnect or drop the line).
- [ ] Handle NUL bytes in received data (`std::string(buffer)` truncates; use `std::string(buffer, readBytes)`).
- [ ] Accept `\r\n` line endings and multiple spaces between command and argument. [`player_crlf_line_endings`, `player_command_with_multiple_spaces`]
- [ ] Use `map.find()` instead of `players[fd]` in `TCPServer` (`operator[]` inserts null entries).
- [ ] `run_tick`: catch up on every elapsed tick and advance `last_tick += tick_interval` (no clock drift).
- [ ] `Utils::random_between`: use one static `std::mt19937` instead of a new `std::random_device` per call; stop printing every generated item (a 300x300 map takes ~6 s to start).
- [ ] Strict number parsing in GUI commands (`bct 1x 2y` is accepted by `std::stoi`). [`graphic_ids_with_trailing_garbage`]
- [ ] `Team`: rule of three (it deletes players in its destructor but is copyable).
- [ ] Remove dead or wrong code: `Inventory::is_empty` (inverted logic), `Player::Eat`, the random `Messages()` stub, the incomplete `Player::operator=`.
- [ ] Do not link with `-fsanitize=address` by default in the delivered Makefile (keep it in a debug rule).
