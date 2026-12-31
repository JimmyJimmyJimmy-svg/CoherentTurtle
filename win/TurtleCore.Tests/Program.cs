using System.Text.Json;
using System.Text.Json.Nodes;
using TurtleCore;

// TurtleCore tests: `dotnet run --project win/TurtleCore.Tests -- <repo root>` (exit 0 = all passed).
var root = args.Length > 0 ? args[0] : FindRoot();
int pass = 0, fail = 0;
void Check(bool ok, string what)
{
    if (ok) pass++; else { fail++; Console.WriteLine("FAIL " + what); }
}

// 1. shared parity cases (the Mac app's Swift tests run the same file)
var doc = JsonNode.Parse(File.ReadAllText(Path.Combine(root, "tests", "parity", "presenter.json")))!;
var cases = doc["cases"]!.AsArray();
Check(cases.Count >= 150, $"parity: {cases.Count} cases (at least 150 expected)");
int n = 0;
foreach (var c in cases)
{
    n++;
    var fn = c!["fn"]!.GetValue<string>();
    var inp = c["in"]!.AsObject();
    var expect = c["expect"]?.DeepClone();
    if (c["machine_word"]?.GetValue<bool>() == true && expect is JsonValue ev)
        expect = JsonValue.Create(ev.GetValue<string>().Replace("this Mac", "this PC"));
    JsonNode? got;
    try { got = Parity.Run(fn, inp); }
    catch (Exception e) { got = JsonValue.Create("EXCEPTION " + e.GetType().Name + ": " + e.Message); }
    var same = JsonNode.DeepEquals(got, expect);
    Check(same, $"parity #{n} {fn} {inp.ToJsonString()}\n     expect {expect?.ToJsonString() ?? "null"}\n     got    {got?.ToJsonString() ?? "null"}");
}

// 1b. shared mesh/share cases (tests/parity/mesh.json; the Swift twin is tests/parity/MeshParityTests.swift)
var meshDoc = JsonNode.Parse(File.ReadAllText(Path.Combine(root, "tests", "parity", "mesh.json")))!;
var meshCases = meshDoc["cases"]!.AsArray();
Check(meshCases.Count >= 100, $"mesh parity: {meshCases.Count} cases (at least 100 expected)");
int mn = 0;
foreach (var c in meshCases)
{
    mn++;
    var fn = c!["fn"]!.GetValue<string>();
    var inp = c["in"]!.AsObject();
    var expect = c["expect"]?.DeepClone();
    if (c["machine_word"]?.GetValue<bool>() == true && expect is JsonValue ev)
        expect = JsonValue.Create(ev.GetValue<string>().Replace("this Mac", "this PC"));
    JsonNode? got;
    try { got = MeshParity.Run(fn, inp); }
    catch (Exception e) { got = JsonValue.Create("EXCEPTION " + e.GetType().Name + ": " + e.Message); }
    Check(JsonNode.DeepEquals(got, expect), $"mesh parity #{mn} {fn} {inp.ToJsonString()}\n     expect {expect?.ToJsonString() ?? "null"}\n     got    {got?.ToJsonString() ?? "null"}");
}

// 1c. shared "Use your own browser" cases (tests/parity/own_browser.json; the Swift twin is
// mac/Tests/TurtleCoreTests/OwnBrowserParityTests.swift)
var obDoc = JsonNode.Parse(File.ReadAllText(Path.Combine(root, "tests", "parity", "own_browser.json")))!;
var obCases = obDoc["cases"]!.AsArray();
Check(obCases.Count >= 50, $"own-browser parity: {obCases.Count} cases (at least 50 expected)");
int obn = 0;
foreach (var c in obCases)
{
    obn++;
    var fn = c!["fn"]!.GetValue<string>();
    var inp = c["in"]!.AsObject();
    var expect = c["expect"]?.DeepClone();
    if (c["browser_word"]?.GetValue<bool>() == true) expect = OwnBrowserParity.Expect(expect);
    JsonNode? got;
    try { got = OwnBrowserParity.Run(fn, inp); }
    catch (Exception e) { got = JsonValue.Create("EXCEPTION " + e.GetType().Name + ": " + e.Message); }
    Check(JsonNode.DeepEquals(got, expect), $"own-browser parity #{obn} {fn} {inp.ToJsonString()}\n     expect {expect?.ToJsonString() ?? "null"}\n     got    {got?.ToJsonString() ?? "null"}");
}

// 2. Windows paths (the Mac never sees these): the same decisions on backslash paths
var winRes = new AppState.TurnResult { TurnId = "t", Open = @"C:\Users\a\Turtle\site\index.html", OpenKind = "file" };
Check(Presenter.OpenLabel(winRes) == "Open index.html", "OpenLabel on a Windows path");
Check(Presenter.IsHiddenPath(@"C:\Users\a\Turtle\.git\config"), "IsHiddenPath on a Windows path");
Check(!Presenter.IsHiddenPath(@"C:\Users\a\Turtle\site\a.txt"), "IsHiddenPath false on a plain Windows path");
foreach (var ext in new[] { "x.exe", "x.BAT", "x.cmd", "x.ps1", "x.lnk", "x.vbs", "x.msi", "x.hta", "x.js", "x.url", "x.reg", "x.scr" })
    Check(Presenter.IsLauncher(@"C:\t\" + ext), "IsLauncher " + ext);
foreach (var ext in new[] { "x.txt", "x.html", "x.png", "x.md", "noext" })
    Check(!Presenter.IsLauncher(@"C:\t\" + ext), "not IsLauncher " + ext);

// 2b. what Open does with a task's result (allowlist; review W6a r1 B1/M2)
foreach (var (p, want) in new (string, OpenAction)[]
{
    (@"C:\t\notes.md", OpenAction.Open), (@"C:\t\photo.PNG", OpenAction.Open), (@"C:\t\site\index.html", OpenAction.Open),
    (@"C:\t\setup.exe", OpenAction.Reveal), (@"C:\t\evil.exe.", OpenAction.Reveal), (@"C:\t\evil.txt ", OpenAction.Open),
    (@"C:\t\.exe", OpenAction.Reveal), (@"C:\t\help.chm", OpenAction.Reveal), (@"C:\t\a.rdp", OpenAction.Reveal),
    (@"C:\t\a.scf", OpenAction.Reveal), (@"C:\t\a.docm", OpenAction.Reveal), (@"C:\t\a.docx", OpenAction.Reveal),
    (@"C:\t\a.pyz", OpenAction.Reveal), (@"C:\t\a.js", OpenAction.Reveal), (@"C:\t\a.lnk", OpenAction.Reveal),
    (@"C:\t\a.url", OpenAction.Reveal), (@"C:\t\Makefile", OpenAction.Reveal), (@"C:\t\a.", OpenAction.Reveal),
    (@"C:\t\site\", OpenAction.Folder), (@"\\host\share\x.pdf", OpenAction.Refuse), (@"//host/share/x.pdf", OpenAction.Refuse),
    (@"\\?\C:\t\x.pdf", OpenAction.Refuse), (@"\\.\pipe\x", OpenAction.Refuse), (@"C:\t\a.txt:evil.exe", OpenAction.Refuse),
    (@"C:\t\x.exe:s.txt", OpenAction.Refuse), (@"t\x.pdf", OpenAction.Refuse), (@"C:x.pdf", OpenAction.Refuse),
    ("file:///C:/t/x.pdf", OpenAction.Refuse), ("http://127.0.0.1:8123/", OpenAction.App), ("http://example.com/", OpenAction.Refuse),
    ("", OpenAction.Refuse),
})
{
    // (surrounding spaces are trimmed first: "evil.txt " is evil.txt, which Windows would open too)
    var got = Opening.ByName(p).Action;
    Check(got == want, $"Opening.ByName({p}) = {got}, want {want}");
}
if (OperatingSystem.IsWindows())
{
    var dir = Directory.CreateTempSubdirectory("turtle-open-");
    File.WriteAllText(Path.Combine(dir.FullName, "a.md"), "x");
    File.WriteAllText(Path.Combine(dir.FullName, "b.exe"), "x");
    Check(Opening.Decide(Path.Combine(dir.FullName, "a.md")).Action == OpenAction.Open, "Decide: a real document opens");
    Check(Opening.Decide(Path.Combine(dir.FullName, "b.exe")).Action == OpenAction.Reveal, "Decide: a real program is only shown");
    Check(Opening.Decide(Path.Combine(dir.FullName, "gone.md")).Action == OpenAction.Refuse, "Decide: a missing file is said");
    Check(Opening.Decide(dir.FullName).Action == OpenAction.Folder, "Decide: a folder is shown");
    try
    {
        File.CreateSymbolicLink(Path.Combine(dir.FullName, "c.md"), Path.Combine(dir.FullName, "b.exe"));
        Check(Opening.Decide(Path.Combine(dir.FullName, "c.md")).Action == OpenAction.Reveal, "Decide: a .md link to a program is only shown");
    }
    catch (Exception e) when (e is IOException or UnauthorizedAccessException) { Console.WriteLine("note: symbolic links not allowed here: " + e.Message); }
    // a folder link to another computer anywhere on the path is refused before anything is opened (review W6a r2 R1)
    try
    {
        Directory.CreateSymbolicLink(Path.Combine(dir.FullName, "remote"), @"\\localhost\c$\Windows");
        var rr = Opening.Decide(Path.Combine(dir.FullName, "remote", "x.pdf"));
        Check(rr.Action == OpenAction.Refuse && rr.Why!.Contains("link to another computer"), $"Decide: a path through a link to \\\\host is refused ({rr.Action}: {rr.Why})");
        var rr2 = Opening.Decide(Path.Combine(dir.FullName, "remote"));
        Check(rr2.Action == OpenAction.Refuse, $"Decide: the link itself is refused ({rr2.Action})");
        Directory.CreateDirectory(Path.Combine(dir.FullName, "real"));
        File.WriteAllText(Path.Combine(dir.FullName, "real", "d.md"), "x");
        Directory.CreateSymbolicLink(Path.Combine(dir.FullName, "near"), Path.Combine(dir.FullName, "real"));
        Check(Opening.Decide(Path.Combine(dir.FullName, "near", "d.md")).Action == OpenAction.Open, "Decide: a link to a folder on this PC is fine");
    }
    catch (Exception e) when (e is IOException or UnauthorizedAccessException) { Console.WriteLine("note: symbolic links not allowed here: " + e.Message); }
    dir.Delete(true);
    // the task limit really fits a Windows command line (review W6a r2 R2)
    var ps = Path.Combine(System.Environment.GetEnvironmentVariable("SystemRoot") ?? @"C:\Windows", "System32", "WindowsPowerShell", "v1.0", "powershell.exe");
    var atMax = Toolkit.Exec(ps, new[] { "-NoProfile", "-Command", "exit 0", "#" + new string('x', AppModel.TaskMax) }, new Toolkit("k").Environment(), Path.GetTempPath(), TimeSpan.FromSeconds(60));
    Check(atMax.Ok, $"Windows: a {AppModel.TaskMax:N0}-character argument runs ({atMax.Code} {atMax.Err.Trim()})");
}

// 2c. long tasks and stdin that is never read
Check(AppModel.TooLong(new string('x', AppModel.TaskMax)) == null && AppModel.TooLong(new string('x', AppModel.TaskMax + 1))!.Contains("too long to send"),
      "a task over 30,000 characters is refused in plain words");
if (OperatingSystem.IsWindows())
{
    var cmd = Path.Combine(System.Environment.GetEnvironmentVariable("SystemRoot") ?? @"C:\Windows", "System32", "cmd.exe");
    var longArg = Toolkit.Exec(cmd, new[] { "/c", "echo", new string('x', 40_000) }, new Toolkit("k").Environment(), Path.GetTempPath(), TimeSpan.FromSeconds(10));
    Check(longArg.Code == 2 && longArg.Err.Contains("too long"), $"Windows: a command line over the limit is refused plainly ({longArg.Code} {longArg.Err.Trim()})");
    var t1 = DateTime.UtcNow;
    var noRead = Toolkit.Exec(cmd, new[] { "/c", "ping", "-n", "20", "127.0.0.1" }, new Toolkit("k").Environment(), Path.GetTempPath(),
        TimeSpan.FromSeconds(3), input: new byte[Toolkit.InputMax]);
    Check(noRead.TimedOut && (DateTime.UtcNow - t1).TotalSeconds < 12, $"Windows: stdin never read cannot block past the time limit ({(DateTime.UtcNow - t1).TotalSeconds:F1} s)");
}

// 3. app-state decoding: unknown fields ignored, lossy safety, a wrong type fails loudly (the app says so)
var st = AppState.Decode("""{"v":1,"turtle_name":"Shelly","new_field":{"x":1},"safety":{"alerts":[{"id":"a","severity":7},{"text":"no id"}],"checks":{"late":"yes"}}}""");
Check(st.TurtleName == "Shelly" && st.SafetyInfo!.Alerts.Count == 1 && st.SafetyInfo.Alerts[0].Severity == null && st.SafetyInfo.Late == null,
      "app-state: lossy safety and unknown fields");
var round = AppState.Decode(JsonSerializer.Serialize(st));
Check(round.SafetyInfo!.Alerts.Count == 1 && round.SafetyInfo.Alerts[0].Id == "a" && round.TurtleName == "Shelly",
      "app-state: written and read back (the window's redraw key)");
bool threw = false;
try { AppState.Decode("""{"paused":"yes"}"""); } catch (JsonException) { threw = true; }
Check(threw, "app-state: a wrong type is an error, not a silent default");

// 4. the runner: environment is clean, a missing program is code 127 (never an exception), timeouts kill
var tk = new Toolkit(Path.Combine(Path.GetTempPath(), "no-such-kit"), organism: Path.GetTempPath());
System.Environment.SetEnvironmentVariable("TURTLE_TEST_SECRET", "leak");
var env = tk.Environment();
Check(!env.ContainsKey("TURTLE_TEST_SECRET"), "environment: the app's own variables do not leak into commands");
Check(env["TURTLE_KEYS"] == "app" && env["ORGANISM_ROOT"] == Path.GetTempPath() && env["PYTHONDONTWRITEBYTECODE"] == "1", "environment: fixed values");
var missing = tk.Run(new[] { "turtle", "app-state" }, TimeSpan.FromSeconds(10)).Result;
Check(missing.Code == 127 && !missing.Ok && missing.Err.Contains("could not start"), $"missing program -> 127 ({missing.Code} {missing.Err.Trim()})");
var big = tk.Run(new[] { "x" }, input: new byte[Toolkit.InputMax + 1]).Result;
Check(big.Code == 2 && big.Err == "the input is too long", "input over the limit is refused before starting");
if (OperatingSystem.IsWindows())
{
    var cmd = Path.Combine(System.Environment.GetEnvironmentVariable("SystemRoot") ?? @"C:\Windows", "System32", "cmd.exe");
    var echo = Toolkit.Exec(cmd, new[] { "/c", "echo", "héllo" }, tk.Environment(), Path.GetTempPath(), TimeSpan.FromSeconds(20));
    Check(echo.Ok && echo.Out.Contains("llo"), $"Windows: a command runs and its output is read ({echo.Code} {echo.Out.Trim()})");
    var t0 = DateTime.UtcNow;
    var slow = Toolkit.Exec(cmd, new[] { "/c", "ping", "-n", "30", "127.0.0.1" }, tk.Environment(), Path.GetTempPath(), TimeSpan.FromSeconds(2));
    Check(slow.TimedOut && (DateTime.UtcNow - t0).TotalSeconds < 15, $"Windows: a command over its time is stopped ({(DateTime.UtcNow - t0).TotalSeconds:F1} s)");
    var stdin = Toolkit.Exec(cmd, new[] { "/c", "findstr", "x" }, tk.Environment(), Path.GetTempPath(), TimeSpan.FromSeconds(20), input: "axb\r\n"u8.ToArray());
    Check(stdin.Ok && stdin.Out.Contains("axb"), $"Windows: input reaches the command on stdin ({stdin.Code} {stdin.Out.Trim()})");
}
else
{
    var echo = Toolkit.Exec("/bin/sh", new[] { "-c", "cat; echo done" }, tk.Environment(), "/tmp", TimeSpan.FromSeconds(10), input: "key\n"u8.ToArray());
    Check(echo.Ok && echo.Out == "key\ndone\n", $"POSIX: input on stdin and output read ({echo.Out})");
    var t0 = DateTime.UtcNow;
    var slow = Toolkit.Exec("/bin/sh", new[] { "-c", "sleep 30" }, tk.Environment(), "/tmp", TimeSpan.FromSeconds(1));
    Check(slow.TimedOut && (DateTime.UtcNow - t0).TotalSeconds < 10, "POSIX: a command over its time is stopped");
}

// 5. sample mode records commands instead of running them (what the UI check asserts on)
var sample = new Toolkit("kit") { Sample = true };
var r = sample.Pause().Result;
Check(r.Ok && sample.Ran.Count == 1 && string.Join(" ", sample.Ran[0].Args) == "turtle pause", "sample mode records the command");

// 6. the window's actions on the sample state (what the UI check drives on Windows, here without a screen)
var rec = Path.Combine(Path.GetTempPath(), $"turtle-rec-{Guid.NewGuid():N}.jsonl");
var m = AppModel.Sample(Path.Combine(root, "win", "UiCheck", "sample_state.json"), rec);
string Last() => string.Join(" ", m.Toolkit.Ran[^1].Args);
Check(m.TurtleName == "Shelly" && m.Mood == Mood.NeedsYou, $"sample: name and mood ({m.TurtleName} {m.Mood})");
Check(m.ArtifactsNew == 2, $"sample: 2 new artifacts ({m.ArtifactsNew})");
Check(Presenter.SafetySpoken(m.State!.SafetyInfo) == "Safety, 2 alerts", "sample: Safety button's spoken name");
Check(Presenter.SafetyAlertLine(m.State!.SafetyInfo) == "2 safety alerts: A helper changed 40 files nobody asked for in the last day."
      && m.WindowSafetyHealth() == SafetyHealth.Fine, "sample: the window's safety line (Open), checks on time");
m.State.SafetyInfo!.Late = true;
Check(m.WindowSafetyHealth() == SafetyHealth.Late, "sample: checks late -> the window's line says they stopped (Run Checks Now)");
m.State.SafetyInfo.Late = false;
m.TogglePause().Wait();
Check(Last() == "turtle pause" && m.State.Paused == true, "Pause runs `turtle pause`");
m.TogglePause().Wait();
Check(Last() == "turtle resume" && m.State.Paused == false, "Resume runs `turtle resume`");
m.TaskText = "  write a poem  ";
m.Send().Wait();
Check(m.Toolkit.Ran.Any(r => string.Join(" ", r.Args) == "turtle urgent write a poem") && m.TaskText == "", "Send runs `turtle urgent <words>` and empties the box");
m.TaskText = "stop the snake game";
m.Send().Wait();
Check(m.Toolkit.Ran.Any(r => string.Join(" ", r.Args) == "turtle match-abandon stop the snake game") && Last() == "turtle urgent stop the snake game",
      "a stop-like task is matched first; no match = sent as a task");
var r2 = m.State.Requests!.First(x => x.Id == "r2");
bool shown = false;
m.ShowWindowRequested += () => shown = true;
m.AskAbandon(r2);
Check(m.AbandonAsk?.Id == "r2" && shown, "Abandon asks first, in the Turtle window");
m.CancelAbandon();
Check(m.AbandonAsk == null && !m.Toolkit.Ran.Any(r => r.Args.Contains("abandon")), "Cancel abandons nothing");
m.AskAbandon(r2);
m.Abandon(m.AbandonAsk!).Wait();
Check(Last() == "turtle abandon r2 --reason=you abandoned it" && r2.State == "abandoned", "Abandon runs `turtle abandon <id> --reason=...`");
m.TaskText = "check the news";
m.RepeatTask(RepeatChoice.Every30).Wait();
Check(Last() == "turtle loops add --every=30m -- check the news" && m.TaskText == "" && m.Flash!.StartsWith("Loop made: Shelly will do this every 30 minutes"),
      "Repeat every 30 minutes runs `turtle loops add --every=30m -- <task>`");
m.TaskText = "water the plants";
int before = m.Toolkit.Ran.Count;
m.RepeatTask(RepeatChoice.Daily).Wait();
Check(m.Toolkit.Ran.Count == before && m.Tab == PanelTab.Loops && m.LoopDraft?.Task == "water the plants"
      && m.LoopDraft.Choice == RepeatChoice.Daily && m.TaskText == "",
      "Repeat at a time of day: no command yet, the New Loop form in Loops with the task");
m.CancelLoopDraft();
Check(m.LoopDraft == null && m.TaskText == "water the plants", "Cancel puts the task back in the task box");
m.TaskText = "";
m.TaskText = "half-typed words";
m.TryAgain("tidy the downloads folder").Wait();
Check(Last() == "turtle urgent tidy the downloads folder" && m.TaskText == "half-typed words" && m.Flash == "Asked again.",
      "Try Again asks again and leaves the task box as it is");
m.TaskText = "";
m.Decide("walls/root-to-owner/colour.json", "single-select", "green").Wait();
Check(Last() == "decide walls/root-to-owner/colour.json --option green", "a decision button runs `decide <path> --option <id>`");
m.SetTab(PanelTab.Artifacts);
Check(m.ArtifactsNew == null && m.Config.ArtifactsSeen == 3, "opening Artifacts marks them seen");
// 6c. Loops (the Mac Loops tab's actions; the sample answers like the toolkit)
m.SetTab(PanelTab.Loops);
m.LoadLoops().Wait();
Check(m.Loops?.Count == 3 && Last() == "turtle loops --json", $"Loops reads `turtle loops --json` (the 2 sample loops + the one Repeat made: {m.Loops?.Count})");
var l2 = m.Loops!.First(x => x.Id == "L2");
Check(l2.Title.StartsWith("check the BTC price") && LoopText.LoopLastBad(l2), "a loop without a name shows its task; a failed run is marked");
m.SetLoop(l2, false).Wait();
Check(Last() == "turtle loops --json" && m.Toolkit.Ran[^2].Args.SequenceEqual(new[] { "turtle", "loops", "edit", "L2", "--off" })
      && m.Loops!.First(x => x.Id == "L2").On == false && m.LoopsBusy.Count == 0, "the switch runs `loops edit <id> --off`, then reads the list");
m.RunLoopNow(m.Loops!.First(x => x.Id == "L1")).Wait();
Check(m.Toolkit.Ran.Any(x => string.Join(" ", x.Args) == "turtle loops run-now L1") && m.Flash == "Started. Shelly does it next.", "Run Now");
m.RunLoopNow(m.Loops!.First(x => x.Id == "L1")).Wait();
Check(m.Flash == "Already waiting to run; not added again.", "Run Now again while it waits: not added again");
m.EditLoop(m.Loops!.First(x => x.Id == "L1"));
Check(m.LoopDraft is { Editing: "L1", Choice: RepeatChoice.Daily, Hour: 8, Minute: 0, Name: "Morning notes" }, "Edit opens the form with the loop's values");
m.LoopDraft!.Hour = 18; m.LoopDraft.Minute = 30;
m.SaveLoopDraft().Wait();
Check(m.Toolkit.Ran.Any(x => x.Args.SequenceEqual(new[] { "turtle", "loops", "edit", "L1", "--every=daily@18:30" })) && m.LoopDraft == null
      && m.Flash == "Loop saved.", "Save sends only what changed (`--every=daily@18:30`)");
m.NewLoop();
m.LoopDraft!.Task = "  tidy the downloads folder "; m.LoopDraft.Name = "--on"; m.LoopDraft.Choice = RepeatChoice.Weekdays;
m.LoopDraft.Hour = 7; m.LoopDraft.Minute = 5; m.LoopDraft.Notify = false;
m.SaveLoopDraft().Wait();
Check(m.Toolkit.Ran.Any(x => x.Args.SequenceEqual(new[] { "turtle", "loops", "add", "--every=weekdays@07:05", "--name=--on", "--notify=off", "--", "tidy the downloads folder" }))
      && m.Loops!.Count == 4 && m.Flash!.StartsWith("Loop made: Shelly will do this weekdays at"), "New Loop: one `loops add` call, a name like --on stays a name");
var l3 = m.Loops!.First(x => x.Name == "--on");
m.RemoveLoop(l3).Wait();
Check(m.Toolkit.Ran.Any(x => string.Join(" ", x.Args) == $"turtle loops remove {l3.Id}") && m.Loops!.Count == 3 && m.Flash == "Loop deleted.", "Delete");
m.EditLoop(m.Loops!.First(x => x.Id == "L2"));
m.RemoveLoop(m.Loops!.First(x => x.Id == "L2")).Wait();
int beforeSave = m.Toolkit.Ran.Count;
m.SaveLoopDraft().Wait();
Check(m.LoopDraft == null && m.Flash == "This loop was deleted." && !m.Toolkit.Ran.Skip(beforeSave).Any(x => x.Args.Contains("add")),
      "saving a loop deleted meanwhile never makes it again");
var bad = new TurtleLoop { Id = "L9" };
m.RunLoopNow(bad).Wait();
Check(m.LoopsNote == "That didn't work: No such loop", $"a refused change is said in plain words ({m.LoopsNote})");
// 6e. Artifacts (the Mac's Artifacts tab actions; the sample answers like the toolkit)
m.LoadArtifacts().Wait();
Check(m.Artifacts?.Count == 6 && m.Toolkit.Ran.Any(x => string.Join(" ", x.Args) == "turtle artifacts --json --limit 21"),
      $"Artifacts reads `turtle artifacts --json --limit 21` ({m.Artifacts?.Count})");
var a5 = m.Artifacts!.First(x => x.Id == "a5");
Check(ArtifactText.SharedByLine(a5) == "Shared by Ana" && !ArtifactText.Acts(a5, false).Contains(ArtifactAct.Open),
      "a received item: who shared it (direction override removed), never Open");
Check(ArtifactText.Acts(m.Artifacts!.First(x => x.Id == "a6"), false).SequenceEqual(new[] { ArtifactAct.Remove }), "a safe-mode item: Remove only");
m.SetArtifactFilter(ArtifactFilter.Shared).Wait();
Check(Last() == "turtle artifacts --json --limit 21 --which shared" && m.Artifacts?.Count == 1, "Shared with me reads `--which shared` from the first page");
m.SetArtifactFilter(ArtifactFilter.All).Wait();
m.RemoveArtifact(m.Artifacts!.First(x => x.Id == "a4")).Wait();
Check(m.Toolkit.Ran.Any(x => string.Join(" ", x.Args) == "turtle artifacts demote a4 --json") && m.Artifacts!.All(x => x.Id != "a4"), "Remove from Artifacts: `artifacts demote <id> --json`");
m.DeleteReceived(m.Artifacts!.First(x => x.Id == "a5")).Wait();
Check(m.Toolkit.Ran.Any(x => string.Join(" ", x.Args) == "turtle received delete a5 --json") && m.Artifacts!.All(x => x.Id != "a5"), "Delete a received item: `received delete <id> --json`");
m.AddArtifact(@"C:\Windows\notepad.exe").Wait();
Check(m.ArtifactsNote == "That file wasn't added: A program can't be an artifact", $"Add a file: a refusal is said ({m.ArtifactsNote})");
m.AddArtifact(@"C:\Users\a\report.pdf").Wait();
Check(m.ArtifactsNote == null && m.Artifacts!.Any(x => x.Path == @"C:\Users\a\report.pdf"), "Add a file: `artifacts promote <path> --json`, then on the list");

// 6f. a lone UTF-16 half in any text the toolkit prints never crashes the app (review W6b-2a B1)
var lone = ArtifactList.Parse("{\"artifacts\": [{\"id\": \"x\", \"title\": \"a\\ud800b\", \"kind\": \"image\"}, {\"id\": \"y\"}]}");
Check(lone != null && lone.Artifacts.Count == 2 && lone.Artifacts[0].Title == "a\uFFFDb" && lone.Artifacts[0].Kind == "image",
      "a lone surrogate in a title becomes U+FFFD; the row and the list are kept");
Check(LiveState.Parse("{\"running\": true, \"asked\": \"\\udc00\"}")?.Asked == "\uFFFD", "Watch: a lone half in the live answer is shown as U+FFFD, the rest still read");
Check(Json.Clean("\"\\\\ud800 \\ud83d\\udc22 \\ud800\\u0041\"") == "\"\\\\ud800 \\ud83d\\udc22 \\ufffd\\u0041\"",
      "Clean keeps an escaped backslash before u, a paired emoji, and repairs only the lone half");
Check(ArtifactList.Parse("{\"artifacts\": [{\"id\": \"x\", \"id\": \"y\"}]}") == null, "a repeated key: the list is unreadable, not a crash");
var badReply = Toolkit.DecodeReply<Toolkit.ArtifactReply>(new CommandResult(0, "{\"ok\": \"\\ud800\"}", "", false));
Check(badReply.Value == null, "a reply with a lone surrogate decodes to nothing, no exception");
var odd = Artifact.From(System.Text.Json.Nodes.JsonNode.Parse("{\"id\": \"z\", \"origin\": \"Shared\", \"path\": \"C:/x.png\"}"));
Check(odd!.KeptApart && ArtifactText.Acts(odd, false).SequenceEqual(new[] { ArtifactAct.Remove }), "an unknown origin is kept apart: Remove only");
var odd2 = Artifact.From(System.Text.Json.Nodes.JsonNode.Parse("{\"id\": \"z\", \"safe_mode\": \"yes\", \"path\": \"C:/x.png\"}"));
Check(odd2!.KeptApart, "a safe_mode that is not true/false is kept apart");
Check(ArtifactText.ShortFingerprint("ab12cd34ef56gh78ij90\u202e") == "ab12cd34...ij90", "a fingerprint is cleaned and shortened like the Mac");

// 6d. Watch reads `turtle live` (sample: the running task; after Stop Task nothing runs)
m.RefreshLive().Wait();
Check(Last() == "turtle live" && m.Live?.Running == true && LiveText.Title(m.Live) == "Make a snake game"
      && LiveText.ModelLine(m.Live.Model!)?.Text.StartsWith("Writing · 21 tokens a second") == true
      && LiveText.Steps(m.Live.Events, false).Hidden == 1, "Watch: `turtle live` read and said like the Mac");
m.AskAbandon(m.State.Requests!.First(x => x.Id == "r1"), "watch");
Check(m.AbandonAsk?.From == "watch", "Abandon from Watch is asked in Watch");
m.CancelAbandon();
m.StopTask().Wait();
m.RefreshLive().Wait();
Check(m.Live?.Running == false, "after Stop Task, Watch says nothing is running");
var lines = File.ReadAllLines(rec);
Check(lines.Length == m.Toolkit.Ran.Count && lines[0].Contains("\"turtle\",\"pause\""), $"the record file holds every command ({lines.Length})");
File.Delete(rec);

// 6b. a failed status read shows Problem (as on the Mac), and says why
var dead = new AppModel(new Toolkit(Path.Combine(Path.GetTempPath(), "no-kit"), Path.GetTempPath()), new AppConfig { FirstRunDone = true });
dead.Poll().Wait();
Check(dead.Mood == Mood.Problem && dead.StateError != null, $"failed read -> Problem ({dead.Mood}, {dead.StateError})");

// 7. app.json: same keys as the Mac app's, unknown keys kept, written whole
var cfgPath = Path.Combine(Path.GetTempPath(), $"turtle-cfg-{Guid.NewGuid():N}", "app.json");
Directory.CreateDirectory(Path.GetDirectoryName(cfgPath)!);
File.WriteAllText(cfgPath, """{"organismPath":"C:\\Users\\a\\Turtle","firstRunDone":true,"artifactsSeen":4,"futureKey":{"x":1}}""");
var cfg = AppConfig.Load(cfgPath);
Check(cfg.OrganismPath == @"C:\Users\a\Turtle" && cfg.FirstRunDone && cfg.ArtifactsSeen == 4, "app.json read");
cfg.ArtifactsSeen = 5;
cfg.Save(cfgPath);
var again2 = File.ReadAllText(cfgPath);
Check(again2.Contains("futureKey") && again2.Contains("\"artifactsSeen\": 5") && !File.Exists(cfgPath + ".tmp"), "app.json saved whole, unknown keys kept");
Check(AppConfig.Load(cfgPath + ".missing").OrganismPath == null, "a missing app.json is a fresh one");
Directory.Delete(Path.GetDirectoryName(cfgPath)!, true);

// 8. W6b-2b units: each in its own file (SnapshotsTests.cs, SafetyTests.cs, SettingsTests.cs)
SnapshotsTests.Run(Check, root);
SafetyTests.Run(Check, root);
SettingsTests.Run(Check, root);
SetupTests.Run(Check, root);
MeshTests.Run(Check, root);
OwnBrowserTests.Run(Check, root);
StoryTests.Run(Check, root);

Console.WriteLine($"TurtleCore tests: {pass} passed, {fail} failed ({n} parity cases, {mn} mesh parity cases, {obn} own-browser parity cases)");
return fail == 0 ? 0 : 1;

static string FindRoot()
{
    var d = new DirectoryInfo(AppContext.BaseDirectory);
    while (d != null && !File.Exists(Path.Combine(d.FullName, "tests", "parity", "presenter.json"))) d = d.Parent;
    return d?.FullName ?? throw new InvalidOperationException("repository root not found; pass it as the first argument");
}
