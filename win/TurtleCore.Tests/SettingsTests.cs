using System.Text.Json.Nodes;
using TurtleCore;

/// W6b-2b unit tests: Settings + model choice + Advanced. `check(ok, what)` records a pass or a failure; `root` is the repository root.
static class SettingsTests
{
    public static void Run(Action<bool, string> check, string root)
    {
        var samplePath = Path.Combine(root, "win", "UiCheck", "sample_state.json");
        var sampleText = File.ReadAllText(samplePath);
        var ss = JsonNode.Parse(sampleText)!["sample_settings"]!;

        // ---- the model list (ModelFinder.swift)
        var f = ModelFinder.Parse(ss["finder"]!.ToJsonString());
        check(f != null && f.Rows.Count == 4 && f.Current?.Id == "qwen3-4b-q4", "finder: sample decodes (4 rows, the model in use)");
        if (f != null)
        {
            var cur = f.Current!;
            check(cur.Detail == "2.5 GB · Q4_K_M · 32K", $"finder: detail line ({cur.Detail})");
            check(cur.Fit.Label == "Fits this PC" && cur.Fit.Runs, "finder: fit label says this PC");
            check(cur.Facts == "Qwen · 2.5 GB · Q4_K_M · 32K", $"finder: facts ({cur.Facts})");
            check(cur.ActionLabel == null && !cur.Deletable, "finder: the model in use has no Use and cannot be deleted");
            var (runs, wont) = ModelFinder.ToGet(f.Rows);
            check(runs.Select(r => r.Id).SequenceEqual(new[] { "qwen3-8b-q4" }) && wont.Select(r => r.Id).SequenceEqual(new[] { "llama3-70b-q4" }),
                  "finder: Recommended = models to download that run here; those that don't fit apart");
            check(f.Downloaded.Select(r => r.Id).SequenceEqual(new[] { "qwen3-4b-q4", "gemma3-4b-q4" }), "finder: On this PC");
            check(ModelFinder.Filter(f.Rows, " GEMMA ").Count == 1 && ModelFinder.Filter(f.Rows, "q4_k_m").Count == 4
                  && ModelFinder.Filter(f.Rows, "", fitsOnly: true).Count == 3, "finder: search and fits-only filter");
            var dl = f.Rows.First(r => r.Id == "qwen3-8b-q4");
            check(dl.ActionLabel == "Download and Use" && dl.SourceLine == "5.0 GB download", $"finder: a model to get ({dl.SourceLine})");
            check(ModelFinder.ContextLine(dl.Fit) == "Runs at 16K context", "finder: context line before loading");
            check(ModelFinder.ContextLine(new ModelFinder.Fit { State = "wont_fit", Context = 4096 }) == "Would run at only 4K context",
                  "finder: context line for a model that won't run");
            check(ModelFinder.ContextLine(cur.Fit, 65536) == "Runs at 64K context", "finder: context line of the model in use");
            check(f.Rows.Last().Fit.Label == "Won't fit" && !f.Rows.Last().Fit.Runs, "finder: won't fit");
        }
        var sug = new ModelFinder.Suggestion { Why = "advisor", Id = "x", Command = "organism model use x --context 16384" };
        check(sug.StartContext == 16384 && sug.ButtonLabel == "Download and Use" && sug.Title == "A better setup for this PC",
              "suggestion: context from its command, label, title");
        check(new ModelFinder.Suggestion { Why = "no_model", Here = true, Context = 8192 }.StartContext == 8192
              && new ModelFinder.Suggestion { Here = true }.ButtonLabel == "Use It", "suggestion: own context; Use It when here");
        var os = new ModelFinder.OtherSize { Id = "a", Quant = "UD-Q8_K_XL", SizeGb = 21.25, Fit = new ModelFinder.Fit { State = "fits", Context = 131072 } };
        check(os.Label == "UD-Q8_K_XL · 21.2 GB · 128K", $"other size label, half to even as Swift ({os.Label})");
        var os2 = new ModelFinder.OtherSize { Id = "b", SizeGb = 50, Fit = new ModelFinder.Fit { State = "wont_fit", Why = "too big" } };
        check(os2.Label == "b · 50.0 GB: too big" && !os2.Runs, "other size that can't run says why");
        check(ModelFinder.Parse("{\"rows\": [{\"id\": \"a\", \"name\": \"\\ud800x\", \"badge\": {\"key\":\"k\",\"label\":\"L\",\"initial\":\"L\",\"tone\":1}, \"fit\": {\"state\":\"fits\"}, \"here\": false, \"in_use\": false}]}")
              is { Rows.Count: 1 }, "finder: a lone UTF-16 half does not break the list (Json.Clean)");
        check(ModelFinder.Parse("not json") == null, "finder: junk is null, not a crash");

        var plan = new DeletePlan { Ok = true, Action = "delete", Id = "m", Name = "Gemma", Bytes = 2_684_354_560 };
        check(plan.Sentence == "Delete Gemma from this PC? This frees 2.5 GB. You can download it again later." && plan.ConfirmLabel == "Delete",
              $"delete question ({plan.Sentence})");
        check(new DeletePlan { Ok = true, Action = "forget", Id = "m" }.Sentence == "Turtle forgets m. Your file stays where it is.",
              "forget question");
        check(new DeletePlan { Ok = false, Id = "m", Why = "it is in use" }.Sentence == "m can't be deleted: it is in use.", "refused delete");
        check(new UnloadReply { Ok = true, Stopped = new() { 4 }, FreedMb = 3100 }.Sentence.StartsWith("Unloaded. 3100 MB", StringComparison.Ordinal)
              && new UnloadReply { Ok = true }.Sentence == "No model is loaded right now."
              && new UnloadReply { Ok = false }.Sentence == "Not unloaded: the model did not stop.", "unload sentences");

        // ---- download progress (SEEDLING_PROGRESS=json lines)
        var p = DownloadProgress.Parse("{\"progress\": 1288490188, \"total\": 5690831667, \"file\": \"m.gguf\"}");
        check(p != null && p.Total == 5690831667 && p.File == "m.gguf" && p.Text == "1.2 of 5.3 GB", $"progress line ({p?.Text})");
        check(DownloadProgress.Parse("Downloading...") == null && DownloadProgress.Parse("{\"progress\": \"x\"}") == null
              && DownloadProgress.Parse("{\"progress\": 1") == null, "progress: other lines are not progress");
        check((p! with { SecondsLeft = 250 }).Text == "1.2 of 5.3 GB · About 5 minutes left", "progress with time left");
        check(new DownloadProgress(5, null).Fraction == null && Math.Abs(new DownloadProgress(1, 4).Fraction!.Value - 0.25) < 1e-9, "progress fraction");
        var clock = new DownloadClock();
        var t0 = new DateTime(2026, 1, 1, 0, 0, 0, DateTimeKind.Utc);
        check(clock.SecondsLeft(new DownloadProgress(0, 1000, "a"), t0) == null, "clock: no guess at start");
        check(clock.SecondsLeft(new DownloadProgress(100, 1000, "a"), t0.AddSeconds(2)) == null, "clock: no guess in the first 3 s");
        var left = clock.SecondsLeft(new DownloadProgress(400, 1000, "a"), t0.AddSeconds(4));
        check(left is double l && Math.Abs(l - 6) < 1e-9, $"clock: 100 bytes/s, 600 left = 6 s ({left})");
        check(clock.SecondsLeft(new DownloadProgress(10, 2000, "b"), t0.AddSeconds(5)) == null, "clock: a new file starts its own clock");

        // ---- the machine check
        var mc = MachineCheck.Parse("warning first\n" + ss["machine"]!.ToJsonString());
        check(mc?.Verdict?.Verdict == "not_yet_tested" && mc.Line.StartsWith("Not yet tested: Turtle has not yet been measured", StringComparison.Ordinal)
              && !mc.Good, "machine check: verdict and line");
        check(MachineCheck.Head("works_well") == "Works well" && MachineCheck.Head("poor") == "Will not give good results"
              && MachineCheck.Head("fix_first") == "Fix this first", "machine check: heads as hwcheck.words");
        check(MachineCheck.Parse("{}") == null, "machine check: no result is null");

        // ---- commands (one control, one verb)
        check(ModelCommands.Use("x", 16384).SequenceEqual(new[] { "model", "use", "x", "--context", "16384" })
              && ModelCommands.Use("x").SequenceEqual(new[] { "model", "use", "x" }), "model use arguments");
        check(ModelCommands.Delete("x").SequenceEqual(new[] { "model", "delete", "x", "--yes", "--json" }), "model delete arguments");
        check(Toolkit.FoldersArguments().SequenceEqual(new[] { "turtle", "folders", "--json" })
              && Toolkit.FoldersArguments("add", @"C:\a b").SequenceEqual(new[] { "turtle", "folders", "add", @"C:\a b" })
              && Toolkit.FoldersArguments("check").SequenceEqual(new[] { "turtle", "folders", "check", "--json" }), "folders arguments");
        check(Toolkit.NameArguments(null).SequenceEqual(new[] { "turtle", "set", "name", "none" }), "an empty name = none");
        check(Toolkit.SpendCapArguments("  ").SequenceEqual(new[] { "turtle", "set", "spend_cap_usd", "none" })
              && Toolkit.SpendCapArguments(" 20 ").Last() == "20", "spend cap arguments");
        check(Toolkit.ConsoleCreate.SequenceEqual(new[] { "serve", "token", "create", "--name", "win-app", "--scope", "owner" })
              && Toolkit.ConsoleServe().SequenceEqual(new[] { "serve", "--port", "7420" }), "console arguments");

        // ---- folders
        var fl = FolderList.Parse(ss["folders"]!.ToJsonString());
        check(fl != null && fl.Folders.Count == 1 && fl.Folders[0].Name == "Notes" && fl.Own == @"C:\Users\sample\Turtle", "folders: sample decodes");
        check(fl?.Find(@"c:/users/SAMPLE/Documents/Notes/") != null && fl.Find(@"C:\Users\sample\Documents") == null, "folders: same folder any case/slash");
        check(FolderList.Parse("{\"own\": \"x\"}") is { Folders.Count: 0 }, "folders: missing list = empty");
        check(FolderText.Name(@"C:\Users\a\Taxes\") == "Taxes" && FolderText.Name(@"D:\") == @"D:" , "folder name");
        check(FolderText.Tilde(@"C:\Users\a\Docs\x", @"C:\Users\a") == @"~\Docs\x" && FolderText.Tilde(@"C:\Users\ab", @"C:\Users\a") == @"C:\Users\ab"
              && FolderText.Tilde(@"C:\Users\a", @"C:\Users\a") == "~", "tilde for the home folder");
        var fd = new FolderList.Folder { Path = "x", Access = "denied", CheckedBy = "turtle" };
        check(FolderText.Access(fd, "Shelly") is { Warn: true } d1 && d1.Text!.Contains("Windows doesn't let Shelly open this folder", StringComparison.Ordinal),
              "folder access: refused, worded for Windows");
        check(FolderText.Access(new FolderList.Folder { Path = "x", Access = "ok", CheckedBy = "turtle" }).Text == null
              && FolderText.Access(new FolderList.Folder { Path = "x", CheckingNow = true }, "S").Text == "Checking whether S can open it..."
              && FolderText.Access(new FolderList.Folder { Path = "x", Access = "missing" }).Warn, "folder access: ok / checking / missing");

        // ---- start when I sign in (HKCU Run)
        var key = new MemoryRunKey();
        var exe = OperatingSystem.IsWindows() ? @"C:\Apps\Coherent Turtle\CoherentTurtle.exe" : "/apps/Coherent Turtle/CoherentTurtle";
        check(SignIn.Read(key, exe).Start == SignInStart.Off, "sign-in: off with no Run value");
        key.Set(SignIn.ValueName, SignIn.Command(exe));
        check(key.Values[SignIn.ValueName] == "\"" + exe + "\"" && SignIn.Read(key, exe) is { On: true, OffInWindowsSettings: false },
              "sign-in: on = the app's program, quoted");
        key.Disabled.Add(SignIn.ValueName);
        check(SignIn.Read(key, exe).Note()?.Contains("Settings > Apps > Startup", StringComparison.Ordinal) == true, "sign-in: switched off in Windows Settings is said");
        key.Values[SignIn.ValueName] = "\"D:\\old\\CoherentTurtle.exe\" --x";
        var other = SignIn.Read(key, exe);
        check(other.Start == SignInStart.OtherCopy && other.OtherPath == @"D:\old\CoherentTurtle.exe" && !other.On, "sign-in: another copy is said, not taken for this one");
        check(SignIn.ProgramOf("C:\\a\\b.exe --flag") == @"C:\a\b.exe" && SignIn.ProgramOf("\"x") == null && SignIn.ProgramOf("  ") == null, "sign-in: program of a Run value");

        // ---- the app model in sample mode (what the UI check sees; commands recorded)
        var m = AppModel.Sample(samplePath, null);
        m.UseSettingsSample(sampleText);
        m.RunKey = new MemoryRunKey();
        m.AppExe = exe;
        m.LoadSettings().Wait();
        check(m.Folders?.Folders.Count == 1 && m.Models.Finder?.Current?.Id == "qwen3-4b-q4" && m.Models.Machine?.Verdict?.Verdict == "not_yet_tested",
              "sample: Settings reads folders, models and the machine check");
        check(Ran(m, "turtle", "folders", "--json") && Ran(m, "model", "finder", "--json") && Ran(m, "machine", "check", "--json"), "sample: the reads are recorded");
        check(!m.SetTurtleName("bad\nname").Result && m.NameError == Presenter.NameRule && !m.Toolkit.Ran.Any(r => r.Args.Count > 2 && r.Args[1] == "set" && r.Args[3].Contains('\n')),
              "name: a bad name is refused before any command");
        check(m.SetTurtleName("  Shelly Two ").Result && Ran(m, "turtle", "set", "name", "Shelly Two") && m.TurtleName == "Shelly Two" && m.NameError == null,
              "name: Save runs `turtle set name <name>` and the name shows now");
        check(!m.NameSavable("Shelly Two") && m.NameSavable("") && m.NameSavable("Other"), "name: Save only for a change");
        check(m.SetTurtleName("").Result && Ran(m, "turtle", "set", "name", "none") && m.TurtleName == Presenter.DefaultName, "name: empty = back to Turtle");
        m.SetSpendCap("").Wait();
        check(Ran(m, "turtle", "set", "spend_cap_usd", "none"), "spending: empty limit = none");
        m.AddFolder(@"C:\Users\sample\Pictures").Wait();
        check(Ran(m, "turtle", "folders", "add", @"C:\Users\sample\Pictures") && m.Folders?.Folders.Count == 2 && m.FoldersNote == null, "folders: add");
        m.RemoveFolder(@"C:\Users\sample\Pictures").Wait();
        check(Ran(m, "turtle", "folders", "remove", @"C:\Users\sample\Pictures") && m.Folders?.Folders.Count == 1, "folders: remove");
        check(m.UseModel("gemma3-4b-q4").Result && Ran(m, "model", "use", "gemma3-4b-q4") && m.Models.Finder?.Current?.Id == "gemma3-4b-q4"
              && !m.Models.Downloading && m.Models.Error == null, "model: Use runs `model use <id>`; the list reads it as in use");
        check(!m.UseModel("nope").Result && m.Models.Error?.StartsWith("The model could not be set up: No such model", StringComparison.Ordinal) == true,
              $"model: a refusal is said ({m.Models.Error})");
        var dp = m.Models.PlanDelete("qwen3-4b-q4").Result;
        check(dp?.Ok == true && dp.Sentence.StartsWith("Delete Qwen3-4B", StringComparison.Ordinal), "model: delete asks first (nothing changes)");
        m.Models.Delete("qwen3-4b-q4").Wait();
        check(m.Models.Note == "Deleted. 2.0 GB freed." && Ran(m, "model", "delete", "qwen3-4b-q4", "--yes", "--json"), $"model: delete ({m.Models.Note})");
        m.Models.Unload().Wait();
        check(m.Models.Note?.StartsWith("Unloaded. 3100 MB", StringComparison.Ordinal) == true, "model: unload says what it freed");
        m.SetStartAtSignIn(true).Wait();
        check(m.StartAtSignIn.On && Ran(m, "(app)", "start-at-sign-in", "on"), "sign-in: on (sample: recorded, a store in memory)");
        m.SetStartAtSignIn(false).Wait();
        check(!m.StartAtSignIn.On && m.SignInNote == "Turtle no longer starts when you sign in. It starts when you open the app.", "sign-in: off says so");
        m.OpenAdvanced().Wait();
        var ran = m.Toolkit.Ran.Select(r => string.Join(" ", r.Args)).ToList();
        int rv = ran.IndexOf("serve token revoke --name win-app"), cr = ran.IndexOf("serve token create --name win-app --scope owner");
        check(rv >= 0 && cr > rv && ran.Contains("serve --port 7420") && ran.Contains("(app) open-browser http://127.0.0.1:7420/")
              && m.Flash == "Advanced opened in your browser." && m.SettingsError == null,
              "advanced (sample): revoke, then create, then the console and the browser are recorded (nothing starts)");

        // ---- Cancel stops the command and what it started (killTree), and only then (a loop it resumed keeps running)
        KillTree(check);

        // ---- real runs on this box (a stand-in toolkit; Windows runs the pinned Python, so POSIX only)
        if (!OperatingSystem.IsWindows()) RealRuns(check);
    }

    static bool Ran(AppModel m, params string[] a) => m.Toolkit.Ran.Any(r => r.Args.SequenceEqual(a));

    /// A stand-in `bin/organism` (a shell script): download progress read live with SEEDLING_PROGRESS=json, Cancel
    /// stopping the download and what it started, and the Advanced console started, answering, and stopped.
    [System.Runtime.Versioning.UnsupportedOSPlatform("windows")]
    static void RealRuns(Action<bool, string> check)
    {
        var kit = Directory.CreateTempSubdirectory("turtle-kit-");
        try
        {
            Directory.CreateDirectory(Path.Combine(kit.FullName, "bin"));
            var script = Path.Combine(kit.FullName, "bin", "organism");
            var pidFile = Path.Combine(kit.FullName, "child.pid");
            var spawns = Path.Combine(kit.FullName, "spawns.txt");
            File.WriteAllText(script, "#!/bin/sh\n"
                + "case \"$1 $2\" in\n"
                + "  'model use')\n"
                + "    [ \"$SEEDLING_PROGRESS\" = json ] || { echo 'no progress asked' >&2; exit 3; }\n"
                + "    echo '{\"progress\": 1073741824, \"total\": 4294967296, \"file\": \"m.gguf\"}'\n"
                + "    if [ \"$3\" = slow ]; then sleep 300 & echo $! > " + pidFile + "; wait; fi\n"
                + "    exit 0 ;;\n"
                + "  'serve token') [ \"$3\" = create ] && echo 'code-123/x'; exit 0 ;;\n"
                + "  'serve --port') echo x >> " + spawns + "; sleep 300 & echo $! > " + pidFile + "; wait ;;\n"
                + "  'model finder') echo '{\"rows\": []}' ;;\n"
                + "  *) exit 0 ;;\n"
                + "esac\n");
            File.SetUnixFileMode(script, UnixFileMode.UserRead | UnixFileMode.UserWrite | UnixFileMode.UserExecute);
            var tk = new Toolkit(kit.FullName);
            var mc = new ModelChoice(tk);
            var seen = new List<string>();
            mc.Changed += () => { if (mc.Download is { } d) lock (seen) seen.Add(d.Text); };
            check(mc.Use("fast").Result && mc.Error == null && mc.Note == null, $"real: model use with SEEDLING_PROGRESS=json succeeds ({mc.Error})");
            lock (seen) check(seen.Contains("1.0 of 4.0 GB"), $"real: the progress line was read live ({string.Join("|", seen)})");

            File.Delete(pidFile);
            var use = mc.Use("slow");
            bool started = SpinWait.SpinUntil(() => File.Exists(pidFile) && mc.Downloading, 10_000);
            mc.CancelDownload();
            bool done = use.Wait(15_000);
            check(started && done && !use.Result && mc.Note == ModelChoice.StoppedWords && !mc.Downloading,
                  $"real: Cancel stops the download and says what was kept ({mc.Note})");
            check(started && Gone(File.ReadAllText(pidFile).Trim()), "real: Cancel also stops what the download started (the whole tree)");

            // Advanced, for real: the console starts, is waited for, the browser gets the code in the fragment, Quit stops it
            File.Delete(pidFile);
            var m = new AppModel(tk, new AppConfig()) { ConsoleLog = Path.Combine(kit.FullName, "logs", "console.log"), ConsoleSettle = TimeSpan.FromMilliseconds(100) };
            string? opened = null;
            int asked = 0;
            m.ConsoleAnswers = _ => Task.FromResult(++asked >= 2);
            m.OpenBrowser = u => { opened = u; return true; };
            m.OpenAdvanced().Wait();
            check(opened == "http://127.0.0.1:7420/#key=code-123%2Fx" && asked == 2 && m.Flash == "Advanced opened in your browser.",
                  $"real: Advanced waits for the console, then opens it signed in ({opened}, asked {asked}, {m.SettingsError})");
            bool child = SpinWait.SpinUntil(() => File.Exists(pidFile) && File.ReadAllText(pidFile).Trim().Length > 0, 5000);
            var pid = child ? File.ReadAllText(pidFile).Trim() : "";
            opened = null;
            m.OpenAdvanced().Wait();
            Thread.Sleep(500);
            check(child && !Gone(pid) && opened != null && m.SettingsError == null && File.ReadAllLines(spawns).Length == 1
                  && File.ReadAllText(pidFile).Trim() == pid,
                  "real: a second Advanced keeps the running console (one console started)");
            m.Quit();
            check(child && SpinWait.SpinUntil(() => Gone(pid), 5000), "real: Quit stops the console and what it started");

            // something else answering on the console's port gets no code, and no console is started
            var m2 = new AppModel(tk, new AppConfig()) { ConsoleLog = Path.Combine(kit.FullName, "logs", "console.log") };
            string? opened2 = null;
            m2.ConsoleAnswers = _ => Task.FromResult(true);
            m2.OpenBrowser = u => { opened2 = u; return true; };
            m2.OpenAdvanced().Wait();
            check(opened2 == null && m2.SettingsError?.Contains("another program on this PC is using port 7420", StringComparison.Ordinal) == true
                  && File.ReadAllLines(spawns).Length == 1, $"real: a foreign server on the port gets no code ({m2.SettingsError})");
        }
        finally
        {
            try { kit.Delete(true); } catch (IOException) { }
        }
    }

    /// Exec with killTree ends the command's children on Cancel; without it they stay (so the check can fail).
    static void KillTree(Action<bool, string> check)
    {
        var env = new Toolkit("unused").Environment();
        foreach (var tree in new[] { true, false })
        {
            string? childPid = null;
            using var cts = new CancellationTokenSource();
            // the child's pid also goes to a file: on the Windows runner no "pid" line arrived through -Command (quotes
            // inside one argument; CI runs 52034841684, 52037396437); -EncodedCommand carries the script unquoted
            var pidFile = Path.Combine(Path.GetTempPath(), $"turtle-killtree-{Guid.NewGuid():N}.txt");
            var ps = $"$p = Start-Process -PassThru -NoNewWindow ping -ArgumentList '-n','300','127.0.0.1'; " +
                     $"Set-Content -LiteralPath '{pidFile}' -Value $p.Id; [Console]::Out.WriteLine('pid ' + $p.Id); [Console]::Out.Flush(); $p.WaitForExit()";
            var (prog, args) = OperatingSystem.IsWindows()
                ? (Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.System), "WindowsPowerShell", "v1.0", "powershell.exe"),
                   new List<string> { "-NoProfile", "-EncodedCommand", Convert.ToBase64String(System.Text.Encoding.Unicode.GetBytes(ps)) })
                : ("/bin/sh", new List<string> { "-c", $"sleep 300 & echo $! > '{pidFile}'; echo \"pid $!\"; wait" });
            var run = Task.Run(() => Toolkit.Exec(prog, args, env, Path.GetTempPath(), TimeSpan.FromSeconds(120), null, cts.Token,
                line => { if (line.StartsWith("pid ", StringComparison.Ordinal)) childPid = line[4..].Trim(); }, killTree: tree));
            bool got = SpinWait.SpinUntil(() =>
            {
                // a read can race PowerShell's write (sharing violation): try again on the next spin; a cold
                // PowerShell on a busy runner took over 30 s to write the pid (CI 52079547907, 52087150106)
                if (childPid == null && File.Exists(pidFile))
                    try { var t = File.ReadAllText(pidFile).Trim(); if (t.Length > 0) childPid = t; } catch (IOException) { }
                return childPid != null || run.IsCompleted;
            }, 90_000);
            if (!got && run.IsCompleted) childPid = $"command ended first: {run.Result}";
            got = got && childPid != null && int.TryParse(childPid, out _);
            try { File.Delete(pidFile); } catch (IOException) { }
            cts.Cancel();
            run.Wait(15_000);
            if (tree) check(got && SpinWait.SpinUntil(() => Gone(childPid!), 5000), $"Cancel with killTree stops what the command started ({childPid})");
            else
            {
                bool stays = got && !Gone(childPid!);
                check(stays, $"Cancel without killTree leaves what the command started on purpose ({childPid})");
                if (got && int.TryParse(childPid, out var id)) try { System.Diagnostics.Process.GetProcessById(id).Kill(); } catch (Exception) { }
            }
        }
    }

    static bool Gone(string pid)
    {
        if (!int.TryParse(pid, out var id)) return false;
        try { using var p = System.Diagnostics.Process.GetProcessById(id); return p.HasExited; }
        catch (ArgumentException) { return true; }
    }
}
