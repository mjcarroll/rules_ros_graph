"""Observe each node of a resolved graph on the live system and diff it."""

import os
import re
import signal
import subprocess
import sys
import time
import uuid

from nodl_schema import diff_report
from python.runfiles import runfiles
from ros2nodl.describe import DescribeOptions, _source, node_to_nodl
from ros2nodl.infrastructure import strip_infrastructure

from ros_graph.graph import load_document, load_resolved


def undeclared_nodes(graph, settle=3.0):
    """Nodes on the system that the graph does not declare. Hidden ("_") nodes are skipped."""
    import rclpy

    rclpy.init()
    try:
        node = rclpy.create_node("_ros_graph_verify", start_parameter_services=False)
        time.sleep(settle)  # let discovery fill in
        seen = [ns.rstrip("/") + "/" + name for name, ns in node.get_node_names_and_namespaces() if not name.startswith("_")]
        node.destroy_node()
    finally:
        rclpy.shutdown()
    # A name appearing twice means a second process took a declared name.
    declared = set(graph["nodes"]) | set(graph["containers"])
    # launch_ros starts its own node to send the load requests to containers.
    extra = {fqn for fqn in seen if fqn not in declared and not (graph["containers"] and re.fullmatch(r"/launch_ros_\d+", fqn))}
    duplicated = {fqn for fqn in seen if seen.count(fqn) > 1}
    absent = set(graph["containers"]) - set(seen)
    return sorted(extra), sorted(duplicated), sorted(absent)


def inactive_nodes(graph, timeout):
    """Wait for each lifecycle node to be active; return {fqn: last seen state} for those that are not."""
    waiting = {fqn: "unreachable" for fqn, node in graph["nodes"].items() if node.get("lifecycle")}
    if not waiting:
        return {}
    import rclpy
    from lifecycle_msgs.srv import GetState

    rclpy.init()
    try:
        node = rclpy.create_node("_ros_graph_state", start_parameter_services=False)
        clients = {fqn: node.create_client(GetState, fqn + "/get_state") for fqn in waiting}
        deadline = time.monotonic() + timeout
        while waiting and time.monotonic() < deadline:
            for fqn in list(waiting):
                if not clients[fqn].wait_for_service(timeout_sec=0.2):
                    continue
                future = clients[fqn].call_async(GetState.Request())
                rclpy.spin_until_future_complete(node, future, timeout_sec=1.0)
                if future.done():
                    waiting[fqn] = future.result().current_state.label
                    if waiting[fqn] == "active":
                        del waiting[fqn]
            time.sleep(0.2)
        node.destroy_node()
    finally:
        rclpy.shutdown()
    return waiting


def start(launch_binary, launch_file):
    r = runfiles.Create()
    command = [r.Rlocation(launch_binary), r.Rlocation(launch_file)]
    return subprocess.Popen(command, env={**os.environ, **r.EnvVars()}, start_new_session=True)


def stop(process):
    process.send_signal(signal.SIGINT)  # launch forwards it to its children
    try:
        process.wait(timeout=10)
    except subprocess.TimeoutExpired:
        os.killpg(process.pid, signal.SIGKILL)
        process.wait()


def verify(graph, timeout=15.0):
    observe = runfiles.Create().Rlocation("+new_git_repository+nodl_src/observe")
    _source.observe_binary = lambda: observe
    failures = 0
    # A lifecycle node only has its whole interface once active, so wait first.
    inactive = inactive_nodes(graph, timeout)
    for fqn, state in sorted(inactive.items()):
        print(f"FAIL {fqn}: lifecycle state is {state}, expected active")
    failures += len(inactive)
    for fqn, node in sorted(graph["nodes"].items()):
        if node["external"] or fqn in inactive:
            continue
        try:
            message = _source.acquire_live(fqn, timeout_sec=timeout, topic=f"/ros_graph/observed_{uuid.uuid4().hex}")
        except _source.SourceError as error:
            print(f"FAIL {fqn}: {error}")
            failures += 1
            continue
        result = node_to_nodl(message, DescribeOptions(include_parameters=True, keep_hidden=False))
        expected = strip_infrastructure(load_document(node["interface"]))
        differences = diff_report(expected, result.doc, node_fqn=fqn).differences
        # "unverifiable" means the middleware did not report the value; show it without failing.
        bad = [d for d in differences if d.kind != "unverifiable"]
        # nodl's diff compares declarations; also compare the live values with what the graph starts with.
        observed = result.doc.parameters or {}
        wrong = [
            f"[value_mismatch] parameters {name!r}: expected {value!r}, got {observed[name].default_value!r}"
            for name, value in sorted(node["parameters"].items())
            if name in observed and observed[name].default_value != value
        ]
        bad += wrong
        differences += wrong
        failures += bool(bad)
        print(f"{'FAIL' if bad else 'OK  '} {fqn}")
        for d in differences:
            print(f"     {d}")
    extra, duplicated, absent = undeclared_nodes(graph)
    for fqn in absent:
        print(f"FAIL {fqn}: container is not running")
    for fqn in extra:
        print(f"FAIL {fqn}: running but not declared")
    for fqn in duplicated:
        print(f"FAIL {fqn}: more than one node has this name")
    return failures + len(extra) + len(duplicated) + len(absent)


if __name__ == "__main__":
    graph = load_resolved(sys.argv[1])
    running = None
    if "--launch" in sys.argv:
        i = sys.argv.index("--launch")
        running = start(*sys.argv[i + 1 : i + 3])
    try:
        failed = verify(graph)
    finally:
        if running:
            stop(running)
    print(graph["digest"])
    sys.exit(1 if failed else 0)
