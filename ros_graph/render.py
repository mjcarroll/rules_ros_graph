"""Render a resolved graph as a launch file or a Mermaid diagram."""

import json
import sys

TEMPLATE = '''# GENERATED from graph {digest}. Do not edit.
from launch import LaunchDescription
from launch.actions import ExecuteProcess
from launch_ros.actions import ComposableNodeContainer
from launch_ros.descriptions import ComposableNode
from python.runfiles import runfiles


def generate_launch_description():
    r = runfiles.Create()
    return LaunchDescription([
{actions}    ])
'''


def render(graph):
    actions = ""
    for fqn, node in sorted(graph["nodes"].items()):
        if node["external"] or "component" in node:
            continue
        namespace, _, name = fqn.rpartition("/")
        remaps = [f"__node:={name}", f"__ns:={namespace or '/'}"]
        remaps += [f"{source}:={target}" for source, target in sorted(node["remaps"].items())]
        arguments = ["--ros-args"] + [a for remap in remaps for a in ("-r", remap)]
        for key, value in sorted(node["overrides"].items()):
            arguments += ["-p", f"{key}:={json.dumps(value)}"]
        actions += (
            "        ExecuteProcess(\n"
            f"            cmd=[r.Rlocation({node['executable']!r})] + {arguments!r},\n"
            "            additional_env=r.EnvVars(),\n"
            "            output='screen',\n"
            "        ),\n"
        )
    for fqn, options in sorted(graph["containers"].items()):
        namespace, _, name = fqn.rpartition("/")
        components = ""
        for member in options["components"]:
            node = graph["nodes"][member]
            member_namespace, _, member_name = member.rpartition("/")
            parameters = [node["overrides"]] if node["overrides"] else []
            components += (
                "                ComposableNode(\n"
                f"                    package={node['component']['package']!r},\n"
                f"                    plugin={node['component']['plugin']!r},\n"
                f"                    name={member_name!r},\n"
                f"                    namespace={member_namespace or '/'!r},\n"
                f"                    remappings={sorted(node['remaps'].items())!r},\n"
                f"                    parameters={parameters!r},\n"
                "                ),\n"
            )
        arguments = ["--executor-type", options["executor"]] + (["--isolated"] if options["isolated"] else [])
        threads = [{"thread_num": options["threads"]}] if options["threads"] else []
        actions += (
            "        ComposableNodeContainer(\n"
            f"            name={name!r},\n"
            f"            namespace={namespace or '/'!r},\n"
            "            package='rclcpp_components',\n"
            "            executable='component_container',\n"
            f"            arguments={arguments!r},\n"
            f"            parameters={threads!r},\n"
            f"            composable_node_descriptions=[\n{components}            ],\n"
            "            output='screen',\n"
            "        ),\n"
        )
    managed = sorted(fqn for fqn, node in graph["nodes"].items() if node.get("lifecycle") == "launch")
    if managed:
        actions += (
            "        ExecuteProcess(\n"
            f"            cmd=[r.Rlocation('_main/ros_graph/activate')] + {managed!r},\n"
            "            additional_env=r.EnvVars(),\n"
            "            output='screen',\n"
            "        ),\n"
        )
    return TEMPLATE.format(digest=graph["digest"], actions=actions)


# section a node declares -> (interface kind, whether data flows out of the node)
_ENDS = {
    "publishers": ("topic", True),
    "subscriptions": ("topic", False),
    "service_clients": ("service", True),
    "service_servers": ("service", False),
    "action_clients": ("action", True),
    "action_servers": ("action", False),
}


def mermaid(graph):
    """Nodes are boxes (dashed if external); topics, services and actions sit between them."""
    lines = ["flowchart LR", "    classDef external stroke-dasharray: 5 5"]
    ids = {}
    edges = []
    for index, (fqn, node) in enumerate(sorted(graph["nodes"].items())):
        lines.append(f'    n{index}["{fqn}"]' + (":::external" if node["external"] else ""))
        for section, (kind, outward) in _ENDS.items():
            for endpoint in node["interface"].get(section) or []:
                key = (kind, endpoint["name"])
                if key not in ids:
                    ids[key] = f"i{len(ids)}"
                    label = endpoint["name"] if kind == "topic" else f'{kind} {endpoint["name"]}'
                    lines.append(f'    {ids[key]}(["{label}"])')
                ends = (f"n{index}", ids[key]) if outward else (ids[key], f"n{index}")
                edges.append("    {} --> {}".format(*ends))
    return "\n".join(lines + edges) + "\n"


if __name__ == "__main__":
    graph_path, out_path, *kind = sys.argv[1:]
    with open(graph_path) as f:
        graph = json.load(f)
    with open(out_path, "w") as f:
        f.write(mermaid(graph) if kind == ["mermaid"] else render(graph))
