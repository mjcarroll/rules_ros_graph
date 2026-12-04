import json
import os
import sys
import tempfile
from pathlib import Path

from ros_graph.graph import resolve_graph

spec_path, out_path = sys.argv[1:]
with open(spec_path) as f:
    spec = json.load(f)

# nodl://nodl_common_interfaces/node is looked up through the ament index.
prefix = Path(tempfile.mkdtemp())
index = prefix / "share/ament_index/resource_index"
(index / "nodl").mkdir(parents=True)
(index / "packages").mkdir()
(index / "packages/nodl_common_interfaces").touch()
(index / "nodl/nodl_common_interfaces__node").write_text(Path(spec["common_node"]).read_text())
lifecycle = Path(spec["common_lifecycle"]).read_text()
(index / "nodl/nodl_common_interfaces__lifecycle_node").write_text(
    lifecycle.replace("local://node.nodl.yaml", "nodl://nodl_common_interfaces/node"))
os.environ["AMENT_PREFIX_PATH"] = str(prefix)

try:
    graph = resolve_graph(spec)
except ValueError as error:
    sys.exit(f"ERROR: {error}")
with open(out_path, "w") as f:
    json.dump(graph, f, indent=2, sort_keys=True)
    f.write("\n")
