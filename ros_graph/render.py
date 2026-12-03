"""Render a resolved graph as a launch file."""

import json
import sys

TEMPLATE = '''# GENERATED from graph {digest}. Do not edit.
from launch import LaunchDescription
from launch.actions import ExecuteProcess
from python.runfiles import runfiles


def generate_launch_description():
    r = runfiles.Create()
    return LaunchDescription([
{actions}    ])
'''


def render(graph):
    actions = ""
    for fqn, node in sorted(graph["nodes"].items()):
        if node["external"]:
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
    return TEMPLATE.format(digest=graph["digest"], actions=actions)


if __name__ == "__main__":
    graph_path, out_path = sys.argv[1:]
    with open(graph_path) as f:
        graph = json.load(f)
    with open(out_path, "w") as f:
        f.write(render(graph))
