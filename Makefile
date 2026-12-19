MAKEFLAGS	= --no-print-directory --silent -j

NAME := server

CXX := c++

CXXFLAGS := -Wall -Wextra -Werror -std=c++17
DEBUG := -g3 -fsanitize=address

# Add hostname definition
HOSTNAME := $(shell hostname)
CPPFLAGS_EXTRA := -D HOSTNAME=\"$(HOSTNAME)\"

RM := rm -rf

BUILD_DIR := .objs/

SRC_DIR := srcs/
INC_DIR := inc/

SRCS := $(shell find $(SRC_DIR) -name '*.cpp')

OBJS := $(SRCS:$(SRC_DIR)%.cpp=$(BUILD_DIR)%.o)
DEPS := $(OBJS:.o=.d)

INC := $(shell find $(INC_DIR) -type d)

INC_FLAGS := $(addprefix -I , $(INC))

CPPFLAGS := $(INC_FLAGS) -MMD -MP $(CPPFLAGS_EXTRA)

all: $(NAME)

$(NAME): $(OBJS)
	@$(CXX) $(OBJS) $(DEBUG) -o $@ && printf "Linking: $(NAME)\n"

$(BUILD_DIR)%.o: $(SRC_DIR)%.cpp
	@mkdir -p $(dir $@)
	@$(CXX) $(CPPFLAGS) $(CXXFLAGS) $(DEBUG) -c $< -o $@ && printf "Compiling: $(notdir $<)\n"

clean:
	@$(RM) $(BUILD_DIR)

fclean: clean
	@$(RM) $(NAME)

re:: fclean
re:: $(NAME)

# Live view of a running game through the graphic protocol: make monitor [HOST=...] [PORT=...]
HOST ?= 127.0.0.1
PORT ?= 4242

monitor:
	@python3 tools/zappy_monitor.py -h "$(HOST)" -p "$(PORT)"

# ---------------------------------------------------------------- tests
TEST_NAME		:= unit_tests
TEST_DIR		:= tests/unit/
TEST_BUILD_DIR	:= .objs_tests/
TEST_SRCS		:= $(shell find $(TEST_DIR) -name '*.cpp')
TEST_OBJS		:= $(TEST_SRCS:$(TEST_DIR)%.cpp=$(TEST_BUILD_DIR)%.o)
LIB_OBJS		:= $(filter-out $(BUILD_DIR)main.o,$(OBJS))
TEST_ENV		:= ASAN_OPTIONS=detect_leaks=0

$(TEST_NAME): $(LIB_OBJS) $(TEST_OBJS)
	@$(CXX) $(LIB_OBJS) $(TEST_OBJS) $(DEBUG) -o $@ && printf "Linking: $(TEST_NAME)\n"

$(TEST_BUILD_DIR)%.o: $(TEST_DIR)%.cpp
	@mkdir -p $(dir $@)
	@$(CXX) $(CPPFLAGS) -Wall -Wextra -std=c++17 $(DEBUG) -c $< -o $@ && printf "Compiling: $(notdir $<)\n"

# T=<text>: only run the tests whose name contains <text>, e.g. `make test T=expulse`
T ?=

unit: $(TEST_NAME)
	-@$(TEST_ENV) ./$(TEST_NAME) $(T)

integration: $(NAME)
	-@python3 tests/integration/test_server.py $(T)

# List the test names of both suites (filtered by T)
list: $(NAME) $(TEST_NAME)
	@printf "unit tests (make unit T=<name>):\n"
	@./$(TEST_NAME) --list $(T) | sed 's/^/  /'
	@printf "\nintegration tests (make integration T=<name>):\n"
	@python3 tests/integration/test_server.py --list $(T) | sed 's/^/  /'

# Both suites, then an HTML report of the failures in test-results/report.html
# (exits 0 even with failing tests; run tests/html_report.py with --strict to get exit 1)
test: $(NAME) $(TEST_NAME)
	@mkdir -p test-results
	@$(RM) test-results/unit.json test-results/integration.json   # never report an old run
	-@$(TEST_ENV) ./$(TEST_NAME) --json test-results/unit.json $(T)
	-@python3 tests/integration/test_server.py --json test-results/integration.json $(T)
	@python3 tests/html_report.py --unit test-results/unit.json --integration test-results/integration.json --out test-results/report.html

tclean:
	@$(RM) $(TEST_BUILD_DIR) $(TEST_NAME) test-results

.PHONY: all clean fclean re monitor unit integration list test tclean

-include $(DEPS)
-include $(TEST_OBJS:.o=.d)
