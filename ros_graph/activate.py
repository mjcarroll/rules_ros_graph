"""Configure and activate lifecycle nodes, started by a generated launch file.

launch_ros has autostart, but its composable variant ignores the node's namespace,
so one helper handles both processes and components.
"""

import sys

import rclpy
from lifecycle_msgs.msg import State, Transition
from lifecycle_msgs.srv import ChangeState, GetState

# current state -> transition that moves it towards active
_NEXT = {
    State.PRIMARY_STATE_UNCONFIGURED: Transition.TRANSITION_CONFIGURE,
    State.PRIMARY_STATE_INACTIVE: Transition.TRANSITION_ACTIVATE,
}


def call(node, service_type, name, request, timeout=30.0):
    client = node.create_client(service_type, name)
    try:
        if not client.wait_for_service(timeout_sec=timeout):
            raise RuntimeError(f"{name} is not available")
        future = client.call_async(request)
        rclpy.spin_until_future_complete(node, future, timeout_sec=timeout)
        if not future.done():
            raise RuntimeError(f"{name} did not answer")
        return future.result()
    finally:
        node.destroy_client(client)


def activate(node, fqn):
    while True:
        state = call(node, GetState, fqn + "/get_state", GetState.Request()).current_state
        if state.id == State.PRIMARY_STATE_ACTIVE:
            return
        if state.id not in _NEXT:
            raise RuntimeError(f"{fqn} is {state.label}, cannot activate it")
        request = ChangeState.Request()
        request.transition.id = _NEXT[state.id]
        if not call(node, ChangeState, fqn + "/change_state", request).success:
            raise RuntimeError(f"{fqn}: transition from {state.label} failed")


def main(names):
    rclpy.init()
    failed = 0
    try:
        node = rclpy.create_node("_ros_graph_activate", start_parameter_services=False)
        for fqn in names:
            try:
                activate(node, fqn)
                node.get_logger().info(f"{fqn} is active")
            except RuntimeError as error:
                node.get_logger().error(str(error))
                failed += 1
        node.destroy_node()
    finally:
        rclpy.shutdown()
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
