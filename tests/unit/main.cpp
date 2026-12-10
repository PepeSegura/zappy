#include "framework.hpp"

#include <cstring>
#include <fstream>
#include <iostream>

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
		g_current_failures = 0;
		g_current_warnings = 0;
		g_current_log.clear();
		fprintf(stderr, "[ RUN  ] %s\n", tc.name);
		tc.fn();
		std::string status;
		if (g_current_failures) {
			++failed;
			status = "FAIL";
			fprintf(stderr, "[ FAIL ] %s\n", tc.name);
		} else if (g_current_warnings) {
			++passed;
			++warned;
			status = "WARN";
			fprintf(stderr, "[  OK  ] %s (with warnings)\n", tc.name);
		} else {
			++passed;
			status = "PASS";
			fprintf(stderr, "[  OK  ] %s\n", tc.name);
		}
		results.push_back({tc.name, status, g_current_log});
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
