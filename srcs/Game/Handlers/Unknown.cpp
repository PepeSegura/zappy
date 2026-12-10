#include "Game.hpp"

void Game::_Unknown(Player *p)
{
	std::cout << "UNKNOWN COMMAND: " << p->get_current_command().cmd_name << "\n";
	p->set_send_buffer("ko\n");
}
