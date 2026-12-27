using System.Text.Json.Nodes;

namespace TurtleCore;

/// Safety with its actions (Mac SafetyViews.swift's AppModel part + SafeModeSection). W6b-2b unit: Safety.
/// The place reads the whole safety object (`turtle immune app-state`) when it opens, every 30 s while it shows, and
/// after every action; the actions are the Mac's commands. Windows refuses "Stop using your browser" in this beta
/// (SafetyWindows.Refused): it says so and runs nothing.
public sealed partial class AppModel
{
    readonly DateTimeOffset safetyAppStarted = DateTimeOffset.UtcNow;
    DateTime safetyReadAt = DateTime.MinValue;
    Task? safetyReading;
    JsonObject? sampleSafety;
    JsonArray? sampleTaint;
    bool sampleSafetyHooked;

    /// The whole safety object, null until the place has read it.
    public SafetyDetail? SafetyDetail { get; private set; }
    /// A line under the status: what the last action did, or its error (red).
    public string? SafetyNote { get; private set; }
    public bool SafetyNoteIsError { get; private set; }
    /// The note is what Run Checks Now did (the Turtle window's stopped line shows only that one).
    public bool SafetyNoteFromCheck { get; private set; }
    /// What is running: an alert id, "all", "check", "release" (every safety button waits meanwhile).
    public string? SafetyBusy { get; private set; }
    /// What was done on a card (a pause): the card says it and keeps only Dismiss.
    public Dictionary<string, string> SafetyActed { get; } = new();
    /// The helper paused from an alert (the note offers to let it work again).
    public string? SafetyPaused { get; private set; }
    /// Safe mode: the helpers in it (null until read), whether the record cannot be read, a problem line, busy.
    public List<(string Member, string Reason)>? SafeModeRows { get; private set; }
    public bool SafeModeUnreadable { get; private set; }
    public string? SafeModeProblem { get; private set; }
    public bool SafeModeBusy { get; private set; }
    DateTime safeModeReadAt = DateTime.MinValue;

    /// Says the Safety place changed (the window redraws it; its own state is not in the window's redraw key).
    public event Action? SafetyChanged;
    void SafetyFire() { SafetyChanged?.Invoke(); Fire(); }

    /// What the place shows: the whole object once read, else the header's short form (no actions yet).
    public SafetyDetail? ShownSafety => SafetyDetail ?? SafetyDetail.FromBasic(State?.SafetyInfo);

    /// How the checks are doing (nothing is said while app-state itself cannot be read: other lines say that).
    public SafetyHealth SafetyHealthNow(DateTimeOffset? now = null) =>
        SafetyRules.Health(ShownSafety, State != null && StateError == null, safetyAppStarted, now ?? DateTimeOffset.UtcNow);

    /// How the checks are doing for the Turtle window's safety line: from app-state's short form, read on every poll
    /// (the whole object is read only while Settings shows, so it can be old when Settings is closed).
    public SafetyHealth WindowSafetyHealth(DateTimeOffset? now = null) =>
        SafetyRules.Health(SafetyDetail.FromBasic(State?.SafetyInfo), State != null && StateError == null, safetyAppStarted, now ?? DateTimeOffset.UtcNow);

    void SafetyDone(string? note, bool error = false, bool check = false)
    {
        SafetyNote = note;
        SafetyNoteIsError = error;
        SafetyNoteFromCheck = check;
    }

    /// Settings opens Safety again: the whole object read last time may be old (nothing reads it while Settings is
    /// closed), so it is not shown; app-state's short form stands in until the new read lands.
    public void ForgetSafetyDetail() => SafetyDetail = null;

    /// Reads the whole safety object (force: now, else at most every 30 s); the header's count follows it.
    public Task LoadSafety(bool force = false)
    {
        if (safetyReading != null) return safetyReading;
        if (!force && DateTime.UtcNow - safetyReadAt < TimeSpan.FromSeconds(30)) return Task.CompletedTask;
        var t = ReadSafety();
        if (!t.IsCompleted) safetyReading = t;
        return t;
    }

    async Task ReadSafety()
    {
        try
        {
            safetyReadAt = DateTime.UtcNow;
            var r = await Toolkit.Run(SafetyRules.StateArgs, TimeSpan.FromSeconds(30));
            if (r.Ok && SafetyDetail.Parse(r.Out) is SafetyDetail d)
            {
                SafetyDetail = d;
                // the short form the header counts from: the same alerts, so the button and the list agree
                if (State != null) d.CopyTo(State.SafetyInfo ??= new Safety());
                // a card's "paused" line stays only while its alert is open
                foreach (var id in SafetyActed.Keys.Where(k => d.Alerts.All(a => a.Id != k)).ToList()) SafetyActed.Remove(id);
            }
            SafetyFire();
        }
        finally { safetyReading = null; }
    }

    /// Read app-state and the whole safety object again after an action.
    async Task RefreshSafety()
    {
        await Refresh();
        if (safetyReading is Task reading) await reading;      // a read that started before the action: read again
        await LoadSafety(force: true);
    }

    /// Run one command for an alert; null error = it worked, else the toolkit's own words.
    async Task<(SafetyReply? Reply, string? Error)> SafetyRun(string[]? args, string busy, int seconds = 60)
    {
        if (args == null) return (null, SafetyWords.CannotAct);
        SafetyBusy = busy;
        SafetyFire();
        try
        {
            var r = await Toolkit.Run(args, TimeSpan.FromSeconds(seconds));
            if (args[^1] == "--json") return Toolkit.DecodeReply<SafetyReply>(r);
            if (r.Ok) return (null, null);
            if (r.TimedOut) return (null, "Turtle took too long to answer. Try again in a moment.");
            var msg = r.Message;
            return (null, msg.Length == 0 ? SafetyWords.NoAnswer : msg);
        }
        finally { SafetyBusy = null; }
    }

    /// A button on an alert card (Put back asks first: the window calls SafetyPutBack after the yes).
    public async Task SafetyAct(SafetyButton b, SafetyAlert a)
    {
        if (SafetyBusy != null) return;
        if (SafetyWindows.Refused(b, OfflineReady) is string no)
        {
            // never a silent no-op: Windows refuses it in this beta, in plain words
            SafetyDone(no, error: true);
            SafetyFire();
            return;
        }
        switch (b.Kind)
        {
            case SafetyButtonKind.PutBack:
                await SafetyPutBack(a);
                return;
            case SafetyButtonKind.PauseMember:
            {
                var member = b.Arg ?? "";
                var (_, e) = await SafetyRun(SafetyRules.PauseMemberArgs(member), a.Id);
                if (e != null) { SafetyDone($"That didn't work: {e}", true); SafetyFire(); return; }
                var who = SafetyRules.MemberWords(member, TurtleName);
                SafetyActed[a.Id] = $"{who} is paused.";
                SafetyPaused = member;
                SafetyDone($"{who} is paused: it does no work until you let it work again.");
                break;
            }
            case SafetyButtonKind.PauseLink:
            {
                var (_, e) = await SafetyRun(SafetyRules.PauseLinkArgs(b.Arg ?? ""), a.Id);
                if (e != null) { SafetyDone($"That didn't work: {e}", true); SafetyFire(); return; }
                SafetyActed[a.Id] = "This connection is paused.";
                SafetyDone("Nothing more is accepted over this connection until you accept again.");
                break;
            }
            case SafetyButtonKind.StopBrowser:       // the Mac's .stopBrowser (only with tasks without internet here)
            {
                var (_, e) = await SafetyRun(SafetyRules.StopBrowserArgs, a.Id, 30);
                if (e != null) { SafetyDone(OwnBrowser.StopNote(TurtleName, e), true); SafetyFire(); return; }
                SafetyActed[a.Id] = $"{TurtleName} stopped using your browser.";
                SafetyDone($"{TurtleName} stopped using your browser and stays off until you resume.");
                await ReadOwnBrowser();
                break;
            }
            default:     // That was me, Dismiss
            {
                var (_, e) = await SafetyRun(SafetyRules.AckArgs(a.Id, b.Kind == SafetyButtonKind.ThatWasMe), a.Id);
                if (e != null) { SafetyDone($"That didn't work: {e}", true); SafetyFire(); return; }
                SafetyActed.Remove(a.Id);
                SafetyDone(null);
                break;
            }
        }
        SafetyFire();
        await RefreshSafety();
    }

    public async Task SafetyPutBack(SafetyAlert a)
    {
        if (SafetyBusy != null) return;
        var (r, e) = await SafetyRun(SafetyRules.PutBackArgs(a.Id), a.Id);
        if (e != null) { SafetyDone($"That didn't work: {e}", true); SafetyFire(); return; }
        SafetyDone(SafetyRules.PutBackDone(r?.PutBack ?? new(), r?.ChangedAgain ?? new(), r?.NotKept ?? new()));
        SafetyFire();
        await RefreshSafety();
    }

    /// Dismiss all: exactly the alerts on the screen (offered only when every open alert is shown).
    public async Task SafetyDismissAll()
    {
        if (SafetyBusy != null || ShownSafety is not SafetyDetail s || !s.AllShown) return;
        if (SafetyRules.AckShownArgs(s.Alerts.Select(a => a.Id).ToList()) is not string[] args) return;
        var (_, e) = await SafetyRun(args, "all");
        if (e != null) { SafetyDone($"That didn't work: {e}", true); SafetyFire(); return; }
        SafetyActed.Clear();
        SafetyDone(null);
        SafetyFire();
        await RefreshSafety();
    }

    public async Task RunSafetyChecks()
    {
        if (SafetyBusy != null) return;
        var (_, e) = await SafetyRun(SafetyRules.CheckArgs, "check", 180);
        if (e != null) { SafetyDone($"The checks didn't run: {e}", true, check: true); SafetyFire(); return; }
        SafetyDone("The safety checks ran just now.", check: true);
        SafetyFire();
        await RefreshSafety();
    }

    /// Undo of a pause from an alert.
    public async Task SafetyReleasePaused()
    {
        if (SafetyBusy != null || SafetyPaused is not string member) return;
        var (_, e) = await SafetyRun(SafetyRules.ReleaseMemberArgs(member), "release");
        if (e != null) { SafetyDone($"That didn't work: {e}", true); SafetyFire(); return; }
        SafetyPaused = null;
        SafetyDone($"{SafetyRules.MemberWords(member, TurtleName)} can work again.");
        SafetyFire();
        await RefreshSafety();
    }

    // ---- safe mode (Mac SafeModeSection)

    /// How many Artifacts cards are marked Made in safe mode (said before clearing).
    public int SafeModeHeld => (Artifacts ?? new()).Count(x => x.IsHeld);

    /// `turtle taint --json` (force: now, else at most every 30 s).
    public async Task LoadSafeMode(bool force = false)
    {
        if (!force && DateTime.UtcNow - safeModeReadAt < TimeSpan.FromSeconds(30)) return;
        safeModeReadAt = DateTime.UtcNow;
        var r = await Toolkit.Run(SafetyRules.TaintArgs, TimeSpan.FromSeconds(30));
        SafeModeUnreadable = !r.Ok && r.Message.Contains("cannot be read", StringComparison.Ordinal);
        SafeModeRows = r.Ok ? SafetyRules.TaintRows(r.Out) ?? new() : new();
        SafetyFire();
    }

    public async Task ClearSafeMode(string member)
    {
        if (SafeModeBusy || SafetyRules.ClearTaintArgs(member) is not string[] args) return;
        SafeModeBusy = true;
        SafetyFire();
        CommandResult r;
        try { r = await Toolkit.Run(args, TimeSpan.FromSeconds(30)); }
        finally { SafeModeBusy = false; }
        SafeModeProblem = r.Ok ? null : $"That didn't work: {(r.Message.Length == 0 ? SafetyWords.NoAnswer : r.Message)}";
        await LoadSafeMode(force: true);
        await RefreshSafety();
        if (r.Ok) await LoadArtifacts();      // cards made in safe mode lose the mark (and Share turns on) now
    }

    // ---- sample mode (UI check, tests): `sample_safety` in the sample state answers these commands

    /// Uses the sample state's `sample_safety` key ({"immune": <immune app-state>, "taint": [{member, reason}]}) for
    /// the Safety commands; other commands keep their sample answers. Once per model; nothing outside sample mode.
    public void UseSampleSafety(string sampleStateText)
    {
        if (!Preview || sampleSafetyHooked) return;
        sampleSafetyHooked = true;
        var node = JsonNode.Parse(Json.Clean(sampleStateText))?["sample_safety"];
        sampleSafety = node?["immune"] as JsonObject;
        sampleTaint = node?["taint"] as JsonArray;
        var prev = Toolkit.SampleReply;
        Toolkit.SampleReply = a => SampleSafetyReply(a) ?? prev?.Invoke(a) ?? new CommandResult(0, "", "", false);
    }

    /// The same, finding the sample file on the app's command line (`--sample <file>`, as App.xaml.cs reads it).
    public void UseSampleSafety(IReadOnlyList<string> commandLine)
    {
        if (!Preview || sampleSafetyHooked) return;
        for (int i = 0; i + 1 < commandLine.Count; i++)
            if (commandLine[i] == "--sample" && File.Exists(commandLine[i + 1]))
            {
                UseSampleSafety(File.ReadAllText(commandLine[i + 1]));
                return;
            }
    }

    CommandResult? SampleSafetyReply(IReadOnlyList<string> a)
    {
        static CommandResult Ok(string o) => new(0, o, "", false);
        if (a.Count < 2 || a[0] != "turtle") return null;
        switch (a[1])
        {
            case "immune" when a.Count > 2 && sampleSafety != null:
                switch (a[2])
                {
                    case "app-state": return Ok(sampleSafety.ToJsonString());
                    case "ack" when a.Count > 3:
                    {
                        var ids = a[3] == "all" ? null : a[3].Split(',').ToHashSet();
                        var acked = new JsonArray();
                        if (sampleSafety["alerts"] is JsonArray al)
                            for (int i = al.Count - 1; i >= 0; i--)
                                if (al[i]?["id"]?.GetValue<string>() is string id && (ids == null || ids.Contains(id)))
                                {
                                    acked.Add(id);
                                    al.RemoveAt(i);
                                }
                        if (sampleSafety["open_total"] is JsonValue tv && tv.TryGetValue<int>(out var total))
                            sampleSafety["open_total"] = Math.Max(0, total - acked.Count);
                        return Ok(new JsonObject { ["acked"] = acked }.ToJsonString());
                    }
                    case "put-back": return Ok("""{"put_back": ["CLAUDE.md"], "changed_again": [], "not_kept": []}""");
                    case "check":
                        if (sampleSafety["checks"] is JsonObject c) c["late"] = false;
                        return Ok("""{"ok": true, "took_s": 0.4}""");
                }
                return null;
            case "taint" when sampleTaint != null:
                return Ok(new JsonObject { ["members"] = sampleTaint.DeepClone(), ["refs"] = sampleTaint.Count }.ToJsonString());
            case "clear-taint" when sampleTaint != null && a.Count > 2:
                for (int i = sampleTaint.Count - 1; i >= 0; i--)
                    if (a[2] == "all" || sampleTaint[i]?["member"]?.GetValue<string>() == a[2]) sampleTaint.RemoveAt(i);
                return Ok(new JsonObject { ["cleared"] = new JsonArray(a[2]) }.ToJsonString());
            case "received" when a.Count > 2 && a[2] == "pause-link":
                return Ok("""{"ok": true}""");
        }
        return null;
    }
}
