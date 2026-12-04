#include <cstdio>
#include <cstdlib>
#include <sstream>

#include "compare.hpp"

using ros_graph::compare;

static void expect(const std::string & live, int instances, const std::string & kind)
{
  std::istringstream declared("pub /a /t std_msgs/msg/String RELIABLE -\n");
  std::istringstream observed(live);
  const auto result = compare(ros_graph::parse(declared), ros_graph::parse(observed), {{"/a", instances}});
  const std::string got = result.empty() ? "" : result.front().kind;
  if (got != kind || result.size() > 1) {
    std::fprintf(stderr, "'%s': expected '%s', got '%s' (%zu)\n", live.c_str(), kind.c_str(), got.c_str(), result.size());
    std::exit(1);
  }
}

int main()
{
  const std::string good = "pub /a /t std_msgs/msg/String RELIABLE VOLATILE\n";
  expect(good, 1, "");
  expect(good + "pub /a /rosout rcl_interfaces/msg/Log - -\n", 1, "");
  expect(good, 0, "missing_node");
  expect(good, 2, "duplicate_node");
  expect("node /a\n", 1, "missing_endpoint");
  expect("pub /a /t std_msgs/msg/Int32 RELIABLE -\n", 1, "type_mismatch");
  expect("pub /a /t std_msgs/msg/String BEST_EFFORT -\n", 1, "qos_mismatch");
  expect(good + "sub /a /other std_msgs/msg/String - -\n", 1, "undeclared_endpoint");
}
