"""Check the native permissions of every Toolkit API route on a lab node.

Run as root on one node of a Proxmox VE *lab* cluster. The tool:

1. reads every route below ``/nodes/{node}/toolkit`` and its permission
   rule from the installed PVE API classes;
2. creates temporary test users, roles and API tokens with rights on this
   node only; their names carry a random run ID and are written to a
   root-only record before they are created;
3. sends each route with each test identity, by login ticket and by API
   token, directly and through the other cluster node;
4. compares every HTTP status with the status the rule requires;
5. optionally starts read-only Time Sync tasks and reads routes for real;
6. removes exactly the users and roles named in its own record.

Permission requests carry a parameter that no route accepts. PVE checks
the permission first (403) and the parameters second (400), so no route
handler runs during the permission matrix.

Never run this on a production cluster: it creates users and tokens.
"""

import argparse
import fcntl
import http.client
import json
import os
import secrets
import socket
import ssl
import stat
import subprocess
import sys
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from urllib.parse import quote, urlencode

from loguru import logger

USER_PREFIX = "pvetk-acl-"
# PVE refuses custom role names that start with "PVE".
ROLE_PREFIX = "ToolkitAcl-"
REALM = "pve"
# A parameter name that no route declares; PVE answers 400 for it.
UNKNOWN_PARAMETER = "pvetk-acl-unknown"
API_ROOT = "/api2/json"
TOOLKIT_ROOT = "/nodes/{node}/toolkit"
CA_FILE = "/etc/pve/pve-root-ca.pem"
TASK_WAIT = 120  # seconds to wait for one native task
# Records of what each run created; only these names are ever deleted.
STATE_DIR = Path("/var/lib/pve-toolkit-lab-acl")
# Held while a run changes users or roles on this node.
LOCK_FILE = Path("/run/lock/pve-toolkit-lab-acl.lock")
EXIT_PASS, EXIT_FAIL, EXIT_SETUP, EXIT_INCOMPLETE = 0, 1, 2, 3

NODE = "/nodes/{node}"
GUEST = "/vms/{vmid}"
# Rights of each test profile, by ACL path. All grants are for the local
# node and the test VM only; nothing is granted on the other node.
PROFILES = {
    "none": {},
    "audit": {NODE: ("Sys.Audit",)},
    "modify": {NODE: ("Sys.Modify",)},
    "syslog": {NODE: ("Sys.Syslog",)},
    "vmaudit": {GUEST: ("VM.Audit",)},
    "full": {
        NODE: ("Sys.Audit", "Sys.Modify", "Sys.Syslog"),
        GUEST: ("VM.Audit", "VM.Config.Disk", "VM.Config.Options",
                "VM.Config.HWType", "VM.Migrate"),
    },
}
# Tokens with their own, smaller rights: (owner profile, token, profile).
LIMITED_TOKENS = (("full", "limited", "audit"), ("full", "bare", "none"))

# Prints the API tree below one node as JSON, without handler code.
DUMP_ROUTES = r"""
use strict; use warnings; use JSON;
use PVE::RESTHandler; use PVE::API2::Nodes;
my $tree = PVE::RESTHandler::api_dump('PVE::API2::Nodes::Nodeinfo',
    '/nodes/{node}');
# Drop code references, which JSON cannot print.
$tree = PVE::RESTHandler::api_dump_remove_refs($tree);
print JSON->new->canonical->allow_blessed->convert_blessed->encode($tree);
"""


@dataclass(frozen=True)
class Route:
    """One API method and what PVE requires for it."""

    path: str
    method: str
    permissions: dict | None
    parameters: tuple
    strict: bool  # True when unknown parameters are refused with 400


@dataclass
class Principal:
    """One test identity and how it signs requests."""

    name: str
    profile: str
    userid: str
    headers: dict = field(default_factory=dict, repr=False)
    csrf: str = field(default="", repr=False)


@dataclass
class Row:
    """One observation for the evidence file."""

    check: str
    route: str
    method: str
    principal: str
    entry: str
    target: str
    expected: str
    status: int | None
    verdict: str
    detail: str = ""


@dataclass
class Lab:
    """Where the checks run."""

    node: str
    peer: str | None
    vmid: int
    hosts: dict  # node name -> host name or address of its web service
    timeout: int


def run(command: list, timeout: int = 60) -> str:
    """Run one local command and return its output; fail on an error."""
    result = subprocess.run(command, capture_output=True, text=True,
                            timeout=timeout, check=False)
    if result.returncode != 0:
        shown = " ".join(command[:4])
        raise RuntimeError(f"{shown} failed: {result.stderr.strip()[:300]}")
    return result.stdout


def collect_routes(tree: list) -> list[Route]:
    """Flatten the API tree into the Toolkit routes."""
    routes, pending = [], list(tree)
    while pending:
        item = pending.pop()
        pending.extend(item.get("children") or [])
        path = item.get("path", "")
        if path != TOOLKIT_ROOT and not path.startswith(TOOLKIT_ROOT + "/"):
            continue
        for method, info in (item.get("info") or {}).items():
            schema = info.get("parameters") or {}
            routes.append(Route(
                path, method, info.get("permissions"),
                tuple(sorted(schema.get("properties") or {})),
                not schema.get("additionalProperties", 1)))
    return sorted(routes, key=lambda route: (route.path, route.method))


def discover_routes() -> list[Route]:
    """Ask the installed PVE API classes for the Toolkit routes."""
    tree = json.loads(run(["perl", "-e", DUMP_ROUTES]))
    routes = collect_routes(tree)
    if not routes:
        raise RuntimeError("no Toolkit route is registered on this node")
    return routes


def fill(template: str, values: dict) -> str:
    """Replace ``{name}`` parts; unknown names get the sample value 0."""
    parts = []
    for part in template.split("/"):
        if part.startswith("{") and part.endswith("}"):
            part = str(values.get(part[1:-1], "0"))
        parts.append(part)
    return "/".join(parts)


def evaluate(check: list, grants: dict, values: dict) -> bool | None:
    """Apply one PVE permission rule; None means the rule is not known."""
    kind = check[0] if check else None
    if kind == "perm":
        options = dict(zip(check[3::2], check[4::2]))
        held = grants.get(fill(check[1], values), ())
        test = any if options.get("any") else all
        return test(privilege in held for privilege in check[2])
    if kind in ("and", "or"):
        results = [evaluate(part, grants, values) for part in check[1:]]
        if None in results:
            return None
        return all(results) if kind == "and" else any(results)
    return None


def is_allowed(route: Route, grants: dict, values: dict) -> bool | None:
    """Tell whether an identity with these grants may call the route."""
    rule = route.permissions
    if not rule:
        return False  # no rule: only root@pam may call it
    if rule.get("user") in ("all", "world"):
        return True
    if "check" in rule:
        return evaluate(rule["check"], grants, values)
    return None


def grants_of(profile: str, lab: Lab) -> dict:
    """Return the real ACL paths and privileges of one profile."""
    values = {"node": lab.node, "vmid": lab.vmid}
    return {fill(path, values): privileges
            for path, privileges in PROFILES[profile].items()}


def pveum(*arguments: str) -> str:
    """Run one ``pveum`` command."""
    return run(["pveum", *arguments])


def write_private(path: Path, text: str) -> None:
    """Write a root-only file; never follow a link or keep old modes.

    The text goes to a new file that must not exist yet, and that file
    then replaces ``path``. A link at ``path`` is replaced, not followed.
    """
    temporary = path.with_name(f".{path.name}.{secrets.token_hex(8)}")
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW
    handle = os.open(temporary, flags, 0o600)
    try:
        with os.fdopen(handle, "w") as stream:
            os.fchmod(stream.fileno(), 0o600)
            stream.write(text)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    except BaseException:
        temporary.unlink(missing_ok=True)
        raise
    mode = stat.S_IMODE(os.lstat(path).st_mode)
    if mode != 0o600 or path.is_symlink():
        raise RuntimeError(f"{path} is not a private regular file")


class Ledger:
    """The users and roles one run creates, saved before each creation."""

    def __init__(self, run_id: str, folder: Path = STATE_DIR) -> None:
        self.run_id = run_id
        self.path = folder / f"run-{run_id}.json"
        self.names = {"users": [], "roles": []}

    def user(self, profile: str) -> str:
        """Return the user name of a profile in this run."""
        return f"{USER_PREFIX}{self.run_id}-{profile}@{REALM}"

    def role(self, profile: str, index: int) -> str:
        """Return a role name of a profile in this run."""
        return f"{ROLE_PREFIX}{self.run_id}-{profile}-{index}"

    def record(self, kind: str, name: str) -> bool:
        """Save a name that is about to be created; False if known."""
        if name in self.names[kind]:
            return False
        self.names[kind].append(name)
        write_private(self.path, json.dumps(
            {"run_id": self.run_id, **self.names}) + "\n")
        return True


def admit_state_dir(folder: Path = STATE_DIR) -> None:
    """Create the record folder, or refuse one that is not private."""
    folder.mkdir(mode=0o700, exist_ok=True)
    info = os.lstat(folder)
    private = stat.S_ISDIR(info.st_mode) and info.st_uid == os.geteuid() \
        and stat.S_IMODE(info.st_mode) == 0o700
    if not private:
        raise RuntimeError(f"{folder} must be a root-only folder (0700)")


def take_lock(path: Path = LOCK_FILE) -> int:
    """Allow one changing run per node; return the open lock."""
    handle = os.open(path, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    try:
        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        os.close(handle)
        raise RuntimeError("another run of this tool is active on this "
                           "node") from None
    return handle


def remove_owned(record: Path) -> None:
    """Delete the users and roles named in one record, then the record.

    A name is deleted only when the record lists it, it carries the
    record's run ID and it still exists. Other accounts are never touched.
    """
    owned = json.loads(record.read_text())
    plan = (("users", "user", "userid", USER_PREFIX),
            ("roles", "role", "roleid", ROLE_PREFIX))
    for kind, noun, key, prefix in plan:
        listed = json.loads(pveum(noun, "list", "--output-format", "json"))
        existing = {item[key] for item in listed}
        for name in owned[kind]:
            ours = name.startswith(f"{prefix}{owned['run_id']}-")
            if ours and name in existing:
                pveum(noun, "delete", name)
                logger.info("Removed test {} {}", noun, name)
    record.unlink()


def leftovers(folder: Path = STATE_DIR) -> list[Path]:
    """Return the records of earlier runs that did not finish."""
    return sorted(folder.glob("run-*.json")) if folder.is_dir() else []


def grant(profile: str, lab: Lab, subject: list, ledger: Ledger) -> None:
    """Give the profile's rights to a user or token (``subject``)."""
    grants = grants_of(profile, lab)
    for index, (path, privileges) in enumerate(grants.items()):
        role = ledger.role(profile, index)
        if ledger.record("roles", role):
            pveum("role", "add", role, "--privs", ",".join(privileges))
        pveum("acl", "modify", path, *subject, "--roles", role,
              "--propagate", "0")


def add_token(userid: str, token: str, separate: bool) -> dict:
    """Create an API token and return the header that signs requests."""
    answer = json.loads(pveum(
        "user", "token", "add", userid, token, "--privsep",
        "1" if separate else "0", "--output-format", "json"))
    value = f"PVEAPIToken={answer['full-tokenid']}={answer['value']}"
    return {"Authorization": value}


def request(host: str, method: str, path: str, headers: dict,
            fields: dict, timeout: int) -> tuple[int, str, dict]:
    """Send one HTTPS request; return status, reason and JSON body."""
    context = ssl.create_default_context(cafile=CA_FILE)
    link = http.client.HTTPSConnection(host, 8006, context=context,
                                       timeout=timeout)
    url, body, headers = API_ROOT + path, None, dict(headers)
    if method == "GET" and fields:
        url += "?" + urlencode(fields)
    elif method != "GET":
        body = urlencode(fields)
        headers["Content-Type"] = "application/x-www-form-urlencoded"
    try:
        link.request(method, url, body=body, headers=headers)
        answer = link.getresponse()
        text = answer.read().decode("utf-8", "replace")
        try:
            data = json.loads(text)
        except ValueError:
            data = {}
        return answer.status, answer.reason[:160], data
    finally:
        link.close()


def login(lab: Lab, userid: str, password: str) -> tuple[dict, str]:
    """Log in with a password; return the cookie header and CSRF token."""
    status, reason, data = request(
        lab.hosts[lab.node], "POST", "/access/ticket", {},
        {"username": userid, "password": password}, lab.timeout)
    if status != 200:
        raise RuntimeError(f"login of {userid} failed: {status} {reason}")
    ticket = data["data"]
    cookie = {"Cookie": "PVEAuthCookie=" + quote(ticket["ticket"], safe="")}
    return cookie, ticket["CSRFPreventionToken"]


def create_principals(lab: Lab, ledger: Ledger) -> list[Principal]:
    """Create the test users and tokens and return how each one signs."""
    principals = []
    for profile in PROFILES:
        userid = ledger.user(profile)
        password = secrets.token_urlsafe(24)
        ledger.record("users", userid)
        pveum("user", "add", userid, "--password", password,
              "--comment", "PVE Toolkit lab permission check")
        grant(profile, lab, ["--users", userid], ledger)
        cookie, csrf = login(lab, userid, password)
        principals.append(Principal(f"{profile}:ticket", profile, userid,
                                    cookie, csrf))
        principals.append(Principal(
            f"{profile}:token", profile, f"{userid}!same",
            add_token(userid, "same", separate=False)))
    for owner, token, profile in LIMITED_TOKENS:
        userid = ledger.user(owner)
        header = add_token(userid, token, separate=True)
        grant(profile, lab, ["--tokens", f"{userid}!{token}"], ledger)
        principals.append(Principal(f"{owner}:token-{token}", profile,
                                    f"{userid}!{token}", header))
    return principals


def signed(principal: Principal, method: str, csrf: bool = True) -> dict:
    """Return the request headers of a principal for one method."""
    headers = dict(principal.headers)
    if method != "GET" and principal.csrf and csrf:
        headers["CSRFPreventionToken"] = principal.csrf
    return headers


def probe(lab: Lab, route: Route, entry: str, target: str, headers: dict,
          extra: dict | None = None) -> tuple[int, str, dict]:
    """Send one route to ``target`` through the web service of ``entry``."""
    values = {"node": target, "vmid": lab.vmid}
    fields = dict(extra or {})
    if "vmid" in route.parameters and "{vmid}" not in route.path:
        fields["vmid"] = lab.vmid
    return request(lab.hosts[entry], route.method, fill(route.path, values),
                   headers, fields, lab.timeout)


def judge(check: str, route: Route, who: str, entry: str, target: str,
          expected: int | None, answer: tuple | None) -> Row:
    """Compare one answer with the expected HTTP status."""
    if expected is None or answer is None:
        return Row(check, route.path, route.method, who, entry, target,
                   "unknown rule or open parameters", None, "NOT_RUN")
    status, reason = answer[0], answer[1]
    verdict = "PASS" if status == expected else "FAIL"
    return Row(check, route.path, route.method, who, entry, target,
               str(expected), status, verdict,
               "" if verdict == "PASS" else reason)


def expected_status(route: Route, principal: Principal, lab: Lab,
                    target: str) -> int | None:
    """Return 403 when refused, 400 when allowed, None when not testable.

    A write that accepts unknown parameters is never sent, also when the
    rule refuses the identity: if the permission check were broken, the
    request could reach the handler.
    """
    if not sendable(route):
        return None
    values = {"node": target, "vmid": lab.vmid}
    allowed = is_allowed(route, grants_of(principal.profile, lab), values)
    if allowed is None or (allowed and not route.strict):
        return None
    return 400 if allowed else 403


def sendable(route: Route) -> bool:
    """Tell whether a request can never run the route's handler by mistake.

    Reads are harmless. A write is sent only when PVE refuses the unknown
    parameter that every test request carries.
    """
    return route.method == "GET" or route.strict


def paths_of(lab: Lab) -> list[tuple[str, str]]:
    """Return (entry node, target node) pairs to test."""
    pairs = [(lab.node, lab.node)]
    if lab.peer:
        pairs += [(lab.peer, lab.node), (lab.node, lab.peer)]
    return pairs


def matrix(lab: Lab, routes: list[Route],
           principals: list[Principal]) -> list[Row]:
    """Check every route with every identity without running a handler."""
    rows = []
    extra = {UNKNOWN_PARAMETER: "1"}
    for entry, target in paths_of(lab):
        logger.info("Permission matrix: entry {}, target {}", entry, target)
        for route in routes:
            for who in principals:
                expected = expected_status(route, who, lab, target)
                answer = None if expected is None else probe(
                    lab, route, entry, target, signed(who, route.method),
                    extra)
                rows.append(judge("acl", route, who.name, entry, target,
                                  expected, answer))
    return rows


def sessions(lab: Lab, routes: list[Route],
             principals: list[Principal]) -> list[Row]:
    """Check requests without a login and writes without a CSRF token."""
    rows = []
    full = next(who for who in principals if who.name == "full:ticket")
    here = (lab.node, lab.node)
    for route in routes:
        world = (route.permissions or {}).get("user") == "world"
        extra = {UNKNOWN_PARAMETER: "1"} if route.strict else {}
        ready = sendable(route)
        answer = probe(lab, route, *here, {}, extra) if ready else None
        rows.append(judge("no-login", route, "nobody", *here,
                          401 if ready and not world else None, answer))
        if route.method != "GET":
            answer = probe(lab, route, *here, signed(
                full, route.method, csrf=False), extra) if ready else None
            rows.append(judge("no-csrf", route, full.name, *here,
                              401 if ready else None, answer))
    return rows


def smoke(lab: Lab, routes: list[Route],
          principals: list[Principal]) -> list[Row]:
    """Read every GET route without path values, for real, as ``full``."""
    rows = []
    full = next(who for who in principals if who.name == "full:ticket")
    entries = [lab.node] + ([lab.peer] if lab.peer else [])
    for route in routes:
        names = {part for part in route.path.split("/") if part[:1] == "{"}
        if route.method != "GET" or names - {"{node}", "{vmid}"}:
            continue
        for entry in entries:
            status, reason, _ = probe(lab, route, entry, lab.node,
                                      signed(full, "GET"))
            if status in (401, 403) or status >= 590:
                verdict = "FAIL"
            else:
                verdict = "PASS" if status == 200 else "REVIEW"
            rows.append(Row("read", route.path, "GET", full.name, entry,
                            lab.node, "200", status, verdict,
                            "" if status == 200 else reason))
    return rows


def wait_task(lab: Lab, upid: str, headers: dict) -> dict:
    """Wait until a native task stops and return its status."""
    path = f"/nodes/{lab.node}/tasks/{quote(upid, safe='')}/status"
    deadline = time.monotonic() + TASK_WAIT
    while time.monotonic() < deadline:
        status, _, data = request(lab.hosts[lab.node], "GET", path, headers,
                                  {}, lab.timeout)
        state = data.get("data") or {}
        if status != 200 or state.get("status") == "stopped":
            return {"http": status, **state}
        time.sleep(1)
    return {"http": 200, "status": "running"}


def task_rows(lab: Lab, owner: Principal, action: str, upid: str,
              state: dict, stranger: Principal) -> list[Row]:
    """Judge one finished task: owner, result and who may read it."""
    route = f"{TOOLKIT_ROOT}/timesync/task"
    path = f"/nodes/{lab.node}/tasks/{quote(upid, safe='')}"
    user, _, token = owner.userid.partition("!")
    seen = (state.get("user"), state.get("tokenid") or "")
    host, here = lab.hosts[lab.node], (lab.node, lab.node)

    def row(check, expected, actual, status=None, who=owner.name):
        verdict = "PASS" if str(actual) == str(expected) else "FAIL"
        return Row(check, route, "POST", who, *here, str(expected), status,
                   verdict, f"{action}: got {actual}")

    log = request(host, "GET", path + "/log", owner.headers, {}, lab.timeout)
    other = request(host, "GET", path + "/status", stranger.headers, {},
                    lab.timeout)
    stopped = (state.get("http"), state.get("status"))
    return [
        row("task-stopped", (200, "stopped"), stopped, state.get("http")),
        row("task-owner", (user, token), seen, state.get("http")),
        row("task-result", "OK", state.get("exitstatus"), state.get("http")),
        row("task-log-owner", 200, log[0], log[0]),
        row("task-status-stranger", 403, other[0], other[0], stranger.name),
    ]


def tasks(lab: Lab, routes: list[Route],
          principals: list[Principal]) -> list[Row]:
    """Start read-only Time Sync tasks and check the native task record."""
    route = next((item for item in routes if item.method == "POST"
                  and item.path == f"{TOOLKIT_ROOT}/timesync/task"), None)
    if route is None:
        return [Row("task-start", f"{TOOLKIT_ROOT}/timesync/task", "POST",
                    "-", lab.node, lab.node, "200", None, "NOT_RUN",
                    "Time Sync is not installed")]
    by_name = {who.name: who for who in principals}
    rows = []
    for name in ("audit:ticket", "audit:token", "full:token-limited"):
        for action in ("host.inspect", "node.inspect"):
            owner = by_name[name]
            # Not probe(): it would add a VM ID, which these actions refuse.
            answer = request(
                lab.hosts[lab.node], "POST",
                fill(route.path, {"node": lab.node}),
                signed(owner, "POST"), {"action": action}, lab.timeout)
            upid = (answer[2].get("data") or {}).get("upid")
            valid = (answer[0] == 200 and isinstance(upid, str)
                     and upid.startswith("UPID:"))
            rows.append(Row(
                "task-start", route.path, "POST", name, lab.node, lab.node,
                "200 with a UPID", answer[0], "PASS" if valid else "FAIL",
                "" if valid else f"{answer[1]}; UPID: {upid!r}"))
            if valid:
                state = wait_task(lab, upid, owner.headers)
                rows += task_rows(lab, owner, action, upid, state,
                                  by_name["none:ticket"])
    return rows


def versions() -> dict:
    """Return PVE and Toolkit package versions for the evidence file."""
    packages = run(["dpkg-query", "-W", "-f", "${Package} ${Version}\n",
                    "pve-manager", "pve-toolkit-*"]).split("\n")
    return dict(line.split(" ", 1) for line in packages if " " in line)


def write_evidence(output: Path, lab: Lab, routes: list[Route],
                   rows: list[Row], started: str) -> dict:
    """Write all observations as JSON (root only) and return the totals."""
    totals: dict = {}
    for item in rows:
        totals[item.verdict] = totals.get(item.verdict, 0) + 1
    evidence = {
        "tool": "lab_acl_matrix", "started": started,
        "finished": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "node": lab.node, "peer": lab.peer, "packages": versions(),
        "routes": len(routes), "totals": totals,
        "profiles": PROFILES, "rows": [asdict(item) for item in rows],
    }
    write_private(output, json.dumps(evidence, indent=1) + "\n")
    return totals


def parse_arguments(arguments: list | None = None) -> argparse.Namespace:
    """Read the command line."""
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawTextHelpFormatter,
        epilog="Exit codes: 0 all checks passed, 1 a check failed, "
               "2 the tool could not run,\n3 no failure but some checks "
               "were not run or need a review.")
    parser.add_argument("--vmid", type=int, required=True,
                        help="ID of an existing test VM on this node")
    parser.add_argument("--peer", help="name of the other cluster node")
    parser.add_argument("--peer-host",
                        help="host name or address of the other node's "
                             "web service (default: its node name)")
    parser.add_argument("--output", type=Path,
                        default=Path("lab-acl-matrix.json"),
                        help="evidence file (default: %(default)s)")
    parser.add_argument("--tasks", action="store_true",
                        help="also start read-only Time Sync tasks")
    parser.add_argument("--read", action="store_true",
                        help="also read GET routes for real")
    parser.add_argument("--timeout", type=int, default=60,
                        help="seconds per request (default: %(default)s)")
    parser.add_argument("--dry-run", action="store_true",
                        help="list routes and identities; change nothing")
    parser.add_argument("--cleanup-only", action="store_true",
                        help="only remove what the records of earlier, "
                             "interrupted runs on this node list")
    return parser.parse_args(arguments)


def build_lab(options: argparse.Namespace) -> Lab:
    """Check the host and describe where the checks run."""
    if os.geteuid() != 0:
        raise RuntimeError("run this tool as root on a lab node")
    node = socket.gethostname().split(".")[0]
    config = Path(f"/etc/pve/nodes/{node}/qemu-server/{options.vmid}.conf")
    if not config.is_file():
        raise RuntimeError(f"VM {options.vmid} does not exist on {node}")
    hosts = {node: node}
    if options.peer:
        hosts[options.peer] = options.peer_host or options.peer
    return Lab(node, options.peer, options.vmid, hosts, options.timeout)


def dry_run(lab: Lab) -> int:
    """List routes, profiles and unfinished runs; change nothing."""
    routes = discover_routes()
    logger.info("{} Toolkit routes found on {}", len(routes), lab.node)
    for route in routes:
        logger.info("{} {} {}", route.method, route.path,
                    json.dumps(route.permissions))
    logger.info("Test profiles: {}", ", ".join(PROFILES))
    for record in leftovers():
        logger.warning("Unfinished earlier run: {} (use --cleanup-only)",
                       record)
    return EXIT_PASS


def collect(options: argparse.Namespace, lab: Lab,
            routes: list[Route]) -> list[Row]:
    """Create the identities, run the checks, remove the identities."""
    ledger = Ledger(secrets.token_hex(4))
    try:
        principals = create_principals(lab, ledger)
        rows = matrix(lab, routes, principals)
        rows += sessions(lab, routes, principals)
        rows += tasks(lab, routes, principals) if options.tasks else []
        rows += smoke(lab, routes, principals) if options.read else []
    finally:
        if ledger.path.exists():
            remove_owned(ledger.path)
    return rows


def report(totals: dict, rows: list[Row]) -> int:
    """Log failed rows and return the exit code for the totals."""
    for item in rows:
        if item.verdict == "FAIL":
            logger.error("FAIL {}", asdict(item))
    if totals.get("FAIL"):
        return EXIT_FAIL
    return EXIT_PASS if set(totals) <= {"PASS"} else EXIT_INCOMPLETE


def execute(options: argparse.Namespace) -> int:
    """Run the selected checks and return the exit code."""
    lab = build_lab(options)
    if options.dry_run:
        return dry_run(lab)
    lock = take_lock()
    try:
        admit_state_dir()
        for record in leftovers():
            remove_owned(record)
        if options.cleanup_only:
            return EXIT_PASS
        routes = discover_routes()
        started = time.strftime("%Y-%m-%dT%H:%M:%S%z")
        rows = collect(options, lab, routes)
        totals = write_evidence(options.output, lab, routes, rows, started)
        logger.info("Result: {} (evidence: {})", totals, options.output)
        return report(totals, rows)
    finally:
        os.close(lock)


def main(arguments: list | None = None) -> int:
    """Command line entry point."""
    options = parse_arguments(arguments)
    try:
        return execute(options)
    except (RuntimeError, OSError, subprocess.TimeoutExpired,
            ValueError, KeyError) as error:
        logger.error("Cannot run: {}", error)
        return EXIT_SETUP


if __name__ == "__main__":
    sys.exit(main())
