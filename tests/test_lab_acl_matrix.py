"""Offline tests for the pure parts of ``tools/lab_acl_matrix.py``.

No PVE host, user database or network is used: the tests feed a small
API tree and check the expected HTTP statuses the tool derives from it.
"""
import json
import os
import shutil
import stat
import tempfile
import unittest
from pathlib import Path
import sys
from unittest.mock import patch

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

    def test_write_with_open_parameters_is_never_sent(self):
        # Also not for a refused identity: a broken permission check
        # would let the request reach the handler.
        self.assertIsNone(self.expect("open", "none"))
        self.assertFalse(tool.sendable(self.routes["open"]))
        who = tool.Principal("full:ticket", "full", "user")
        with patch.object(tool, "probe") as probe:
            rows = tool.sessions(LAB, [self.routes["open"]], [who])
        probe.assert_not_called()
        self.assertEqual({row.verdict for row in rows}, {"NOT_RUN"})

    def test_session_checks_carry_the_unknown_parameter(self):
        route = tool.Route("/nodes/{node}/toolkit/w", "POST",
                           {"check": NODE_READ}, ("node",), True)
        who = tool.Principal("full:ticket", "full", "user")
        with patch.object(tool, "probe",
                          return_value=(401, "no", {})) as probe:
            rows = tool.sessions(LAB, [route], [who])
        self.assertEqual([row.verdict for row in rows], ["PASS", "PASS"])
        for call in probe.call_args_list:
            self.assertEqual(call.args[-1], {tool.UNKNOWN_PARAMETER: "1"})

    def test_unknown_rule_is_not_judged(self):
        self.assertIsNone(self.expect("odd", "full"))
        row = tool.judge("acl", self.routes["odd"], "x", "a", "a", None, None)
        self.assertEqual(row.verdict, "NOT_RUN")

    def test_judge_compares_status(self):
        route = self.routes["toolkit"]
        good = tool.judge("acl", route, "x", "a", "a", 403, (403, "no", {}))
        bad = tool.judge("acl", route, "x", "a", "a", 403, (200, "OK", {}))
        self.assertEqual((good.verdict, bad.verdict), ("PASS", "FAIL"))


class FakeAccounts:
    """Stand-in for ``pveum``: keeps users and roles in memory."""

    def __init__(self, users, roles):
        self.items = {"user": set(users), "role": set(roles)}
        self.changes = []

    def __call__(self, noun, action, *rest):
        if action == "list":
            key = noun + "id"
            return json.dumps([{key: name} for name in self.items[noun]])
        self.changes.append((noun, action, rest[0]))
        if action == "delete":
            self.items[noun].discard(rest[0])
        return ""


class OwnershipTests(unittest.TestCase):
    """Only names recorded by a run are ever deleted."""

    def setUp(self):
        self.folder = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.folder)
        self.ledger = tool.Ledger("abcd1234", self.folder)

    def test_names_carry_the_run_id_and_are_saved_first(self):
        user = self.ledger.user("audit")
        self.assertEqual(user, "pvetk-acl-abcd1234-audit@pve")
        self.assertTrue(self.ledger.record("users", user))
        self.assertFalse(self.ledger.record("users", user))
        saved = json.loads(self.ledger.path.read_text())
        self.assertEqual(saved, {"run_id": "abcd1234", "users": [user],
                                 "roles": []})
        mode = stat.S_IMODE(os.lstat(self.ledger.path).st_mode)
        self.assertEqual(mode, 0o600)

    def test_cleanup_leaves_other_runs_and_foreign_names_alone(self):
        mine = self.ledger.user("audit")
        role = self.ledger.role("audit", 0)
        other = "pvetk-acl-ffff0000-audit@pve"
        self.ledger.record("users", mine)
        self.ledger.record("roles", role)
        # A tampered record must not widen what is deleted.
        self.ledger.names["users"] += [other, "root@pam"]
        self.ledger.record("users", "pvetk-acl-abcd1234-gone@pve")
        accounts = FakeAccounts([mine, other, "root@pam"],
                                [role, "ToolkitAcl-ffff0000-audit-0"])
        with patch.object(tool, "pveum", accounts):
            tool.remove_owned(self.ledger.path)
        self.assertEqual(accounts.changes, [("user", "delete", mine),
                                            ("role", "delete", role)])
        self.assertFalse(self.ledger.path.exists())

    def test_second_run_on_the_node_is_refused(self):
        lock = self.folder / "lock"
        first = tool.take_lock(lock)
        self.addCleanup(os.close, first)
        with self.assertRaises(RuntimeError):
            tool.take_lock(lock)

    def test_state_folder_must_be_private(self):
        folder = self.folder / "state"
        tool.admit_state_dir(folder)
        self.assertEqual(stat.S_IMODE(os.lstat(folder).st_mode), 0o700)
        os.chmod(folder, 0o755)
        with self.assertRaises(RuntimeError):
            tool.admit_state_dir(folder)


class PrivateFileTests(unittest.TestCase):
    """Evidence and records are private and never written through links."""

    def setUp(self):
        self.folder = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.folder)

    def test_existing_open_file_becomes_private(self):
        target = self.folder / "evidence.json"
        target.write_text("old")
        os.chmod(target, 0o644)
        tool.write_private(target, "new")
        self.assertEqual(target.read_text(), "new")
        self.assertEqual(stat.S_IMODE(os.lstat(target).st_mode), 0o600)

    def test_link_is_replaced_and_its_target_untouched(self):
        victim = self.folder / "victim"
        victim.write_text("keep")
        target = self.folder / "evidence.json"
        target.symlink_to(victim)
        tool.write_private(target, "new")
        self.assertEqual(victim.read_text(), "keep")
        self.assertFalse(target.is_symlink())
        self.assertEqual(target.read_text(), "new")
        self.assertEqual(len(os.listdir(self.folder)), 2)


class TaskTests(unittest.TestCase):
    """A task start counts only with a task ID."""

    def start(self, answer):
        route = tool.Route(f"{tool.TOOLKIT_ROOT}/timesync/task", "POST",
                           {"check": NODE_READ}, ("node",), True)
        names = ("audit:ticket", "audit:token", "full:token-limited",
                 "none:ticket")
        people = [tool.Principal(name, "audit", "u@pve") for name in names]
        stopped = {"http": 200, "status": "stopped", "user": "u@pve",
                   "exitstatus": "OK"}
        with patch.object(tool, "request", return_value=answer), \
                patch.object(tool, "wait_task", return_value=stopped):
            return tool.tasks(LAB, [route], people)

    def test_answer_200_without_task_id_fails(self):
        rows = self.start((200, "OK", {"data": {}}))
        self.assertEqual(len(rows), 6)
        self.assertEqual({row.verdict for row in rows}, {"FAIL"})

    def test_valid_task_id_is_followed_until_stopped(self):
        rows = self.start((200, "OK", {"data": {"upid": "UPID:a:1:"}}))
        checks = {row.check for row in rows}
        self.assertIn("task-stopped", checks)
        starts = [row for row in rows if row.check == "task-start"]
        self.assertEqual({row.verdict for row in starts}, {"PASS"})


class DryRunTests(unittest.TestCase):
    """--dry-run changes nothing on the host."""

    def test_dry_run_never_calls_pveum_or_takes_the_lock(self):
        commands = []

        def fake_run(command, timeout=60):
            commands.append(command[0])
            return json.dumps(TREE)
        options = tool.parse_arguments(["--vmid", "9001", "--dry-run"])
        with patch.object(tool, "build_lab", return_value=LAB), \
                patch.object(tool, "run", fake_run), \
                patch.object(tool, "take_lock") as lock, \
                patch.object(tool, "admit_state_dir") as state, \
                patch.object(tool, "leftovers", return_value=[]):
            self.assertEqual(tool.execute(options), tool.EXIT_PASS)
        self.assertEqual(commands, ["perl"])
        lock.assert_not_called()
        state.assert_not_called()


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
