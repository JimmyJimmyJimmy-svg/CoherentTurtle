using System.Text.Json.Nodes;

namespace TurtleCore;

/// "Use your own browser" (W8; the Mac's OwnBrowser.swift): what the app shows and the commands it runs. The gates
/// live in the toolkit's broker (core/browser_own/own.py); the app only shows its state and carries the person's
/// answers. On Windows the person's browser is Chrome or Edge, so the words say "your browser" where the Mac says
/// "your Chrome" (parity cases marked browser_word).
public sealed class OwnBrowserState
{
    public sealed class Ask
    {
        public string Id { get; init; } = "";
        /// "site" | "risky" | "batch" (0.2.2: one yes for a whole batch job) | "one" (a change in One: Mac only, One is a
        /// Mac app; worded here so a card that reaches Windows is still plain)
        public string? Kind { get; init; }
        public string? Site { get; init; }
        public string? Url { get; init; }
        public string? Why { get; init; }
        public string? Member { get; init; }
        /// The element on the page, in its own words (the broker writes it).
        public string? What { get; init; }
        /// What a fill/select will put in the page (bounded; secrets as dots + length). For a batch: its scope lines.
        public string? Typed { get; init; }
    }

    public sealed class Batch
    {
        public string? What { get; init; }
        public List<string>? Sites { get; init; }
        public int? Count { get; init; }
        public int? Used { get; init; }
        public List<string> Also { get; init; } = new();
    }

    public sealed class Row
    {
        public string? Ts { get; init; }
        public string? Site { get; init; }
        public string? Action { get; init; }
        public string? Result { get; init; }
        public string? Member { get; init; }
    }

    public bool? Ok { get; init; }
    public bool? Enabled { get; init; }
    public bool? Stopped { get; init; }
    public bool? Connected { get; init; }
    public int? Driving { get; init; }
    public List<Ask> Asks { get; init; } = new();
    /// site -> "always" | "never"
    public SortedDictionary<string, string> Sites { get; init; } = new(StringComparer.Ordinal);
    public List<Row> Activity { get; init; } = new();
    public List<Batch> Batches { get; init; } = new();
    public string? ExtensionId { get; init; }
    public string? ExtensionFolder { get; init; }

    /// `browser own app-state` (null when it is not one). Each field is read on its own: a wrong-typed field is null,
    /// an ask without an id is left out, so a damaged answer never hides the rest.
    public static OwnBrowserState? Parse(string text) => MJ.Parse(text) is JsonObject o ? From(o) : null;

    public static OwnBrowserState From(JsonObject o)
    {
        var sites = new SortedDictionary<string, string>(StringComparer.Ordinal);
        if (MJ.O(o, "sites") is JsonObject so)
            foreach (var kv in so)
                if (kv.Value is JsonValue v && v.TryGetValue<string>(out var s)) sites[kv.Key] = s;
        return new OwnBrowserState
        {
            Ok = MJ.B(o, "ok"), Enabled = MJ.B(o, "enabled"), Stopped = MJ.B(o, "stopped"), Connected = MJ.B(o, "connected"),
            Driving = MJ.I(o, "driving"),
            Asks = MJ.Rows(o, "asks").Where(a => !string.IsNullOrEmpty(MJ.S(a, "id"))).Select(a => new Ask
            {
                Id = MJ.S(a, "id")!, Kind = MJ.S(a, "kind"), Site = MJ.S(a, "site"), Url = MJ.S(a, "url"), Why = MJ.S(a, "why"),
                Member = MJ.S(a, "member"), What = MJ.S(a, "what"), Typed = MJ.S(a, "typed"),
            }).ToList(),
            Sites = sites,
            Activity = MJ.Rows(o, "activity").Select(r => new Row
            {
                Ts = MJ.S(r, "ts"), Site = MJ.S(r, "site"), Action = MJ.S(r, "action"), Result = MJ.S(r, "result"), Member = MJ.S(r, "member"),
            }).ToList(),
            Batches = MJ.Rows(o, "batches").Select(b => new Batch
            {
                What = MJ.S(b, "what"), Sites = b["sites"] is JsonArray ? MJ.Strings(b, "sites") : null,
                Count = MJ.I(b, "count"), Used = MJ.I(b, "used"), Also = MJ.Strings(b, "also"),
            }).ToList(),
            ExtensionId = MJ.S(o, "extension_id"), ExtensionFolder = MJ.S(o, "extension_folder"),
        };
    }

    /// What decides a redraw (two equal states draw the same).
    public string Key() => System.Text.Json.JsonSerializer.Serialize(new
    {
        Enabled, Stopped, Connected, Driving,
        asks = Asks.Select(a => new[] { a.Id, a.Kind, a.Site, a.Url, a.Why, a.What, a.Typed }),
        Sites, activity = Activity.Select(r => new[] { r.Ts, r.Site, r.Action, r.Result }),
        batches = Batches.Select(b => new object?[] { b.What, b.Sites, b.Count, b.Used, b.Also }),
        ExtensionFolder,
    });
}

/// The Mac's OwnBrowser enum: the toolkit arguments and the sentences both apps show.
public static class OwnBrowser
{
    public static readonly string[] Base = { "browser", "own" };
    public static List<string> StateArgs => new(Base) { "app-state" };
    public static List<string> AnswerArgs(string id, string choice) => new(Base) { "answer", id, choice };
    public static List<string> StopArgs => new(Base) { "stop" };
    public static List<string> ResumeArgs => new(Base) { "resume" };
    public static List<string> ForgetArgs(string site) => new(Base) { "forget-site", site };
    public static List<string> InstallArgs => new(Base) { "install-host" };

    /// One plain sentence for an ask (no jargon). Every part is plain text written by the broker.
    public static string Question(OwnBrowserState.Ask a, string turtle)
    {
        var site = a.Site ?? "a site";
        if (a.Kind == "site") return $"{turtle} wants to open {site} in your browser.";
        if (a.Kind == "batch")
        {
            var w = (a.What ?? "").Replace("do a batch job: ", "");
            var place = a.Site == "One" ? "in One" : "in your browser";
            return $"{turtle} asks to do a batch job {place}: {(w.Length == 0 ? "(no description)" : w)}";
        }
        if (a.Kind == "one") return $"{turtle} wants to make a change in One: {a.What ?? "a change"}.";
        var what = string.IsNullOrEmpty(a.What) ? "do something" : "use " + a.What;
        return $"{turtle} wants to {what} on {site}.";
    }

    /// What will be typed or chosen, as the broker wrote it (null = nothing is typed). Shown before the yes. For a batch:
    /// its scope (what is allowed beyond the usual comes first, then the sites, the count, the file, how long).
    public static string? TypedLine(OwnBrowserState.Ask a)
    {
        if (a.Kind is not ("risky" or "batch" or "one")) return null;
        var t = a.Typed?.Trim();
        return string.IsNullOrEmpty(t) ? null : t;
    }

    /// Approved batch jobs running now, one plain line each ("Batch: send the emails in leads.csv (3 of 24 done)").
    /// A job without sites is One's (Mac only) and is not a browser line (0.2.4).
    public static List<string> BatchLines(OwnBrowserState? s) =>
        (s?.Batches ?? new()).Where(b => (b.Sites ?? new()).Count > 0).Select(b =>
        {
            var sites = b.Sites ?? new();
            var w = sites.Count == 1 && sites[0] == "any" ? "any site" : string.Join(", ", sites);
            return $"Batch: {b.What ?? "a batch job"} on {(w.Length == 0 ? "-" : w)} ({b.Used ?? 0} of {b.Count ?? 0} done)";
        }).ToList();

    /// Browser jobs still open, for Now's Approved jobs (0.2.4: they showed as grey lines above the tabs and read as
    /// queued tasks; a finished one drops off).
    public static List<string> OpenBatchLines(OwnBrowserState? s) =>
        s == null ? new() : BatchLines(new OwnBrowserState { Batches = s.Batches.Where(b => (b.Used ?? 0) < (b.Count ?? 0)).ToList() });

    /// Whether the app keeps the broker's state (bar, cards, Approved jobs): while it is on, and whenever a question
    /// waits or an approved job is listed (the Mac's readOwnBrowser, 0.2.4).
    public static bool Keep(OwnBrowserState? s) => s != null && (s.Enabled == true || s.Asks.Count > 0 || s.Batches.Count > 0);

    /// Now's Approved jobs card: the open browser jobs, none after Stop (the Mac's ApprovedJobsCard without One's).
    public static List<string> ApprovedJobs(OwnBrowserState? s) => s?.Stopped == true ? new() : OpenBatchLines(s);

    /// What the waiting line names: One when every open question is about One, else the person's browser.
    public static string? WaitingLine(OwnBrowserState? s, string turtle)
    {
        var asks = s?.Asks ?? new();
        if (asks.Count == 0) return null;
        bool one = asks.All(a => a.Kind == "one" || a.Site == "One");
        return $"{turtle} is waiting for your answer about {(one ? "One" : "your browser")}";
    }

    /// The line for the indicator while Turtle drives (null = nothing to show).
    public static string? DrivingLine(OwnBrowserState? s, string turtle) =>
        s?.Driving is int n && n > 0 ? $"{turtle} is using your browser now (it shows a bar while it does)" : null;

    /// The bar's first line (OwnBrowserBar): driving, else the first batch, else waiting for an answer; null = no bar
    /// line (the asks may still show).
    public static string? BarLine(OwnBrowserState? s, string turtle)
    {
        if (s == null || s.Stopped == true) return null;
        return DrivingLine(s, turtle) ?? BatchLines(s).FirstOrDefault() ?? WaitingLine(s, turtle);
    }

    public static string StoppedLine(string turtle) => $"{turtle} is not using your browser (you pressed Stop).";

    public const string StopHelp = "Turtle lets go of your browser now, closes its Turtle tabs and stays off until you resume. Your other tabs are untouched.";

    /// The buttons of a card, in order: (label, choice sent with `answer`). A batch has ONE yes for the whole job
    /// (owner 2026-12: "you accept the whole batch job"; cancellations need no single accepts).
    public static List<(string Label, string Choice)> Buttons(OwnBrowserState.Ask a) => a.Kind switch
    {
        "batch" => new() { ("Approve the whole batch", "yes"), ("No", "no") },
        "one" => new() { ("Yes, this change", "yes"), ("No", "no") },
        "site" => new() { ("Allow once", "once"), ("Always for this site", "always"), ("Never for this site", "never") },
        _ => new() { ("Yes, once", "yes"), ("No", "no") },
    };

    /// "Turtle asks first because ..." (a risky step with a reason; null otherwise).
    public static string? WhyLine(OwnBrowserState.Ask a) =>
        a.Kind == "risky" && !string.IsNullOrEmpty(a.Why) ? $"Turtle asks first because {a.Why}." : null;

    /// What the batch approval really does, always on the card (not only behind Learn more): it belongs to the job and
    /// ends by itself. The "still asks" line is added only when the broker's own scope lines (TypedLine) say nothing
    /// about it (an older broker): the broker's lines name exactly what this card allows.
    public static List<string> BatchLimitLines(OwnBrowserState.Ask a)
    {
        if (a.Kind != "batch") return new();
        var l = new List<string> { BatchLasts };
        var t = TypedLine(a) ?? "";
        if (!t.Contains("Still asks", StringComparison.Ordinal) && !t.Contains("ALSO ALLOWED", StringComparison.Ordinal))
            l.Add(BatchStillAsks);
        return l;
    }

    public const string BatchLasts = "One yes covers the whole job. The approval belongs to this job: its later sessions "
        + "continue it and share the count. It lasts until its actions are used up, you press Stop, or 24 hours pass.";
    public const string BatchStillAsks = "Paying or buying, passwords and security settings, signing out and uploading "
        + "files still ask you each time.";

    /// Learn more under a card (the Mac's words, "your browser" for "your Chrome"; the batch text says what the
    /// approval really does, as the 0.2.2 release notes do).
    public static string LearnMore(OwnBrowserState.Ask a) => a.Kind switch
    {
        "site" => "Turtle opens pages only in its own Turtle tab group in your browser, signed in as you. It asks once per "
            + "site; you can change your answer later in Settings.",
        "one" => "Turtle reads in One without asking. A change it makes there waits for your yes; this yes covers exactly "
            + "the change shown, once, and One records it as made by Turtle.",
        "batch" => "One yes covers the whole job: sending, posting, submitting, deleting and cancelling on the sites "
            + "shown, up to the number shown; other buttons there run without asking and are not counted. Paying, "
            + "passwords, signing out and uploads still ask unless the card says otherwise. Every step is logged "
            + "(Settings > Use your own browser > Recent browser activity). The approval belongs to the job: its later "
            + "sessions continue it. It ends when its actions are used up, when you press Stop, or after 24 hours.",
        _ => "Paying, sending, posting, deleting, account settings, passwords and codes always wait for your yes, and "
            + $"each yes is used once. The page was {a.Url ?? "-"}.",
    };

    /// A site's answer in Settings > Sites.
    public static string SiteWord(string? answer) => answer == "always" ? "allowed" : "not allowed";

    /// One row of Recent browser activity (the Mac's line).
    public static string ActivityLine(OwnBrowserState.Row r) => $"{r.Ts ?? ""}  {r.Site ?? ""}  {r.Action ?? ""}  {r.Result ?? ""}";

    /// At most this many activity rows are shown (the broker sends the last 30).
    public const int ActivityMax = 30;

    /// The answer that did not reach the turtle (the Mac's notes).
    public static string AnswerNote(string turtle, string why) => $"That answer didn't reach {turtle}: {why}";
    public static string StopNote(string turtle, string why) => $"Stop didn't reach {turtle}: {why}";
    public static string OtherNote(string turtle, string why) => $"That didn't reach {turtle}: {why}";

    /// Text from the broker as the window shows it: no control or direction characters, one line, bounded.
    public static string Shown(string s, int max = 2400) => ArtifactText.ShownText(s, max) ?? "";
}

/// One row of Settings > What Turtle can do (`turtle capabilities --json`).
public sealed class CapabilityRow
{
    public string Id { get; init; } = "";
    public string? Name { get; init; }
    public bool? On { get; init; }
    public bool? CanSwitch { get; init; }
    /// works | needs_setup | needs_key | not_on_this_mac | off
    public string? Status { get; init; }
    public string? Detail { get; init; }

    public static List<CapabilityRow>? ParseList(string text)
    {
        if (MJ.Parse(text) is not JsonObject o || o["capabilities"] is not JsonArray) return null;
        return MJ.Rows(o, "capabilities").Where(r => !string.IsNullOrEmpty(MJ.S(r, "id"))).Select(r => new CapabilityRow
        {
            Id = MJ.S(r, "id")!, Name = MJ.S(r, "name"), On = MJ.B(r, "on"), CanSwitch = MJ.B(r, "can_switch"),
            Status = MJ.S(r, "status"), Detail = MJ.S(r, "detail"),
        }).ToList();
    }

    /// The Mac's Toolkit.capabilitiesArguments.
    public static List<string> Args(string? id = null, bool on = true) =>
        id == null ? new() { "turtle", "capabilities", "--json" } : new() { "turtle", "capabilities", on ? "on" : "off", id };
}

/// What only the Windows app decides about "Use your own browser": whether it may be switched, the plain sentence
/// while Windows refuses browser turns, the setup steps for Chrome or Edge, and where those browsers are.
public static class OwnBrowserWin
{
    public const string Title = "Use your own browser";
    public const string CloudTitle = "Also with cloud models";

    /// The capability in Windows words (the toolkit's detail names Chrome only; on Windows Edge works the same way).
    public const string Detail = "Turtle uses your Chrome or Edge, with your logins, through the Turtle extension. It "
        + "works only in its own \"Turtle\" tab group, asks before each new site, and asks again before paying, sending, "
        + "posting, deleting, changing account settings or filling passwords. Your browser shows a bar while Turtle "
        + "drives; Stop ends it. Turtle never reads your saved passwords, cookies or history.";

    /// The one plain sentence while this PC cannot run browser work (one source: SafetyWindows), or null.
    /// Windows refuses every turn that must run with its internet off until the installer's one administrator step
    /// is in place (OfflineTasks; the toolkit checks it); the app never shows the switch as if it worked.
    public static string? RefusedLine(bool offlineReady) => offlineReady ? null : SafetyWindows.StopBrowserRefused;

    /// What to do about it, said under the refusal (never a silent gap): the toolkit's reason in plain words.
    public static string AllowLine(OfflineTasks? t) => OfflineTasks.Plain(t);

    /// Whether the switch can be pressed: only where the toolkit says so AND tasks without internet can run here.
    public static bool CanSwitch(CapabilityRow? row, bool offlineReady) =>
        offlineReady && row?.CanSwitch == true;      // refused here: never pressable, whatever the row says

    /// Whether it is on: the broker's own word when it answered, else the capability row.
    public static bool IsOn(CapabilityRow? row, OwnBrowserState? s, bool offlineReady) =>
        offlineReady && (s?.Enabled ?? (row?.On == true));   // refused here: shown off (W8 review M2)

    /// The switch's status line (the Mac's capabilityStatus words, with "Not on this PC").
    public static string StatusWord(CapabilityRow? row) => (row?.Status ?? "") switch
    {
        "works" => "Works",
        "needs_setup" => "Needs setup",
        "needs_key" => "Needs a key",
        "not_on_this_mac" => "Not on this PC yet",
        "off" => "Off",
        _ => row == null ? "Reading..." : row.On == false ? "Off" : "Unknown",
    };

    public static string ConnectedLine => "Your browser is connected.";

    /// The guided setup (the Mac's three steps, plus the helper Windows needs installed once and Edge).
    public const string SetupHead = "Connect your browser (once):";
    public const string StepHelper = "1. Install the helper: it lets Chrome and Edge talk to Turtle. No administrator "
        + "rights needed.";
    public const string StepDeveloper = "2. Open your browser's extensions page and turn on Developer mode (Chrome: top "
        + "right; Edge: on the left).";
    public const string StepLoad = "3. Click Load unpacked. In the folder window, paste the Turtle extension folder's "
        + "path into the address bar at the top, press Enter, then choose Select Folder.";
    public const string StepDone = "4. That's it: this turns green when your browser is connected.";

    /// What the helper install said (host.py install: the browsers whose keys were written).
    public static string InstalledLine(JsonObject? reply)
    {
        var keys = MJ.Strings(reply, "registry");
        bool chrome = keys.Any(k => k.Contains(@"\Google\Chrome\", StringComparison.OrdinalIgnoreCase));
        bool edge = keys.Any(k => k.Contains(@"\Microsoft\Edge\", StringComparison.OrdinalIgnoreCase));
        var who = chrome && edge ? "Chrome and Edge" : chrome ? "Chrome" : edge ? "Edge" : "your browser";
        return $"The helper is installed for {who}.";
    }

    /// The extension's address in each browser.
    public static string ExtensionsPage(string browser) => browser == "edge" ? "edge://extensions" : "chrome://extensions";
    public static string BrowserName(string browser) => browser == "edge" ? "Edge" : "Chrome";
    public static string NotInstalled(string browser) => browser == "edge"
        ? "Microsoft Edge isn't on this PC. Use Chrome, or install Edge first."
        : "Google Chrome isn't on this PC. Install Chrome first, or use Edge.";

    /// Where the browser's program usually is (per-user install first, as Chrome puts it without admin).
    public static List<string> Candidates(string browser, Func<string, string?> env)
    {
        var rel = browser == "edge" ? @"Microsoft\Edge\Application\msedge.exe" : @"Google\Chrome\Application\chrome.exe";
        var roots = browser == "edge"
            ? new[] { "ProgramFiles(x86)", "ProgramFiles", "LOCALAPPDATA" }
            : new[] { "LOCALAPPDATA", "ProgramFiles", "ProgramFiles(x86)" };
        return roots.Select(env).Where(r => !string.IsNullOrEmpty(r)).Select(r => r!.TrimEnd('\\') + @"\" + rel).Distinct().ToList();
    }
}

/// Tasks without internet on this PC (`turtle capabilities --json` offline_tasks {ready, why}; lib/win/winlocked.py
/// status: the tasks account, its firewall rule, the firewall on, its password saved). Absent or unreadable = not
/// ready (fail closed): the app never offers what the toolkit would refuse.
public sealed record OfflineTasks(bool Ready, string Why)
{
    public static OfflineTasks? From(JsonObject? o) =>
        o?["offline_tasks"] is JsonObject t ? new OfflineTasks(MJ.B(t, "ready") == true, MJ.S(t, "why") ?? "") : null;

    public static OfflineTasks? Parse(string text) => From(MJ.Parse(text) as JsonObject);

    public const string NotSetUp = "To allow it, run \"Install Coherent Turtle\" again from the folder you extracted: "
        + "answer y to replace Turtle, then y to allow tasks without internet (Windows asks once for administrator permission).";
    public const string FirewallOff = "Windows Firewall is off for a network type on this PC, so Turtle cannot keep "
        + "such tasks off the internet: turn it back on in Windows Security (if your antivirus manages the firewall, "
        + "Turtle cannot do this on this PC).";
    public const string Changed = "The installer's step for tasks without internet is not complete on this PC: run "
        + "\"Install Coherent Turtle\" again, answer y to replace Turtle, then y to allow tasks without internet.";

    /// The toolkit's reason (English, from winlocked.status) as one plain sentence for the person.
    public static string Plain(OfflineTasks? t)
    {
        var why = t?.Why ?? "";
        if (t == null || why.Length == 0 || why.StartsWith("the tasks account is not set up", StringComparison.Ordinal)) return NotSetUp;
        if (why.Contains("Firewall is off", StringComparison.Ordinal)) return FirewallOff;
        return Changed;
    }
}
