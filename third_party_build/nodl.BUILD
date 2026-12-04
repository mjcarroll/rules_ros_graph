load("@rosdistro//cc:defs.bzl", "collect_transitive_dynamic_deps", "ros_local_defines")
load("@pip_graph//:requirements.bzl", graph_requirement = "requirement")
load("@pip_ros//:requirements.bzl", "requirement")
load("@rules_cc//cc:defs.bzl", "cc_binary", "cc_library")
load("@rules_python//python:defs.bzl", "py_binary", "py_library")

package(default_visibility = ["//visibility:public"])

exports_files([
    "nodl_common_interfaces/nodl/node.nodl.yaml",
    "nodl_common_interfaces/nodl/lifecycle_node.nodl.yaml",
])

cc_library(
    name = "nodl_runtime_cpp",
    hdrs = glob(["nodl_runtime_cpp/include/**/*.hpp"]),
    includes = ["nodl_runtime_cpp/include"],
    deps = [
        "@lifecycle_msgs//:cc",
        "@rclcpp//:rclcpp_library",
        "@rclcpp_lifecycle//:rclcpp_lifecycle_library",
    ],
)

py_library(
    name = "nodl_schema",
    srcs = glob(["nodl_schema/nodl_schema/**/*.py"]),
    data = glob(["nodl_schema/nodl_schema/schemas/*.yaml"]),
    imports = ["nodl_schema"],
    deps = [
        graph_requirement("jsonschema"),
        graph_requirement("ruamel-yaml"),
        requirement("pydantic"),
        requirement("pyyaml"),
        "@ament_index_python",
    ],
)

py_library(
    name = "nodl_generator_common",
    srcs = glob(["nodl_generator_common/nodl_generator_common/**/*.py"]),
    imports = ["nodl_generator_common"],
    deps = [":nodl_schema"],
)

py_binary(
    name = "generate_cpp",
    srcs = glob(["nodl_generator_cpp/nodl_generator_cpp/**/*.py"]),
    data = glob([
        "nodl_generator_cpp/nodl_generator_cpp/schemas/*",
        "nodl_generator_cpp/nodl_generator_cpp/templates/*",
    ]),
    imports = ["nodl_generator_cpp"],
    main = "nodl_generator_cpp/nodl_generator_cpp/__main__.py",
    deps = [
        ":nodl_generator_common",
        ":nodl_schema",
        requirement("jinja2"),
        requirement("pyyaml"),
        requirement("typeguard"),
        "@generate_parameter_library_py",
    ],
)

# Only the modules needed to turn a rosgraph_msgs/Node into a NoDL document.
py_library(
    name = "ros2nodl_describe",
    srcs = [
        "ros2nodl/ros2nodl/__init__.py",
        "ros2nodl/ros2nodl/infrastructure.py",
    ] + glob(["ros2nodl/ros2nodl/describe/*.py"]),
    imports = ["ros2nodl"],
    deps = [":nodl_schema"],
)

DEPENDENCIES = {
    "@builtin_interfaces//:cc_shared": "@builtin_interfaces//:cc",
    "@rcl_action//:rcl_action": "@rcl_action//:rcl_action_library",
    "@rcl_interfaces//:cc_shared": "@rcl_interfaces//:cc",
    "@rclcpp//:rclcpp": "@rclcpp//:rclcpp_library",
    "@rmw//:rmw": "@rmw//:rmw_library",
    "@rosgraph_msgs//:cc_shared": "@rosgraph_msgs//:cc",
}

collect_transitive_dynamic_deps(
    name = "transitive_dynamic_deps",
    dynamic_deps = DEPENDENCIES.keys(),
)

cc_binary(
    name = "observe",
    srcs = glob([
        "nodl_observe/src/*.cpp",
        "nodl_observe/include/**/*.hpp",
    ]),
    dynamic_deps = [":transitive_dynamic_deps"],
    includes = [
        "nodl_observe/include",
        "nodl_observe/include/nodl_observe",
    ],
    local_defines = ros_local_defines() + ["ROS2_LYRICAL"],
    deps = DEPENDENCIES.values() + [
        "@rclcpp//:node_wrapper",
        "@rclcpp//:type_adapter",
        "@rosdistro//cc:cli11",
    ],
)
