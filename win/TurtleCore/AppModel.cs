using System.Text.Json;

namespace TurtleCore;

public enum PanelTab { Now, Loops, Artifacts }

/// A Settings section another place opens Settings at.
public enum SettingsPlace { Snapshots, Safety }

/// The Abandon question: which task, its words, the message that asked for it (if typed).
/// From: the window that asked ("panel" = the Turtle window, "watch" = Watch); only that window shows the question.
public sealed record AbandonAsk(string Id, string Asked, string? Typed, string From = "panel");

/// The Turtle window's state and what its buttons do (AppModel.swift's panel part). No UI types: the window reads it
/// and calls it; `Changed` says when to draw again. Every action is an existing toolkit command.
public sealed partial class AppModel
{
    public Toolkit Toolkit { get; }
    public AppConfig Config { get; }
    readonly string? configPath;
    public AppState? State { get; private set; }
    public string? Error { get; private set; }
    /// The last status read failed (the turtle shows Problem until a read works again, as on the Mac).
    public string? StateError { get; private set; }
    public string? Flash { get; private set; }
    public string? Busy { get; private set; }
    public bool SendFailed { get; private set; }
    public string TaskText { get; set; } = "";
    public string? PendingTask { get; private set; }
    public PanelTab Tab { get; private set; } = PanelTab.Now;
    public AbandonAsk? AbandonAsk { get; private set; }
    /// The Loops tab: the list (null until read), a red line when it could not be read or a change failed, the loops
    /// whose change is on its way (their buttons wait), and the New/Edit form when open.
    public List<TurtleLoop>? Loops { get; private set; }
    public string? LoopsNote { get; private set; }
    public HashSet<string> LoopsBusy { get; } = new();
    public LoopDraft? LoopDraft { get; private set; }
    public Clocks Clocks { get; set; } = Clocks.Local;
    /// Watch: the running task as it happens (read every 2 s while Watch is open); null before the first read.
    public LiveState? Live { get; private set; }
    public bool LiveRead { get; private set; }
    string? sampleLive;
    List<TurtleLoop>? sampleLoops;
    List<Artifact>? sampleArtifacts;
    /// Artifacts: the cards (null until read), a red line, the filter, how many are asked for, whether there are more.
    public List<Artifact>? Artifacts { get; private set; }
    public string? ArtifactsNote { get; private set; }
    public ArtifactFilter ArtifactFilter { get; private set; } = ArtifactFilter.All;
    public int ArtifactsWanted { get; private set; } = ArtifactText.Page;
    public bool ArtifactsMore { get; private set; }
    public bool ArtifactAdding { get; private set; }
    /// Sample mode (CI ui-check and previews): a fixed state, commands recorded instead of run.
    public bool Preview => Toolkit.Sample;
    public bool SetUp => Config.FirstRunDone || Preview;
    bool polling;
    int flashGen;

    public event Action? Changed;
    /// Asks the window to show itself (the Abandon question is only asked in the Turtle window).
    public event Action? ShowWindowRequested;
    /// Asks the app to open Settings at a section (owner 2026-12-27: Snapshots and Safety live in Settings).
    public event Action<SettingsPlace>? SettingsRequested;
    public event Action? QuitRequested;
    /// A place the Windows app does not have yet: the window says so in plain words (never a silent no-op).
    public event Action<string>? NotYet;

    public AppModel(Toolkit toolkit, AppConfig config, string? configPath = null)
    {
        Toolkit = toolkit;
        Config = config;
        this.configPath = configPath;
    }

    /// A sample model: the state from a file, commands recorded (and a few of them change the sample, so a test sees
    /// Pause become Resume, a sent task appear, an abandoned task end).
    public static AppModel Sample(string stateFile, string? recordFile)
    {
        var tk = new Toolkit("sample-kit") { Sample = true };
        var cfg = new AppConfig { FirstRunDone = true, OrganismPath = Path.GetTempPath(), ArtifactsSeen = 1 };
        var text = File.ReadAllText(stateFile);
        var m = new AppModel(tk, cfg) { State = AppState.Decode(text) };
        // the sample's loops (a key AppState does not read): `loops` commands answer from them and change them
        if (System.Text.Json.Nodes.JsonNode.Parse(text)?["sample_loops"] is System.Text.Json.Nodes.JsonNode sl)
            m.sampleLoops = sl.Deserialize<List<TurtleLoop>>(Json.Options);
        if (System.Text.Json.Nodes.JsonNode.Parse(text)?["sample_live"] is System.Text.Json.Nodes.JsonNode lv) m.sampleLive = lv.ToJsonString();
        if (System.Text.Json.Nodes.JsonNode.Parse(text)?["sample_artifacts"] is System.Text.Json.Nodes.JsonArray sa)
            m.sampleArtifacts = sa.Select(Artifact.From).Where(x => x != null).Select(x => x!).ToList();
        m.LoadSampleMesh(text);                          // W7: `sample_mesh` answers the mesh verbs
        m.LoadSampleOwnBrowser(text);                    // W8: `sample_own_browser` answers `browser own` and the switch
        if (System.Text.Json.Nodes.JsonNode.Parse(text)?["sample_story"] is System.Text.Json.Nodes.JsonNode st) m.sampleStory = st.ToJsonString();
        tk.SampleReply = args => m.SampleEffect(args);
        if (recordFile != null)
            tk.CommandRan += rc =>
            {
                lock (tk) File.AppendAllText(recordFile, JsonSerializer.Serialize(new { args = rc.Args, at = rc.At }) + "\n");
            };
        return m;
    }

    CommandResult SampleEffect(IReadOnlyList<string> a)
    {
        var s = State;
        var ok = new CommandResult(0, "", "", false);
        if (s == null || a.Count < 2) return ok;
        switch (a[0] == "turtle" ? a[1] : a[0])
        {
            case "pause": s.Paused = true; break;
            case "resume": s.Paused = false; break;
            case "match-abandon": return new CommandResult(0, "{\"phrase\": false, \"match\": null}", "", false);
            case "urgent":
                (s.Requests ??= new()).Insert(0, new AppState.Request { Id = "s" + s.Requests.Count, Asked = a[2], State = "waiting" });
                break;
            case "abandon":
                var r = s.Requests?.FirstOrDefault(x => x.Id == a[2]);
                if (r != null) r.State = "abandoned";
                break;
            case "stop-turn": s.Now = null; break;
            case "mesh": return SampleMeshReply(a);
            case "browser" when a.Count > 1 && a[1] == "own": return SampleOwnBrowserReply(a);
            case "capabilities": return SampleCapabilitiesReply(a);
            case "loops": return SampleLoops(a);
            case "artifacts": return SampleArtifacts(a);
            case "received" when a.Count > 3 && a[2] == "delete":
                sampleArtifacts?.RemoveAll(x => x.Id == a[3]);
                return new CommandResult(0, "{\"ok\": true}", "", false);
            case "story": return new CommandResult(sampleStory != null ? 0 : 1, sampleStory ?? "{\"ok\": false, \"error\": \"That task is no longer in Turtle's record.\"}", "", false);
            case "support-bundle":
                return new CommandResult(0, "{\"ok\": true, \"path\": \"C:\\\\Users\\\\sample\\\\Downloads\\\\Coherent-Turtle-support.zip\"}", "", false);
            case "live": return new CommandResult(0, s.Now == null ? "{\"running\": false}" : sampleLive ?? "{\"running\": false}", "", false);
        }
        return ok;
    }

    CommandResult SampleLoops(IReadOnlyList<string> a)
    {
        var all = sampleLoops ??= new();
        string Reply(object o) => JsonSerializer.Serialize(o);
        var verb = a.Count > 2 ? a[2] : "";
        if (verb == "--json") return new CommandResult(0, Reply(new { loops = all }), "", false);
        var dash = a.ToList().IndexOf("--");
        string? Flag(string f) => a.Take(dash < 0 ? a.Count : dash).FirstOrDefault(x => x.StartsWith(f + "="))?[(f.Length + 1)..];
        string? TaskArg() => dash >= 0 && dash + 1 < a.Count ? a[dash + 1] : null;
        void Every(TurtleLoop l, string? e)
        {
            if (e == null) return;
            l.Schedule = null; l.Daily = null; l.Days = null; l.EveryMin = null;
            if (e.StartsWith("daily@")) l.Daily = e[6..];
            else if (e.StartsWith("weekdays@")) { l.Daily = e[9..]; l.Days = "weekdays"; }
            else l.EveryMin = e == "hourly" ? 60 : e.EndsWith("h") ? int.Parse(e[..^1]) * 60 : int.Parse(e.TrimEnd('m'));
        }
        TurtleLoop? Find(int i) => a.Count > i ? all.FirstOrDefault(l => l.Id == a[i]) : null;
        switch (verb)
        {
            case "add":
                var n = new TurtleLoop { Id = "L" + (all.Count + 1), Name = Flag("--name"), Task = TaskArg(), On = true,
                                         Notify = Flag("--notify") != "off", NextInMin = 30 };
                Every(n, Flag("--every"));
                all.Insert(0, n);
                return new CommandResult(0, Reply(new { loop = n }), "", false);
            case "edit":
                if (Find(3) is not TurtleLoop e) return new CommandResult(2, "", "[organism] error: no such loop", false);
                if (Flag("--name") is string nm) e.Name = nm.Length == 0 ? null : nm;
                Every(e, Flag("--every"));
                if (a.Contains("--on")) e.On = true;
                if (a.Contains("--off")) e.On = false;
                if (Flag("--notify") is string no) e.Notify = no == "on";
                if (TaskArg() is string t) e.Task = t;
                return new CommandResult(0, Reply(new { loop = e }), "", false);
            case "remove":
                if (Find(3) is not TurtleLoop r) return new CommandResult(2, "", "[organism] error: no such loop", false);
                all.Remove(r);
                return new CommandResult(0, Reply(new { removed = r.Id }), "", false);
            case "run-now":
                if (Find(3) is not TurtleLoop q) return new CommandResult(2, "", "[organism] error: no such loop", false);
                var was = q.LastResult;
                q.LastResult = "queued";
                var reply = q.Copy();
                if (was is "queued" or "working") reply.Skipped = true;
                return new CommandResult(0, Reply(new { loop = reply }), "", false);
        }
        return new CommandResult(0, "", "", false);
    }

    CommandResult SampleArtifacts(IReadOnlyList<string> a)
    {
        var all = sampleArtifacts ??= new();
        var verb = a.Count > 2 ? a[2] : "";
        if (verb == "--json")
        {
            int i = a.ToList().IndexOf("--which");
            var which = i > 0 && i + 1 < a.Count ? a[i + 1] : "all";
            var rows = all.Where(x => which == "all" || (which == "shared") == x.IsShared).ToList();
            int li = a.ToList().IndexOf("--limit");
            int limit = li > 0 && li + 1 < a.Count ? int.Parse(a[li + 1], System.Globalization.CultureInfo.InvariantCulture) : rows.Count;
            var arr = new System.Text.Json.Nodes.JsonArray(rows.Take(limit).Select(x => (System.Text.Json.Nodes.JsonNode?)Row(x)).ToArray());
            return new CommandResult(0, new System.Text.Json.Nodes.JsonObject { ["total"] = all.Count, ["more"] = rows.Count > limit, ["artifacts"] = arr }.ToJsonString(), "", false);
        }
        if (verb == "demote" && a.Count > 3) { all.RemoveAll(x => x.Id == a[3]); return new CommandResult(0, "{\"ok\": true}", "", false); }
        if (verb == "promote" && a.Count > 3)
        {
            if (a[3].EndsWith(".exe", StringComparison.OrdinalIgnoreCase))
                return new CommandResult(2, "", "[organism] error: a program can't be an artifact", false);
            all.Insert(0, new Artifact { Id = "p" + all.Count, Kind = "document", Path = a[3], Origin = "own", Exists = true });
            return new CommandResult(0, "{\"ok\": true}", "", false);
        }
        return new CommandResult(0, "", "", false);
    }

    static System.Text.Json.Nodes.JsonObject Row(Artifact x)
    {
        var o = new System.Text.Json.Nodes.JsonObject
        {
            ["id"] = x.Id, ["kind"] = x.Kind, ["title"] = x.Title, ["path"] = x.Path, ["url"] = x.Url, ["app_name"] = x.AppName,
            ["bytes"] = x.Bytes, ["made_at"] = x.MadeAt, ["origin"] = x.Origin, ["exists"] = x.Exists, ["kind_warning"] = x.KindWarning,
            ["note"] = x.Note, ["safe_mode"] = x.SafeMode,
        };
        if (x.HasSharedBy) o["shared_by"] = new System.Text.Json.Nodes.JsonObject { ["name"] = x.SharedByName, ["fingerprint"] = x.SharedByFingerprint };
        return o;
    }

    public string TurtleName => Presenter.TurtleName(State);
    public Mood Mood => Presenter.MoodOf(StateError == null ? State : null, StateError);
    public int? ArtifactsNew => Presenter.ArtifactsNew(State?.ArtifactsTotal, Config.ArtifactsSeen);

    /// What you asked, newest first (at most 5), with the task just sent until the toolkit lists it.
    public List<AppState.Request> Feed
    {
        get
        {
            var rows = (State?.Requests ?? new()).Take(5).ToList();
            if (PendingTask is string t && !rows.Any(r => r.Asked == t))
                rows.Insert(0, new AppState.Request { Id = "pending", Asked = t, State = "waiting" });
            return rows.Take(5).ToList();
        }
    }

    public AppState.Request? RunningRequest => (State?.Requests ?? new()).FirstOrDefault(r => r.State == "working" && r.Id != "pending");

    /// Only an open decision to report: its own card asks, so the status card would only repeat it.
    public bool OnlyDecision
    {
        get
        {
            var s = State;
            if (s == null) return false;
            return Presenter.OpenDecisions(s).Count > 0 && s.Now == null && s.WaitingOnInfo == null && s.Paused != true
                && !(s.Mode == "turtle" && s.LoopRunning == false);
        }
    }

    void Fire() => Changed?.Invoke();

    async void FlashFor(string text, int seconds = 5)
    {
        Flash = text;
        int gen = ++flashGen;
        Fire();
        await Task.Delay(TimeSpan.FromSeconds(seconds));
        if (gen == flashGen) { Flash = null; Fire(); }
    }

    public async Task Poll()
    {
        if (polling || Preview || Toolkit.Organism == null) return;
        polling = true;
        try
        {
            var (s, err) = await Toolkit.AppState();
            if (s != null)
            {
                State = s;
                if (PendingTask is string t && (s.Now != null || (s.Requests ?? new()).Any(r => r.Asked == t))) PendingTask = null;
            }
            StateError = err;
            Error = err;
            Fire();
        }
        finally { polling = false; }
        // the open tab is read again while the window shows it, at most every 30 s (AppModel.swift tabPollSeconds)
        if (Tab == PanelTab.Loops && LoopDraft == null && WindowShown && DateTime.UtcNow - loopsReadAt >= TimeSpan.FromSeconds(30))
            await LoadLoops();
        if (Tab == PanelTab.Artifacts && WindowShown && DateTime.UtcNow - artifactsReadAt >= TimeSpan.FromSeconds(30))
            await LoadArtifacts();
    }

    async Task Refresh()
    {
        if (Preview) { Fire(); return; }
        await Poll();
    }

    public void SetTab(PanelTab t)
    {
        Tab = t;
        if (t == PanelTab.Artifacts && State?.ArtifactsTotal is int total && Config.ArtifactsSeen != total)
        {
            Config.ArtifactsSeen = total;
            SaveConfig();
        }
        Fire();
        if (t == PanelTab.Loops) _ = LoadLoops();
        if (t == PanelTab.Artifacts) _ = LoadArtifacts();
        if (t == PanelTab.Artifacts && ArtifactFilter == ArtifactFilter.Shared) _ = LoadShares();
    }

    /// Settings scrolled to Safety (the Turtle window's safety line: Open). Mac AppModel.showSafety.
    public void ShowSafety() => SettingsRequested?.Invoke(SettingsPlace.Safety);

    void SaveConfig()
    {
        if (configPath == null || Preview) return;
        try { Config.Save(configPath); } catch (IOException) { } catch (UnauthorizedAccessException) { }
    }

    public async Task Send()
    {
        var t = TaskText.Trim();
        if (t.Length == 0 || Busy != null) return;
        // "stop working on X" naming one clear task: ask whether to abandon it (owner 2026-12-23)
        if (Presenter.MayBeStop(t) && await Toolkit.MatchAbandon(t) is { Match: { } hit })
        {
            AbandonAsk = new AbandonAsk(hit.Id, hit.Asked ?? "", t);
            ShowWindowRequested?.Invoke();
            Fire();
            return;
        }
        await Submit(t);
    }

    /// The most characters a task may have on Windows (the command line's limit, with room for the rest).
    public const int TaskMax = 30_000;

    public static string? TooLong(string t) => t.Length <= TaskMax ? null
        : $"This task is too long to send on Windows: {t.Length:N0} characters, at most {TaskMax:N0}. Put the details in a "
          + "file in Turtle's folder and ask Turtle to read it.";

    public async Task Submit(string t)
    {
        if (TooLong(t) is string tl) { Error = tl; Fire(); return; }
        Busy = "Sending...";
        SendFailed = false;
        Fire();
        var r = await Toolkit.Ask(t);
        Busy = null;
        if (r.Ok)
        {
            Error = null;
            TaskText = "";
            if (State?.Now == null)
            {
                PendingTask = t;
                FlashFor("Sent.");
                _ = ClearPending(t);
            }
            else FlashFor($"Added. {TurtleName} starts it when the current task is done.");
            await Refresh();
        }
        else
        {
            Error = $"Your task wasn't sent. {r.Message} Try again in a moment.";
            SendFailed = true;
            Fire();
        }
    }

    async Task ClearPending(string t)
    {
        await Task.Delay(TimeSpan.FromSeconds(60));
        if (PendingTask == t) { PendingTask = null; Fire(); }
    }

    public async Task RepeatTask(RepeatChoice c)
    {
        var t = TaskText.Trim();
        if (t.Length == 0) return;
        if (LoopWords.Minutes(c) is not int minutes)
        {
            // a time of day: the form in Loops opens with the task, so the time can be picked (Cancel puts it back)
            LoopDraft = new LoopDraft { Task = t, Choice = c, FromTaskBox = t };
            TaskText = "";
            Tab = PanelTab.Loops;
            Fire();
            return;
        }
        Busy = "Making the loop...";
        Fire();
        var r = await Toolkit.Run(Toolkit.LoopAddArguments(LoopWords.Every(minutes), null, t), TimeSpan.FromSeconds(30));
        Busy = null;
        if (!r.Ok) { Error = "The loop wasn't made: " + r.Message; Fire(); return; }
        Error = null;
        TaskText = "";
        FlashFor(LoopWords.LoopMade(LoopWords.Words(minutes), TurtleName), 6);
        await Refresh();
    }

    public async Task TogglePause()
    {
        var r = State?.Paused == true ? await Toolkit.Resume() : await Toolkit.Pause();
        if (!r.Ok) Error = r.Message;
        await Refresh();
    }

    public async Task StopTask()
    {
        var r = await Toolkit.StopTurn();
        if (!r.Ok) Error = r.Message;
        FlashFor("Stopping this task...");
        await Refresh();
    }

    public async Task Decide(string path, string? inputType, string optionId)
    {
        var r = await Toolkit.Decide(path, inputType, optionId);
        if (r.Ok) FlashFor("Answer sent."); else { Error = r.Message; Fire(); }
        await Refresh();
    }

    /// Try Again: the task's own words asked again; the task box is left as it is (AppModel.swift tryAgain).
    public async Task TryAgain(string text)
    {
        var t = text.Trim();
        if (t.Length == 0) return;
        if (TooLong(t) is string tl) { Error = tl; Fire(); return; }
        var r = await Toolkit.Ask(t);
        if (r.Ok) { Error = null; FlashFor("Asked again."); await Refresh(); }
        else { Error = "That didn't work: " + r.Message; Fire(); }
    }

    /// Opening an app's address: Turtle starts the app first, then the address it answers (AppModel.swift
    /// openAppAddress). Returns the address to open, or null when the app could not be started (said as the error).
    public async Task<string?> AppAddress(string url)
    {
        var (reply, err) = await Toolkit.OpenApp(url);
        if (err != null) { Error = "The app couldn't be started: " + err; Fire(); return null; }
        return reply?.Url is string u && Presenter.IsAppUrl(u) ? u : url;
    }

    public void AskAbandon(AppState.Request r, string from = "panel")
    {
        AbandonAsk = new AbandonAsk(r.Id, r.Asked ?? "", null, from);
        if (from == "panel") ShowWindowRequested?.Invoke();
        Fire();
    }

    // ---- Watch (AppModel.swift startLive / refreshLive)

    bool liveBusy;
    CancellationTokenSource? liveTimer;

    /// Watch is open: read the running task now and every 2 s until StopLive. Called on the UI thread; the loop stays
    /// on it (each await comes back to the caller's context, like the Mac's main-actor timer), so Changed is never
    /// raised from a pool thread (review W6b-1 M1).
    public void StartLive()
    {
        liveTimer?.Cancel();
        Live = null;                           // never the last session's task: "Nothing is running" until read
        LiveRead = false;
        var cts = liveTimer = new CancellationTokenSource();
        _ = LiveLoop(cts.Token);
    }

    async Task LiveLoop(CancellationToken stop)
    {
        while (!stop.IsCancellationRequested)
        {
            await RefreshLive();
            try { await System.Threading.Tasks.Task.Delay(2000, stop); } catch (TaskCanceledException) { break; }
        }
    }

    public void StopLive() { liveTimer?.Cancel(); liveTimer = null; }

    public async Task RefreshLive()
    {
        if (liveBusy) return;
        liveBusy = true;
        try { Live = await Toolkit.Live(); LiveRead = true; Fire(); }
        finally { liveBusy = false; }
    }

    /// Cancel: clears the question only if it is still the one that was asked (a newer one from the other window stays).
    public void CancelAbandon(AbandonAsk? asked = null)
    {
        if (asked != null && !ReferenceEquals(asked, AbandonAsk)) return;
        AbandonAsk = null;
        Fire();
    }

    public async Task Abandon(AbandonAsk a)
    {
        AbandonAsk = null;
        var r = await Toolkit.Abandon(a.Id, a.Typed ?? "you abandoned it");
        if (r.Ok)
        {
            Error = null;
            if (a.Typed != null) TaskText = "";
            FlashFor($"Abandoned. {TurtleName} will not go back to it.");
        }
        else Error = "That didn't work: " + r.Message;
        await Refresh();
    }

    public async Task ResumeTask(AppState.Request r)
    {
        var res = await Toolkit.ResumeTask(r.Id);
        if (res.Ok) { Error = null; FlashFor($"Resumed. {TurtleName} picks it up again."); }
        else Error = "That didn't work: " + res.Message;
        await Refresh();
    }

    // ---- Loops (AppModel.swift loadLoops ... removeLoop)

    bool loopsAgain;
    Task? loopsReading;
    DateTime loopsReadAt = DateTime.MinValue;
    /// The Turtle window is on screen (set by the window): tabs are read again only while it shows.
    public bool WindowShown { get; set; }

    /// Reads the list; a call while a read runs asks for one more read and waits for it (so a caller deciding on the
    /// list, like Save, never decides on the old one).
    public Task LoadLoops()
    {
        if (loopsReading != null) { loopsAgain = true; return loopsReading; }
        var t = ReadLoops();
        if (!t.IsCompleted) loopsReading = t;          // (a read that finished at once has already cleared itself)
        return t;
    }

    async Task ReadLoops()
    {
        try
        {
            do
            {
                loopsAgain = false;
                loopsReadAt = DateTime.UtcNow;
                var (l, e) = await Toolkit.Loops();
                if (l != null) { Loops = l.Loops ?? new(); LoopsNote = null; }
                else LoopsNote = e != null ? "Loops couldn't be read: " + e : $"Loops couldn't be read. {TurtleName} will try again in a moment.";
                Fire();
            } while (loopsAgain);
        }
        finally { loopsReading = null; }
    }

    /// Show a loop change at once, then read the list again (next run times come from the toolkit).
    async Task<bool> ApplyLoop((LoopReply? Value, string? Error) reply, string? ok)
    {
        if (reply.Error != null) { LoopsNote = "That didn't work: " + reply.Error; Fire(); return false; }
        LoopsNote = null;
        if (reply.Value?.Loop is TurtleLoop l && Loops != null)
        {
            var i = Loops.FindIndex(x => x.Id == l.Id);
            if (i >= 0) Loops[i] = l; else Loops.Insert(0, l);
        }
        if (reply.Value?.Removed is string id) Loops?.RemoveAll(x => x.Id == id);
        if (ok != null) FlashFor(ok); else Fire();
        await LoadLoops();
        return true;
    }

    public void NewLoop() { LoopDraft = new LoopDraft(); LoopsNote = null; Fire(); }
    public void EditLoop(TurtleLoop l) { LoopDraft = new LoopDraft(l); LoopsNote = null; Fire(); }

    /// Cancel on the form: a task brought over by Repeat goes back into the task box.
    public void CancelLoopDraft()
    {
        if (LoopDraft?.FromTaskBox is string t && TaskText.Trim().Length == 0) TaskText = t;
        LoopDraft = null;
        LoopsNote = null;
        Fire();
    }

    public bool LoopSaving { get; private set; }

    /// Save the New Loop / Edit form.
    public async Task SaveLoopDraft()
    {
        if (LoopDraft is not LoopDraft d || LoopSaving) return;
        var task = d.Task.Trim();
        if (task.Length == 0 || d.Schedule is not LoopSchedule sched) return;
        bool changed = d.Editing == null || Loops?.FirstOrDefault(x => x.Id == d.Editing)?.Task != task;
        if (changed && TooLong(task) is string tl) { LoopsNote = tl; Fire(); return; }
        var name = d.Name.Trim();
        LoopSaving = true;
        Fire();
        try
        {
            if (d.Editing is string id0 && Loops?.Any(x => x.Id == id0) != true) await LoadLoops();
            if (d.Editing is string id1 && Loops?.Any(x => x.Id == id1) != true)
            {
                // deleted elsewhere: never re-created by an add
                LoopDraft = null;
                LoopsNote = null;
                FlashFor("This loop was deleted.");
            }
            else if (d.Editing is string id && Loops!.First(x => x.Id == id) is TurtleLoop old)
            {
                var r = await Toolkit.EditLoop(id,
                    name: name == (old.Name ?? "") ? null : name,
                    every: sched == LoopSchedule.Of(old) ? null : sched.EveryArg,
                    notify: d.Notify == (old.Notify != false) ? null : d.Notify,
                    task: task == (old.Task ?? "") ? null : task);
                if (await ApplyLoop(r, "Loop saved.")) LoopDraft = null;
            }
            else
            {
                var r = await Toolkit.AddLoop(sched.EveryArg, name, task, d.Notify);
                if (await ApplyLoop(r, LoopWords.LoopMade(LoopText.ShownSchedule(sched.Words, Clocks), TurtleName))) LoopDraft = null;
            }
        }
        finally { LoopSaving = false; Fire(); }
    }

    /// A loop change: its buttons wait until the answer is in.
    async Task LoopChange(string id, Func<Task> work)
    {
        if (!LoopsBusy.Add(id)) return;
        Fire();
        try { await work(); }
        finally { LoopsBusy.Remove(id); Fire(); }
    }

    public async Task SetLoop(TurtleLoop l, bool on)
    {
        // shown at once; the list read after it wins
        if (Loops?.FirstOrDefault(x => x.Id == l.Id) is TurtleLoop x) x.On = on;
        await LoopChange(l.Id, async () =>
        {
            if (!await ApplyLoop(await Toolkit.EditLoop(l.Id, on: on), null)) await LoadLoops();
        });
    }

    public async Task RunLoopNow(TurtleLoop l)
    {
        await LoopChange(l.Id, async () =>
        {
            var r = await Toolkit.RunLoopNow(l.Id);
            await ApplyLoop(r, r.Error == null ? LoopText.RunNowText(r.Value, TurtleName) : null);
        });
        await Refresh();
    }

    public async Task RemoveLoop(TurtleLoop l)
    {
        await LoopChange(l.Id, async () => { await ApplyLoop(await Toolkit.RemoveLoop(l.Id), "Loop deleted."); });
    }

    // ---- Artifacts (AppModel.swift loadArtifacts ... deleteReceived)

    DateTime artifactsReadAt = DateTime.MinValue;
    bool artifactsAgain;
    Task? artifactsReading;

    public Task LoadArtifacts()
    {
        if (artifactsReading != null) { artifactsAgain = true; return artifactsReading; }
        var t = ReadArtifacts();
        if (!t.IsCompleted) artifactsReading = t;
        return t;
    }

    async Task ReadArtifacts()
    {
        try
        {
            do
            {
                artifactsAgain = false;
                artifactsReadAt = DateTime.UtcNow;
                int want = ArtifactsWanted;
                var which = ArtifactFilter;
                var (a, e) = await Toolkit.Artifacts(want + 1, which);
                // the filter or the page size changed meanwhile: that change's own read follows
                if (which != ArtifactFilter || want != ArtifactsWanted) { artifactsAgain = true; continue; }
                if (a != null)
                {
                    var p = ArtifactList.Page(a, want);
                    Artifacts = p.Items;
                    ArtifactsMore = p.More;
                    ArtifactsNote = null;
                }
                else ArtifactsNote = e != null ? "The list couldn't be read: " + e : $"The list couldn't be read. {TurtleName} will try again in a moment.";
                Fire();
            } while (artifactsAgain);
        }
        finally { artifactsReading = null; }
    }

    /// All / Mine / Shared with me: the list is read again from its first page.
    public async Task SetArtifactFilter(ArtifactFilter f)
    {
        if (f == ArtifactFilter) return;
        ArtifactFilter = f;
        ArtifactsWanted = ArtifactText.Page;
        Artifacts = null;
        Fire();
        if (f == ArtifactFilter.Shared) _ = LoadShares();      // W7: items waiting for Accept or on their way
        await LoadArtifacts();
    }

    public async Task MoreArtifacts()
    {
        if (!ArtifactsMore) return;
        ArtifactsWanted += ArtifactText.Page;
        await LoadArtifacts();
    }

    /// "Add a file...": the file the person picked joins Artifacts (a refusal is the toolkit's sentence).
    public async Task AddArtifact(string path)
    {
        if (ArtifactAdding) return;
        ArtifactAdding = true;
        Fire();
        try
        {
            var (_, e) = await Toolkit.PromoteArtifact(path);
            if (e != null) { ArtifactsNote = "That file wasn't added: " + e; Fire(); return; }
            ArtifactsNote = null;
            await LoadArtifacts();
        }
        finally { ArtifactAdding = false; Fire(); }
    }

    /// Remove from Artifacts: off the list; the file stays where it is.
    public async Task RemoveArtifact(Artifact a)
    {
        var (_, e) = await Toolkit.DemoteArtifact(a.Id);
        if (e != null) { ArtifactsNote = "That didn't work: " + e; Fire(); return; }
        ArtifactsNote = null;
        Artifacts?.RemoveAll(x => x.Id == a.Id);
        Fire();
        await LoadArtifacts();
    }

    /// Delete a received item from this PC.
    public async Task DeleteReceived(Artifact a)
    {
        var (_, e) = await Toolkit.DeleteReceived(a.Id);
        if (e != null) { ArtifactsNote = "That didn't work: " + e; Fire(); return; }
        ArtifactsNote = null;
        Artifacts?.RemoveAll(x => x.Id == a.Id);
        Fire();
        await LoadArtifacts();
    }

    public void Quit() => QuitRequested?.Invoke();

    public void Say(string notYet) => NotYet?.Invoke(notYet);
}
