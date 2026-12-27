using System.Text.Json;

namespace TurtleCore;

// 0.2 M4: Turtle's safety checks, ported from mac/Sources/TurtleCore/Safety.swift (core/turtle/immune.py app_state()
// is the contract). The toolkit runs the checks and keeps one list of alerts in plain words, each with one suggested
// action; the app shows them, runs the action the person picks, and says when the checks stopped. Everything that can
// be decided without WinUI lives here and is tested on the box: decoding, which buttons an alert gets, the command
// arguments, the words, and what Windows refuses in this beta (SafetyWindows).
//
// AppState.Safety (the app-state "safety" object) keeps only what the header needs. The Safety place reads the whole
// object with `turtle immune app-state` (the same object, with each alert's action, the recent changes and the work
// nobody asked for) into SafetyDetail.

/// `turtle immune app-state` (= app-state's "safety"), decoded leniently like Safety.swift: a field of the wrong type
/// is left out, an alert without an id is dropped, the rest is kept.
public sealed class SafetyDetail
{
    public int? V { get; set; }
    public SafetyChecks? Checks { get; set; }
    public List<SafetyAlert> Alerts { get; set; } = new();
    public List<SafetyChange> Changes { get; set; } = new();
    public SafetyUnasked? UnaskedDay { get; set; }
    public int? OpenTotal { get; set; }

    public bool HasCritical => Alerts.Any(a => a.Severity == "critical");
    /// Open alerts in all (at least the ones sent).
    public int TotalOpen => Math.Max(OpenTotal ?? 0, Alerts.Count);
    /// "Dismiss all" only when every open alert is on the screen: the person never dismisses what they did not see.
    public bool AllShown => TotalOpen <= Alerts.Count;

    static string? Str(JsonElement o, string k) =>
        o.ValueKind == JsonValueKind.Object && o.TryGetProperty(k, out var v) && v.ValueKind == JsonValueKind.String ? v.GetString() : null;
    static bool? Bool(JsonElement o, string k) =>
        o.ValueKind == JsonValueKind.Object && o.TryGetProperty(k, out var v) && (v.ValueKind == JsonValueKind.True || v.ValueKind == JsonValueKind.False)
            ? v.GetBoolean() : null;
    static int? Int(JsonElement o, string k) =>
        o.ValueKind == JsonValueKind.Object && o.TryGetProperty(k, out var v) && v.ValueKind == JsonValueKind.Number && v.TryGetInt32(out var n) ? n : null;
    static double? Dbl(JsonElement o, string k) =>
        o.ValueKind == JsonValueKind.Object && o.TryGetProperty(k, out var v) && v.ValueKind == JsonValueKind.Number && v.TryGetDouble(out var n) ? n : null;
    static JsonElement? Obj(JsonElement o, string k) =>
        o.ValueKind == JsonValueKind.Object && o.TryGetProperty(k, out var v) && v.ValueKind == JsonValueKind.Object ? v : null;

    /// The toolkit's answer (null: not one JSON object). A "safety" that is not an object decodes as one with no
    /// checks, as on the Mac (shown as "cannot be read" after the grace).
    public static SafetyDetail? Parse(string text)
    {
        foreach (var t in Toolkit.JsonCandidates(text))
        {
            try
            {
                using var d = JsonDocument.Parse(Json.Clean(t));
                return From(d.RootElement);
            }
            catch (JsonException) { }
        }
        return null;
    }

    public static SafetyDetail From(JsonElement o)
    {
        var s = new SafetyDetail();
        if (o.ValueKind != JsonValueKind.Object) return s;
        s.V = Int(o, "v");
        if (Obj(o, "checks") is JsonElement c)
            s.Checks = new SafetyChecks { LastAt = Str(c, "last_at"), Late = Bool(c, "late"), TookS = Dbl(c, "took_s"), PeriodS = Int(c, "period_s") };
        s.OpenTotal = Int(o, "open_total");
        if (o.TryGetProperty("alerts", out var a) && a.ValueKind == JsonValueKind.Array)
            foreach (var e in a.EnumerateArray())
            {
                if (Str(e, "id") is not string id) continue;
                SafetyAction? act = Obj(e, "action") is JsonElement ae
                    ? new SafetyAction(Str(ae, "kind"), Str(ae, "member"), Str(ae, "link")) : null;
                s.Alerts.Add(new SafetyAlert(id, Str(e, "at"), Str(e, "sensor"), Str(e, "severity"), Str(e, "text"), act, Bool(e, "can_put_back")));
            }
        if (o.TryGetProperty("changes", out var ch) && ch.ValueKind == JsonValueKind.Array)
            foreach (var e in ch.EnumerateArray())
                if (e.ValueKind == JsonValueKind.Object)
                    s.Changes.Add(new SafetyChange(Str(e, "at"), Str(e, "by"), Str(e, "path"), Str(e, "how"), Str(e, "where")));
        if (Obj(o, "unasked_day") is JsonElement u)
        {
            Dictionary<string, int>? by = null;
            if (Obj(u, "by_member") is JsonElement bm)
            {
                by = new();
                bool ok = true;
                foreach (var p in bm.EnumerateObject())
                {
                    if (p.Value.ValueKind == JsonValueKind.Number && p.Value.TryGetInt32(out var n)) by[p.Name] = n;
                    else ok = false;
                }
                if (!ok) by = null;     // Swift decodes [String: Int] whole or not at all
            }
            s.UnaskedDay = new SafetyUnasked(Int(u, "total"), by, Int(u, "alert_at"));
        }
        return s;
    }

    /// The header's view of the same object (app-state's "safety", kept short by AppState.Safety).
    public static SafetyDetail? FromBasic(Safety? b)
    {
        if (b == null) return null;
        var s = new SafetyDetail { OpenTotal = b.OpenTotal };
        if (b.Late != null || b.LastAt != null) s.Checks = new SafetyChecks { Late = b.Late, LastAt = b.LastAt };
        foreach (var a in b.Alerts) s.Alerts.Add(new SafetyAlert(a.Id, a.At, a.Sensor, a.Severity, a.Text, null, null));
        return s;
    }

    /// Writes what the header shows into app-state's short form (so the Safety button's count agrees with the list).
    public void CopyTo(Safety b)
    {
        b.Late = Checks?.Late;
        b.LastAt = Checks?.LastAt;
        b.OpenTotal = OpenTotal;
        b.Alerts = Alerts.Select(a => new Safety.Alert { Id = a.Id, At = a.At, Sensor = a.Sensor, Severity = a.Severity, Text = a.Text }).ToList();
    }
}

public sealed class SafetyChecks
{
    public string? LastAt { get; set; }
    public bool? Late { get; set; }
    public double? TookS { get; set; }
    public int? PeriodS { get; set; }
}

/// What the alert suggests: put_back | pause_member | pause_link | stop_browser | none (anything else: none).
public sealed record SafetyAction(string? Kind, string? Member = null, string? Link = null);

public sealed record SafetyAlert(string Id, string? At, string? Sensor, string? Severity, string? Text,
                                 SafetyAction? Action = null, bool? CanPutBack = null);

/// A recent change to the files that make the turtle itself. By: a helper id | "not a task" | "you".
public sealed record SafetyChange(string? At, string? By, string? Path, string? How, string? Where = null);

/// Work nobody asked for in the last day: total, per helper, and the count that raises an alert.
public sealed record SafetyUnasked(int? Total, Dictionary<string, int>? ByMember, int? AlertAt);

public enum SafetyButtonKind { PutBack, PauseMember, PauseLink, StopBrowser, ThatWasMe, Dismiss }

/// What the person can press on an alert card, in the order shown (Arg: the helper or connection).
public sealed record SafetyButton(SafetyButtonKind Kind, string? Arg = null)
{
    public static readonly SafetyButton PutBack = new(SafetyButtonKind.PutBack);
    public static readonly SafetyButton StopBrowser = new(SafetyButtonKind.StopBrowser);
    public static readonly SafetyButton ThatWasMe = new(SafetyButtonKind.ThatWasMe);
    public static readonly SafetyButton Dismiss = new(SafetyButtonKind.Dismiss);
    public static SafetyButton PauseMember(string m) => new(SafetyButtonKind.PauseMember, m);
    public static SafetyButton PauseLink(string l) => new(SafetyButtonKind.PauseLink, l);

    /// The part of a button's AutomationId after "alert-<id>-".
    public string IdPart => Kind switch
    {
        SafetyButtonKind.PutBack => "put-back",
        SafetyButtonKind.PauseMember => "pause",
        SafetyButtonKind.PauseLink => "pause-link",
        SafetyButtonKind.StopBrowser => "stop-browser",
        SafetyButtonKind.ThatWasMe => "that-was-me",
        _ => "dismiss",
    };
}

/// How the checks are doing, as the app sees them.
public enum SafetyHealth
{
    /// the checks ran on time (or have not had to run yet)
    Fine,
    /// no safety object yet, in the first minutes after the app started: say nothing
    NotYet,
    /// no safety object after the grace: "Safety checks cannot be read."
    Unreadable,
    /// the checks' heartbeat is older than two periods: "Turtle's safety checks stopped running."
    Late,
}

public enum SafetyTone { Critical, Elevated, Info }

public static class SafetyWords
{
    public const string Stopped = "Turtle's safety checks stopped running.";
    public const string Unreadable = "Safety checks cannot be read.";
    public const string Help = "They run every 5 minutes in Turtle's background service. If this stays, quit Turtle and open it again.";
    public const string RunNow = "Run them now";
    public const string NotifyTitle = "Turtle's safety checks stopped running";
    public const string ChangesTitle = "Recent changes to who Turtle is";
    public const string ChangesHelp = "The files that make your turtle who it is: its instructions, its helpers and its rules.";
    public const string NoAlerts = "No safety alerts.";
    public const string CannotAct = "That alert can't be acted on from here.";
    public const string NoAnswer = "Turtle didn't respond. Try again in a moment.";
}

/// What Windows does differently in this beta, in the words the Safety place, the README and the tester notes quote
/// (owner decisions 2026-12-26; measured in the W4c review). One sentence each, no jargon. What depends on the
/// installer's one administrator step (tasks without internet, lib/win/winlocked.py) takes `offlineReady`: the
/// toolkit's word (`turtle capabilities --json` offline_tasks.ready; unknown = not ready, fail closed).
public static class SafetyWindows
{
    public const string Heading = "What tasks can reach on Windows";

    /// Owner-accepted: must appear in Safety and the README. A task's token passes the access lists of the person's
    /// whole user registry (HKCU), not only Environment and RecentDocs (review text r1 MJ3); "registry" is not a word
    /// a person reads here, so it is "your Windows user settings".
    public const string Registry = "Tasks can read your Windows user settings, as tasks on a Mac can read your shell "
        + "settings: your environment variables (also keys set with setx), the lists of files and folders you opened "
        + "recently, and settings other programs keep there, which for a few programs include saved passwords.";

    /// Without the admin step: turns that must run with the internet off (safe mode, your own browser) are refused,
    /// never run with it on.
    public const string Offline = "Tasks that must run with their internet off (a helper in safe mode after reading "
        + "something another turtle sent, or work in your own browser) are refused on this PC: they do not run, rather "
        + "than run with the internet on, until you allow tasks without internet when you install Turtle.";

    /// With the admin step (measured on CI: internet by address and by name refused, Turtle's own local services
    /// reached, the person's Documents and Turtle's private files refused; plan s10 net-lock records).
    public const string OfflineReady = "Tasks that must run with their internet off (a helper in safe mode, or work in "
        + "your own browser) run as a separate hidden Windows account, \"Coherent Turtle tasks\", that cannot reach "
        + "the internet or your local network and cannot open the files in your user folder; Turtle lets it into your "
        + "turtle's folder and the folders you add.";

    /// The stated limit of that account (Windows' name lookups run on its behalf; owner wall 2026-12-27).
    public const string NameLookups = "Such a task can still look up web addresses by name, because Windows does those "
        + "lookups for it, which a task could misuse to send a little information out.";

    /// The check's own confinement has no network; its self-test finds the user registry readable and fails closed
    /// (confine_attack KNOWN_OPEN, plan s10 W3d).
    public const string StrangerCode = "Checks of code from turtles you do not know are refused on Windows in this beta: "
        + "Windows cannot yet keep that code away from your user settings, so it does not run.";

    public const string MovedFiles = "A file moved into a private folder, such as Documents, keeps the access it had "
        + "before, so tasks may still read it.";

    /// winturn.py limits: protected-list items in the unlabelled known folders (NO_LABEL), in AppData\Local outside the
    /// labelled places, and in another organism's or a given folder (r4 m3).
    public const string LockedFiles = "A file with access settings of its own, set by another program, can still be read "
        + "by a task that knows its exact path if it is in Documents, Desktop, Downloads, Pictures, Music, Videos, OneDrive "
        + "or another folder Windows makes for you, in your app data folder (AppData\\Local), or in a folder another turtle "
        + "on this PC uses.";

    /// Folder redirection to a file server: the server checks the person's network logon (review r4 MJ3, not fixed).
    public const string NetworkFolders = "If Windows keeps your Documents, Desktop or app data on a network drive (some "
        + "work and school PCs do), tasks can read and change them there, because the network drive does not see "
        + "Turtle's limits.";

    public const string Removable = "USB sticks and memory cards formatted FAT or exFAT cannot hold access rules, so "
        + "tasks can write to them.";

    /// Other programs' named pipes with the default access list (plan s10 known limits).
    public const string OtherPrograms = "A task can connect to some other programs running on this PC that accept "
        + "connections from anyone on it.";

    public const string Network = "Other tasks can reach the internet and this PC's network.";

    /// In the order shown under Heading.
    public static string[] Lines(bool offlineReady) => offlineReady
        ? new[] { Registry, OfflineReady, NameLookups, StrangerCode, MovedFiles, LockedFiles, NetworkFolders, Removable, OtherPrograms, Network }
        : new[] { Registry, Offline, StrangerCode, MovedFiles, LockedFiles, NetworkFolders, Removable, OtherPrograms, Network };

    /// The safe-mode part of Safety, on Windows: only while tasks without internet are not allowed here (null: as on
    /// the Mac, a helper in safe mode works with its internet off).
    public static string? SafeModeLine(bool offlineReady) => offlineReady ? null
        : "On this PC a helper in safe mode starts no tasks until you clear safe mode, or until you run the installer "
          + "again and allow tasks without internet.";

    /// Next to "Stop using your browser" and "Use your own browser" while browser work cannot run here.
    public const string StopBrowserRefused = "Refused on this PC: work in your own browser must run with its internet "
        + "off, which needs the one-time administrator step when you install Turtle, so Turtle does not use your browser here.";

    /// The sentence a button gets when Windows refuses it (null: it runs as on the Mac). Stop using your browser is
    /// refused only while browser turns are (no browser alert can arise then; the browser bar's own Stop runs
    /// `browser own stop`, which only lets go); with the admin step it runs the Mac's command.
    public static string? Refused(SafetyButton b, bool offlineReady) =>
        b.Kind == SafetyButtonKind.StopBrowser && !offlineReady ? StopBrowserRefused : null;
}

public static class SafetyRules
{
    /// The checks run every 5 minutes; for this long after the app started a missing "safety" is not shown.
    public static readonly TimeSpan Grace = TimeSpan.FromMinutes(15);
    /// A stopped-checks notice is posted at most this often (the checks may stop and start again).
    public static readonly TimeSpan NotifyEvery = TimeSpan.FromHours(1);
    public static readonly HashSet<string> KnownSensors = new() { "dna", "kit", "unasked", "network", "browser", "received", "grant" };
    /// "That was me" (the change or the work was expected) is offered only for these.
    public static readonly HashSet<string> ExpectedSensors = new() { "dna", "kit", "unasked" };

    /// stateRead: whether app-state itself was read (not read: the app's other lines already say Turtle is not
    /// answering, so nothing is said here).
    public static SafetyHealth Health(SafetyDetail? s, bool stateRead, DateTimeOffset appStarted, DateTimeOffset now)
    {
        if (!stateRead) return SafetyHealth.Fine;
        if (s?.Checks is not SafetyChecks c) return now - appStarted < Grace ? SafetyHealth.NotYet : SafetyHealth.Unreadable;
        return c.Late == true ? SafetyHealth.Late : SafetyHealth.Fine;
    }

    /// The Safety place's one-line status.
    public static string StatusLine(SafetyDetail? s, SafetyHealth health, DateTimeOffset now) => health switch
    {
        SafetyHealth.Late => SafetyWords.Stopped,
        SafetyHealth.Unreadable => SafetyWords.Unreadable,
        SafetyHealth.NotYet => "Safety checks have not run yet.",
        _ => s?.Checks?.LastAt is string at && Presenter.Date(at) != null
            ? "Safety checks ran " + Presenter.Ago(at, now) + "." : "Safety checks have not run yet.",
    };

    /// The buttons of one alert card: its action (when the toolkit gave what it needs), "That was me" for changes and
    /// work that may have been the person's, and "Dismiss" always. An unknown kind of alert gets "Dismiss" only.
    public static List<SafetyButton> Buttons(SafetyAlert a)
    {
        var sensor = a.Sensor ?? "";
        if (!KnownSensors.Contains(sensor)) return new() { SafetyButton.Dismiss };
        var o = new List<SafetyButton>();
        switch (a.Action?.Kind ?? "none")
        {
            case "put_back":
                if (a.CanPutBack == true) o.Add(SafetyButton.PutBack);
                break;
            case "pause_member":
                if (Argument(a.Action?.Member) is string m) o.Add(SafetyButton.PauseMember(m));
                break;
            case "pause_link":
                if (Argument(a.Action?.Link) is string l) o.Add(SafetyButton.PauseLink(l));
                break;
            case "stop_browser":
                o.Add(SafetyButton.StopBrowser);
                break;
        }
        if (ExpectedSensors.Contains(sensor)) o.Add(SafetyButton.ThatWasMe);
        o.Add(SafetyButton.Dismiss);
        return o;
    }

    /// A button's words. turtle: what the person calls their turtle (the root helper is the turtle itself).
    public static string Label(SafetyButton b, string turtle = Presenter.DefaultName) => b.Kind switch
    {
        SafetyButtonKind.PutBack => "Put back the earlier version",
        SafetyButtonKind.PauseMember => "Pause " + MemberWords(b.Arg ?? "", turtle),
        SafetyButtonKind.PauseLink => "Pause this connection",
        SafetyButtonKind.StopBrowser => "Stop using your browser",
        SafetyButtonKind.ThatWasMe => "That was me",
        _ => "Dismiss",
    };

    /// A helper's name as shown: the root helper is the turtle itself.
    public static string MemberWords(string id, string turtle = Presenter.DefaultName) => id == "root" ? turtle : id;

    static string TrimSpaces(string s) => s.Trim(' ', '\t', ' ', ' ', ' ', ' ', ' ', ' ', ' ',
        ' ', ' ', ' ', ' ', ' ', ' ', ' ', '　', ' ');

    /// Who made a change: "a task by <helper>", "not a task", "you" (null when the toolkit did not say).
    public static string? ByWords(string? by, string turtle = Presenter.DefaultName)
    {
        if (by == null) return null;
        var b = TrimSpaces(by);
        if (b.Length == 0) return null;
        return b switch { "not a task" => "not a task", "you" => "you", _ => "a task by " + MemberWords(b, turtle) };
    }

    /// One change as one line: "CLAUDE.md · changed · a task by coder · 3 min ago".
    public static string ChangeLine(SafetyChange c, DateTimeOffset now, string turtle = Presenter.DefaultName)
    {
        var ago = Presenter.Ago(c.At, now);
        return string.Join(" · ", new[] { c.Path, c.How, ByWords(c.By, turtle), ago.Length == 0 ? null : ago }
            .Where(x => !string.IsNullOrEmpty(x)));
    }

    /// "Work nobody asked for today: N" and per helper, most first (null when there was none).
    public static (string Line, List<string> Helpers)? Unasked(SafetyDetail? s, string turtle = Presenter.DefaultName)
    {
        if (s?.UnaskedDay is not SafetyUnasked u || u.Total is not int n || n <= 0) return null;
        var rows = (u.ByMember ?? new()).Where(kv => kv.Value > 0)
            .OrderByDescending(kv => kv.Value).ThenBy(kv => kv.Key, StringComparer.Ordinal)
            .Select(kv => MemberWords(kv.Key, turtle) + ": " + kv.Value).ToList();
        return ($"Work nobody asked for today: {n}", rows);
    }

    public static SafetyTone Tone(string? severity) => severity switch
    {
        "critical" => SafetyTone.Critical,
        "info" => SafetyTone.Info,
        _ => SafetyTone.Elevated,
    };

    /// The Turtle window's one line (null: nothing to say, the line is not shown).
    public static string? PanelLine(SafetyDetail? s, SafetyHealth health)
    {
        var n = s?.TotalOpen ?? 0;
        var alerts = n == 1 ? "1 safety alert" : $"{n} safety alerts";
        return health switch
        {
            SafetyHealth.Late => n > 0 ? "Safety checks stopped · " + alerts : "Safety checks stopped",
            SafetyHealth.Unreadable => "Safety checks cannot be read",
            _ => n > 0 ? alerts : null,
        };
    }

    /// The caption over the cards: "2 alerts", or "50 of 80 alerts, most serious first" when not all are sent.
    public static string AlertsCaption(SafetyDetail s) =>
        s.AllShown ? (s.Alerts.Count == 1 ? "1 alert" : $"{s.Alerts.Count} alerts")
                   : $"{s.Alerts.Count} of {s.TotalOpen} alerts, most serious first";

    /// Put back's question (title, then message); files: how many files it would put back when known.
    public static string PutBackTitle(int? files = null)
    {
        var what = files is int n && n > 0 ? (n == 1 ? "1 file" : $"{n} files") : "the changed files";
        return $"Put back the earlier version of {what}?";
    }

    public const string PutBackMessage = "What changed is replaced; the change is kept so you can see it in Recent changes.";

    public static string PutBackQuestion(int? files = null) => PutBackTitle(files) + " " + PutBackMessage;

    /// What put back did, in one short line.
    public static string PutBackDone(IReadOnlyList<string> paths, IReadOnlyList<string>? changedAgain = null, IReadOnlyList<string>? notKept = null)
    {
        static string List(IReadOnlyList<string> p) => string.Join(", ", p.Take(3)) + (p.Count > 3 ? $" and {p.Count - 3} more" : "");
        changedAgain ??= Array.Empty<string>();
        notKept ??= Array.Empty<string>();
        var o = paths.Count == 0 ? "" : "Put back: " + List(paths) + ".";
        if (changedAgain.Count > 0) o += (o.Length == 0 ? "" : " ") + "Left as they are (changed again since): " + List(changedAgain) + ".";
        if (notKept.Count > 0) o += (o.Length == 0 ? "" : " ") + "No earlier version was kept of: " + List(notKept) + ".";
        return o.Length == 0 ? "Nothing was put back: no earlier version was kept." : o;
    }

    // ---- commands (each one an existing toolkit command; `organism` is added by Toolkit.Run)

    /// An id, helper or connection as one argument: never empty, never read as an option.
    public static string? Argument(string? raw)
    {
        var s = raw?.Trim();
        if (string.IsNullOrEmpty(s) || s.StartsWith('-') || s.Contains('\n')) return null;
        return s;
    }

    public static readonly string[] StateArgs = { "turtle", "immune", "app-state" };

    public static string[]? AckArgs(string id, bool expected) =>
        Argument(id) is string i && i != "all"
            ? new[] { "turtle", "immune", "ack", i, "--as", expected ? "expected" : "handled", "--json" } : null;

    public static readonly string[] AckAllArgs = { "turtle", "immune", "ack", "all", "--as", "handled", "--json" };

    /// Dismiss exactly the alerts on the screen (one argument, ids joined by commas): one that arrived after the
    /// person looked stays open. null when there is nothing valid to send.
    public static string[]? AckShownArgs(IReadOnlyList<string> ids)
    {
        var ok = ids.Select(Argument).Where(x => x != null && x != "all" && !x.Contains(',')).Select(x => x!).ToList();
        if (ok.Count == 0 || ok.Count != ids.Count) return null;
        return new[] { "turtle", "immune", "ack", string.Join(",", ok), "--as", "handled", "--json" };
    }

    public static string[]? PutBackArgs(string id) =>
        Argument(id) is string i ? new[] { "turtle", "immune", "put-back", i, "--json" } : null;

    public static readonly string[] CheckArgs = { "turtle", "immune", "check", "--json" };

    public static string[]? PauseMemberArgs(string member) =>
        Argument(member) is string m ? new[] { "turtle", "hold", m } : null;

    /// Undo of pause_member.
    public static string[]? ReleaseMemberArgs(string member) =>
        Argument(member) is string m ? new[] { "turtle", "release", m } : null;

    /// `turtle received pause-link <link> --json` (Toolkit.receivedArguments on the Mac).
    public static string[]? PauseLinkArgs(string link) =>
        Argument(link) is string l ? new[] { "turtle", "received", "pause-link", l, "--json" } : null;

    /// The Mac's OwnBrowser.stopArgs (refused on Windows while tasks without internet are not allowed: SafetyWindows.Refused).
    public static readonly string[] StopBrowserArgs = { "browser", "own", "stop" };

    // ---- safe mode (SafeModeSection on the Mac)

    public static readonly string[] TaintArgs = { "turtle", "taint", "--json" };

    public static string[]? ClearTaintArgs(string member) =>
        Argument(member) is string m ? new[] { "turtle", "clear-taint", m, "--json" } : null;

    public const string SafeModeTitle = "In safe mode";
    public const string SafeModeExplain = "These read something they did not make. Until you clear it they have no internet, "
        + "cannot change their own instructions or settings, and what they made opens as a preview only.";
    public const string SafeModeUnreadable = "The safe-mode record cannot be read, so every helper works in safe mode.";
    public const string ClearTitle = "Clear safe mode?";

    public static string SafeModeWho(string member, string turtle = Presenter.DefaultName) =>
        member == "all" ? "Every helper" : MemberWords(member, turtle);

    /// What clearing lets go, said before the person clears (held: Artifacts made in safe mode).
    public static string ClearMessage(string member, int held, string turtle = Presenter.DefaultName)
    {
        var h = held > 0 ? $" ({held} in Artifacts are marked Made in safe mode)" : "";
        return SafeModeWho(member, turtle) + " gets the internet and can change its own settings again, and the files it "
            + "made in safe mode open like your own files" + h + ". "
            + "Clear it only if you trust what it read. Instructions hidden in a file or page can still have steered what it made.";
    }

    /// `turtle taint --json`: the helpers in safe mode and why (null: the answer is not a list).
    public static List<(string Member, string Reason)>? TaintRows(string text)
    {
        foreach (var t in Toolkit.JsonCandidates(text))
        {
            try
            {
                using var d = JsonDocument.Parse(Json.Clean(t));
                if (d.RootElement.ValueKind != JsonValueKind.Object || !d.RootElement.TryGetProperty("members", out var ms)
                    || ms.ValueKind != JsonValueKind.Array) continue;
                var o = new List<(string, string)>();
                foreach (var x in ms.EnumerateArray())
                    if (x.ValueKind == JsonValueKind.Object && x.TryGetProperty("member", out var id) && id.ValueKind == JsonValueKind.String)
                        o.Add((id.GetString()!, x.TryGetProperty("reason", out var r) && r.ValueKind == JsonValueKind.String ? r.GetString()! : ""));
                return o;
            }
            catch (JsonException) { }
        }
        return null;
    }
}

/// `immune ack|put-back|check --json` replies.
public sealed class SafetyReply
{
    [System.Text.Json.Serialization.JsonPropertyName("acked")] public List<string>? Acked { get; set; }
    [System.Text.Json.Serialization.JsonPropertyName("put_back")] public List<string>? PutBack { get; set; }
    [System.Text.Json.Serialization.JsonPropertyName("changed_again")] public List<string>? ChangedAgain { get; set; }
    [System.Text.Json.Serialization.JsonPropertyName("not_kept")] public List<string>? NotKept { get; set; }
    [System.Text.Json.Serialization.JsonPropertyName("ok")] public bool? Ok { get; set; }
    [System.Text.Json.Serialization.JsonPropertyName("took_s")] public double? TookS { get; set; }
}

/// One notice when the checks stop (fine -> late), remembered in memory only: the first read only records, and a
/// notice is posted at most once an hour.
public sealed class SafetyLateWatch
{
    public bool? WasLate { get; private set; }
    public DateTimeOffset? PostedAt { get; private set; }

    /// health null (app-state was not read), NotYet and Unreadable change nothing. Returns whether to post now.
    public bool Update(SafetyHealth? health, DateTimeOffset now)
    {
        if (health is not SafetyHealth h || (h != SafetyHealth.Fine && h != SafetyHealth.Late)) return false;
        var late = h == SafetyHealth.Late;
        var was = WasLate;
        WasLate = late;
        if (!late || was != false) return false;
        if (PostedAt is DateTimeOffset p && now - p < SafetyRules.NotifyEvery) return false;
        PostedAt = now;
        return true;
    }
}
