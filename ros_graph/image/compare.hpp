// Compare the declared graph with what discovery reports. No ROS types, so it tests alone.
#pragma once

#include <map>
#include <set>
#include <sstream>
#include <string>
#include <tuple>
#include <vector>

namespace ros_graph
{

struct Endpoint
{
  std::string type;
  // Empty when not declared (expected) or not observable (observed).
  std::string reliability;
  std::string durability;
};

// (section "pub", "sub" or "srv"; resolved name) -> endpoint
using Interface = std::map<std::pair<std::string, std::string>, Endpoint>;
// node fqn -> interface
using Graph = std::map<std::string, Interface>;

// Lines of "node <fqn>" or "<pub|sub|srv> <fqn> <name> <type> <reliability|-> <durability|->".
inline Graph parse(std::istream & in)
{
  Graph graph;
  for (std::string line; std::getline(in, line); ) {
    std::istringstream words(line);
    std::string section, fqn, name;
    Endpoint endpoint;
    if (!(words >> section >> fqn)) {
      continue;
    }
    auto & interface = graph[fqn];
    if (section == "node") {
      continue;
    }
    words >> name >> endpoint.type >> endpoint.reliability >> endpoint.durability;
    for (auto * field : {&endpoint.reliability, &endpoint.durability}) {
      if (*field == "-") {
        field->clear();
      }
    }
    interface[{section, name}] = endpoint;
  }
  return graph;
}

// Endpoints the middleware creates on every node.
inline bool is_infrastructure(const std::string & name, const std::string & type)
{
  return type == "rcl_interfaces/msg/Log" || type == "rcl_interfaces/msg/ParameterEvent" ||
         (type.rfind("rcl_interfaces/srv/", 0) == 0 && name.find("parameter") != std::string::npos) ||
         type == "type_description_interfaces/srv/GetTypeDescription";
}

struct Difference
{
  std::string kind;
  std::string detail;
};

// instances counts how many live nodes carry each declared name.
inline std::vector<Difference> compare(
  const Graph & expected, const Graph & observed, const std::map<std::string, int> & instances)
{
  std::vector<Difference> result;
  for (const auto & [fqn, interface] : expected) {
    const auto count = instances.count(fqn) ? instances.at(fqn) : 0;
    if (count == 0) {
      result.push_back({"missing_node", fqn});
      continue;
    }
    if (count > 1) {
      result.push_back({"duplicate_node", fqn});
    }
    const auto found = observed.find(fqn);
    const Interface live = found == observed.end() ? Interface{} : found->second;
    for (const auto & [key, want] : interface) {
      const auto what = fqn + " " + key.first + " " + key.second;
      const auto have = live.find(key);
      if (have == live.end()) {
        result.push_back({"missing_endpoint", what});
        continue;
      }
      if (have->second.type != want.type) {
        result.push_back({"type_mismatch", what + ": " + have->second.type});
      }
      for (auto [field, declared, actual] : {
          std::tuple{"reliability", want.reliability, have->second.reliability},
          std::tuple{"durability", want.durability, have->second.durability}})
      {
        if (!declared.empty() && !actual.empty() && declared != actual) {
          result.push_back({"qos_mismatch", what + ": " + field + " is " + actual});
        }
      }
    }
    for (const auto & [key, have] : live) {
      if (!interface.count(key) && !is_infrastructure(key.second, have.type)) {
        result.push_back({"undeclared_endpoint", fqn + " " + key.first + " " + key.second});
      }
    }
  }
  return result;
}

}  // namespace ros_graph
