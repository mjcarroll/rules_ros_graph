import unittest

from nodl_schema.models import NodlDocument

from ros_graph.graph import check, check_containers, check_typesupport, qos_problems, resolve_node
from ros_graph.params import effective_values
from ros_graph.render import mermaid, render


def node(**interface):
    return {"interface": interface}


def endpoint(name="/t", type="std_msgs/msg/String", **qos):
    return {"name": name, "type": type, "qos": qos}


class CheckTest(unittest.TestCase):
    def test_qos_direction(self):
        self.assertTrue(qos_problems({"reliability": "BEST_EFFORT"}, {"reliability": "RELIABLE"}))
        self.assertFalse(qos_problems({"reliability": "RELIABLE"}, {"reliability": "BEST_EFFORT"}))
        self.assertTrue(qos_problems({}, {"deadline_ns": 5}))

    def test_type_mismatch(self):
        errors = check({"nodes": {
            "/a": node(publishers=[endpoint()]),
            "/b": node(subscriptions=[endpoint(type="std_msgs/msg/Int32")]),
        }})
        self.assertIn("type mismatch", errors[0])

    def test_unmatched(self):
        self.assertEqual(len(check({"nodes": {"/a": node(publishers=[endpoint()])}})), 1)
        self.assertEqual(len(check({"nodes": {"/a": node(service_clients=[endpoint()])}})), 1)
        self.assertEqual(check({"nodes": {"/a": node(service_servers=[endpoint()])}}), [])

    def test_duplicate_servers(self):
        for section, kind in (("service_servers", "service"), ("action_servers", "action")):
            server = node(**{section: [endpoint()]})
            self.assertEqual(check({"nodes": {"/a": server, "/b": server}}), [f"{kind} /t: more than one server"])

    def test_diagram_direction(self):
        text = mermaid({"nodes": {
            "/a": {"external": False, "interface": {"publishers": [endpoint()]}},
            "/b": {"external": True, "interface": {"subscriptions": [endpoint()]}},
        }})
        self.assertIn('n1["/b"]:::external', text)
        self.assertIn("n0 --> i0", text)
        self.assertIn("i0 --> n1", text)

    def test_containers(self):
        def box(*components, executor="single-threaded", threads=None):
            return {"components": list(components), "executor": executor, "isolated": False, "threads": threads}

        nodes = {"/a": {"component": {}}, "/b": {"executable": "b"}}
        good = {"/box": box("/a", executor="multi-threaded", threads=2)}
        self.assertEqual(check_containers(nodes, good), good)
        for containers in (
            {},
            {"/box": box("/a", "/b")},
            {"/box": box("/a"), "/other": box("/a")},
            {"/b": box("/a")},
            {"/box": box("/a", executor="multi")},
            {"/box": box("/a", threads=2)},
            {"/box": box("/a", executor="events-cbg", threads=0)},
        ):
            with self.assertRaises(ValueError, msg=containers):
                check_containers(nodes, containers)

    def test_typesupport(self):
        interface = {"publishers": [endpoint()]}
        check_typesupport("/a", interface, ["libstd_msgs__rosidl_typesupport_cpp.so"])
        with self.assertRaisesRegex(ValueError, "@std_msgs//:cc_shared"):
            check_typesupport("/a", interface, ["libstd_msgs_extra.so"])

    def test_unused_transition_events_are_fine(self):
        event = endpoint(name="/a/transition_event", type="lifecycle_msgs/msg/TransitionEvent")
        self.assertEqual(check({"nodes": {"/a": node(publishers=[event])}}), [])

    def test_lifecycle_launch(self):
        def graph(lifecycle):
            return {"digest": "d", "containers": {}, "nodes": {"/ns/a": {
                "external": False, "executable": "x", "remaps": {}, "overrides": {}, "lifecycle": lifecycle}}}

        self.assertIn("ros_graph/activate')] + ['/ns/a']", render(graph("launch")))
        self.assertNotIn("ros_graph/activate", render(graph("external")))


class ParameterTest(unittest.TestCase):
    DEFINITIONS = {"rate": {"type": "int", "default_value": 10, "validation": {"gt<>": [0]}}}

    def test_default_and_override(self):
        self.assertEqual(effective_values("/n", self.DEFINITIONS, {}), {"rate": 10})
        self.assertEqual(effective_values("/n", self.DEFINITIONS, {"rate": 5}), {"rate": 5})

    def test_rejected(self):
        for overrides in ({"rate": 0}, {"rate": 1.5}, {"rate": True}, {"typo": 1}):
            with self.assertRaises(ValueError, msg=overrides):
                effective_values("/n", self.DEFINITIONS, overrides)


class ResolveTest(unittest.TestCase):
    DOC = NodlDocument.parse_obj({"nodl_version": 2, "publishers": [
        {"name": "~/out", "type": "std_msgs/String", "qos": {"history": "KEEP_ALL", "reliability": "RELIABLE"}},
    ]})

    def test_names_types_and_remaps(self):
        endpoint = resolve_node("/ns/n", self.DOC, {})["publishers"][0]
        self.assertEqual((endpoint["name"], endpoint["type"]), ("/ns/n/out", "std_msgs/msg/String"))
        remapped = resolve_node("/ns/n", self.DOC, {"/ns/n:~/out": "words"})
        self.assertEqual(remapped["publishers"][0]["name"], "/ns/words")

    def test_unused_remap_is_an_error(self):
        with self.assertRaises(ValueError):
            resolve_node("/ns/n", self.DOC, {"/ns/n:typo": "words"})


unittest.main()
