#include <memory>

#include "listener_base.hpp"

class Listener : public ListenerBase
{
  void on_chatter(std_msgs::msg::String::ConstSharedPtr msg) override
  {
    RCLCPP_INFO(get_logger(), "heard %s", msg->data.c_str());
  }
};

int main(int argc, char ** argv)
{
  rclcpp::init(argc, argv);
  rclcpp::spin(std::make_shared<Listener>());
  rclcpp::shutdown();
}
