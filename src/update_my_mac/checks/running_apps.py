"""Running apps an update is about to replace, or has replaced underneath them.

An upgrade replaces the bundle, but a running process keeps the old code in
memory and goes on offering an update that is already installed.
"""

import os
import re
import time
from dataclasses import dataclass
from pathlib import Path

from update_my_mac.checks import app_updaters, installed_apps
from update_my_mac.shell_configs import parse_elapsed
from update_my_mac.system import shell

# A bundle written at about the moment the app started is the app being
# launched, not an upgrade underneath it.
TOLERANCE_SECONDS = 60


@dataclass
class StillRunningOld:
    file_stem: str
    bundle: Path
    pid: int
    running_since: float
    written: float
    # The version waiting on disk. What the running process holds is gone
    # from everywhere but its own memory, so nothing can report that one.
    version: str = ""
    display_name: str = ""
    # What the process held when the run began, when that was written down
    # before the updates ran. Empty when nobody looked in time.
    running_version: str = ""

    def __post_init__(self):
        self.display_name = self.display_name or self.file_stem

    def comment(self):
        started = time.strftime("%d %b %H:%M", time.localtime(self.running_since))
        replaced = time.strftime("%d %b %H:%M", time.localtime(self.written))
        return f"running since {started}, replaced {replaced}"

    def title(self):
        known = self.version and self.version != installed_apps.UNKNOWN_VERSION
        if not known:
            return self.display_name
        if self.running_version and self.running_version != self.version:
            return f"{self.display_name}  {self.running_version} → {self.version}"
        return f"{self.display_name}  {self.version}"

    def describe(self):
        return f"{self.title()}:  {self.comment()}"


def snapshot_versions():
    """Returns {bundle: version} of the apps running now, to compare with after the updates."""
    versions = {}
    for _, _, bundle in _other_apps_running():
        version = installed_apps.read_version(bundle)
        if version and version != installed_apps.UNKNOWN_VERSION:
            versions.setdefault(bundle, version)
    return versions


def find(before=None):
    """Returns running apps whose bundle was replaced after they were started.

    `before` is a snapshot_versions() taken before the updates, which says
    which version each process is really running.
    """
    before = before or {}
    now = time.time()
    found = {}
    for pid, seconds, bundle in _other_apps_running():
        try:
            written = bundle.stat().st_mtime
        except OSError:
            continue

        running_since = now - seconds
        if written > running_since + TOLERANCE_SECONDS:
            found.setdefault(
                bundle,
                StillRunningOld(
                    bundle.stem, bundle, pid, running_since, written,
                    installed_apps.read_version(bundle),
                    installed_apps.read_display_name(
                        bundle.stem, app_updaters.read_bundle_info(bundle)
                    ),
                    before.get(bundle, ""),
                ),
            )
    return sorted(found.values(), key=lambda app: app.file_stem)


@dataclass
class RunningApp:
    file_stem: str
    bundle: Path
    pid: int
    version: str = ""
    display_name: str = ""

    def __post_init__(self):
        self.display_name = self.display_name or self.file_stem

    def comment(self):
        return "running"

    def title(self):
        known = self.version and self.version != installed_apps.UNKNOWN_VERSION
        return f"{self.display_name}  {self.version}" if known else self.display_name


def find_named(file_names):
    """Returns the running apps whose bundle has one of these file names, such as Todoist.app."""
    wanted = {name.casefold() for name in file_names}
    if not wanted:
        return []

    found = {}
    for pid, _, bundle in _other_apps_running():
        if bundle.name.casefold() in wanted:
            found.setdefault(
                bundle,
                RunningApp(
                    bundle.stem, bundle, pid, installed_apps.read_version(bundle),
                    installed_apps.read_display_name(bundle.stem, app_updaters.read_bundle_info(bundle)),
                ),
            )
    return sorted(found.values(), key=lambda app: app.file_stem)


def _other_apps_running():
    """Yields (pid, seconds running, bundle) for the apps in the app folders, without the one we run inside."""
    directories = {path.resolve() for path in installed_apps.app_directories()}
    ours = _our_own_ancestors()
    for pid, seconds, command in _processes():
        bundle = _bundle_of(command)
        if bundle is not None and bundle not in ours and bundle.parent in directories:
            yield pid, seconds, bundle


def _our_own_ancestors():
    """Returns the app this tool is running inside."""
    executable = shell.find_executable("ps")
    if executable is None:
        return set()

    ours = set()
    pid = os.getpid()
    for _ in range(8):
        result = shell.run_command([executable, "-o", "ppid=,comm=", "-p", str(pid)], (0,))
        if not result.success or not result.stdout.strip():
            break
        parent, _, command = result.stdout.strip().partition(" ")
        bundle = _bundle_of(command.strip())
        if bundle:
            ours.add(bundle)
        if not parent.isdigit() or int(parent) <= 1:
            break
        pid = int(parent)
    return ours


def _bundle_of(command):
    """Returns the .app a running executable belongs to, if it belongs to one."""
    match = re.match(r"(.*?\.app)/Contents/MacOS/", command)
    return Path(match.group(1)) if match else None


def _processes():
    """Returns every running process as (pid, seconds running, executable path)."""
    executable = shell.find_executable("ps")
    if executable is None:
        return []

    # etime is a number; ps writes a start date in the machine's language.
    result = shell.run_command([executable, "-eo", "pid=,etime=,comm="], (0,))
    if not result.success:
        return []

    found = []
    for line in result.stdout.splitlines():
        parts = line.strip().split(None, 2)
        if len(parts) != 3:
            continue
        pid, elapsed, command = parts
        seconds = parse_elapsed(elapsed)
        if pid.isdigit() and seconds is not None:
            found.append((int(pid), seconds, command))
    return found
