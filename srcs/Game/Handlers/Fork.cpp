#include "Game.hpp"

void Game::_Fork(Player *p)
{
	std::string args = p->get_current_command().args;
	if (args.empty() == false) {
		this->_Unknown(p);
		return ;
	}
	std::cout << "EXECUTING FORK\n";

	Player *egg = new Player(p->get_team_name(), now, this, get_new_id());

	egg->set_x(p->get_x());
	egg->set_y(p->get_y());

	this->teams[p->get_team_name()].inc_max_conns();
	this->teams[p->get_team_name()].add_player(egg);
	this->map[p->get_y()][p->get_x()].add_player_to_team(egg);
	
	egg->set_was_forked(true);
	egg->set_parent_id(p->get_id());

	p->set_send_buffer("ok\n");
	send2grclients(gr_player_fork(p->get_id()));
	send2grclients(gr_egg_laid_by_player(egg->get_id(), p->get_id(), p->get_y(), p->get_x()));
}
