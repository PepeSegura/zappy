#include "Game.hpp"

double	Game::dist_copy_pos(Player *origin, Player *dest, int y, int x)
{
	int ay = origin->get_y();
	int ax = origin->get_x();
	int by = dest->get_y();
	int bx = dest->get_x();
	// std::cout << "Getting distance from: (" << ay <<", "<< ax << ") to -> (" << by << ", " << bx <<")"<< std::endl;

	return (Utils::get_distance(ay, ax, (by + (y * this->map_height)), (bx + (x * this->map_width))));
}

std::pair<int, int>	Game::dda(Player *origin, Player *dest, int y_mod, int x_mod)
{
	int ay = origin->get_y();
	int ax = origin->get_x();
	int by = dest->get_y() + (y_mod * this->map_height);
	int bx = dest->get_x() + (x_mod * this->map_width);

	int dy = by - ay;
	int dx = bx - ax;

	int step = abs(dx) > abs(dy) ? abs(dx) : abs(dy);
	if (step == 0)
		return (std::pair<int, int>(ay, ax));

	double inc_x = dx / (double)step;
	double inc_y = dy / (double)step;

	double x = ax;
	double y = ay;

	for (int i = 0; i < step - 1; i++)
	{
		// std::cout << "(" << y << ", " << x << ")" << std::endl;
		y += inc_y;
		x += inc_x;
	}
	//std::cout << "BEFORE CONVERSION: (" << y << ", " << x << ") with map ("<< y_mod << ", " << x_mod << ")" << std::endl;
	if (y < 0 || y >= map_height)
		y -= (y_mod * this->map_height);
	if (x < 0 || x >= map_width)
		x -= (x_mod * this->map_width);
	//std::cout << "AFTER CONVERSION: (" << y << ", " << x << ")" << std::endl;
	return (std::pair<int, int>(y, x));
}

uint8_t Game::get_sound_direction(Player *origin, Player *dest)
{
	int vx = ((origin->get_x() - dest->get_x()) % map_width + map_width) % map_width;
	if (vx > map_width / 2)
		vx -= map_width;
	int vy = ((origin->get_y() - dest->get_y()) % map_height + map_height) % map_height;
	if (vy > map_height / 2)
		vy -= map_height;

	if (vx == 0 && vy == 0)
		return 0;

	int f = 0;
	int l = 0;
	switch (dest->get_dir()) {
		case 'N':
			f = -vy;
			l = -vx;
			break;
		case 'S':
			f = vy;
			l = vx;
			break;
		case 'E':
			f = vx;
			l = -vy;
			break;
		case 'W':
			f = -vx;
			l = vy;
			break;
		default:
			break;
	}

	int rf = 0;
	int rl = 0;
	int af = std::abs(f);
	int al = std::abs(l);
	if (af > al)
		rf = (f > 0) ? 1 : -1;
	else if (al > af)
		rl = (l > 0) ? 1 : -1;
	else {
		rf = (f > 0) ? 1 : -1;
		rl = (l > 0) ? 1 : -1;
	}

	if (rf == 1 && rl == 0) return 1;
	if (rf == 1 && rl == 1) return 2;
	if (rf == 0 && rl == 1) return 3;
	if (rf == -1 && rl == 1) return 4;
	if (rf == -1 && rl == 0) return 5;
	if (rf == -1 && rl == -1) return 6;
	if (rf == 0 && rl == -1) return 7;
	if (rf == 1 && rl == -1) return 8;
	return 0;
}

void Game::_Broadcast(Player *p)
{
	std::string msg = p->get_current_command().args;
	std::cout << "EXECUTING BROADCAST\n";
	for (auto [fd, player] : this->playersfd_map)
	{
		if (player && player->get_handshake() && !player->is_graphic_client() && player != p)
		{
			player->set_send_buffer("message " + std::to_string(get_sound_direction(p, player)) + "," + msg + "\n");
		}
	}
	p->set_send_buffer("ok\n");
	send2grclients(gr_player_broadcast(p->get_id(), msg));
}
