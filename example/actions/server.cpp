#include <memory>

#include "server_base.hpp"

using Fibonacci = example_interfaces::action::Fibonacci;
using GoalHandle = rclcpp_action::ServerGoalHandle<Fibonacci>;

class Server : public ServerBase
{
  rclcpp_action::GoalResponse on_fibonacci_goal(
    const rclcpp_action::GoalUUID &, std::shared_ptr<const Fibonacci::Goal> goal) override
  {
    return goal->order > 1 && goal->order < 40 ?
           rclcpp_action::GoalResponse::ACCEPT_AND_EXECUTE : rclcpp_action::GoalResponse::REJECT;
  }

  rclcpp_action::CancelResponse on_fibonacci_cancel(std::shared_ptr<GoalHandle>) override
  {
    return rclcpp_action::CancelResponse::ACCEPT;
  }

  // Short enough to run in the callback.
  void on_fibonacci_accepted(std::shared_ptr<GoalHandle> goal_handle) override
  {
    auto result = std::make_shared<Fibonacci::Result>();
    result->sequence = {0, 1};
    for (int i = 2; i <= goal_handle->get_goal()->order; ++i) {
      result->sequence.push_back(result->sequence[i - 1] + result->sequence[i - 2]);
    }
    goal_handle->succeed(result);
  }
};

int main(int argc, char ** argv)
{
  rclcpp::init(argc, argv);
  rclcpp::spin(std::make_shared<Server>());
  rclcpp::shutdown();
}
