using System.Text.Json.Nodes;
using TurtleCore;

/// W6b-2b unit tests: first-run setup (verdict gate, places, words, the flow on the sample, keeping the loop alive).
static class SetupTests
{
    static MachineCheck Mc(string verdict, string arch = "amd64", int build = 26100) =>
        MachineCheck.Parse($"{{\"os\": {{\"system\": \"windows\", \"build\": {build}}}, \"cpu\": {{\"arch\": \"{arch}\"}}, "
                           + $"\"result\": {{\"verdict\": \"{verdict}\", \"say\": \"why\"}}}}")!;

    public static void Run(Action<bool, string> check, string root)
    {
        // ---- what the verdict allows (owner: verdict before any download; adults decide; D8 older Windows refused)
        var checking = SetupGate.Of(null, null, checking: false);
        check(checking.Checking && !checking.CanContinue, "gate: no verdict yet = nothing may continue");
        check(!SetupGate.Of(Mc("works_well"), null, checking: true).CanContinue, "gate: a check running again = wait");
        foreach (var v in new[] { "works_well", "works_slowly", "not_yet_tested" })
        {
            var g = SetupGate.Of(Mc(v), null, false);
            check(g.CanContinue && g.ContinueLabel == "Continue" && !g.Refused && SetupText.GateNote(g) == null, "gate: " + v + " continues");
        }
        var poor = SetupGate.Of(Mc("poor"), null, false);
        check(poor.CanContinue && poor.ContinueLabel == "Continue Anyway" && SetupText.GateNote(poor)!.Contains("Nothing has been downloaded"),
              "gate: poor continues only as Continue Anyway, saying nothing was downloaded");
        var fix = SetupGate.Of(Mc("fix_first"), null, false);
        check(!fix.CanContinue && fix.CheckAgain && SetupText.GateNote(fix)!.Contains("Check Again"), "gate: fix_first = install, then Check Again");
        var arm = SetupGate.Of(Mc("not_supported", "arm64"), null, false);
        check(arm.CanContinue && arm.ContinueLabel == "Continue Anyway" && !arm.Refused, "gate: Windows on ARM may continue (owner D4)");
        var armOld = SetupGate.Of(Mc("not_supported", "arm64", 22631), null, false);
        check(!armOld.CanContinue && armOld.Refused, "gate: an ARM PC on Windows 11 23H2 is refused like any older Windows (D8)");
        var old = SetupGate.Of(Mc("not_supported", build: 22631), null, false);
        check(!old.CanContinue && old.Refused && SetupText.GateNote(old) == "Turtle can't be set up on this PC.", "gate: older Windows refused (owner D8)");
        var failed = SetupGate.Of(null, "Turtle didn't respond.", false);
        check(failed.CanContinue && failed.CheckAgain && failed.ContinueLabel == "Continue Anyway", "gate: a failed check is said, then Continue Anyway");
        check(SetupText.Verdict(null, "Turtle didn't respond.").Head == "This PC could not be checked"
              && SetupText.Verdict(null, null).Say == SetupText.Checking, "verdict words: failed / checking");
        check(SetupText.Verdict(Mc("poor"), null) == ("This PC: Will not give good results", "why"), "verdict words: heading + what hwcheck says");
        check(MachineCheck.Head("not_supported") == "Not supported", "Head knows not_supported (hwcheck HEADS)");

        // ---- the sample's machine check (the UI check reads the same)
        var samplePath = Path.Combine(root, "win", "UiCheck", "sample_state.json");
        var sampleText = File.ReadAllText(samplePath);
        var ss = JsonNode.Parse(sampleText)!["sample_setup"]!;
        var smc = MachineCheck.Parse(ss["machine"]!.ToJsonString());
        check(smc?.Verdict?.Verdict == "poor" && !smc.IsArm && SetupGate.Of(smc, null, false).ContinueLabel == "Continue Anyway",
              "sample: a poor verdict (8 GB, no graphics card)");

        // ---- words
        var rec = new Recommendation { Model = new() { Id = "x", Name = "X 4B", Size = 2_684_354_560, ForWhat = "coding" }, Why = "this machine has 8 GB of memory", Fits = true };
        check(SetupText.RecommendationLine(rec) == "Good for coding · 2.5 GB download · this machine has 8 GB of memory", "recommendation line: " + SetupText.RecommendationLine(rec));
        check(SetupText.RecommendationTitle(rec) == "Recommended for this PC"
              && SetupText.RecommendationTitle(new Recommendation { Fits = false }).StartsWith("Smallest model", StringComparison.Ordinal),
              "recommendation title (this PC; smallest when nothing fits)");
        check(SetupText.LoadLine(new LoadingState.LoadInfo { Model = "Qwen3-4B-Q4_K_M.gguf", Phase = "loading", Pct = 40 }, 75)
              == ("Loading Qwen3 4B into memory · 40% · 1:15", 0.4), "load line: loading with a percentage");
        check(SetupText.LoadLine(new LoadingState.LoadInfo { Phase = "ready" }, 5).Text == "The Model loaded · 0:05", "load line: ready (Mac friendlyName quirk kept)");
        check(SetupText.LoadLine(new LoadingState.LoadInfo { Model = "m", Phase = "stopped" }, 3).Text.StartsWith("Starting M", StringComparison.Ordinal), "load line: starting");
        check(LoadingState.Parse("noise\n{\"load\": {\"phase\": \"loading\", \"pct\": 12}}")?.Load?.Pct == 12, "loading state parses after other output");
        check(SetupText.Problem("[Errno 13] Access is denied").StartsWith("Windows didn't let Turtle write", StringComparison.Ordinal)
              && SetupText.Problem("No space left on device").StartsWith("Your disk is full", StringComparison.Ordinal)
              && SetupText.Problem("weird").StartsWith("Something unexpected", StringComparison.Ordinal), "setup problem words");
        check(!SetupText.Welcome.Contains("Mac", StringComparison.Ordinal) && SetupText.Welcome.Contains("this PC", StringComparison.Ordinal), "welcome says this PC");

        // ---- places: a new folder in the user folder, never inside a private place; earlier turtle folders
        var home = @"C:\Users\you";
        string H(string n) => Path.Combine(home, n);          // backslash on Windows (CI), slash on the box
        check(SetupPlaces.FreshOrganism(home, _ => false) == H("Turtle"), "fresh folder: ~\\Turtle");
        check(SetupPlaces.FreshOrganism(home, p => p == H("Turtle") || p == H("Turtle-2")) == H("Turtle-3"),
              "fresh folder: Turtle-3 when Turtle and Turtle-2 are taken");
        check(SetupPlaces.InsidePrivate(@"C:\Users\you\Turtle", new[] { @"C:\Users\you\Documents", @"C:\Users\you\OneDrive" }) == null,
              "~\\Turtle is not in a private place");
        check(SetupPlaces.InsidePrivate(@"C:\Users\you\OneDrive\Turtle", new[] { @"C:\Users\you\OneDrive\" }) == @"C:\Users\you\OneDrive\"
              && SetupPlaces.InsidePrivate(@"c:/users/YOU/documents", new[] { @"C:\Users\you\Documents" }) != null
              && SetupPlaces.InsidePrivate(@"C:\Users\you\DocumentsOld\Turtle", new[] { @"C:\Users\you\Documents" }) == null,
              "private place check: inside, same (any case, any slash), a sibling with the same start is not inside");
        var orgs = new HashSet<string>(StringComparer.OrdinalIgnoreCase) { H("Turtle"), H("Turtle-2"), @"D:\Mine" };
        var ex = SetupPlaces.Existing(home, @"D:\Mine", null, orgs.Contains);
        check(ex.SequenceEqual(new[] { @"D:\Mine", H("Turtle"), H("Turtle-2") }), "existing: the app's folder first, then ~\\Turtle, Turtle-2");
        check(SetupPlaces.Existing(home, H("Turtle"), H("turtle").ToUpperInvariant(), orgs.Contains).SequenceEqual(new[] { H("Turtle-2") }),
              "existing: the half-made folder setup carries on with is not offered, no repeats");
        check(SetupPlaces.Existing(home, null, null, _ => false).Count == 0, "existing: none on a new PC");

        // ---- review m7: the same private list as the toolkit, compared by real paths (a junction cannot hide one)
        var wt = File.ReadAllText(Path.Combine(root, "core", "turtle", "winturn.py"));
        static List<string> PyList(string src, string name)
        {
            var m = System.Text.RegularExpressions.Regex.Match(src, "^" + name + @" = \[(.*?)\]", System.Text.RegularExpressions.RegexOptions.Multiline | System.Text.RegularExpressions.RegexOptions.Singleline);
            return m.Success ? System.Text.RegularExpressions.Regex.Matches(m.Groups[1].Value, "\"([^\"]*)\"").Select(x => x.Groups[1].Value).ToList() : new();
        }
        var pyPrivate = PyList(wt, "PRIVATE");
        check(pyPrivate.Count > 30 && pyPrivate.SequenceEqual(SetupPlaces.PrivateNames),
              $"private list = winturn.PRIVATE ({pyPrivate.Count} there, {SetupPlaces.PrivateNames.Length} here)");
        check(PyList(wt, "PRIVATE_GLOBS").SequenceEqual(SetupPlaces.PrivateGlobs), "private globs = winturn.PRIVATE_GLOBS");
        check(SetupText.Welcome == "Turtle works for you in the background, one task at a time, with an AI model that runs on this PC. "
              + "What you write goes to that model, not to an online AI, unless you connect one yourself; tasks can still use the internet.",
              "welcome: the review's words (m16: tasks can use the internet)");
        var th = Path.Combine(Path.GetTempPath(), "ct-m7-" + Guid.NewGuid().ToString("N")[..8]);
        try
        {
            Directory.CreateDirectory(Path.Combine(th, "Documents", "inner"));
            Directory.CreateDirectory(Path.Combine(th, ".ssh"));
            Directory.CreateDirectory(Path.Combine(th, "OneDrive - Example Org"));
            Directory.CreateDirectory(Path.Combine(th, "Plain"));
            var link = Path.Combine(th, "Turtle");
            if (OperatingSystem.IsWindows())
            {
                var mk = System.Diagnostics.Process.Start(new System.Diagnostics.ProcessStartInfo("cmd.exe",
                    $"/c mklink /J \"{link}\" \"{Path.Combine(th, "Documents", "inner")}\"") { UseShellExecute = false, CreateNoWindow = true })!;
                mk.WaitForExit();
            }
            else Directory.CreateSymbolicLink(link, Path.Combine(th, "Documents", "inner"));
            var places = SetupPlaces.PrivatePlaces(th, knownFolders: false);
            check(Directory.Exists(link) && new DirectoryInfo(link).LinkTarget != null, "m7: the test junction exists");
            check(SetupPlaces.InsidePrivate(SetupPlaces.RealPath(link), places) is string inDocs
                  && inDocs.EndsWith("Documents", StringComparison.OrdinalIgnoreCase),
                  "m7: a folder that is a junction into Documents is inside Documents");
            check(SetupPlaces.InsidePrivate(SetupPlaces.RealPath(Path.Combine(link, "not-yet")), places) != null,
                  "m7: a new folder below that junction is inside Documents too");
            check(SetupPlaces.InsidePrivate(SetupPlaces.RealPath(Path.Combine(th, "Plain", "Turtle")), places) == null,
                  "m7: a plain folder in the user folder is not inside a private place");
            check(SetupPlaces.InsidePrivate(SetupPlaces.RealPath(Path.Combine(th, ".ssh", "Turtle")), places) != null
                  && SetupPlaces.InsidePrivate(SetupPlaces.RealPath(Path.Combine(th, "OneDrive - Example Org", "T")), places) != null
                  && SetupPlaces.InsidePrivate(SetupPlaces.RealPath(Path.Combine(th, "Saved Games", "T")), places) != null
                  && SetupPlaces.InsidePrivate(SetupPlaces.RealPath(Path.Combine(th, "AppData", "Local", "T")), places) != null,
                  "m7: .ssh, a work OneDrive, Saved Games and AppData are private places (the toolkit's list)");
        }
        finally
        {
            try
            {
                var link = new DirectoryInfo(Path.Combine(th, "Turtle"));
                if (link.LinkTarget != null) link.Delete();            // the link only, never what it points to
                Directory.Delete(th, true);
            }
            catch (IOException) { }
        }

        // ---- keeping the loop alive (no Windows service: the app runs `turtle ensure`)
        var t0 = new DateTime(2026, 12, 27, 10, 0, 0, DateTimeKind.Utc);
        var running = new AppState { Mode = "turtle", LoopRunning = true };
        var stopped = new AppState { Mode = "turtle", LoopRunning = false };
        check(LoopKeeper.Due(null, t0, null), "keeper: due at app start");
        check(!LoopKeeper.Due(t0, t0.AddMinutes(4), running) && LoopKeeper.Due(t0, t0.AddMinutes(5), running), "keeper: every 5 minutes");
        check(!LoopKeeper.Due(t0, t0.AddSeconds(30), stopped) && LoopKeeper.Due(t0, t0.AddSeconds(61), stopped), "keeper: a stopped loop after a minute");
        check(!LoopKeeper.Due(t0, t0.AddSeconds(90), new AppState { Mode = "parallel", LoopRunning = false }), "keeper: parallel mode waits the 5 minutes");
        check(LoopKeeper.Ensure.SequenceEqual(new[] { "turtle", "ensure" }), "keeper: the toolkit's own `turtle ensure`");

        Flow(check, samplePath, sampleText).GetAwaiter().GetResult();
    }

    /// The whole setup on the sample (commands recorded, not run): verdict first, folder, model with Cancel, finish.
    static async Task Flow(Action<bool, string> check, string samplePath, string sampleText)
    {
        var doc = JsonNode.Parse(sampleText)!;
        doc["sample_setup"]!["check_delay_s"] = 0.3;
        doc["sample_setup"]!["download_seconds"] = 20;
        var m = AppModel.Sample(samplePath, null);
        check(!m.NeedsSetup, "sample without --setup: no setup (the other UI-check steps)");
        m.UseSetupSample(doc.ToJsonString());
        check(m.NeedsSetup && m.Step.Kind == SetupKind.Welcome, "sample setup: setup shows");
        int Index(params string[] a) => m.Toolkit.Ran.ToList().FindIndex(c => c.Args.Take(a.Length).SequenceEqual(a));

        var begin = m.BeginSetup();
        check(m.MachineChecking && !m.Gate.CanContinue, "while the check runs, Continue is off");
        await m.SetupContinue();
        check(m.Step.Kind == SetupKind.Welcome && Index("init") < 0, "Continue before the verdict does nothing");
        await begin;
        check(m.Gate.CanContinue && m.Gate.ContinueLabel == "Continue Anyway" && Index("model", "use") < 0 && Index("machine", "check", "--json") >= 0,
              "the verdict (poor) is read before any download; Continue Anyway");
        await m.SetupContinue();
        check(m.Step.Kind == SetupKind.Model, "Continue: the folder is made, then the model step (" + m.Step + ")");
        int init = Index("init", @"C:\Users\you\Turtle"), on = Index("turtle", "on", "--local");
        check(init > Index("machine", "check", "--json") && on > init && m.Toolkit.Organism == @"C:\Users\you\Turtle",
              "init then `turtle on --local`, after the machine check");
        check(m.Models.Recommendation?.Model.Id == "qwen3.5-4b" && m.Models.Finder?.Downloaded.Select(r => r.Id).SequenceEqual(new[] { "gemma3-1b-q4" }) == true,
              "model step: the recommended model and the one already on this PC");

        var dl = m.SetupModel("qwen3.5-4b");
        for (int i = 0; i < 100 && m.Models.Download == null; i++) await Task.Delay(50);
        check(m.Step.Kind == SetupKind.Working && m.Models.Downloading && m.Models.Download?.Fraction is > 0 and < 1 && Index("model", "use", "qwen3.5-4b") >= 0,
              "Download and Use records `model use <id>` and shows progress");
        m.Models.CancelDownload();
        await dl;
        check(m.Step.Kind == SetupKind.Model && m.Models.Note == ModelChoice.StoppedWords && !m.Models.Downloading,
              "Cancel stops it: back on the model step, the download kept for next time");

        await m.SetupModel("gemma3-1b-q4");
        check(m.Step.Kind == SetupKind.Background && m.NameDraft == "Shelly", "a model on this PC: on to name and sign-in (the name already set)");
        await m.FinishSetup();
        int start = Index("model", "start"), ens = Index("turtle", "ensure");
        check(m.Step.Kind == SetupKind.Done && m.Config.FirstRunDone && start >= 0 && ens > start && Index("(app)", "start-at-sign-in", "on") >= 0,
              "Finish: model start, sign-in start, `turtle ensure`, then ready");
        check(m.SetupItems.Count == 0 && m.NeedsSetup, "the ready step stays until Open");
        m.CloseSetup();
        check(!m.NeedsSetup && m.Tab == PanelTab.Now, "Open: the turtle's window, Now");
        check(m.Toolkit.Ran.All(c => !c.Args.Any(a => a.Contains("uninstall", StringComparison.Ordinal))), "setup never runs `turtle uninstall` (Windows: removes every organism's access entries)");
    }
}
