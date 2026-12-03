#include <chrono>
#include <memory>

#include "client_base.hpp"

class Client : public ClientBase
{
public:
  Client()
  {
    timer_ = create_wall_timer(std::chrono::seconds(1), [this]() {
          if (cli_reset_->service_is_ready()) {
            cli_reset_->async_send_request(
              std::make_shared<std_srvs::srv::Trigger::Request>(),
              [this](rclcpp::Client<std_srvs::srv::Trigger>::SharedFuture) {
                RCLCPP_INFO(get_logger(), "reset done");
              });
          }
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
