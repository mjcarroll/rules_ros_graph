"""Declare ROS 2 runtime graphs from NoDL and check them at build and run time."""

load("@launch//:defs.bzl", "launch_binary")
load("@rules_cc//cc:defs.bzl", "cc_library")
load("@rules_python//python:defs.bzl", "py_binary", "py_test")

_COMMON_NODE = "@nodl_src//:nodl_common_interfaces/nodl/node.nodl.yaml"

RosNodeInfo = provider(
    doc = "An executable together with the NoDL document describing it.",
    fields = ["binary", "nodl"],
)

def nodl_cc_library(name, nodl, deps = [], parameters = False, **kwargs):
    """C++ base-node class generated from a NoDL file.

    Set parameters = True when the document declares its own parameters: Bazel
    needs the output list before the document can be read.
    """
    outs = [name + ".hpp", name + ".cpp"]
    hdrs = [name + ".hpp"]
    if parameters:
        outs += [name + "_parameters.yaml", name + "_parameters.hpp"]
        hdrs.append(name + "_parameters.hpp")
        deps = deps + ["@generate_parameter_library//:generate_parameter_library"]
    native.genrule(
        name = name + "_gen",
        srcs = [nodl, _COMMON_NODE],
        outs = outs,
        cmd = ("D=$$(mktemp -d)/share/ament_index/resource_index; mkdir -p $$D/nodl $$D/packages; touch $$D/packages/nodl_common_interfaces; " +
               "cp $(execpath %s) $$D/nodl/nodl_common_interfaces__node; " % _COMMON_NODE +
               "AMENT_PREFIX_PATH=$${D%/share/ament_index/resource_index} " +
               "$(execpath @nodl_src//:generate_cpp) --nodl-file $(execpath %s) --output-dir $(RULEDIR) --target-name %s" % (nodl, name)),
        tools = ["@nodl_src//:generate_cpp"],
    )
    cc_library(
        name = name,
        srcs = [name + ".cpp"],
        hdrs = hdrs,
        includes = ["."],
        deps = deps + ["@rclcpp//:rclcpp_library", "@rclcpp//:node_wrapper", "@rclcpp//:type_adapter"],
        **kwargs
    )

def _ros_node_impl(ctx):
    return [
        RosNodeInfo(binary = ctx.attr.binary, nodl = ctx.file.nodl),
        DefaultInfo(files = depset([ctx.file.nodl])),
    ]

ros_node = rule(
    implementation = _ros_node_impl,
    attrs = {
        "binary": attr.label(mandatory = True, executable = True, cfg = "target"),
        "nodl": attr.label(mandatory = True, allow_single_file = True),
    },
    provides = [RosNodeInfo],
)

RosGraphInfo = provider(
    doc = "A graph before resolution, so another graph can include it under a namespace.",
    fields = ["nodes", "external", "remaps", "params", "inputs", "binaries", "runfiles"],
)

def _add(into, key, value):
    if key in into:
        fail("node %s is declared more than once" % key)
    into[key] = value

def _graph_file_impl(ctx):
    nodes = {}
    external = {}
    remaps = {}
    params = {}
    inputs = []
    binaries = []
    runfiles = ctx.runfiles()
    for namespace, target in ctx.attr.includes.items():
        if not namespace.startswith("/") or namespace.endswith("/"):
            fail("include namespace %r must look like /name" % namespace)
        sub = target[RosGraphInfo]
        for fqn, entry in sub.nodes.items():
            _add(nodes, namespace + fqn, entry)
        for fqn, entry in sub.external.items():
            _add(external, namespace + fqn, entry)

        # Keys start with the node name, so they move with it. Relative targets
        # follow the node's new namespace; absolute ones stay global, as in ROS.
        remaps.update({namespace + k: v for k, v in sub.remaps.items()})
        params.update({namespace + k: v for k, v in sub.params.items()})
        inputs += sub.inputs
        binaries += sub.binaries
        runfiles = runfiles.merge(sub.runfiles)
    for fqn, target in ctx.attr.nodes.items():
        info = target[RosNodeInfo]

        # A real node may take the place of an included graph's external node.
        # Declaring both in this graph is still rejected by the resolver.
        if fqn not in ctx.attr.external:
            external.pop(fqn, None)
        exe = info.binary[DefaultInfo].files_to_run.executable
        _add(nodes, fqn, {"nodl": info.nodl.path, "executable": ctx.workspace_name + "/" + exe.short_path})
        inputs.append(info.nodl)
        binaries.append(exe)
        runfiles = runfiles.merge(info.binary[DefaultInfo].default_runfiles)
    for fqn, nodl in ctx.attr.external.items():
        f = nodl[DefaultInfo].files.to_list()[0]
        _add(external, fqn, {"nodl": f.path})
        inputs.append(f)

    # This graph's own settings win over those of an included graph.
    remaps.update(ctx.attr.remaps)
    params.update(ctx.attr.params)

    spec = ctx.actions.declare_file(ctx.label.name + ".spec.json")
    ctx.actions.write(spec, json.encode({"common_node": ctx.file._common_node.path, "nodes": nodes, "external": external, "remaps": remaps, "params": params}))
    out = ctx.actions.declare_file(ctx.label.name + ".json")
    ctx.actions.run(
        executable = ctx.executable._resolve,
        arguments = [spec.path, out.path],
        inputs = [spec, ctx.file._common_node] + inputs,
        outputs = [out],
        mnemonic = "RosGraphResolve",
    )
    return [
        DefaultInfo(
            files = depset([out]),
            runfiles = runfiles.merge(ctx.runfiles(files = [out] + binaries)),
        ),
        RosGraphInfo(
            nodes = nodes,
            external = external,
            remaps = remaps,
            params = params,
            inputs = inputs,
            binaries = binaries,
            runfiles = runfiles,
        ),
    ]

_graph_file = rule(
    implementation = _graph_file_impl,
    attrs = {
        "external": attr.string_keyed_label_dict(allow_files = True),
        "includes": attr.string_keyed_label_dict(providers = [RosGraphInfo]),
        "nodes": attr.string_keyed_label_dict(providers = [RosNodeInfo]),
        "remaps": attr.string_dict(),
        "params": attr.string_dict(),
        "_common_node": attr.label(default = _COMMON_NODE, allow_single_file = True),
        "_resolve": attr.label(default = "//ros_graph:resolve", executable = True, cfg = "exec"),
    },
)

def _launch_file_impl(ctx):
    out = ctx.actions.declare_file(ctx.label.name)
    graph = ctx.file.graph
    ctx.actions.run(
        executable = ctx.executable._render,
        arguments = [graph.path, out.path],
        inputs = [graph],
        outputs = [out],
        mnemonic = "RosGraphRender",
    )
    return [DefaultInfo(files = depset([out]))]

_launch_file = rule(
    implementation = _launch_file_impl,
    attrs = {
        "graph": attr.label(allow_single_file = True),
        "_render": attr.label(default = "//ros_graph:render", executable = True, cfg = "exec"),
    },
)

def _diagram_impl(ctx):
    out = ctx.actions.declare_file(ctx.label.name[:-len(".diagram")] + ".mmd")
    ctx.actions.run(
        executable = ctx.executable._render,
        arguments = [ctx.file.graph.path, out.path, "mermaid"],
        inputs = [ctx.file.graph],
        outputs = [out],
        mnemonic = "RosGraphDiagram",
    )
    return [DefaultInfo(files = depset([out]))]

_diagram = rule(
    implementation = _diagram_impl,
    attrs = {
        "graph": attr.label(allow_single_file = True),
        "_render": attr.label(default = "//ros_graph:render", executable = True, cfg = "exec"),
    },
)

def ros_graph(name, nodes = {}, remaps = {}, params = {}, external = {}, includes = {}, tags = [], visibility = None):
    """Declares a graph.

    includes maps a namespace ("/robot1") to another ros_graph, whose nodes,
    remaps and params are placed under it. An entry in nodes with the full name
    of an included external node replaces it. visibility applies to :<name>,
    which is what another graph includes.

    Creates :<name> (resolved graph JSON), :<name>.check_test (static),
    :<name>.diagram (Mermaid), :<name>.launch, :<name>.verify (run against a live system) and
    :<name>.conformance_test (launch, observe, diff).
    """
    _graph_file(name = name, nodes = nodes, remaps = remaps, params = params, external = external, includes = includes, visibility = visibility)
    _diagram(name = name + ".diagram", graph = ":" + name, tags = tags)
    args = ["$(rlocationpath :%s)" % name]

    py_test(
        name = name + ".check_test",
        srcs = ["//ros_graph:check.py"],
        main = "//ros_graph:check.py",
        args = args,
        data = [":" + name],
        deps = ["//ros_graph:graph"],
        size = "small",
        tags = tags,
    )

    runtime = {
        "data": [":" + name, "@nodl_src//:observe"],
        "deps": ["//ros_graph:runtime"],
    }
    _launch_file(name = name + "_generated.launch.py", graph = ":" + name, tags = tags)
    launch_binary(name = name + ".launch", src = name + "_generated.launch.py", data = [":" + name], tags = tags)
    py_binary(name = name + ".verify", srcs = ["//ros_graph:verify.py"], main = "//ros_graph:verify.py", args = args, tags = tags, **runtime)
    py_test(
        name = name + ".conformance_test",
        srcs = ["//ros_graph:verify.py"],
        main = "//ros_graph:verify.py",
        args = args + [
            "--launch",
            "$(rlocationpath :%s.launch)" % name,
            "$(rlocationpath :%s_generated.launch.py)" % name,
        ],
        size = "medium",
        tags = tags,
        data = runtime["data"] + [":" + name + ".launch", ":" + name + "_generated.launch.py"],
        deps = runtime["deps"],
    )
