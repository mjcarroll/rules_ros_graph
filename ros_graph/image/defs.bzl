"""Package a ros_graph as one OCI image."""

load("@rules_oci//oci:defs.bzl", "oci_image", "oci_load")

_RMW = "@rosdistro//:rmw"

def _image_config_impl(_settings, attr):
    # The default build bundles every RMW and their build tools: hundreds of MB.
    # Debug symbols are most of what is left.
    return {_RMW: attr.rmw, "//command_line_option:linkopt": ["-Wl,--strip-all"]}

_image_config = transition(
    implementation = _image_config_impl,
    inputs = [],
    outputs = [_RMW, "//command_line_option:linkopt"],
)

def _layer_impl(ctx):
    graph = ctx.attr.graph[0][DefaultInfo]
    supervisor = ctx.attr._supervisor[0][DefaultInfo]
    container = ctx.attr._container[0][DefaultInfo]
    entries = []
    inputs = []
    for runfiles in [graph.default_runfiles, supervisor.default_runfiles, container.default_runfiles]:
        for f in runfiles.files.to_list():
            entries.append("file\t%s\t%s" % (ctx.workspace_name + "/" + f.short_path, f.path))
            inputs.append(f)
        for s in runfiles.symlinks.to_list():
            entries.append("symlink\t%s\t%s" % (s.path, s.target_file.path))
            inputs.append(s.target_file)
    manifest = ctx.actions.declare_file(ctx.label.name + ".manifest")
    ctx.actions.write(manifest, "\n".join(entries) + "\n")
    graph_json = graph.files.to_list()[0]
    executable = supervisor.files_to_run.executable
    out = ctx.actions.declare_file(ctx.label.name + ".tar")
    ctx.actions.run(
        executable = ctx.executable._layout,
        arguments = [graph_json.path, manifest.path, executable.path, container.files_to_run.executable.path, out.path],
        inputs = depset(inputs + [manifest, graph_json, executable, container.files_to_run.executable]),
        outputs = [out],
        mnemonic = "RosGraphImageLayer",
    )
    return [DefaultInfo(files = depset([out]))]

_layer = rule(
    implementation = _layer_impl,
    attrs = {
        "graph": attr.label(mandatory = True, cfg = _image_config),
        "rmw": attr.string(mandatory = True),
        "_container": attr.label(default = "@rclcpp_components//:component_container", cfg = _image_config),
        "_layout": attr.label(default = "//ros_graph/image:layout", executable = True, cfg = "exec"),
        "_supervisor": attr.label(default = "//ros_graph/image:supervisor", cfg = _image_config),
    },
)

def ros_graph_image(name, graph, rmw = "rmw_fastrtps_cpp", base = "@distroless_cc", visibility = None):
    """Creates :<name> (OCI image) and :<name>.load (docker load, tagged <name>:latest)."""
    _layer(name = name + "_layer", graph = graph, rmw = rmw)
    oci_image(
        name = name,
        base = base,
        tars = [":" + name + "_layer"],
        entrypoint = ["/app/supervisor", "/app/commands", "/app/expected", "/app/plan"],
        exposed_ports = ["8080/tcp"],
        env = {
            "AMENT_PREFIX_PATH": "/app",
            "LD_LIBRARY_PATH": "/app/lib",
            "ROS_HOME": "/tmp/ros",
        },
        visibility = visibility,
    )
    oci_load(name = name + ".load", image = ":" + name, repo_tags = [name + ":latest"])
