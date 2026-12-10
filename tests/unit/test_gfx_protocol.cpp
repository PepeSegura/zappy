#include <set>
#include "helpers.hpp"

/*
 * GFX protocol (protocol-gfx.pdf, RFC 4242 v1.1): what the monitor must receive for
 * every player action ("Event Table"), with exact values.
 *
 *   O = orientation N:1 E:2 S:3 W(O):4      i = resource number 0..6
 *   (nourriture linemate deraumere sibur mendiane phiras thystame)
 */

static std::string take(Player *gr) {
	std::string s = gr->get_send_buffer();
	gr->clear_send_buffer();
	return s;
}

static std::string S(int n) {
	return std::to_string(n);
}

static std::vector<std::string> lines_of(const std::string &s) {
	std::vector<std::string> out;
	std::istringstream in(s);
	std::string l;
	while (std::getline(in, l))
		out.push_back(l);
	return out;
}

static int first_index(const std::vector<std::string> &lines, const std::string &prefix) {
	for (size_t i = 0; i < lines.size(); ++i)
		if (lines[i].compare(0, prefix.size(), prefix) == 0)
			return (int)i;
	return -1;
}

// Real handshake of a network client (BIENVENUE already sent): "<team>\n".
static Player *gfx_connect(Game &g, const std::string &team, int fd) {
	Player *tmp = new Player(&g);
	tmp->set_sock_fd(fd);
	g.add_player_to_fdmap(fd, tmp);
	tmp->add_command(team);
	g.try2handshake(tmp);
	Player *p = g.playersfd_map[fd];
	p->clear_send_buffer();
	return p;
}

static int orientation(char dir) {
	switch (dir) {
		case 'N': return 1;
		case 'E': return 2;
		case 'S': return 3;
		default: return 4;
	}
}

static const char *RES[7] = {"nourriture", "linemate", "deraumere", "sibur", "mendiane", "phiras", "thystame"};

static std::string inv_numbers(Inventory &inv) {
	return S(inv.get_nourriture()) + " " + S(inv.get_linemate()) + " " + S(inv.get_deraumere()) + " "
		+ S(inv.get_sibur()) + " " + S(inv.get_mendiane()) + " " + S(inv.get_phiras()) + " "
		+ S(inv.get_thystame());
}

/* ------------------------------------------------------------- movement: ppo */

TEST(gfx_avance_droite_gauche_send_ppo) {
	// Avance / Droite / Gauche -> "ppo #n X Y O"
	auto g = make_game(5, 4, {"A"});
	clear_world(*g);
	Player *gr = make_graphic(*g);
	Player *p = make_player(*g, "A", 2, 0, 'N');
	std::string id = S(p->get_id());
	take(gr);

	run_cmd(*g, p, &Game::_Avance, "avance");   // north from y=0 wraps to y=3
	CHECK_EQ(take(gr), "ppo " + id + " 2 3 1\n");
	run_cmd(*g, p, &Game::_Droite, "droite");   // N -> E
	CHECK_EQ(take(gr), "ppo " + id + " 2 3 2\n");
	run_cmd(*g, p, &Game::_Droite, "droite");   // E -> S
	CHECK_EQ(take(gr), "ppo " + id + " 2 3 3\n");
	run_cmd(*g, p, &Game::_Avance, "avance");   // south from y=3 wraps to y=0
	CHECK_EQ(take(gr), "ppo " + id + " 2 0 3\n");
	run_cmd(*g, p, &Game::_Droite, "droite");   // S -> W
	CHECK_EQ(take(gr), "ppo " + id + " 2 0 4\n");
	run_cmd(*g, p, &Game::_Gauche, "gauche");   // W -> S
	CHECK_EQ(take(gr), "ppo " + id + " 2 0 3\n");
}

/* ------------------------------------------------- prend / pose: pgt pdr pin bct */

TEST(gfx_prend_and_pose_send_pgt_pdr_pin_bct) {
	// Prend -> "pgt #n i", "pin #n X Y q*7", "bct X Y q*7" (same for Pose with pdr),
	// i = resource number 0..6, pin / bct with the values after the action.
	auto g = make_game(4, 4, {"A"});
	clear_world(*g);
	Player *gr = make_graphic(*g);
	Player *p = make_player(*g, "A", 1, 2, 'N');
	std::string id = S(p->get_id());
	Inventory &tile = g->map[2][1].get_inv();
	tile.add_nourriture(1); tile.add_linemate(1); tile.add_deraumere(1); tile.add_sibur(1);
	tile.add_mendiane(1); tile.add_phiras(1); tile.add_thystame(1);
	take(gr);

	for (int i = 0; i < 7; ++i) {
		std::string name = RES[i];
		CHECK_EQ(run_cmd(*g, p, &Game::_Prend, "prend " + name), std::string("ok\n"));
		CHECK_EQ(take(gr), "pgt " + id + " " + S(i) + "\n"
			+ "pin " + id + " 1 2 " + inv_numbers(p->get_inv()) + "\n"
			+ "bct 1 2 " + inv_numbers(tile) + "\n");
	}
	for (int i = 0; i < 7; ++i) {
		std::string name = RES[i];
		CHECK_EQ(run_cmd(*g, p, &Game::_Pose, "pose " + name), std::string("ok\n"));
		CHECK_EQ(take(gr), "pdr " + id + " " + S(i) + "\n"
			+ "pin " + id + " 1 2 " + inv_numbers(p->get_inv()) + "\n"
			+ "bct 1 2 " + inv_numbers(tile) + "\n");
	}
	// a failed prend changes nothing: no event
	run_cmd(*g, p, &Game::_Prend, "prend thystame");
	run_cmd(*g, p, &Game::_Prend, "prend thystame");
	take(gr);
	CHECK_EQ(run_cmd(*g, p, &Game::_Prend, "prend thystame"), std::string("ko\n"));
	CHECK_EQ(take(gr), std::string(""));
}

/* ------------------------------------------------------------- broadcast: pbc */

TEST(gfx_broadcast_sends_pbc) {
	auto g = make_game(5, 5, {"A"});
	clear_world(*g);
	Player *gr = make_graphic(*g);
	Player *p = make_player(*g, "A", 1, 1, 'N');
	make_player(*g, "A", 3, 3, 'S');
	take(gr);
	run_cmd(*g, p, &Game::_Broadcast, "broadcast hello world 42");
	CHECK_EQ(take(gr), "pbc " + S(p->get_id()) + " hello world 42\n");
}

/* ------------------------------------------------------------- expulse: pex ppo */

TEST(gfx_expulse_sends_pex_and_ppo) {
	// Expulse -> "pex #n" then "ppo #n X Y O" for every pushed player.
	// (#n of pex: the PDF says "A player is expelled"; both the pusher's and the pushed
	// player's number are accepted.)
	auto g = make_game(5, 5, {"A"});
	clear_world(*g);
	Player *gr = make_graphic(*g);
	Player *p = make_player(*g, "A", 2, 2, 'E');
	Player *q = make_player(*g, "A", 2, 2, 'N');
	Player *r = make_player(*g, "A", 2, 2, 'S');
	Player *s = make_player(*g, "A", 2, 2, 'W');
	take(gr);
	run_cmd(*g, p, &Game::_Expulse, "expulse");
	std::vector<std::string> ev = lines_of(take(gr));

	int pex = 0;
	for (auto &l : ev)
		if (l.compare(0, 4, "pex ") == 0) {
			++pex;
			std::string n = l.substr(4);
			CHECK_MSG(n == S(p->get_id()) || n == S(q->get_id()) || n == S(r->get_id()) || n == S(s->get_id()),
				"pex with an unknown player number: " + l);
		}
	CHECK_MSG(pex >= 1, "no 'pex' sent to the monitor");
	for (Player *pushed : {q, r, s}) {
		std::string want = "ppo " + S(pushed->get_id()) + " 3 2 " + S(orientation(pushed->get_dir()));
		int at = first_index(ev, want);
		CHECK_MSG(at >= 0, "monitor not told the new position: expected '" + want + "'");
		CHECK_MSG(at > first_index(ev, "pex "), "'ppo' of a pushed player must come after 'pex'");
	}
}

/* ------------------------------------------------------------- fork: pfk enw */

TEST(gfx_fork_sends_pfk_and_enw) {
	// Fork -> "pfk #n"; end of fork -> "enw #e #n X Y" (egg e laid by n on X Y)
	auto g = make_game(6, 6, {"A"}, 1);
	Player *p = gfx_connect(*g, "A", 600);
	Player *gr = make_graphic(*g);
	take(gr);
	run_cmd(*g, p, &Game::_Fork, "fork");
	Player *egg = g->teams["A"].get_team_players().back();
	CHECK(egg != p);
	CHECK(!egg->get_handshake());
	std::string id = S(p->get_id()), e = S(egg->get_id());
	CHECK_MSG(egg->get_id() != p->get_id(), "the egg reuses the number of its parent");
	CHECK_EQ(take(gr), "pfk " + id + "\n" + "enw " + e + " " + id + " " + S(p->get_x()) + " " + S(p->get_y()) + "\n");
}

TEST(gfx_welcome_lists_laid_eggs) {
	// Monitor connection: "... pnw (each player) ... enw #e #n X Y (each egg) ..."
	auto g = make_game(6, 6, {"A"}, 1);
	Player *p = gfx_connect(*g, "A", 601);
	run_cmd(*g, p, &Game::_Fork, "fork");                // egg not hatched yet
	Player *egg = g->teams["A"].get_team_players().back();
	std::string w = g->welcome_graphic();
	std::string want = "enw " + S(egg->get_id()) + " " + S(p->get_id()) + " " + S(egg->get_x()) + " " + S(egg->get_y()) + "\n";
	std::string got;
	for (auto &l : lines_of(w))
		if (l.compare(0, 4, "enw ") == 0)
			got += "[" + l + "] ";
	CHECK_MSG(w.find(want) != std::string::npos,
		"a monitor connecting after a fork is not told about the egg: expected '" + want.substr(0, want.size() - 1)
		+ "' in the welcome, eggs listed: " + (got.empty() ? std::string("none") : got));
}

/* --------------------------------------------- connections: pnw, ebo + pnw */

TEST(gfx_player_connection_sends_pnw) {
	// Player connection -> "pnw #n X Y O L N" (L = 1, N = team), values of the new player
	auto g = make_game(7, 5, {"A", "B"}, 2);
	Player *gr = make_graphic(*g);
	take(gr);
	Player *p = gfx_connect(*g, "B", 602);
	std::vector<std::string> ev = lines_of(take(gr));
	std::string want = "pnw " + S(p->get_id()) + " " + S(p->get_x()) + " " + S(p->get_y()) + " "
		+ S(orientation(p->get_dir())) + " 1 B";
	int at = first_index(ev, "pnw ");
	CHECK_MSG(at >= 0, "no 'pnw' for a new player");
	if (at >= 0)
		CHECK_EQ(ev[at], want);
	// players take an initial slot (egg): an "ebo #e" before pnw is allowed, with e == n
	int ebo = first_index(ev, "ebo ");
	if (ebo >= 0) {
		CHECK_MSG(ebo < at, "'ebo' must come before 'pnw'");
		CHECK_EQ(ev[ebo], "ebo " + S(p->get_id()));
	}
}

TEST(gfx_connection_through_forked_egg_sends_ebo_then_pnw) {
	// Player connection via egg -> "ebo #e" then "pnw #n X Y O L N" on the egg's tile
	auto g = make_game(6, 6, {"A"}, 1);
	Player *p = gfx_connect(*g, "A", 603);
	run_cmd(*g, p, &Game::_Fork, "fork");
	Player *egg = g->teams["A"].get_team_players().back();
	egg->egg_creation = epoch_tp();                      // hatched
	Player *gr = make_graphic(*g);
	take(gr);
	Player *q = gfx_connect(*g, "A", 604);
	CHECK_MSG(q == egg, "the new player did not take the forked egg");
	std::vector<std::string> ev = lines_of(take(gr));
	int ebo = first_index(ev, "ebo ");
	int pnw = first_index(ev, "pnw ");
	CHECK_MSG(ebo >= 0 && ev[ebo] == "ebo " + S(egg->get_id()), "missing 'ebo " + S(egg->get_id()) + "'");
	CHECK_MSG(pnw > ebo, "'pnw' must follow 'ebo'");
	if (pnw >= 0)
		CHECK_EQ(ev[pnw], "pnw " + S(q->get_id()) + " " + S(p->get_x()) + " " + S(p->get_y()) + " "
			+ S(orientation(q->get_dir())) + " 1 A");
}

/* ------------------------------------------- incantation: pic pie plv bct */

static void gfx_run_incantation(Game &g, Player *p) {
	p->command_queue.clear();
	p->add_command("incantation");
	g._IncantationBgn(p);
	p->pop_command();
	for (int guard = 0; p->has_queued_actions() && guard < 5; ++guard) {
		Command c = p->get_current_command().cmd;
		if (c == Command::IncantationStart) g._IncantationStart(p);
		else if (c == Command::IncantationEnd) g._IncantationEnd(p);
		else break;
		p->pop_command();
	}
}

TEST(gfx_incantation_sends_pic_pie_plv_bct) {
	// Begin -> "pic X Y L #n ..."; end -> "pie X Y R", "plv #n L" (each player), "bct X Y ..."
	auto g = make_game(5, 5, {"A"});
	clear_world(*g);
	Player *gr = make_graphic(*g);
	Player *p = make_player(*g, "A", 3, 1, 'N');
	g->map[1][3].get_inv().add_linemate(1);
	std::string id = S(p->get_id());
	take(gr);
	gfx_run_incantation(*g, p);
	std::vector<std::string> ev = lines_of(take(gr));
	int pic = first_index(ev, "pic ");
	int pie = first_index(ev, "pie ");
	int plv = first_index(ev, "plv ");
	int bct = first_index(ev, "bct ");
	CHECK_MSG(pic >= 0, "no 'pic' at the start of the incantation");
	if (pic >= 0)
		CHECK_MSG(ev[pic] == "pic 3 1 1 " + id || ev[pic] == "pic 3 1 2 " + id,
			"expected 'pic 3 1 <L> " + id + "', got '" + ev[pic] + "'");
	CHECK_MSG(pie >= 0 && ev[pie] == "pie 3 1 1", "expected 'pie 3 1 1' (success)");
	CHECK_MSG(plv >= 0 && ev[plv] == "plv " + id + " 2", "expected 'plv " + id + " 2' (new level)");
	CHECK_MSG(bct >= 0 && ev[bct] == "bct 3 1 0 0 0 0 0 0 0", "expected 'bct 3 1 0 0 0 0 0 0 0' (stones consumed)");
	CHECK_MSG(pic < pie && pie < plv && plv < bct, "order must be pic, pie, plv, bct");
}

/* ------------------------------------------------------------- deaths: pdi edi */

TEST(gfx_deaths_send_pdi_and_edi) {
	// Player death -> "pdi #n"; egg death -> "edi #e"
	auto g = make_game(5, 5, {"A"}, 2);
	Player *p = gfx_connect(*g, "A", 605);
	Player *gr = make_graphic(*g);
	Player *egg = nullptr;
	for (Player *x : g->teams["A"].get_team_players())
		if (!x->get_handshake()) egg = x;
	take(gr);
	std::string pid = S(p->get_id());
	p->set_dead(true);
	g->_Mort(p);
	CHECK_EQ(take(gr), "pdi " + pid + "\n");
	CHECK(egg != nullptr);
	if (egg) {
		std::string eid = S(egg->get_id());   // _Mort deletes a dead egg
		egg->set_dead(true);
		g->_Mort(egg);
		CHECK_EQ(take(gr), "edi " + eid + "\n");
	}
}

/* ------------------------------------------------------------- welcome */

TEST(gfx_welcome_follows_the_protocol_order) {
	// "BIENVENUE / msz / sgt / bct (every tile) / tna (every team) / pnw (every player) / enw (eggs)"
	auto g = make_game(3, 2, {"A", "B"}, 1);
	Player *p = gfx_connect(*g, "A", 606);
	std::vector<std::string> w = lines_of(g->welcome_graphic());
	const std::vector<std::string> order = {"msz", "sgt", "bct", "tna", "pnw", "enw"};
	int last = 0;
	std::set<std::string> tiles, teams;
	int pnw = 0;
	for (auto &l : w) {
		std::string kind = l.substr(0, 3);
		int rank = (int)(std::find(order.begin(), order.end(), kind) - order.begin());
		CHECK_MSG(rank < (int)order.size(), "unexpected message in the welcome: '" + l + "'");
		CHECK_MSG(rank >= last, "'" + l + "' comes after a later block (order: msz sgt bct tna pnw enw)");
		last = std::max(last, rank);
		if (kind == "bct") {
			std::istringstream in(l.substr(4));
			int x, y;
			in >> x >> y;
			tiles.insert(S(x) + "," + S(y));
		}
		if (kind == "tna") teams.insert(l.substr(4));
		if (kind == "pnw") ++pnw;
	}
	CHECK_MSG(!w.empty() && w[0] == "msz 3 2", "first line must be 'msz 3 2'");
	CHECK_MSG(w.size() > 1 && w[1] == "sgt 100", "second line must be 'sgt 100'");
	CHECK_EQ((int)tiles.size(), 6);
	CHECK_MSG(teams == std::set<std::string>({"A", "B"}), "one 'tna' per team");
	CHECK_EQ(pnw, 1);
	(void)p;
}
