#include <memory>

#include "managed_listener.hpp"
#include "rclcpp/rclcpp.hpp"

int main(int argc, char ** argv)
{
  rclcpp::init(argc, argv);
  auto node = std::make_shared<ManagedListener>();
  rclcpp::spin(node->get_node_base_interface());
  rclcpp::shutdown();
}
