#pragma once

// White-box helpers. Standard headers are included first so that the
// "private -> public" trick below only affects the project's own classes.
#include <algorithm>
#include <chrono>
#include <cmath>
#include <deque>
#include <iostream>
#include <list>
#include <map>
#include <memory>
#include <random>
#include <sstream>
#include <string>
#include <unordered_map>
#include <utility>
#include <vector>

#define private public
#define protected public
#include "Game.hpp"
#include "Parser.hpp"
#include "Player.hpp"
#include "Team.hpp"
#include "Tile.hpp"
#include "Inventory.hpp"
#include "Utils.hpp"
#include "Messages.hpp"
#undef private
#undef protected

#include "framework.hpp"

// "Long ago" for the clock the server uses (any clock: timePoint::clock).
inline timePoint epoch_tp() {
	return timePoint::clock::now() - std::chrono::hours(24 * 365);
}

// Builds a Game exactly like main() does, from a command line.
inline std::unique_ptr<Game> make_game(int width, int height, std::vector<std::string> teams,
	int clients = 2, int freq = 100)
{
	std::vector<std::string> args = {"server", "-p", "4242", "-x", std::to_string(width),
		"-y", std::to_string(height), "-n"};
	for (auto &t : teams) args.push_back(t);
	args.insert(args.end(), {"-c", std::to_string(clients), "-t", std::to_string(freq)});

	std::vector<char *> argv;
	for (auto &a : args) argv.push_back(const_cast<char *>(a.c_str()));
	argv.push_back(nullptr);

	Parser parser((int)args.size(), argv.data());
	auto game = std::make_unique<Game>(&parser);
	game->now = decltype(game->now)::clock::now();
	game->last_tick = game->now;
	return game;
}

// Removes every resource and every egg/player from the tiles (teams keep their eggs).
inline void clear_world(Game &g) {
	for (auto &row : g.map) {
		for (auto &tile : row) {
			tile.inv = Inventory();
			tile.players.clear();
			tile.incantations.clear();
		}
	}
	g.world_resources = Inventory();
}

// Creates a fully connected (handshake done) player at a given position.
inline Player *make_player(Game &g, const std::string &team, int x, int y, char dir, int level = 1) {
	static int fake_fd = 1000;
	Player *p = new Player(team, epoch_tp(), &g, g.get_new_id());
	p->set_handshake(true);
	p->set_disconnect(false);
	p->set_state(Player_States::Free);
	p->set_x(x);
	p->set_y(y);
	p->dir = dir;
	p->set_level(level);
	p->set_sock_fd(fake_fd);
	p->was_forked = true;
	p->already_hatched = true;
	g.add_player_to_team(team, p);
	g.map[y][x].add_player_to_team(p);
	g.add_player_to_fdmap(fake_fd, p);
	++fake_fd;
	return p;
}

// Creates a graphic client registered in the game.
inline Player *make_graphic(Game &g) {
	static int fake_fd = 5000;
	Player *gr = new Player(&g);
	gr->set_sock_fd(fake_fd);
	gr->set_graphic_client(true);
	gr->set_handshake(true);
	gr->set_state(Player_States::Free);
	g.add_player_to_fdmap(fake_fd, gr);
	g.graphicfd_map[fake_fd] = gr;
	++fake_fd;
	return gr;
}

// Runs one player command handler synchronously, the same way check_player_action() does.
inline std::string run_cmd(Game &g, Player *p, void (Game::*handler)(Player *), const std::string &line) {
	p->clear_send_buffer();
	p->command_queue.clear();
	p->add_command(line);
	(g.*handler)(p);
	p->pop_command();
	return p->get_send_buffer();
}

// Runs one graphic command handler synchronously.
inline std::string run_gr(Game &g, Player *gr, const std::string &line) {
	gr->clear_send_buffer();
	gr->command_queue.clear();
	gr->add_command(line);
	g.handle_graphic_client(gr);
	return gr->get_send_buffer();
}

inline int count_substr(const std::string &hay, const std::string &needle) {
	int n = 0;
	for (size_t pos = hay.find(needle); pos != std::string::npos; pos = hay.find(needle, pos + 1))
		++n;
	return n;
}
