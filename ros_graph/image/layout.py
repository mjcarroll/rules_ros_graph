"""Write the image layer of a graph: an install-style prefix under /app and its commands."""

import io
import json
import sys
import tarfile
from pathlib import Path

PREFIX = "app"


def commands(graph):
    """One line per process, the node name then its argv, tab-separated, mirroring the generated launch file."""
    if graph["containers"]:
        raise ValueError("component containers are not supported in images yet")
    lines = []
    for fqn, node in sorted(graph["nodes"].items()):
        if node["external"]:
            continue
        if node.get("lifecycle") == "launch":
            raise ValueError(f"{fqn}: activating lifecycle nodes is not supported in images yet")
        namespace, _, name = fqn.rpartition("/")
        remaps = [f"__node:={name}", f"__ns:={namespace or '/'}"]
        remaps += [f"{source}:={target}" for source, target in sorted(node["remaps"].items())]
        argv = [f"/{PREFIX}/bin/{node['executable']}", "--ros-args"]
        argv += [a for remap in remaps for a in ("-r", remap)]
        for key, value in sorted(node["overrides"].items()):
            argv += ["-p", f"{key}:={json.dumps(value)}"]
        if any("\t" in a or "\n" in a for a in argv):
            raise ValueError(f"{fqn}: arguments cannot contain tabs or newlines")
        lines.append("\t".join([fqn] + argv))
    return "".join(line + "\n" for line in lines)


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


def layout(graph, files, supervisor):
    """Map image paths to source files."""
    contents = {f"{PREFIX}/supervisor": supervisor}
    executables = {node["executable"] for node in graph["nodes"].values() if not node["external"]}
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


def main(graph_path, manifest_path, supervisor, out_path):
    graph = json.loads(Path(graph_path).read_text())
    files = [line.split("\t") for line in Path(manifest_path).read_text().splitlines()]
    try:
        contents = layout(graph, files, supervisor)
        text = commands(graph)
        expectation = expected(graph)
    except ValueError as error:
        sys.exit(f"ERROR: {error}")
    with tarfile.open(out_path, "w") as tar:
        for name, source in sorted(contents.items()):
            executable = name.startswith((f"{PREFIX}/bin/", f"{PREFIX}/lib/")) or name == f"{PREFIX}/supervisor"
            add(tar, name, Path(source).read_bytes(), 0o755 if executable else 0o644)
        add(tar, f"{PREFIX}/commands", text.encode(), 0o644)
        add(tar, f"{PREFIX}/expected", expectation.encode(), 0o644)
        add(tar, f"{PREFIX}/graph.json", Path(graph_path).read_bytes(), 0o644)


if __name__ == "__main__":
    main(*sys.argv[1:])
