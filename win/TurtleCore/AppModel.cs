using System.Text.Json;

namespace TurtleCore;

public enum PanelTab { Now, Loops, Artifacts }

/// The Abandon question: which task, its words, the message that asked for it (if typed).
public sealed record AbandonAsk(string Id, string Asked, string? Typed);

/// The Turtle window's state and what its buttons do (AppModel.swift's panel part). No UI types: the window reads it
/// and calls it; `Changed` says when to draw again. Every action is an existing toolkit command.
public sealed class AppModel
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
    public bool SafetyShown { get; private set; }
    public bool SnapshotsShown { get; private set; }
    public AbandonAsk? AbandonAsk { get; private set; }
    /// Sample mode (CI ui-check and previews): a fixed state, commands recorded instead of run.
    public bool Preview => Toolkit.Sample;
    public bool SetUp => Config.FirstRunDone || Preview;
    bool polling;
    int flashGen;

    public event Action? Changed;
    /// Asks the window to show itself (the Abandon question is only asked in the Turtle window).
    public event Action? ShowWindowRequested;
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
        var m = new AppModel(tk, cfg) { State = AppState.Decode(File.ReadAllText(stateFile)) };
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
        }
        return ok;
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
    }

    public void ToggleSafety() { SafetyShown = !SafetyShown; if (SafetyShown) SnapshotsShown = false; Fire(); }
    public void ToggleSnapshots() { SnapshotsShown = !SnapshotsShown; if (SnapshotsShown) SafetyShown = false; Fire(); }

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
            // a time of day is chosen in the Loops tab (its form is the next Windows stage)
            Tab = PanelTab.Loops;
            NotYet?.Invoke("Loops with a time of day are set in the Loops tab, which comes in the next Windows test build. "
                + "Your task stays in the box.");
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

    public void AskAbandon(AppState.Request r)
    {
        AbandonAsk = new AbandonAsk(r.Id, r.Asked ?? "", null);
        ShowWindowRequested?.Invoke();
        Fire();
    }

    public void CancelAbandon() { AbandonAsk = null; Fire(); }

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

    public void Quit() => QuitRequested?.Invoke();

    public void Say(string notYet) => NotYet?.Invoke(notYet);
}
