"""Write the image layer of a graph: an install-style prefix under /app and its commands."""

import io
import json
import sys
import tarfile
from pathlib import Path

PREFIX = "app"


def _arguments(node):
    """Remaps and parameters of a standalone process."""
    argv = [a for source, target in sorted(node["remaps"].items()) for a in ("-r", f"{source}:={target}")]
    for key, value in sorted(node["overrides"].items()):
        argv += ["-p", f"{key}:={json.dumps(value)}"]
    return argv


def _line(words):
    words = [str(w) for w in words]
    if any("\t" in w or "\n" in w for w in words):
        raise ValueError(f"values cannot contain tabs or newlines: {words}")
    return "\t".join(words) + "\n"


def _process(fqn, executable, options=(), arguments=()):
    namespace, _, name = fqn.rpartition("/")
    names = ["-r", f"__node:={name}", "-r", f"__ns:={namespace or '/'}"]
    return _line([fqn, f"/{PREFIX}/bin/{executable}", *options, "--ros-args", *names, *arguments])


def commands(graph):
    """One line per process, the node name then its argv, tab-separated, mirroring the launch file."""
    text = ""
    for fqn, node in sorted(graph["nodes"].items()):
        if not node["external"] and "component" not in node:
            text += _process(fqn, node["executable"], arguments=_arguments(node))
    for fqn, container in sorted(graph["containers"].items()):
        options = ["--executor-type", container["executor"]] + (["--isolated"] if container["isolated"] else [])
        threads = ["-p", f"thread_num:={container['threads']}"] if container["threads"] else []
        text += _process(fqn, "component_container", options, threads)
    return text


def _parameter(name, definition, value):
    text = lambda v: str(v).lower() if isinstance(v, bool) else v
    values = value if isinstance(value, list) else [value]
    return _line(["param", definition["type"], name, *map(text, values)])


def plan(graph):
    """What the supervisor does once processes run (see manage.hpp)."""
    text = ""
    for fqn, container in sorted(graph["containers"].items()):
        text += _line(["container", fqn])
        for member in container["components"]:
            node = graph["nodes"][member]
            namespace, _, name = member.rpartition("/")
            component = node["component"]
            text += _line(["load", fqn, component["package"], component["plugin"], namespace or "/", name])
            for source, target in sorted(node["remaps"].items()):
                text += _line(["remap", f"{source}:={target}"])
            for key, value in sorted(node["overrides"].items()):
                text += _parameter(key, node["interface"]["parameters"][key], value)
    for fqn, node in sorted(graph["nodes"].items()):
        if node.get("lifecycle"):
            text += _line(["activate" if node["lifecycle"] == "launch" else "watch", fqn])
    return text


def expected(graph):
    """What the supervisor should observe, one endpoint per line (see compare.hpp)."""
    lines = [f"digest {graph['digest']}"]
    for fqn, node in sorted(graph["nodes"].items()):
        if node["external"]:
            continue
        lines.append(f"node {fqn}")
        for section, short in (("publishers", "pub"), ("subscriptions", "sub"), ("service_servers", "srv")):
            for endpoint in node["interface"].get(section) or []:
                qos = endpoint.get("qos") or {}
                values = [qos.get(k) for k in ("reliability", "durability")]
                values = [v if v in ("RELIABLE", "BEST_EFFORT", "VOLATILE", "TRANSIENT_LOCAL") else "-" for v in values]
                lines.append(" ".join([short, fqn, endpoint["name"], endpoint["type"]] + values))
    return "".join(line + "\n" for line in lines)


def is_library(name):
    return name.endswith(".so") or ".so." in name


def layout(graph, files, supervisor, container):
    """Map image paths to source files."""
    contents = {f"{PREFIX}/supervisor": supervisor}
    executables = {node["executable"] for node in graph["nodes"].values() if "executable" in node}
    if graph["containers"]:
        contents[f"{PREFIX}/bin/component_container"] = container
    for kind, destination, source in files:
        if is_library(destination):
            # Flat, so that both the loader and dlopen by name find them.
            contents.setdefault(f"{PREFIX}/lib/{Path(destination).name}", source)
        elif kind == "symlink" and destination.startswith("share/"):
            contents[f"{PREFIX}/{destination}"] = source
        elif kind == "file" and destination in executables:
            contents[f"{PREFIX}/bin/{destination}"] = source
    missing = sorted(e for e in executables if f"{PREFIX}/bin/{e}" not in contents)
    if missing:
        raise ValueError(f"executables not found in the graph's runfiles: {missing}")
    return contents


def add(tar, name, data, mode):
    info = tarfile.TarInfo(name)  # zero mtime and owner keep the layer reproducible
    info.size = len(data)
    info.mode = mode
    tar.addfile(info, io.BytesIO(data))


def main(graph_path, manifest_path, supervisor, container, out_path):
    graph = json.loads(Path(graph_path).read_text())
    files = [line.split("\t") for line in Path(manifest_path).read_text().splitlines()]
    try:
        contents = layout(graph, files, supervisor, container)
        text = commands(graph)
        expectation = expected(graph)
        actions = plan(graph)
    except ValueError as error:
        sys.exit(f"ERROR: {error}")
    with tarfile.open(out_path, "w") as tar:
        for name, source in sorted(contents.items()):
            executable = name.startswith((f"{PREFIX}/bin/", f"{PREFIX}/lib/")) or name == f"{PREFIX}/supervisor"
            add(tar, name, Path(source).read_bytes(), 0o755 if executable else 0o644)
        add(tar, f"{PREFIX}/commands", text.encode(), 0o644)
        add(tar, f"{PREFIX}/expected", expectation.encode(), 0o644)
        add(tar, f"{PREFIX}/plan", actions.encode(), 0o644)
        add(tar, f"{PREFIX}/graph.json", Path(graph_path).read_bytes(), 0o644)


if __name__ == "__main__":
    main(*sys.argv[1:])
