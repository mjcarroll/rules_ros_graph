"""Pure graph resolution and static checks. No ROS required."""

import hashlib
import json
from pathlib import Path

import yaml
from nodl_schema import load_nodl
from nodl_schema.models import NodlDocument
from ros2nodl.infrastructure import strip_infrastructure

from ros_graph.params import effective_values

# section on one side -> section on the other, interface namespace
PAIRS = (
    ("publishers", "subscriptions", "msg", "topic"),
    ("service_servers", "service_clients", "srv", "service"),
    ("action_servers", "action_clients", "action", "action"),
)


def resolve_name(name, node_fqn):
    if name.startswith("/"):
        return name
    if name.startswith("~"):
        return node_fqn + "/" + name[1:].lstrip("/")
    return node_fqn.rsplit("/", 1)[0] + "/" + name


def full_type(type_name, namespace):
    parts = type_name.split("/")
    return "/".join([parts[0], namespace, parts[1]]) if len(parts) == 2 else type_name


def resolve_node(fqn, doc, remaps):
    """Return a node's document as plain data, with absolute, remapped names."""
    data = json.loads(doc.json(exclude_none=True, by_alias=True))  # aliases keep "bounds<>" etc.
    data.pop("include", None)
    # Remaps are keyed "<node fqn>:<name>"; both sides are resolved relative to the node.
    mine = {}
    for key, target in remaps.items():
        node, _, source = key.partition(":")
        if node == fqn:
            mine[resolve_name(source, fqn)] = resolve_name(target, fqn)
    used = set()
    for a, b, namespace, _ in PAIRS:
        for section in (a, b):
            for endpoint in data.get(section) or []:
                name = resolve_name(endpoint["name"], fqn)
                if name in mine:
                    used.add(name)
                    name = mine[name]
                endpoint["name"] = name
                endpoint["type"] = full_type(endpoint["type"], namespace)
    for source in sorted(set(mine) - used):
        raise ValueError(f"{fqn}: remap of {source} matches no endpoint")
    return data


EXECUTORS = ("single-threaded", "multi-threaded", "events-cbg")


def check_containers(nodes, containers):
    """Every component is loaded by exactly one container, and only components are."""
    loaded = []
    for container, options in containers.items():
        if not container.startswith("/") or container in nodes:
            raise ValueError(f"container name {container!r} must be absolute and unique")
        if options["executor"] not in EXECUTORS:
            raise ValueError(f"{container}: executor must be one of {', '.join(EXECUTORS)}")
        threads = options["threads"]
        if threads is not None:
            if type(threads) is not int or threads < 1:
                raise ValueError(f"{container}: threads must be a positive integer")
            if options["executor"] == "single-threaded":
                raise ValueError(f"{container}: threads has no effect on a single-threaded executor")
        for member in options["components"]:
            if "component" not in nodes.get(member, {}):
                raise ValueError(f"{container}: {member} is not a component of this graph")
            loaded.append(member)
    for fqn, node in sorted(nodes.items()):
        if "component" in node and loaded.count(fqn) != 1:
            raise ValueError(f"{fqn}: component must be in exactly one container, found {loaded.count(fqn)}")
    return containers


def check_typesupport(fqn, interface, libraries):
    """A component's message libraries are loaded at runtime, so linking succeeds without them."""
    packages = set()
    for a, b, _, _ in PAIRS:
        for section in (a, b):
            packages.update(e["type"].split("/")[0] for e in interface.get(section) or [])
    missing = sorted(p for p in packages if not any(name.startswith(f"lib{p}__rosidl_typesupport") for name in libraries))
    if missing:
        labels = ", ".join(f'"@{p}//:cc_shared"' for p in missing)
        raise ValueError(f"{fqn}: add {labels} to the dynamic_deps of its ros_component")


def is_lifecycle(interface):
    return any(
        e["type"] == "lifecycle_msgs/srv/ChangeState" and e["name"].endswith("/change_state")
        for e in interface.get("service_servers") or []
    )


def resolve_graph(spec):
    nodes = {}
    for external, key in ((False, "nodes"), (True, "external")):
        for fqn, entry in spec[key].items():
            if not fqn.startswith("/") or fqn in nodes:
                raise ValueError(f"node name {fqn!r} must be absolute and unique")
            doc = strip_infrastructure(load_nodl(Path(entry["nodl"])))
            node = {"external": external, "interface": resolve_node(fqn, doc, spec["remaps"])}
            if not external:
                kind = "component" if "component" in entry else "executable"
                node[kind] = entry[kind]
                if kind == "component":
                    check_typesupport(fqn, node["interface"], entry["libraries"])
                if is_lifecycle(node["interface"]):
                    node["lifecycle"] = "external" if fqn in spec.get("externally_managed", []) else "launch"
                node["remaps"] = {
                    k.partition(":")[2]: v for k, v in spec["remaps"].items() if k.partition(":")[0] == fqn
                }
            overrides = {}
            for key, text in spec.get("params", {}).items():
                target, _, name = key.partition(":")
                if target == fqn:
                    overrides[name] = yaml.safe_load(text)
            if external and overrides:
                raise ValueError(f"{fqn}: cannot set parameters of an external node")
            if not external:
                definitions = node["interface"].get("parameters") or {}
                node["parameters"] = effective_values(fqn, definitions, overrides)
                node["overrides"] = overrides
            nodes[fqn] = node
    for fqn in spec.get("externally_managed", []):
        if "lifecycle" not in nodes.get(fqn, {}):
            raise ValueError(f"externally_managed: {fqn} is not a lifecycle node of this graph")
    for kind in ("remaps", "params"):
        unknown = sorted({k.partition(":")[0] for k in spec.get(kind, {})} - set(nodes))
        if unknown:
            raise ValueError(f"{kind} name unknown nodes: {unknown}")
    graph = {"nodes": nodes, "containers": check_containers(nodes, spec.get("containers", {}))}
    graph["digest"] = "sha256:" + hashlib.sha256(json.dumps(graph, sort_keys=True).encode()).hexdigest()
    return graph


def qos_problems(offered, requested):
    """Why a subscription would not match a publisher (offered vs. requested QoS)."""
    problems = []
    for field, weak, strong in (
        ("reliability", "BEST_EFFORT", "RELIABLE"),
        ("durability", "VOLATILE", "TRANSIENT_LOCAL"),
        ("liveliness", "AUTOMATIC", "MANUAL_BY_TOPIC"),
    ):
        if offered.get(field) == weak and requested.get(field) == strong:
            problems.append(f"{field}: publisher offers {weak}, subscription requires {strong}")
    for field in ("deadline_ns", "liveliness_lease_duration_ns"):
        # 0 or unset means infinite
        want, have = requested.get(field), offered.get(field)
        if want and (not have or have > want):
            problems.append(f"{field}: publisher offers {have or 'infinite'}, subscription requires <= {want}")
    return problems


def check(graph):
    """Return a list of human-readable errors for a resolved graph."""
    errors = []
    for a, b, _, kind in PAIRS:
        sides = {}
        for fqn, node in graph["nodes"].items():
            for section in (a, b):
                for endpoint in node["interface"].get(section) or []:
                    entry = sides.setdefault(endpoint["name"], {a: [], b: []})
                    entry[section].append((fqn, endpoint))
        for name, entry in sorted(sides.items()):
            types = {e["type"] for side in entry.values() for _, e in side}
            if len(types) > 1:
                detail = ", ".join(f"{f}={e['type']}" for side in entry.values() for f, e in side)
                errors.append(f"{kind} {name}: type mismatch ({detail})")
                continue
            # A topic needs both ends. A server may go unused, but a client needs a server.
            if not entry[a] and entry[b]:
                errors.append(f"{kind} {name}: {entry[b][0][0]} has no {a[:-1].replace('_', ' ')}")
            # Every lifecycle node announces transitions; nobody has to listen.
            if kind == "topic" and not entry[b] and types != {"lifecycle_msgs/msg/TransitionEvent"}:
                errors.append(f"{kind} {name}: {entry[a][0][0]} publishes but nothing subscribes")
            if kind != "topic" and len(entry[a]) > 1:
                errors.append(f"{kind} {name}: more than one server")
            if kind == "topic":
                for pub_node, pub in entry[a]:
                    for sub_node, sub in entry[b]:
                        for problem in qos_problems(pub.get("qos") or {}, sub.get("qos") or {}):
                            errors.append(f"topic {name}: {pub_node} -> {sub_node}: {problem}")
    return errors


def load_document(interface):
    return NodlDocument.parse_obj(interface)


def load_resolved(rlocation):
    from python.runfiles import runfiles

    return json.loads(Path(runfiles.Create().Rlocation(rlocation)).read_text())
