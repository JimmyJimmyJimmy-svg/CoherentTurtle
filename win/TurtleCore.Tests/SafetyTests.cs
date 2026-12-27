using System.Text.RegularExpressions;
using TurtleCore;

/// W6b-2b unit tests: Safety actions. `check(ok, what)` records a pass or a failure; `root` is the repository root.
/// Ported from mac/Tests/TurtleCoreTests/SafetyTests.swift (same inputs, same answers), plus the Windows refusals,
/// the Windows sentences and the sample model's commands (what the UI check drives on Windows).
static class SafetyTests
{
    const string Sample = """
    {"v": 1,
      "checks": {"last_at": "2026-12-24T10:00:00Z", "late": false, "took_s": 0.4, "period_s": 300},
      "alerts": [
        {"id": "a3", "at": "2026-12-24T09:58:00Z", "sensor": "browser", "severity": "critical",
         "text": "A page gave orders to an AI.", "action": {"kind": "stop_browser"}, "can_put_back": false},
        {"id": "a2", "at": "2026-12-24T09:50:00Z", "sensor": "dna", "severity": "elevated",
         "text": "Files changed while no task was running.", "action": {"kind": "put_back"}, "can_put_back": true},
        {"id": "a1", "at": "2026-12-24T09:00:00Z", "sensor": "unasked", "severity": "elevated",
         "text": "Your turtle ran 14 tasks nobody asked for.", "action": {"kind": "pause_member", "member": "coder"},
         "can_put_back": false}],
      "changes": [
        {"at": "2026-12-24T09:49:00Z", "by": "not a task", "path": "CLAUDE.md", "how": "changed", "where": "root"},
        {"at": "2026-12-24T09:40:00Z", "by": "coder", "path": "members/coder/CLAUDE.md", "how": "added"},
        {"at": "2026-12-24T09:30:00Z", "by": "you", "path": "rules/rules.yaml", "how": "put back"}],
      "unasked_day": {"total": 14, "by_member": {"coder": 9, "writer": 5, "idle": 0}, "alert_at": 12}}
    """;

    static bool Same(IEnumerable<string>? a, params string[] b) => a != null && a.SequenceEqual(b);
    static bool Same(List<SafetyButton> a, params SafetyButton[] b) => a.SequenceEqual(b);

    static SafetyAlert Alert(string? sensor, string? kind, string? member = null, string? link = null, bool? putBack = false) =>
        new("i", null, sensor, null, "t", kind == null ? null : new SafetyAction(kind, member, link), putBack);

    public static void Run(Action<bool, string> check, string root)
    {
        // ---- decoding (Safety.swift testDecodesTheContract, testOddSafety..., testMissingOptionals...)
        var s = SafetyDetail.Parse(Sample)!;
        check(s.Checks?.Late == false && s.Checks.PeriodS == 300 && s.Checks.TookS == 0.4, "safety: checks decoded");
        check(Same(s.Alerts.Select(a => a.Id), "a3", "a2", "a1") && s.Alerts[1].CanPutBack == true && s.Alerts[2].Action?.Member == "coder",
              "safety: alerts with their actions");
        check(s.Changes.Count == 3 && s.Changes[0].Where == "root" && s.UnaskedDay?.ByMember?["coder"] == 9 && s.HasCritical,
              "safety: changes, unasked day, critical");
        var odd = SafetyDetail.Parse("""{"checks": 3, "alerts": "x", "changes": [1, {"path": "a"}]}""")!;
        check(odd.Checks == null && odd.Alerts.Count == 0 && Same(odd.Changes.Select(c => c.Path!), "a"), "safety: odd fields are left out, never the whole");
        check(SafetyDetail.From(System.Text.Json.JsonDocument.Parse("\"broken\"").RootElement) is { Checks: null, Alerts.Count: 0 },
              "safety: a safety that is not an object has no checks");
        var miss = SafetyDetail.Parse("""
            {"checks": {"last_at": null, "late": true},
             "alerts": [{"text": "no id"}, {"id": "x1", "sensor": "kit"}, {"id": "x2", "action": {"kind": 5}}]}
            """)!;
        check(miss.Checks?.Late == true && miss.Checks.LastAt == null && miss.Checks.TookS == null && Same(miss.Alerts.Select(a => a.Id), "x1", "x2")
              && miss.Alerts[0].Action == null && miss.Alerts[1].Action is { Kind: null } && miss.Changes.Count == 0
              && miss.UnaskedDay == null && !miss.HasCritical, "safety: missing optionals, an alert without an id dropped");
        check(SafetyDetail.Parse("not json") == null, "safety: an answer that is not JSON is null");
        var lone = SafetyDetail.Parse("""{"alerts": [{"id": "q", "text": "file \ud800 here"}]}""");
        check(lone?.Alerts.Count == 1 && lone.Alerts[0].Text == "file � here", "safety: a lone UTF-16 half does not lose the answer");
        var many = SafetyDetail.Parse("""{"alerts": [], "changes": [], "open_total": 61}""")!;
        check(many.TotalOpen == 61 && !many.AllShown, "safety: open total over the alerts sent: not all shown");
        check(SafetyRules.AlertsCaption(s) == "3 alerts" && SafetyRules.AlertsCaption(new SafetyDetail { Alerts = { s.Alerts[0] }, OpenTotal = 1 }) == "1 alert"
              && SafetyRules.AlertsCaption(new SafetyDetail { Alerts = { s.Alerts[0] }, OpenTotal = 4 }) == "1 of 4 alerts, most serious first",
              "safety: the caption over the cards");

        // the header's short form and back: the button's count follows the list
        var basic = new Safety();
        s.CopyTo(basic);
        check(basic.Alerts.Count == 3 && basic.Late == false && basic.LastAt == "2026-12-24T10:00:00Z" && Presenter.SafetySpoken(basic) == "Safety, 3 alerts",
              "safety: CopyTo keeps the header's count in step");
        // the Turtle window's one line (owner 2026-12-27; Mac SafetyAlertLine): the most serious alert, critical first
        var wOne = new Safety { Alerts = { new Safety.Alert { Id = "x", Severity = "info", Text = "  Shelly got a folder. " } } };
        var wTwo = new Safety { OpenTotal = 4, Alerts = { new Safety.Alert { Id = "x", Severity = "elevated", Text = "First." },
                                                         new Safety.Alert { Id = "y", Severity = "critical", Text = "Worst." } } };
        var wBare = new Safety { Alerts = { new Safety.Alert { Id = "z", Severity = "info" } } };
        check(Presenter.SafetyAlertLine(null) == null && Presenter.SafetyAlertLine(new Safety()) == null
              && Presenter.SafetyAlertLine(wOne) == "Safety alert: Shelly got a folder."
              && Presenter.SafetyAlertLine(wTwo) == "4 safety alerts: Worst." && Presenter.SafetyAlertLine(wBare) == "Safety alert.",
              "safety: the window's one line names the count and the most serious alert; nothing with no alerts");
        check(SafetyDetail.FromBasic(basic) is { Alerts.Count: 3, Checks.Late: false } fb && fb.Alerts[0].Action == null && SafetyDetail.FromBasic(null) == null,
              "safety: FromBasic shows the header's alerts before the place reads them");

        // ---- buttons (testButtons)
        check(Same(SafetyRules.Buttons(Alert("dna", "put_back", putBack: true)), SafetyButton.PutBack, SafetyButton.ThatWasMe, SafetyButton.Dismiss), "buttons: dna put back");
        check(Same(SafetyRules.Buttons(Alert("dna", "put_back", putBack: false)), SafetyButton.ThatWasMe, SafetyButton.Dismiss), "buttons: put back not possible");
        check(Same(SafetyRules.Buttons(Alert("dna", "put_back", putBack: null)), SafetyButton.ThatWasMe, SafetyButton.Dismiss), "buttons: put back unknown");
        check(Same(SafetyRules.Buttons(Alert("kit", "none")), SafetyButton.ThatWasMe, SafetyButton.Dismiss), "buttons: kit");
        check(Same(SafetyRules.Buttons(Alert("unasked", "pause_member", member: "coder")), SafetyButton.PauseMember("coder"), SafetyButton.ThatWasMe, SafetyButton.Dismiss), "buttons: pause a helper");
        check(Same(SafetyRules.Buttons(Alert("unasked", "pause_member")), SafetyButton.ThatWasMe, SafetyButton.Dismiss), "buttons: pause without a helper");
        check(Same(SafetyRules.Buttons(Alert("received", "pause_link", link: "L1")), SafetyButton.PauseLink("L1"), SafetyButton.Dismiss), "buttons: pause a connection");
        check(Same(SafetyRules.Buttons(Alert("received", "pause_link", link: "--all")), SafetyButton.Dismiss), "buttons: a connection read as an option is refused");
        check(Same(SafetyRules.Buttons(Alert("browser", "stop_browser")), SafetyButton.StopBrowser, SafetyButton.Dismiss), "buttons: stop the browser");
        check(Same(SafetyRules.Buttons(Alert("network", "none")), SafetyButton.Dismiss), "buttons: network");
        check(Same(SafetyRules.Buttons(Alert("grant", null)), SafetyButton.Dismiss), "buttons: grant");
        check(Same(SafetyRules.Buttons(Alert("browser", "clear_taint")), SafetyButton.Dismiss), "buttons: unknown action");
        check(Same(SafetyRules.Buttons(Alert("weather", "stop_browser")), SafetyButton.Dismiss), "buttons: unknown sensor");
        check(Same(SafetyRules.Buttons(Alert(null, "put_back", putBack: true)), SafetyButton.Dismiss), "buttons: no sensor");

        // labels and ids
        check(SafetyRules.Label(SafetyButton.PutBack) == "Put back the earlier version" && SafetyRules.Label(SafetyButton.PauseMember("coder")) == "Pause coder"
              && SafetyRules.Label(SafetyButton.PauseMember("root"), "Shelly") == "Pause Shelly" && SafetyRules.Label(SafetyButton.PauseLink("L1")) == "Pause this connection"
              && SafetyRules.Label(SafetyButton.StopBrowser) == "Stop using your browser" && SafetyRules.Label(SafetyButton.ThatWasMe) == "That was me"
              && SafetyRules.Label(SafetyButton.Dismiss) == "Dismiss", "labels: the Mac's words");
        var ids = new[] { SafetyButton.PutBack, SafetyButton.PauseMember("x"), SafetyButton.PauseLink("y"), SafetyButton.StopBrowser, SafetyButton.ThatWasMe, SafetyButton.Dismiss }
            .Select(b => b.IdPart).ToList();
        check(ids.Distinct().Count() == 6, "labels: every button kind has its own id");

        // ---- commands (testArguments)
        check(Same(SafetyRules.AckArgs("a1", true), "turtle", "immune", "ack", "a1", "--as", "expected", "--json")
              && Same(SafetyRules.AckArgs("a1", false), "turtle", "immune", "ack", "a1", "--as", "handled", "--json"), "args: ack");
        check(SafetyRules.AckArgs("all", true) == null && SafetyRules.AckArgs("--as", false) == null && SafetyRules.AckArgs("  ", false) == null, "args: ack refuses all, options, blanks");
        check(Same(SafetyRules.AckAllArgs, "turtle", "immune", "ack", "all", "--as", "handled", "--json"), "args: ack all");
        check(Same(SafetyRules.AckShownArgs(new[] { "a1", "a2" }), "turtle", "immune", "ack", "a1,a2", "--as", "handled", "--json"), "args: dismiss the shown alerts");
        check(SafetyRules.AckShownArgs(Array.Empty<string>()) == null && SafetyRules.AckShownArgs(new[] { "a1", "-x" }) == null
              && SafetyRules.AckShownArgs(new[] { "a1", "b,c" }) == null && SafetyRules.AckShownArgs(new[] { "all" }) == null, "args: dismiss shown refuses odd ids");
        check(Same(SafetyRules.PutBackArgs("a2"), "turtle", "immune", "put-back", "a2", "--json") && SafetyRules.PutBackArgs("-x") == null, "args: put back");
        check(Same(SafetyRules.CheckArgs, "turtle", "immune", "check", "--json") && Same(SafetyRules.StateArgs, "turtle", "immune", "app-state"), "args: check, read");
        check(Same(SafetyRules.PauseMemberArgs("coder"), "turtle", "hold", "coder") && Same(SafetyRules.ReleaseMemberArgs("coder"), "turtle", "release", "coder")
              && SafetyRules.PauseMemberArgs("") == null, "args: pause and release a helper");
        check(Same(SafetyRules.PauseLinkArgs("L1"), "turtle", "received", "pause-link", "L1", "--json") && SafetyRules.PauseLinkArgs("a\nb") == null, "args: pause a connection");
        check(Same(SafetyRules.StopBrowserArgs, "browser", "own", "stop"), "args: the Mac's stop browser (not run on Windows)");
        check(Same(SafetyRules.TaintArgs, "turtle", "taint", "--json") && Same(SafetyRules.ClearTaintArgs("coder"), "turtle", "clear-taint", "coder", "--json")
              && Same(SafetyRules.ClearTaintArgs("all"), "turtle", "clear-taint", "all", "--json") && SafetyRules.ClearTaintArgs("-x") == null, "args: safe mode");

        // ---- replies (testReplies, testPutBackWords)
        var q = Toolkit.DecodeReply<SafetyReply>(new CommandResult(0, """{"put_back": [], "changed_again": ["AGENTS.md"], "not_kept": ["big.md"]}""", "", false)).Value!;
        check(SafetyRules.PutBackDone(q.PutBack!, q.ChangedAgain, q.NotKept) == "Left as they are (changed again since): AGENTS.md. No earlier version was kept of: big.md.",
              "replies: put back's line");
        var c = Toolkit.DecodeReply<SafetyReply>(new CommandResult(0, """{"ok": true, "took_s": 1.5, "dna": []}""", "", false)).Value!;
        check(c.Ok == true && c.TookS == 1.5, "replies: check");
        check(Toolkit.DecodeReply<SafetyReply>(new CommandResult(0, """{"acked": ["a1", "a2"]}""", "", false)).Value?.Acked?.Count == 2, "replies: ack");
        check(SafetyRules.PutBackQuestion(1) == "Put back the earlier version of 1 file? What changed is replaced; the change is kept so you can see it in Recent changes."
              && SafetyRules.PutBackQuestion(3).StartsWith("Put back the earlier version of 3 files?") && SafetyRules.PutBackQuestion().StartsWith("Put back the earlier version of the changed files?"),
              "words: put back's question");
        check(SafetyRules.PutBackDone(new[] { "a", "b" }) == "Put back: a, b." && SafetyRules.PutBackDone(new[] { "a", "b", "c", "d", "e" }) == "Put back: a, b, c and 2 more."
              && SafetyRules.PutBackDone(Array.Empty<string>()).StartsWith("Nothing was put back"), "words: put back done");

        // ---- panel line, tone, health, status (testPanelLine, testGraceAndHealth, testStatusLine)
        var one = new SafetyDetail { Alerts = { Alert("kit", null) } };
        var two = new SafetyDetail { Alerts = { Alert("kit", null), Alert("dna", null) with { Id = "2" } } };
        check(SafetyRules.PanelLine(new SafetyDetail(), SafetyHealth.Fine) == null && SafetyRules.PanelLine(null, SafetyHealth.NotYet) == null
              && SafetyRules.PanelLine(one, SafetyHealth.Fine) == "1 safety alert" && SafetyRules.PanelLine(two, SafetyHealth.Fine) == "2 safety alerts"
              && SafetyRules.PanelLine(new SafetyDetail(), SafetyHealth.Late) == "Safety checks stopped"
              && SafetyRules.PanelLine(two, SafetyHealth.Late) == "Safety checks stopped · 2 safety alerts"
              && SafetyRules.PanelLine(null, SafetyHealth.Unreadable) == "Safety checks cannot be read", "panel line");
        check(SafetyRules.Tone("critical") == SafetyTone.Critical && SafetyRules.Tone("info") == SafetyTone.Info && SafetyRules.Tone(null) == SafetyTone.Elevated, "tone");
        var start = DateTimeOffset.FromUnixTimeSeconds(1_000_000);
        DateTimeOffset early = start.AddMinutes(14), later = start.AddMinutes(16);
        var withChecks = new SafetyDetail { Checks = new SafetyChecks { Late = false } };
        check(SafetyRules.Health(null, true, start, early) == SafetyHealth.NotYet && SafetyRules.Health(null, true, start, later) == SafetyHealth.Unreadable
              && SafetyRules.Health(null, false, start, later) == SafetyHealth.Fine && SafetyRules.Health(new SafetyDetail(), true, start, later) == SafetyHealth.Unreadable
              && SafetyRules.Health(new SafetyDetail { Checks = new SafetyChecks { Late = true } }, true, start, early) == SafetyHealth.Late
              && SafetyRules.Health(withChecks, true, start, early) == SafetyHealth.Fine, "health: grace, unreadable, late");
        var now = Presenter.Date("2026-12-24T10:03:00Z")!.Value;
        var ran = new SafetyDetail { Checks = new SafetyChecks { LastAt = "2026-12-24T10:00:00Z" } };
        check(SafetyRules.StatusLine(ran, SafetyHealth.Fine, now) == "Safety checks ran 3 min ago."
              && SafetyRules.StatusLine(new SafetyDetail(), SafetyHealth.Fine, now) == "Safety checks have not run yet."
              && SafetyRules.StatusLine(ran, SafetyHealth.Late, now) == "Turtle's safety checks stopped running."
              && SafetyRules.StatusLine(null, SafetyHealth.Unreadable, now) == "Safety checks cannot be read.", "status line");

        // ---- the stopped-checks notice (testLateNotice...)
        var w = new SafetyLateWatch();
        var t0 = DateTimeOffset.FromUnixTimeSeconds(2_000_000);
        check(!w.Update(SafetyHealth.Late, t0) && !w.Update(SafetyHealth.Late, t0.AddSeconds(5)) && !w.Update(SafetyHealth.Fine, t0.AddSeconds(10))
              && w.Update(SafetyHealth.Late, t0.AddSeconds(15)) && !w.Update(SafetyHealth.Late, t0.AddSeconds(20)) && !w.Update(null, t0.AddSeconds(25))
              && !w.Update(SafetyHealth.Fine, t0.AddSeconds(30)) && !w.Update(SafetyHealth.Late, t0.AddSeconds(60))
              && !w.Update(SafetyHealth.Fine, t0.AddSeconds(4000)) && w.Update(SafetyHealth.Late, t0.AddSeconds(4000)), "late notice: once on turning late, at most hourly");
        var w2 = new SafetyLateWatch();
        check(!w2.Update(SafetyHealth.NotYet, t0) && w2.WasLate == null && !w2.Update(SafetyHealth.Fine, t0) && !w2.Update(SafetyHealth.Unreadable, t0)
              && w2.WasLate == false && w2.Update(SafetyHealth.Late, t0), "late notice: grace and unreadable change nothing");

        // ---- words (testByWordsAndChangeLines, testUnaskedLine)
        check(SafetyRules.ByWords("coder") == "a task by coder" && SafetyRules.ByWords("root", "Shelly") == "a task by Shelly"
              && SafetyRules.ByWords("not a task") == "not a task" && SafetyRules.ByWords("you") == "you"
              && SafetyRules.ByWords(null) == null && SafetyRules.ByWords(" ") == null, "words: who made a change");
        var n10 = Presenter.Date("2026-12-24T10:00:00Z")!.Value;
        check(SafetyRules.ChangeLine(s.Changes[1], n10) == "members/coder/CLAUDE.md · added · a task by coder · 20 min ago"
              && SafetyRules.ChangeLine(new SafetyChange(null, null, "x", null), n10) == "x", "words: a change as one line");
        var u = SafetyRules.Unasked(s);
        check(u?.Line == "Work nobody asked for today: 14" && Same(u?.Helpers, "coder: 9", "writer: 5")
              && SafetyRules.Unasked(new SafetyDetail { UnaskedDay = new SafetyUnasked(0, null, null) }) == null && SafetyRules.Unasked(null) == null,
              "words: work nobody asked for");
        check(SafetyRules.Unasked(new SafetyDetail { UnaskedDay = new SafetyUnasked(3, new() { ["root"] = 2, ["b"] = 1 }, 12) }, "Shelly")?.Helpers[0] == "Shelly: 2",
              "words: the root helper is the turtle");

        // ---- safe mode
        var rows = SafetyRules.TaintRows("""{"members": [{"member": "coder", "reason": "read a received item"}, {"member": 4}, {"member": "x"}], "refs": 2}""");
        check(rows?.Count == 2 && rows[0] == ("coder", "read a received item") && rows[1] == ("x", ""), "safe mode: rows read leniently");
        check(SafetyRules.TaintRows("[]") == null && SafetyRules.TaintRows("nope") == null, "safe mode: not a list -> null");
        check(SafetyRules.ClearMessage("coder", 2) == "coder gets the internet and can change its own settings again, and the files it made in safe mode "
              + "open like your own files (2 in Artifacts are marked Made in safe mode). Clear it only if you trust what it read. "
              + "Instructions hidden in a file or page can still have steered what it made."
              && SafetyRules.ClearMessage("all", 0).StartsWith("Every helper gets the internet") && SafetyRules.ClearMessage("root", 0, "Shelly").StartsWith("Shelly gets"),
              "safe mode: what clearing lets go");

        // ---- Windows: what it refuses and says (owner decisions 2026-12-26)
        check(SafetyWindows.Refused(SafetyButton.StopBrowser, false) == SafetyWindows.StopBrowserRefused
              && new[] { SafetyButton.PutBack, SafetyButton.PauseMember("x"), SafetyButton.PauseLink("y"), SafetyButton.ThatWasMe, SafetyButton.Dismiss }.All(b => SafetyWindows.Refused(b, false) == null),
              "windows: without tasks without internet only Stop using your browser (a network-locked turn) is refused");
        check(SafetyWindows.Refused(SafetyButton.StopBrowser, true) == null, "windows: with tasks without internet, Stop using your browser runs");
        check(SafetyWindows.StopBrowserRefused.StartsWith("Refused on this PC") && SafetyWindows.StopBrowserRefused.Contains("administrator step"),
              "windows: the refusal says so and what it needs");
        check(SafetyWindows.Registry.Contains("environment variables") && SafetyWindows.Registry.Contains("setx") && SafetyWindows.Registry.Contains("opened recently")
              && SafetyWindows.Registry.Contains("Windows user settings") && SafetyWindows.Registry.Contains("saved passwords"),
              "windows: the registry sentence (owner-accepted)");
        check(SafetyWindows.Offline.Contains("refused on this PC") && SafetyWindows.Offline.Contains("safe mode") && SafetyWindows.Offline.Contains("your own browser")
              && SafetyWindows.OfflineReady.Contains("separate hidden Windows account") && SafetyWindows.OfflineReady.Contains("cannot reach the internet")
              && SafetyWindows.NameLookups.Contains("look up web addresses by name")
              && SafetyWindows.StrangerCode.Contains("refused on Windows") && SafetyWindows.StrangerCode.Contains("user settings")
              && !SafetyWindows.StrangerCode.Contains("same reason"), "windows: offline turns and stranger-code checks refused (each with its own reason)");
        var allNo = SafetyWindows.Lines(false);
        var allYes = SafetyWindows.Lines(true);
        check(allNo.Length == 9 && allNo.Distinct().Count() == 9 && allNo.Contains(SafetyWindows.Offline) && !allNo.Contains(SafetyWindows.OfflineReady)
              && allYes.Length == 10 && allYes.Distinct().Count() == 10 && allYes.Contains(SafetyWindows.OfflineReady) && allYes.Contains(SafetyWindows.NameLookups)
              && !allYes.Contains(SafetyWindows.Offline) && allNo.Where(t => t != SafetyWindows.Offline).All(allYes.Contains),
              "windows: the offline line follows the admin step (ready: the account and the name-lookup limit)");
        var All = allYes.Concat(allNo).Distinct().ToArray();
        check(All.Contains(SafetyWindows.MovedFiles) && All.Contains(SafetyWindows.LockedFiles)
              && All.Contains(SafetyWindows.Removable) && All.Contains(SafetyWindows.Network) && SafetyWindows.Removable.Contains("FAT or exFAT")
              && All.Contains(SafetyWindows.NetworkFolders) && SafetyWindows.NetworkFolders.Contains("network drive")
              && All.Contains(SafetyWindows.OtherPrograms)
              && SafetyWindows.LockedFiles.Contains("exact path") && SafetyWindows.LockedFiles.Contains(@"AppData\Local") && SafetyWindows.LockedFiles.Contains("another turtle"),
              "windows: the measured limits are all listed");
        check(All.All(t => t.Count(ch => ch == '.') <= 1 && t.EndsWith('.')), "windows: one sentence each");
        check(SafetyWindows.SafeModeLine(true) == null && SafetyWindows.SafeModeLine(false)!.Contains("starts no tasks until you clear safe mode"),
              "windows: the safe-mode line only while tasks without internet are not allowed");

        // no internal words in what a person reads (testNoInternalWordsInUIText, plus the Windows words)
        var shown = new List<string> { SafetyWords.Stopped, SafetyWords.Unreadable, SafetyWords.Help, SafetyWords.RunNow, SafetyWords.NotifyTitle,
            SafetyWords.ChangesTitle, SafetyWords.ChangesHelp, SafetyRules.PutBackQuestion(), SafetyRules.PutBackDone(Array.Empty<string>()),
            SafetyRules.SafeModeExplain, SafetyRules.SafeModeUnreadable, SafetyRules.ClearMessage("m", 1), SafetyWindows.Heading,
            SafetyWindows.SafeModeLine(false)!, SafetyWindows.StopBrowserRefused, OfflineTasks.NotSetUp, OfflineTasks.FirewallOff, OfflineTasks.Changed };
        shown.AddRange(All);
        shown.AddRange(new[] { SafetyButton.PutBack, SafetyButton.PauseMember("m"), SafetyButton.PauseLink("l"), SafetyButton.StopBrowser, SafetyButton.ThatWasMe, SafetyButton.Dismiss }
            .Select(b => SafetyRules.Label(b)));
        foreach (var t in shown)
            foreach (var word in new[] { "DNA", "immune", "sensor", "taint", "proxy", "kit", "AppContainer", "token", "ACL", "SID", "registry" })
                check(!Regex.IsMatch(t, @"\b" + word + @"\b", RegexOptions.IgnoreCase), $"words: no \"{word}\" in: {t}");

        // ---- the sample model: what the UI check drives (commands recorded, sample_safety answers)
        var sampleFile = Path.Combine(root, "win", "UiCheck", "sample_state.json");
        var m = AppModel.Sample(sampleFile, null);
        string Last() => string.Join(" ", m.Toolkit.Ran[^1].Args);
        check(m.ShownSafety?.Alerts.Count == 2 && m.ShownSafety.Alerts[0].Action == null, "model: before reading, the header's alerts (no actions)");
        m.UseSampleSafety(File.ReadAllText(sampleFile));
        m.LoadSafety(force: true).Wait();
        var d = m.SafetyDetail;
        check(Last() == "turtle immune app-state" && d?.Alerts.Count == 5 && Same(d.Alerts.Select(a => a.Id), "a3", "a4", "a1", "a5", "a2"),
              "model: the place reads `turtle immune app-state`");
        check(Presenter.SafetySpoken(m.State!.SafetyInfo) == "Safety, 5 alerts", "model: the Safety button's count follows the list");
        check(m.SafetyHealthNow() == SafetyHealth.Fine && SafetyRules.Unasked(d, m.TurtleName)?.Helpers[0] == "Shelly: 10" && d!.Changes.Count == 2,
              "model: health, unasked day, changes from the sample");
        var alert = (string id) => m.SafetyDetail!.Alerts.First(a => a.Id == id);
        // each sample alert's buttons
        check(Same(SafetyRules.Buttons(alert("a3")), SafetyButton.PutBack, SafetyButton.ThatWasMe, SafetyButton.Dismiss)
              && Same(SafetyRules.Buttons(alert("a4")), SafetyButton.StopBrowser, SafetyButton.Dismiss)
              && Same(SafetyRules.Buttons(alert("a1")), SafetyButton.PauseMember("root"), SafetyButton.ThatWasMe, SafetyButton.Dismiss)
              && Same(SafetyRules.Buttons(alert("a5")), SafetyButton.PauseLink("link-7f3a"), SafetyButton.Dismiss)
              && Same(SafetyRules.Buttons(alert("a2")), SafetyButton.Dismiss), "model: the sample alerts' buttons (what the UI check finds)");

        // refused on Windows: runs nothing, says why
        int before = m.Toolkit.Ran.Count;
        m.SafetyAct(SafetyButton.StopBrowser, alert("a4")).Wait();
        check(m.Toolkit.Ran.Count == before && m.SafetyNote == SafetyWindows.StopBrowserRefused && m.SafetyNoteIsError, "model: Stop using your browser runs nothing on Windows and says why");

        // with the installer's admin step (the toolkit says offline_tasks ready): Stop runs the Mac's command
        {
            var jj = System.Text.Json.Nodes.JsonNode.Parse(File.ReadAllText(sampleFile))!;
            jj["sample_own_browser"]!["offline_tasks"] = System.Text.Json.Nodes.JsonNode.Parse("""{"ready": true, "why": ""}""");
            var tmpS = Path.Combine(Path.GetTempPath(), "w8_offline_" + Guid.NewGuid().ToString("N") + ".json");
            File.WriteAllText(tmpS, jj.ToJsonString());
            try
            {
                var mr = AppModel.Sample(tmpS, null);
                mr.UseSampleSafety(File.ReadAllText(tmpS));
                mr.LoadSafety(force: true).Wait();
                mr.LoadCapabilities().Wait();
                check(mr.OfflineReady, "model: offline_tasks ready read from `turtle capabilities --json`");
                {
                    var jc = System.Text.Json.Nodes.JsonNode.Parse(File.ReadAllText(tmpS))!;
                    foreach (var row in jc["sample_own_browser"]!["capabilities"]!.AsArray().OfType<System.Text.Json.Nodes.JsonObject>())
                        if ((string?)row["id"] == "own_browser") { row["can_switch"] = true; row["status"] = "off"; }
                    var tmpC = Path.Combine(Path.GetTempPath(), "w8_switch_" + Guid.NewGuid().ToString("N") + ".json");
                    File.WriteAllText(tmpC, jc.ToJsonString());
                    try
                    {
                        var mc = AppModel.Sample(tmpC, null);
                        mc.LoadCapabilities().Wait();
                        int c0 = mc.Toolkit.Ran.Count;
                        check(OwnBrowserWin.CanSwitch(mc.OwnBrowserCap, mc.OfflineReady), "model: ready + can_switch -> switchable");
                        mc.SetOwnBrowserCapability("own_browser", true).Wait();
                        var rc = mc.Toolkit.Ran.Skip(c0).Select(r => string.Join(" ", r.Args)).ToList();
                        check(rc.Count > 0 && rc[0] == "turtle capabilities on own_browser" && mc.OwnBrowserCap?.On == true && mc.OfflineReady,
                              $"model: the switch runs `turtle capabilities on own_browser` and stays ready ({string.Join(" | ", rc)}; ready {mc.OfflineReady}, on {mc.OwnBrowserCap?.On})");
                    }
                    finally { File.Delete(tmpC); }
                }
                var a4 = mr.SafetyDetail!.Alerts.First(x => x.Id == "a4");
                int b0 = mr.Toolkit.Ran.Count;
                mr.SafetyAct(SafetyButton.StopBrowser, a4).Wait();
                var ranS = mr.Toolkit.Ran.Skip(b0).Select(r => string.Join(" ", r.Args)).ToList();
                check(ranS.Count > 0 && ranS[0] == "browser own stop" && mr.SafetyActed.GetValueOrDefault("a4") == "Shelly stopped using your browser."
                      && mr.SafetyNote == "Shelly stopped using your browser and stays off until you resume." && !mr.SafetyNoteIsError,
                      $"model: with tasks without internet, Stop using your browser runs `browser own stop` ({string.Join(" | ", ran)})");
            }
            finally { File.Delete(tmpS); }
        }

        // pause a helper, then let it work again
        m.SafetyAct(SafetyButton.PauseMember("root"), alert("a1")).Wait();
        check(m.Toolkit.Ran.Any(r => string.Join(" ", r.Args) == "turtle hold root") && m.SafetyActed.GetValueOrDefault("a1") == "Shelly is paused."
              && m.SafetyPaused == "root" && m.SafetyNote == "Shelly is paused: it does no work until you let it work again." && !m.SafetyNoteIsError && m.SafetyBusy == null,
              "model: Pause runs `turtle hold root`, the card and note say so");
        check(Last() == "turtle immune app-state", "model: the list is read again after an action");
        m.SafetyReleasePaused().Wait();
        check(m.Toolkit.Ran.Any(r => string.Join(" ", r.Args) == "turtle release root") && m.SafetyPaused == null && m.SafetyNote == "Shelly can work again.",
              "model: Let Shelly work again runs `turtle release root`");

        // pause a connection
        m.SafetyAct(SafetyButton.PauseLink("link-7f3a"), alert("a5")).Wait();
        check(m.Toolkit.Ran.Any(r => string.Join(" ", r.Args) == "turtle received pause-link link-7f3a --json") && m.SafetyActed.GetValueOrDefault("a5") == "This connection is paused.",
              "model: Pause this connection runs `turtle received pause-link <link> --json`");

        // put back
        m.SafetyPutBack(alert("a3")).Wait();
        check(m.Toolkit.Ran.Any(r => string.Join(" ", r.Args) == "turtle immune put-back a3 --json") && m.SafetyNote == "Put back: CLAUDE.md." && !m.SafetyNoteFromCheck, "model: Put back runs and says what it did (a note for Settings, not the window)");

        // That was me, Dismiss: ack; the card goes; the button's count follows
        m.SafetyAct(SafetyButton.ThatWasMe, alert("a3")).Wait();
        check(m.Toolkit.Ran.Any(r => string.Join(" ", r.Args) == "turtle immune ack a3 --as expected --json") && m.SafetyDetail!.Alerts.All(a => a.Id != "a3")
              && m.SafetyNote == null, "model: That was me acks as expected; the card goes");
        m.SafetyAct(SafetyButton.Dismiss, alert("a5")).Wait();
        check(m.Toolkit.Ran.Any(r => string.Join(" ", r.Args) == "turtle immune ack a5 --as handled --json") && !m.SafetyActed.ContainsKey("a5")
              && Presenter.SafetySpoken(m.State!.SafetyInfo) == "Safety, 3 alerts", "model: Dismiss acks as handled; the count follows");

        // Dismiss all: exactly the ids on the screen
        m.SafetyDismissAll().Wait();
        check(m.Toolkit.Ran.Any(r => string.Join(" ", r.Args) == "turtle immune ack a4,a1,a2 --as handled --json") && m.SafetyDetail!.Alerts.Count == 0
              && m.SafetyActed.Count == 0, "model: Dismiss all acks exactly the shown alerts");

        // Run them now
        m.RunSafetyChecks().Wait();
        check(m.Toolkit.Ran.Any(r => string.Join(" ", r.Args) == "turtle immune check --json") && m.SafetyNote == "The safety checks ran just now." && m.SafetyNoteFromCheck, "model: Run them now");
        m.ForgetSafetyDetail();
        check(m.SafetyDetail == null && m.ShownSafety != null, "model: Settings reopening forgets the old whole object; app-state's short form stands in");
        m.LoadSafety(force: true).Wait();

        // safe mode: list, clear
        m.LoadSafeMode(force: true).Wait();
        check(Last() == "turtle taint --json" && m.SafeModeRows?.Count == 1 && m.SafeModeRows[0].Member == "researcher" && !m.SafeModeUnreadable,
              "model: safe mode reads `turtle taint --json`");
        m.ClearSafeMode("researcher").Wait();
        check(m.Toolkit.Ran.Any(r => string.Join(" ", r.Args) == "turtle clear-taint researcher --json") && m.SafeModeRows?.Count == 0 && m.SafeModeProblem == null,
              "model: Clear Safe Mode runs `turtle clear-taint <helper> --json` and the list is read again");

        // an alert the toolkit cannot act on, and a failing command, say so
        m.SafetyAct(SafetyButton.PauseMember("-x"), new SafetyAlert("z", null, "unasked", null, "t")).Wait();
        check(m.SafetyNote == "That didn't work: " + SafetyWords.CannotAct && m.SafetyNoteIsError, "model: an alert without a usable helper says so");
        var prev = m.Toolkit.SampleReply;
        m.Toolkit.SampleReply = a => a.Count > 1 && a[1] == "hold" ? new CommandResult(1, "", "[organism] error: no such helper", false) : prev!(a);
        m.SafetyAct(SafetyButton.PauseMember("ghost"), new SafetyAlert("g", null, "unasked", null, "t")).Wait();
        check(m.SafetyNote == "That didn't work: No such helper" && m.SafetyNoteIsError && !m.SafetyActed.ContainsKey("g"), "model: the toolkit's own words when a command fails");
        m.Toolkit.SampleReply = prev;

        // outside sample mode nothing is hooked
        var real = new AppModel(new Toolkit("kit"), new AppConfig());
        real.UseSampleSafety(File.ReadAllText(sampleFile));
        check(real.Toolkit.SampleReply == null, "model: sample answers only in sample mode");
    }
}
