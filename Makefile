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

unit: $(TEST_NAME)
	-@$(TEST_ENV) ./$(TEST_NAME)

integration: $(NAME)
	-@python3 tests/integration/test_server.py

test: unit integration

# Same as the GitHub Actions workflow: JSON reports + Markdown summary in test-results/
ci: $(NAME) $(TEST_NAME)
	@mkdir -p test-results
	-@$(TEST_ENV) ./$(TEST_NAME) --json test-results/unit.json
	-@python3 tests/integration/test_server.py --json test-results/integration.json
	-@python3 tests/ci_summary.py --unit test-results/unit.json --integration test-results/integration.json --out test-results/summary.md > /dev/null
	@printf "\nSummary written to test-results/summary.md\n"

# Compare with tests/baseline.json: exit 1 if there are new bugs (needs `make ci` first)
regression:
	@python3 tests/regression_check.py --unit test-results/unit.json --integration test-results/integration.json --out test-results/regressions.md

# Accept the current failures as the new baseline (after fixing bugs, or to declare a new known bug)
baseline: ci
	@python3 tests/regression_check.py --unit test-results/unit.json --integration test-results/integration.json --update-baseline

# Install the pre-push hook that cancels pushes introducing new bugs
hooks:
	@git config core.hooksPath .githooks && chmod +x .githooks/pre-push && printf "pre-push hook installed (.githooks/pre-push)\n"

tclean:
	@$(RM) $(TEST_BUILD_DIR) $(TEST_NAME) test-results

.PHONY: all clean fclean re unit integration test ci regression baseline hooks tclean

-include $(DEPS)
-include $(TEST_OBJS:.o=.d)
