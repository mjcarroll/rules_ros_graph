import unittest

from layout import commands, expected, layout, plan


def graph(**node):
    base = {"external": False, "executable": "_main/talker", "remaps": {"chatter": "words"}, "overrides": {"n": 2}}
    return {"containers": {}, "nodes": {"/ns/a": {**base, **node}}}


class LayoutTest(unittest.TestCase):
    def test_command(self):
        self.assertEqual(
            commands(graph()).split(),
            ["/ns/a", "/app/bin/_main/talker", "--ros-args", "-r", "__node:=a", "-r", "__ns:=/ns",
             "-r", "chatter:=words", "-p", "n:=2"])

    def test_expected(self):
        interface = {"publishers": [{"name": "/t", "type": "p/msg/T", "qos": {"reliability": "RELIABLE"}}]}
        text = expected({**graph(interface=interface), "digest": "d"})
        self.assertEqual(text.splitlines(), ["digest d", "node /ns/a", "pub /ns/a /t p/msg/T RELIABLE -"])

    def test_containers_and_lifecycle(self):
        box = {"components": ["/ns/c"], "executor": "multi-threaded", "isolated": True, "threads": 2}
        component = {
            "external": False, "component": {"package": "p", "plugin": "P"}, "remaps": {"a": "b"},
            "overrides": {"on": [True, False]}, "interface": {"parameters": {"on": {"type": "bool_array"}}},
            "lifecycle": "external"}
        spec = {"containers": {"/box": box}, "nodes": {"/ns/c": component}}
        self.assertEqual(
            commands(spec).split(),
            ["/box", "/app/bin/component_container", "--executor-type", "multi-threaded", "--isolated",
             "--ros-args", "-r", "__node:=box", "-r", "__ns:=/", "-p", "thread_num:=2"])
        self.assertEqual(plan(spec).splitlines(), [
            "container\t/box", "load\t/box\tp\tP\t/ns\tc", "remap\ta:=b",
            "param\tbool_array\ton\ttrue\tfalse", "watch\t/ns/c"])

    def test_files(self):
        contents = layout(graph(), [
            ("file", "_main/talker", "t"), ("file", "_main/x/libfoo.so", "f"),
            ("symlink", "share/ament_index/a", "a"), ("file", "_main/tool.py", "p")], "s", "c")
        self.assertEqual(sorted(contents), [
            "app/bin/_main/talker", "app/lib/libfoo.so", "app/share/ament_index/a", "app/supervisor"])
        with self.assertRaises(ValueError):
            layout(graph(), [], "s", "c")


unittest.main()
