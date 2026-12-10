#include "helpers.hpp"

/* ===================== Inventory ===================== */

TEST(inventory_starts_empty_and_clamps_negative) {
	Inventory inv;
	CHECK_EQ(inv.get_nourriture(), 0);
	inv.add_item("sibur", 3);
	CHECK_EQ(inv.get_item("sibur"), 3);
	inv.add_item("sibur", -5);
	CHECK_EQ(inv.get_item("sibur"), 0);
	CHECK_EQ(inv.get_item("unknown"), -1);
}

TEST(inventory_is_empty_semantics) {
	// is_empty() returns true as soon as ANY item is <= 0, so an inventory holding
	// 50 food is reported as "empty". (Function currently unused, but wrong.)
	Inventory inv;
	CHECK(inv.is_empty());
	inv.add_nourriture(50);
	CHECK_MSG(!inv.is_empty(), "inventory with 50 nourriture reported as empty");
}

/* ===================== Utils ===================== */

TEST(utils_split_by_spaces) {
	auto v = Utils::split_by_spaces("  12   34 ");
	CHECK_EQ(v.size(), (size_t)2);
	if (v.size() == 2) {
		CHECK_EQ(v[0], std::string("12"));
		CHECK_EQ(v[1], std::string("34"));
	}
	CHECK(Utils::split_by_spaces("").empty());
	CHECK(Utils::split_by_spaces("    ").empty());
}

TEST(utils_hash_item_matches_protocol_numbers) {
	CHECK_EQ(Utils::hash_item("nourriture"), 0);
	CHECK_EQ(Utils::hash_item("linemate"), 1);
	CHECK_EQ(Utils::hash_item("deraumere"), 2);
	CHECK_EQ(Utils::hash_item("sibur"), 3);
	CHECK_EQ(Utils::hash_item("mendiane"), 4);
	CHECK_EQ(Utils::hash_item("phiras"), 5);
	CHECK_EQ(Utils::hash_item("thystame"), 6);
	CHECK_EQ(Utils::hash_item("foo"), -1);
}

TEST(utils_random_between_bounds) {
	for (int i = 0; i < 200; ++i) {
		int r = Utils::random_between(3, 5);
		CHECK(r >= 3 && r <= 5);
	}
}

/* ===================== Command parsing ===================== */

TEST(hash_player_commands) {
	CHECK_EQ(hashString("avance", false), Command::Avance);
	CHECK_EQ(hashString("droite", false), Command::Droite);
	CHECK_EQ(hashString("gauche", false), Command::Gauche);
	CHECK_EQ(hashString("voir", false), Command::Voir);
	CHECK_EQ(hashString("inventaire", false), Command::Inventaire);
	CHECK_EQ(hashString("prend", false), Command::Prend);
	CHECK_EQ(hashString("pose", false), Command::Pose);
	CHECK_EQ(hashString("expulse", false), Command::Expulse);
	CHECK_EQ(hashString("broadcast", false), Command::Broadcast);
	CHECK_EQ(hashString("incantation", false), Command::IncantationBgn);
	CHECK_EQ(hashString("fork", false), Command::Fork);
	CHECK_EQ(hashString("connect_nbr", false), Command::ConnectNbr);
	CHECK_EQ(hashString("blah", false), Command::Unknown);
}

TEST(clients_cannot_send_internal_commands) {
	// "incantation_end" and "mort" are internal pseudo-commands but a client can
	// send them directly: "incantation_end" with p->incantation == nullptr
	// dereferences a null pointer in Game::_IncantationEnd.
	CHECK_MSG(hashString("incantation_end", false) == Command::Unknown,
		"client can enqueue the internal 'incantation_end' command (null deref of p->incantation)");
	CHECK_MSG(hashString("mort", false) == Command::Unknown,
		"client can enqueue the internal 'mort' command");
}

TEST(hash_graphic_commands) {
	CHECK_EQ(hashString("msz", true), Command::Map_size);
	CHECK_EQ(hashString("bct", true), Command::Content_tile);
	CHECK_EQ(hashString("mct", true), Command::Content_map);
	CHECK_EQ(hashString("tna", true), Command::Team_names);
	CHECK_EQ(hashString("ppo", true), Command::Player_pos);
	CHECK_EQ(hashString("plv", true), Command::Player_lvl);
	CHECK_EQ(hashString("pin", true), Command::Player_inv);
	CHECK_EQ(hashString("sgt", true), Command::Time_unit);
	CHECK_EQ(hashString("sst", true), Command::Time_unit_mod);
	CHECK_EQ(hashString("avance", true), Command::Unknown_cmd);
}

TEST(player_buffer_splits_lines_and_keeps_partial) {
	auto g = make_game(10, 10, {"A"});
	Player *p = make_player(*g, "A", 0, 0, 'N');
	p->add_buffer_or_parse_msg("avance\nvoir\nprend lin");
	CHECK_EQ(p->command_queue.size(), (size_t)2);
	p->add_buffer_or_parse_msg("emate\n");
	CHECK_EQ(p->command_queue.size(), (size_t)3);
	if (p->command_queue.size() == 3) {
		CHECK_EQ(p->command_queue[0].cmd, Command::Avance);
		CHECK_EQ(p->command_queue[1].cmd, Command::Voir);
		CHECK_EQ(p->command_queue[2].cmd, Command::Prend);
		CHECK_EQ(p->command_queue[2].args, std::string("linemate"));
	}
}

TEST(player_queue_is_limited_to_10) {
	auto g = make_game(10, 10, {"A"});
	Player *p = make_player(*g, "A", 0, 0, 'N');
	std::string many;
	for (int i = 0; i < 15; ++i) many += "avance\n";
	p->add_buffer_or_parse_msg(many);
	CHECK_EQ(p->command_queue.size(), (size_t)10);
}

TEST(player_crlf_line_endings) {
	auto g = make_game(10, 10, {"A"});
	Player *p = make_player(*g, "A", 0, 0, 'N');
	p->add_buffer_or_parse_msg("avance\r\n");
	WARN_IF_NOT(!p->command_queue.empty() && p->command_queue[0].cmd == Command::Avance,
		"commands terminated by \\r\\n are not recognised (\"avance\\r\" -> unknown)");
}

TEST(player_command_with_multiple_spaces) {
	auto g = make_game(10, 10, {"A"});
	Player *p = make_player(*g, "A", 0, 0, 'N');
	p->add_buffer_or_parse_msg("prend  linemate\n");
	WARN_IF_NOT(!p->command_queue.empty() && p->command_queue[0].args == "linemate",
		"double space between command and argument makes the argument ' linemate'");
}

/* ===================== Movement ===================== */

TEST(avance_moves_and_wraps_in_every_direction) {
	auto g = make_game(5, 4, {"A"});
	clear_world(*g);
	Player *p = make_player(*g, "A", 0, 0, 'N');
	CHECK_EQ(run_cmd(*g, p, &Game::_Avance, "avance"), std::string("ok\n"));
	CHECK_EQ(p->get_y(), 3);
	CHECK_EQ(p->get_x(), 0);
	p->dir = 'W';
	run_cmd(*g, p, &Game::_Avance, "avance");
	CHECK_EQ(p->get_x(), 4);
	p->dir = 'E';
	run_cmd(*g, p, &Game::_Avance, "avance");
	CHECK_EQ(p->get_x(), 0);
	p->dir = 'S';
	run_cmd(*g, p, &Game::_Avance, "avance");
	CHECK_EQ(p->get_y(), 0);
	// tile membership follows the player
	auto &players = g->map[0][0].get_players_list();
	CHECK(std::find(players.begin(), players.end(), p) != players.end());
	auto &old = g->map[3][0].get_players_list();
	CHECK(std::find(old.begin(), old.end(), p) == old.end());
}

TEST(avance_with_argument_is_ko) {
	auto g = make_game(5, 5, {"A"});
	Player *p = make_player(*g, "A", 2, 2, 'N');
	CHECK_EQ(run_cmd(*g, p, &Game::_Avance, "avance 3"), std::string("ko\n"));
	CHECK_EQ(p->get_y(), 2);
}

TEST(droite_gauche_rotate) {
	auto g = make_game(5, 5, {"A"});
	Player *p = make_player(*g, "A", 2, 2, 'N');
	const char right[] = {'E', 'S', 'W', 'N'};
	for (char expected : right) {
		CHECK_EQ(run_cmd(*g, p, &Game::_Droite, "droite"), std::string("ok\n"));
		CHECK_EQ((char)p->get_dir(), expected);
	}
	const char left[] = {'W', 'S', 'E', 'N'};
	for (char expected : left) {
		CHECK_EQ(run_cmd(*g, p, &Game::_Gauche, "gauche"), std::string("ok\n"));
		CHECK_EQ((char)p->get_dir(), expected);
	}
}

/* ===================== Inventaire / Prend / Pose ===================== */

TEST(inventaire_format) {
	auto g = make_game(5, 5, {"A"});
	Player *p = make_player(*g, "A", 2, 2, 'N');
	CHECK_EQ(run_cmd(*g, p, &Game::_Inventaire, "inventaire"),
		std::string("{nourriture 10, linemate 0, deraumere 0, sibur 0, mendiane 0, phiras 0, thystame 0}\n"));
}

TEST(prend_and_pose) {
	auto g = make_game(5, 5, {"A"});
	clear_world(*g);
	Player *p = make_player(*g, "A", 2, 2, 'N');
	g->map[2][2].get_inv().add_linemate(1);
	CHECK_EQ(run_cmd(*g, p, &Game::_Prend, "prend linemate"), std::string("ok\n"));
	CHECK_EQ(p->get_inv().get_linemate(), 1);
	CHECK_EQ(g->map[2][2].get_inv().get_linemate(), 0);
	CHECK_EQ(run_cmd(*g, p, &Game::_Prend, "prend linemate"), std::string("ko\n"));
	CHECK_EQ(run_cmd(*g, p, &Game::_Prend, "prend"), std::string("ko\n"));
	CHECK_EQ(run_cmd(*g, p, &Game::_Prend, "prend diamond"), std::string("ko\n"));
	CHECK_EQ(run_cmd(*g, p, &Game::_Pose, "pose sibur"), std::string("ko\n"));
	CHECK_EQ(run_cmd(*g, p, &Game::_Pose, "pose linemate"), std::string("ok\n"));
	CHECK_EQ(p->get_inv().get_linemate(), 0);
	CHECK_EQ(g->map[2][2].get_inv().get_linemate(), 1);
}

TEST(prend_notifies_graphic_clients) {
	auto g = make_game(5, 5, {"A"});
	clear_world(*g);
	Player *p = make_player(*g, "A", 2, 2, 'N');
	Player *gr = make_graphic(*g);
	g->map[2][2].get_inv().add_sibur(1);
	run_cmd(*g, p, &Game::_Prend, "prend sibur");
	std::string out = gr->get_send_buffer();
	CHECK(out.find("pgt " + std::to_string(p->get_id()) + " 3\n") != std::string::npos);
	CHECK(out.find("pin " + std::to_string(p->get_id()) + " 2 2 10 0 0 1 0 0 0\n") != std::string::npos);
	CHECK(out.find("bct 2 2 0 0 0 0 0 0 0\n") != std::string::npos);
}

/* ===================== Voir ===================== */

static std::vector<std::string> voir_cells(const std::string &resp) {
	// "{a, b,c}\n" -> ["a","b","c"] (trimmed)
	std::vector<std::string> cells;
	std::string body = resp;
	if (!body.empty() && body.back() == '\n') body.pop_back();
	if (body.size() < 2) return cells;
	body = body.substr(1, body.size() - 2);
	std::string cur;
	for (char c : body + ",") {
		if (c == ',') {
			size_t b = cur.find_first_not_of(' ');
			size_t e = cur.find_last_not_of(' ');
			cells.push_back(b == std::string::npos ? "" : cur.substr(b, e - b + 1));
			cur.clear();
		} else cur += c;
	}
	return cells;
}

TEST(voir_level1_content_facing_north) {
	auto g = make_game(10, 10, {"A"});
	clear_world(*g);
	Player *p = make_player(*g, "A", 5, 5, 'N');
	g->map[5][5].get_inv().add_nourriture(1);
	g->map[4][4].get_inv().add_linemate(1);
	g->map[4][6].get_inv().add_sibur(2);
	auto cells = voir_cells(run_cmd(*g, p, &Game::_Voir, "voir"));
	CHECK_EQ(cells.size(), (size_t)4);
	if (cells.size() == 4) {
		CHECK_EQ(cells[0], std::string("nourriture"));
		CHECK_EQ(cells[1], std::string("linemate"));
		CHECK_EQ(cells[2], std::string(""));
		CHECK_EQ(cells[3], std::string("sibur sibur"));
	}
}

TEST(voir_format_matches_subject) {
	// Subject: {nourriture, player sibur, phiras phiras, }   -> ", " separator
	auto g = make_game(10, 10, {"A"});
	clear_world(*g);
	Player *p = make_player(*g, "A", 5, 5, 'N');
	g->map[5][5].get_inv().add_nourriture(1);
	make_player(*g, "A", 4, 4, 'N');
	g->map[4][4].get_inv().add_sibur(1);
	g->map[4][5].get_inv().add_phiras(2);
	CHECK_EQ(run_cmd(*g, p, &Game::_Voir, "voir"),
		std::string("{nourriture, player sibur, phiras phiras, }\n"));
}

TEST(voir_tile_count_grows_with_level) {
	auto g = make_game(20, 20, {"A"});
	clear_world(*g);
	for (int lvl = 1; lvl <= 7; ++lvl) {
		Player *p = make_player(*g, "A", 10, 10, 'E', lvl);
		auto cells = voir_cells(run_cmd(*g, p, &Game::_Voir, "voir"));
		CHECK_EQ(cells.size(), (size_t)((lvl + 1) * (lvl + 1)));
	}
}

TEST(voir_orientation_order_left_to_right) {
	// For each orientation, row 1 must be listed from the player's left to right.
	struct Case { char dir; int lx, ly, rx, ry; };
	Case cases[] = {
		{'N', 4, 4, 6, 4},
		{'S', 6, 6, 4, 6},
		{'E', 6, 4, 6, 6},
		{'W', 4, 6, 4, 4},
	};
	for (auto &c : cases) {
		auto g = make_game(10, 10, {"A"});
		clear_world(*g);
		Player *p = make_player(*g, "A", 5, 5, c.dir);
		g->map[c.ly][c.lx].get_inv().add_linemate(1);
		g->map[c.ry][c.rx].get_inv().add_thystame(1);
		auto cells = voir_cells(run_cmd(*g, p, &Game::_Voir, "voir"));
		CHECK_EQ(cells.size(), (size_t)4);
		if (cells.size() == 4) {
			CHECK_MSG(cells[1] == "linemate", std::string("dir ") + c.dir);
			CHECK_MSG(cells[3] == "thystame", std::string("dir ") + c.dir);
		}
	}
}

TEST(voir_wraps_on_tiny_map) {
	auto g = make_game(1, 1, {"A"});
	clear_world(*g);
	Player *p = make_player(*g, "A", 0, 0, 'N', 2);
	g->map[0][0].get_inv().add_deraumere(1);
	auto cells = voir_cells(run_cmd(*g, p, &Game::_Voir, "voir"));
	CHECK_EQ(cells.size(), (size_t)9);
	for (auto &c : cells) CHECK_EQ(c, std::string("deraumere"));
}

TEST(voir_shows_eggs_as_players_or_hides_them) {
	// The subject only knows "player" objects; initial eggs are spawned at random
	// positions on the map and show up as the non-standard word "egg".
	auto g = make_game(10, 10, {"A"});
	clear_world(*g);
	Player *p = make_player(*g, "A", 5, 5, 'N');
	Player *egg = g->teams["A"].get_team_players()[0];
	egg->set_x(5); egg->set_y(4);
	g->map[4][5].add_player_to_team(egg);
	auto cells = voir_cells(run_cmd(*g, p, &Game::_Voir, "voir"));
	WARN_IF_NOT(cells.size() == 4 && cells[2] != "egg", "voir reports unborn eggs with the non-standard object name 'egg'");
}
