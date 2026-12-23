"""Offline tests for the pure parts of ``tools/lab_acl_matrix.py``.

No PVE host, user database or network is used: the tests feed a small
API tree and check the expected HTTP statuses the tool derives from it.
"""
import unittest
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from tools import lab_acl_matrix as tool  # noqa: E402

NODE_READ = ["perm", "/nodes/{node}", ["Sys.Audit", "Sys.Modify"], "any", 1]
VM_AUDIT = ["perm", "/vms/{vmid}", ["VM.Audit"]]
LAB = tool.Lab("a", "b", 9001, {"a": "a", "b": "b"}, 5)


def leaf(path, method, permissions, properties, additional=0):
    """Build one API tree entry like ``PVE::RESTHandler::api_dump``."""
    return {"path": path, "info": {method: {
        "permissions": permissions,
        "parameters": {"additionalProperties": additional,
                       "properties": dict.fromkeys(properties, {})}}}}


TREE = [{"path": "/nodes/{node}/status", "info": {"GET": {}}, "children": [
    leaf("/nodes/{node}/toolkit", "GET", {"user": "all"}, ["node"]),
    leaf("/nodes/{node}/toolkit/sriov/vms/{vmid}/sriov", "GET",
         {"check": ["and", NODE_READ, VM_AUDIT]}, ["node", "vmid"]),
    leaf("/nodes/{node}/toolkit/open", "POST", {"check": NODE_READ},
         ["node"], additional=1),
    leaf("/nodes/{node}/toolkit/root-only", "GET", None, ["node"]),
    leaf("/nodes/{node}/toolkit/odd", "GET",
         {"check": ["userid-param", "self"]}, ["node"]),
    leaf("/nodes/{node}/toolkitx", "GET", {"user": "all"}, ["node"]),
]}]


class RouteTests(unittest.TestCase):
    """Route discovery from the API tree."""

    def test_only_toolkit_routes_are_kept(self):
        paths = [route.path for route in tool.collect_routes(TREE)]
        self.assertEqual(len(paths), 5)
        self.assertNotIn("/nodes/{node}/toolkitx", paths)
        self.assertNotIn("/nodes/{node}/status", paths)

    def test_fill_uses_sample_value_for_unknown_names(self):
        self.assertEqual(
            tool.fill("/nodes/{node}/x/{pci}", {"node": "a"}), "/nodes/a/x/0")


class ExpectationTests(unittest.TestCase):
    """Expected HTTP status for each profile."""

    def setUp(self):
        self.routes = {route.path.rsplit("/", 1)[-1]: route
                       for route in tool.collect_routes(TREE)}

    def expect(self, name, profile, target="a"):
        who = tool.Principal(profile, profile, "user")
        return tool.expected_status(self.routes[name], who, LAB, target)

    def test_any_authenticated_user_reaches_the_index(self):
        self.assertEqual(self.expect("toolkit", "none"), 400)

    def test_combined_rule_needs_node_and_vm_rights(self):
        self.assertEqual(self.expect("sriov", "audit"), 403)
        self.assertEqual(self.expect("sriov", "vmaudit"), 403)
        self.assertEqual(self.expect("sriov", "full"), 400)

    def test_rights_do_not_apply_to_the_other_node(self):
        self.assertEqual(self.expect("sriov", "full", target="b"), 403)

    def test_route_without_rule_is_root_only(self):
        self.assertEqual(self.expect("root-only", "full"), 403)

    def test_allowed_route_with_open_parameters_is_not_sent(self):
        self.assertIsNone(self.expect("open", "audit"))
        self.assertEqual(self.expect("open", "none"), 403)

    def test_unknown_rule_is_not_judged(self):
        self.assertIsNone(self.expect("odd", "full"))
        row = tool.judge("acl", self.routes["odd"], "x", "a", "a", None, None)
        self.assertEqual(row.verdict, "NOT_RUN")

    def test_judge_compares_status(self):
        route = self.routes["toolkit"]
        good = tool.judge("acl", route, "x", "a", "a", 403, (403, "no", {}))
        bad = tool.judge("acl", route, "x", "a", "a", 403, (200, "OK", {}))
        self.assertEqual((good.verdict, bad.verdict), ("PASS", "FAIL"))


class CommandLineTests(unittest.TestCase):
    """Command line handling."""

    def test_help_exits_cleanly(self):
        with self.assertRaises(SystemExit) as stop:
            tool.parse_arguments(["--help"])
        self.assertEqual(stop.exception.code, 0)

    def test_paths_cover_forwarding_both_ways(self):
        self.assertEqual(tool.paths_of(LAB),
                         [("a", "a"), ("b", "a"), ("a", "b")])


if __name__ == "__main__":
    unittest.main()
