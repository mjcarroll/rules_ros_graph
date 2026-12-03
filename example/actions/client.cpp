#include <chrono>
#include <memory>

#include "client_base.hpp"

using Fibonacci = example_interfaces::action::Fibonacci;

class Client : public ClientBase
{
public:
  Client()
  {
    timer_ = create_wall_timer(std::chrono::seconds(1), [this]() {
          if (!action_cli_fibonacci_->action_server_is_ready()) {
            return;
          }
          Fibonacci::Goal goal;
          goal.order = 10;
          rclcpp_action::Client<Fibonacci>::SendGoalOptions options;
          options.result_callback = [this](const auto & wrapped) {
            RCLCPP_INFO(get_logger(), "fibonacci: %zu numbers", wrapped.result->sequence.size());
          };
          action_cli_fibonacci_->async_send_goal(goal, options);
        });
  }

private:
  rclcpp::TimerBase::SharedPtr timer_;
};

int main(int argc, char ** argv)
{
  rclcpp::init(argc, argv);
  rclcpp::spin(std::make_shared<Client>());
  rclcpp::shutdown();
}
