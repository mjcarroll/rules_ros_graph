import sys

from ros_graph.graph import check, load_resolved

graph = load_resolved(sys.argv[1])
errors = check(graph)
for error in errors:
    print("ERROR", error)
print(f"{len(graph['nodes'])} nodes, {len(errors)} errors, {graph['digest']}")
sys.exit(1 if errors else 0)
