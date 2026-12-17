#include "Game.hpp"
#include "Utils.hpp"
#include <iomanip>

Game::Game()
{
}

Game::~Game() {
	for (auto& [fd, p] : playersfd_map) {
		if (p && (!p->get_handshake() || p->is_graphic_client()))
			delete p;
	}

	playersfd_map.clear();
}

std::map<int, Player *> &Game::get_players_map() {
	return this->playersfd_map;
}

void Game::add_player_to_fdmap(int fd, Player *player) {
	playersfd_map.insert_or_assign(fd, player);
}

void Game::gen_item(int (Inventory::*getter)() const, void (Inventory::*adder)(int), Item item)
{
	const int item_max_count = item_densities.at(item) * this->map_height * this->map_width;

	while (1)
	{
		if ((this->world_resources.*getter)() >= item_max_count && (this->world_resources.*getter)() > 0)
			return ;
	
		int random_height = Utils::random_between(0, this->map_height - 1);
		int random_width = Utils::random_between(0, this->map_width - 1);
	
		Inventory& random_tile = this->map[random_height][random_width].get_inv();
	
		(random_tile.*adder)(1);
		(world_resources.*adder)(1);

		// std::cerr << "Added: " << item_string.at(item) << " - (" << random_height << ", " << random_width << ")\n";
		send2grclients(gr_content_tile(random_height, random_width));
	}
}

void Game::gen_map_resources()
{
	gen_item(&Inventory::get_nourriture, &Inventory::add_nourriture, Item::NOURRITURE);
    gen_item(&Inventory::get_linemate, &Inventory::add_linemate, Item::LINEMATE);
    gen_item(&Inventory::get_deraumere, &Inventory::add_deraumere, Item::DERAUMERE);
    gen_item(&Inventory::get_sibur, &Inventory::add_sibur, Item::SIBUR);
    gen_item(&Inventory::get_mendiane, &Inventory::add_mendiane, Item::MENDIANE);
    gen_item(&Inventory::get_phiras, &Inventory::add_phiras, Item::PHIRAS);
    gen_item(&Inventory::get_thystame, &Inventory::add_thystame, Item::THYSTAME);
	//std::cerr << "World resources:\n" << this->world_resources;
}

void Game::init_map(Parser *parser)
{
	int width  = parser->getWidth();
	int height = parser->getHeight();

	this->map.reserve(height);
	for (int i = 0; i < height; ++i)
		this->map.emplace_back(width);
		
	this->map_width = width;
	this->map_height = height;
	gen_map_resources();
}

void Game::init_teams(Parser *parser)
{
	t_teams_names teamNames = parser->getTeamsNames();

	for (const auto& name : teamNames) {
		if (this->teams.find(name) != this->teams.end())
			continue ;
		this->teams[name] = Team(name, parser->getTeamsMembersLimit(), this);
		this->teams[name].init_eggs(parser->getWidth(), parser->getHeight());
	}
}

void Game::init_action_time_map() {
	action_time_table[Avance] = 7;
	action_time_table[Droite] = 7;
	action_time_table[Gauche] = 7;
	action_time_table[Voir] = 7;
	action_time_table[Inventaire] = 1;
	action_time_table[Prend] = 7;
	action_time_table[Pose] = 7;
	action_time_table[Expulse] = 7;
	action_time_table[Broadcast] = 7;
	action_time_table[IncantationBgn] = 0;
	action_time_table[IncantationStart] = 14;
	action_time_table[IncantationEnd] = 300;
	action_time_table[Fork] = 42;
	action_time_table[ConnectNbr] = 0;
	action_time_table[Mort] = 0;
	action_time_table[Unknown] = 0;
}

void Game::init_encantation_reqs_map()
{
	incantation_lvl_reqs[1] = Incantation_Reqs(1, 1, 0, 0, 0, 0, 0);
	incantation_lvl_reqs[2] = Incantation_Reqs(2, 1, 1, 1, 0, 0, 0);
	incantation_lvl_reqs[3] = Incantation_Reqs(2, 2, 0, 1, 0, 2, 0);
	incantation_lvl_reqs[4] = Incantation_Reqs(4, 1, 1, 2, 0, 1, 0);
	incantation_lvl_reqs[5] = Incantation_Reqs(4, 1, 2, 1, 3, 0, 0);
	incantation_lvl_reqs[6] = Incantation_Reqs(6, 1, 2, 3, 0, 1, 0);
	incantation_lvl_reqs[7] = Incantation_Reqs(6, 2, 2, 2, 2, 2, 1);
	std::cout << "Reqs lvl n:pl;li;de;si;me;ph;th\n";
	for (auto [i, reqs] : incantation_lvl_reqs) {
		std::cout << "Reqs lvl " << std::to_string(i) << ": " 
		<< std::to_string(reqs.nbr_of_players) << "; " 
		<< std::to_string(reqs.linemate_req) << "; " 
		<< std::to_string(reqs.deraumere_req) << "; " 
		<< std::to_string(reqs.sibur_req) << "; " 
		<< std::to_string(reqs.mendiane_req) << "; " 
		<< std::to_string(reqs.phiras_req) << "; " 
		<< std::to_string(reqs.thystame_req) << std::endl;
	}
}

void Game::init_p_handlers_map()
{
	p_handlers[Avance] = &Game::_Avance;
	p_handlers[Droite] = &Game::_Droite;
	p_handlers[Gauche] = &Game::_Gauche;
	p_handlers[Voir] = &Game::_Voir;
	p_handlers[Inventaire] = &Game::_Inventaire;
	p_handlers[Prend] = &Game::_Prend;
	p_handlers[Pose] = &Game::_Pose;
	p_handlers[Expulse] = &Game::_Expulse;
	p_handlers[Broadcast] = &Game::_Broadcast;
	p_handlers[IncantationBgn] = &Game::_IncantationBgn;
	p_handlers[IncantationStart] = &Game::_IncantationStart;
	p_handlers[IncantationEnd] = &Game::_IncantationEnd;
	p_handlers[Fork] = &Game::_Fork;
	p_handlers[ConnectNbr] = &Game::_ConnectNbr;
	p_handlers[Mort] = &Game::_Mort;
	p_handlers[Unknown] = &Game::_Unknown;
}

void Game::init_g_handlers_map()
{
	g_handlers[Map_size] = &Game::gr_map_size;
	g_handlers[Content_tile] = &Game::gr_content_tile;
	g_handlers[Content_map] = &Game::gr_content_map;
	g_handlers[Team_names] = &Game::gr_team_names;

	g_handlers[Player_pos] = &Game::gr_player_pos;
	g_handlers[Player_lvl] = &Game::gr_player_lvl;
	g_handlers[Player_inv] = &Game::gr_player_inv;

	g_handlers[Time_unit] = &Game::gr_time_unit;
	g_handlers[Time_unit_mod] = &Game::gr_time_unit_mod;

	g_handlers[Unknown_cmd] = &Game::gr_unknown_cmd;
}

Game::Game(Parser *parser)
{
	this->id_ctr = 0;
	init_map(parser);
	init_teams(parser);
	init_action_time_map();
	init_p_handlers_map();
	init_g_handlers_map();
	init_encantation_reqs_map();
	
	this->end = false;
	this->debug = parser->getDebug();
	this->winner_team = "";
	set_tick_millis(parser->getTimeFreq());
}

void Game::add_player_to_team(std::string team_name, Player *p)
{
	if (this->teams.find(team_name) == teams.end())
		return ;
	this->teams[team_name].add_player(p);
}

void Game::remove_player(Player *p)
{
	if (playersfd_map.find(p->get_sock_fd()) != playersfd_map.end())
		playersfd_map.erase(p->get_sock_fd());

	if (graphicfd_map.find(p->get_sock_fd()) != graphicfd_map.end())
	{
		graphicfd_map.erase(p->get_sock_fd());
		delete p;
		return;
	}
	
	if (!p->get_handshake() || p->get_dead()) { //delete players that havent completed handshake (incomplete players) and dead players
		for (auto& [name, team] : teams)
			team.remove_player(p);
		//remove from tile
		map[p->get_y()][p->get_x()].remove_player_from_team(p);
		if (p->incantation) {
			p->incantation->remove(p); //remove from incantation players list
			if (p->incantation->players.empty()) { //if incantation is empty after removing player
				manage_incantation_inventory(map[p->incantation->y][p->incantation->x].get_inv(), p->incantation->requirements, 1); // restore tile inventory
				send2grclients(gr_incantation_res(p->incantation->y, p->incantation->x, 0));
				send2grclients(gr_content_tile(p->incantation->y, p->incantation->x));
				map[p->incantation->y][p->incantation->x].remove_incantation(p->incantation); //remove incantation from tile and delete it
			}
		}
		delete p;
	} else {
		teams[p->get_team_name()].dec_conns_nbr();
		p->set_sock_fd(-1);
		p->set_disconnect(true); //set full players as disconnected to allow reconnect
	}
}

void Game::set_end(bool flag) {
	this->end = flag;
}

bool Game::get_end() const {
	return this->end;
}

int Game::ms_until_next_tick() const {
	auto left = (this->last_tick + this->tick_interval) - std::chrono::high_resolution_clock::now();
	auto ms = std::chrono::duration_cast<std::chrono::milliseconds>(left).count();
	return ms > 0 ? (int)ms : 0;
}

void Game::run_tick() {
	static uint8_t ticks_count = 0;

	now = std::chrono::high_resolution_clock::now();
    auto elapsed = now - last_tick;
	if (elapsed >= tick_interval) { //enough time has passed, run tick logic
    	if (++ticks_count == FOOD_SPAWN_RATE) { ticks_count = 0, gen_map_resources(); }
		for (auto &[key, team] : teams) {
			auto players = team.get_team_players();
			for (auto player : players) {
				player->check_hatch_and_eat();
				if (player->get_dead()) {
					_Mort(player);
					continue;
				}
				if (player->get_state() == Player_States::Free) {
					try2start_action(player);
				}
				if (player->get_state() == Player_States::ExecutingAction) {
					check_player_action(player);
				}
			}
		}
		for (auto& [fd, graphic_client] : graphicfd_map) { // for each graphic client
			if (graphic_client->has_queued_actions()) { // if it has queued actions
				handle_graphic_client(graphic_client);
			}
		}
		for (auto& [fd, player] : playersfd_map) { // for each connected player
			if (player->get_state() == Player_States::Handshake) { // if its still in handshake state
				try2handshake(player);
			}
		}
		check_end();
		last_tick = now; // update last_tick timestamp
	}
}

void	Game::set_tick_millis(int64_t t) {
	if (t < 1 || t > 1000) {
		std::cerr << "Invalid freq; allowed values [1, 1000]\n";
		return ;
	}
	this->time_unit = t;
	this->tick_interval = std::chrono::nanoseconds(1000000000 / t);
}

int64_t	Game::get_tick_millis() {
	return this->time_unit;
}

void	Game::try2handshake(Player *p) {
	if (!p->has_queued_actions() || p->get_dead())
		return ;
	if (p->get_current_command().cmd_name == GRAPHIC_NAME) {
		p->set_graphic_client(true);
		p->set_handshake(true);
		p->set_state(Player_States::Free);
		p->pop_command();
		p->rehash_queue();
		p->set_send_buffer(welcome_graphic());
		std::cout << "NEW GCLIENT WITH FD:" << p->get_sock_fd() << std::endl;
		graphicfd_map[p->get_sock_fd()] = p;
		return ;
	}
	if (teams.find(p->get_current_command().cmd_name) == teams.end()) {
		std::cerr << "Client " << std::to_string(p->get_sock_fd()) << ": Invalid teamname in handshake\n";
		Messages resp = Messages(Command::Unknown, (void *) p, (void *) &map, false);
		
		p->set_send_buffer(resp.getMessageStr());
		p->pop_command();
		p->set_dead(true); //kick players that provide invalid team names
		return ;
	}
	if (teams[p->get_current_command().cmd_name].get_avail_conns() > 0) {
		Player *connected_player = teams[p->get_current_command().cmd_name].player2egg(p);
		send2grclients(gr_egg_to_player(connected_player->get_id()));
		send2grclients(gr_player_new_conn(connected_player));
		playersfd_map[connected_player->get_sock_fd()] = connected_player;
		

		//opcion 2 sustituir response por:

		/* std::string response;
		if (!p->handshakeNotified) {
			response = std::to_string(teams[p->get_current_command().cmd_name].get_avail_conns()) + "\n";
		}
		response += std::to_string(this->map_width) + " " + std::to_string(this->map_height) + "\n"; */


		std::string response = std::to_string(teams[p->get_current_command().cmd_name].get_avail_conns())
			+ "\n" + std::to_string(this->map_width) + " " + std::to_string(this->map_height) + "\n";
		delete p;
		connected_player->set_send_buffer(response);
		return ;
	}
	p->handshakeNotified = true;	// team full: the client waits (no answer) until an egg hatches
	/* if (!p->handshakeNotified) { // opcion 1 comentar
		std::string response = std::to_string(teams[p->get_current_command().cmd_name].get_avail_conns()) + "\n";
		p->set_send_buffer(response);
		p->handshakeNotified = true;
		//p->set_dead(true); //kick players that try to connect to teams without free spaces
	} */
}

void	Game::check_player_action(Player *player) {
	auto action_time = action_time_table[player->get_current_command().cmd] * get_tick_interval();
	if (action_time <= now - player->get_last_start_time()) { //action ended, call p_handlers
		(this->*p_handlers[player->get_current_command().cmd])(player);
		player->pop_command();
		player->set_state(Player_States::Free);
		try2start_action(player);
	}
}

void Game::try2start_action(Player *player) {
	if (player->has_queued_actions()) {
		player->set_last_start_time(now);
		if (player->get_current_command().cmd == Command::IncantationStart)
			player->set_last_start_time(player->getIncantationStartTime());
		player->set_state(Player_States::ExecutingAction);
	}
}

int	Game::get_new_id() {
	return id_ctr++;
}

void Game::handle_graphic_client(Player *graphic_client) {
	Command_Data cmd;
	// Backpressure: while the monitor has not read what it already got, its next requests
	// wait in the queue. Otherwise a monitor that does not read (or floods 'mct') makes the
	// server build megabytes of answers in a single tick and every client waits.
	while (graphic_client->has_queued_actions() && graphic_client->get_unsent_output().size() < GFX_MAX_PENDING_OUTPUT) {
		cmd = graphic_client->get_current_command();
		//call handlers here
		std::cout << "Executing graphic command " << cmd.cmd_name
		<< " (enum: " << std::to_string(cmd.cmd) << ") with args: ("
		<< cmd.args << ") for graphic client with fd " << std::to_string(graphic_client->get_sock_fd()) << "\n";

		auto handler = g_handlers.find(cmd.cmd);
		if (handler == g_handlers.end() || handler->second == nullptr) {
			graphic_client->set_send_buffer("suc\n");
		} else {
			graphic_client->set_send_buffer((this->*(handler->second))(graphic_client));
		}
		std::cout << "AFTER HANDLER\n";
		graphic_client->pop_command();
	}
}

void Game::send2grclients(std::string str) {
	for (auto &[id, client] : graphicfd_map) {
		client->set_send_buffer(str);
	}
}

std::string	Game::welcome_graphic() {
	std::string welcome;

	welcome = gr_map_size();
	welcome += gr_time_unit();
	welcome += gr_content_map();
	welcome += gr_team_names();
	
	/* Loop for connecteg players */
	
	for (auto &[teamname, team]: teams) {
		for (auto player : team.get_team_players()) {
			if (player->get_handshake() && !player->get_disconnected()) {
				welcome += gr_player_new_conn(player);
			}
		}
	}

	/* Loop for eggs */
	
	for (auto &[teamname, team]: teams) {
		for (auto player : team.get_team_players()) {
			if (!player->get_handshake()) {
				int parent = player->get_parent_id() >= 0 ? player->get_parent_id() : player->get_id();
				welcome += gr_egg_laid_by_player(player->get_id(), parent, player->get_y(), player->get_x());
			}
		}
	}
	return welcome;
}

void	Game::check_end() {
	int max_level_ctr;
	bool	any_alive = false;
	for (auto &[key, team] : teams) {
		auto players = team.get_team_players();
		max_level_ctr = 0;
		for (auto player : players) {
			if (player->get_level() == 8)
				++max_level_ctr;
			any_alive = true;
		}
		if (max_level_ctr >= 6) {
			end = true;
			winner_team = key;
			send2grclients(gr_game_end());
			std::cout << "Team " << winner_team << " wins the game.\n";
			break ;
		}
	}
	if (!any_alive) {
		end = true;
		winner_team = "stagnation";
		send2grclients(gr_game_end());
		std::cout << "Game ended by stagnation.\n";
	}
}
