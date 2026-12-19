"""Handing an app to Homebrew, and checking that it really took."""

import json
import plistlib

from fake_run import use_shell

from update_my_mac.checks import versions
from update_my_mac.checks.app_updaters import UpdaterStatus
from update_my_mac.checks.installed_apps import InstalledApp
from update_my_mac.managers.homebrew import adopting
from update_my_mac.managers.homebrew.casks import Cask
from update_my_mac.system.shell import CommandResult

CASK = Cask("betterdisplay", "https://betterdisplay.pro/", "5.0.6")


def bundle(tmp_path, name, version):
    app = tmp_path / f"{name}.app"
    (app / "Contents").mkdir(parents=True)
    with open(app / "Contents" / "Info.plist", "wb") as plist:
        plistlib.dump({"CFBundleShortVersionString": version}, plist)
    return InstalledApp(name, version, app, UpdaterStatus())


class BrewShell:
    """A Homebrew that adopts, and afterwards reports what it wrote down."""

    def __init__(self, recorded, exit_code=0, installed=True, index=""):
        self.recorded = recorded
        self.index = index
        self.exit_code = exit_code
        self.installed = installed
        self.streamed = []

    def find_executable(self, command):
        return f"/fake/{command}" if self.installed else None

    def stream_command(self, args, env=None, status_while_silent=None, rewrite=None):
        self.streamed.append(args)
        return self.exit_code

    def run_command(self, args, success_exit_codes=(0,), env=None):
        if "info" in args:
            return CommandResult(True, self.index, "")
        return CommandResult(True, self.recorded, "")


def test_a_matching_app_is_handed_over(tmp_path):
    app = bundle(tmp_path, "BetterDisplay", "5.0.6")
    shell = BrewShell("betterdisplay 5.0.6")

    use_shell(shell)
    taken, message = adopting.take_over_with_homebrew(app, CASK)
    assert taken
    assert "looks after it now" in message
    assert shell.streamed == [["/fake/brew", "install", "--cask", "betterdisplay", "--adopt"]]


def test_an_older_app_gets_the_recipe_version_put_over_it(tmp_path):
    # --force rather than --adopt, which Homebrew refuses for anything but an
    # identical copy, and the two cannot be combined.
    app = bundle(tmp_path, "BetterDisplay", "5.0.5")
    shell = BrewShell("")

    use_shell(shell)
    taken, _ = adopting.take_over_with_homebrew(app, CASK)
    assert taken
    assert shell.streamed == [["/fake/brew", "install", "--cask", "betterdisplay", "--force"]]


def test_an_index_older_than_the_app_stops_an_update_that_would_be_a_downgrade(tmp_path):
    app = bundle(tmp_path, "BetterDisplay", "5.0.5")
    shell = BrewShell("", index=json.dumps({"casks": [{"token": "betterdisplay", "version": "5.0.4"}]}))

    use_shell(shell)
    taken, message = adopting.take_over_with_homebrew(app, CASK)
    assert not taken
    assert "betterdisplay 5.0.4" in message and "brew update" in message
    assert shell.streamed == []


def test_an_index_that_has_the_offered_version_goes_ahead(tmp_path):
    app = bundle(tmp_path, "BetterDisplay", "5.0.5")
    shell = BrewShell("", index=json.dumps({"casks": [{"token": "betterdisplay", "version": "5.0.6"}]}))

    use_shell(shell)
    assert adopting.take_over_with_homebrew(app, CASK)[0]
    assert shell.streamed == [["/fake/brew", "install", "--cask", "betterdisplay", "--force"]]


def test_an_app_newer_than_the_recipe_is_put_back_when_that_is_asked_for(tmp_path):
    # Going back a version is a deliberate answer about one app. What keeps it
    # from happening by accident is the menu, which calls it a downgrade and
    # leaves it out of the bulk step.
    app = bundle(tmp_path, "BetterDisplay", "5.0.7")
    shell = BrewShell("")

    use_shell(shell)
    taken, _ = adopting.take_over_with_homebrew(app, CASK)
    assert taken
    assert shell.streamed == [["/fake/brew", "install", "--cask", "betterdisplay", "--force"]]


def test_what_the_takeover_would_do_is_said_in_the_menu(tmp_path):
    matching = bundle(tmp_path / "same", "BetterDisplay", "5.0.6")
    older = bundle(tmp_path / "old", "BetterDisplay", "5.0.5")
    newer = bundle(tmp_path / "new", "BetterDisplay", "5.0.7")

    assert adopting.homebrew_takeover_of(matching, CASK) == ("add to Homebrew", "betterdisplay 5.0.6")
    assert adopting.homebrew_takeover_of(older, CASK) == (
        "update to betterdisplay 5.0.6 and let Homebrew take over", ""
    )
    assert adopting.homebrew_takeover_of(newer, CASK) == ("let Homebrew take over", "downgrade 5.0.7 → 5.0.6")
    assert adopting.homebrew_takeover_of(matching, None) == ("", "")


def test_a_recipe_matching_only_the_build_is_the_same_version(tmp_path):
    # Dockish puts 6.2 in its short version and 6.2.1 in its build, and the
    # recipe names the build.
    app = InstalledApp("Dockish", "6.2", tmp_path / "Dockish.app",
                       UpdaterStatus(), build="6.2.1")
    cask = Cask("dockish", "https://example.test/", "6.2.1")

    assert adopting.compare_to_app(app, cask) == adopting.SAME
    assert adopting.can_adopt(app, cask)
    assert not adopting.would_downgrade(app, cask)
    assert adopting.homebrew_takeover_of(app, cask) == ("add to Homebrew", "dockish 6.2.1")


def test_two_version_schemes_are_not_called_newer_or_older(tmp_path):
    # Foxit reports 2026.1.1.70276 where its recipe says 14.0.8.69494. Neither
    # is ahead of the other, they are counted differently.
    app = bundle(tmp_path, "Foxit PDF Editor", "2026.1.1.70276")
    cask = Cask("foxit-pdf-editor", "https://foxit.com/", "14.0.8.69494")

    assert adopting.compare_to_app(app, cask) == adopting.UNCLEAR
    assert adopting.homebrew_takeover_of(app, cask) == (
        "let Homebrew take over",
        "replace 2026.1.1.70276 with 14.0.8.69494, the versions can't be compared, this may be a downgrade",
    )
    # Offered all the same, because refusing leaves the app untracked forever.
    assert adopting.has_a_recipe(cask)
    assert not adopting.would_downgrade(app, cask)


def test_homebrew_writing_down_a_version_it_did_not_install_is_caught(tmp_path):
    # It reports success for adopting an app it never looked inside, and from
    # then on nothing would call the app outdated.
    app = bundle(tmp_path, "BetterDisplay", "5.0.6")
    app.path.joinpath("Contents", "Info.plist").write_bytes(
        plistlib.dumps({"CFBundleShortVersionString": "5.0.5"})
    )
    shell = BrewShell("betterdisplay 5.0.6")

    use_shell(shell)
    taken, message = adopting.take_over_with_homebrew(app, CASK)
    assert not taken
    assert "wrote down betterdisplay 5.0.6, but the app is still 5.0.5" in message
    assert "brew reinstall --cask betterdisplay" in message


def test_a_browsers_own_numbering_is_not_taken_for_a_version_that_was_never_installed(tmp_path):
    app = bundle(tmp_path, "Brave Browser", "156.1.98.60")
    cask = Cask("brave-browser", "https://brave.com/", "1.98.60.0")
    shell = BrewShell("brave-browser 1.98.60.0")

    use_shell(shell)
    taken, message = adopting.take_over_with_homebrew(app, cask)
    assert taken
    assert "wrote down" not in message
    assert shell.streamed == [["/fake/brew", "install", "--cask", "brave-browser", "--adopt"]]


def test_a_build_number_after_the_comma_is_not_a_difference(tmp_path):
    app = bundle(tmp_path, "Docker", "4.92.0")
    cask = Cask("docker-desktop", "https://docker.com/", "4.92.0,240144")
    shell = BrewShell("docker-desktop 4.92.0,240144")

    use_shell(shell)
    assert adopting.take_over_with_homebrew(app, cask)[0]


def test_an_app_no_cask_ships_is_said_so(tmp_path):
    app = bundle(tmp_path, "TokenEater", "5.13.0")

    use_shell(BrewShell(""))
    taken, message = adopting.take_over_with_homebrew(app, None)
    assert not taken
    assert "no recipe" in message


def test_without_homebrew_nothing_is_attempted(tmp_path):
    app = bundle(tmp_path, "BetterDisplay", "5.0.6")
    shell = BrewShell("", installed=False)

    use_shell(shell)
    taken, message = adopting.take_over_with_homebrew(app, CASK)
    assert not taken
    assert "not installed" in message


def test_a_failed_takeover_is_reported(tmp_path):
    app = bundle(tmp_path, "BetterDisplay", "5.0.6")
    shell = BrewShell("betterdisplay 5.0.6", exit_code=1)

    use_shell(shell)
    taken, message = adopting.take_over_with_homebrew(app, CASK)
    assert not taken
    assert "exited with 1" in message


def test_an_unreadable_record_is_not_treated_as_a_mismatch(tmp_path):
    # Saying nothing beats inventing a problem out of a missing answer.
    app = bundle(tmp_path, "BetterDisplay", "5.0.6")

    use_shell(BrewShell(""))
    assert adopting.take_over_with_homebrew(app, CASK)[0]


def test_a_recipe_that_lags_the_app_says_so_in_the_option(tmp_path):
    # The Codex cask sat weeks behind the installed app. Taking it over is
    # still allowed, as long as the menu calls it what it is.
    app = bundle(tmp_path, "Codex", "26.831.21537")
    cask = Cask("codex-app", "https://openai.com/codex", "26.623.141536")

    assert adopting.would_downgrade(app, cask)
    assert adopting.homebrew_takeover_of(app, cask) == (
        "let Homebrew take over", "downgrade 26.831.21537 → 26.623.141536"
    )


def test_which_way_round_the_versions_are():
    assert versions.is_newer("26.831.21537", than="26.623.141536")
    assert versions.is_newer("5.0.6", than="5.0.5")
    # A recipe carries a build number the app never mentions.
    assert not versions.is_newer("5.0.6,1234", than="5.0.6")


def test_a_recipe_behind_the_app_says_what_taking_it_over_would_cost(tmp_path):
    app = bundle(tmp_path, "Codex", "26.831.21537")
    cask = Cask("codex-app", "https://openai.com/codex", "26.623.141536")

    note = adopting.homebrew_note(app, cask)

    assert "still 26.623.141536" in note
    assert "older than the 26.831.21537 you have" in note
    assert "put that older build back" in note


def test_two_schemes_say_that_neither_is_newer(tmp_path):
    app = bundle(tmp_path, "Foxit PDF Editor", "2026.1.1.70276")
    cask = Cask("foxit-pdf-editor", "https://foxit.com/", "14.0.8.69494")

    assert "neither one is clearly the newer" in adopting.homebrew_note(app, cask)


def test_a_recipe_that_matches_or_leads_needs_no_note(tmp_path):
    # The option says "add to Homebrew" or "update to", which is the whole story.
    assert adopting.homebrew_note(bundle(tmp_path / "a", "BD", "5.0.6"), CASK) == ""
    assert adopting.homebrew_note(bundle(tmp_path / "b", "BD", "5.0.5"), CASK) == ""


def test_an_app_homebrew_never_heard_of_says_so(tmp_path):
    app = bundle(tmp_path, "TokenEater", "1.0")

    assert adopting.homebrew_note(app, None) == "Homebrew has no recipe for this app."


PACKAGE = Cask("google-drive", "https://www.google.com/drive/", "131.0.2",
               installs_a_package=True)


def test_an_app_homebrew_installs_from_a_package_is_offered_a_reinstall(tmp_path):
    app = bundle(tmp_path, "Google Drive", "131.0")

    assert adopting.has_a_recipe(PACKAGE)
    assert adopting.homebrew_takeover_of(app, PACKAGE) == (
        "reinstall with Homebrew's installer", "google-drive 131.0.2"
    )


def test_a_package_reinstall_that_goes_back_a_version_says_so(tmp_path):
    app = bundle(tmp_path, "Google Drive", "132.0")

    assert adopting.homebrew_takeover_of(app, PACKAGE)[1] == "downgrade 132.0 → 131.0.2"


def test_a_package_reinstall_across_version_schemes_warns_of_a_downgrade(tmp_path):
    app = bundle(tmp_path, "Google Drive", "2026.1.1")

    assert adopting.homebrew_takeover_of(app, PACKAGE)[1] == (
        "replace 2026.1.1 with 131.0.2, the versions can't be compared, this may be a downgrade"
    )


def test_a_package_cask_is_left_out_of_the_bulk_step(tmp_path):
    app = bundle(tmp_path, "Google Drive", "131.0")

    assert not adopting.can_join_the_bulk_takeover(app, PACKAGE)


def test_a_package_cask_still_says_what_version_exists(tmp_path):
    app = bundle(tmp_path, "Google Drive", "131.0")

    note = adopting.homebrew_note(app, PACKAGE)

    assert "google-drive 131.0.2" in note
    assert "reinstall it to take over" in note


def test_handing_over_a_package_cask_runs_its_installer_again_even_at_the_same_version(tmp_path):
    app = bundle(tmp_path, "Google Drive", "131.0.2")
    shell = BrewShell("131.0.2")

    use_shell(shell)
    taken, _ = adopting.take_over_with_homebrew(app, PACKAGE)

    assert taken
    assert shell.streamed == [["/fake/brew", "install", "--cask", "google-drive", "--force"]]
