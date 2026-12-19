#pragma once

# include <sys/poll.h>
# include <sys/socket.h>
# include <netinet/in.h>
# include <arpa/inet.h>
# include <unistd.h>
# include <cstdio>
# include <vector>
# include <map>
# include <utility>
# include <cstdlib>
# include <cstring>
# include <cerrno>
# include <iostream>
# include <sstream>


# include "Player.hpp"
# include "Game.hpp"
# include "Messages.hpp"

// macOS has no MSG_NOSIGNAL: SIGPIPE is ignored in main() instead
# ifndef MSG_NOSIGNAL
#  define MSG_NOSIGNAL 0
# endif

# define MAX_CLIENTS 1024
# define SEND_CHUNK 4096 // max bytes per send(): a blocking send this small does not block after POLLOUT

typedef std::vector<pollfd>::iterator	poll_iterator;

class TCPServer {
	private:
		int						socketFd;
		struct sockaddr_in		server_addr;
		std::vector<pollfd>		pollFds;
		Game					&game;
		std::map<int, Player *>	&players;
		

		void	acceptClient();
		bool	readAdminData(size_t *idx);
		void	processAdminCommand(const std::string& command);
		void	printStatus();
		void	readClientData(size_t *idx);
		void	disconnectClient(size_t *idx);
		void	createBindSocket(int port);
		void	addToPoll(int fd, int flags);
		void	addAdminToPoll();
		void	updatePollEvents();
		void	sendClientData(size_t *idx);

	public:
		TCPServer(int port, Game &);
		~TCPServer();
		
		void 	inputOutputComms();
};