"""tools/plastic-checkin/plastic-checkin.ps1: check-in by listed paths, never `--all`, only with the fingerprint of the
simulated list, paths required outside a merge; files identical to the loaded changeset are left out. Runs the real script (pwsh, or powershell on Windows) against a fake `cm`
(PLASTIC_CM); skipped without PowerShell. docs/tasks.md#unity-projects."""
import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "tools" / "plastic-checkin" / "plastic-checkin.ps1"
PS = shutil.which("pwsh") or shutil.which("powershell")

FAKE_CM = r'''
$d = $env:FAKE_CM_DIR
"$($args -join ' ')" | Add-Content -LiteralPath (Join-Path $d 'calls.log') -Encoding UTF8
# stdout as raw UTF-8 bytes, like cm: the script must decode it as UTF-8 whatever the console code page
function Emit([string[]]$lines) {
  $b = (New-Object System.Text.UTF8Encoding($false)).GetBytes((($lines -join "`n") + "`n"))
  $o = [Console]::OpenStandardOutput(); $o.Write($b, 0, $b.Length); $o.Flush()
}
switch ($args[0]) {
  'status' {
    if ($args -contains '--header') { Emit @('/main@repo@server:8087 (cs:42 - head:57)'); exit 0 }
    if ($args -contains '--private') {
      if ($env:FAKE_CM_PRIVATE_FAILS) { [Console]::Error.WriteLine('no'); exit 1 }
      $f = Join-Path $d 'private.txt'
      if (Test-Path -LiteralPath $f) { Emit @(Get-Content -LiteralPath $f -Encoding UTF8) }
      exit 0
    }
    $done = Test-Path -LiteralPath (Join-Path $d 'done')
    $raw = Join-Path $d $(if ($done) { 'raw-after.txt' } else { 'raw.txt' })   # exact output, for the unreadable cases
    if (Test-Path -LiteralPath $raw) { Emit @(Get-Content -LiteralPath $raw -Encoding UTF8); exit 0 }
    if ($env:FAKE_CM_STDERR) { [Console]::Error.WriteLine($env:FAKE_CM_STDERR); exit 0 }
    $items = @(if (-not $done) { Get-Content -LiteralPath (Join-Path $d 'pending.txt') -Encoding UTF8 | ForEach-Object { ,($_ -split '\|') } })
    if ($args -notcontains '--localdeleted') { $items = @($items | Where-Object { $_[0] -ne 'LD' }) }
    if ($args -notcontains '--localmoved') { $items = @($items | Where-Object { $_[0] -ne 'LM' }) }
    if ($items.Count -eq 0) { exit 0 }
    if ($args -contains '--machinereadable') {
      $sep = "$(@($args | Where-Object { $_ -like '--fieldseparator=*' })[0])" -replace '^--fieldseparator=', ''
      if (-not $sep) { $sep = ' ' }
      Emit @($items | ForEach-Object { $_ -join $sep })
    } else {   # the table cm prints for people, `--short` included when search types are given (cm 10)
      $rows = @($items | ForEach-Object { '    Changed       864 bytes    11 hours ago     ' + $_[1] + '    ' })
      Emit (@('Changed', '    Status     Size            Last Modified    Path          ', '') + $rows + @(''))
    }
    exit 0
  }
  'cat' {
    $name = ($args[1] -replace '#cs:\d+$', '')
    $base = Join-Path (Join-Path $d 'base') ([IO.Path]::GetFileName($name))
    if (-not (Test-Path -LiteralPath $base)) { [Console]::Error.WriteLine('not found'); exit 1 }
    $out = ($args | Where-Object { $_ -like '--file=*' }) -replace '^--file=', ''
    Copy-Item -LiteralPath $base -Destination $out -Force; exit 0
  }
  'undo' { exit 0 }
  'checkin' { Emit @($(if ($env:FAKE_CM_CREATED) { $env:FAKE_CM_CREATED } else { "Created changeset cs:43@br:/main/task@repo@server:8087 (mount:'/')" })); Set-Content -LiteralPath (Join-Path $d 'done') -Value 'x'; exit 0 }
}
exit 1
'''


@unittest.skipUnless(PS, "PowerShell is not available")
class PlasticCheckin(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="plastic-test-")
        self.d = Path(self.tmp.name)
        (self.d / "base").mkdir()
        self.ws = self.d / "ws"
        self.ws.mkdir()
        (self.d / "cm.ps1").write_text(FAKE_CM, encoding="utf-8-sig")
        # A real child process everywhere: run in the script's own process, its raw stdout would not be captured
        if os.name != "nt":
            self.cm = self.d / "cm"
            self.cm.write_text(f'#!/bin/sh\nexec "{PS}" -NoProfile -File "{self.d / "cm.ps1"}" "$@"\n', encoding="utf-8")
            self.cm.chmod(0o755)
        else:
            self.cm = self.d / "cm.cmd"
            self.cm.write_text(f'@"{PS}" -NoProfile -ExecutionPolicy Bypass -File "{self.d / "cm.ps1"}" %*\r\n@exit /b %ERRORLEVEL%\r\n')
        self.same = self.ws / "same.asset"
        self.diff = self.ws / "diff.cs"
        self.new = self.ws / "new.txt"
        self.same.write_bytes(b"\x00same\xff")
        (self.d / "base" / "same.asset").write_bytes(b"\x00same\xff")
        self.diff.write_bytes(b"new")
        (self.d / "base" / "diff.cs").write_bytes(b"old")
        self.new.write_bytes(b"added")  # absent from the changeset: kept
        self.gone = self.ws / "gone.txt"  # deleted on disk: kept
        self.acc_same = self.ws / "élève Ñ.asset"  # accented names: identical, then changed
        self.acc_diff = self.ws / "café ü.cs"
        self.acc_same.write_bytes(b"acc")
        (self.d / "base" / self.acc_same.name).write_bytes(b"acc")
        self.acc_diff.write_bytes(b"new")
        (self.d / "base" / self.acc_diff.name).write_bytes(b"old")
        self.merge_items = [self.rec("CH", self.same), self.rec("CH", self.diff, merge="Merge from 41"), self.rec("AD", self.new),
                            self.rec("DE", self.gone), self.rec("CO+CH", self.acc_same), self.rec("CH", self.acc_diff)]
        self.write_pending(*self.merge_items)  # a merge; `plain`: the same changes without one
        self.plain = [x.replace("Merge from 41", "NO_MERGES") for x in self.merge_items]

    @staticmethod
    def rec(codes, path, source=None, merge="NO_MERGES"):
        """One item as `cm status --machinereadable` prints it; `|` stands for the separator the script asks for."""
        return "|".join([codes, *(["100%", str(source)] if source else []), str(path), "False", merge])

    def write_pending(self, *records):
        (self.d / "pending.txt").write_text("\n".join(records), encoding="utf-8")

    def write_raw(self, *lines, after=False):
        (self.d / ("raw-after.txt" if after else "raw.txt")).write_text("\n".join(lines) + "\n", encoding="utf-8")

    def tearDown(self):
        self.tmp.cleanup()

    def run_ps(self, *args, **extra):
        env = dict(os.environ, PLASTIC_CM=str(self.cm), FAKE_CM_DIR=str(self.d), **extra)
        cmd = [PS, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(SCRIPT), "-Workspace", str(self.ws), "-Json", *args]
        p = subprocess.run(cmd, env=env, capture_output=True, text=True, encoding="utf-8", timeout=120)
        out = p.stdout.strip()
        return p.returncode, (json.loads(out[out.index("{"):]) if "{" in out else {}), p.stderr

    def send(self, *args, paths=()):
        """The two steps: simulation, then check-in with its fingerprint."""
        code, data, err = self.run_ps("-DryRun", *paths)
        self.assertEqual(code, 0, (data, err))
        return self.run_ps(*args, "-Fingerprint", data.get("fingerprint") or "none", *paths)

    def checkins(self):
        return [c for c in self.calls() if c.startswith("checkin")]

    def calls(self):
        f = self.d / "calls.log"
        return f.read_text(encoding="utf-8").splitlines() if f.exists() else []

    def test_all_refused(self):
        code, data, _ = self.run_ps("-All", "-Comment", "x")
        self.assertEqual(code, 3)
        self.assertEqual(self.calls(), [])  # refused before any cm call

    def test_comment_required(self):
        code, _, _ = self.run_ps()
        self.assertEqual(code, 2)

    def test_dry_run_lists_without_checkin(self):
        code, data, err = self.run_ps("-DryRun")
        self.assertEqual(code, 0, err)
        self.assertEqual(data["changeset"], "42")
        self.assertEqual(sorted(Path(p).name for p in data["toCheckin"]), ["café ü.cs", "diff.cs", "gone.txt", "new.txt"])
        self.assertEqual([Path(p).name for p in data["identical"]], ["same.asset", "élève Ñ.asset"])
        self.assertFalse(any(c.startswith("checkin") for c in self.calls()))

    def test_checkin_by_paths_never_all(self):
        code, data, err = self.send("-Comment", "Merge main")
        self.assertEqual(code, 0, err)
        ci = [c for c in self.calls() if c.startswith("checkin")]
        self.assertEqual(len(ci), 1)  # one changeset
        self.assertNotIn("--all", ci[0].split())
        self.assertNotIn("-a", ci[0].split())
        self.assertIn("diff.cs", ci[0])
        self.assertNotIn("same.asset", ci[0])
        self.assertIn("-c=Merge main", ci[0])
        self.assertIn("café ü.cs", ci[0])  # accented path passed through
        self.assertNotIn("élève", ci[0])
        self.assertEqual(data["stillPending"], 0)
        self.assertFalse(any(c.startswith("undo") for c in self.calls()))

    # --- number of the changeset
    def test_number_of_the_created_changeset(self):
        code, data, err = self.send("-Comment", "m")
        self.assertEqual((code, data["changeset"], data["loadedChangeset"]), (0, "43", "42"), (data, err))
        self.assertNotIn("changesetError", data)

    def test_other_wordings_of_the_created_changeset(self):
        for text, number in (("Changeset créé cs:44@/main@repo@server:8087 (mount:'/')", "44"), ("Done", None),
                             ("loaded cs:42 (head:57)", None)):
            with self.subTest(text):
                (self.d / "done").unlink(missing_ok=True)
                code, data, _ = self.run_ps("-DryRun")
                self.assertEqual((data["changeset"], data["loadedChangeset"]), ("42", "42"))
                code, data, err = self.run_ps("-Comment", "m", "-Fingerprint", data["fingerprint"], FAKE_CM_CREATED=text)
                self.assertEqual((code, data["changeset"]), (0, number), (data, err))  # never the loaded one
                self.assertEqual("changesetError" in data, number is None)

    # --- private files
    def write_private(self, *paths):
        (self.d / "private.txt").write_text("\n".join(f"PR*{p}*False*NO_MERGES" for p in paths) + "\n", encoding="utf-8")

    def test_private_files_reported_never_sent(self):
        before = self.run_ps("-DryRun")[1]
        self.assertEqual((before["private"], before["privateCount"]), ([], 0))
        self.write_private(self.ws / "oublié.cs", self.d / "elsewhere" / "x.cs")
        code, data, err = self.send("-Comment", "m")
        self.assertEqual((code, data["privateCount"]), (0, 1), (data, err))
        self.assertEqual([Path(p).name for p in data["private"]], ["oublié.cs"])
        self.assertNotIn("oublié", self.checkins()[0])
        self.assertEqual((data["pending"], data["stillPending"]), (6, 0))
        (self.d / "done").unlink()
        self.assertEqual(self.run_ps("-DryRun")[1]["fingerprint"], before["fingerprint"])

    def test_private_files_alone_are_not_silence(self):
        self.write_pending()
        self.write_private(self.ws / "new.cs")
        code, data, err = self.run_ps("-Comment", "m")
        self.assertEqual(code, 0, err)
        self.assertIn("1 private item(s)", data["message"])

    def test_asked_path_is_private(self):
        self.write_private(self.ws / "new.cs")
        code, data, _ = self.run_ps("-DryRun", "new.cs")
        self.assertEqual((code, [Path(p).name for p in data["privateRequested"]]), (2, ["new.cs"]), data)
        self.assertIn("cm add", data["error"])
        code, data, _ = self.run_ps("-DryRun", "absent.cs")
        self.assertEqual((code, "privateRequested" in data), (2, False))

    def test_many_private_files_are_cut_and_counted(self):
        self.write_private(*(self.ws / f"p{i}.cs" for i in range(250)))
        data = self.run_ps("-DryRun")[1]
        self.assertEqual((len(data["private"]), data["privateCount"]), (200, 250))

    def test_unknown_private_files_are_not_an_empty_list(self):
        code, data, err = self.run_ps("-DryRun", FAKE_CM_PRIVATE_FAILS="1")
        self.assertEqual(code, 0, err)
        self.assertIn("unknown", data["privateError"])
        self.assertNotIn("private", data)
        (self.d / "private.txt").write_text("Private\n", encoding="utf-8")
        self.assertIn("privateError", self.run_ps("-DryRun")[1])

    def test_undo_identical_on_request(self):
        code, data, err = self.send("-Comment", "m", "-UndoIdentical")
        self.assertEqual(code, 0, err)
        undo = [c for c in self.calls() if c.startswith("undo")]
        self.assertEqual(len(undo), 1)
        self.assertIn("same.asset", undo[0])

    def test_every_pending_item_is_counted(self):
        """The table of `cm status --short` gave "0 pending" for 8 changed files: the script reads records."""
        code, data, err = self.run_ps("-DryRun")
        self.assertEqual(code, 0, err)
        self.assertEqual(data["pending"], 6)
        self.assertEqual((data["notSent"], data["outside"]), ([], []))

    def assertUnreadable(self, *args, **extra):
        code, data, err = self.run_ps(*(args or ("-Comment", "m")), **extra)
        self.assertEqual(code, 6, (data, err))
        self.assertIn("pending changes are unknown", data["error"])
        self.assertNotIn("message", data)
        self.assertNotIn("pending", data)
        self.assertFalse(any(c.startswith("checkin") for c in self.calls()))
        return data

    def test_table_instead_of_records_is_an_error(self):
        self.write_raw("Changed", "    Status     Size            Last Modified    Path", "",
                       f"    Changed       864 bytes    11 hours ago     {self.diff}    ")
        self.assertUnreadable()
        self.assertUnreadable("-DryRun")

    def test_only_titles_is_an_error(self):
        self.write_raw("Changed", "Added")
        self.assertUnreadable()

    def test_one_bad_line_among_good_ones_is_an_error(self):
        self.write_raw("*".join(["CH", str(self.diff), "False", "NO_MERGES"]), "Error: connection lost")
        self.assertEqual(self.assertUnreadable()["detail"], ["Error: connection lost"])

    def test_undecodable_path_is_an_error(self):
        self.write_raw("*".join(["CH", str(self.ws / "caf\ufffd.cs"), "False", "NO_MERGES"]))
        self.assertUnreadable()

    def test_only_error_output_is_an_error(self):
        self.assertUnreadable(FAKE_CM_STDERR="server unreachable")

    def test_empty_status_means_nothing_to_check_in(self):
        self.write_pending()
        code, data, err = self.run_ps("-Comment", "m")
        self.assertEqual(code, 0, err)
        self.assertEqual(data["message"], "nothing to check in")
        self.assertFalse(any(c.startswith("checkin") for c in self.calls()))

    def test_moved_item_sent_with_both_paths(self):
        old, new = self.ws / "Old name.cs", self.ws / "New name.cs"
        new.write_bytes(b"x")
        self.write_pending(self.rec("MV", new, source=old, merge="Merge from 41"), self.rec("CH", new))
        code, data, err = self.run_ps("-DryRun")
        self.assertEqual(code, 0, err)
        self.assertEqual([Path(p).name for p in data["toCheckin"]], ["Old name.cs", "New name.cs"])

    def test_local_deletions_and_moves_reported_not_sent(self):
        lost = self.ws / "lost.cs"
        moved = self.rec("LM", self.ws / "to.cs", source=self.ws / "from.cs")
        self.write_pending(self.rec("LD", lost), moved)
        code, data, err = self.run_ps("-Comment", "m")
        self.assertEqual(code, 0, err)
        self.assertEqual([Path(p).name for p in data["notSent"]], ["lost.cs", "to.cs"])
        self.assertIn("changes remain", data["message"])
        self.assertFalse(any(c.startswith("checkin") for c in self.calls()))
        self.write_pending(self.rec("LD", lost), self.rec("CH", self.diff))
        code, data, err = self.send("-Comment", "m", paths=["diff.cs"])
        self.assertEqual(code, 0, err)
        self.assertEqual([Path(p).name for p in data["toCheckin"]], ["diff.cs"])
        self.assertEqual([Path(p).name for p in data["notSent"]], ["lost.cs"])

    def test_items_outside_the_folder_are_reported(self):
        self.write_pending(self.rec("CH", self.d / "ws-other" / "a.cs"))
        code, data, err = self.run_ps("-Comment", "m")
        self.assertEqual(code, 0, err)
        self.assertEqual([Path(p).name for p in data["outside"]], ["a.cs"])
        self.assertIn("changes remain", data["message"])

    def test_unreadable_status_after_the_checkin(self):
        self.write_raw("Changed", after=True)
        code, data, err = self.send("-Comment", "m")
        self.assertEqual(code, 6, err)
        self.assertIn("WAS DONE", data["error"])
        self.assertNotIn("stillPending", data)

    def test_items_left_after_the_checkin_are_counted(self):
        self.write_raw("*".join(["CH", str(self.diff), "False", "NO_MERGES"]), after=True)
        code, data, err = self.send("-Comment", "m")
        self.assertEqual(code, 0, err)
        self.assertEqual(data["stillPending"], 1)

    def test_too_many_paths(self):
        code, data, _ = self.send("-Comment", "m", "-MaxCommandChars", "50")
        self.assertEqual(code, 7)
        self.assertFalse(any(c.startswith("checkin") for c in self.calls()))

    # --- fingerprint of the simulated list
    def test_checkin_without_fingerprint_refused(self):
        code, data, _ = self.run_ps("-Comment", "m")
        self.assertEqual((code, self.checkins()), (3, []))
        self.assertIn("-DryRun", data["refused"])
        self.assertNotIn("fingerprint", data)  # not handed out without the simulation

    def refused_after(self, change, *paths, exit_code=8):
        _, data, _ = self.run_ps("-DryRun", *paths)
        change()
        code, after, _ = self.run_ps("-Comment", "m", "-UndoIdentical", "-Fingerprint", data["fingerprint"], *paths)
        self.assertEqual(code, exit_code, after)
        self.assertFalse([c for c in self.calls() if c.startswith(("checkin", "undo"))])

    def test_item_added_since_the_simulation(self):
        self.refused_after(lambda: self.write_pending(*self.merge_items, self.rec("AD", self.ws / "other.cs")))

    def test_item_gone_since_the_simulation(self):
        self.refused_after(lambda: self.write_pending(*self.merge_items[:-1]))

    def test_content_changed_since_the_simulation(self):
        self.refused_after(lambda: self.diff.write_bytes(b"NEW"))  # same size, same list

    def test_fingerprint_of_other_paths(self):
        self.write_pending(*self.plain)
        _, data, _ = self.run_ps("-DryRun", "diff.cs")
        code, _, _ = self.run_ps("-Comment", "m", "-Fingerprint", data["fingerprint"], "diff.cs", "new.txt")
        self.assertEqual((code, self.checkins()), (8, []))

    def test_order_and_identical_files_do_not_count(self):
        first = self.run_ps("-DryRun")[1]["fingerprint"]
        self.write_pending(*reversed(self.merge_items[1:]))  # other order, without an identical file
        self.assertEqual(self.run_ps("-DryRun")[1]["fingerprint"], first)

    # --- paths, outside a merge
    def test_paths_required_outside_a_merge(self):
        self.write_pending(*self.plain)
        code, data, _ = self.run_ps("-DryRun")
        self.assertEqual((code, data["merge"], len(data["toCheckin"])), (0, False, 4))  # the list, but no fingerprint
        self.assertNotIn("fingerprint", data)
        self.assertIn("name the files", data["message"])
        code, data, _ = self.run_ps("-Comment", "m", "-Fingerprint", "0" * 16)
        self.assertEqual((code, self.checkins()), (3, []))
        self.assertIn("name the files", data["refused"])

    def test_only_the_named_paths_are_sent(self):
        self.write_pending(*self.plain)
        listed = self.d / "paths.txt"
        listed.write_text("café ü.cs\n\n", encoding="utf-8")
        code, data, err = self.send("-Comment", "m", "-UndoIdentical", "-PathsFile", str(listed), paths=[str(self.diff)])
        self.assertEqual(code, 8, err)  # the simulation did not have the file of paths
        paths = ["-PathsFile", str(listed), str(self.diff)]
        code, data, err = self.send("-Comment", "m", "-UndoIdentical", paths=paths)
        self.assertEqual(code, 0, (data, err))
        self.assertEqual(sorted(Path(p).name for p in data["toCheckin"]), ["café ü.cs", "diff.cs"])
        self.assertEqual(sorted(Path(p).name for p in data["notRequested"]), ["gone.txt", "new.txt", "same.asset", "élève Ñ.asset"])
        self.assertEqual(len(self.checkins()), 1)
        self.assertNotIn("new.txt", self.checkins()[0])
        self.assertFalse(any(c.startswith("undo") for c in self.calls()))  # identical files of nobody's request

    def test_bad_paths(self):
        self.write_pending(*self.plain)
        for bad in ("absent.cs", ".", str(self.d), "..", "*.cs", "-Forse", "diff.cs,new.txt"):
            with self.subTest(bad):
                code, data, _ = self.run_ps("-DryRun", bad)
                self.assertEqual(code, 2, data)
                self.assertNotIn("fingerprint", data)

    def test_folder_that_would_carry_other_changes(self):
        sub = self.ws / "sub"
        sub.mkdir()
        mine, theirs = sub / "mine.cs", sub / "theirs.cs"
        mine.write_bytes(b"1")
        theirs.write_bytes(b"2")
        moved = self.rec("MV", sub, source=self.ws / "old").replace("|False|", "|True|")
        self.write_pending(moved, self.rec("AD", mine), self.rec("AD", theirs))
        code, data, err = self.send("-Comment", "m", paths=["sub"])  # the folder and all that is below: listed, sent
        self.assertEqual((code, len(self.checkins())), (0, 1), (data, err))
        (self.d / "done").unlink()
        (self.d / "calls.log").unlink()
        code, data, _ = self.run_ps("-DryRun", "old")  # the moved folder alone
        self.assertEqual((code, sorted(Path(p).name for p in data["detail"])), (3, ["mine.cs", "theirs.cs"]), data)

    def test_merge_shows_what_is_foreign_to_it(self):
        code, data, _ = self.run_ps("-DryRun")
        self.assertEqual((code, data["merge"]), (0, True))
        self.assertEqual(sorted(Path(p).name for p in data["outsideMerge"]), ["café ü.cs", "gone.txt", "new.txt"])


class Static(unittest.TestCase):
    def test_script_never_passes_all_to_cm(self):
        text = SCRIPT.read_text(encoding="utf-8")
        self.assertNotRegex(text, r"'--all'|'-a'|\"--all\"")


if __name__ == "__main__":
    unittest.main()
