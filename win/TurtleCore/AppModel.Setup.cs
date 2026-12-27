using System.Text.Json;
using System.Text.Json.Nodes;

namespace TurtleCore;

/// First-run setup (Mac AppModel.swift "setup (first run)": beginSetup, adopt, createFresh, setupModel, finishSetup,
/// loadModelForSetup, ensureLoopRuns) and keeping the loop alive on Windows (LoopKeeper). W6b-2b unit: setup.
/// Shown in THE Turtle window in place of Now (one surface) while NeedsSetup. Every action is an existing toolkit
/// command; the model choice is ModelChoice (Models.cs), the same core Settings > Model uses.
public sealed partial class AppModel
{
    public SetupStep Step { get; private set; } = SetupStep.Welcome;
    public List<SetupItem> SetupItems { get; private set; } = new();
    /// the machine check is running (Continue waits for its words)
    public bool MachineChecking { get; private set; }
    /// "Show other models" on the model step
    public bool SetupShowAll { get; private set; }
    /// Background step: start the app (and so the turtle) when the person signs in to Windows
    public bool SetupStartAtSignIn { get; set; } = true;
    /// the name setup finished with (State may not be read yet)
    public string? SetupName { get; private set; }
    bool? setupShowing;
    bool setupBusy;
    JsonObject? setupSample;
    string? setupSampleState;

    /// Setup shows instead of Now: before the first setup finished, and on its last step until "Open <name>".
    public bool NeedsSetup => setupShowing ??= setupSample != null || (!Preview && !Config.FirstRunDone);

    public SetupGate Gate => SetupGate.Of(Models.MachineNote != null ? null : Models.Machine, Models.MachineNote, MachineChecking);

    string Home => Environment.GetFolderPath(Environment.SpecialFolder.UserProfile);
    string Tilde(string p) => FolderText.Tilde(p, Preview ? @"C:\Users\you" : null);

    /// The welcome step, then this PC's check at once (its verdict is on screen before anything is made or downloaded).
    public async Task BeginSetup()
    {
        Step = SetupStep.Welcome;
        SetupItems = new();
        if (Config.OrganismPath is string p && !Preview && !SetupPlaces.IsOrganism(p)) Toolkit.Organism = null;
        Fire();
        await CheckMachine();
    }

    /// `organism machine check --json` (Check Again after installing a driver runs it again).
    public async Task CheckMachine()
    {
        if (MachineChecking) return;
        MachineChecking = true;
        Fire();
        try
        {
            await Models.LoadMachine();
            // sample: the answer is recorded at once and shown after a while, as a real check takes time
            if (setupSample?["check_delay_s"] is JsonValue d && d.TryGetValue(out double secs)) await Task.Delay(TimeSpan.FromSeconds(secs));
        }
        finally { MachineChecking = false; Fire(); }
    }

    /// Continue (or Continue Anyway) on the welcome step: only once the verdict was shown and allows it.
    public async Task SetupContinue()
    {
        if (setupBusy || Step.Kind != SetupKind.Welcome || !Gate.CanContinue) return;
        var carry = CarryOnFolder();
        var existing = SetupPlaces.Existing(Home, Config.OrganismPath, carry, Preview ? SampleIsOrganism : null);
        if (carry == null && existing.Count > 0) { Step = SetupStep.Existing(existing); Fire(); return; }
        await CreateFresh();
    }

    /// A setup this app began and left before it finished continues with that folder (Mac createFresh carryOn).
    string? CarryOnFolder() =>
        !Config.FirstRunDone && Config.CreatedByApp && Config.OrganismPath is string p
        && (Preview ? SampleIsOrganism(p) : SetupPlaces.IsOrganism(p)) ? p : null;

    bool SampleIsOrganism(string p) => setupSample?["existing"] is JsonArray a && a.Any(x => (string?)x == p);

    /// A new organism in %USERPROFILE%\Turtle, in turtle mode on the local model (Mac createFresh).
    public async Task CreateFresh()
    {
        if (setupBusy) return;
        setupBusy = true;
        try
        {
            if (CarryOnFolder() is string carry)
            {
                if (PrivateProblem(carry)) return;
                Toolkit.Organism = carry;
                await ToModelStep();
                return;
            }
            var dir = Preview ? @"C:\Users\you\Turtle" : SetupPlaces.FreshOrganism(Home);
            if (PrivateProblem(dir)) return;
            Step = SetupStep.Working($"Creating your Turtle folder at {Tilde(dir)}...");
            Fire();
            Toolkit.Organism = null;                 // init runs outside any organism
            var i = await Toolkit.Run(new[] { "init", dir, "--name", "Turtle", "--binder", SetupText.Binder }, TimeSpan.FromSeconds(300));
            if (!i.Ok) { Step = SetupStep.Failed("The Turtle folder could not be created: " + i.Message); Fire(); return; }
            Toolkit.Organism = dir;
            var on = await Toolkit.Run(new[] { "turtle", "on", "--local" }, TimeSpan.FromSeconds(120));
            if (!on.Ok) { Step = SetupStep.Failed("Turtle could not be switched on: " + on.Message); Fire(); return; }
            await SetOpenCode(dir);
            Config.OrganismPath = dir;
            Config.CreatedByApp = true;
            SaveConfig();
            await ToModelStep();
        }
        finally { setupBusy = false; }
    }

    /// A turtle folder inside Documents, Desktop, Downloads, OneDrive, ...: tasks could never use it (winturn PRIVATE).
    bool PrivateProblem(string dir)
    {
        // by real paths: a junction in the user folder that points into Documents is inside Documents (review m7)
        if (Preview || SetupPlaces.InsidePrivate(SetupPlaces.RealPath(dir), SetupPlaces.PrivatePlaces()) is not string inside) return false;
        Step = SetupStep.Failed($"The Turtle folder {dir} is inside {inside}, which Windows keeps closed to Turtle's tasks, so "
                                + "Turtle could not work there. Move the folder into your user folder (for example "
                                + @"C:\Users\<you>\Turtle), then click Try Again.");
        Fire();
        return true;
    }

    /// The agent program the turtle runs on the local model (kit\.tools\opencode\opencode.exe), as the Mac does.
    async Task SetOpenCode(string dir)
    {
        if (Preview) { await Toolkit.Run(new[] { "(app)", "setenv", "OPENCODE_BIN" }); return; }
        var oc = Path.Combine(Toolkit.Kit, ".tools", "opencode", Toolkit.IsWindows ? "opencode.exe" : "opencode");
        if (!File.Exists(oc)) return;
        var (py, _) = Toolkit.Command();
        if (!Toolkit.IsWindows) py = Path.Combine(Toolkit.Kit, ".tools", "bin", "python3");
        await Task.Run(() => Toolkit.Exec(py, new[] { "-B", Path.Combine(Toolkit.Kit, "lib", "install", "local_model.py"), "setenv", dir, "OPENCODE_BIN", oc },
                                          Toolkit.Environment(), dir, TimeSpan.FromSeconds(60)));
    }

    async Task ToModelStep()
    {
        Step = SetupStep.Model;
        SetupShowAll = false;
        Models.ClearMessages();
        Fire();
        await Task.WhenAll(Models.LoadRecommendation(), Models.LoadFinder());
    }

    /// Keep an earlier turtle folder: this app runs it from now on (`turtle adopt`). Windows has no earlier background
    /// service to remove (and `turtle uninstall` on Windows removes Turtle's access entries for every organism here).
    public async Task Adopt(string folder)
    {
        if (setupBusy) return;
        setupBusy = true;
        try
        {
            if (PrivateProblem(folder)) return;
            Step = SetupStep.Working($"Connecting Turtle to {Tilde(folder)}...");
            Fire();
            Toolkit.Organism = folder;
            var ad = await Toolkit.Run(new[] { "turtle", "adopt" }, TimeSpan.FromSeconds(300));
            if (!ad.Ok) { Step = SetupStep.Failed("Turtle couldn't use this folder: " + ad.Message); Fire(); return; }
            Config.OrganismPath = folder;
            Config.CreatedByApp = false;
            SaveConfig();
            var st = await Toolkit.Run(new[] { "model", "status", "--json" }, TimeSpan.FromSeconds(60));
            if (st.Out.Contains("\"model\"", StringComparison.Ordinal)) ToBackground();
            else await ToModelStep();
        }
        finally { setupBusy = false; }
    }

    /// Download and Use / Use on the model step (Mac setupModel): on to the last step when the model is in use.
    public async Task SetupModel(string id)
    {
        if (setupBusy) return;
        setupBusy = true;
        try
        {
            Step = SetupStep.Working("Getting the model ready...");
            Fire();
            if (await Models.Use(id)) ToBackground();
            else { Step = SetupStep.Model; Fire(); }
        }
        finally { setupBusy = false; }
    }

    /// The last step before Finish: the name field shows the name already set (Mac loadName).
    void ToBackground()
    {
        Step = SetupStep.Background;
        LoadName(reset: true);
    }

    public void SetupToggleAll() { SetupShowAll = !SetupShowAll; Fire(); }

    /// Finish: name, then load the model, a first test answer, the loop started and checked (Mac finishSetup).
    public async Task FinishSetup()
    {
        if (setupBusy || Step.Kind != SetupKind.Background) return;
        setupBusy = true;                    // before the first await: a second click on Finish does nothing
        try
        {
            var want = NameDraft.Trim();
            if (want.Length > 0 && Presenter.CleanName(want) == null) { await SetTurtleName(want); return; }   // says what is wrong
            var name = Presenter.CleanName(want) ?? Presenter.DefaultName;
            if (name != TurtleName && !await SetTurtleName(want)) return;
            SetupName = name;
            Step = SetupStep.Working($"Starting {name}...");
            SetupItems = new()
            {
                new SetupItem { Id = "folder", Text = "Turtle folder ready", State = SetupItemState.Done,
                                Detail = Config.OrganismPath is string p ? Tilde(p) : null },
                new SetupItem { Id = "load", Text = "Loading the model into memory" },
                new SetupItem { Id = "test", Text = "First test answer from the model" },
                new SetupItem { Id = "service", Text = $"Starting {name} in the background" },
                new SetupItem { Id = "loop", Text = $"Checking {name} is running" },
            };
            Fire();
            await LoadModelForSetup();
            SetItem("service", SetupItemState.Doing);
            if (SetupStartAtSignIn && !StartAtSignIn.On) await SetStartAtSignIn(true);
            // `turtle ensure` starts the loop first, then runs the periodic jobs (minutes on a new folder): the row waits
            // a few seconds for a refusal, then the loop's own status decides the next row
            var ensTask = StartEnsure();
            await Task.WhenAny(ensTask, Task.Delay(Preview ? 200 : 8000));
            var ens = ensTask.IsCompleted ? ensTask.Result : null;
            bool refused = ens is { Ok: false };
            SetItem("service", refused ? SetupItemState.Failed : SetupItemState.Done,
                    detail: refused ? ens!.Message : StartAtSignIn.On ? $"{name} starts when you sign in to Windows" : $"{name} starts when you open this app");
            Config.FirstRunDone = true;
            SaveConfig();
            SetItem("loop", SetupItemState.Doing);
            var runs = await EnsureLoopRuns();
            string? why = runs ? null : (await Toolkit.AppState()).State?.LoopWhy;
            SetItem("loop", runs ? SetupItemState.Done : SetupItemState.Failed,
                    detail: runs ? null : why != null ? $"Not running: {why}. This app tries again in a minute while it is open."
                                        : "It did not answer yet; this app tries again in a minute while it is open.");
            await Task.Delay(Preview ? 300 : 600);          // the last row is seen ticked before the step changes
            Step = SetupStep.Done;
            SetupItems = new();
            Fire();
        }
        finally { setupBusy = false; }
    }

    void SetItem(string id, SetupItemState st, string? text = null, double? progress = null, bool clearProgress = false, string? detail = null, bool clearDetail = false)
    {
        var it = SetupItems.FirstOrDefault(x => x.Id == id);
        if (it == null) return;
        it.State = st;
        if (text != null) it.Text = text;
        if (progress != null || clearProgress) it.Progress = progress;
        if (detail != null || clearDetail) it.Detail = detail;
        Fire();
    }

    /// `organism model start` (load, then a real 1-token answer), with the engine's own progress from `turtle loading
    /// --json` once a second, so the wait is never a bare spinner (Mac loadModelForSetup).
    async Task LoadModelForSetup()
    {
        SetItem("load", SetupItemState.Doing);
        var clock = DateTime.UtcNow;
        using var stop = new CancellationTokenSource();
        async Task Watch()
        {
            while (!stop.IsCancellationRequested)
            {
                var r = await Toolkit.Run(new[] { "turtle", "loading", "--json" }, TimeSpan.FromSeconds(20));
                if (stop.IsCancellationRequested) break;        // model start has finished: its outcome sets the rows
                int secs = (int)(DateTime.UtcNow - clock).TotalSeconds;
                var load = SetupItems.FirstOrDefault(x => x.Id == "load");
                if (LoadingState.Parse(r.Out)?.Load is { } l)
                {
                    var (text, progress) = SetupText.LoadLine(l, secs);
                    if (l.Phase == "ready")
                    {
                        SetItem("load", SetupItemState.Done, text, clearProgress: true, clearDetail: true);
                        SetItem("test", SetupItemState.Doing);
                    }
                    else if (load?.State == SetupItemState.Doing)
                        SetItem("load", SetupItemState.Doing, text, progress, clearProgress: progress == null, detail: l.Detail, clearDetail: l.Detail == null);
                }
                else if (load?.State == SetupItemState.Doing)
                    SetItem("load", SetupItemState.Doing, "Starting the model · " + Presenter.Clock(secs));
                try { await Task.Delay(1000, stop.Token); } catch (TaskCanceledException) { break; }
            }
        }
        var watcher = Watch();
        var r = await Toolkit.Run(new[] { "model", "start" }, TimeSpan.FromSeconds(1800));
        stop.Cancel();
        await watcher;
        if (!r.Ok && r.Message.Contains("has no model of its own", StringComparison.Ordinal))
        {
            SetItem("load", SetupItemState.Done, "The model server you set up is used (Turtle does not start one)", clearProgress: true,
                    detail: "Turtle checks it answers before each task.");
            SetItem("test", SetupItemState.Done, "First test answer: before the first task", clearDetail: true);
            return;
        }
        if (r.Ok)
        {
            var loadText = SetupItems.FirstOrDefault(x => x.Id == "load")?.Text ?? "";
            SetItem("load", SetupItemState.Done, loadText.Contains(" loaded", StringComparison.Ordinal) ? null : "Model loaded into memory",
                    clearProgress: true, clearDetail: true);
            SetItem("test", SetupItemState.Done, "First test answer from the model · " + Presenter.Clock((int)(DateTime.UtcNow - clock).TotalSeconds));
        }
        else
        {
            var why = r.TimedOut ? "It took too long." : r.Message.Split('\n')[0];
            bool loaded = SetupItems.FirstOrDefault(x => x.Id == "load")?.State == SetupItemState.Done;
            SetItem(loaded ? "test" : "load", SetupItemState.Failed, detail: why);
            if (!loaded) SetItem("test", SetupItemState.Failed, detail: "Not tried: the model did not load.");
        }
    }

    /// The loop answers within `seconds` (status read every 3 s); one more `turtle ensure` halfway (Mac ensureLoopRuns,
    /// which re-registers its login item there).
    public async Task<bool> EnsureLoopRuns(int seconds = 30)
    {
        for (int round = 0; round < 2; round++)
        {
            for (int i = 0; i < seconds / 3; i++)
            {
                var (s, _) = await Toolkit.AppState();
                if (s?.LoopRunning == true) { State = s; return true; }
                await Task.Delay(Preview ? 100 : 3000);
            }
            if (round == 0 && (ensureTask == null || ensureTask.IsCompleted)) _ = StartEnsure();
        }
        return false;
    }

    /// "Open <name>" on the last step: the window shows the turtle, the task box ready.
    public void CloseSetup()
    {
        setupShowing = false;
        Step = SetupStep.Welcome;
        Tab = PanelTab.Now;
        Fire();
        _ = Refresh();
    }

    // ---- keeping the loop alive (Windows has no launchd/systemd agent: the app supervises; LoopKeeper)

    DateTime? ensureRanAt;
    Task<CommandResult>? ensureTask;

    /// One `turtle ensure` at a time: a running one is joined, never started twice.
    Task<CommandResult> StartEnsure()
    {
        if (ensureTask is { IsCompleted: false } t) return t;
        ensureRanAt = DateTime.UtcNow;
        return ensureTask = Toolkit.Run(LoopKeeper.Ensure, LoopKeeper.Timeout);
    }

    /// Called from the app's 5-second timer: `turtle ensure` when LoopKeeper says it is due (also when the person left
    /// setup's last step open: the first setup is done once Finish ran).
    public async Task KeepLoopAlive(DateTime? now = null)
    {
        var at = now ?? DateTime.UtcNow;
        if (Preview || !Config.FirstRunDone || Toolkit.Organism == null || ensureTask is { IsCompleted: false }
            || !LoopKeeper.Due(ensureRanAt, at, State)) return;
        await StartEnsure();
    }

    /// The status card's "Start <name>" (Mac startTurtle): start the loop now.
    public async Task StartTurtle()
    {
        Busy = $"Starting {TurtleName}...";
        Fire();
        var t = StartEnsure();
        bool runs = false;
        for (int i = 0; i < 10 && !runs && !(t.IsCompleted && !t.Result.Ok); i++)     // the loop answers, or ensure refused
        {
            await Task.Delay(3000);
            var (s, _) = await Toolkit.AppState();
            if (s != null) State = s;
            runs = s?.LoopRunning == true;
        }
        Busy = null;
        if (t.IsCompleted && !t.Result.Ok) Error = $"{TurtleName} could not be started: {t.Result.Message}";
        Fire();
        await Refresh();
    }

    // ---- sample mode: `sample_setup` in the sample state file (the UI check's setup steps; app argument --setup)

    /// Sample mode: show setup, answering its commands from `sample_setup`; a download reports progress slowly (so the
    /// bar and Cancel can be seen) unless the model is already on this PC.
    public void UseSetupSample(string stateJson)
    {
        if (!Preview || setupSample != null) return;
        if (JsonNode.Parse(stateJson)?["sample_setup"] is not JsonObject o) return;
        setupSample = (JsonObject)o.DeepClone();
        setupSampleState = stateJson;
        setupShowing = null;
        Config.FirstRunDone = false;
        var before = Toolkit.SampleReply;
        Toolkit.SampleReply = a => SetupSampleEffect(a) ?? before?.Invoke(a) ?? new CommandResult(0, "", "", false);
        Models.DownloadRunner = SampleDownload;
    }

    CommandResult? SetupSampleEffect(IReadOnlyList<string> a)
    {
        var s = setupSample!;
        CommandResult Ok(JsonNode? n) => new(0, n?.ToJsonString() ?? "", "", false);
        if (a.Count >= 2 && a[0] == "machine") return Ok(s["machine"]);
        if (a.Count >= 2 && a[0] == "model" && a[1] == "recommend") return Ok(s["recommend"]);
        if (a.Count >= 2 && a[0] == "model" && a[1] == "finder") return Ok(s["finder"]);
        if (a.Count >= 2 && a[0] == "model" && a[1] == "use") return Ok(null);     // SampleDownload marks it in use
        if (a.Count >= 2 && a[0] == "model" && a[1] == "status")
            return Ok((s["finder"]?["rows"] as JsonArray)?.OfType<JsonObject>().Any(r => (bool?)r["in_use"] == true) == true
                      ? new JsonObject { ["model"] = "in-use" } : new JsonObject());
        if (a.Count >= 2 && a[0] == "turtle" && a[1] == "loading")
            return Ok(new JsonObject { ["load"] = new JsonObject { ["model"] = "Qwen3-4B-Q4_K_M.gguf", ["phase"] = "ready" } });
        if (a.Count >= 2 && a[0] == "turtle" && a[1] == "app-state") return new CommandResult(0, setupSampleState ?? "", "", false);
        if (a.Count >= 2 && a[0] == "turtle" && a[1] == "ensure") return Ok(null);
        return null;
    }

    async Task<CommandResult> SampleDownload(string[] args, CancellationToken cancel, Action<string> onLine)
    {
        var r = await Toolkit.Run(args);           // recorded, as every sample command
        var rows = setupSample?["finder"]?["rows"] as JsonArray;
        var row = rows?.OfType<JsonObject>().FirstOrDefault(x => args.Length > 2 && (string?)x["id"] == args[2]);
        if (row == null) return new CommandResult(2, "", "[organism] error: no such model", false);
        if ((bool?)row["here"] != true)
        {
            double secs = setupSample?["download_seconds"] is JsonValue v && v.TryGetValue(out double d) ? d : 60;
            long total = (long)(((double?)row["size_gb"] ?? 2.5) * 1_073_741_824);
            int steps = Math.Max(1, (int)(secs * 4));
            for (int i = 1; i <= steps; i++)
            {
                try { await Task.Delay(250, cancel); }
                catch (TaskCanceledException) { return new CommandResult(143, "", "stopped", false); }
                onLine(JsonSerializer.Serialize(new { progress = total * i / steps, total, file = args[2] + ".gguf" }));
            }
        }
        foreach (var x in rows!.OfType<JsonObject>()) x["in_use"] = false;
        row["here"] = true;
        row["in_use"] = true;
        return r;
    }
}
