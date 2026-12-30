"""Updater-only repair contract: real local bytes, no VPS or app deployment.

The exercised implementation seams are
``repair_main`` (Bash orchestration) and ``repair_data`` (stdlib-only Python,
import-safe except for its __main__ dispatch).  No test override is added to
the production CLI.  Unix owner/mode and directory-fsync emulation below is
explicitly NOT native Linux DAC/crash-durability evidence.
"""
import hashlib
import ast
import json
import os
from pathlib import Path
from pathlib import PurePosixPath
import re
import shlex
import shutil
import stat
import subprocess
from tests.bash_test_helpers import run_bash_lf
from types import SimpleNamespace

import pytest


ROOT = Path(__file__).resolve().parents[1]
INSTALLER = ROOT / "deploy/repair_context_updater.sh"
TARGET = "1234567890abcdef1234567890abcdef12345678"
OLD = b"#!/bin/sh\nprintf 'original-updater\\n'\n"
NEW = b"#!/bin/sh\nprintf 'reviewed-updater\\n'\n"
THIRD = b"#!/bin/sh\nprintf 'external-updater\\n'\n"
NEW_SHA = hashlib.sha256(NEW).hexdigest()
PRODUCTION_OLD_SHA = "74b1c4b1aa88788f6a8e1050905215953b5938faad0009719aa15164a494b78f"
PRODUCTION_HEAD = "2dd1116b68f3d94e9c24338c6c9dff9b01799221"
REMOTE = "https://github.com/xantharu123-png/btts-pro-analyzer.git"
PRODUCTION_MARKER_TARGET = "e0240ef8e69549f0d904602909a4eb66accc4a98"
PRODUCTION_MARKER_SHA = "0768f7ca1ca4570827d4a9fafad0edf6b56959ca6f1be5843cbfa2d5e5fcb14d"


def source_function(name, path=INSTALLER, *, source=None):
    assert path.is_file(), "missing Task3 updater-only repair installer"
    if source is None:
        source = path.read_text(encoding="utf-8")
    start = source.find(name + "() {")
    assert start >= 0, f"missing actual repair function: {name}"
    lines, delimiter = [], None
    for line in source[start:].splitlines(keepends=True):
        lines.append(line)
        if delimiter is not None:
            if line.strip() == delimiter:
                delimiter = None
            continue
        match = re.search(r"<<'([^']+)'", line)
        if match:
            delimiter = match[1]
        elif line == "}\n":
            return "".join(lines)
    raise AssertionError(f"unterminated repair function: {name}")


def repair_namespace():
    source = source_function("repair_data")
    start = source.index("<<'PY'\n") + len("<<'PY'\n")
    code = source[start:source.index("\nPY", start)]
    namespace = {"__name__": "isolated_repair_contract"}
    exec(compile(code, str(INSTALLER) + "::repair_data", "exec"), namespace)
    return namespace


def bash():
    candidate = Path("C:/Program Files/Git/bin/bash.exe")
    executable = str(candidate) if candidate.is_file() else shutil.which("bash")
    assert executable, "real Bash required for repair ordering tests"
    return executable


def run_ordering(tmp_path, *, fail=None):
    """Only external privileged/preflight boundaries are doubles; main is real."""
    log = tmp_path / "order.txt"
    functions = source_function("repair_main")
    boundaries = (
        "verify_repair_invocation", "acquire_deploy_lock", "prepare_repair_source",
        "verify_repair_backup", "verify_repair_context", "install_repair_updater",
    )
    script = "set -Eeuo pipefail\n"
    script += f"EVENTS={shlex.quote(log.as_posix())}\n"
    script += 'die() { printf "failure:%s\\n" "$*" >&2; exit 1; }\n'
    for name in boundaries:
        status = "return 41" if name == fail else ":"
        script += f'{name}() {{ printf "%s\\n" {name} >>"$EVENTS"; {status}; }}\n'
    # Any accidental deployment action is observable and fatal, never a no-op.
    script += 'systemctl() { printf "FORBIDDEN systemctl\\n" >>"$EVENTS"; return 99; }\n'
    script += 'apply_trusted_payload() { printf "FORBIDDEN payload\\n" >>"$EVENTS"; return 99; }\n'
    script += 'prepare_challenge_migration_boundary() { printf "FORBIDDEN marker\\n" >>"$EVENTS"; return 99; }\n'
    script += functions
    script += f"\nrepair_main {TARGET} {NEW_SHA}\n"
    result = run_bash_lf([bash()], input=script, text=True, capture_output=True, timeout=15)
    events = log.read_text().splitlines() if log.exists() else []
    assert "command not found" not in result.stderr, result.stderr
    return result, events


class Interrupted(BaseException):
    """A crash is not a catchable operational failure; recovery is a later run."""


def transaction_fixture(tmp_path, *, failure=None, crash=False):
    namespace = repair_namespace()
    target = tmp_path / "sbin" / "betboy-update"
    candidate = tmp_path / "source" / "update_server.sh"
    state = tmp_path / "private-state"
    target.parent.mkdir()
    candidate.parent.mkdir()
    target.write_bytes(OLD)
    candidate.write_bytes(NEW)
    evidence = tmp_path / "accepted-evidence.json"
    evidence.write_text(json.dumps({"schema": 1, "commit": TARGET, "updater_sha256": NEW_SHA,
        "status": "accepted", "records": {name: {"path": "/var/private/" + name,
            "sha256": "a" * 64, "size": 1} for name in ("archive", "stage", "report", "production", "restore", "inline", "measurement")}}))
    target.chmod(0o755)
    candidate.chmod(0o644)
    namespace.update(INSTALLED_UPDATER=target, NEW_UPDATER=candidate,
        REPAIR_STATE_DIR=state, PREFLIGHT_EVIDENCE=evidence, EXPECTED_OLD_SHA256=hashlib.sha256(OLD).hexdigest())
    operations = []
    injected = False
    fd_paths = {}
    unix_modes = {target: 0o755, candidate: 0o644}
    real_os = namespace["os"]
    fixture_os = SimpleNamespace(**{name: getattr(real_os, name) for name in dir(real_os)})

    def metadata(info, path):
        values = {name: getattr(info, name) for name in dir(info) if name.startswith("st_")}
        path = Path(path)
        # Emulate only Unix DAC, not identity, digest, size, links or file I/O.
        mode = 0o700 if stat.S_ISDIR(info.st_mode) else unix_modes.get(path, 0o600)
        values.update(st_uid=0, st_gid=0, st_mode=stat.S_IFMT(info.st_mode) | mode)
        if os.name == "nt":
            # Windows fd ctime is not Unix inode-change time (native QA is separate).
            values["st_ctime_ns"] = values["st_mtime_ns"]
        return SimpleNamespace(**values)

    class FixturePath(type(Path())):
        def lstat(self):
            return metadata(super().lstat(), self)
        def stat(self, *, follow_symlinks=True):
            return metadata(super().stat(follow_symlinks=follow_symlinks), self)

    def checked_path(path):
        value = Path(path).absolute()
        assert value == tmp_path or tmp_path in value.parents, f"escaped fixture: {value}"
        return value

    def open_file(path, flags, *args, **kwargs):
        value = checked_path(path)
        if flags & os.O_CREAT and args:
            unix_modes[value] = args[0]
        if os.name == "nt" and value.is_dir():
            # Windows cannot os.open/fsync a directory. Keep the request visible.
            descriptor = -(len(fd_paths) + 100)
        else:
            descriptor = os.open(path, flags | getattr(os, "O_BINARY", 0), *args, **kwargs)
        fd_paths[descriptor] = value
        return descriptor

    def trip(name):
        nonlocal injected
        operations.append(name)
        selected = failure == name or failure == (name, operations.count(name))
        if selected and not injected:
            injected = True
            raise Interrupted(name) if crash else OSError(name)

    def sync_file(descriptor):
        path = fd_paths[descriptor]
        operations.append(("fsync_path", str(path)))
        trip("parent_fsync" if path == target.parent else "fsync")
        if descriptor >= 0:
            os.fsync(descriptor)

    def replace_file(source, destination, **kwargs):
        checked_path(source)
        checked_path(destination)
        is_install = Path(destination) == target and Path(source).read_bytes() == NEW
        if is_install:
            trip("before_replace")
        os.replace(source, destination, **kwargs)
        unix_modes[Path(destination)] = unix_modes.pop(Path(source), 0o600)
        if is_install:
            trip("after_replace")

    fixture_os.open = open_file
    fixture_os.fstat = lambda fd: metadata(os.stat(fd_paths[fd]), fd_paths[fd]) if fd < 0 else metadata(os.fstat(fd), fd_paths[fd])
    fixture_os.stat = lambda path, **kwargs: metadata(os.stat(path, **kwargs), path)
    fixture_os.lstat = lambda path, **kwargs: metadata(os.lstat(path, **kwargs), path)
    fixture_os.close = lambda fd: None if fd < 0 else os.close(fd)
    fixture_os.fsync = sync_file
    fixture_os.replace = replace_file
    fixture_os.geteuid = lambda: 0
    fixture_os.getuid = fixture_os.getgid = lambda: 0
    fixture_os.chown = fixture_os.fchown = lambda *args: None
    fixture_os.fchmod = lambda fd, mode: unix_modes.__setitem__(fd_paths[fd], mode)
    if os.name == "nt":
        fixture_os.O_NOFOLLOW = getattr(os, "O_NOFOLLOW", 0)
        fixture_os.O_DIRECTORY = getattr(os, "O_DIRECTORY", 0)
        fixture_os.O_NONBLOCK = getattr(os, "O_NONBLOCK", 0)
    namespace.update(os=fixture_os, Path=FixturePath)
    for name in ("INSTALLED_UPDATER", "NEW_UPDATER", "REPAIR_STATE_DIR", "PREFLIGHT_EVIDENCE"):
        namespace[name] = FixturePath(namespace[name])
    return namespace, target, candidate, state, operations


def restart_transaction(data):
    """Discard all production globals: only on-disk recovery evidence survives."""
    restarted = repair_namespace()
    for name in ("os", "Path", "INSTALLED_UPDATER", "NEW_UPDATER", "REPAIR_STATE_DIR", "PREFLIGHT_EVIDENCE", "EXPECTED_OLD_SHA256"):
        restarted[name] = data[name]
    return restarted


def guard_functions():
    source = source_function("repair_guard")
    code = source.split("<<'PY'\n", 1)[1].split("\nPY", 1)[0]
    tree = ast.parse(code)
    namespace = {"os": os, "stat": stat, "Path": Path}
    exec(compile(ast.Module(body=[node for node in tree.body if isinstance(node, ast.FunctionDef)],
                            type_ignores=[]), "guard-functions", "exec"), namespace)
    return namespace


@pytest.mark.parametrize("unsafe", [None, "foreign", "foreign_gid", "group_write", "app_write", "symlink", "root_ancestor", "replaced"])
def test_live_app_parent_principal_is_narrow_and_identity_bound(unsafe):
    facts = {"/": (0, 0, 0o755), "/opt": (0, 0, 0o755),
             "/opt/betboy": (997, 987, 0o750), "/opt/betboy/app": (997, 987, 0o750)}
    if unsafe == "foreign": facts["/opt/betboy"] = (998, 987, 0o750)
    if unsafe == "foreign_gid": facts["/opt/betboy"] = (997, 988, 0o750)
    if unsafe == "group_write": facts["/opt/betboy"] = (997, 987, 0o775)
    if unsafe == "app_write": facts["/opt/betboy/app"] = (997, 987, 0o775)
    if unsafe == "root_ancestor": facts["/opt"] = (997, 987, 0o755)
    calls = {}
    class LivePath(PurePosixPath):
        def lstat(self):
            uid, gid, mode = facts[str(self)]
            calls[str(self)] = calls.get(str(self), 0) + 1
            kind = stat.S_IFLNK if unsafe == "symlink" and str(self) == "/opt/betboy" else stat.S_IFDIR
            inode = 20 + list(facts).index(str(self))
            if unsafe == "replaced" and str(self) == "/opt/betboy" and calls[str(self)] > 1: inode += 10
            return SimpleNamespace(st_dev=1, st_ino=inode, st_mode=kind | mode, st_uid=uid,
                st_gid=gid, st_nlink=2, st_size=0, st_mtime_ns=1, st_ctime_ns=1)
    data = guard_functions()
    data.update(Path=LivePath, pwd=SimpleNamespace(getpwnam=lambda _: SimpleNamespace(pw_uid=997, pw_gid=987)))
    if unsafe:
        with pytest.raises(SystemExit): data["live_application_identity"]()
    else:
        identity = data["live_application_identity"]()
        assert set(identity) == {"app", "parent"}
        # This must NOT admit the app principal into any root-private domain.
        with pytest.raises(SystemExit): data["ancestors"](LivePath("/opt/betboy"))


def test_recovery_rejects_original_inode_reuse_with_changed_timestamps(tmp_path):
    data, target, _, state, _ = transaction_fixture(tmp_path, failure="before_replace", crash=True)
    with pytest.raises(Interrupted): data["install_updater"](TARGET, NEW_SHA)
    before = target.stat()
    os.utime(target, ns=(before.st_atime_ns, before.st_mtime_ns + 1000000000))
    journal = (state / "transaction.json").read_bytes()
    with pytest.raises((SystemExit, ValueError, RuntimeError)):
        restart_transaction(data)["recover_updater"](TARGET, NEW_SHA)
    assert target.read_bytes() == OLD
    assert (state / "transaction.json").read_bytes() == journal


@pytest.mark.parametrize("barrier_fails", [False, True])
@pytest.mark.parametrize("interruption", ["after_rename", "after_fsync"])
def test_restart_after_rollback_rename_requires_parent_barrier(tmp_path, barrier_fails, interruption):
    data, target, _, state, operations = transaction_fixture(tmp_path, failure="after_replace", crash=True)
    with pytest.raises(Interrupted): data["install_updater"](TARGET, NEW_SHA)
    restarted = restart_transaction(data)
    replace = restarted["os"].replace
    def crash_after_rollback(source, destination):
        replace(source, destination)
        if interruption == "after_rename" and Path(destination) == target and target.read_bytes() == OLD:
            raise Interrupted("rollback rename")
    restarted["os"].replace = crash_after_rollback
    original_sync = restarted["sync_directory"]
    def crash_after_barrier(path):
        original_sync(path)
        if interruption == "after_fsync" and path == restarted["INSTALLED_UPDATER"].parent and target.read_bytes() == OLD:
            raise Interrupted("rollback parent fsync")
    restarted["sync_directory"] = crash_after_barrier
    with pytest.raises(Interrupted): restarted["recover_updater"](TARGET, NEW_SHA)
    operations.clear()
    fresh = restart_transaction(restarted)
    sync = fresh["sync_directory"]
    def barrier(path):
        if barrier_fails and path == fresh["INSTALLED_UPDATER"].parent: raise OSError("parent barrier")
        return sync(path)
    fresh["sync_directory"] = barrier
    if barrier_fails:
        with pytest.raises(OSError): fresh["recover_updater"](TARGET, NEW_SHA)
        assert json.loads((state / "transaction.json").read_text())["phase"] == "replacing"
    else:
        assert fresh["recover_updater"](TARGET, NEW_SHA) == "old"
        assert ("fsync_path", str(target.parent)) in operations
        assert json.loads((state / "transaction.json").read_text())["phase"] == "rolled_back"
    assert target.read_bytes() == OLD


@pytest.mark.parametrize("unsafe", [None, "walk", "hardlink", "directory_link"])
def test_capacity_inventory_includes_companions_unicode_and_fails_closed(tmp_path, capsys, unsafe):
    source = source_function("enumerate_backup_sources")
    code = source.split("<<'PY'\n", 1)[1].split("\nPY", 1)[0]
    files = {"main.db": 4096, "main.db-wal": 200000, "main.db-shm": 32768,
             "main.db-journal": 8192, "unicode.ſQLITE-WAL": 3333, ".git/retained.db": 2222}
    for name, size in files.items():
        path = tmp_path / name
        path.parent.mkdir(exist_ok=True)
        path.write_bytes(b"x" * size)
    real_walk = os.walk
    def walk(*args, **kwargs):
        if unsafe == "walk": kwargs["onerror"](PermissionError("denied child"))
        yield from real_walk(*args, **kwargs)
    class InventoryPath(type(Path())):
        def lstat(self):
            info = super().lstat()
            values = {name: getattr(info, name) for name in dir(info) if name.startswith("st_")}
            if unsafe == "hardlink" and self.name == "main.db-wal": values["st_nlink"] = 2
            if unsafe == "directory_link" and self.name == ".git": values["st_mode"] = stat.S_IFLNK | 0o755
            return SimpleNamespace(**values)
    tree = ast.parse(code)
    tree.body = [node for node in tree.body if not isinstance(node, (ast.Import, ast.ImportFrom))]
    data = {"os": SimpleNamespace(**{**vars(os), "walk": walk}), "Path": InventoryPath,
            "stat": stat, "sys": SimpleNamespace(argv=["-", str(tmp_path), "bytes"])}
    if unsafe:
        with pytest.raises(SystemExit): exec(compile(tree, "inventory", "exec"), data)
    else:
        exec(compile(tree, "inventory", "exec"), data)
        assert int(capsys.readouterr().out) == (sum(files.values()) + 1023) // 1024


@pytest.mark.parametrize("inventory_fails", [False, True])
def test_actual_preparation_requires_complete_inventory_before_capacity_or_fetch(tmp_path, inventory_fails):
    script = "set -Eeuo pipefail\n"
    script += f"REQUESTED_HEAD={TARGET}\nEXPECTED_NEW_SHA256={NEW_SHA}\nREPAIR_STATE_DIR=/var/private\n"
    script += 'repair_data() { printf "old\\n"; }\nid() { printf "987\\n"; }\n'
    script += 'context_hook_data() { printf "/var/stage\\n"; }\nverify_repair_production() { :; }\n'
    script += 'repair_guard() { if [[ "$1" == backup-dir ]]; then return; fi; '
    script += '[[ "$*" == "capacity /var/stage /var/private/backups 123" ]] || return 97; printf "capacity-called\\n" >&2; printf "999\\n"; }\n'
    script += 'enumerate_backup_sources() { [[ "$*" == bytes ]] || return 98; '
    script += ('printf "partial\\n"; return 42; ' if inventory_fails else 'printf "123\\n"; ') + '}\n'
    script += 'fetch_repair_source() { printf "fetch-called\\n"; exit 0; }\n'
    script += source_function("prepare_repair_source") + '\nprepare_repair_source\n'
    result = run_bash_lf([bash()], input=script, text=True, capture_output=True, timeout=15)
    assert "command not found" not in result.stderr
    assert (result.returncode == 0) is (not inventory_fails), result.stderr
    assert ("capacity-called" in result.stderr) is (not inventory_fails)
    assert ("fetch-called" in result.stdout) is (not inventory_fails)


@pytest.mark.parametrize("insufficient", [False, True])
def test_real_sqlite_wal_snapshot_is_covered_by_actual_capacity_reservation(tmp_path, capsys, insufficient):
    import sqlite3
    database = tmp_path / "context_models.db"
    connection = sqlite3.connect(database)
    try:
        connection.execute("PRAGMA journal_mode=WAL")
        connection.execute("PRAGMA wal_autocheckpoint=0")
        connection.execute("CREATE TABLE items (payload BLOB)")
        connection.executemany("INSERT INTO items VALUES (zeroblob(1048576))", [()] * 8)
        connection.commit()
        with sqlite3.connect(tmp_path / "snapshot") as destination:
            connection.backup(destination)
        source = source_function("enumerate_backup_sources")
        code = source.split("<<'PY'\n", 1)[1].split("\nPY", 1)[0]
        tree = ast.parse(code)
        tree.body = [node for node in tree.body if not isinstance(node, (ast.Import, ast.ImportFrom))]
        exec(compile(tree, "real-wal-inventory", "exec"), {"os": os, "Path": Path, "stat": stat,
             "sys": SimpleNamespace(argv=["-", str(tmp_path), "bytes"])})
        kib = int(capsys.readouterr().out)
        total = sum(path.stat().st_size for path in tmp_path.glob("context_models.db*"))
        assert kib == (total + 1023) // 1024
        guard = source_function("repair_guard").split("<<'PY'\n", 1)[1].split("\nPY", 1)[0]
        branches = [node for node in ast.walk(ast.parse(guard)) if isinstance(node, ast.If)
                    and isinstance(node.test, ast.BoolOp)
                    and 'action == \'capacity\'' in ast.unparse(node.test)]
        assert len(branches) == 1
        class DestinationPath(PurePosixPath):
            def lstat(self): return SimpleNamespace(st_mode=stat.S_IFDIR | 0o700, st_uid=0, st_dev=1)
        def need(condition, message):
            if not condition: raise SystemExit(message)
        data = {"args": ["/var/stage", "/var/recovery", str(kib)], "Path": DestinationPath,
                "need": need, "re": re, "stat": stat, "os": SimpleNamespace(statvfs=lambda _: SimpleNamespace(
                    f_bavail=1 if insufficient else 2**40, f_frsize=1))}
        body = ast.Module(body=branches[0].body, type_ignores=[])
        if insufficient:
            with pytest.raises(SystemExit, match="insufficient combined"): exec(compile(body, "capacity", "exec"), data)
        else:
            exec(compile(body, "capacity", "exec"), data)
            maximum = int(capsys.readouterr().out)
            assert maximum == kib * 1024 + 67108864
            assert maximum > (tmp_path / "snapshot").stat().st_size
    finally:
        connection.close()


@pytest.mark.parametrize("inventory", ["123", "0", "partial", "123\n"])
def test_complete_guard_capacity_program_resolves_its_own_imports(tmp_path, capsys, inventory):
    import builtins
    source = source_function("repair_guard")
    program = source.split("<<'PY'\n", 1)[1].split("\nPY", 1)[0]
    for name in ("stage", "recovery", "restore"):
        (tmp_path / name).mkdir()
    class IsolatedPath(type(Path())):
        def lstat(self):
            assert tmp_path in self.parents, "guard escaped isolated capacity paths"
            info = super().lstat()
            values = {name: getattr(info, name) for name in dir(info) if name.startswith("st_")}
            values["st_uid"] = 0  # Unit principal boundary only; real directories.
            return SimpleNamespace(**values)
    def isolated_path(value):
        return IsolatedPath(tmp_path / "restore" if str(value) == "/var/tmp" else value)
    def statvfs(path):
        assert tmp_path in Path(path).parents, "guard escaped isolated capacity mounts"
        return SimpleNamespace(f_bavail=2**40, f_frsize=1)
    isolated_os = SimpleNamespace(**{**vars(os), "geteuid": lambda: 0, "statvfs": statvfs})
    isolated_sys = SimpleNamespace(argv=["-", "capacity", str(tmp_path / "stage"),
                                         str(tmp_path / "recovery"), inventory])
    real_import = builtins.__import__
    def isolated_import(name, *args, **kwargs):
        if name == "os": return isolated_os
        if name == "sys": return isolated_sys
        if name == "pathlib": return SimpleNamespace(Path=isolated_path)
        if name == "pwd": return SimpleNamespace(getpwnam=lambda _: SimpleNamespace(pw_uid=997, pw_gid=987))
        return real_import(name, *args, **kwargs)
    # Execute the FULL unmodified program, with no injected algorithm globals
    # (especially no re). Only process arguments and platform/DAC paths vary.
    namespace = {"__builtins__": {**vars(builtins), "__import__": isolated_import}}
    if inventory == "123":
        exec(compile(program, "complete-repair-guard", "exec"), namespace)
        assert capsys.readouterr().out.strip() == str(123 * 1024 + 67108864)
    else:
        with pytest.raises(SystemExit, match="no database capacity inventory"):
            exec(compile(program, "complete-repair-guard", "exec"), namespace)
        assert capsys.readouterr().out == ""


@pytest.mark.parametrize("defect", [None, "in_progress", "foreign_target", "app_head"])
def test_actual_production_verifier_distinguishes_migration_target_from_app_head(defect):
    import sys
    marker = {"previous_head": "82101d33e0a06cd48867d06ebf28aa193a04225c",
              "status": "in_progress" if defect == "in_progress" else "complete",
              "target_head": TARGET if defect == "foreign_target" else PRODUCTION_MARKER_TARGET}
    script = "set -Eeuo pipefail\nPATH=/usr/bin:/bin\n"
    for name, value in {"EXPECTED_PRODUCTION_HEAD": PRODUCTION_HEAD,
        "ACTUAL_HEAD": TARGET if defect == "app_head" else PRODUCTION_HEAD,
        "APP_DIR": "/opt/betboy/app", "LEDGER_MIGRATION_MARKER": "/etc/betboy/challenge-ledger-v2-migrated.json",
        "STAGE_DIR": "/var/private-stage", "MARKER_STATE": json.dumps(marker)}.items():
        script += f"{name}={shlex.quote(value)}\n"
    script += 'die() { printf "%s\\n" "$*" >&2; exit 1; }\nverify_root_owned_file() { :; }\n'
    script += 'git_betboy() { [[ "$*" == "rev-parse HEAD" ]] || return 99; printf "%s\\n" "$ACTUAL_HEAD"; }\n'
    script += 'sha256sum() { [[ "$*" == /usr/local/libexec/betboy-challenge-migration-marker.py ]] || return 99; printf "f22065efc2f321e4eaff20d9d8d006332ffe3a99c26931fc329dab7b8d62458b  helper\\n"; }\n'
    script += '/usr/bin/python3() { if [[ "$2" == - ]]; then '
    # Windows Python emits CRLF; normalize only this test transport to Bash.
    script += shlex.quote(Path(sys.executable).as_posix()) + ' "$@" | tr -d "\\r"; else '
    script += '[[ "$*" == "-I -B /usr/local/libexec/betboy-challenge-migration-marker.py --marker $LEDGER_MIGRATION_MARKER --application-root $APP_DIR status" ]] || return 99; '
    script += 'printf "%s\\n" "$MARKER_STATE"; fi; }\n'
    script += 'repair_guard() { [[ "$*" == "continuity $EXPECTED_PRODUCTION_HEAD $STAGE_DIR/production-identity.json" ]] || return 99; printf "continuity-called\\n"; }\n'
    script += source_function("parse_marker_state") + source_function("verify_repair_production")
    script += '\nverify_repair_production\nprintf "production-accepted\\n"\n'
    result = run_bash_lf([bash()], input=script, text=True, capture_output=True, timeout=15)
    assert "command not found" not in result.stderr, result.stderr
    assert (result.returncode == 0) is (defect is None), result.stderr
    assert ("production-accepted" in result.stdout) is (defect is None)
    assert ("continuity-called" in result.stdout) is (defect is None)


def full_continuity_guard_fixture(tmp_path, marker_raw, *, synthetic_marker_pin=False):
    """Whole guard, real file IO; reuse explicit unit Unix-metadata boundary."""
    import builtins
    data, target, _, state, _ = transaction_fixture(tmp_path)
    state.mkdir()
    for directory in ("opt/betboy/app", "usr/local", "etc/betboy"):
        (tmp_path / directory).mkdir(parents=True, exist_ok=True)
    marker = tmp_path / "etc/betboy/challenge-ledger-v2-migrated.json"
    marker.write_bytes(marker_raw)
    (marker.parent / "challenge-ledger-hmac.key").write_bytes(b"test-only-key")
    (marker.parent / "betboy.env").write_bytes(b"TEST_ONLY=1\n")
    def physical(path):
        path = PurePosixPath(path)
        if path == PurePosixPath("/usr/local/sbin/betboy-update"): return target
        if path == PurePosixPath("/usr/local/sbin"): return target.parent
        if path == PurePosixPath("/var/private"): return state
        if path == PurePosixPath("/var"): return tmp_path
        if path == PurePosixPath("/var/private/production.json"): return state / "production.json"
        return tmp_path.joinpath(*path.parts[1:])
    class VirtualPath(PurePosixPath):
        def lstat(self):
            info = data["Path"](physical(self)).lstat()
            values = vars(info).copy()
            if str(self) in {"/opt/betboy", "/opt/betboy/app"}:
                values.update(st_uid=997, st_gid=987, st_mode=stat.S_IFDIR | 0o750)
            return SimpleNamespace(**values)
    isolated_os = SimpleNamespace(**vars(data["os"]))
    isolated_os.open = lambda path, *args: data["os"].open(physical(path), *args)
    isolated_os.path = SimpleNamespace(lexists=lambda path: os.path.lexists(physical(path)))
    imports = {"os": isolated_os, "pathlib": SimpleNamespace(Path=VirtualPath),
        "pwd": SimpleNamespace(getpwnam=lambda _: SimpleNamespace(pw_uid=997, pw_gid=987))}
    real_import = builtins.__import__
    def isolated_import(name, *args, **kwargs):
        return imports[name] if name in imports else real_import(name, *args, **kwargs)
    program = source_function("repair_guard").split("<<'PY'\n", 1)[1].split("\nPY", 1)[0]
    tree = ast.parse(program)
    # Explicit fixture pins only: keep ALL imports, functions, digest algorithms
    # and control flow intact. The real 72-ledger marker is never committed.
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and node.value == PRODUCTION_OLD_SHA:
            node.value = hashlib.sha256(OLD).hexdigest()
        if synthetic_marker_pin and isinstance(node, ast.Assign) and any(
                isinstance(target, ast.Name) and target.id == "EXPECTED_MARKER_SHA" for target in node.targets):
            assert isinstance(node.value, ast.Constant) and node.value.value == PRODUCTION_MARKER_SHA
            node.value.value = hashlib.sha256(marker_raw).hexdigest()
    def run(head=PRODUCTION_HEAD):
        imports["sys"] = SimpleNamespace(argv=["-", "continuity", head, "/var/private/production.json"])
        exec(compile(tree, "full-continuity-guard", "exec"),
             {"__builtins__": {**vars(builtins), "__import__": isolated_import}})
    return run, marker, state / "production.json"


def test_guard_preserves_exact_independent_production_pins():
    program = source_function("repair_guard").split("<<'PY'\n", 1)[1].split("\nPY", 1)[0]
    tree = ast.parse(program)
    pins = {node.targets[0].id: node.value.value for node in tree.body if isinstance(node, ast.Assign)
            and isinstance(node.targets[0], ast.Name) and isinstance(node.value, ast.Constant)}
    assert pins["EXPECTED_MARKER_SHA"] == PRODUCTION_MARKER_SHA
    assert pins["EXPECTED_MARKER_TARGET"] == PRODUCTION_MARKER_TARGET
    assert PRODUCTION_HEAD in [node.value for node in ast.walk(tree) if isinstance(node, ast.Constant)]


@pytest.mark.parametrize("defect", [None, "in_progress", "target", "root", "bytes", "changed", "app_head",
    "empty_environment", "empty_key", "empty_marker", "empty_updater"])
def test_full_guard_accepts_only_exact_historical_complete_marker(tmp_path, defect):
    payload = {"application_root": "/opt/betboy/app", "contract_version": 1,
        "completed_at": "2026-08-25T18:25:23.000000+00:00", "mode": "legacy-v0", "status": "complete",
        "previous_head": "82101d33e0a06cd48867d06ebf28aa193a04225c",
        "previous_writer_blob": "f96d8b6c340c184e90d644cc310efebf963de1ad", "target_head": PRODUCTION_MARKER_TARGET,
        "migration_receipt": {"contract_version": 1, "mode": "legacy-v0", "database_count": 1,
            "databases": [{"path": "synthetic.db", "source": "v0", "checkpoint_mac": "a" * 64}]}}
    raw = (json.dumps(payload, sort_keys=True, separators=(",", ":")) + "\n").encode()
    run, marker, proof = full_continuity_guard_fixture(tmp_path, raw, synthetic_marker_pin=True)
    empty_paths = {"empty_environment": marker.parent / "betboy.env",
                   "empty_key": marker.parent / "challenge-ledger-hmac.key",
                   "empty_marker": marker, "empty_updater": tmp_path / "sbin/betboy-update"}
    if defect in empty_paths:
        empty_paths[defect].write_bytes(b"")
    if defect in (None, "changed", "empty_environment"):
        run()
        first = proof.read_bytes()
        if defect in (None, "empty_environment"):
            run()
            assert proof.read_bytes() == first
            assert json.loads(first)["marker"]["sha256"] == hashlib.sha256(raw).hexdigest()
            if defect == "empty_environment":
                assert json.loads(first)["environment"]["sha256"] == hashlib.sha256(b"").hexdigest()
            return
    if defect in {"in_progress", "target", "root"}:
        key, value = {"in_progress": ("status", "in_progress"), "target": ("target_head", PRODUCTION_HEAD),
                      "root": ("application_root", "/different/app")}[defect]
        payload[key] = value
        marker.write_bytes(json.dumps(payload).encode())
    elif defect in {"bytes", "changed"}:
        marker.write_bytes(raw + b"\n")
    with pytest.raises(SystemExit):
        run(TARGET if defect == "app_head" else PRODUCTION_HEAD)
    assert (proof.read_bytes() == first) if defect == "changed" else not proof.exists()


def test_exact_two_argument_request_has_no_caller_remote_or_target_path():
    data = repair_namespace()
    assert data["parse_request"]([TARGET, NEW_SHA]) == (TARGET, NEW_SHA)


@pytest.mark.parametrize("arguments", [[], [TARGET], [TARGET, NEW_SHA, REMOTE],
    [TARGET[:39], NEW_SHA], [TARGET + "0", NEW_SHA], ["g" * 40, NEW_SHA],
    [TARGET, "f" * 63], [TARGET, "g" * 64], [TARGET, NEW_SHA + "\n"],
    [TARGET + "\n", NEW_SHA], ["--help", NEW_SHA], [TARGET, "/tmp/updater"]])
def test_malformed_or_extra_request_is_rejected(arguments):
    data = repair_namespace()
    with pytest.raises((ValueError, SystemExit)):
        data["parse_request"](arguments)


def test_all_preflight_gates_precede_the_single_installer_action(tmp_path):
    result, events = run_ordering(tmp_path)
    assert result.returncode == 0, result.stderr
    assert events == ["verify_repair_invocation", "acquire_deploy_lock", "prepare_repair_source",
        "verify_repair_backup", "verify_repair_context", "install_repair_updater"]


@pytest.mark.parametrize("gate", ["verify_repair_invocation", "acquire_deploy_lock",
    "prepare_repair_source", "verify_repair_backup", "verify_repair_context"])
def test_failed_invocation_lock_fetch_backup_restore_or_d4_never_replaces(tmp_path, gate):
    result, events = run_ordering(tmp_path, fail=gate)
    assert result.returncode != 0
    assert events[-1] == gate
    assert "install_repair_updater" not in events
    assert not any(event.startswith("FORBIDDEN") for event in events)


def test_exact_new_bytes_are_installed_and_old_copy_is_independent(tmp_path):
    data, target, candidate, state, operations = transaction_fixture(tmp_path)
    data["install_updater"](TARGET, NEW_SHA)
    assert target.read_bytes() == NEW
    assert target.stat().st_nlink == 1
    assert candidate.read_bytes() == NEW
    old_copies = [path for path in state.rglob("*") if path.is_file() and path.read_bytes() == OLD]
    assert len(old_copies) == 1
    assert old_copies[0].stat().st_nlink == 1
    assert old_copies[0].stat().st_ino != target.stat().st_ino
    assert "fsync" in operations and "parent_fsync" in operations


@pytest.mark.parametrize("current", [THIRD, NEW])
def test_unknown_or_unjournaled_new_installed_bytes_are_preserved(tmp_path, current):
    data, target, _, _, _ = transaction_fixture(tmp_path)
    target.write_bytes(current)
    with pytest.raises((ValueError, RuntimeError, SystemExit)):
        data["install_updater"](TARGET, NEW_SHA)
    assert target.read_bytes() == current


def test_fetched_candidate_digest_must_equal_reviewed_new_sha(tmp_path):
    data, target, candidate, _, _ = transaction_fixture(tmp_path)
    candidate.write_bytes(THIRD)
    with pytest.raises((ValueError, RuntimeError, SystemExit)):
        data["install_updater"](TARGET, NEW_SHA)
    assert target.read_bytes() == OLD


@pytest.mark.parametrize("failure", ["fsync", "before_replace", "after_replace", "parent_fsync"])
def test_operational_failure_preserves_or_restores_exact_old_bytes(tmp_path, failure):
    data, target, _, _, operations = transaction_fixture(tmp_path, failure=failure)
    with pytest.raises((OSError, ValueError, RuntimeError, SystemExit)):
        data["install_updater"](TARGET, NEW_SHA)
    assert failure in operations
    assert target.read_bytes() == OLD
    assert target.stat().st_nlink == 1


def test_crash_after_replace_has_durable_recoverable_old_copy(tmp_path):
    data, target, _, _, _ = transaction_fixture(tmp_path, failure="after_replace", crash=True)
    with pytest.raises(Interrupted):
        data["install_updater"](TARGET, NEW_SHA)
    assert target.read_bytes() == NEW
    data = restart_transaction(data)
    data["recover_updater"](TARGET, NEW_SHA)
    assert target.read_bytes() == OLD
    data = restart_transaction(data)
    data["recover_updater"](TARGET, NEW_SHA)
    assert target.read_bytes() == OLD
    assert target.stat().st_nlink == 1


def test_recovery_never_overwrites_external_third_hash(tmp_path):
    data, target, _, _, _ = transaction_fixture(tmp_path, failure="after_replace", crash=True)
    with pytest.raises(Interrupted):
        data["install_updater"](TARGET, NEW_SHA)
    target.write_bytes(THIRD)
    data = restart_transaction(data)
    with pytest.raises((ValueError, RuntimeError, SystemExit)):
        data["recover_updater"](TARGET, NEW_SHA)
    assert target.read_bytes() == THIRD


def test_completed_same_request_is_idempotent_without_another_exchange(tmp_path):
    data, target, _, _, operations = transaction_fixture(tmp_path)
    data["install_updater"](TARGET, NEW_SHA)
    exchanges = operations.count("after_replace")
    data = restart_transaction(data)
    data["install_updater"](TARGET, NEW_SHA)
    assert target.read_bytes() == NEW
    assert operations.count("after_replace") == exchanges == 1


def test_recovery_cannot_rebind_the_journal_to_another_release(tmp_path):
    data, target, _, _, _ = transaction_fixture(tmp_path, failure="after_replace", crash=True)
    with pytest.raises(Interrupted):
        data["install_updater"](TARGET, NEW_SHA)
    data = restart_transaction(data)
    with pytest.raises((ValueError, RuntimeError, SystemExit)):
        data["recover_updater"]("f" * 40, NEW_SHA)
    assert target.read_bytes() == NEW


def test_hardlinked_installed_updater_is_rejected_without_changing_either_name(tmp_path):
    data, target, _, _, _ = transaction_fixture(tmp_path)
    alias = target.parent / "external-link"
    os.link(target, alias)
    assert target.stat().st_nlink == 2
    with pytest.raises((ValueError, RuntimeError, SystemExit)):
        data["install_updater"](TARGET, NEW_SHA)
    assert target.read_bytes() == alias.read_bytes() == OLD


def test_missing_installed_updater_is_not_treated_as_a_first_install(tmp_path):
    data, target, _, _, _ = transaction_fixture(tmp_path)
    target.unlink()
    with pytest.raises((OSError, ValueError, RuntimeError, SystemExit)):
        data["install_updater"](TARGET, NEW_SHA)
    assert not target.exists()


def test_corrupted_old_copy_cannot_be_used_as_rollback_authority(tmp_path):
    data, target, _, state, _ = transaction_fixture(tmp_path, failure="after_replace", crash=True)
    with pytest.raises(Interrupted):
        data["install_updater"](TARGET, NEW_SHA)
    old_copies = [path for path in state.rglob("*") if path.is_file() and path.read_bytes() == OLD]
    assert len(old_copies) == 1
    old_copies[0].write_bytes(THIRD)
    data = restart_transaction(data)
    with pytest.raises((ValueError, RuntimeError, SystemExit)):
        data["recover_updater"](TARGET, NEW_SHA)
    assert target.read_bytes() == NEW


def test_corrupted_durable_journal_cannot_be_recreated_as_success(tmp_path):
    data, target, _, state, _ = transaction_fixture(tmp_path, failure="after_replace", crash=True)
    with pytest.raises(Interrupted):
        data["install_updater"](TARGET, NEW_SHA)
    journals = list(state.glob("*.json"))
    assert journals, "an on-disk journal must precede the first replacement"
    for journal in journals:
        journal.write_bytes(b"{invalid-journal")
    data = restart_transaction(data)
    with pytest.raises((ValueError, RuntimeError, SystemExit)):
        data["recover_updater"](TARGET, NEW_SHA)
    assert target.read_bytes() == NEW


@pytest.mark.parametrize("payload", [OLD, NEW])
def test_recovery_rejects_external_same_hash_different_inode(tmp_path, payload):
    data, target, _, _, _ = transaction_fixture(tmp_path, failure="after_replace", crash=True)
    with pytest.raises(Interrupted):
        data["install_updater"](TARGET, NEW_SHA)
    external = target.parent / "external"
    external.write_bytes(payload)
    os.replace(external, target)
    data = restart_transaction(data)
    with pytest.raises((ValueError, RuntimeError, SystemExit)):
        data["recover_updater"](TARGET, NEW_SHA)
    assert target.read_bytes() == payload


def test_unknown_journal_phase_is_preserved_and_never_authorizes_exchange(tmp_path):
    data, target, _, state, _ = transaction_fixture(tmp_path, failure="after_replace", crash=True)
    with pytest.raises(Interrupted):
        data["install_updater"](TARGET, NEW_SHA)
    journal = state / "transaction.json"
    value = json.loads(journal.read_text())
    value["phase"] = "operator-approved-whatever"
    journal.write_text(json.dumps(value))
    data = restart_transaction(data)
    with pytest.raises((ValueError, RuntimeError, SystemExit)):
        data["recover_updater"](TARGET, NEW_SHA)
    assert target.read_bytes() == NEW
    assert json.loads(journal.read_text())["phase"] == "operator-approved-whatever"


def test_every_fsync_failure_including_completion_publication_rolls_back(tmp_path):
    control = tmp_path / "control"
    control.mkdir()
    data, _, _, _, operations = transaction_fixture(control)
    data["install_updater"](TARGET, NEW_SHA)
    for index in range(1, operations.count("fsync") + 1):
        case = tmp_path / f"fsync-{index}"
        case.mkdir()
        data, target, _, _, _ = transaction_fixture(case, failure=("fsync", index))
        with pytest.raises((OSError, ValueError, RuntimeError, SystemExit)):
            data["install_updater"](TARGET, NEW_SHA)
        assert target.read_bytes() == OLD, f"fsync #{index} left replacement installed"
        assert target.stat().st_nlink == 1


def test_existing_private_state_entry_parent_is_fsynced_before_first_exchange(tmp_path):
    data, target, _, state, operations = transaction_fixture(tmp_path)
    state.mkdir()
    data["install_updater"](TARGET, NEW_SHA)
    before_exchange = operations[:operations.index("before_replace")]
    assert ("fsync_path", str(state.parent)) in before_exchange
    assert ("fsync_path", str(state)) in before_exchange
    assert target.read_bytes() == NEW


SHARED_FUNCTIONS = (
    "acquire_deploy_lock", "as_betboy", "root_git", "git_betboy", "trusted_file",
    "target_payload_file", "verify_root_owned_file", "parse_marker_state",
    "create_trusted_manifests", "context_hook_data", "context_hook_command",
    "verification_launcher_source", "configure_context_phase", "prepare_verification_launcher",
    "verify_backup_archive", "capture_root_verifier",
    "produce_update_backup", "enumerate_backup_sources",
)


def test_frozen_reviewed_preflight_algorithms_are_copied_without_drift():
    # Deliberate supply-chain parity gate, not a substitute for behavior tests.
    updater = ROOT / "deploy/update_server.sh"
    raw = updater.read_bytes().replace(b"\r\n", b"\n")
    # Approved commit 557412c added the requirements.lock guard to this one
    # function (also covered by the executable dependency guard test). Preserve
    # every older byte pin by undoing only that exact reviewed replacement.
    lock_guard = br'''prepare_dependencies() {
    local previous_blob
    local target_blob

    previous_blob=$(root_git -C "${TRUSTED_TREE}" \
        rev-parse "${PREVIOUS_HEAD}:requirements.txt")
    target_blob=$(root_git -C "${TRUSTED_TREE}" rev-parse "${TARGET_HEAD}:requirements.txt")
    if [[ "${previous_blob}" != "${target_blob}" ]]; then
        die "requirements.txt changed; use the separately reviewed venv-migration runbook."
    fi

    # The lock pins the transitive set; a changed pin is a dependency change too.
    # A missing lock on either side compares as empty, so it only matters once added.
    previous_blob=$(root_git -C "${TRUSTED_TREE}" \
        rev-parse --verify --quiet "${PREVIOUS_HEAD}:requirements.lock" || true)
    target_blob=$(root_git -C "${TRUSTED_TREE}" \
        rev-parse --verify --quiet "${TARGET_HEAD}:requirements.lock" || true)
    if [[ "${previous_blob}" != "${target_blob}" ]]; then
        die "requirements.lock changed; use the separately reviewed venv-migration runbook."
    fi
    log "requirements.txt unchanged; skipping pip completely."
}
'''
    unlocked_guard = br'''prepare_dependencies() {
    local previous_blob
    local target_blob

    previous_blob=$(root_git -C "${TRUSTED_TREE}" \
        rev-parse "${PREVIOUS_HEAD}:requirements.txt")
    target_blob=$(root_git -C "${TRUSTED_TREE}" rev-parse "${TARGET_HEAD}:requirements.txt")
    if [[ "${previous_blob}" == "${target_blob}" ]]; then
        log "requirements.txt unchanged; skipping pip completely."
        return
    fi

    die "requirements.txt changed; use the separately reviewed venv-migration runbook."
}
'''
    assert raw.count(lock_guard) == 1 and unlocked_guard not in raw
    raw = raw.replace(lock_guard, unlocked_guard)
    # Encode literal SQLite path characters in the two read-only archive URIs.
    # Reconstruct the exact predecessor, including its original byte pin.
    uri_helper = b"93c30218be218a64221723f2efede35f2f5f54b89b4d5e0ab3a19b6dc3a9eb26"
    old_uri_helper = b"3ded868c0469dd42829e445b3617d92b8f841f03bb6446a8003007d1a11f0503"
    assert raw.count(uri_helper) == 1 and old_uri_helper not in raw
    raw = raw.replace(uri_helper, old_uri_helper)
    # The 96-market addition changes only the helper's exact byte pin. Keep
    # the 95-market predecessor and all older preflight pins frozen below.
    current_helper = b"3ded868c0469dd42829e445b3617d92b8f841f03bb6446a8003007d1a11f0503"
    reviewed_helper = b"a520cef52a31a165c116175e22e288b3dadc5a05b618ed0caa655c9bfac80bcc"
    assert raw.count(current_helper) == 1 and reviewed_helper not in raw
    raw = raw.replace(current_helper, reviewed_helper)
    # The reviewed additive 95-market helper changes only this exact child
    # byte pin. Reconstruct its 90-market predecessor before every frozen
    # updater/algorithm hash assertion below; do not rehash those contracts.
    reviewed_helper = b"a520cef52a31a165c116175e22e288b3dadc5a05b618ed0caa655c9bfac80bcc"
    previous_helper = b"6a58f24766d84624c13c4a0fa1b4a01de0318aaa9899f9361550029e49cbe0dd"
    assert raw.count(reviewed_helper) == 1 and previous_helper not in raw
    raw = raw.replace(reviewed_helper, previous_helper)
    # 26.12.2026: undo only the exact live statistics inventory and pins.
    # Keep the preflight algorithms and all earlier byte checks frozen.
    for addition in (
        b"    betboy-live-stats.timer\n",
        b"    betboy-live-stats.service\n",
        b'        "deploy/systemd/betboy-live-stats.service",\n',
        b"        deploy/systemd/betboy-live-stats.service) printf '%s\\n' ec614f27eed4f714d117b257b9b382908815eb147e81ed18b8bddc1053c80237 ;;\n",
        b"        deploy/systemd/betboy-live-stats.timer) printf '%s\\n' 5ab4d42d74c83f1a58e62b3ef462a4ce331d0f8ceeb2fe14c2c5207d731152a3 ;;\n",
    ):
        assert raw.count(addition) == 1
        raw = raw.replace(addition, b"")
    # Owner 25.10.2026 (Gesamtaudit D5, docs/audits/2026-10-25-betrieb-massnahme-3.md):
    # the failure alert (helper, template, separate pin) and the timer catch-up
    # change only unit byte pins and add installs. Reconstruct the reviewed
    # predecessor first; every preflight algorithm below stays frozen.
    for new_pin, old_pin in (
        (b'caa7bc2d4240c82485a6e7913e7fdffb1747987de93e18180e9298a2fb69bc37', b'90d5047df1ef96e6a4bc9d2a3e888ca6c14d64d62c3526470a64d088788145b8'),
        (b'797abe0db97912ffefbeaa4d804cd8323573ae8ea88b8a4fd60798c3e603aa0b', b'1df7e7c001c093c211ce03ae3c0ac57ce8030f9c3da008e1ee04e431ca9cfd8b'),
        (b'09da4e166e6c5198ab014212353a8e0dc393750f09f1f46af723a9ae0f50a77c', b'd436a79258ab1aa4a4dd31697f9fb7cdb9d93b64d8a58b66c0b98f2cd3921832'),
        (b'd4996811605d08de78ee6a92bda70fab2425663a7518d14ba15571fe27fa65f9', b'0e9bf4d73bc8db2b2dee201b116d63f86c0dcd953a5458e0f6c8ea00df33a149'),
        (b'9e88e88a1c500761e28433813bf416512807704794a8633de1290f6df3560a93', b'025139c5a3d487a480d35e62487e14c07523d78a514d7364229c7bf93d5c912d'),
        (b'2b73bf052b4a40cde50112f4b104aedf01d20c857ca9444b52957a938d7535e0', b'362b23c11d16489403002b079190591f65324214dbd1943bf714d5773771d188'),
        (b'7d87366b633b229322bfcdfa7ff8ca8cd4180ed4359ac97cea94fd69006d354a', b'8f0239135e214f1ffe2cdf1adeda62d2852b5a9ff36ebdf5a1d347850cbef146'),
        (b'4fd3d5d9261ad02028038720a26ce5e0ab5c2633d7a44b84112f5504c111ba8b', b'ccab53f62d2683b8cc2290362ff901c8b10f2c14905f436e0b21fa25bb1ee287'),
        (b'c12feb792108058493780e84050f0455440103a9aaeb9f220f1e0db2502a71df', b'e0f268684dbe3c850afbf1ca9f55fc41a9a5e6815ba7d86b6c49b0988ba5e0d7'),
        (b'40ff275dc73265f36515399e79edaec89169c5df4efd34672144155ee0b4199b', b'1fa5808a0b659477285a35bdb2f348539b5620cacc148cd9b53266e55fb9c839'),
    ):
        assert raw.count(new_pin) == 1 and old_pin not in raw
        raw = raw.replace(new_pin, old_pin)
    for addition in (
        b'readonly TRUSTED_ALERT_HELPER=/usr/local/libexec/betboy-alert.py\n',
        b'expected_alert_unit_sha256() {\n    printf \'%s\\n\' 1cc83e0a58aca15e80edee3703451ffdd1f1efcee77233eb6867af5b50703e84\n}\n\nvalidate_trusted_alert_unit() {\n    local path\n    local actual\n    path=$(trusted_file deploy/systemd/templates/betboy-alert@.service)\n    actual=$(sha256sum -- "${path}" | awk \'{print $1}\')\n    [[ "${actual}" == "$(expected_alert_unit_sha256)" ]] \\\n        || die "Alert unit template differs from its reviewed byte allowlist."\n}\n\n',
        b'    trusted_file scripts/betboy_alert.py >/dev/null\n    trusted_file deploy/systemd/templates/betboy-alert@.service >/dev/null\n    validate_trusted_alert_unit\n',
        b'    install_root_file_atomic \\\n        "$(trusted_file scripts/betboy_alert.py)" \\\n        "${TRUSTED_ALERT_HELPER}" 0755 root root\n    install_root_file_atomic \\\n        "$(trusted_file deploy/systemd/templates/betboy-alert@.service)" \\\n        /etc/systemd/system/betboy-alert@.service 0644 root root\n',
    ):
        assert raw.count(addition) == 1
        raw = raw.replace(addition, b"")
    # Keep the historical repair installer and all of its algorithm/helper
    # pins frozen. Reconstruct only the explicitly reviewed quotes addition
    # (aab9fb2) and exact inventory repair; behavioral coverage lives in the
    # context-hook tests. Any unrelated updater change still breaks this pin.
    for addition in (
        b"    betboy-quotes.timer\n",
        b"    betboy-quotes.service\n",
        b"        deploy/systemd/betboy-quotes.service) printf '%s\\n' 025139c5a3d487a480d35e62487e14c07523d78a514d7364229c7bf93d5c912d ;;\n",
        b"        deploy/systemd/betboy-quotes.timer) printf '%s\\n' 362b23c11d16489403002b079190591f65324214dbd1943bf714d5773771d188 ;;\n",
    ):
        assert raw.count(addition) == 1
        raw = raw.replace(addition, b"")
    reviewed_inventory = b'''    expected_units = {
        "deploy/systemd/betboy-app.service",
        "deploy/systemd/betboy-wettfinder.service",
        "deploy/systemd/betboy-quotes.service",
        "deploy/systemd/betboy-football-shadow.service",
        "deploy/systemd/betboy-tennis.service",
        "deploy/systemd/betboy-esports.service",
        "deploy/systemd/betboy-redcard-settlement.service",
        "deploy/systemd/betboy-redcard-history.service",
    }
    for tree, files in ((Path(target), targets), (Path(previous), predecessors)):
        units = {n for n in files if n.startswith("deploy/systemd/betboy-") and n.endswith(".service") and not n.endswith("betboy-backup.service")}
        need(units == expected_units, "unexpected runtime service inventory")
        for unit in sorted(units):
'''
    frozen_inventory = b'''    for tree, files in ((Path(target), targets), (Path(previous), predecessors)):
        units = [n for n in files if n.startswith("deploy/systemd/betboy-") and n.endswith(".service") and not n.endswith("betboy-backup.service")]
        need(len(units) == 7, "unexpected runtime service inventory")
        for unit in units:
'''
    assert raw.count(reviewed_inventory) == 1
    raw = raw.replace(reviewed_inventory, frozen_inventory)
    reviewed_timer_log = b'log "Stopping all ${#BETBOY_TIMERS[@]} BetBoy timers."'
    assert raw.count(reviewed_timer_log) == 1
    raw = raw.replace(reviewed_timer_log, b'log "Stopping all seven BetBoy timers."')
    assert hashlib.sha256(raw).hexdigest() == \
        "2c29dbdd628da306ee22fbb3c6091f974169a95fcb598d6fff04f4ccdb00b5f5"
    # The reviewed 60-minute worker unit changes exactly one byte allowlist
    # entry. Reconstruct the approved predecessor to keep every algorithm pin.
    old_unit = b"698cbda1b157603f735e079c9f30b25bdfb1d78b74d693b8a05036b811d36d1b"
    new_unit = b"e0f268684dbe3c850afbf1ca9f55fc41a9a5e6815ba7d86b6c49b0988ba5e0d7"
    assert raw.count(new_unit) == 1 and old_unit not in raw
    predecessor = raw.replace(new_unit, old_unit)
    assert hashlib.sha256(predecessor).hexdigest() == \
        "f07e296440ad1131405df39a6cfa69242b6f00f5aa864ded14f5a98d1e1da64f"
    # The approved operational check replaces historical replay at deployment.
    # Backup/actual restore and its independently reviewed helper stay pinned.
    # The later reviewed changes to this script only refreshed six timer
    # byte pins. Reconstruct the helper-pin predecessor under those pins;
    # all preflight algorithms and the supply-chain boundary remain frozen.
    old_helper = b"65f28869e773fcaa5bcc186648f440e1f764ffafa656b92211180eb857f09646"
    new_helper = b"6a58f24766d84624c13c4a0fa1b4a01de0318aaa9899f9361550029e49cbe0dd"
    helper = (ROOT / "scripts/backup_runtime_databases.py").read_bytes().replace(b"\r\n", b"\n")
    assert hashlib.sha256(helper).hexdigest().encode("ascii") == uri_helper
    for name in (b"source", b"restored"):
        encoded = name + b'.resolve().as_uri() + "?mode=ro"'
        previous_uri = b'f"file:{' + name + b'.resolve().as_posix()}?mode=ro"'
        assert helper.count(encoded) == 1 and previous_uri not in helper
        helper = helper.replace(encoded, previous_uri)
    assert hashlib.sha256(helper).hexdigest().encode("ascii") == current_helper
    additive_definition = b'        "TOTAL_RANGE_2_3": ("total_range", None, None, 2, 3),\n'
    assert helper.count(additive_definition) == 1
    assert hashlib.sha256(helper.replace(additive_definition, b"")).hexdigest().encode("ascii") == reviewed_helper
    assert raw.count(new_helper) == 1 and old_helper not in raw
    assert hashlib.sha256(predecessor.replace(new_helper, old_helper)).hexdigest() == \
        "e760e30c1469232ff9c8634ed023b60fdbb2342792db3c1f86a902a657933065"
    assert b'"--sealed-file", "--deployment-check", "--database"' in raw
    assert b'value["historical_analysis_verified"] is False' in raw
    for name in SHARED_FUNCTIONS:
        assert source_function(name) == source_function(name, updater, source=raw.decode("utf-8")).replace(
            new_helper.decode("ascii"), old_helper.decode("ascii")), name


def test_all_embedded_python_programs_compile_without_running_root_code():
    for name in (*SHARED_FUNCTIONS, "repair_data", "repair_guard", "measure_repair_d4"):
        source = source_function(name)
        if "<<'PY'\n" in source:
            start = source.index("<<'PY'\n") + len("<<'PY'\n")
            compile(source[start:source.index("\nPY", start)], name, "exec")


@pytest.mark.parametrize("failure", [None, "download", "commit", "blob"])
def test_real_fetch_gate_requires_exact_remote_tip_and_blob(tmp_path, failure):
    source = tmp_path / "source"
    source.mkdir()
    raw = tmp_path / "remote-blob"
    raw.write_bytes(THIRD if failure == "blob" else NEW)
    fetched = "f" * 40 if failure == "commit" else TARGET
    harness = "set -Eeuo pipefail\nPATH=/usr/bin:/bin\n"
    for name, value in {"STAGE_DIR": tmp_path.as_posix(), "TRUSTED_TREE": source.as_posix(),
        "REPOSITORY_URL": REMOTE, "REQUESTED_HEAD": TARGET, "EXPECTED_NEW_SHA256": NEW_SHA,
        "FETCHED": fetched, "BLOB": raw.as_posix()}.items():
        harness += f"{name}={shlex.quote(value)}\n"
    harness += 'die() { printf "%s\\n" "$*" >&2; exit 1; }\n'
    harness += 'root_git() {\n'
    harness += 'if [[ "$1" == init ]]; then [[ "$*" == "init --quiet $TRUSTED_TREE" ]]; return; fi\n'
    harness += '[[ "$1" == -C && "$2" == "$TRUSTED_TREE" ]] || return 90\nshift 2\n'
    harness += f'if [[ "$1" == fetch ]]; then [[ "$*" == "fetch --quiet --no-tags {REMOTE} refs/heads/main" ]] || return 91; '
    harness += ('return 42; ' if failure == "download" else 'return 0; ') + 'fi\n'
    harness += 'case "$*" in "rev-parse FETCH_HEAD") printf "%s\\n" "$FETCHED";; '
    harness += '"cat-file blob $REQUESTED_HEAD:deploy/update_server.sh") command cat "$BLOB";; *) return 92;; esac\n}\n'
    harness += source_function("fetch_repair_source")
    harness += '\nfetch_repair_source\nprintf "accepted-fetch\\n"\n'
    result = run_bash_lf([bash()], input=harness, text=True, capture_output=True, timeout=15)
    assert "command not found" not in result.stderr, result.stderr
    assert (result.returncode == 0) is (failure is None), result.stderr
    assert ("accepted-fetch" in result.stdout) is (failure is None)


@pytest.mark.skipif(os.name == "nt", reason="real flock needs Linux; Windows gate-order coverage is separate")
def test_real_deploy_flock_rejects_contention_then_releases(tmp_path):
    import fcntl
    lock = tmp_path / "deploy.lock"
    lock.touch()
    script = "set -Eeuo pipefail\nDEPLOY_LOCK=" + shlex.quote(str(lock)) + "\n"
    # Root pathname/principal validation is separately native-reviewed. Here
    # only that boundary is bypassed; the actual Bash FD and flock remain real.
    script += '/usr/bin/python3() { :; }\ndie() { printf "%s\\n" "$*" >&2; exit 1; }\n'
    script += source_function("acquire_deploy_lock") + '\nacquire_deploy_lock\nprintf "lock-acquired\\n"\n'
    with lock.open("rb") as holder:
        fcntl.flock(holder, fcntl.LOCK_EX | fcntl.LOCK_NB)
        result = run_bash_lf([bash()], input=script, text=True, capture_output=True, timeout=15)
        assert result.returncode != 0
        assert "already holds the deploy lock" in result.stderr
        assert "lock-acquired" not in result.stdout
    result = run_bash_lf([bash()], input=script, text=True, capture_output=True, timeout=15)
    assert result.returncode == 0, result.stderr
    assert "lock-acquired" in result.stdout


def measurement_namespace():
    source = source_function("measure_repair_d4")
    start = source.index("<<'PY'\n") + len("<<'PY'\n")
    namespace = {"__name__": "measurement_contract"}
    exec(compile(source[start:source.index("\nPY", start)], "repair-measurement", "exec"), namespace)
    return namespace


def valid_measurement():
    return {"schema": 1, "target_commit": TARGET, "updater_sha256": NEW_SHA,
        "database_sha256": "b" * 64, "report_sha256": "c" * 64, "exit_code": 0,
        "wall_seconds": 120.5, "cpu_seconds": 119.0, "peak_rss_bytes": 350 * 1024**2}


def test_measured_exact_input_within_profile_is_accepted():
    data = measurement_namespace()
    data["accept_measurement"](valid_measurement(), TARGET, NEW_SHA, "b" * 64, "c" * 64)


@pytest.mark.parametrize("field,value", [("peak_rss_bytes", 1024**3), ("wall_seconds", 300.0),
    ("cpu_seconds", 300.0), ("exit_code", -9), ("exit_code", 2), ("peak_rss_bytes", True),
    ("wall_seconds", float("nan")), ("wall_seconds", -1), ("target_commit", "f" * 40),
    ("updater_sha256", "f" * 64), ("database_sha256", "f" * 64),
    ("report_sha256", "f" * 64), ("schema", True)])
def test_missing_foreign_or_overbudget_measurement_never_authorizes_install(field, value):
    data = measurement_namespace()
    evidence = valid_measurement()
    evidence[field] = value
    with pytest.raises((ValueError, RuntimeError, SystemExit)):
        data["accept_measurement"](evidence, TARGET, NEW_SHA, "b" * 64, "c" * 64)


def test_incomplete_measurement_is_not_an_accepted_report():
    data = measurement_namespace()
    with pytest.raises((ValueError, RuntimeError, SystemExit)):
        data["accept_measurement"]({}, TARGET, NEW_SHA, "b" * 64, "c" * 64)


@pytest.mark.parametrize("defect", ["missing", "wrong-target", "wrong-digest", "missing-measurement"])
def test_no_exchange_without_matching_complete_preflight_evidence(tmp_path, defect):
    data, target, _, _, operations = transaction_fixture(tmp_path)
    evidence = Path(data["PREFLIGHT_EVIDENCE"])
    value = json.loads(evidence.read_text())
    if defect == "missing":
        evidence.unlink()
    else:
        if defect == "wrong-target": value["commit"] = "f" * 40
        elif defect == "wrong-digest": value["updater_sha256"] = "f" * 64
        else: del value["records"]["measurement"]
        evidence.write_text(json.dumps(value))
    with pytest.raises((OSError, ValueError, RuntimeError, SystemExit)):
        data["install_updater"](TARGET, NEW_SHA)
    assert target.read_bytes() == OLD
    assert "after_replace" not in operations


def test_repair_backup_wrapper_uses_fresh_online_full_restore_route(tmp_path):
    events = tmp_path / "backup-events"
    harness = "set -Eeuo pipefail\n"
    for name, value in {"RECOVERY_BACKUP_DIR": "/private/backups", "STAGE_DIR": "/var/lib/betboy-context-update.fixture1",
        "REQUESTED_HEAD": TARGET, "EXPECTED_PRODUCTION_HEAD": PRODUCTION_HEAD,
        "EVENTS": events.as_posix()}.items():
        harness += f"{name}={shlex.quote(value)}\n"
    harness += 'produce_update_backup() { printf "%s\\n" "$@" >"$EVENTS"; }\n'
    harness += source_function("verify_repair_backup") + "\nverify_repair_backup\n"
    result = run_bash_lf([bash()], input=harness, text=True, capture_output=True, timeout=15)
    assert result.returncode == 0, result.stderr
    assert events.read_text().splitlines() == ["online",
        "/var/lib/betboy-context-update.fixture1/backup-online-work",
        f"/private/backups/repair-{TARGET}-betboy-context-update.fixture1.zip", PRODUCTION_HEAD]


@pytest.mark.parametrize("failure", [None, "stage", "measure", "finish"])
def test_measured_d4_and_closed_report_both_precede_final_production_recheck(tmp_path, failure):
    events = tmp_path / "d4-events"
    harness = "set -Eeuo pipefail\nCONTEXT_STAGE_DIR=/private/context\nPREFLIGHT_BACKUP=/private/fresh.zip\n"
    harness += f"EVENTS={shlex.quote(events.as_posix())}\n"
    harness += 'die() { printf "%s\\n" "$*" >&2; exit 1; }\n'
    harness += 'context_hook_data() { printf "%s\\n" "$1" >>"$EVENTS"; '
    harness += (f'[[ "$1" != {failure} ]] || return 41; ' if failure in {"stage", "finish"} else '')
    harness += 'if [[ "$1" == stage ]]; then printf "present\\n"; fi; }\n'
    harness += 'measure_repair_d4() { printf "measure\\n" >>"$EVENTS"; '
    harness += ('return 42; ' if failure == "measure" else 'printf "0\\n"; ') + '}\n'
    harness += 'verify_repair_production() { printf "production\\n" >>"$EVENTS"; }\n'
    harness += source_function("verify_repair_context") + "\nverify_repair_context\n"
    result = run_bash_lf([bash()], input=harness, text=True, capture_output=True, timeout=15)
    observed = events.read_text().splitlines()
    assert (result.returncode == 0) is (failure is None), result.stderr
    if failure is None:
        assert observed == ["stage", "measure", "finish", "production"]
    else:
        assert "production" not in observed
