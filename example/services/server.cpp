#include <memory>

#include "server_base.hpp"

class Server : public ServerBase
{
  void on_reset(
    std_srvs::srv::Trigger::Request::SharedPtr,
    std_srvs::srv::Trigger::Response::SharedPtr response) override
  {
    response->success = true;
    RCLCPP_INFO(get_logger(), "reset requested");
  }
};

int main(int argc, char ** argv)
{
  rclcpp::init(argc, argv);
  rclcpp::spin(std::make_shared<Server>());
  rclcpp::shutdown();
}
