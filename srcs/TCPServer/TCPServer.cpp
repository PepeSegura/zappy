#include "TCPServer.hpp"

TCPServer::TCPServer(int port, Game &game): game(game), players(game.get_players_map()){

	createBindSocket(port);

	addToPoll(socketFd, POLLIN);
	addAdminToPoll();

	std::cout << "Server listening on port " << port << std::endl;
}

TCPServer::~TCPServer() {
	for (size_t i = 0; i < pollFds.size(); i++) {
		if (socketFd != pollFds[i].fd) {
			close(pollFds[i].fd);
		}
	}
	if (socketFd != -1) {
		close(socketFd);
	}
}

// Ask poll() for POLLOUT only for the clients that have something to send: a socket is
// almost always writable, so asking it for every client wakes poll() up at once (active wait).
void	TCPServer::updatePollEvents() {
	for (pollfd &pfd : pollFds) {
		if (pfd.fd == socketFd || pfd.fd == STDIN_FILENO) {
			continue;
		}
		auto it = players.find(pfd.fd);
		bool pending = it != players.end() && it->second && !it->second->get_unsent_output().empty();
		pfd.events = POLLIN | (pending ? POLLOUT : 0);
	}
}

void	TCPServer::inputOutputComms() { //manages network comms with clients through buffers
	players = game.get_players_map();
	updatePollEvents();
	int	pollRet = poll(pollFds.data(), pollFds.size(), game.ms_until_next_tick());
	if (pollRet == -1)
	{
		if (errno == EINTR) {
			this->game.set_end(true);
			return ;
		}
		exit(EXIT_FAILURE);
	}
	else if (pollRet == 0)
	{
		//std::cout << "Poll timeout. No events\n";
	} else {
		players = game.get_players_map();
		for (size_t i = 0; i < pollFds.size(); i++) {
			if (pollFds[i].revents & (POLLIN | POLLHUP | POLLERR)) { //read event or peer closed
				if (pollFds[i].fd == socketFd) { //new connection
					acceptClient();
				} else if (pollFds[i].fd == STDIN_FILENO) { //admin input from stdin
					if (!readAdminData(&i)) return ;
				} else { //received client message
					readClientData(&i);
				}
			} else if (pollFds[i].revents & POLLOUT){ //write event
				sendClientData(&i);
			}
		}
	}
}

void	TCPServer::acceptClient() {
	int clientFd = accept(socketFd, NULL, NULL);
					
	if (clientFd < 0) {
		perror("accept");
		return ;
	}
	if (pollFds.size() < MAX_CLIENTS) {
		addToPoll(clientFd, POLLIN);	// POLLOUT is added while there is something to send	
		std::cout << "Client with fd " << clientFd << " accepted.\n";
		game.add_player_to_fdmap(clientFd, new Player(&this->game));
		players = game.get_players_map();
		players[clientFd]->set_sock_fd(clientFd);
		players[clientFd]->set_send_buffer("BIENVENUE\n");
		return ;
	}
	std::cerr << "Error: server: too many clients.\n";
	close(clientFd);
}

// Sends at most SEND_CHUNK bytes of the client's buffer and keeps the rest for the next
// POLLOUT. Sockets stay blocking (subject), but poll() said there is room, so a small send
// does not block: a client that does not read can no longer freeze the server.
void	TCPServer::sendClientData(size_t *idx) {
	auto it = players.find(pollFds[*idx].fd);
	if (it == players.end() || !it->second) {
		return ;
	}
	Player *player = it->second;
	std::string_view out = player->get_unsent_output();
	if (!out.empty()) {
		size_t chunk = std::min(out.size(), (size_t)SEND_CHUNK);
		ssize_t sent = send(pollFds[*idx].fd, out.data(), chunk, MSG_NOSIGNAL);
		if (sent < 0) {
			if (errno != EINTR) {
				disconnectClient(idx);	// peer gone (EPIPE, ECONNRESET...)
			}
			return ;
		}
		player->consume_send_buffer(sent);
	}
	if (player->get_unsent_output().empty() && player->get_dead()) { //dead and notified: remove him
		disconnectClient(idx);
	}
}

void	TCPServer::readClientData(size_t *idx) {
	char	buffer[4096];
					
	memset(buffer, 0, sizeof(buffer));
	int readBytes = recv(pollFds[*idx].fd, buffer, sizeof(buffer) - 1, 0);

	if (readBytes < 0) { //closed
		std::cerr << "Error: server: Socket " << pollFds[*idx].fd << " is closed.\n";
		disconnectClient(idx);
	} else if (readBytes == 0) { //disconnected
		disconnectClient(idx);
	} else { //data received
		// std::cout << "Received from clientFd " << pollFds[*idx].fd << ": [[" << buffer << "]]\n";
		Player *pl = players[pollFds[*idx].fd];
		// Only a client already waiting for a free slot of a full team (design choice: the AI
		// waits for an egg to hatch) has its queue replaced: the new data is a new team name.
		// A team name that was not tried yet must stay, even if more data arrives before the tick.
		if (pl->get_state() == Player_States::Handshake && pl->handshakeNotified) {
			pl->pop_all_commands();
		}
		pl->add_buffer_or_parse_msg(std::string(buffer, readBytes));
	}
}

void	TCPServer::disconnectClient(size_t *idx) {
	std::cout << "Client " << pollFds[*idx].fd << " disconnected.\n";
	game.remove_player(game.get_players_map()[pollFds[*idx].fd]);
	close(pollFds[*idx].fd);
	poll_iterator it_poll = pollFds.begin();
	pollFds.erase(it_poll + *idx);
	--(*idx);
}

void	TCPServer::createBindSocket(int port) { //create and configure socket
	socketFd = socket(AF_INET, SOCK_STREAM, 0);
	if (socketFd == -1)
	{
		perror("socket");
		exit(EXIT_FAILURE);
	}

	int reuse = 1;
	if (setsockopt(socketFd, SOL_SOCKET, SO_REUSEADDR, (const char *)&reuse, sizeof(reuse)) < 0)
	{
		perror("setsockopt(SO_REUSEADDR)");
		exit(EXIT_FAILURE);
	}

	memset(&server_addr, 0, sizeof(server_addr));
	server_addr.sin_family = AF_INET;
	server_addr.sin_port = htons(port);
	server_addr.sin_addr.s_addr = htonl(INADDR_ANY);

	//upon successful socket creation, bind and start listening

	if (bind(socketFd, (struct sockaddr *)&server_addr, sizeof(server_addr)) == -1)
	{
		perror("bind");
		exit(EXIT_FAILURE);
	}

	if (listen(socketFd, 16) == -1)
	{
		perror("Listening failed");
		exit(EXIT_FAILURE);
	}
}

void	TCPServer::addToPoll(int fd, int flags) {
	pollfd	tmp;

	tmp.fd = fd;
	tmp.events = flags;

	pollFds.push_back(tmp);
}
