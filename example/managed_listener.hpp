#pragma once

#include "managed_listener_base.hpp"

class ManagedListener : public ManagedListenerBase
{
public:
  using ManagedListenerBase::ManagedListenerBase;

private:
  void on_chatter(std_msgs::msg::String::ConstSharedPtr msg) override
  {
    RCLCPP_INFO(get_logger(), "heard %s", msg->data.c_str());
  }
};
