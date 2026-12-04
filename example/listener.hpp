#pragma once

#include <memory>

#include "listener_base.hpp"

class Listener : public ListenerBase
{
public:
  using ListenerBase::ListenerBase;

private:
  void on_chatter(std_msgs::msg::String::ConstSharedPtr msg) override
  {
    RCLCPP_INFO(get_logger(), "heard %s", msg->data.c_str());
  }
};
