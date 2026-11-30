#include "framework.hpp"

#include <cstring>
#include <fstream>
#include <iostream>

std::vector<TestCase> &test_registry() {
	static std::vector<TestCase> registry;
	return registry;
}

int g_current_failures = 0;
int g_current_warnings = 0;

int main(int argc, char **argv) {
	// The server code is very chatty on stdout/stderr: silence it.
	if (!freopen("/dev/null", "w", stdout))
		perror("freopen");
	std::ofstream null_stream("/dev/null");
	std::cout.rdbuf(null_stream.rdbuf());
	std::cerr.rdbuf(null_stream.rdbuf());

	const char *filter = (argc > 1) ? argv[1] : nullptr;
	int passed = 0, failed = 0, warned = 0;
	std::vector<std::string> failed_names;

	for (auto &tc : test_registry()) {
		if (filter && !strstr(tc.name, filter))
			continue;
		g_current_failures = 0;
		g_current_warnings = 0;
		fprintf(stderr, "[ RUN  ] %s\n", tc.name);
		tc.fn();
		if (g_current_failures) {
			++failed;
			failed_names.push_back(tc.name);
			fprintf(stderr, "[ FAIL ] %s\n", tc.name);
		} else {
			++passed;
			if (g_current_warnings) ++warned;
			fprintf(stderr, "[  OK  ] %s%s\n", tc.name, g_current_warnings ? " (with warnings)" : "");
		}
	}

	fprintf(stderr, "\n==== Unit tests: %d passed (%d with warnings), %d failed ====\n", passed, warned, failed);
	for (auto &n : failed_names)
		fprintf(stderr, "  failed: %s\n", n.c_str());
	return failed ? 1 : 0;
}
