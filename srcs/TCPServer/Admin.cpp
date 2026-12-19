#include "TCPServer.hpp"
#include <algorithm>
#include <iomanip>

void	TCPServer::addAdminToPoll() {
	if (isatty(STDIN_FILENO) == false) {
		return ;
	}
	int	fd = STDIN_FILENO;
	addToPoll(fd, POLLIN);
	game.add_player_to_fdmap(fd, new Player(&this->game));
	players = game.get_players_map();
	players[fd]->set_sock_fd(fd);
}

void TCPServer::processAdminCommand(const std::string& command) {
	std::istringstream iss(command);
	std::string cmd;
	iss >> cmd;
	
	if (cmd == "help") {
		std::cerr << "Available admin commands:" << std::endl;
		std::cerr << "  help  - Show this help" << std::endl;
		std::cerr << "  info  - List connected players info" << std::endl;
		std::cerr << "  status - Teams, players, levels, inventories (one table)" << std::endl;
		std::cerr << "  debug - Show/Hide stdout - on/off" << std::endl;
		std::cerr << "  time  - Modify time unit 1-1000" << std::endl;
	} else if (cmd == "debug") {
		std::string mode;
		
		if (iss >> mode) {
			if (mode == "off") {
				if (freopen("/dev/null", "w", stdout) == NULL) {
					perror("freopen");
				} else {
					std::cerr << "Debug output disabled" << std::endl;
					std::cout.flush();
				}
			} else if (mode == "on") {
				if (freopen("/dev/tty", "w", stdout) == NULL) {
					int new_stdout = dup2(STDERR_FILENO, STDOUT_FILENO);
					if (new_stdout == -1) {
						perror("Failed to restore stdout");
					}
				}
				std::cerr << "Debug output enabled" << std::endl;
			} else {
				std::cerr << "Usage: debug on/off" << std::endl;
			}
		}
	} else if (cmd == "info") {

		std::cerr << (
			(this->game.get_debug() == true) ? ("Debug mode: ENABLED - Cmd queue size: " + std::to_string(QUEUE_SIZE_DBG) + " - Players stay alive without food") : ("Debug mode: DISABLED - Cmd queue size: " + std::to_string(QUEUE_SIZE))
		) << std::endl << std::endl;

		std::cerr << "Active connections (" << players.size() << "):" << std::endl;
		for (const auto& pair : players) {
			int fd = pair.first;
			int state = pair.second->get_state();
			bool gr_client = pair.second->is_graphic_client();
			std::string type = ((fd == 0) ? "Admin" : (gr_client == true) ? "Graphic" : (state == Player_States::Handshake) ? "Wating for handshake" : "Player");

			std::cerr << "  FD " << fd
					  << "\t - Type: " << type
					  << ((type == "Player") ? ("\n\t - Team: " + pair.second->get_team_name()) : "")
					  << ((type == "Player") ? ("\n\t - Dir:  " + std::string(1, pair.second->get_dir())) : "")
					  << ((type == "Player") ? ("\n\t - Pos:  (" + std::to_string(pair.second->get_x()) + "," + std::to_string(pair.second->get_y()) + ")") : "");
			
			if (type == "Player") {
				Inventory &inv = pair.second->get_inv();
				std::cerr << "\n\t ------------- "
						  << "\n\t - Nourriture: " << inv.get_nourriture()
						  << "\n\t - Linemate:   " << inv.get_linemate()
						  << "\n\t - Deraumere:  " << inv.get_deraumere()
						  << "\n\t - Sibur:      " << inv.get_sibur()
						  << "\n\t - Mendiane:   " << inv.get_mendiane()
						  << "\n\t - Phiras:     " << inv.get_phiras()
						  << "\n\t - Thystame:   " << inv.get_thystame();
			}
					  
			std::cerr << "\n--------------------------------" << std::endl;

		}
	} else if (cmd == "status") {
		printStatus();
	} else if (cmd == "time") {
		uint64_t time_mod;
		if (iss >> time_mod) {
			uint64_t old_time = this->game.get_tick_millis();
			if (time_mod != old_time) {
				this->game.set_tick_millis(time_mod);
				this->game.send2grclients(this->game.gr_time_unit());
				std::cerr << "New time: " << time_mod << std::endl;
			} else {
				std::cerr << "Same time as before: " << time_mod << std::endl;
			}
		} else {
			std::cerr << "There was an error. Current time: " << this->game.get_tick_millis() << std::endl;
		}
	} else {
		std::cerr << "Unknown command: " << cmd << ". Type 'help' for available commands." << std::endl;
	}
}

// One table with every team: alive players, free slots, levels, and for each
// player its level, inventory, position, orientation and current action.
void	TCPServer::printStatus() {
	std::ostringstream	out;

	out << "Map " << game.get_map_width() << "x" << game.get_map_height()
		<< "  time unit " << game.get_tick_millis() << std::endl;
	for (auto &[name, team] : game.get_teams()) {
		std::vector<Player *>	alive;
		int						levels[9] = {0};

		for (Player *p : team.get_team_players()) {
			if (p->get_handshake() && !p->get_dead()) {
				alive.push_back(p);
				if (p->get_level() >= 1 && p->get_level() <= 8)
					++levels[p->get_level()];
			}
		}
		std::sort(alive.begin(), alive.end(), [](Player *a, Player *b) {
			return a->get_level() != b->get_level() ? a->get_level() > b->get_level() : a->get_id() < b->get_id();
		});
		out << std::endl << "TEAM " << name << "  " << alive.size() << " alive, "
			<< team.get_avail_conns() << " free slot(s)  levels:";
		for (int l = 8; l >= 1; --l)
			if (levels[l])
				out << " L" << l << "x" << levels[l];
		out << "  level-8: " << levels[8] << "/6" << std::endl;
		if (alive.empty())
			continue ;
		out << "  " << std::setw(5) << "id" << std::setw(4) << "lvl"
			<< std::setw(6) << "food" << std::setw(5) << "lin" << std::setw(5) << "der" << std::setw(5) << "sib"
			<< std::setw(5) << "men" << std::setw(5) << "phi" << std::setw(5) << "thy"
			<< std::setw(10) << "pos" << "  dir  action" << std::endl;
		for (Player *p : alive) {
			Inventory	&inv = p->get_inv();
			std::string	pos = "(" + std::to_string(p->get_x()) + "," + std::to_string(p->get_y()) + ")";
			std::string	action = "idle";

			if (p->get_disconnected())
				action = "disconnected";
			else if (p->get_is_encantating())
				action = "incantating";
			else if (p->has_queued_actions())
				action = p->get_current_command().cmd_name;
			out << "  " << std::setw(5) << ("#" + std::to_string(p->get_id())) << std::setw(4) << p->get_level()
				<< std::setw(6) << inv.get_nourriture() << std::setw(5) << inv.get_linemate()
				<< std::setw(5) << inv.get_deraumere() << std::setw(5) << inv.get_sibur()
				<< std::setw(5) << inv.get_mendiane() << std::setw(5) << inv.get_phiras()
				<< std::setw(5) << inv.get_thystame() << std::setw(10) << pos
				<< "   " << (char)p->get_dir() << "   " << action << std::endl;
		}
	}
	std::cerr << out.str();
}

bool	TCPServer::readAdminData(size_t *idx) {
	char	buffer[4096];
					
	memset(buffer, 0, sizeof(buffer));
	int readBytes = read(pollFds[*idx].fd, buffer, sizeof(buffer) - 1);

	if (readBytes <= 0) { // Ctrl + D
		std::cout << "Closing server\n";
		this->game.set_end(true);
		return false;
	} else { //data received
		std::string command(buffer);

		command.erase(0, command.find_first_not_of(" \t\n\r\f\v"));
		command.erase(command.find_last_not_of(" \t\n\r\f\v") + 1);
		processAdminCommand(command);
	}
	return true;
}
