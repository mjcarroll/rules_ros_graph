"""Declare ROS 2 runtime graphs from NoDL and check them at build and run time."""

load("@launch_ros//:defs.bzl", "launch_ros_binary")
load("@rclcpp_components//:defs.bzl", "rclcpp_components_register_nodes")
load("@rosdistro//ament:defs.bzl", "ament_index")
load("@rules_cc//cc:defs.bzl", "cc_library", "cc_shared_library")
load("@rules_python//python:defs.bzl", "py_binary", "py_test")

_COMMON_NODE = "@nodl_src//:nodl_common_interfaces/nodl/node.nodl.yaml"
_COMMON_LIFECYCLE = "@nodl_src//:nodl_common_interfaces/nodl/lifecycle_node.nodl.yaml"

RosNodeInfo = provider(
    doc = "An executable together with the NoDL document describing it.",
    fields = ["binary", "nodl"],
)

def nodl_cc_library(name, nodl, deps = [], parameters = False, lifecycle = False, **kwargs):
    """C++ base-node class generated from a NoDL file.

    Set lifecycle = True when the document includes lifecycle_node.
    Set parameters = True when the document declares its own parameters: Bazel
    needs the output list before the document can be read.
    """
    if lifecycle:
        deps = deps + ["@nodl_src//:nodl_runtime_cpp"]
    outs = [name + ".hpp", name + ".cpp"]
    hdrs = [name + ".hpp"]
    if parameters:
        outs += [name + "_parameters.yaml", name + "_parameters.hpp"]
        hdrs.append(name + "_parameters.hpp")
        deps = deps + ["@generate_parameter_library//:generate_parameter_library"]
    native.genrule(
        name = name + "_gen",
        srcs = [nodl, _COMMON_NODE, _COMMON_LIFECYCLE],
        outs = outs,
        cmd = ("D=$$(mktemp -d)/share/ament_index/resource_index; mkdir -p $$D/nodl $$D/packages; touch $$D/packages/nodl_common_interfaces; " +
               "cp $(execpath %s) $$D/nodl/nodl_common_interfaces__node; " % _COMMON_NODE +
               # Installing rewrites this include; do the same for the temporary index.
               "sed 's|local://node.nodl.yaml|nodl://nodl_common_interfaces/node|' $(execpath %s) > $$D/nodl/nodl_common_interfaces__lifecycle_node; " % _COMMON_LIFECYCLE +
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
    fields = ["nodes", "external", "externally_managed", "containers", "remaps", "params", "inputs", "binaries", "runfiles"],
)

def _add(into, key, value):
    if key in into:
        fail("node %s is declared more than once" % key)
    into[key] = value

RosComponentInfo = provider(
    doc = "A loadable component together with the NoDL document describing it.",
    fields = ["plugin", "package", "index", "nodl"],
)

def _ros_component_impl(ctx):
    return [
        RosComponentInfo(plugin = ctx.attr.plugin, package = ctx.attr.package_name, index = ctx.attr.index, nodl = ctx.file.nodl),
        DefaultInfo(files = depset([ctx.file.nodl]), runfiles = ctx.attr.index[DefaultInfo].default_runfiles),
    ]

_ros_component = rule(
    implementation = _ros_component_impl,
    attrs = {
        "index": attr.label(mandatory = True),
        "nodl": attr.label(mandatory = True, allow_single_file = True),
        "package_name": attr.string(mandatory = True),
        "plugin": attr.string(mandatory = True),
    },
    provides = [RosComponentInfo],
)

def ros_component(name, library, plugin, nodl, dynamic_deps = [], visibility = None):
    """Declares a loadable component.

    library is a cc_library that registers plugin with RCLCPP_COMPONENTS_REGISTER_NODE.
    dynamic_deps must name the shared libraries of what it links, such as
    message packages, beyond rclcpp. name is also the package the container
    loads it from, so it must be unique within a graph.
    """
    cc_shared_library(
        name = name + "_so",
        deps = [library],
        dynamic_deps = ["@rclcpp//:rclcpp", "@rclcpp_components//:rclcpp_components"] + dynamic_deps,
    )
    rclcpp_components_register_nodes(name = name + "_records", component = ":" + name + "_so", plugins = [plugin])
    ament_index(name = name + "_index", export_name = name, components = [":" + name + "_records"], libraries = [":" + name + "_so"])
    _ros_component(name = name, index = ":" + name + "_index", nodl = nodl, package_name = name, plugin = plugin, visibility = visibility)

# Starlark has no enums: a struct makes a misspelled executor fail at load time.
executors = struct(
    SINGLE_THREADED = "single-threaded",
    MULTI_THREADED = "multi-threaded",
    EVENTS_CBG = "events-cbg",
)

def ros_container(components, executor = executors.SINGLE_THREADED, isolated = False, threads = None):
    """Options for one entry of ros_graph(containers = ...).

    executor is one of the executors constants. isolated gives each component its own executor. threads sets thread_num.
    """
    return {"components": components, "executor": executor, "isolated": isolated, "threads": threads}

def _graph_file_impl(ctx):
    nodes = {}
    external = {}
    containers = {}
    externally_managed = []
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
        for fqn, options in sub.containers.items():
            moved = dict(options)
            moved["components"] = [namespace + m for m in options["components"]]
            _add(containers, namespace + fqn, moved)

        # Keys start with the node name, so they move with it. Relative targets
        # follow the node's new namespace; absolute ones stay global, as in ROS.
        externally_managed += [namespace + fqn for fqn in sub.externally_managed]
        remaps.update({namespace + k: v for k, v in sub.remaps.items()})
        params.update({namespace + k: v for k, v in sub.params.items()})
        inputs += sub.inputs
        binaries += sub.binaries
        runfiles = runfiles.merge(sub.runfiles)
    for fqn, target in ctx.attr.nodes.items():

        if RosComponentInfo in target:
            info = target[RosComponentInfo]
        else:
            info = target[RosNodeInfo]

        # A real node may take the place of an included graph's external node.
        # Declaring both in this graph is still rejected by the resolver.
        if fqn not in ctx.attr.external:
            external.pop(fqn, None)
        inputs.append(info.nodl)
        if RosComponentInfo in target:
            # What the container can dlopen, so the resolver can spot a missing dynamic_deps entry.
            libraries = sorted([
                s.target_file.basename
                for s in info.index[DefaultInfo].default_runfiles.symlinks.to_list()
                if s.path.startswith("lib/")
            ])
            _add(nodes, fqn, {"nodl": info.nodl.path, "component": {"package": info.package, "plugin": info.plugin}, "libraries": libraries})
            runfiles = runfiles.merge(info.index[DefaultInfo].default_runfiles)
        else:
            exe = info.binary[DefaultInfo].files_to_run.executable
            _add(nodes, fqn, {"nodl": info.nodl.path, "executable": ctx.workspace_name + "/" + exe.short_path})
            binaries.append(exe)
            runfiles = runfiles.merge(info.binary[DefaultInfo].default_runfiles)
    for fqn, nodl in ctx.attr.external.items():
        f = nodl[DefaultInfo].files.to_list()[0]
        _add(external, fqn, {"nodl": f.path})
        inputs.append(f)

    for fqn, options in ctx.attr.containers.items():
        _add(containers, fqn, json.decode(options))

    externally_managed += ctx.attr.externally_managed

    # This graph's own settings win over those of an included graph.
    remaps.update(ctx.attr.remaps)
    params.update(ctx.attr.params)

    spec = ctx.actions.declare_file(ctx.label.name + ".spec.json")
    ctx.actions.write(spec, json.encode({"common_node": ctx.file._common_node.path, "common_lifecycle": ctx.file._common_lifecycle.path, "externally_managed": externally_managed, "nodes": nodes, "external": external, "containers": containers, "remaps": remaps, "params": params}))
    out = ctx.actions.declare_file(ctx.label.name + ".json")
    ctx.actions.run(
        executable = ctx.executable._resolve,
        arguments = [spec.path, out.path],
        inputs = [spec, ctx.file._common_node, ctx.file._common_lifecycle] + inputs,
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
            externally_managed = externally_managed,
            containers = containers,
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
        "containers": attr.string_dict(),
        "externally_managed": attr.string_list(),
        "external": attr.string_keyed_label_dict(allow_files = True),
        "includes": attr.string_keyed_label_dict(providers = [RosGraphInfo]),
        "nodes": attr.string_keyed_label_dict(providers = [[RosNodeInfo], [RosComponentInfo]]),
        "remaps": attr.string_dict(),
        "params": attr.string_dict(),
        "_common_lifecycle": attr.label(default = _COMMON_LIFECYCLE, allow_single_file = True),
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

def ros_graph(name, nodes = {}, remaps = {}, params = {}, external = {}, includes = {}, containers = {}, externally_managed = [], tags = [], visibility = None):
    """Declares a graph.

    includes maps a namespace ("/robot1") to another ros_graph, whose nodes,
    remaps and params are placed under it. An entry in nodes with the full name
    of an included external node replaces it. containers maps a component
    container name to the full names of the components it loads, or to
    ros_container() to also choose how it runs them. The launch file configures
    and activates lifecycle nodes, except those in externally_managed, which
    verify only waits for. visibility applies to :<name>,
    which is what another graph includes.

    Creates :<name> (resolved graph JSON), :<name>.check_test (static),
    :<name>.diagram (Mermaid), :<name>.launch, :<name>.verify (run against a live system) and
    :<name>.conformance_test (launch, observe, diff).
    """
    # A plain list of components means a container with the default options.
    containers = {
        fqn: json.encode(ros_container(value) if type(value) == "list" else value)
        for fqn, value in containers.items()
    }
    _graph_file(name = name, nodes = nodes, remaps = remaps, params = params, external = external, includes = includes, containers = containers, externally_managed = externally_managed, visibility = visibility)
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
    launch_ros_binary(
        name = name + ".launch",
        src = name + "_generated.launch.py",
        data = [":" + name, "//ros_graph:activate"],
        deps = ["@rclcpp_components//:component_container"],
        tags = tags,
    )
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
