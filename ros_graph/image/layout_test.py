import unittest

from layout import commands, expected, layout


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

    def test_unsupported(self):
        for bad in (graph(lifecycle="launch"), {**graph(), "containers": {"/box": {}}}):
            with self.assertRaises(ValueError):
                commands(bad)

    def test_files(self):
        contents = layout(graph(), [
            ("file", "_main/talker", "t"), ("file", "_main/x/libfoo.so", "f"),
            ("symlink", "share/ament_index/a", "a"), ("file", "_main/tool.py", "p")], "s")
        self.assertEqual(sorted(contents), [
            "app/bin/_main/talker", "app/lib/libfoo.so", "app/share/ament_index/a", "app/supervisor"])
        with self.assertRaises(ValueError):
            layout(graph(), [], "s")


unittest.main()
