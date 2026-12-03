#include <chrono>
#include <memory>

#include "talker_base.hpp"

class Talker : public TalkerBase
{
public:
  Talker()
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

int main(int argc, char ** argv)
{
  rclcpp::init(argc, argv);
  rclcpp::spin(std::make_shared<Talker>());
  rclcpp::shutdown();
}
