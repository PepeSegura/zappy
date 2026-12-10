#include <sys/wait.h>
#include <unistd.h>
#include "helpers.hpp"

/* ===================== Expulse ===================== */

static bool on_tile(Game &g, Player *p, int x, int y) {
	auto &l = g.map[y][x].get_players_list();
	return std::find(l.begin(), l.end(), p) != l.end();
}

TEST(expulse_nobody_is_ko) {
	auto g = make_game(5, 5, {"A"});
	clear_world(*g);
	Player *p = make_player(*g, "A", 2, 2, 'N');
	CHECK_EQ(run_cmd(*g, p, &Game::_Expulse, "expulse"), std::string("ko\n"));
}

TEST(expulse_pushes_every_player_on_the_tile) {
	// Game::_Expulse erases from the vector it is iterating with a range-for:
	// every second player is skipped (and the loop reads past the new end()).
	auto g = make_game(5, 5, {"A"});
	clear_world(*g);
	Player *p = make_player(*g, "A", 2, 2, 'N');
	Player *b = make_player(*g, "A", 2, 2, 'N');
	Player *c = make_player(*g, "A", 2, 2, 'N');
	Player *d = make_player(*g, "A", 2, 2, 'N');
	CHECK_EQ(run_cmd(*g, p, &Game::_Expulse, "expulse"), std::string("ok\n"));
	for (Player *q : {b, c, d}) {
		CHECK_MSG(q->get_y() == 1 && q->get_x() == 2, "player " + std::to_string(q->get_id()) + " was not pushed");
		CHECK_MSG(on_tile(*g, q, 2, 1), "player " + std::to_string(q->get_id()) + " not on destination tile");
		CHECK_MSG(!on_tile(*g, q, 2, 2), "player " + std::to_string(q->get_id()) + " still on source tile");
	}
	CHECK(on_tile(*g, p, 2, 2));
}

TEST(expulse_message_uses_direction_number) {
	// Subject: "deplacement <K>\n" with K "the direction of the square where the player comes
	// from". It does not say K is a number: a letter is accepted, a number is only advised
	// (a player cannot know its absolute orientation, so N/S/E/W does not help the AI).
	auto g = make_game(5, 5, {"A"});
	clear_world(*g);
	Player *p = make_player(*g, "A", 2, 2, 'N');
	Player *facing_north = make_player(*g, "A", 2, 2, 'N');
	run_cmd(*g, p, &Game::_Expulse, "expulse");
	// pushed northwards while looking north: it comes from behind -> 5
	std::string got = facing_north->get_send_buffer();
	CHECK_MSG(got.rfind("deplacement ", 0) == 0 && got.size() > 13 && got.back() == '\n',
		"expected 'deplacement <K>', got '" + got + "'");
	WARN_IF_NOT(got == "deplacement 5\n",
		"K is not the square number like broadcast (expected 'deplacement 5' for a player pushed "
		"from behind), got '" + got.substr(0, got.size() - 1) + "'");
}

TEST(expulse_on_1x1_map_keeps_players_on_tile) {
	// On a 1x1 map the destination tile is the source tile; the player is added
	// (no-op) then removed, so it disappears from the map's tile list.
	auto g = make_game(1, 1, {"A"});
	clear_world(*g);
	Player *p = make_player(*g, "A", 0, 0, 'E');
	Player *b = make_player(*g, "A", 0, 0, 'N');
	run_cmd(*g, p, &Game::_Expulse, "expulse");
	CHECK_MSG(on_tile(*g, b, 0, 0), "expelled player vanished from the tile list (invisible to voir/incantation)");
}

TEST(expulse_does_not_push_eggs) {
	auto g = make_game(5, 5, {"A"});
	clear_world(*g);
	Player *p = make_player(*g, "A", 2, 2, 'N');
	Player *egg = g->teams["A"].get_team_players()[0];
	egg->set_x(2); egg->set_y(2);
	g->map[2][2].add_player_to_team(egg);
	WARN_IF_NOT(run_cmd(*g, p, &Game::_Expulse, "expulse") == "ko\n",
		"expulse moves eggs and answers ok when only an egg shares the tile");
}

/* ===================== Broadcast / sound direction ===================== */

static int wrap_delta(int d, int size) {
	d = ((d % size) + size) % size;   // 0 .. size-1
	if (d > size / 2) d -= size;      // shortest signed offset (ties keep +size/2)
	return d;
}

// Returns the neighbour index (1..8) for a relative (forward, left) offset.
static int neighbour_index(int f, int l) {
	if (f == 1 && l == 0) return 1;
	if (f == 1 && l == 1) return 2;
	if (f == 0 && l == 1) return 3;
	if (f == -1 && l == 1) return 4;
	if (f == -1 && l == 0) return 5;
	if (f == -1 && l == -1) return 6;
	if (f == 0 && l == -1) return 7;
	if (f == 1 && l == -1) return 8;
	return -1;
}

static int sgn(int v) { return (v > 0) - (v < 0); }

// Two acceptable readings of the subject: the square the sound enters through
// (only exact diagonals give corners) or the closest 45 degree sector.
static std::pair<int, int> expected_directions(int rx, int ry, char rdir, int ex, int ey, int w, int h, bool &ambiguous) {
	int dx = wrap_delta(ex - rx, w);
	int dy = wrap_delta(ey - ry, h);
	ambiguous = (w % 2 == 0 && std::abs(dx) == w / 2 && dx != 0) || (h % 2 == 0 && std::abs(dy) == h / 2 && dy != 0);
	if (dx == 0 && dy == 0) return {0, 0};
	int fx = 0, fy = 0, lx = 0, ly = 0;
	switch (rdir) {
		case 'N': fx = 0; fy = -1; lx = -1; ly = 0; break;
		case 'S': fx = 0; fy = 1; lx = 1; ly = 0; break;
		case 'E': fx = 1; fy = 0; lx = 0; ly = -1; break;
		case 'W': fx = -1; fy = 0; lx = 0; ly = 1; break;
	}
	int f = dx * fx + dy * fy;
	int l = dx * lx + dy * ly;
	int face;
	if (std::abs(f) > std::abs(l)) face = neighbour_index(sgn(f), 0);
	else if (std::abs(f) < std::abs(l)) face = neighbour_index(0, sgn(l));
	else face = neighbour_index(sgn(f), sgn(l));
	double ang = std::atan2((double)l, (double)f) * 180.0 / M_PI;
	if (ang < 0) ang += 360.0;
	int sector = ((int)std::lround(ang / 45.0)) % 8;
	return {face, sector + 1};
}

TEST(sound_direction_same_tile_is_0) {
	auto g = make_game(10, 10, {"A"});
	clear_world(*g);
	Player *a = make_player(*g, "A", 3, 3, 'N');
	Player *b = make_player(*g, "A", 3, 3, 'E');
	CHECK_EQ((int)g->get_sound_direction(a, b), 0);
}

TEST(sound_direction_simple_cases) {
	auto g = make_game(10, 10, {"A"});
	clear_world(*g);
	Player *recv = make_player(*g, "A", 5, 5, 'N');
	Player *emit = make_player(*g, "A", 5, 2, 'N');
	CHECK_EQ((int)g->get_sound_direction(emit, recv), 1);   // in front
	emit->set_x(2); emit->set_y(5);
	CHECK_EQ((int)g->get_sound_direction(emit, recv), 3);   // left (west)
	emit->set_x(5); emit->set_y(8);
	CHECK_EQ((int)g->get_sound_direction(emit, recv), 5);   // behind
	emit->set_x(8); emit->set_y(5);
	CHECK_EQ((int)g->get_sound_direction(emit, recv), 7);   // right (east)
	emit->set_x(3); emit->set_y(3);
	CHECK_EQ((int)g->get_sound_direction(emit, recv), 2);   // front-left
}

TEST(sound_direction_uses_shortest_path_through_borders) {
	auto g = make_game(10, 10, {"A"});
	clear_world(*g);
	Player *recv = make_player(*g, "A", 0, 5, 'N');
	Player *emit = make_player(*g, "A", 9, 5, 'N');   // one step west through the border
	CHECK_EQ((int)g->get_sound_direction(emit, recv), 3);
}

TEST(sound_direction_exhaustive) {
	const int sizes[][2] = {{10, 10}, {7, 5}, {8, 3}, {13, 11}};
	const char dirs[] = {'N', 'E', 'S', 'W'};
	int bad = 0, checked = 0;
	for (auto &sz : sizes) {
		int w = sz[0], h = sz[1];
		auto g = make_game(w, h, {"A"});
		clear_world(*g);
		Player *recv = make_player(*g, "A", 0, 0, 'N');
		Player *emit = make_player(*g, "A", 0, 0, 'N');
		for (int rx = 0; rx < w; ++rx) for (int ry = 0; ry < h; ++ry)
		for (int ex = 0; ex < w; ++ex) for (int ey = 0; ey < h; ++ey)
		for (char d : dirs) {
			recv->set_x(rx); recv->set_y(ry); recv->dir = d;
			emit->set_x(ex); emit->set_y(ey);
			bool ambiguous = false;
			auto exp = expected_directions(rx, ry, d, ex, ey, w, h, ambiguous);
			if (ambiguous) continue;
			int got = g->get_sound_direction(emit, recv);
			++checked;
			if (got != exp.first && got != exp.second) {
				if (bad < 8)
					fprintf(stderr, "      map %dx%d recv(%d,%d,%c) emit(%d,%d): got %d expected %d or %d\n",
						w, h, rx, ry, d, ex, ey, got, exp.first, exp.second);
				++bad;
			}
		}
	}
	CHECK_MSG(bad == 0, std::to_string(bad) + " wrong directions out of " + std::to_string(checked));
}

TEST(broadcast_messages) {
	auto g = make_game(10, 10, {"A", "B"});
	clear_world(*g);
	Player *emit = make_player(*g, "A", 5, 5, 'N');
	Player *recv = make_player(*g, "B", 5, 7, 'N');
	Player *gr = make_graphic(*g);
	CHECK_EQ(run_cmd(*g, emit, &Game::_Broadcast, "broadcast hello world"), std::string("ok\n"));
	CHECK_EQ(recv->get_send_buffer(), std::string("message 1,hello world\n"));
	CHECK(gr->get_send_buffer().find("pbc " + std::to_string(emit->get_id()) + " hello world\n") != std::string::npos);
}

/* ===================== Fork / connect_nbr / eggs ===================== */

TEST(connect_nbr_initial_slots) {
	auto g = make_game(10, 10, {"A"}, 3);
	Player *p = make_player(*g, "A", 1, 1, 'N');
	CHECK_EQ(run_cmd(*g, p, &Game::_ConnectNbr, "connect_nbr"), std::string("3\n"));
}

// Connects a client through the real handshake path (reuses a team egg).
static Player *connect_client(Game &g, const std::string &team, int fd) {
	Player *tmp = new Player(&g);
	tmp->set_sock_fd(fd);
	g.add_player_to_fdmap(fd, tmp);
	tmp->add_command(team);
	g.try2handshake(tmp);
	Player *p = g.playersfd_map[fd];
	p->clear_send_buffer();
	return p;
}

TEST(fork_creates_egg_that_hatches_later) {
	auto g = make_game(10, 10, {"A"}, 1);
	Player *p = connect_client(*g, "A", 300);
	Player *gr = make_graphic(*g);
	CHECK_EQ(run_cmd(*g, p, &Game::_ConnectNbr, "connect_nbr"), std::string("0\n"));
	CHECK_EQ(run_cmd(*g, p, &Game::_Fork, "fork"), std::string("ok\n"));
	CHECK_EQ(run_cmd(*g, p, &Game::_ConnectNbr, "connect_nbr"), std::string("0\n"));
	std::string out = gr->get_send_buffer();
	CHECK(out.find("pfk " + std::to_string(p->get_id()) + "\n") != std::string::npos);
	CHECK(out.find("enw ") != std::string::npos);
	// make the egg old enough to hatch
	Player *egg = g->teams["A"].get_team_players().back();
	CHECK(!egg->get_handshake());
	egg->egg_creation = std::chrono::high_resolution_clock::now() - std::chrono::hours(1);
	CHECK_EQ(run_cmd(*g, p, &Game::_ConnectNbr, "connect_nbr"), std::string("1\n"));
	CHECK(on_tile(*g, egg, p->get_x(), p->get_y()));
	Player *child = connect_client(*g, "A", 301);
	CHECK(child == egg);
	CHECK_EQ(child->get_x(), p->get_x());
	CHECK_EQ(child->get_y(), p->get_y());
}

TEST(initial_players_do_not_emit_egg_hatch_events) {
	// Player::check_hatch_and_eat sends "eht" for every player whose was_forked flag
	// is true. handshake() sets was_forked = true for every connecting client, so
	// the GUI receives a bogus "eht #id" for each normal connection.
	auto g = make_game(10, 10, {"A"}, 1);
	Player *gr = make_graphic(*g);
	Player *tmp = new Player(g.get());
	tmp->set_sock_fd(77);
	g->add_player_to_fdmap(77, tmp);
	tmp->add_command("A");
	g->try2handshake(tmp);   // deletes tmp
	Player *connected = g->playersfd_map[77];
	CHECK(connected && connected->get_handshake());
	gr->clear_send_buffer();
	connected->check_hatch_and_eat();
	CHECK_MSG(gr->get_send_buffer().find("eht ") == std::string::npos,
		"GUI got '" + test_escape(gr->get_send_buffer()) + "'");
}

/* ===================== Handshake ===================== */

TEST(handshake_valid_team) {
	auto g = make_game(7, 9, {"A"}, 2);
	Player *tmp = new Player(g.get());
	tmp->set_sock_fd(88);
	g->add_player_to_fdmap(88, tmp);
	tmp->add_command("A");
	g->try2handshake(tmp);
	Player *p = g->playersfd_map[88];
	CHECK(p != nullptr);
	if (p) {
		CHECK_EQ(p->get_send_buffer(), std::string("1\n7 9\n"));
		CHECK(p->get_handshake());
		CHECK_EQ(p->get_team_name(), std::string("A"));
	}
}

TEST(handshake_invalid_team_is_rejected) {
	auto g = make_game(5, 5, {"A"}, 1);
	Player *tmp = new Player(g.get());
	tmp->set_sock_fd(89);
	g->add_player_to_fdmap(89, tmp);
	tmp->add_command("Z");
	g->try2handshake(tmp);
	CHECK(tmp->get_dead());
	CHECK_EQ(tmp->get_send_buffer(), std::string("ko\n"));
	g->remove_player(tmp);
}

TEST(handshake_full_team_gets_an_answer) {
	// The subject does not say what happens when the team has no free slot. Valid choices:
	// answer at once (e.g. "0" or "ko"), or keep the client waiting until an egg hatches
	// (design of this project): then the team name must stay queued so it is tried again.
	auto g = make_game(5, 5, {"A"}, 1);
	for (int fd : {90, 91}) {
		Player *tmp = new Player(g.get());
		tmp->set_sock_fd(fd);
		g->add_player_to_fdmap(fd, tmp);
		tmp->add_command("A");
		g->try2handshake(tmp);
	}
	Player *second = g->playersfd_map[91];
	bool answered = !second->get_send_buffer().empty();
	bool waiting = !answered && !second->get_dead() && second->has_queued_actions()
		&& second->get_current_command().cmd_name == "A";
	CHECK_MSG(answered || waiting,
		"client of a full team gets no answer and is not waiting for a slot either (team name dropped)");
	if (second && !second->get_handshake()) {
		second->set_dead(true);
		g->remove_player(second);
	}
}

/* ===================== Food ===================== */

TEST(player_survives_1260_time_units) {
	auto g = make_game(5, 5, {"A"});
	Player *p = make_player(*g, "A", 1, 1, 'N');
	int ticks = 0;
	while (!p->get_dead() && ticks < 5000) {
		p->check_hatch_and_eat();
		++ticks;
	}
	// dies on the 1261st time unit => lived exactly 1260 units
	CHECK_EQ(ticks, 1261);
}

TEST(inventory_shows_10_food_at_start) {
	auto g = make_game(5, 5, {"A"});
	Player *p = make_player(*g, "A", 1, 1, 'N');
	p->check_hatch_and_eat();   // first game tick after connection
	WARN_IF_NOT(p->get_inv().get_nourriture() == 10,
		"a unit of food is eaten on the very first tick (inventaire shows 9 right after connecting)");
}

/* ===================== Incantation ===================== */

static void give_tile(Game &g, int x, int y, int li, int de, int si, int me, int ph, int th) {
	Inventory &inv = g.map[y][x].get_inv();
	inv.add_linemate(li); inv.add_deraumere(de); inv.add_sibur(si);
	inv.add_mendiane(me); inv.add_phiras(ph); inv.add_thystame(th);
}

// Drives the incantation pseudo-commands of one player like the tick loop would.
static std::string run_incantation(Game &g, Player *p) {
	// Concatenates everything the player would receive, flushing between steps
	// (steps happen at different ticks, so the socket is flushed in between).
	std::string all;
	p->clear_send_buffer();
	p->command_queue.clear();
	p->add_command("incantation");
	g._IncantationBgn(p);
	p->pop_command();
	all += p->get_send_buffer();
	p->clear_send_buffer();
	int guard = 0;
	while (p->has_queued_actions() && guard++ < 5) {
		Command c = p->get_current_command().cmd;
		if (c == Command::IncantationStart) g._IncantationStart(p);
		else if (c == Command::IncantationEnd) g._IncantationEnd(p);
		else break;
		p->pop_command();
		all += p->get_send_buffer();
		p->clear_send_buffer();
	}
	return all;
}

TEST(incantation_level1_success) {
	auto g = make_game(5, 5, {"A"});
	clear_world(*g);
	Player *p = make_player(*g, "A", 2, 2, 'N');
	give_tile(*g, 2, 2, 1, 0, 0, 0, 0, 0);
	std::string out = run_incantation(*g, p);
	CHECK_EQ(out, std::string("elevation en cours\nniveau actuel : 2\n"));
	CHECK_EQ(p->get_level(), 2);
	CHECK_EQ(g->map[2][2].get_inv().get_linemate(), 0);
}

TEST(incantation_answers_elevation_en_cours_immediately) {
	// Subject: "incantation" -> "elevation en cours" at once, "niveau actuel : K" after 300/t.
	// The server only answers after an extra hidden 14/t delay (IncantationStart).
	auto g = make_game(5, 5, {"A"});
	clear_world(*g);
	Player *p = make_player(*g, "A", 2, 2, 'N');
	give_tile(*g, 2, 2, 1, 0, 0, 0, 0, 0);
	p->add_command("incantation");
	g->_IncantationBgn(p);
	CHECK_EQ(p->get_send_buffer(), std::string("elevation en cours\n"));
	CHECK_EQ(g->action_time_table[Command::IncantationStart] + g->action_time_table[Command::IncantationEnd], (int64_t)300);
}

TEST(incantation_does_not_overwrite_pending_output) {
	// Player::IncantationStart/IncantationEnd use "send_buffer = ..." instead of
	// appending: anything not yet flushed (e.g. a broadcast received during the
	// same tick) is silently dropped.
	auto g = make_game(5, 5, {"A"});
	clear_world(*g);
	Player *p = make_player(*g, "A", 2, 2, 'N');
	give_tile(*g, 2, 2, 1, 0, 0, 0, 0, 0);
	p->command_queue.clear();
	p->add_command("incantation");
	g->_IncantationBgn(p);
	p->pop_command();
	p->set_send_buffer("message 3,hello\n");
	g->_IncantationStart(p);
	p->pop_command();
	CHECK(p->get_send_buffer().find("message 3,hello\n") != std::string::npos);
	p->clear_send_buffer();
	p->set_send_buffer("message 4,bye\n");
	g->_IncantationEnd(p);
	CHECK(p->get_send_buffer().find("message 4,bye\n") != std::string::npos);
}

TEST(incantation_without_stones_is_ko) {
	auto g = make_game(5, 5, {"A"});
	clear_world(*g);
	Player *p = make_player(*g, "A", 2, 2, 'N');
	CHECK_EQ(run_incantation(*g, p), std::string("ko\n"));
	CHECK_EQ(p->get_level(), 1);
}

TEST(incantation_at_max_level_is_ko) {
	// incantation_lvl_reqs[8] does not exist: operator[] creates an Incantation_Reqs
	// whose fields are never initialised (empty user ctor) => garbage requirements.
	auto g = make_game(5, 5, {"A"});
	clear_world(*g);
	Player *p = make_player(*g, "A", 2, 2, 'N', 8);
	give_tile(*g, 2, 2, 5, 5, 5, 5, 5, 5);
	std::string out = run_incantation(*g, p);
	CHECK_EQ(out, std::string("ko\n"));
	CHECK_EQ(p->get_level(), 8);
}

TEST(incantation_requirements_table) {
	auto g = make_game(5, 5, {"A"});
	int expected[7][7] = {
		{1, 1, 0, 0, 0, 0, 0},
		{2, 1, 1, 1, 0, 0, 0},
		{2, 2, 0, 1, 0, 2, 0},
		{4, 1, 1, 2, 0, 1, 0},
		{4, 1, 2, 1, 3, 0, 0},
		{6, 1, 2, 3, 0, 1, 0},
		{6, 2, 2, 2, 2, 2, 1},
	};
	for (int lvl = 1; lvl <= 7; ++lvl) {
		auto &r = g->incantation_lvl_reqs[lvl];
		int got[7] = {r.nbr_of_players, r.linemate_req, r.deraumere_req, r.sibur_req, r.mendiane_req, r.phiras_req, r.thystame_req};
		for (int i = 0; i < 7; ++i)
			CHECK_MSG(got[i] == expected[lvl - 1][i], "level " + std::to_string(lvl) + " column " + std::to_string(i));
	}
}

TEST(incantation_two_players_only_one_calls) {
	// Subject: one player starts the ritual and every player of the required level
	// on the tile is elevated. Here every participant must send "incantation"
	// itself within 14/t, otherwise the ritual fails.
	auto g = make_game(5, 5, {"A"});
	clear_world(*g);
	Player *a = make_player(*g, "A", 2, 2, 'N', 2);
	Player *b = make_player(*g, "A", 2, 2, 'N', 2);
	give_tile(*g, 2, 2, 1, 1, 1, 0, 0, 0);
	std::string out = run_incantation(*g, a);
	CHECK_EQ(out, std::string("elevation en cours\nniveau actuel : 3\n"));
	CHECK_EQ(a->get_level(), 3);
	CHECK_EQ(b->get_level(), 3);
}

TEST(incantation_two_players_both_call) {
	auto g = make_game(5, 5, {"A"});
	clear_world(*g);
	Player *a = make_player(*g, "A", 2, 2, 'N', 2);
	Player *b = make_player(*g, "A", 2, 2, 'N', 2);
	give_tile(*g, 2, 2, 1, 1, 1, 0, 0, 0);
	for (Player *p : {a, b}) {
		p->command_queue.clear();
		p->clear_send_buffer();
		p->add_command("incantation");
		g->_IncantationBgn(p);
		p->pop_command();
	}
	for (Player *p : {a, b}) { g->_IncantationStart(p); p->pop_command(); }
	for (Player *p : {a, b}) { g->_IncantationEnd(p); p->pop_command(); }
	CHECK_EQ(a->get_level(), 3);
	CHECK_EQ(b->get_level(), 3);
	CHECK_EQ(g->map[2][2].get_inv().get_linemate(), 0);
	CHECK(g->map[2][2].incantations[2].empty());
}

TEST(try2start_action_uses_incantation_start_time) {
	// Game::try2start_action compares with Command::Incantation_start (graphic enum)
	// instead of Command::IncantationStart, so the shared start time is never used.
	auto g = make_game(5, 5, {"A"});
	Player *p = make_player(*g, "A", 2, 2, 'N');
	Command_Data cd;
	cd.cmd = Command::IncantationStart;
	cd.cmd_name = "incantation_start";
	p->command_queue.push_back(cd);
	timePoint start = g->now - std::chrono::seconds(1);
	p->setIncantationStartTime(start);
	g->try2start_action(p);
	CHECK(p->get_last_start_time() == start);
}

TEST(tile_remove_incantation) {
	// Tile::remove_incantation compares against a copy (range-for by value), never
	// finds the element, and would erase from the wrong container anyway.
	auto g = make_game(5, 5, {"A"});
	clear_world(*g);
	Player *p = make_player(*g, "A", 2, 2, 'N', 2);
	Tile &t = g->map[2][2];
	t.incantations[2].push_back(Incantation(p, g->incantation_lvl_reqs[2], g->now));
	t.incantations[2].push_back(Incantation(p, g->incantation_lvl_reqs[2], g->now));
	Incantation *second = &t.incantations[2].back();
	t.remove_incantation(second);
	CHECK_EQ(t.incantations[2].size(), (size_t)1);
}

TEST(dead_player_inside_incantation_cleans_tile) {
	auto g = make_game(5, 5, {"A"});
	clear_world(*g);
	Player *a = make_player(*g, "A", 2, 2, 'N', 2);
	make_player(*g, "A", 2, 2, 'N', 2);
	give_tile(*g, 2, 2, 1, 1, 1, 0, 0, 0);
	a->command_queue.clear();
	a->add_command("incantation");
	g->_IncantationBgn(a);
	CHECK_EQ(g->map[2][2].get_inv().get_linemate(), 0);
	a->set_dead(true);
	g->playersfd_map.erase(a->get_sock_fd());
	g->remove_player(a);   // deletes a
	CHECK_EQ(g->map[2][2].get_inv().get_linemate(), 1);   // stones are given back
	CHECK_MSG(g->map[2][2].incantations[2].empty(),
		"an empty incantation stays on the tile; the next caller joins it and skips the stone check");
}

/* ===================== Graphic protocol ===================== */

TEST(graphic_welcome_sequence) {
	auto g = make_game(3, 2, {"A", "B"}, 1, 100);
	std::string w = g->welcome_graphic();
	CHECK_EQ(w.substr(0, 9), std::string("msz 3 2\ns"));
	CHECK(w.find("sgt 100\n") != std::string::npos);
	CHECK_EQ(count_substr(w, "bct "), 6);
	CHECK(w.find("tna A\n") != std::string::npos);
	CHECK(w.find("tna B\n") != std::string::npos);
}

TEST(graphic_commands) {
	auto g = make_game(4, 3, {"A"});
	clear_world(*g);
	Player *gr = make_graphic(*g);
	Player *p = make_player(*g, "A", 1, 2, 'E', 3);
	g->map[2][3].get_inv().add_phiras(4);
	std::string id = std::to_string(p->get_id());
	CHECK_EQ(run_gr(*g, gr, "msz"), std::string("msz 4 3\n"));
	CHECK_EQ(run_gr(*g, gr, "bct 3 2"), std::string("bct 3 2 0 0 0 0 0 4 0\n"));
	CHECK_EQ(run_gr(*g, gr, "bct 4 2"), std::string("sbp\n"));
	CHECK_EQ(run_gr(*g, gr, "bct -1 0"), std::string("sbp\n"));
	CHECK_EQ(run_gr(*g, gr, "bct a b"), std::string("sbp\n"));
	CHECK_EQ(run_gr(*g, gr, "bct 1"), std::string("sbp\n"));
	CHECK_EQ(count_substr(run_gr(*g, gr, "mct"), "bct "), 12);
	CHECK_EQ(run_gr(*g, gr, "tna"), std::string("tna A\n"));
	CHECK_EQ(run_gr(*g, gr, "ppo " + id), "ppo " + id + " 1 2 2\n");
	CHECK_EQ(run_gr(*g, gr, "plv " + id), "plv " + id + " 3\n");
	CHECK_EQ(run_gr(*g, gr, "pin " + id), "pin " + id + " 1 2 10 0 0 0 0 0 0\n");
	CHECK_EQ(run_gr(*g, gr, "ppo 9999"), std::string("sbp\n"));
	CHECK_EQ(run_gr(*g, gr, "ppo"), std::string("sbp\n"));
	CHECK_EQ(run_gr(*g, gr, "sgt"), std::string("sgt 100\n"));
	CHECK_EQ(run_gr(*g, gr, "sst 250"), std::string("sgt 250\n"));
	CHECK_EQ(g->time_unit, 250);
	CHECK_EQ(run_gr(*g, gr, "sst 0"), std::string("sbp\n"));
	CHECK_EQ(run_gr(*g, gr, "sst 99999999999999"), std::string("sbp\n"));
	CHECK_EQ(run_gr(*g, gr, "hello"), std::string("suc\n"));
}

TEST(graphic_ids_with_trailing_garbage) {
	auto g = make_game(4, 3, {"A"});
	Player *gr = make_graphic(*g);
	WARN_IF_NOT(run_gr(*g, gr, "bct 1x 2y") == "sbp\n", "std::stoi accepts '1x' as 1 (bct 1x 2y is valid)");
}

TEST(graphic_pnw_and_orientation_numbers) {
	auto g = make_game(4, 3, {"A"});
	clear_world(*g);
	Player *p = make_player(*g, "A", 1, 2, 'W', 1);
	std::string id = std::to_string(p->get_id());
	CHECK_EQ(g->gr_player_new_conn(p), "pnw " + id + " 1 2 4 1 A\n");
	p->dir = 'S';
	CHECK_EQ(g->gr_player_pos(p->get_id()), "ppo " + id + " 1 2 3\n");
}

TEST(graphic_player_death_is_sent_once) {
	auto g = make_game(4, 3, {"A"});
	clear_world(*g);
	Player *gr = make_graphic(*g);
	Player *p = make_player(*g, "A", 1, 1, 'N');
	p->set_dead(true);
	// The tick loop calls _Mort every tick until the socket is flushed.
	g->_Mort(p);
	g->_Mort(p);
	WARN_IF_NOT(count_substr(gr->get_send_buffer(), "pdi ") == 1,
		"_Mort is not idempotent: 'pdi' is sent once per tick until the socket is flushed");
	WARN_IF_NOT(count_substr(p->get_send_buffer(), "mort\n") == 1,
		"_Mort is not idempotent: 'mort' is appended once per tick until flushed");
}

/* ===================== End of game ===================== */

TEST(six_level8_players_win) {
	auto g = make_game(5, 5, {"A", "B"});
	Player *gr = make_graphic(*g);
	for (int i = 0; i < 6; ++i) make_player(*g, "B", 1, 1, 'N', 8);
	g->check_end();
	CHECK(g->get_end());
	CHECK_EQ(g->winner_team, std::string("B"));
	CHECK(gr->get_send_buffer().find("seg B\n") != std::string::npos);
}

TEST(five_level8_players_do_not_win) {
	auto g = make_game(5, 5, {"A"});
	for (int i = 0; i < 5; ++i) make_player(*g, "A", 1, 1, 'N', 8);
	g->check_end();
	CHECK(!g->get_end());
}

/* ===================== Resources ===================== */

TEST(resources_are_generated_on_every_kind) {
	auto g = make_game(10, 10, {"A"});
	Inventory total;
	for (auto &row : g->map) for (auto &t : row) total + t.get_inv();
	CHECK(total.get_nourriture() >= 50);
	CHECK(total.get_linemate() >= 30);
	CHECK(total.get_thystame() >= 5);
	CHECK_EQ(total.get_linemate(), g->world_resources.get_linemate());
}

TEST(team_duplicate_names) {
	// Rejecting '-n A A' at start-up (exit with an error) is the expected fix: try it in a
	// child process so the exit does not end this test.
	fflush(nullptr);
	pid_t pid = fork();
	if (pid == 0) {
		make_game(5, 5, {"A", "A"}, 2);
		_exit(0);
	}
	int status = 0;
	waitpid(pid, &status, 0);
	if (WIFEXITED(status) && WEXITSTATUS(status) != 0)
		return;   // duplicate names rejected
	CHECK_MSG(WIFEXITED(status), "creating a game with duplicate team names crashed");
	auto g = make_game(5, 5, {"A", "A"}, 2);
	int eggs_on_map = 0;
	for (auto &row : g->map) for (auto &t : row) eggs_on_map += t.get_players_list().size();
	CHECK_MSG(eggs_on_map == (int)g->teams["A"].get_team_players().size(),
		"duplicate team names: the first Team is overwritten, its eggs stay on the map as leaked ghosts ("
		+ std::to_string(eggs_on_map) + " eggs on map vs " + std::to_string(g->teams["A"].get_team_players().size()) + " in team)");
}
