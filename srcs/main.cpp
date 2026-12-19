#include <iostream>
#include <csignal>
#include <cstring>
#include "Parser.hpp"
#include "TCPServer.hpp"
#include "Inventory.hpp"
#include "Team.hpp"
#include "Player.hpp"
#include "Game.hpp"
#include "Utils.hpp"

// ./server -p 8080 -x 10 -y 10 --names hola que tal -c 4 -t 100

static volatile sig_atomic_t	g_stop_signal = 0;

static void	stop_handler(int sig) {
	g_stop_signal = sig;
}

static void	install_stop_handlers() {
	struct sigaction	sa = {};

	sa.sa_handler = stop_handler;
	sigemptyset(&sa.sa_mask);
	sa.sa_flags = 0; // no SA_RESTART: a signal interrupts poll() with EINTR
	sigaction(SIGINT, &sa, NULL);  // Ctrl+C
	sigaction(SIGTERM, &sa, NULL); // kill
	sigaction(SIGQUIT, &sa, NULL); // Ctrl+'\'
	signal(SIGPIPE, SIG_IGN);      // writing to a closed peer must not kill the server (macOS has no MSG_NOSIGNAL)
}

int main(int argc, char **argv) {
	Parser	parser(argc, argv);
	Game	game(&parser);

	TCPServer server(parser.getPort(), game);
	install_stop_handlers();

	while (!game.get_end() && !g_stop_signal) {
		game.run_tick();
		server.inputOutputComms();
	}
	if (g_stop_signal) {
		std::cout << "Closing server (" << strsignal(g_stop_signal) << ")\n";
	}
	return 0;
}
