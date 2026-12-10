#include "framework.hpp"

#include <csignal>
#include <cstring>
#include <fstream>
#include <iostream>
#include <string>
#include <sys/wait.h>
#include <unistd.h>

// Usage: ./unit_tests [--list] [--json FILE] [name-filter]   (filter = part of the test name)

std::vector<TestCase> &test_registry() {
	static std::vector<TestCase> registry;
	return registry;
}

int			g_current_failures = 0;
int			g_current_warnings = 0;
std::string	g_current_log;

static std::string json_escape(const std::string &s) {
	std::string out;
	for (unsigned char c : s) {
		switch (c) {
			case '"': out += "\\\""; break;
			case '\\': out += "\\\\"; break;
			case '\n': out += "\\n"; break;
			case '\r': out += "\\r"; break;
			case '\t': out += "\\t"; break;
			default:
				if (c < 0x20) {
					char buf[8];
					snprintf(buf, sizeof(buf), "\\u%04x", c);
					out += buf;
				} else {
					out += (char)c;
				}
		}
	}
	return out;
}

// Every test runs in its own child process, so a test that crashes, aborts (ASan) or calls
// exit() (the server code does it on fatal errors) is reported as a failure and the other
// tests still run. The child's stderr is the test log; its counters come through a pipe.
static const unsigned TEST_TIMEOUT_S = 30;

static std::string read_all_fd(int fd) {
	std::string out;
	char buf[4096];
	ssize_t n;
	while ((n = read(fd, buf, sizeof(buf))) > 0)
		out.append(buf, n);
	return out;
}

static void run_isolated(const TestCase &tc, int &failures, int &warnings, std::string &log) {
	int log_pipe[2], res_pipe[2];
	if (pipe(log_pipe) || pipe(res_pipe)) {
		failures = 1;
		log = "    FAIL runner: pipe() failed\n";
		return;
	}
	fflush(nullptr);
	pid_t pid = fork();
	if (pid == 0) {
		close(log_pipe[0]);
		close(res_pipe[0]);
		dup2(log_pipe[1], 2);
		close(log_pipe[1]);
		alarm(TEST_TIMEOUT_S);
		tc.fn();
		std::string res = std::to_string(g_current_failures) + " " + std::to_string(g_current_warnings) + "\n";
		if (write(res_pipe[1], res.data(), res.size()) < 0)
			_exit(3);
		_exit(0);   // no static destructors / leak check of the server's globals
	}
	close(log_pipe[1]);
	close(res_pipe[1]);
	log = read_all_fd(log_pipe[0]);
	std::string res = read_all_fd(res_pipe[0]);
	close(log_pipe[0]);
	close(res_pipe[0]);
	int status = 0;
	waitpid(pid, &status, 0);
	if (pid > 0 && sscanf(res.c_str(), "%d %d", &failures, &warnings) == 2)
		return;
	failures = 1;
	warnings = 0;
	std::string why;
	if (pid < 0)
		why = "fork() failed";
	else if (WIFSIGNALED(status) && WTERMSIG(status) == SIGALRM)
		why = "timed out after " + std::to_string(TEST_TIMEOUT_S) + "s";
	else if (WIFSIGNALED(status))
		why = std::string("killed by signal ") + strsignal(WTERMSIG(status));
	else
		why = "the test process called exit(" + std::to_string(WEXITSTATUS(status)) + ") before the test ended"
			" (the code under test exits instead of returning an error)";
	log += "    FAIL " + why + "\n";
}

struct Result {
	std::string	name;
	std::string	status;
	std::string	detail;
};

int main(int argc, char **argv) {
	const char *filter = nullptr;
	const char *json_path = nullptr;
	bool		list = false;
	for (int i = 1; i < argc; ++i) {
		if (!strcmp(argv[i], "--json") && i + 1 < argc)
			json_path = argv[++i];
		else if (!strcmp(argv[i], "--list"))
			list = true;
		else
			filter = argv[i];
	}
	if (list) { // print the test names (matching the filter) and exit
		for (auto &tc : test_registry())
			if (!filter || strstr(tc.name, filter))
				printf("%s\n", tc.name);
		return 0;
	}

	// The server code is very chatty on stdout/stderr: silence it.
	if (!freopen("/dev/null", "w", stdout))
		perror("freopen");
	std::ofstream null_stream("/dev/null");
	std::cout.rdbuf(null_stream.rdbuf());
	std::cerr.rdbuf(null_stream.rdbuf());

	int passed = 0, failed = 0, warned = 0;
	std::vector<Result> results;

	for (auto &tc : test_registry()) {
		if (filter && !strstr(tc.name, filter))
			continue;
		fprintf(stderr, "[ RUN  ] %s\n", tc.name);
		int fails = 0, warns = 0;
		std::string log;
		run_isolated(tc, fails, warns, log);
		fputs(log.c_str(), stderr);
		std::string status;
		if (fails) {
			++failed;
			status = "FAIL";
			fprintf(stderr, "[ FAIL ] %s\n", tc.name);
		} else if (warns) {
			++passed;
			++warned;
			status = "WARN";
			fprintf(stderr, "[  OK  ] %s (with warnings)\n", tc.name);
		} else {
			++passed;
			status = "PASS";
			fprintf(stderr, "[  OK  ] %s\n", tc.name);
		}
		results.push_back({tc.name, status, log});
	}

	fprintf(stderr, "\n==== Unit tests: %d passed (%d with warnings), %d failed ====\n", passed, warned, failed);
	for (auto &r : results)
		if (r.status == "FAIL")
			fprintf(stderr, "  failed: %s\n", r.name.c_str());

	if (json_path) {
		std::ofstream js(json_path);
		js << "{\"suite\": \"unit\", \"tests\": [\n";
		for (size_t i = 0; i < results.size(); ++i) {
			js << "  {\"name\": \"" << json_escape(results[i].name)
			   << "\", \"status\": \"" << results[i].status
			   << "\", \"detail\": \"" << json_escape(results[i].detail) << "\"}"
			   << (i + 1 < results.size() ? ",\n" : "\n");
		}
		js << "]}\n";
	}
	return failed ? 1 : 0;
}
