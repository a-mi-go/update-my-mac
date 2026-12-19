"""Apps still running the version they were started with."""

import os
import plistlib
import time

from fake_run import use_environment, use_shell

from update_my_mac.checks import running_apps
from update_my_mac.system.shell import CommandResult


def bundle(directory, name, written_ago_seconds, version=""):
    app = directory / f"{name}.app"
    (app / "Contents" / "MacOS").mkdir(parents=True)
    if version:
        with open(app / "Contents" / "Info.plist", "wb") as plist:
            plistlib.dump({"CFBundleShortVersionString": version}, plist)
    when = time.time() - written_ago_seconds
    os.utime(app, (when, when))
    return app


class PsShell:
    """Answers the two questions asked of ps, and nothing else.

    `listing` is (pid, etime, command) per process, `parents` maps a pid to
    the line ps would print for `-p`.
    """

    def __init__(self, listing, parents=None, has_ps=True):
        self.listing = listing
        self.parents = parents or {}
        self.has_ps = has_ps

    def find_executable(self, command):
        return "/bin/ps" if self.has_ps and command == "ps" else None

    def run_command(self, args, success_exit_codes=(0,), env=None):
        if "-p" in args:
            pid = args[args.index("-p") + 1]
            return CommandResult(True, self.parents.get(pid, ""), "")
        lines = "\n".join(f"{pid} {etime} {command}" for pid, etime, command in self.listing)
        return CommandResult(True, lines, "")


def running(app, etime, pid=100):
    return (str(pid), etime, f"{app}/Contents/MacOS/{app.stem}")


def test_an_app_replaced_after_it_started_is_found(tmp_path):
    app = bundle(tmp_path, "Markdown Preview", written_ago_seconds=60)
    shell = PsShell([running(app, "02:00:00")])

    use_shell(shell)
    use_environment({"UPDATE_MY_MAC_APP_DIRS": str(tmp_path)})
    found = running_apps.find()
    assert [item.file_stem for item in found] == ["Markdown Preview"]


def test_an_app_started_after_it_was_replaced_is_current(tmp_path):
    app = bundle(tmp_path, "Current", written_ago_seconds=7200)
    shell = PsShell([running(app, "10:00")])

    use_shell(shell)
    use_environment({"UPDATE_MY_MAC_APP_DIRS": str(tmp_path)})
    assert running_apps.find() == []


def test_a_bundle_written_as_the_app_launched_is_not_a_find(tmp_path):
    # Launching writes the bundle's own timestamps, which looked like an
    # upgrade and reported iTerm on every run.
    app = bundle(tmp_path, "JustLaunched", written_ago_seconds=30)
    shell = PsShell([running(app, "00:30")])

    use_shell(shell)
    use_environment({"UPDATE_MY_MAC_APP_DIRS": str(tmp_path)})
    assert running_apps.find() == []


def test_the_app_this_tool_runs_inside_is_left_alone(tmp_path):
    app = bundle(tmp_path, "Terminal", written_ago_seconds=60)
    ours = f"{app}/Contents/MacOS/Terminal"
    shell = PsShell(
        [running(app, "02:00:00")],
        parents={str(os.getpid()): f"1 {ours}"},
    )

    use_shell(shell)
    use_environment({"UPDATE_MY_MAC_APP_DIRS": str(tmp_path)})
    assert running_apps.find() == []


def test_a_process_that_is_not_an_app_is_ignored(tmp_path):
    bundle(tmp_path, "Whatever", written_ago_seconds=60)
    shell = PsShell([("200", "02:00:00", "/usr/sbin/cfprefsd")])

    use_shell(shell)
    use_environment({"UPDATE_MY_MAC_APP_DIRS": str(tmp_path)})
    assert running_apps.find() == []


def test_an_app_somewhere_else_is_not_our_business(tmp_path):
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    app = bundle(elsewhere, "Stray", written_ago_seconds=60)
    shell = PsShell([running(app, "02:00:00")])

    use_shell(shell)
    use_environment({"UPDATE_MY_MAC_APP_DIRS": str(tmp_path)})
    assert running_apps.find() == []


def test_each_app_is_named_once_however_many_processes_it_has(tmp_path):
    app = bundle(tmp_path, "Chatty", written_ago_seconds=60)
    shell = PsShell([running(app, "02:00:00", 1), running(app, "02:00:00", 2)])

    use_shell(shell)
    use_environment({"UPDATE_MY_MAC_APP_DIRS": str(tmp_path)})
    assert len(running_apps.find()) == 1


def test_without_ps_nothing_is_claimed(tmp_path):
    use_shell(PsShell([], has_ps=False))
    use_environment({"UPDATE_MY_MAC_APP_DIRS": str(tmp_path)})
    assert running_apps.find() == []


def test_the_version_waiting_on_disk_is_read(tmp_path):
    # The one the process is running cannot be read from anywhere, so this is
    # what a restart would get you.
    app = bundle(tmp_path, "Markdown Preview", written_ago_seconds=60, version="1.7.2")
    shell = PsShell([running(app, "02:00:00")])

    use_shell(shell)
    use_environment({"UPDATE_MY_MAC_APP_DIRS": str(tmp_path)})
    found = running_apps.find()

    assert found[0].version == "1.7.2"
    assert found[0].describe().startswith("Markdown Preview  1.7.2:")


def test_the_version_from_before_the_update_is_shown_next_to_the_new_one(tmp_path):
    app = bundle(tmp_path, "Markdown Preview", written_ago_seconds=60, version="1.7.2")

    use_shell(PsShell([running(app, "02:00:00")]))
    use_environment({"UPDATE_MY_MAC_APP_DIRS": str(tmp_path)})
    found = running_apps.find({app.resolve(): "1.6.0"})

    assert found[0].title() == "Markdown Preview  1.6.0 → 1.7.2"


def test_a_snapshot_remembers_the_version_each_running_app_has(tmp_path):
    app = bundle(tmp_path, "Markdown Preview", written_ago_seconds=7200, version="1.6.0")

    use_shell(PsShell([running(app, "02:00:00")]))
    use_environment({"UPDATE_MY_MAC_APP_DIRS": str(tmp_path)})

    assert running_apps.snapshot_versions() == {app.resolve(): "1.6.0"}


def test_an_app_that_says_nothing_about_its_version_is_still_named(tmp_path):
    app = bundle(tmp_path, "Quiet", written_ago_seconds=60)
    shell = PsShell([running(app, "02:00:00")])

    use_shell(shell)
    use_environment({"UPDATE_MY_MAC_APP_DIRS": str(tmp_path)})
    found = running_apps.find()

    assert found[0].describe().startswith("Quiet:")


def test_an_app_that_adds_to_its_file_name_is_listed_by_the_longer_name(tmp_path):
    app = bundle(tmp_path, "iTerm", written_ago_seconds=60, version="3.5")
    with open(app / "Contents" / "Info.plist", "wb") as plist:
        plistlib.dump({"CFBundleShortVersionString": "3.5", "CFBundleName": "iTerm2"}, plist)

    use_shell(PsShell([running(app, "02:00:00")]))
    use_environment({"UPDATE_MY_MAC_APP_DIRS": str(tmp_path)})
    found = running_apps.find()

    assert [(item.file_stem, item.display_name) for item in found] == [("iTerm", "iTerm2")]
    assert found[0].describe().startswith("iTerm2  3.5")


def test_a_running_app_is_found_by_its_file_name_whatever_the_case(tmp_path):
    app = bundle(tmp_path, "Todoist", written_ago_seconds=7200, version="9.1")
    other = bundle(tmp_path, "Other", written_ago_seconds=7200)
    use_shell(PsShell([running(app, "10:00", pid=7), running(other, "10:00", pid=8)]))
    use_environment({"UPDATE_MY_MAC_APP_DIRS": str(tmp_path)})

    found = running_apps.find_named({"todoist.app"})

    assert [(item.file_stem, item.pid, item.title()) for item in found] == [("Todoist", 7, "Todoist  9.1")]


def test_no_names_ask_nothing_of_ps(tmp_path):
    use_shell(PsShell([], has_ps=False))

    assert running_apps.find_named(set()) == []
