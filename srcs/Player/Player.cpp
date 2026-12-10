#include "Player.hpp"
#include "Game.hpp"
#include "Utils.hpp"

Player::~Player()
{
}

Player::Player(Game *game)
{
	// std::cout << "PLAYER(Game *game)\n";
	this->graphic_client = false;

	this->game_ptr = game;
	this->inv = Inventory();

	this->handshake_finished = false;
	this->state = Player_States::Handshake;
	last_action_start_time = std::chrono::system_clock::from_time_t(0);

	this->dead = false;
	this->x = 0;
	this->y = 0;
	this->level = 1;
	this->dir = "NSWE"[Utils::random_between(0, 3)];
	this->is_disconnected = false;
	this->is_encantating = false;
	this->encantation_prechecked = false;
	this->already_hatched = false;
	this->death_notified = false;
	this->was_forked = false;
	this->inv.add_nourriture(10);
	this->ticks_until_eat = 0;
	this->egg_creation = std::chrono::system_clock::from_time_t(0);
	this->sock_fd = -1;
	this->id = -1;
	this->parent_id = -1;
	this->incantationFailed = false;
	this->firstPrecheck = false;
	this->handshakeNotified = false;
	this->incantation = nullptr;
}

Player::Player(std::string team, timePoint egg_creation, Game *game, int id)
{
	// std::cout << "PLAYER(std::string team)\n";
	this->graphic_client = false;

	this->game_ptr = game;
	this->team_name = team;
	this->inv = Inventory();

	this->handshake_finished = false;
	this->state = Player_States::Handshake;
	last_action_start_time = std::chrono::system_clock::from_time_t(0);
	
	this->dead = false;
	this->x = 0;
	this->y = 0;
	this->level = 1;
	this->dir = "NSWE"[Utils::random_between(0, 3)];
	this->is_disconnected = true;
	this->is_encantating = false;
	this->encantation_prechecked = false;
	this->already_hatched = false;
	this->death_notified = false;
	this->was_forked = false;
	this->inv.add_nourriture(10);
	this->ticks_until_eat = 0;
	this->egg_creation = egg_creation;
	this->sock_fd = -1;
	this->id = id;
	this->parent_id = -1;
	this->incantationFailed = false;
	this->firstPrecheck = false;
	this->handshakeNotified = false;
	this->incantation = nullptr;
}

Player&  Player::operator=(const Player &other)
{
	this->graphic_client = other.graphic_client;
	this->game_ptr = other.game_ptr;
	this->team_name = other.team_name;
	this->inv = other.inv;
	this->level = other.level;
	this->dir = other.dir;
	this->x = other.x;
	this->y = other.y;
	this->dead = other.dead;
	this->handshake_finished = other.handshake_finished;
	this->was_forked = other.was_forked;

	this->sock_fd = other.sock_fd;
	this->state = other.state;
	this->send_buffer = other.send_buffer;
	this->msg_to_parse = other.msg_to_parse;
	this->recv_buffer = other.recv_buffer;
	this->last_action_start_time = other.last_action_start_time;
	this->command_queue = other.command_queue;
	this->incantationFailed = other.incantationFailed;
	this->firstPrecheck = other.firstPrecheck;
	this->handshakeNotified = other.handshakeNotified;
	this->incantation = other.incantation;
	return (*this);
}

void Player::parse_msg()
{
	if (!this->msg_to_parse.empty() && this->msg_to_parse.back() == '\n')
		this->msg_to_parse.pop_back();
	if (!this->msg_to_parse.empty() && this->msg_to_parse.back() == '\r')
		this->msg_to_parse.pop_back();

	this->add_command(this->msg_to_parse);
	this->msg_to_parse.clear();
}

void	Player::add_buffer_or_parse_msg(const std::string &buffer)
{
	size_t start = 0;

	while (start < buffer.size())
	{
		size_t nl_pos = buffer.find('\n', start);
		if (nl_pos == std::string::npos)
		{
			if (this->recv_buffer.size() + (buffer.size() - start) <= 65536)
				this->recv_buffer.append(buffer, start, buffer.size() - start);
			return ;
		}
		this->recv_buffer.append(buffer, start, nl_pos - start + 1);
		this->msg_to_parse.swap(this->recv_buffer);
		this->recv_buffer.clear();
		this->parse_msg();
		start = nl_pos + 1;
	}
}

void	Player::pop_command() {
	if (this->command_queue.empty())
		return ;
	this->command_queue.pop_front();
}

void	Player::pop_all_commands() {
	if (this->command_queue.empty())
		return ;
	this->command_queue.clear();
	this->handshakeNotified = false;
}

void	Player::rehash_queue() {
	for (Command_Data &cmd : this->command_queue)
		cmd.cmd = hashString(cmd.cmd_name, this->graphic_client);
}

/*_____GETTERS_____*/

bool	Player::is_graphic_client() const
{
	return (this->graphic_client);
}


std::string	Player::get_team_name() const
{
	return (this->team_name);
}

std::string	Player::get_recv_buffer() const
{
	return (this->recv_buffer);
}

const std::string	&Player::get_send_buffer() const
{
	return (this->send_buffer);
}

Inventory&	Player::get_inv()
{
	return (this->inv);
}

int	Player::get_level() const
{
	return (this->level);
}

uint8_t	Player::get_dir() const
{
	return (this->dir);
}

int	Player::get_x() const
{
	return (this->x);
}

int	Player::get_y() const
{
	return (this->y);
}

int	Player::get_sock_fd() const
{
	return (this->sock_fd);
}

int	Player::get_state() const
{
	return (this->state);
}

bool	Player::get_handshake() const
{
	return (this->handshake_finished);
}

timePoint Player::get_last_start_time() const {
	return this->last_action_start_time;
}

bool Player::get_disconnected() const {
	return this->is_disconnected;
}

bool Player::get_encantation_precheck() const {
	return this->encantation_prechecked;
}

bool Player::get_is_encantating() const {
	return this->is_encantating;
}

bool Player::get_dead() const {
	return this->dead;
}

bool Player::get_was_forked() const {
	return this->was_forked;
}

bool Player::get_already_hatched() const {
	return this->already_hatched;
}

int Player::get_id() const {
	return this->id;
}

int Player::get_parent_id() const {
	return this->parent_id;
}

bool Player::get_death_notified() const {
	return this->death_notified;
}

bool Player::is_hatched() const {
	auto now = std::chrono::high_resolution_clock::now();
	return (now - egg_creation >= EGG_HATCH_TICKS * game_ptr->get_tick_interval());
}

/*_____SETTERS_____*/

void	Player::set_graphic_client(bool flag)
{
	this->graphic_client = flag;
}

void	Player::set_level(int new_level)
{
	this->level = new_level;
}

void	Player::set_x(int new_x)
{
	this->x = new_x;
}

void	Player::set_y(int new_y)
{
	this->y = new_y;
}

void	Player::set_sock_fd(int new_sock_fd)
{
	this->sock_fd = new_sock_fd;
}

void	Player::set_state(int new_state)
{
	this->state = new_state;
}

void	Player::set_team_name(std::string &team_name)
{
	this->team_name = team_name;
}

void	Player::set_recv_buffer(std::string &buffer)
{
	this->recv_buffer = buffer;
}

void	Player::clear_send_buffer(void)
{
	this->send_buffer = "";
	this->send_offset = 0;
}

// Marks bytes as sent. Erasing the front of a big buffer at every send() would copy the
// rest each time, so only an offset moves; the sent part is dropped once it is large.
void	Player::consume_send_buffer(size_t sent)
{
	this->send_offset += sent;
	if (this->send_offset >= this->send_buffer.size()) {
		this->send_buffer.clear();
		this->send_offset = 0;
	} else if (this->send_offset > (1 << 20) && this->send_offset > this->send_buffer.size() / 2) {
		this->send_buffer.erase(0, this->send_offset);
		this->send_offset = 0;
	}
}

std::string_view	Player::get_unsent_output() const
{
	return std::string_view(this->send_buffer).substr(this->send_offset);
}

void	Player::set_send_buffer(std::string buffer)
{
	this->send_buffer += buffer;
}

void	Player::set_handshake(bool status)
{
	this->handshake_finished = status;
}

void	Player::set_already_hatched(bool hatched)
{
	this->already_hatched = hatched;
}

void	Player::set_was_forked(bool flag)
{
	this->was_forked = flag;
}

void	Player::set_death_notified(bool flag)
{
	this->death_notified = flag;
}

void	Player::set_parent_id(int pid)
{
	this->parent_id = pid;
}

void	Player::add_command(std::string trimmed_cmd) {
	size_t size_queue;
	(this->game_ptr->get_debug()) ? size_queue = QUEUE_SIZE_DBG : size_queue = QUEUE_SIZE;
	if (this->graphic_client) size_queue = QUEUE_SIZE_GRAPHIC;
	if (command_queue.size() < size_queue) { // TODO set back to 10
		size_t pos = trimmed_cmd.find(" ");
		Command_Data tmp;
		if (pos < trimmed_cmd.length()){
			size_t arg_start = trimmed_cmd.find_first_not_of(' ', pos);
			if (arg_start != std::string::npos)
				tmp.args = trimmed_cmd.substr(arg_start);
			trimmed_cmd = trimmed_cmd.substr(0, pos);
		}
		tmp.cmd_name = trimmed_cmd;
		tmp.cmd = hashString(tmp.cmd_name, this->graphic_client);
		command_queue.emplace_back(tmp);
	}
	// std::cout << "After adding: \n";
	// for (auto action : command_queue){
	// 	std::cout << action.cmd << "(" << action.cmd_name << ")" << ";" << action.args << std::endl;
	// }
}

void	Player::set_last_start_time(timePoint now) {
	this->last_action_start_time = now;
}

void	Player::set_disconnect(bool is_disconnected) {
	this->is_disconnected = is_disconnected;
}

void	Player::set_encantation_precheck(bool encantation_prechecked) {
	this->encantation_prechecked = encantation_prechecked;
}

void	Player::set_is_encantating(bool flag) {
	this->is_encantating = flag;
}

void	Player::set_dead(bool dead) {
	this->dead = dead;
}

bool	Player::has_queued_actions() const {
	return !this->command_queue.empty();
}

Command_Data	Player::get_current_command() const {
	return command_queue.front();
}

void	Player::handshake(Player *connected_player) {
	this->sock_fd = connected_player->sock_fd;
	this->state = Player_States::Free;
	this->handshake_finished = true;
	this->game_ptr = connected_player->game_ptr;
	this->is_disconnected = false;
	this->already_hatched = true;
	this->clear_send_buffer();
	this->recv_buffer = connected_player->recv_buffer;
	this->command_queue = connected_player->command_queue;
	this->command_queue.pop_front();
	this->incantation = connected_player->incantation;
}

void	Player::check_hatch_and_eat() {
	if (!already_hatched) {
		if (is_hatched() && was_forked) {
			already_hatched = true;
			this->game_ptr->send2grclients(this->game_ptr->gr_egg_hatch(this->id));
		} else {
			return ;
		}
	}

	if (--ticks_until_eat <= 0) {
		if (this->inv.get_nourriture() > 0) {
			this->inv.add_nourriture(-1);
			//notify inventory update here
			this->game_ptr->send2grclients(game_ptr->gr_player_inv(this->id));
			ticks_until_eat = FOOD_TICKS;
			if (handshake_finished)
				std::cout << "Player from team " << team_name << " is eating\n";
			else
				std::cout << "Egg    from team " << team_name << " is eating\n";
			return ;
		}
		if (this->game_ptr->get_debug())
			return ;
		if (handshake_finished)
			std::cout << "Player from team " << team_name << " died of hunger\n";
		else
			std::cout << "Egg    from team " << team_name << " died of hunger\n";
		dead = true;
		return ;
	}
}
