#pragma once

#include <chrono>
#include <memory>

#include "talker_base.hpp"

class Talker : public TalkerBase
{
public:
  explicit Talker(const rclcpp::NodeOptions & options = rclcpp::NodeOptions{})
  : TalkerBase(options)
  {
    timer_ = create_wall_timer(std::chrono::milliseconds(params()->period_ms), [this]() {
          std_msgs::msg::String msg;
          msg.data = "hello";
          pub_chatter_->publish(msg);
        });
  }

private:
  rclcpp::TimerBase::SharedPtr timer_;
};
