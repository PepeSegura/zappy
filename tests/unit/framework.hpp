#pragma once

// Minimal, dependency-free unit test framework.
// Results are printed with fprintf(stderr) because the server code writes a lot
// to std::cout / std::cerr, which the runner silences. Every message is also
// kept in g_current_log so the runner can write a JSON report (--json FILE).

#include <cstdarg>
#include <cstdio>
#include <functional>
#include <sstream>
#include <string>
#include <vector>

struct TestCase {
	const char				*name;
	std::function<void()>	fn;
};

std::vector<TestCase>	&test_registry();
extern int				g_current_failures;
extern int				g_current_warnings;
extern std::string		g_current_log;

struct TestRegistrar {
	TestRegistrar(const char *name, std::function<void()> fn) {
		test_registry().push_back({name, fn});
	}
};

#define TEST(name) \
	static void name(); \
	static TestRegistrar registrar_##name(#name, name); \
	static void name()

// Prints a message to stderr and keeps it for the JSON report.
inline void test_log(const char *fmt, ...) {
	char buf[4096];
	va_list ap;
	va_start(ap, fmt);
	vsnprintf(buf, sizeof(buf), fmt, ap);
	va_end(ap);
	fputs(buf, stderr);
	g_current_log += buf;
}

template <typename T>
std::string test_to_string(const T &v) {
	std::ostringstream oss;
	oss << v;
	return oss.str();
}

inline std::string test_escape(const std::string &s) {
	std::string out;
	for (char c : s) {
		if (c == '\n') out += "\\n";
		else if (c == '\r') out += "\\r";
		else out += c;
	}
	return out;
}

#define CHECK(cond) do { \
	if (!(cond)) { \
		++g_current_failures; \
		test_log("    FAIL %s:%d: %s\n", __FILE__, __LINE__, #cond); \
	} \
} while (0)

#define CHECK_MSG(cond, msg) do { \
	if (!(cond)) { \
		++g_current_failures; \
		test_log("    FAIL %s:%d: %s -- %s\n", __FILE__, __LINE__, #cond, std::string(msg).c_str()); \
	} \
} while (0)

#define CHECK_EQ(a, b) do { \
	auto _va = (a); auto _vb = (b); \
	if (!(_va == _vb)) { \
		++g_current_failures; \
		test_log("    FAIL %s:%d: %s == %s\n      got:      [%s]\n      expected: [%s]\n", \
			__FILE__, __LINE__, #a, #b, \
			test_escape(test_to_string(_va)).c_str(), test_escape(test_to_string(_vb)).c_str()); \
	} \
} while (0)

// Robustness issues that are not strictly required by the subject.
#define WARN_IF_NOT(cond, msg) do { \
	if (!(cond)) { \
		++g_current_warnings; \
		test_log("    WARN %s:%d: %s -- %s\n", __FILE__, __LINE__, #cond, std::string(msg).c_str()); \
	} \
} while (0)
