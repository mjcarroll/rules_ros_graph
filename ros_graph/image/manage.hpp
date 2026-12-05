// What the supervisor does to a running graph: load components, activate lifecycle nodes.
#pragma once

#include <chrono>
#include <istream>
#include <memory>
#include <set>
#include <sstream>
#include <string>
#include <vector>

#include "composition_interfaces/srv/list_nodes.hpp"
#include "composition_interfaces/srv/load_node.hpp"
#include "lifecycle_msgs/msg/state.hpp"
#include "lifecycle_msgs/msg/transition.hpp"
#include "lifecycle_msgs/srv/change_state.hpp"
#include "lifecycle_msgs/srv/get_state.hpp"
#include "rclcpp/rclcpp.hpp"

namespace ros_graph
{

struct Component
{
  std::string container;
  std::string fqn;
  composition_interfaces::srv::LoadNode::Request request;
  bool loaded = false;
};

struct Lifecycle
{
  std::string fqn;
  bool activate;  // false: something else does, and we only watch
  bool done = false;
};

struct Plan
{
  std::vector<Component> components;
  std::vector<Lifecycle> lifecycle;
  std::vector<std::string> containers;
};

inline std::vector<std::string> split(const std::string & line)
{
  std::vector<std::string> words;
  std::istringstream stream(line);
  for (std::string word; std::getline(stream, word, '\t'); ) {
    words.push_back(word);
  }
  return words;
}

// Tab-separated lines written by layout.py. "remap" and "param" belong to the last "load".
inline Plan parse_plan(std::istream & in)
{
  Plan plan;
  for (std::string line; std::getline(in, line); ) {
    const auto w = split(line);
    if (w.empty()) {
      continue;
    }
    if (w[0] == "container") {
      plan.containers.push_back(w.at(1));
    } else if (w[0] == "load") {
      Component component;
      component.container = w.at(1);
      component.request.package_name = w.at(2);
      component.request.plugin_name = w.at(3);
      component.request.node_namespace = w.at(4);
      component.request.node_name = w.at(5);
      component.fqn = (w[4] == "/" ? "" : w[4]) + "/" + w[5];
      plan.components.push_back(component);
    } else if (w[0] == "remap") {
      plan.components.back().request.remap_rules.push_back(w.at(1));
    } else if (w[0] == "param") {
      // param <type> <name> <value>...
      const auto & type = w.at(1);
      const std::vector<std::string> values(w.begin() + 3, w.end());
      const auto convert = [&](auto parse) {
          std::vector<decltype(parse(std::string()))> result;
          for (const auto & value : values) {
            result.push_back(parse(value));
          }
          return result;
        };
      const auto boolean = [](const std::string & v) {return v == "true";};
      const auto integer = [](const std::string & v) {return static_cast<int64_t>(std::stoll(v));};
      const auto real = [](const std::string & v) {return std::stod(v);};
      const auto text = [](const std::string & v) {return v;};
      rclcpp::ParameterValue value;
      if (type == "bool") {
        value = rclcpp::ParameterValue(boolean(values.at(0)));
      } else if (type == "int") {
        value = rclcpp::ParameterValue(integer(values.at(0)));
      } else if (type == "double") {
        value = rclcpp::ParameterValue(real(values.at(0)));
      } else if (type == "string") {
        value = rclcpp::ParameterValue(values.empty() ? std::string() : values[0]);
      } else if (type == "bool_array") {
        value = rclcpp::ParameterValue(convert(boolean));
      } else if (type == "int_array") {
        value = rclcpp::ParameterValue(convert(integer));
      } else if (type == "double_array") {
        value = rclcpp::ParameterValue(convert(real));
      } else {
        value = rclcpp::ParameterValue(convert(text));
      }
      plan.components.back().request.parameters.push_back(rclcpp::Parameter(w.at(2), value).to_parameter_msg());
    } else if (w[0] == "activate" || w[0] == "watch") {
      plan.lifecycle.push_back({w.at(1), w[0] == "activate"});
    }
  }
  return plan;
}

// nullptr if the service is not there or does not answer in time. The node must be spinning.
template<class Service>
typename Service::Response::SharedPtr call(
  rclcpp::Node & node, const std::string & name, typename Service::Request::SharedPtr request)
{
  using std::chrono::seconds;
  auto client = node.create_client<Service>(name);
  if (!client->wait_for_service(seconds(1))) {
    return nullptr;
  }
  auto future = client->async_send_request(request);
  if (future.wait_for(seconds(5)) != std::future_status::ready) {
    client->remove_pending_request(future);
    return nullptr;
  }
  return future.get();
}

// One attempt at everything still to do; returns what is wrong with the lifecycle states.
inline std::vector<std::string> manage(rclcpp::Node & node, Plan & plan)
{
  using composition_interfaces::srv::ListNodes;
  using composition_interfaces::srv::LoadNode;
  for (auto & component : plan.components) {
    if (component.loaded) {
      continue;
    }
    // Ask first: a load whose answer was lost must not be repeated.
    const auto listed = call<ListNodes>(
      node, component.container + "/_container/list_nodes", std::make_shared<ListNodes::Request>());
    if (!listed) {
      continue;
    }
    for (const auto & name : listed->full_node_names) {
      component.loaded = component.loaded || name == component.fqn;
    }
    if (component.loaded) {
      continue;
    }
    const auto answer = call<LoadNode>(
      node, component.container + "/_container/load_node",
      std::make_shared<LoadNode::Request>(component.request));
    if (answer) {
      component.loaded = answer->success;
      if (!answer->success) {
        RCLCPP_ERROR(node.get_logger(), "cannot load %s: %s", component.fqn.c_str(), answer->error_message.c_str());
      }
    }
  }

  using lifecycle_msgs::msg::State;
  using lifecycle_msgs::msg::Transition;
  using lifecycle_msgs::srv::ChangeState;
  using lifecycle_msgs::srv::GetState;
  std::vector<std::string> inactive;
  for (auto & entry : plan.lifecycle) {
    auto state = call<GetState>(node, entry.fqn + "/get_state", std::make_shared<GetState::Request>());
    // Activate once. Whoever deactivates a node later is not overruled.
    while (state && entry.activate && !entry.done &&
      (state->current_state.id == State::PRIMARY_STATE_UNCONFIGURED ||
      state->current_state.id == State::PRIMARY_STATE_INACTIVE))
    {
      auto request = std::make_shared<ChangeState::Request>();
      request->transition.id = state->current_state.id == State::PRIMARY_STATE_UNCONFIGURED ?
        Transition::TRANSITION_CONFIGURE : Transition::TRANSITION_ACTIVATE;
      const auto changed = call<ChangeState>(node, entry.fqn + "/change_state", request);
      if (!changed || !changed->success) {
        break;
      }
      state = call<GetState>(node, entry.fqn + "/get_state", std::make_shared<GetState::Request>());
    }
    if (state && state->current_state.id == State::PRIMARY_STATE_ACTIVE) {
      entry.done = true;
    } else {
      inactive.push_back(entry.fqn + (state ? " is " + state->current_state.label : " is unreachable"));
    }
  }
  return inactive;
}

}  // namespace ros_graph
