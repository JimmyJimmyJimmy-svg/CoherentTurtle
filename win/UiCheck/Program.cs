using System.Diagnostics;
using System.Drawing;
using System.Text.Json;
using FlaUI.Core.AutomationElements;
using FlaUI.Core.Capturing;
using FlaUI.Core.Definitions;
using FlaUI.Core.Input;
using FlaUI.Core.WindowsAPI;
using FlaUI.UIA3;
using Microsoft.Win32;

// UI check for Coherent Turtle on Windows (W6). Usage:
//   UiCheck <CoherentTurtle.exe> <sample_state.json> <out dir>
// Drives the real app through UI Automation and real mouse/keyboard input; the app runs with --sample (a fixed state,
// commands recorded to a file instead of run). Writes <out>/ui-check.json and screenshots. Exit 1 if a critical step
// fails. Mirrors the Mac --ui-check (mac/Sources/CoherentTurtle/Checks.swift): the tray turtle shows THE Turtle window
// next to it, every opening shows that same window, the controls are there by name and each does what it says.

if (args.Length < 3) { Console.Error.WriteLine("usage: UiCheck <exe> <sample_state.json> <out dir>"); return 2; }
var exe = Path.GetFullPath(args[0]);
var sample = Path.GetFullPath(args[1]);
var outDir = Path.GetFullPath(args[2]);
Directory.CreateDirectory(outDir);
var record = Path.Combine(outDir, "commands.jsonl");
File.Delete(record);
var steps = new List<Dictionary<string, object>>();
bool allOk = true;

void Rec(string step, bool ok, string detail, bool critical = true)
{
    steps.Add(new() { ["step"] = step, ["ok"] = ok, ["detail"] = detail, ["critical"] = critical });
    if (critical && !ok) allOk = false;
    Console.WriteLine($"ui-check: {step}: {(ok ? "ok" : critical ? "FAIL" : "not ok (informational)")} {detail}");
}

T? Wait<T>(Func<T?> f, double seconds) where T : class
{
    var end = DateTime.UtcNow.AddSeconds(seconds);
    while (true)
    {
        T? v = null;
        try { v = f(); } catch (Exception) { /* the tree changes while it is read */ }
        if (v != null || DateTime.UtcNow > end) return v;
        Thread.Sleep(250);
    }
}

bool WaitTrue(Func<bool> f, double seconds) => Wait(() => f() ? "yes" : null, seconds) != null;

List<string[]> Commands()
{
    if (!File.Exists(record)) return new();
    var list = new List<string[]>();
    foreach (var line in File.ReadAllLines(record))
    {
        using var d = JsonDocument.Parse(line);
        list.Add(d.RootElement.GetProperty("args").EnumerateArray().Select(a => a.GetString() ?? "").ToArray());
    }
    return list;
}

bool Ran(params string[] a) => Commands().Any(c => c.SequenceEqual(a));
bool WaitRan(double seconds, params string[] a) => WaitTrue(() => Ran(a), seconds);

using var automation = new UIA3Automation();
var desktop = automation.GetDesktop();

Process Start(params string[] extra) => StartWith(sample, extra);

Process StartWith(string sampleFile, params string[] extra)
{
    var psi = new ProcessStartInfo(exe) { UseShellExecute = false };
    foreach (var a in new[] { "--sample", sampleFile, "--record", record }.Concat(extra)) psi.ArgumentList.Add(a);
    return Process.Start(psi)!;
}

AutomationElement? TurtleWindow(int pid) =>
    desktop.FindAllChildren(cf => cf.ByProcessId(pid).And(cf.ByControlType(ControlType.Window)))
        .FirstOrDefault(w => w.Nm() == "Shelly" && !w.IsOffscreen);

/// What the app has on screen and whether it is alive (said when a window is not found).
string Diag(Process p)
{
    var crashLog = Path.Combine(outDir, "crash.log");
    var wins = desktop.FindAllChildren(cf => cf.ByProcessId(p.Id))
        .Select(w => $"[{w.ControlType} \"{w.Nm()}\" class {w.ClassName} offscreen {w.IsOffscreen} {w.BoundingRectangle}]");
    return $"alive {!p.HasExited}{(p.HasExited ? $" exit 0x{p.ExitCode:X8}" : "")}, top-level: {string.Join(" ", wins)}"
        + (File.Exists(crashLog) ? ", crash.log: " + File.ReadAllText(crashLog).Replace("\r", "").Replace("\n", " / ") : "");
}

AutomationElement[] TrayButtons()
{
    var found = new List<AutomationElement>();
    foreach (var cls in new[] { "Shell_TrayWnd", "NotifyIconOverflowWindow", "TopLevelWindowForOverflowXamlIsland" })
        foreach (var w in desktop.FindAllChildren(cf => cf.ByClassName(cls)))
            found.AddRange(w.FindAllDescendants(cf => cf.ByControlType(ControlType.Button)));
    return found.ToArray();
}

AutomationElement? OurTrayButton() => TrayButtons().FirstOrDefault(b => (b.Nm() ?? "").StartsWith("Shelly:", StringComparison.Ordinal));

/// Windows 11 puts a new tray icon in the overflow (^) menu; a person keeps it on the taskbar with Settings >
/// Personalization > Taskbar > Other system tray icons. This sets the same switch (IsPromoted) for this program.
bool Promote()
{
    using var root = Registry.CurrentUser.OpenSubKey(@"Control Panel\NotifyIconSettings", writable: true);
    if (root == null) return false;
    bool any = false;
    foreach (var name in root.GetSubKeyNames())
    {
        using var k = root.OpenSubKey(name, writable: true);
        if (k?.GetValue("ExecutablePath") is string p && string.Equals(Path.GetFullPath(p), exe, StringComparison.OrdinalIgnoreCase))
        {
            k.SetValue("IsPromoted", 1, RegistryValueKind.DWord);
            any = true;
        }
    }
    return any;
}

int Colours(Bitmap bmp)
{
    var set = new HashSet<int>();
    for (int y = 0; y < bmp.Height; y += 6)
        for (int x = 0; x < bmp.Width; x += 6)
            set.Add(bmp.GetPixel(x, y).ToArgb() & 0xFFFFFF);
    return set.Count;
}

void Shot(AutomationElement el, string name)
{
    try
    {
        using var img = Capture.Element(el);
        var path = Path.Combine(outDir, name + ".png");
        img.ToFile(path);
        int c = Colours(img.Bitmap);
        Rec($"screenshot {name}", c > 8, $"{path}: {img.Bitmap.Width}x{img.Bitmap.Height}, {c} colours (a blank capture has 1-2)");
    }
    catch (Exception e) { Rec($"screenshot {name}", false, e.Message); }
}

AutomationElement? Find(AutomationElement root, string id) => root.FindFirstDescendant(cf => cf.ByAutomationId(id));

/// A control by its AutomationId, scrolled into view when it is below the fold (as a person scrolls to it).
AutomationElement? ById(AutomationElement root, string id)
{
    var el = Find(root, id);
    if (el == null || !el.IsOffscreen) return el;
    try { el.Patterns.ScrollItem.PatternOrDefault?.ScrollIntoView(); } catch (Exception) { }
    Thread.Sleep(300);
    el = Find(root, id);
    if (el == null || !el.IsOffscreen) return el;
    var r = root.BoundingRectangle;
    for (int dir = -1; dir <= 1; dir += 2)             // down first, then back up
        for (int i = 0; i < 12 && (el == null || el.IsOffscreen); i++)
        {
            Mouse.MoveTo(new Point(r.Left + r.Width / 2, r.Top + r.Height / 3));
            Mouse.Scroll(dir * 3);                    // negative = down
            Thread.Sleep(200);
            el = Find(root, id);
        }
    return el;
}

/// A control by its AutomationId, wholly inside the window's scrolling area (UI Automation clips the bounds of a
/// control scrolled partly or wholly out of view: run 52083823914 measured 0x0 and 56 px); scrolls toward it.
AutomationElement? InView(AutomationElement root, string id)
{
    var el = ById(root, id);
    for (int i = 0; i < 16 && el != null; i++)
    {
        var vp = Find(root, "window-scroll")?.BoundingRectangle ?? root.BoundingRectangle;
        var r = el.BoundingRectangle;
        if (!r.IsEmpty && r.Top >= vp.Top && r.Bottom <= vp.Bottom) return el;
        var w = root.BoundingRectangle;
        Mouse.MoveTo(new Point(w.Left + w.Width / 2, w.Top + w.Height / 3));
        Mouse.Scroll(r.IsEmpty || r.Top < vp.Top ? 2 : -2);          // above (or clipped to nothing): up; below: down
        Thread.Sleep(200);
        el = Find(root, id);
    }
    return el;
}

/// The on-screen menu item with this id (a closed menu's items are not taken).
AutomationElement? VisibleItem(string id) =>
    desktop.FindAllDescendants(cf => cf.ByAutomationId(id)).FirstOrDefault(e => !e.IsOffscreen && !e.BoundingRectangle.IsEmpty);

/// Opens a menu with a real click on its button and presses one item, as a person does: the item is clicked only once
/// it is on screen and its menu has finished opening (a click while it opens only hovers it). When nothing happened
/// (done() stays false), the item is pressed once more: in the menu still open, or the menu is opened again.
bool PickMenu(AutomationElement root, string buttonId, string itemId, Func<bool> done)
{
    for (int attempt = 0; attempt < 2; attempt++)
    {
        if (VisibleItem(itemId) == null) ById(root, buttonId)?.Click(true);
        var it = Wait(() => VisibleItem(itemId), 4);
        if (it == null) continue;
        Thread.Sleep(500);
        it.Click(true);
        if (WaitTrue(done, 3)) return true;
    }
    return false;
}

void Type(string text)
{
    Keyboard.Type(text);
    Thread.Sleep(300);
}

// ---------------------------------------------------------------- 1. the tray turtle shows THE Turtle window
var app = Start();
bool died = app.WaitForExit(4000);
var crash = Path.Combine(outDir, "crash.log");
Rec("app starts and stays running", !died, $"pid {app.Id}" + (died ? $", exit code 0x{app.ExitCode:X8}" : "")
    + (File.Exists(crash) ? ", crash.log: " + File.ReadAllText(crash).Replace("\r", "").Replace("\n", " / ") : ""));
var tray = Wait(OurTrayButton, 6);
string how = "on the taskbar";
if (tray == null && Promote())
{
    Thread.Sleep(2500);
    tray = Wait(OurTrayButton, 6);
    how = "kept on the taskbar with the Other system tray icons switch (as a person would)";
}
if (tray == null)
{
    var chevron = TrayButtons().FirstOrDefault(b => (b.Nm() ?? "").Contains("hidden icons", StringComparison.OrdinalIgnoreCase));
    if (chevron != null)
    {
        chevron.Click(true);
        Thread.Sleep(1500);
        tray = Wait(OurTrayButton, 6);
        how = "in the overflow (^) menu";
    }
}
var names = string.Join(" | ", TrayButtons().Select(b => b.Nm()).Where(n => !string.IsNullOrEmpty(n)).Take(30));
Rec("tray turtle: found by its name (\"Shelly: <mood>\")", tray != null, tray != null ? $"{how}: \"{tray.Nm()}\"" : $"tray buttons seen: {names}");
if (tray != null)
{
    Rec("tray turtle: its name says the mood", tray.Nm() == "Shelly: Needs you", $"\"{tray.Nm()}\"");
    var iconRect = tray.BoundingRectangle;
    tray.Click(true);                                       // a real click
    var win = Wait(() => TurtleWindow(app.Id), 8);
    bool next = false;
    if (win != null)
    {
        var w = win.BoundingRectangle;
        bool overlapX = w.Left <= iconRect.Right && w.Right >= iconRect.Left;
        bool above = w.Bottom <= iconRect.Top + 1;           // the taskbar is at the bottom on the runner
        bool below = w.Top >= iconRect.Bottom - 1;
        next = overlapX && (above || below);
    }
    Rec("tray turtle: a click shows the Turtle window next to it", win != null && next,
        $"window {(win == null ? "none" : win.BoundingRectangle.ToString())}, icon {iconRect}" + (win == null ? "; " + Diag(app) : "")
        + "; tray messages the app got: " + string.Join(",", Commands().Where(c => c[0] == "(tray)").Select(c => c[1])));
    if (win != null)
    {
        var handle = win.Properties.NativeWindowHandle.ValueOrDefault;
        // a second click while it is in front hides it (informational, as on the Mac: needs the window in front)
        tray.Click(true);
        bool hidden = WaitTrue(() => TurtleWindow(app.Id) == null, 4);
        Rec("tray turtle: a second click hides it", hidden, $"hidden {hidden}", critical: false);
        // one surface: a second start (--show) shows this same window, and no other
        var second = Start("--show");
        bool ended = second.WaitForExit(15000);
        var again = Wait(() => TurtleWindow(app.Id), 8);
        var windows = desktop.FindAllChildren(cf => cf.ByControlType(ControlType.Window)).Where(x => x.Nm() == "Shelly" && !x.IsOffscreen).ToArray();
        Rec("one surface: a second start shows the same window and ends", ended && again != null
            && again.Properties.NativeWindowHandle.ValueOrDefault == handle && windows.Length == 1,
            $"second start ended {ended} (code {(ended ? second.ExitCode : -1)}), same window {again?.Properties.NativeWindowHandle.ValueOrDefault == handle}, windows named Shelly {windows.Length}");
    }
}
else
{
    // no tray icon found: show the window the other way so the rest of the check still runs (the tray steps failed)
    Start("--show").WaitForExit(15000);
}

// ---------------------------------------------------------------- 2. the controls, by name
var tw = Wait(() => TurtleWindow(app.Id), 8);
if (tw == null)
{
    var d1 = Diag(app);
    Start("--show").WaitForExit(15000);           // the other way in: tells "click not received" from "window not shown"
    tw = Wait(() => TurtleWindow(app.Id), 8);
    Rec("diagnostic: the window after a second start (--show)", tw != null, $"before: {d1}; after: {Diag(app)}", critical: false);
}
Rec("Turtle window is on screen", tw != null, tw?.BoundingRectangle.ToString() ?? "none");
if (tw == null) { Finish(); return allOk ? 0 : 1; }
try { tw.SetForeground(); } catch (Exception) { }
Thread.Sleep(800);
Shot(tw, "window-light");

var expect = new (string id, string? name)[]
{
    ("turtle-name", "Shelly"), ("mood", "Needs you"),
    ("mesh", "Turtle mesh, 1 new message"), ("safety-alert-text", "2 safety alerts: A helper changed 40 files nobody asked for in the last day."),
    ("safety-alert-open", "Open Safety in Settings"), ("tabs", "Show"), ("tab-now", "Now"), ("tab-loops", "Loops"), ("tab-artifacts", "Artifacts (2)"),
    ("task-box", "What should Shelly do?"), ("repeat", "Repeat..."), ("send", "Send"), ("status-card", null),
    ("headline", "Step 2 of 3: write the scoring"), ("watch", "Watch"), ("stop-task", "Stop Task"),
    ("abandon-running", "Abandon"), ("decision-card", null), ("choice-green", "Green"), ("choice-blue", "Blue"),
    ("you-asked", null), ("request-r1", null), ("request-r2", null), ("abandon-r2", "Abandon task: write a haiku about tea"),
    ("open-t3", "Open summary.md"), ("results", null), ("result-t4", null), ("again-res-t4", "Try Again: tidy the downloads folder"), ("open-t5", "Open setup.exe"), ("open-t6", "Open report.pdf"),
    ("pause", "Pause"), ("folder", "Folder"), ("more", "More"),
};
foreach (var (id, name) in expect)
{
    var el = ById(tw, id);
    bool ok = el != null && (name == null || el.Nm() == name) && !el.IsOffscreen;
    Rec($"control {id}", ok, el == null ? "not found" : $"name \"{el.Nm()}\", {el.ControlType}, enabled {el.IsEnabled}");
}
// back to the top (the loop above scrolled down to reach the results), then measure the header row
{
    var wr = tw.BoundingRectangle;
    Mouse.MoveTo(new Point(wr.Left + wr.Width / 2, wr.Top + wr.Height / 3));
    for (int i = 0; i < 6; i++) { Mouse.Scroll(5); Thread.Sleep(100); }
    Thread.Sleep(400);
}
// owner 2026-12-27: no Snapshots or Safety buttons in the window (they live in Settings); one safety line, because the
// sample has open alerts: its sentence and Open, under the name and above Now · Loops · Artifacts
{
    var nameRect = Find(tw, "turtle-name")?.BoundingRectangle ?? Rectangle.Empty;
    var lineRect = Find(tw, "safety-line")?.BoundingRectangle ?? Rectangle.Empty;
    var tabsRect = Find(tw, "tabs")?.BoundingRectangle ?? Rectangle.Empty;
    bool noButtons = Find(tw, "snapshots") == null && Find(tw, "safety") == null && Find(tw, "snapshots-place") == null && Find(tw, "safety-place") == null;
    bool oneLine = tw.FindAllDescendants(cf => cf.ByAutomationId("safety-line")).Length == 1
        && tw.FindAllDescendants(cf => cf.ByAutomationId("safety-alert-open")).Length == 1 && Find(tw, "safety-line-run") == null;
    Rec("window: no Snapshots/Safety buttons; one safety line with Open, under the name and above the tabs (checks on time: no Run line)",
        noButtons && oneLine && !lineRect.IsEmpty && lineRect.Top >= nameRect.Bottom && lineRect.Bottom <= tabsRect.Top,
        $"no buttons {noButtons}, one line {oneLine}, name {nameRect}, line {lineRect}, tabs {tabsRect}");
}
var sendBtn = ById(tw, "send");
Rec("Send is off while the task box is empty", sendBtn != null && !sendBtn.IsEnabled, $"enabled {sendBtn?.IsEnabled}");

// ---------------------------------------------------------------- 3. what the buttons do
var box = ById(tw, "task-box");
if (box != null && sendBtn != null)
{
    box.Click(true);
    Type("write a limerick");
    bool on = WaitTrue(() => ById(tw, "send")?.IsEnabled == true, 3);
    ById(tw, "send")?.Click(true);
    bool sent = WaitRan(5, "turtle", "urgent", "write a limerick");
    var flash = Wait(() => ById(tw, "flash") is { } f && !f.IsOffscreen && f.Nm().Length > 0 ? f : null, 3);
    Rec("Send: types, sends `turtle urgent <words>`, empties the box, says so", on && sent && (ById(tw, "task-box")?.AsTextBox().Text ?? "x") == ""
        && (flash?.Nm() ?? "").StartsWith("Added.", StringComparison.Ordinal), $"send on {on}, recorded {sent}, flash \"{flash?.Nm()}\"");
    ById(tw, "task-box")?.Click(true);
    Type("plan a trip");
    Keyboard.Type(VirtualKeyShort.RETURN);
    Rec("Enter in the task box sends", WaitRan(5, "turtle", "urgent", "plan a trip"), "recorded `turtle urgent plan a trip`");
}

var pauseBtn = ById(tw, "pause");
if (pauseBtn != null)
{
    pauseBtn.Click(true);
    bool p1 = WaitRan(5, "turtle", "pause");
    bool resume = WaitTrue(() => ById(tw, "pause").Nm() == "Resume", 4);
    ById(tw, "pause")?.Click(true);
    bool p2 = WaitRan(5, "turtle", "resume");
    Rec("Pause runs `turtle pause`, becomes Resume, which runs `turtle resume`", p1 && resume && p2, $"pause {p1}, shows Resume {resume}, resume {p2}");
}

// Abandon: a question inside this same window; Cancel does nothing, Abandon Task abandons
var ab = ById(tw, "abandon-r2");
if (ab != null)
{
    ab.Click(true);
    AutomationElement? Question() => tw.FindFirstDescendant(cf => cf.ByName("Abandon this task?"));
    AutomationElement? DlgButton(string name) => tw.FindFirstDescendant(cf => cf.ByName(name).And(cf.ByControlType(ControlType.Button)));
    var dlg = Wait(Question, 6);
    var cancel = dlg != null ? Wait(() => DlgButton("Cancel"), 3) : null;
    Rec("Abandon asks first, inside the Turtle window", dlg != null && cancel != null && TurtleWindow(app.Id) != null, $"question {dlg != null}, Cancel {cancel != null}");
    if (dlg != null) { Thread.Sleep(600); Shot(tw, "abandon-question"); }
    cancel?.Click(true);
    bool closed = WaitTrue(() => Question() == null, 4);
    Rec("Abandon > Cancel closes the question and abandons nothing", closed && !Commands().Any(c => c.Length > 1 && c[1] == "abandon"),
        $"question closed {closed}, no `turtle abandon` recorded {!Commands().Any(c => c.Length > 1 && c[1] == "abandon")}");
    Thread.Sleep(800);
    // the first question fades out for a moment after Cancel; a click in that moment is taken by it (a person who
    // clicks again sees nothing happen and clicks once more: so does the check, once)
    ById(tw, "abandon-r2")?.Click(true);
    var again = Wait(Question, 3);
    if (again == null) { Thread.Sleep(800); ById(tw, "abandon-r2")?.Click(true); again = Wait(Question, 6); }
    var go = again != null ? Wait(() => DlgButton("Abandon Task"), 3) : null;
    Thread.Sleep(600);                                  // the question fades in; a click during that is lost
    var goRect = go?.BoundingRectangle ?? Rectangle.Empty;
    bool onScreen = go != null && !go.IsOffscreen && goRect.Width > 0 && goRect.Height > 0 && tw.BoundingRectangle.Contains(goRect);
    go?.Click(true);
    bool closedAfter = WaitTrue(() => Question() == null, 4);
    bool done = WaitRan(5, "turtle", "abandon", "r2", "--reason=you abandoned it");
    bool resumeShown = Wait(() => ById(tw, "resume-r2"), 4) != null;
    Rec("Abandon Task (a click on the visible button) runs `turtle abandon r2 --reason=...`, closes the question; the row offers Resume",
        onScreen && done && closedAfter && resumeShown,
        $"question again {again != null}, Abandon Task at {goRect} inside the window {onScreen}, recorded {done}, closed {closedAfter}, Resume {resumeShown}");
}

// Open never runs a program a task made, and never touches another computer's path (review W6a r1 B1/M2)
ById(tw, "open-t5")?.Click(true);
Rec("Open on a program file shows it in File Explorer instead (never runs it)",
    WaitRan(5, "(app)", "reveal", @"C:\Users\sample\Turtle\site\setup.exe") && !Ran("(app)", "open", @"C:\Users\sample\Turtle\site\setup.exe"), "recorded reveal");
ById(tw, "open-t6")?.Click(true);
Rec("Open on another computer's path is refused (no network access, no login sent)",
    WaitRan(5, "(app)", "refuse", @"\\fileserver\share\report.pdf"), "recorded refuse");
const string refusal = "That file is on another computer; Turtle only opens files on this PC.";
var said = Wait(() => tw.FindFirstDescendant(cf => cf.ByName(refusal)) is { IsOffscreen: false } t ? t : null, 4);
var bar = Find(tw, "not-yet");
Thread.Sleep(400);
Shot(tw, "refusal");
Rec("the refusal is said in the window, in sight", said != null,
    $"text {(said == null ? "not found on screen" : said.BoundingRectangle.ToString())}; notice bar {(bar == null ? "not in the tree" : $"{bar.ControlType} offscreen {bar.IsOffscreen} {bar.BoundingRectangle}")}");

var green = ById(tw, "choice-green");
if (green != null)
{
    green.Click(true);
    Rec("a decision button answers it", WaitRan(5, "decide", "walls/root-to-owner/colour.json", "--option", "green"), "recorded `decide <path> --option green`");
}

var openT3 = ById(tw, "open-t3");
if (openT3 != null)
{
    openT3.Click(true);
    Rec("Open on a result opens its file (recorded, never run in the check)",
        WaitRan(5, "(app)", "open", @"C:\Users\sample\Turtle\notes\summary.md"), "recorded");
}

// W025 (Mac 0.2.4-test.6): What happened for a task in Results (sample_story answers `turtle story <id> --json`): how it
// ended, why, its steps; Try Again, Copy details, Save logs for support (a zip in Downloads, shown in File Explorer)
{
    var link = InView(tw, "story-t4");
    Rec("What happened: every task in Results has the link, named for its task",
        link != null && link.Nm() == "What happened: Tidy downloads" && Find(tw, "story-t5") != null, $"link \"{link?.Nm()}\"");
    link?.Click(true);
    var sd = Wait(() => Find(tw, "story-dialog"), 6);
    var ended = sd == null ? null : Wait(() => sd.FindFirstDescendant(cf => cf.ByAutomationId("story-ended")), 5);
    Rec("What happened: the link opens it with one `turtle story t4 --json`: how it ended, why, its steps, Try Again / Copy details / Save logs",
        sd != null && WaitRan(3, "turtle", "story", "t4", "--json") && ended?.Nm() == "Did not finish · 8 min"
        && sd.FindFirstDescendant(cf => cf.ByAutomationId("story-why")) != null && sd.FindFirstDescendant(cf => cf.ByAutomationId("story-steps")) != null
        && sd.FindFirstDescendant(cf => cf.ByAutomationId("story-try-again")) != null && sd.FindFirstDescendant(cf => cf.ByAutomationId("story-copy")) != null
        && sd.FindFirstDescendant(cf => cf.ByAutomationId("story-save-logs")) != null,
        sd == null ? "no What happened dialog: " + Diag(app) : $"ended \"{ended?.Nm()}\"");
    if (sd != null)
    {
        Thread.Sleep(400);
        Shot(tw, "story");
        sd.FindFirstDescendant(cf => cf.ByAutomationId("story-copy"))?.Click(true);
        var copied = Wait(() => sd.FindFirstDescendant(cf => cf.ByAutomationId("story-note")) is { } n && n.Nm().StartsWith("Copied.", StringComparison.Ordinal) ? n : null, 4);
        Rec("What happened: Copy details copies and says so", copied != null && WaitRan(3, "(app)", "copy", "story"), $"note \"{copied?.Nm()}\"");
        sd.FindFirstDescendant(cf => cf.ByAutomationId("story-save-logs"))?.Click(true);
        bool bundled = WaitTrue(() => Commands().Any(c => c.Length == 5 && c[0] == "turtle" && c[1] == "support-bundle" && c[2] == "--json" && c[3] == "--app-version"), 6);
        bool shown = WaitRan(5, "(app)", "reveal", @"C:\Users\sample\Downloads\Coherent-Turtle-support.zip");
        var saved = Wait(() => sd.FindFirstDescendant(cf => cf.ByAutomationId("story-note")) is { } n && n.Nm().StartsWith("Saved ", StringComparison.Ordinal) ? n : null, 4);
        Rec("What happened: Save logs for support runs one `turtle support-bundle`, says where the zip is and shows it in File Explorer",
            bundled && shown && saved?.Nm() == "Saved Coherent-Turtle-support.zip in Downloads. Send it to whoever helps you.",
            $"ran {bundled}, revealed {shown}, note \"{saved?.Nm()}\"");
        DialogButton(sd, "Close")?.Click(true);
        Rec("What happened: Close closes it", WaitTrue(() => Find(tw, "story-dialog") == null, 4), "");
    }
    if (Find(tw, "story-dialog") != null) { Keyboard.Type(VirtualKeyShort.ESCAPE); Thread.Sleep(600); }
}

// the safety line's Open: Settings opens scrolled to Safety (owner 2026-12-27), with the alerts; the window keeps its tabs
Shot(tw, "window-safety-alert-line");
ById(tw, "safety-alert-open")?.Click(true);
{
    var swA = Wait(SettingsWin, 6);
    bool atSafety = swA != null && WaitTrue(() => Find(swA, "settings-section-safety") is { IsOffscreen: false }
                                                   && Find(swA, "safety-place") != null, 5);
    bool alerts = swA != null && Wait(() => Find(swA, "alert-a5"), 5) != null;
    Rec("window: the safety line's Open opens Settings at Safety (in sight, not scrolled to by the check), with every alert",
        atSafety && alerts && WaitRan(3, "turtle", "immune", "app-state") && ById(tw, "tab-now") is { IsOffscreen: false },
        swA == null ? "no Settings window: " + Diag(app) : $"Safety in sight {atSafety}, alerts {alerts}");
    if (swA != null)
    {
        Thread.Sleep(400);
        Shot(swA, "settings-safety");
        swA.AsWindow().Close();
        Rec("Settings: closing hides it (after Open)", WaitTrue(() => SettingsWin() == null, 4), "");
    }
}
// ---------------------------------------------------------------- W7: the mesh (sample_mesh: Bob linked with 1 unread
// message; Ann on an older Turtle that reads no messages; Dee still waiting). Owner 2026-12-27: Message... right in the
// main window's mesh menu, unread as a badge on the Mesh button and on that connection.
{
    var mb = ById(tw, "mesh");
    var badge = Find(tw, "mesh-badge");
    Rec("Mesh: the Mesh button shows the unread count as a badge (and says it to a screen reader)",
        mb != null && mb.Nm() == "Turtle mesh, 1 new message" && badge is { IsOffscreen: false } && badge.Nm() == "1 new message",
        $"button \"{mb?.Nm()}\", badge \"{badge?.Nm()}\"");
    mb?.Click(true);
    var menu = Wait(() => VisibleItem("mesh-menu"), 5);
    Rec("Mesh: the Mesh button opens the mesh menu", menu != null, menu == null ? Diag(app) : "");
    var ping = Wait(() => VisibleItem("mesh-ping-l-bob"), 3);
    var msg = VisibleItem("mesh-message-l-bob");
    bool annPing = VisibleItem("mesh-ping-l-ann") != null, annNoMsg = VisibleItem("mesh-message-l-ann") == null;
    bool deeNone = VisibleItem("mesh-link-l-dee") != null && VisibleItem("mesh-ping-l-dee") == null && VisibleItem("mesh-message-l-dee") == null;
    var unread = VisibleItem("mesh-unread-l-bob");
    Rec("Mesh: a live connection that reads messages shows Ping and Message... in the menu (an older Turtle: Ping only; still waiting: neither); its unread count is on its entry",
        ping != null && msg != null && msg.Nm() == "Message Bob, 1 new message" && annPing && annNoMsg && deeNone && unread?.Nm() == "1 new message",
        $"Bob ping {ping != null}, message \"{msg?.Nm()}\", Ann ping {annPing} no message {annNoMsg}, Dee neither {deeNone}, unread \"{unread?.Nm()}\"");
    if (menu != null) { Thread.Sleep(300); Shot(tw, "mesh-menu"); }
    ping?.Click(true);
    Rec("Mesh: Ping runs `mesh ping l-bob`", WaitRan(5, "mesh", "ping", "l-bob", "--json"), "");
    // the menu is drawn again after the ping (its status was read again): take Message... from it, opening it again if it closed
    var msg2 = Wait(() => VisibleItem("mesh-message-l-bob"), 3);
    if (msg2 == null) { ById(tw, "mesh")?.Click(true); msg2 = Wait(() => VisibleItem("mesh-message-l-bob"), 4); }
    Thread.Sleep(500);
    msg2?.Click(true);
    var md = Wait(() => DialogNamed("Messages with Bob"), 5);
    var their = md == null ? null : Wait(() => md.FindFirstDescendant(cf => cf.ByAutomationId("mesh-msg-1")), 4);
    Rec("Mesh: Message... opens the message view: the history, what they wrote shown cleaned (`mesh messages l-bob`)",
        md != null && their?.Nm() == "Yes, it has a browser and a 64K model." && Ran("mesh", "messages", "l-bob", "--json"),
        md == null ? "no message view: " + Diag(app) : $"their message \"{their?.Nm()}\"");
    if (md != null)
    {
        Thread.Sleep(400);
        Shot(tw, "mesh-messages");
        md.FindFirstDescendant(cf => cf.ByAutomationId("mesh-message-box"))?.Click(true);
        Type("See you at 5");
        md.FindFirstDescendant(cf => cf.ByAutomationId("mesh-message-send"))?.Click(true);
        bool sent = WaitRan(5, "mesh", "message", "l-bob", "--text", "See you at 5", "--json");
        var mine = Wait(() => md.FindFirstDescendant(cf => cf.ByAutomationId("mesh-msg-2")), 4);
        Rec("Mesh: Send in the message view runs `mesh message l-bob --text <words>`; the message shows in the history",
            sent && mine?.Nm() == "See you at 5", $"sent {sent}, shown \"{mine?.Nm()}\"");
        DialogButton(md, "Done")?.Click(true);
    }
    NoDialogLeft("Messages with Bob");
    bool gone = WaitTrue(() => ById(tw, "mesh")?.Nm() == "Turtle mesh" && Find(tw, "mesh-badge") == null, 5);
    Rec("Mesh: once the messages are read the badge goes", gone, $"button \"{ById(tw, "mesh")?.Nm()}\"");
    Thread.Sleep(800);
}
ById(tw, "tab-artifacts")?.Click(true);
bool art = Wait(() => ById(tw, "artifacts-place"), 4) != null;
bool seen = WaitTrue(() => ById(tw, "tab-artifacts").Nm() == "Artifacts", 3);
Rec("Artifacts tab: its place; the new count clears once opened", art && seen, $"place {art}, name \"{ById(tw, "tab-artifacts")?.Nm()}\"");
// Artifacts cards (W6b-2a): open own items by the allowlist, received/safe-mode items kept apart, Remove, Delete, filter
var c1 = Wait(() => ById(tw, "artifact-a1"), 5);
Rec("Artifacts: each card says its title and facts (a screen reader reads it as one button)",
    c1 != null && (c1.Nm() ?? "").StartsWith("Sunset over the lake. Picture · 2.4 MB", StringComparison.Ordinal), $"\"{c1?.Nm()}\"");
var a5card = ById(tw, "artifact-a5");
Rec("Artifacts: a received card says who shared it, with hidden direction marks removed", (a5card?.Nm() ?? "").Contains("Shared by Ana") && !(a5card?.Nm() ?? "").Contains("\u202e"),
    $"\"{a5card?.Nm()}\"");
Rec("Artifacts: Share is on a card, and off with its reason for a safe-mode item", ById(tw, "share-a1") is { IsEnabled: true } && ById(tw, "share-a6") is { IsEnabled: false }, "");

// W7: Share on a card opens the Share view: a turtle that can receive is chosen, what leaves is said (hidden details
// removed), Send runs `mesh share send` with what was shown (--seen) and the note; Artifacts says "Sharing with Bob"
ById(tw, "share-a1")?.Click(true);
{
    var sd = Wait(() => DialogNamed("Share Sunset over the lake"), 5);
    var file = sd == null ? null : Wait(() => sd.FindFirstDescendant(cf => cf.ByAutomationId("share-file")), 5);
    var removedEl = sd?.FindFirstDescendant(cf => cf.ByAutomationId("share-removed"));
    var shareSendOn = sd == null ? null : Wait(() => DialogButton(sd, "Send") is { IsEnabled: true } b ? b : null, 4);
    Rec("Artifacts: Share opens the Share view: Bob chosen, what leaves your PC and the hidden details removed (`mesh share prepare a1`)",
        sd != null && file?.Nm() == "sunset.png · 2.4 MB" && removedEl?.Nm() == "Hidden details removed: location, camera" && shareSendOn != null
        && Ran("mesh", "share", "prepare", "a1", "--json") && sd.FindFirstDescendant(cf => cf.ByAutomationId("share-to")) != null,
        sd == null ? "no Share view: " + Diag(app) : $"file \"{file?.Nm()}\", removed \"{removedEl?.Nm()}\", Send on {shareSendOn != null}");
    if (sd != null)
    {
        Thread.Sleep(300);
        Shot(tw, "share-view");
        sd.FindFirstDescendant(cf => cf.ByAutomationId("share-note"))?.Click(true);
        Type("for the weekend");
        Thread.Sleep(300);
        DialogButton(sd, "Send")?.Click(true);
        bool sentShare = WaitRan(5, "mesh", "share", "send", "a1", "--to", "l-bob", "--seen", "h1", "--note", "for the weekend", "--json");
        bool closedShare = WaitTrue(() => DialogNamed("Share Sunset over the lake") == null, 4);
        bool sharingSaid = WaitTrue(() => Find(tw, "artifacts-flash")?.Nm() == "Sharing with Bob", 4);
        Rec("Artifacts: Send in the Share view runs `mesh share send a1 --to l-bob --seen h1 --note ...`, closes it and says Sharing with Bob",
            sentShare && closedShare && sharingSaid, $"sent {sentShare}, closed {closedShare}, said {sharingSaid}");
    }
    NoDialogLeft("Share Sunset over the lake");
    Thread.Sleep(800);
}
if (TurtleWindow(app.Id) is { } aw) Shot(aw, "artifacts");
// owner 2026-12-27: All / Mine / Shared with me is one small menu at the top left (no second row of tabs); calm cards
{
    var flt = InView(tw, "artifact-filter");
    var addR = InView(tw, "add-artifact")?.BoundingRectangle ?? Rectangle.Empty;
    var fR = Find(tw, "artifact-filter")?.BoundingRectangle ?? Rectangle.Empty;
    bool oneMenu = flt != null && flt.Nm() == "Show artifacts: All" && flt.ControlType != ControlType.Tab
        && Find(tw, "filter-all") == null && Find(tw, "filter-mine") == null && Find(tw, "filter-shared") == null;
    bool sameRow = !fR.IsEmpty && !addR.IsEmpty && Math.Abs((fR.Top + fR.Bottom) / 2 - (addR.Top + addR.Bottom) / 2) < 6 && fR.Right < addR.Left;
    Rec("Artifacts: All / Mine / Shared with me is one small menu at the left of Add a file... (its choices only when opened)",
        oneMenu && sameRow, $"filter \"{flt?.Nm()}\" {flt?.ControlType} {fR}, Add {addR}");
    var heights = new[] { "card-a1", "card-a2", "card-a3", "card-a4" }.Select(id => InView(tw, id)?.BoundingRectangle.Height ?? 0).ToArray();
    Rec("Artifacts: the cards share one height", heights.All(h => h > 0 && Math.Abs(h - heights[0]) <= 2), string.Join(", ", heights), critical: false);
}
ById(tw, "artifact-a3")?.Click(true);
Rec("Artifacts: a program file is shown in File Explorer, never run", WaitRan(4, "(app)", "reveal", @"C:\turtle-sample\out\setup.exe"), "");

// a menu item clicked while its menu is still opening takes the hover, not the click: wait, and click again if open
AutomationElement? MenuPick(string moreId, string itemId, string? opensDialog = null)
{
    ById(tw, moreId)?.Click(true);
    var item = Wait(() => desktop.FindFirstDescendant(cf => cf.ByAutomationId(itemId)), 4);
    if (item == null) return null;
    Thread.Sleep(500);
    int before = Commands().Count;
    item.Click(true);
    Thread.Sleep(900);
    // again only when the first click did nothing (no command, no question) and the menu is still fully there: a
    // second click on a menu that is fading out could land on the card under it (review r2 N6)
    if (Commands().Count == before && (opensDialog == null || DialogNamed(opensDialog) == null)
        && desktop.FindFirstDescendant(cf => cf.ByAutomationId(itemId)) is { IsOffscreen: false } still)
        still.Click(true);
    return item;
}
AutomationElement? DialogNamed(string name) => tw.FindFirstDescendant(cf => cf.ByName(name).And(cf.ByControlType(ControlType.Window)))
    ?? tw.FindFirstDescendant(cf => cf.ByName(name));
AutomationElement? DialogButton(AutomationElement d, string name) => d.FindFirstDescendant(cf => cf.ByName(name).And(cf.ByControlType(ControlType.Button)));
// a question left open blocks every later click in the window: close it (Escape) so one miss stays one failed step
void NoDialogLeft(string name)
{
    for (int k = 0; k < 3 && DialogNamed(name) != null; k++) { Keyboard.Type(VirtualKeyShort.ESCAPE); Thread.Sleep(600); }
}

var openApp = MenuPick("more-a2", "act-open-a2");
Rec("Artifacts: More > Open App on an app starts it at its address", WaitRan(4, "(app)", "app", "http://127.0.0.1:8123/"), $"menu item {openApp != null}");
ById(tw, "artifact-a5")?.Click(true);
var det = Wait(() => DialogNamed("Details: Holiday photo"), 5);
var noteEl = det == null ? null : Wait(() => det.FindFirstDescendant(cf => cf.ByAutomationId("artifact-note")), 3);
Rec("Artifacts: a click on a received card shows Details (never opens it); the note is one clean line; the sender's key is shown",
    det != null && noteEl != null && noteEl.Nm() == "for the album enjoy" && det.FindFirstDescendant(cf => cf.ByAutomationId("artifact-fingerprint")) != null
    && !Commands().Any(c => c.Length > 2 && c[0] == "(app)" && c[2].Contains("photo.png")),
    $"dialog {det != null}, note \"{noteEl?.Nm()}\"");
if (det != null) { Thread.Sleep(400); Shot(tw, "artifact-details"); DialogButton(det, "Close")?.Click(true); }
NoDialogLeft("Details: Holiday photo");
Thread.Sleep(800);
MenuPick("more-a5", "act-delete-a5", "Delete Holiday photo?");
var delQ = Wait(() => DialogNamed("Delete Holiday photo?"), 5);
if (delQ != null) DialogButton(delQ, "Cancel")?.Click(true);
bool closedQ = WaitTrue(() => DialogNamed("Delete Holiday photo?") == null, 4);
NoDialogLeft("Delete Holiday photo?");
bool keptA5 = !Commands().Any(c => c.Length > 2 && c[1] == "received");
Thread.Sleep(1200);                                       // a dialog takes clicks for a moment after Cancel (W6a)
MenuPick("more-a5", "act-delete-a5", "Delete Holiday photo?");
var delQ2 = Wait(() => DialogNamed("Delete Holiday photo?"), 5);
if (delQ2 != null) { Thread.Sleep(400); DialogButton(delQ2, "Delete")?.Click(true); }
bool deleted = WaitRan(5, "turtle", "received", "delete", "a5", "--json");
NoDialogLeft("Delete Holiday photo?");
Rec("Artifacts: Delete on a received item asks first; Cancel keeps it; Delete runs `received delete a5`",
    delQ != null && closedQ && keptA5 && delQ2 != null && deleted && WaitTrue(() => ById(tw, "artifact-a5") == null, 4),
    $"question {delQ != null}, closed {closedQ}, cancel kept it {keptA5}, asked again {delQ2 != null}, deleted {deleted}");
ById(tw, "more-a4")?.Click(true);
var rem = Wait(() => desktop.FindFirstDescendant(cf => cf.ByAutomationId("act-remove-a4")), 4);
bool noOpen = rem != null && desktop.FindFirstDescendant(cf => cf.ByAutomationId("act-open-a4")) == null
    && desktop.FindFirstDescendant(cf => cf.ByAutomationId("act-reveal-a4")) == null;
Thread.Sleep(500);
rem?.Click(true);
Rec("Artifacts: a missing item can only be removed (`artifacts demote a4`)", noOpen && WaitRan(5, "turtle", "artifacts", "demote", "a4", "--json"),
    $"Remove only {noOpen}");
ById(tw, "artifact-a6")?.Click(true);
bool heldSaid = WaitTrue(() => tw.FindFirstDescendant(cf => cf.ByName("Made in safe mode: it opens only after you clear safe mode.")) is { IsOffscreen: false }, 4);
Rec("Artifacts: a safe-mode card says why it does not open, and opens nothing", heldSaid && !Commands().Any(c => c.Length > 2 && c[0] == "(app)" && c[2].Contains("notes.md")), "");
PickMenu(tw, "artifact-filter", "filter-shared", () => Ran("turtle", "artifacts", "--json", "--limit", "21", "--which", "shared"));
Rec("Artifacts: the menu's Shared with me reads `--which shared`; the menu says what it shows",
    WaitRan(5, "turtle", "artifacts", "--json", "--limit", "21", "--which", "shared")
    && WaitTrue(() => ById(tw, "artifacts-empty") != null, 4) && WaitTrue(() => Find(tw, "artifact-filter").Nm() == "Show artifacts: Shared with me", 3),
    $"\"{Find(tw, "artifact-filter").Nm()}\"");
// W7: Shared with me also lists what another turtle wants to share (`mesh share list`); Accept runs `mesh share accept`
{
    var card = Wait(() => ById(tw, "share-in-l-bob:i3"), 5);
    Rec("Artifacts: Shared with me shows what Bob wants to share, with Accept and Decline",
        card?.Nm() == "Bob wants to share Garden plan.pdf (512.0 KB)" && ById(tw, "share-decline-l-bob:i3") != null && WaitRan(3, "mesh", "share", "list", "--json"),
        $"\"{card?.Nm()}\"");
    ById(tw, "share-accept-l-bob:i3")?.Click(true);
    Rec("Artifacts: Accept runs `mesh share accept l-bob:i3`", WaitRan(5, "mesh", "share", "accept", "l-bob:i3", "--json"), "");
}
int beforeAll = Commands().Count;
PickMenu(tw, "artifact-filter", "filter-all", () => Commands().Skip(beforeAll).Any(c => c.SequenceEqual(new[] { "turtle", "artifacts", "--json", "--limit", "21" })));
Rec("Artifacts: the menu's All shows every artifact again", WaitTrue(() => Find(tw, "artifact-filter").Nm() == "Show artifacts: All", 4)
    && Wait(() => ById(tw, "artifact-a1"), 5) != null, $"\"{Find(tw, "artifact-filter").Nm()}\"");
// Add a file...: Windows' own file picker; a program is refused in plain words
ById(tw, "add-artifact")?.Click(true);
// the picker is a dialog owned by the Turtle window: UI Automation lists it under that window, not on the desktop
AutomationElement? Picker() => tw.FindFirstChild(cf => cf.ByClassName("#32770"))
    ?? desktop.FindFirstDescendant(cf => cf.ByClassName("#32770").And(cf.ByProcessId(app.Id)));
var picker = Wait(Picker, 8);
if (picker != null)
{
    var fileBox = Wait(() => picker.FindFirstDescendant(cf => cf.ByAutomationId("1148")), 3);
    fileBox?.Focus();
    Thread.Sleep(300);
    Type(@"C:\Windows\notepad.exe");
    Keyboard.Type(VirtualKeyShort.ENTER);
}
bool refused = WaitTrue(() => ById(tw, "artifacts-note")?.Nm() == "That file wasn't added: A program can't be an artifact", 8);
// a picker left open blocks the window (modal): close it so one miss stays one failed step
for (int k = 0; k < 3 && Picker() is { } left; k++) { left.Focus(); Keyboard.Type(VirtualKeyShort.ESCAPE); Thread.Sleep(800); }
Rec("Artifacts: Add a file... opens Windows' file picker; a program is refused in plain words",
    picker != null && refused && Ran("turtle", "artifacts", "promote", @"C:\Windows\notepad.exe", "--json"),
    $"picker {picker != null}, refused {refused}", critical: false);
ById(tw, "tab-loops")?.Click(true);
Rec("Loops tab: its place", Wait(() => ById(tw, "loops-place"), 4) != null, "");
ById(tw, "tab-now")?.Click(true);
Rec("Now tab: back to the task box", Wait(() => ById(tw, "task-box") is { IsOffscreen: false } b ? b : null, 4) != null, "");

// Repeat: a loop from the task box
ById(tw, "task-box")?.Click(true);
Type("check the news");
ById(tw, "repeat")?.Click(true);
var every15 = Wait(() => desktop.FindFirstDescendant(cf => cf.ByAutomationId("repeat-every15")), 4);
every15?.Click(true);
Rec("Repeat > Every 15 minutes makes a loop", WaitRan(5, "turtle", "loops", "add", "--every=15m", "--", "check the news"), $"menu item {every15 != null}");

// Loops tab (W6b): rows, the on switch, Run Now, Edit, New Loop, Delete with its question, Repeat at a time of day
ById(tw, "tab-loops")?.Click(true);
bool rows = Wait(() => ById(tw, "loop-L1") is { } a && ById(tw, "loop-L2") is { } b ? a : null, 5) != null;
var l2 = ById(tw, "loop-L2");
Rec("Loops: each loop is a row that says its schedule, next and last run",
    rows && (l2?.Nm() ?? "").StartsWith("check the BTC price", StringComparison.Ordinal) && (l2?.Nm() ?? "").Contains("Last: did not finish"),
    $"rows {rows}, L2 \"{l2?.Nm()}\"");
Rec("Loops: a run that did not finish shows why, with Show Details", ById(tw, "details-loop-L2") != null, "");
if (TurtleWindow(app.Id) is { } lw) Shot(lw, "loops");
ById(tw, "loop-on-L2")?.Click(true);
Rec("Loops: the switch turns a loop off (`loops edit L2 --off`)", WaitRan(5, "turtle", "loops", "edit", "L2", "--off"), "");
ById(tw, "loop-run-L1")?.Click(true);
bool ranNow = WaitRan(5, "turtle", "loops", "run-now", "L1");
Rec("Loops: Run Now runs it once and says so", ranNow && WaitTrue(() => ById(tw, "loops-flash")?.Nm() == "Started. Shelly does it next.", 4),
    $"flash \"{ById(tw, "loops-flash")?.Nm()}\"");
ById(tw, "loop-edit-L1")?.Click(true);
var editor = Wait(() => ById(tw, "loop-editor"), 4);
var nameBox = ById(tw, "loop-name");
Rec("Loops: Edit opens the form with the loop's values", editor != null && nameBox?.AsTextBox().Text == "Morning notes"
    && ById(tw, "loop-time") is { IsOffscreen: false }, $"form {editor != null}, name \"{nameBox?.AsTextBox().Text}\"");
ById(tw, "loop-repeat")?.Click(true);
var e30 = Wait(() => desktop.FindFirstDescendant(cf => cf.ByAutomationId("loop-repeat-every30")), 4);
e30?.Click(true);
bool timeHidden = WaitTrue(() => ById(tw, "loop-time") is null or { IsOffscreen: true }, 3);
ById(tw, "loop-save")?.Click(true);
Rec("Loops: Save sends only what changed (`loops edit L1 --every=30m`) and closes the form",
    WaitRan(5, "turtle", "loops", "edit", "L1", "--every=30m") && WaitTrue(() => ById(tw, "loop-editor") == null, 4),
    $"menu item {e30 != null}, time hidden for a non-daily choice {timeHidden}");
ById(tw, "new-loop")?.Click(true);
var nt = Wait(() => ById(tw, "loop-task"), 4);
bool saveOffEmpty = ById(tw, "loop-save") is { IsEnabled: false };
nt?.Click(true);
Type("water the plants");
bool saveOn = WaitTrue(() => ById(tw, "loop-save") is { IsEnabled: true }, 3);
ById(tw, "loop-save")?.Click(true);
Rec("Loops: New Loop (off while empty) makes one with one `loops add` call",
    saveOffEmpty && saveOn && WaitRan(5, "turtle", "loops", "add", "--every=hourly", "--", "water the plants"),
    $"off while empty {saveOffEmpty}, on after typing {saveOn}, form {nt != null}; {Diag(app)}");
ById(tw, "loop-delete-L2")?.Click(true);
var q = Wait(() => ById(tw, "loop-delete-yes-L2"), 4);
ById(tw, "loop-delete-cancel-L2")?.Click(true);
bool kept = WaitTrue(() => ById(tw, "loop-delete-yes-L2") == null, 3) && !Commands().Any(c => c.Length > 2 && c[2] == "remove");
ById(tw, "loop-delete-L2")?.Click(true);
Wait(() => ById(tw, "loop-delete-yes-L2"), 4)?.Click(true);
Rec("Loops: Delete asks first; Cancel keeps it; Delete runs `loops remove L2` and the row goes",
    q != null && kept && WaitRan(5, "turtle", "loops", "remove", "L2") && WaitTrue(() => ById(tw, "loop-L2") == null, 4),
    $"question {q != null}, cancel kept it {kept}");
ById(tw, "tab-now")?.Click(true);
Wait(() => ById(tw, "task-box") is { IsOffscreen: false } b ? b : null, 4)?.Click(true);
Type("send me the weather");
ById(tw, "repeat")?.Click(true);
// a menu item found while the menu is still opening takes the hover but not the click (run 51970570937): wait for
// the menu to settle, and click once more if the menu is still open
var daily = Wait(() => desktop.FindFirstDescendant(cf => cf.ByAutomationId("repeat-daily")), 4);
Thread.Sleep(500);
daily?.Click(true);
if (!WaitTrue(() => ById(tw, "loop-editor") is { IsOffscreen: false }, 2)
    && desktop.FindFirstDescendant(cf => cf.ByAutomationId("repeat-daily")) is { IsOffscreen: false } again1)
    again1.Click(true);
var dform = Wait(() => ById(tw, "loop-editor") is { IsOffscreen: false } f ? f : null, 4);
bool carried = ById(tw, "loop-task")?.AsTextBox().Text == "send me the weather" && ById(tw, "loop-time") is { IsOffscreen: false };
if (TurtleWindow(app.Id) is { } fw) Shot(fw, "loop-form");
ById(tw, "loop-cancel")?.Click(true);
ById(tw, "tab-now")?.Click(true);
bool back = WaitTrue(() => ById(tw, "task-box")?.AsTextBox().Text == "send me the weather", 4);
Rec("Repeat > Every day at... opens the New Loop form with the task and a time; Cancel puts the task back",
    dform != null && carried && back && !Commands().Any(c => c.Length > 3 && c[2] == "add" && c[^1] == "send me the weather"),
    $"form {dform != null}, task and time {carried}, back in the box {back}");
ById(tw, "task-box")?.Click(true);
Keyboard.TypeSimultaneously(VirtualKeyShort.CONTROL, VirtualKeyShort.KEY_A);
Keyboard.Type(VirtualKeyShort.DELETE);

Rec("the app still runs and answers after the Loops steps", !app.HasExited && TurtleWindow(app.Id) != null && ById(tw, "more") != null, Diag(app));

// Watch (W6b): its own window with the running task, step by step; Abandon asks inside Watch; Stop Task stops it
ById(tw, "watch")?.Click(true);
AutomationElement? WatchWin() => desktop.FindAllChildren(cf => cf.ByProcessId(app.Id).And(cf.ByControlType(ControlType.Window)))
    .FirstOrDefault(w => w.Nm() == "Watch Shelly" && !w.IsOffscreen);
var ww = Wait(WatchWin, 6);
var wt = ww == null ? null : Wait(() => ById(ww, "watch-title") is { } t && t.Nm() == "Make a snake game" ? t : null, 6);
var wm = ww == null ? null : ById(ww, "watch-model");
Rec("Watch opens its own window: the task, what the model is doing, the steps", ww != null && wt != null
    && (wm?.Nm() ?? "").StartsWith("Writing · 21 tokens a second", StringComparison.Ordinal) && ById(ww!, "watch-steps") != null,
    $"window {ww != null}, title \"{(ww == null ? null : ById(ww, "watch-title")?.Nm())}\", model \"{wm?.Nm()}\", reads `turtle live` {Ran("turtle", "live")}");
if (ww != null)
{
    var tech = ById(ww, "watch-technical");
    bool cmdHidden = ww.FindFirstDescendant(cf => cf.ByName("python3 -m http.server 8123")) == null;
    tech?.Click(true);
    bool cmdShown = WaitTrue(() => ww.FindFirstDescendant(cf => cf.ByName("python3 -m http.server 8123")) != null, 4);
    Rec("Watch: commands stay behind Show Technical Steps", tech != null && cmdHidden && cmdShown, $"hidden first {cmdHidden}, shown after {cmdShown}");
    Shot(ww, "watch");
    ById(ww, "watch-abandon")?.Click(true);
    var wq = Wait(() => ww.FindFirstDescendant(cf => cf.ByAutomationId("abandon-dialog")) ?? ww.FindFirstDescendant(cf => cf.ByName("Abandon this task?")), 5);
    var wcancel = wq == null ? null : Wait(() => ww.FindFirstDescendant(cf => cf.ByName("Cancel").And(cf.ByControlType(ControlType.Button))), 3);
    wcancel?.Click(true);
    Rec("Watch: Abandon Task asks inside Watch; Cancel abandons nothing", wq != null && wcancel != null
        && !Commands().Any(c => c.Length > 2 && c[1] == "abandon" && c[2] == "r1"), $"question {wq != null}");
    ById(ww, "watch-stop")?.Click(true);
    bool stopped = WaitRan(5, "turtle", "stop-turn");
    bool nothing = WaitTrue(() => ById(ww, "watch-title")?.Nm() == "Nothing is running right now.", 8);
    Rec("Watch: Stop Task runs `turtle stop-turn`; Watch then says nothing is running", stopped && nothing, $"stop {stopped}, says so {nothing}");
    ww.AsWindow().Close();
    Rec("Watch: closing hides it", WaitTrue(() => WatchWin() == null, 4), "", critical: false);
}

// [W6b-2b setup] First-run setup steps (unit: setup)
// A second copy of the app runs beside the sample one with --setup (its own tray class) on `sample_setup`: a turtle that
// is not set up. Setup shows in THE Turtle window in place of Now; this PC's verdict (poor, sample) shows before any
// download and Continue waits for it; the model step recommends a model; Download records `model use <id>` and shows
// progress; Cancel stops it; Finish starts the model and the loop (`turtle ensure`); Open shows the task box and a
// first task is sent. The copy records to its own file and quits at the end (More > Quit), so no tray icon is left
// behind for later steps.
{
    // its own record file: the later steps' "this command ran" checks must not be met by the setup copy's commands
    var suRecord = Path.Combine(outDir, "commands-setup.jsonl");
    File.Delete(suRecord);
    List<string[]> SuCmds()
    {
        var list = new List<string[]>();
        if (!File.Exists(suRecord)) return list;
        foreach (var line in File.ReadAllLines(suRecord))
        {
            using var d = JsonDocument.Parse(line);
            list.Add(d.RootElement.GetProperty("args").EnumerateArray().Select(a => a.GetString() ?? "").ToArray());
        }
        return list;
    }
    int SuIndex(params string[] a) => SuCmds().FindIndex(c => c.Length >= a.Length && c.Take(a.Length).SequenceEqual(a));
    bool SuWaitRan(double seconds, params string[] a) => WaitTrue(() => SuIndex(a) >= 0, seconds);
    var suPsi = new ProcessStartInfo(exe) { UseShellExecute = false };
    foreach (var a in new[] { "--sample", sample, "--record", suRecord, "--setup" }) suPsi.ArgumentList.Add(a);
    var su = Process.Start(suPsi)!;
    var suw = Wait(() => TurtleWindow(su.Id), 15);
    AutomationElement? SuVisible(string id) => suw == null ? null : ById(suw, id) is { IsOffscreen: false } e ? e : null;
    Rec("setup: a turtle that is not set up shows setup in the Turtle window, in place of Now",
        suw != null && Wait(() => SuVisible("setup-place"), 5) != null && ById(suw, "task-box") == null && ById(suw, "tabs") == null,
        suw == null ? Diag(su) : $"setup {SuVisible("setup-place") != null}, task box hidden {ById(suw, "task-box") == null}");
    if (suw != null)
    {
        // while this PC is checked (the sample takes 15 s), Continue is off: a click on it makes nothing
        var vcard = SuVisible("setup-verdict");
        var go0 = SuVisible("setup-continue");
        bool checkingShown = vcard?.Nm() == "Checking this PC..." && go0 != null && !go0.IsEnabled;
        go0?.Click(true);
        Thread.Sleep(800);
        Rec("setup: Continue is off until this PC's verdict is on screen (a click does nothing)",
            checkingShown && SuIndex("init") < 0 && SuIndex("machine", "check", "--json") >= 0,
            $"card \"{vcard?.Nm()}\", continue enabled {go0?.IsEnabled}, init ran {SuIndex("init") >= 0}");
        var verdict = Wait(() => SuVisible("setup-verdict") is { } v && v.Nm().StartsWith("This PC: Will not give good results:", StringComparison.Ordinal) ? v : null, 30);
        var goAnyway = verdict == null ? null : Wait(() => SuVisible("setup-continue") is { IsEnabled: true } b ? b : null, 5);
        Rec("setup: the verdict (\"Will not give good results\") shows before any download; then Continue Anyway",
            verdict != null && goAnyway?.Nm() == "Continue Anyway" && SuIndex("model", "use") < 0 && SuIndex("init") < 0,
            $"verdict \"{SuVisible("setup-verdict")?.Nm()}\", button \"{goAnyway?.Nm()}\", download ran {SuIndex("model", "use") >= 0}");
        if (Wait(() => TurtleWindow(su.Id), 2) is { } swv) Shot(swv, "setup-verdict");
        goAnyway?.Click(true);
        var recd = Wait(() => SuVisible("setup-recommended"), 10);
        int iMc = SuIndex("machine", "check", "--json"), iInit = SuIndex("init", @"C:\Users\you\Turtle"), iOn = SuIndex("turtle", "on", "--local");
        Rec("setup: Continue Anyway makes the Turtle folder (init, turtle on --local); the model step recommends a model for this PC",
            recd?.Nm() == "Recommended for this PC: Qwen3.5 4B" && iMc >= 0 && iInit > iMc && iOn > iInit && SuVisible("setup-model-gemma3-1b-q4") != null,
            $"recommended \"{recd?.Nm()}\", order machine {iMc} init {iInit} on {iOn}, on this PC {SuVisible("setup-model-gemma3-1b-q4") != null}");
        if (recd != null && Wait(() => TurtleWindow(su.Id), 2) is { } swm) Shot(swm, "setup-model");
        SuVisible("setup-download")?.Click(true);
        bool dlRan = SuWaitRan(5, "model", "use", "qwen3.5-4b");
        var dlText = Wait(() => SuVisible("setup-download-text") is { } t && t.Nm().Contains(" of 2.7 GB", StringComparison.Ordinal) ? t : null, 10);
        Rec("setup: Download and Use records `model use qwen3.5-4b` and shows the download's progress",
            dlRan && dlText != null && SuVisible("setup-progress") != null && SuVisible("setup-cancel") != null,
            $"ran {dlRan}, progress \"{SuVisible("setup-download-text")?.Nm()}\"");
        if (dlText != null && Wait(() => TurtleWindow(su.Id), 2) is { } swd) Shot(swd, "setup-download");
        SuVisible("setup-cancel")?.Click(true);
        var note = Wait(() => SuVisible("setup-note") is { } n && n.Nm().StartsWith("Download stopped.", StringComparison.Ordinal) ? n : null, 8);
        Rec("setup: Cancel stops the download (back on the model step, what was downloaded kept)",
            note != null && SuVisible("setup-download-row") == null && SuVisible("setup-recommended") != null && SuVisible("setup-name") == null,
            $"note \"{note?.Nm()}\", download row gone {SuVisible("setup-download-row") == null}");
        // a model already on this PC: no download; then name + sign-in, Finish, the checklist, ready
        SuVisible("setup-use-gemma3-1b-q4")?.Click(true);
        var suName = Wait(() => SuVisible("setup-name"), 8);
        Rec("setup: Use on a model already on this PC goes on to the name (no download)",
            suName?.AsTextBox().Text == "Shelly" && SuIndex("model", "use", "gemma3-1b-q4") >= 0 && SuVisible("setup-sign-in") != null,
            $"name \"{suName?.AsTextBox().Text}\"");
        SuVisible("setup-finish")?.Click(true);
        var ready = Wait(() => SuVisible("setup-open"), 20);
        int iStart = SuIndex("model", "start"), iEnsure = SuIndex("turtle", "ensure");
        Rec("setup: Finish loads the model (`model start`), starts the loop (`turtle ensure`) and says it is ready",
            ready?.Nm() == "Open Shelly" && iStart >= 0 && iEnsure > iStart && SuIndex("(app)", "start-at-sign-in", "on") >= 0,
            $"open \"{ready?.Nm()}\", model start {iStart}, ensure {iEnsure}, sign-in {SuIndex("(app)", "start-at-sign-in", "on")}");
        if (ready != null && Wait(() => TurtleWindow(su.Id), 2) is { } swr) Shot(swr, "setup-ready");
        ready?.Click(true);
        var suBox = Wait(() => SuVisible("task-box"), 8);
        bool gone = WaitTrue(() => ById(suw, "setup-place") == null, 4);
        suBox?.Click(true);
        Type("hello from setup");
        Keyboard.Type(VirtualKeyShort.ENTER);
        bool sent = SuWaitRan(6, "turtle", "urgent", "hello from setup");
        Rec("setup: Open shows the Turtle window with the task box; a first task is sent (`turtle urgent`)",
            suBox != null && gone && sent, $"task box {suBox != null}, setup gone {gone}, sent {sent}");
        // quit this copy (More > Quit) so its tray icon does not stay for the later steps
        SuVisible("more")?.Click(true);
        var suQuit = Wait(() => desktop.FindFirstDescendant(cf => cf.ByAutomationId("more-quit")), 4);
        Thread.Sleep(500);
        suQuit?.Click(true);
        Rec("setup: the setup copy quits", su.WaitForExit(10000), $"exited {su.HasExited}", critical: false);
    }
    if (!su.HasExited) su.Kill(true);
    Rec("the app still runs and answers after the setup steps", !app.HasExited && TurtleWindow(app.Id) != null && ById(tw, "more") != null, Diag(app));
}

// [W6b-2b snapshots] Snapshots + password steps (unit: Snapshots), in Settings since owner 2026-12-27: More > Settings...,
// the Snapshots section right under Password (one password control), then everything the place had
ById(tw, "more")?.Click(true);
MenuItem("more-settings")?.Click(true);
if (Wait(SettingsWin, 4) == null && desktop.FindFirstDescendant(cf => cf.ByAutomationId("more-settings")) is { IsOffscreen: false } againSn)
    againSn.Click(true);
if (Wait(SettingsWin, 6) is { } snw)
{
    const string snSentence = "I understand that if I lose this password my turtle cannot be recovered";
    const string snLater = "Saving a copy for another PC, moving this turtle and bringing a turtle from another PC come in a later Windows test build.";
    var snHex = new System.Text.RegularExpressions.Regex("[0-9a-f]{32}");
    // keys, passwords and the typed sentence go on stdin only: never in a recorded command's arguments
    bool SnNoSecrets() => Commands().All(c => c.All(a => !snHex.IsMatch(a) && !a.Contains("\"dna\"") && !a.Contains("sample-pw")
                                                         && !a.Contains("I understand")));
    AutomationElement? SnDialog(string id, string namePrefix) =>
        snw.FindFirstDescendant(cf => cf.ByAutomationId(id))
        ?? snw.FindAllDescendants(cf => cf.ByControlType(ControlType.Window)).FirstOrDefault(w => w.Nm().StartsWith(namePrefix, StringComparison.Ordinal));
    AutomationElement? SnButton(AutomationElement? dlg, string name) =>
        dlg?.FindFirstDescendant(cf => cf.ByName(name).And(cf.ByControlType(ControlType.Button)));
    void SnNoDialog(string id, string namePrefix)
    {
        for (int k = 0; k < 3 && SnDialog(id, namePrefix) != null; k++) { Keyboard.Type(VirtualKeyShort.ESCAPE); Thread.Sleep(600); }
    }
    void SnTypeInto(AutomationElement? field, string text)
    {
        if (field == null) return;
        field.Click(true);
        Thread.Sleep(250);
        Type(text);
    }

    // the section, with the sample snapshots; Password, Snapshots, Safety, Folders in this order; one Set Password
    var snPlace = Wait(() => ById(snw, "snapshots-place"), 5);
    var formKids = Find(snw, "settings-window")?.FindAllChildren().Select(e => e.Properties.AutomationId.ValueOrDefault ?? "")
        .Where(x => x.StartsWith("settings-section-", StringComparison.Ordinal)).ToList() ?? new();
    int At(string k) => formKids.IndexOf("settings-section-" + k);
    bool order = At("name") >= 0 && At("name") < At("password") && At("password") + 1 == At("snapshots") && At("snapshots") + 1 == At("safety")
        && At("safety") < At("folders");
    bool one = snw.FindAllDescendants(cf => cf.ByAutomationId("password-set")).Length == 1 && Find(snw, "password-open-snapshots") == null
        && Find(snw, "back") == null;
    var snRows = new[] { "000004-20261226T143000Z", "000003-20261226T120000Z", "000002-20261225T090000Z", "000001-20261224T080000Z" };
    bool snListed = snPlace != null && snRows.All(r => Wait(() => ById(snw, "snapshot-" + r), 2) != null);
    var snLocked = ById(snw, "snapshot-000002-20261225T090000Z");
    var snDamaged = ById(snw, "snapshot-000001-20261224T080000Z");
    Rec("Snapshots: in Settings right under Password (one password control, no Back); the list shows the snapshots; a protected one says so; a damaged one says so and has no Restore",
        snListed && snLocked.Nm().Contains("Protected with your password") && snDamaged.Nm().Contains("damaged")
        && ById(snw, "restore-000001-20261224T080000Z") == null && ById(snw, "restore-000003-20261226T120000Z") != null
        && TurtleWindow(app.Id) != null && one && order,
        $"order {order} ({string.Join(",", formKids)}), one password control {one}, place {snPlace != null}, rows {snListed}, locked \"{snLocked.Nm()}\", damaged \"{snDamaged.Nm()}\"");
    if (snPlace != null) { Thread.Sleep(400); Shot(snw, "settings-snapshots"); }

    // Take a snapshot now: `turtle dna snapshot --keys-stdin` (the keys on stdin, never in the arguments)
    ById(snw, "snapshot-take")?.Click(true);
    bool snTook = WaitRan(5, "turtle", "dna", "snapshot", "--keys-stdin");
    var snSaid = Wait(() => snw.FindFirstDescendant(cf => cf.ByName("Snapshot taken: 48 files.")), 4);
    Rec("Snapshots: Take a snapshot now runs `turtle dna snapshot --keys-stdin`, keys never in the arguments, and says so",
        snTook && snSaid != null && SnNoSecrets(), $"recorded {snTook}, said {snSaid != null}, no secrets in args {SnNoSecrets()}");

    // Restore an older snapshot: asked first; the toolkit says it is older; asked again; then --older-ok
    Thread.Sleep(600);
    ById(snw, "restore-000003-20261226T120000Z")?.Click(true);
    var snQ = Wait(() => SnDialog("restore-dialog", "Put your turtle back as it was on"), 5);
    bool snAskedFirst = snQ != null && !Commands().Any(c => c.Length > 2 && c[1] == "dna" && c[2] == "restore");
    if (snQ != null) { Thread.Sleep(600); Shot(snw, "snapshot-restore-question"); SnButton(snQ, "Restore")?.Click(true); }
    bool snRan1 = WaitRan(5, "turtle", "dna", "restore", "000003-20261226T120000Z", "--keys-stdin", "--secret-stdin");
    var snOlder = Wait(() => SnDialog("older-dialog", "Go back to this older snapshot?"), 6);
    if (snOlder != null) { Thread.Sleep(600); SnButton(snOlder, "Go Back")?.Click(true); }
    bool snRan2 = WaitRan(5, "turtle", "dna", "restore", "000003-20261226T120000Z", "--older-ok", "--keys-stdin", "--secret-stdin");
    var snRestored = Wait(() => snw.FindAllDescendants(cf => cf.ByAutomationId("snapshots-note")).FirstOrDefault(e => e.Nm().StartsWith("Restored. Undo:", StringComparison.Ordinal)), 5);
    Rec("Snapshots: Restore asks first, then the older-snapshot question, then runs restore with --older-ok and says how to undo",
        snAskedFirst && snRan1 && snOlder != null && snRan2 && snRestored != null,
        $"asked first {snAskedFirst}, restore {snRan1}, older question {snOlder != null}, --older-ok {snRan2}, said {snRestored?.Nm()}");
    SnNoDialog("restore-dialog", "Put your turtle back");
    SnNoDialog("older-dialog", "Go back to this older snapshot?");
    Thread.Sleep(1200);

    // the password: the toolkit's warning and sentence first, named fields, Set Password runs `dna password set`
    var snSet = ById(snw, "password-set");
    snSet?.Click(true);
    var snPw = Wait(() => SnDialog("password-dialog", "Protect snapshots with a password"), 5);
    if (snPw != null) Thread.Sleep(600);
    var snSentenceBox = snPw?.FindFirstDescendant(cf => cf.ByAutomationId("password-sentence"));
    var snContinue = SnButton(snPw, "Continue");
    bool snWarned = snPw?.FindFirstDescendant(cf => cf.ByAutomationId("password-warning")) is { } w0 && w0.Nm().StartsWith("If you lose this password", StringComparison.Ordinal);
    bool snOffFirst = snContinue is { IsEnabled: false };
    if (snPw != null) Shot(snw, "password-warning");
    SnTypeInto(snSentenceBox, snSentence);
    bool snOn = WaitTrue(() => SnButton(snPw, "Continue")?.IsEnabled == true, 3);
    SnButton(snPw, "Continue")?.Click(true);
    var snNew = snPw == null ? null : Wait(() => snPw.FindFirstDescendant(cf => cf.ByAutomationId("password-new")) is { IsOffscreen: false } f ? f : null, 4);
    var snAgain = snPw?.FindFirstDescendant(cf => cf.ByAutomationId("password-again"));
    bool snNamed = snSentenceBox?.Nm() == "Type the sentence" && snNew?.Nm() == "New password" && snAgain?.Nm() == "New password again";
    SnTypeInto(snNew, "sample-pw-1");
    SnTypeInto(snAgain, "sample-pw-1");
    if (snPw != null) Shot(snw, "password-fields");
    WaitTrue(() => SnButton(snPw, "Set Password")?.IsEnabled == true, 3);
    SnButton(snPw, "Set Password")?.Click(true);
    bool snSetRan = WaitRan(5, "turtle", "dna", "password", "set", "--keys-stdin", "--secret-stdin");
    bool snClosed = WaitTrue(() => SnDialog("password-dialog", "Protect snapshots") == null, 5);
    bool snProtected = WaitTrue(() => ById(snw, "password-state")?.Nm() == "Snapshots are protected with your password.", 4);
    Rec("Password: the warning and the sentence first (Continue off until it matches), named fields, Set Password runs `dna password set` (secrets on stdin)",
        snWarned && snOffFirst && snOn && snNamed && snSetRan && snClosed && snProtected && SnNoSecrets(),
        $"warning {snWarned}, Continue off first {snOffFirst}, on after typing {snOn}, named {snNamed} (\"{snSentenceBox?.Nm()}\", \"{snNew?.Nm()}\", \"{snAgain?.Nm()}\"), "
        + $"ran {snSetRan}, closed {snClosed}, state {snProtected}, no secrets in args {SnNoSecrets()}");
    SnNoDialog("password-dialog", "Protect snapshots");
    Thread.Sleep(1200);

    // Remove asks for the current password (named); Cancel removes nothing
    ById(snw, "password-remove")?.Click(true);
    var snRm = Wait(() => SnDialog("password-dialog", "Remove the password"), 5);
    // the field appears after the dialog does (CI 52088557085 read it at 600 ms: not there yet)
    // (CI 52097762520: not on screen within 4 s once more; wait longer, then take the named field even if UIA still
    // calls it offscreen: what is asserted is that the dialog asks for the current password by name)
    var snOld = snRm == null ? null : Wait(() => snRm.FindFirstDescendant(cf => cf.ByAutomationId("password-old")) is { IsOffscreen: false } f ? f : null, 8)
                ?? snRm.FindFirstDescendant(cf => cf.ByAutomationId("password-old"));
    SnButton(snRm, "Cancel")?.Click(true);
    bool snRmClosed = WaitTrue(() => SnDialog("password-dialog", "Remove the password") == null, 4);
    Rec("Password: Remove asks for the current password; Cancel removes nothing",
        snRm != null && snOld?.Nm() == "Current password" && snRmClosed && !Ran("turtle", "dna", "password", "remove", "--keys-stdin", "--secret-stdin"),
        $"dialog {snRm != null}, field \"{snOld?.Nm()}\", closed {snRmClosed}");
    SnNoDialog("password-dialog", "Remove the password");
    Thread.Sleep(1200);

    // held back after a move: asked first, then `dna held --put-back`
    ById(snw, "dna-put-back")?.Click(true);
    var snHeld = Wait(() => SnDialog("held-dialog", "Put back what was held?"), 5);
    if (snHeld != null) { Thread.Sleep(600); SnButton(snHeld, "Put Back")?.Click(true); }
    Rec("Snapshots: Put Them Back asks first, then runs `turtle dna held --put-back`",
        snHeld != null && WaitRan(5, "turtle", "dna", "held", "--put-back"), $"question {snHeld != null}");
    SnNoDialog("held-dialog", "Put back what was held?");
    Thread.Sleep(1200);

    // another PC (W8): the control is there and says in Settings that it comes later
    ById(snw, "dna-save-copy")?.Click(true);
    var snLaterSaid = Wait(() => snw.FindFirstDescendant(cf => cf.ByName(snLater)) is { IsOffscreen: false } t ? t : null, 4);
    Rec("Snapshots: Save a copy for another PC says in Settings that it comes in a later Windows test build",
        snLaterSaid != null && ById(snw, "dna-move") != null && ById(snw, "dna-bring") != null, $"said {snLaterSaid != null}");

    snw.AsWindow().Close();
    Rec("Snapshots: closing Settings hides it; the Turtle window still shows its tabs",
        WaitTrue(() => SettingsWin() == null, 4) && ById(tw, "tab-now") is { IsOffscreen: false }, "");
}
else Rec("Snapshots: More > Settings... opens the Settings window", false, Diag(app));

// [W6b-2b safety] Safety actions steps (unit: Safety), in Settings since owner 2026-12-27 (reached by the window's
// safety line: Open)
ById(tw, "safety-alert-open")?.Click(true);
if (Wait(SettingsWin, 6) is { } sfw)
{
    bool sOpen = Wait(() => ById(sfw, "safety-place"), 4) != null;
    // the place reads `turtle immune app-state` (sample: sample_safety) and shows every sample alert with its actions
    var sfWant = new (string Alert, string[] Buttons)[]
    {
        ("a3", new[] { "put-back:Put back the earlier version", "that-was-me:That was me", "dismiss:Dismiss" }),
        ("a4", new[] { "stop-browser:Stop using your browser", "dismiss:Dismiss" }),
        ("a1", new[] { "pause:Pause Shelly", "that-was-me:That was me", "dismiss:Dismiss" }),
        ("a5", new[] { "pause-link:Pause this connection", "dismiss:Dismiss" }),
        ("a2", new[] { "dismiss:Dismiss" }),
    };
    bool sfRead = WaitRan(5, "turtle", "immune", "app-state") && Wait(() => ById(sfw, "alert-a5"), 5) != null;
    var sfMissing = new List<string>();
    foreach (var (al, bs) in sfWant)
    {
        if (ById(sfw, "alert-" + al) == null) { sfMissing.Add("card " + al); continue; }
        foreach (var b in bs)
        {
            var (part, label) = (b[..b.IndexOf(':')], b[(b.IndexOf(':') + 1)..]);
            if (ById(sfw, $"alert-{al}-{part}").Nm() != label) sfMissing.Add($"{al}-{part} \"{ById(sfw, $"alert-{al}-{part}").Nm()}\"");
        }
        // nothing the Mac does not offer: no other button on the card
        var extra = new[] { "put-back", "pause", "pause-link", "stop-browser", "that-was-me", "dismiss" }
            .Where(p => !bs.Any(b => b.StartsWith(p + ":", StringComparison.Ordinal)) && Find(sfw, $"alert-{al}-{p}") != null);
        sfMissing.AddRange(extra.Select(p => $"{al} has extra {p}"));
    }
    Rec("Safety: Open opens it in Settings; each sample alert has its actions by name (the Mac's rules)",
        sOpen && sfRead && sfMissing.Count == 0, $"place {sOpen}, read {sfRead}; {string.Join(", ", sfMissing)}");
    Rec("Safety: Dismiss all names how many it dismisses", ById(sfw, "safety-dismiss-all").Nm() == "Dismiss all 5 alerts", $"\"{ById(sfw, "safety-dismiss-all").Nm()}\"");

    // the Windows sentences, under their heading (the README quotes the same words)
    var sfWinTexts = Enumerable.Range(0, 9).Select(i => Find(sfw, $"safety-windows-{i}").Nm()).ToList();
    bool sfReg = sfWinTexts.Any(t => t.Contains("environment variables") && t.Contains("setx") && t.Contains("opened recently"));
    bool sfOffline = sfWinTexts.Any(t => t.Contains("refused on this PC") && t.Contains("safe mode"));
    bool sfLimits = sfWinTexts.Any(t => t.Contains("FAT or exFAT")) && sfWinTexts.Any(t => t.Contains("moved into a private folder"))
        && sfWinTexts.Any(t => t.Contains("exact path")) && sfWinTexts.Any(t => t.Contains("reach the internet"))
        && sfWinTexts.Any(t => t.Contains("network drive")) && sfWinTexts.Any(t => t.Contains("connect to some other programs"));
    Rec("Safety: \"What tasks can reach on Windows\" says the registry, the refused offline turns and the known limits",
        Find(sfw, "safety-windows").Nm() == "What tasks can reach on Windows" && sfReg && sfOffline && sfLimits,
        $"heading \"{Find(sfw, "safety-windows").Nm()}\", registry {sfReg}, offline {sfOffline}, limits {sfLimits}");

    // Stop using your browser only lets go of the browser: on even without tasks without internet, no refusal line
    // (it runs `browser own stop`: clicked in section 7)
    var sfStop = ById(sfw, "alert-a4-stop-browser");
    Rec("Safety: \"Stop using your browser\" is on (it only lets go), with no refusal line",
        sfStop is { IsEnabled: true } && Find(sfw, "alert-a4-refused") == null, $"enabled {sfStop?.IsEnabled}");
    bool smLine = (ById(sfw, "safe-mode-windows").Nm()).Contains("starts no tasks until you clear safe mode");
    Rec("Safety: In safe mode lists the sample helper and says it starts no tasks on Windows",
        WaitRan(3, "turtle", "taint", "--json") && ById(sfw, "clear-taint-researcher") != null && smLine, $"line {smLine}");

    // Pause runs exactly the Mac's command; the card says so; "Let Shelly work again" runs the Mac's release
    ById(sfw, "alert-a1-pause")?.Click(true);
    bool sfHeld = WaitRan(5, "turtle", "hold", "root");
    bool sfSaid = WaitTrue(() => ById(sfw, "alert-a1-done").Nm() == "Shelly is paused." && Find(sfw, "alert-a1-pause") == null, 5);
    Rec("Safety: Pause Shelly runs `turtle hold root`; the card says Shelly is paused and keeps only Dismiss", sfHeld && sfSaid, $"ran {sfHeld}, card {sfSaid}");
    ById(sfw, "safety-release")?.Click(true);
    Rec("Safety: Let Shelly work again runs `turtle release root`", WaitRan(5, "turtle", "release", "root"), "");

    // Put back asks inside the card: Cancel runs nothing, Put Back runs the Mac's put-back and says what it did
    ById(sfw, "alert-a3-put-back")?.Click(true);
    bool sfAsked = Wait(() => ById(sfw, "alert-a3-putback-question"), 4).Nm() == "Put back the earlier version of the changed files?";
    ById(sfw, "alert-a3-putback-cancel")?.Click(true);
    bool sfNone = WaitTrue(() => Find(sfw, "alert-a3-putback-ask") == null, 4) && !Commands().Any(c => c.Length > 2 && c[2] == "put-back");
    ById(sfw, "alert-a3-put-back")?.Click(true);
    Wait(() => ById(sfw, "alert-a3-putback-yes"), 4)?.Click(true);
    bool sfPb = WaitRan(5, "turtle", "immune", "put-back", "a3", "--json");
    bool sfPbSaid = WaitTrue(() => ById(sfw, "safety-note").Nm() == "Put back: CLAUDE.md.", 5);
    Rec("Safety: Put back asks in the card; Cancel runs nothing; Put Back runs `turtle immune put-back a3 --json`",
        sfAsked && sfNone && sfPb && sfPbSaid, $"asked {sfAsked}, cancel ran nothing {sfNone}, ran {sfPb}, said {sfPbSaid}");

    // Dismiss runs the Mac's ack and the card goes; That was me acks as expected
    ById(sfw, "alert-a2-dismiss")?.Click(true);
    bool sfAck = WaitRan(5, "turtle", "immune", "ack", "a2", "--as", "handled", "--json");
    Rec("Safety: Dismiss runs `turtle immune ack a2 --as handled --json`; the card goes", sfAck && WaitTrue(() => Find(sfw, "alert-a2") == null, 5), $"ran {sfAck}");
    ById(sfw, "alert-a3-that-was-me")?.Click(true);
    Rec("Safety: That was me runs `turtle immune ack a3 --as expected --json`", WaitRan(5, "turtle", "immune", "ack", "a3", "--as", "expected", "--json"), "");
    Shot(sfw, "settings-safety-actions");

    sfw.AsWindow().Close();
    Rec("Safety: closing Settings hides it", WaitTrue(() => SettingsWin() == null, 4), "");
}
else Rec("Safety: the window's Open opens the Settings window", false, Diag(app));

// [W6b-2b settings] Settings + model choice + Advanced steps (unit: Settings)
// More > Settings... opens its own Settings window: every section by name; Save name runs `turtle set name`; the model
// picker lists the sample models and Use runs `model use <id>`; the window closes again (it must not block later steps)
AutomationElement? MenuItem(string id)
{
    // a menu item found while the menu is still opening takes the hover but not the click (run 51970570937)
    var it = Wait(() => desktop.FindFirstDescendant(cf => cf.ByAutomationId(id)), 4);
    Thread.Sleep(500);
    return it;
}
AutomationElement? SettingsWin() => desktop.FindAllChildren(cf => cf.ByProcessId(app.Id).And(cf.ByControlType(ControlType.Window)))
    .FirstOrDefault(w => w.Nm() == "Settings" && !w.IsOffscreen);
ById(tw, "more")?.Click(true);
MenuItem("more-settings")?.Click(true);
if (Wait(SettingsWin, 4) == null && desktop.FindFirstDescendant(cf => cf.ByAutomationId("more-settings")) is { IsOffscreen: false } again2)
    again2.Click(true);
var sw = Wait(SettingsWin, 6);
Rec("More > Settings... opens the Settings window", sw != null, sw == null ? Diag(app) : "");
if (sw != null)
{
    var sections = new[] { ("name", "Name"), ("password", "Password"), ("snapshots", "Snapshots"), ("safety", "Safety"),
                           ("folders", "Folders Shelly can use"), ("model", "Model"), ("mesh", "Turtle mesh"),
                           ("own-browser", "Use your own browser"), ("later", "More settings"), ("background", "Background"), ("where", "Where things are"),
                           ("fresh", "Start Fresh and Remove") };
    var found = sections.Select(x => (title: x.Item2, el: Wait(() => ById(sw, "settings-section-" + x.Item1), 4))).ToArray();
    Rec("Settings: every section is there by name (Spending only with a spend line, as on the Mac)",
        found.All(f => f.el != null && f.el.Nm() == f.title) && ById(sw, "settings-section-spending") == null,
        string.Join(", ", found.Select(f => $"{f.title}: {(f.el == null ? "missing" : "\"" + f.el.Nm() + "\"")}")));
    // W7: Settings > Turtle mesh keeps an entry for messages (owner 2026-12-27): each connection that reads messages has Message...
    {
        var smsg = Wait(() => ById(sw, "settings-mesh-message-l-bob"), 4);
        Rec("Settings: Turtle mesh lists the connections, with Message... for one that reads messages (not for an older Turtle)",
            smsg != null && ById(sw, "settings-mesh-ping-l-bob") != null && ById(sw, "settings-mesh-message-l-ann") == null
            && ById(sw, "settings-mesh-new") != null, $"Bob's Message... {smsg != null}");
    }
    // W8: Settings > Use your own browser on a PC WITHOUT the installer's admin step (the sample has no offline_tasks):
    // the rows as the toolkit gives them then (access.py: not switchable), so the switch is off and cannot be pressed,
    // the one honest line (Safety.cs) and how to allow it are said, and no setup is offered (review W8 r1 M2: never
    // shown as working). With the admin step: section 7.
    {
        const string refusedWords = "Refused on this PC: work in your own browser must run with its internet off, which needs the one-time administrator step when you install Turtle, so Turtle does not use your browser here.";
        var obSwitch = Wait(() => ById(sw, "own-browser-switch"), 5);
        var obRefused = Wait(() => ById(sw, "own-browser-refused") is { } x && x.Nm().Length > 0 ? x : null, 5);
        bool obLater = (ById(sw, "own-browser-later")?.Nm() ?? "").StartsWith("To allow it, run \"Install Coherent Turtle\" again", StringComparison.Ordinal);
        bool obReadCaps = WaitRan(4, "turtle", "capabilities", "--json");
        bool obSwitchOff = obSwitch?.Patterns.Toggle.PatternOrDefault?.ToggleState.ValueOrDefault == ToggleState.Off;
        obSwitch?.Click(true);
        Thread.Sleep(800);
        bool obNoRun = !Ran("turtle", "capabilities", "on", "own_browser");
        bool obNoSetup = ById(sw, "own-browser-install") == null;
        Rec("Settings: Use your own browser without the admin step: off and cannot be pressed, the one honest line and how to allow it, no setup offered",
            obSwitch != null && obSwitch.Nm() == "Use your own browser" && obSwitchOff && obSwitch.IsEnabled == false && obNoRun
            && obRefused?.Nm() == refusedWords && obLater && obReadCaps && obNoSetup,
            $"switch {obSwitch != null} off {obSwitchOff} enabled {obSwitch?.IsEnabled}, pressed ran nothing {obNoRun}, line \"{obRefused?.Nm()}\", later {obLater}, read {obReadCaps}, no setup {obNoSetup}");
        if (Wait(SettingsWin, 2) is { } obShot) { ById(obShot, "own-browser-switch"); Shot(obShot, "settings-own-browser"); }
    }
    bool later = (ById(sw, "settings-later")?.Nm() ?? "").Contains("come in a later Windows test build", StringComparison.Ordinal);
    bool machine = (ById(sw, "machine-check")?.Nm() ?? "").StartsWith("This PC: Not yet tested", StringComparison.Ordinal);
    bool folderRow = Wait(() => ById(sw, "folder-0") is { } f && f.Nm() == "Notes" ? f : null, 4) != null;
    bool signIn = ById(sw, "start-at-sign-in") is { } ss && ss.Nm() == "Start Shelly when I sign in";
    Rec("Settings: what comes later is said; this PC's check; the folders; start when I sign in",
        later && machine && folderRow && signIn && WaitRan(4, "machine", "check", "--json") && Ran("turtle", "folders", "--json"),
        $"later {later}, machine {machine}, folder row {folderRow}, sign-in switch {signIn}");
    if (Wait(SettingsWin, 2) is { } swShot) Shot(swShot, "settings");

    // Name: Save runs `turtle set name <x>`; then the sample's name is put back (later steps find "Shelly")
    void SaveName(string n)
    {
        var nb = ById(sw, "settings-name");
        nb?.Click(true);
        Keyboard.TypeSimultaneously(VirtualKeyShort.CONTROL, VirtualKeyShort.KEY_A);
        Keyboard.Type(VirtualKeyShort.DELETE);
        Type(n);
        WaitTrue(() => ById(sw, "name-save")?.IsEnabled == true, 3);
        ById(sw, "name-save")?.Click(true);
    }
    SaveName("Shelly Two");
    bool named = WaitRan(5, "turtle", "set", "name", "Shelly Two");
    SaveName("Shelly");
    bool nameBack = WaitRan(5, "turtle", "set", "name", "Shelly");
    Rec("Settings: Save name runs `turtle set name <name>`", named && nameBack, $"saved {named}, put back {nameBack}");

    // Model: Change... opens the model picker with the sample's models; Use runs `model use <id>` and the picker closes
    ById(sw, "model-change")?.Click(true);
    var pk = Wait(() => ById(sw, "model-picker") is { IsOffscreen: false } x ? x : null, 5);
    var ids = new[] { "qwen3-4b-q4", "gemma3-4b-q4", "qwen3-8b-q4" };
    var rowsFound = ids.Select(id => (id, el: Wait(() => ById(sw, "model-row-" + id), 3))).ToArray();
    bool wontHidden = ById(sw, "model-row-llama3-70b-q4") == null && ById(sw, "show-wont-fit") != null;
    bool inUse = ById(sw, "model-inuse-qwen3-4b-q4") != null;
    Rec("Model picker: the sample's models (in use, on this PC, to download); models that don't fit only on request",
        pk != null && rowsFound.All(r => r.el != null) && wontHidden && inUse && Ran("model", "finder", "--json"),
        $"picker {pk != null}, rows {string.Join(",", rowsFound.Select(r => r.id + (r.el == null ? " missing" : "")))}, "
        + $"wont-fit hidden {wontHidden}, in use {inUse}");
    if (pk != null) Shot(sw, "model-picker");
    ById(sw, "model-use-gemma3-4b-q4")?.Click(true);
    bool used = WaitRan(5, "model", "use", "gemma3-4b-q4");
    bool closed = WaitTrue(() => ById(sw, "settings-section-model") is { IsOffscreen: false }, 5);
    bool shown = WaitTrue(() => ById(sw, "model-in-use")?.Nm() == "Gemma 3 4B", 5);
    Rec("Model picker: Use runs `model use <id>`; the picker closes and Settings shows the model in use",
        used && closed && shown, $"ran {used}, back on the form {closed}, in use \"{ById(sw, "model-in-use")?.Nm()}\"");
    if (ById(sw, "settings-section-model") is not { IsOffscreen: false }) ById(sw, "picker-done")?.Click(true);

    sw.AsWindow().Close();
    Rec("Settings: closing hides it", WaitTrue(() => SettingsWin() == null, 4), "");
}

// More > Advanced...: makes a new sign-in code (`serve token revoke` then `create --name win-app --scope owner`) and
// starts the console; sample mode records the commands and starts no server and no browser
PickMenu(tw, "more", "more-advanced", () => Ran("serve", "token", "revoke", "--name", "win-app"));
bool revoked = WaitRan(5, "serve", "token", "revoke", "--name", "win-app");
bool created = WaitRan(5, "serve", "token", "create", "--name", "win-app", "--scope", "owner");
bool serve = WaitRan(5, "serve", "--port", "7420");
bool browser = WaitRan(5, "(app)", "open-browser", "http://127.0.0.1:7420/");
var advFlash = Wait(() => ById(tw, "flash") is { } f && f.Nm() == "Advanced opened in your browser." ? f : null, 4);
Rec("More > Advanced... runs the token commands, then the console and the browser (recorded in sample mode)",
    revoked && created && serve && browser && advFlash != null
    && Commands().FindIndex(c => c.Length > 2 && c[0] == "serve" && c[2] == "revoke") < Commands().FindIndex(c => c.Length > 2 && c[0] == "serve" && c[2] == "create"),
    $"revoke {revoked}, create {created}, console {serve}, browser {browser}, flash {advFlash != null}");
Rec("the app still runs and answers after the Settings steps", !app.HasExited && TurtleWindow(app.Id) != null && ById(tw, "more") != null, Diag(app));

// More: Settings, Advanced, Check for Updates, Quit
ById(tw, "more")?.Click(true);
var items = new[] { "more-settings", "more-advanced", "more-updates", "more-quit" }
    .Select(id => (id, el: Wait(() => desktop.FindFirstDescendant(cf => cf.ByAutomationId(id)), 3))).ToArray();
Rec("More: Settings..., Advanced..., Check for Updates..., Quit", items.All(i => i.el != null),
    string.Join(", ", items.Select(i => $"{i.id} {(i.el == null ? "missing" : "\"" + i.el.Nm() + "\"")}")));
var quit = items.Last().el;
if (quit != null)
{
    quit.Click(true);
    Rec("More > Quit ends the app", app.WaitForExit(10000), $"exited {app.HasExited}");
}
if (!app.HasExited) app.Kill(true);

// ---------------------------------------------------------------- 4. dark theme, and Quit from the tray menu
var dark = Start("--theme", "dark", "--show");
var dw = Wait(() => TurtleWindow(dark.Id), 10);
if (dw != null) { try { dw.SetForeground(); } catch (Exception) { } Thread.Sleep(800); Shot(dw, "window-dark"); }
else Rec("dark: window shown", false, "none");
var dtray = Wait(OurTrayButton, 6);
if (dtray != null)
{
    dtray.RightClick(true);
    var menuQuit = Wait(() => desktop.FindFirstDescendant(cf => cf.ByName("Quit Coherent Turtle").And(cf.ByControlType(ControlType.MenuItem))), 4);
    var menuOpen = desktop.FindFirstDescendant(cf => cf.ByName("Open Shelly").And(cf.ByControlType(ControlType.MenuItem)));
    Rec("tray right-click: Open Shelly and Quit", menuQuit != null && menuOpen != null, $"Open {menuOpen != null}, Quit {menuQuit != null}");
    menuQuit?.Click(true);
    Rec("tray menu Quit ends the app", dark.WaitForExit(10000), $"exited {dark.HasExited}");
}
else Rec("dark: tray turtle found", false, "not found", critical: false);
if (!dark.HasExited) dark.Kill(true);

// ---------------------------------------------------------------- 5. the checks stopped (owner 2026-12-27: the one
// safety prompt that stays in the window): a copy of the sample with late checks and no alerts; the window's line says
// they stopped and offers Run them now (no Open: nothing found); a real press runs the check, and the line goes
{
    var lateSample = Path.Combine(outDir, "sample_late.json");
    var j = System.Text.Json.Nodes.JsonNode.Parse(File.ReadAllText(sample))!;
    foreach (var sf in new[] { j["safety"]!, j["sample_safety"]!["immune"]! })
    {
        sf["checks"]!["late"] = true;
        sf["alerts"] = new System.Text.Json.Nodes.JsonArray();
        sf["open_total"] = 0;
    }
    File.WriteAllText(lateSample, j.ToJsonString());
    if (!dark.HasExited) dark.WaitForExit(5000);        // one app per sample: the tray of the last one must be gone
    bool checkedBefore = Ran("turtle", "immune", "check", "--json");
    var late = StartWith(lateSample, "--show");
    var lateWin = Wait(() => TurtleWindow(late.Id), 10);
    if (lateWin != null)
    {
        try { lateWin.SetForeground(); } catch (Exception) { }
        Thread.Sleep(800);
        var stopSaid = ById(lateWin, "safety-line-stopped");
        var runBtn = ById(lateWin, "safety-line-run");
        bool lineOk = stopSaid.Nm() == "Turtle's safety checks stopped running." && runBtn is { IsEnabled: true } && runBtn.Nm() == "Run them now"
            && Find(lateWin, "safety-alert-open") == null && Find(lateWin, "snapshots") == null && Find(lateWin, "safety") == null;
        Rec("checks stopped: the window's one line says so with Run them now (no Open: nothing found; no Snapshots/Safety buttons)",
            lineOk, $"line \"{stopSaid.Nm()}\", run \"{runBtn.Nm()}\" enabled {runBtn?.IsEnabled}");
        Shot(lateWin, "window-safety-stopped");
        runBtn?.Click(true);
        bool ranCheck = !checkedBefore && WaitRan(6, "turtle", "immune", "check", "--json");
        bool gone = WaitTrue(() => Find(lateWin, "safety-line") == null, 6);
        Rec("checks stopped: Run them now runs `turtle immune check --json`; the line goes once they ran", ranCheck && gone,
            $"ran {ranCheck} (not before {!checkedBefore}), line gone {gone}");
    }
    else Rec("checks stopped: the window shows (late sample)", false, Diag(late));
    if (!late.HasExited) late.Kill(true);
}

// ---------------------------------------------------------------- 6. your own browser in the Turtle window (W8): a copy
// of the sample with the questions of `sample_own_browser.sample_asks` waiting: the bar says Turtle waits for an answer;
// a site question has Allow once / Always / Never; a risky step has Yes, once / No; a batch job has ONE "Approve the
// whole batch" with what it covers and how long it lasts; Approve runs one answer and the batch line shows; Stop and
// Resume run the Mac's commands
{
    var obSample = Path.Combine(outDir, "sample_own_browser.json");
    var j = System.Text.Json.Nodes.JsonNode.Parse(File.ReadAllText(sample))!;
    j["sample_own_browser"]!["state"]!["asks"] = j["sample_own_browser"]!["sample_asks"]!.DeepClone();
    File.WriteAllText(obSample, j.ToJsonString());
    Thread.Sleep(1500);                                 // one app per sample: the last one's tray window must be gone
    var ob = StartWith(obSample, "--show");
    var obw = Wait(() => TurtleWindow(ob.Id), 10);
    if (obw != null)
    {
        try { obw.SetForeground(); } catch (Exception) { }
        Thread.Sleep(800);
        var line = Wait(() => ById(obw, "own-browser-line"), 6);
        Rec("own browser: the window's bar says Shelly waits for an answer about your browser, with Stop",
            line.Nm() == "Shelly is waiting for your answer about your browser" && ById(obw, "own-browser-stop")?.Nm() == "Stop using your browser",
            $"\"{line.Nm()}\"");
        var sOnce = ById(obw, "own-ask-once-s1");
        bool siteOk = ById(obw, "own-ask-q-s1").Nm() == "Shelly wants to open news.example.org in your browser."
            && sOnce?.Nm() == "Allow once" && ById(obw, "own-ask-always-s1")?.Nm() == "Always for this site"
            && ById(obw, "own-ask-never-s1")?.Nm() == "Never for this site";
        Rec("own browser: a site question with Allow once, Always for this site, Never for this site", siteOk,
            $"\"{ById(obw, "own-ask-q-s1").Nm()}\"");
        bool riskyOk = ById(obw, "own-ask-q-r1").Nm() == "Shelly wants to use the button \"Place order\" on shop.example.com."
            && ById(obw, "own-ask-yes-r1")?.Nm() == "Yes, once" && ById(obw, "own-ask-no-r1")?.Nm() == "No"
            && ById(obw, "own-ask-why-r1").Nm() == "Turtle asks first because it looks like paying or buying.";
        Rec("own browser: a risky step with Yes, once / No and why Turtle asks", riskyOk, $"\"{ById(obw, "own-ask-q-r1").Nm()}\"");
        var approve = ById(obw, "own-ask-yes-b1");
        var limits = ById(obw, "own-ask-limits-b1").Nm();
        var typed = ById(obw, "own-ask-typed-b1").Nm();
        bool batchOk = ById(obw, "own-ask-q-b1").Nm() == "Shelly asks to do a batch job in your browser: send the 3 emails in leads.csv"
            && approve?.Nm() == "Approve the whole batch" && ById(obw, "own-ask-no-b1")?.Nm() == "No"
            && limits.Contains("belongs to this job", StringComparison.Ordinal) && limits.Contains("24 hours pass", StringComparison.Ordinal)
            && limits.Contains("press Stop", StringComparison.Ordinal)
            && typed.StartsWith("Still asks you each time for: paying or buying", StringComparison.Ordinal) && typed.Contains("Up to 3 actions", StringComparison.Ordinal)
            && Find(obw, "own-ask-once-b1") == null && Find(obw, "own-ask-always-b1") == null;
        Rec("own browser: a batch card has ONE \"Approve the whole batch\", what it covers and how long the approval lasts",
            batchOk, $"limits \"{limits}\", scope \"{typed}\"");
        ById(obw, "own-ask-more-b1")?.Click(true);
        var learn = Wait(() => ById(obw, "own-ask-learn-b1") is { } x && x.Nm().Length > 0 ? x : null, 4);
        Rec("own browser: Learn more on the batch says cancelling is covered and the approval belongs to the job",
            learn != null && learn.Nm().Contains("cancelling", StringComparison.Ordinal) && learn.Nm().Contains("belongs to the job", StringComparison.Ordinal),
            $"\"{learn?.Nm()}\"", critical: false);
        Shot(obw, "window-own-browser");
        approve = InView(obw, "own-ask-yes-b1");
        approve?.Click(true);
        bool approved = WaitRan(5, "browser", "own", "answer", "b1", "yes");
        bool cardGone = WaitTrue(() => Find(obw, "own-ask-b1") == null, 5);
        var batchLine = Wait(() => Find(obw, "own-browser-line") is { } x && x.Nm().StartsWith("Batch:", StringComparison.Ordinal) ? x : null, 5);
        Rec("own browser: Approve the whole batch runs `browser own answer b1 yes` once; the card goes and the batch line shows",
            approved && cardGone && batchLine?.Nm() == "Batch: send the 3 emails in leads.csv on mail.example.com (0 of 3 done)"
            && Commands().Count(c => c.Length > 3 && c[0] == "browser" && c[2] == "answer") == 1,
            $"ran {approved}, card gone {cardGone}, line \"{batchLine?.Nm()}\"");
        var job = Wait(() => Find(obw, "approved-job-0"), 4);
        Rec("own browser: the approved job is listed in Now's Approved jobs with where it stands (Mac 0.2.4), not as a grey line under the bar",
            job?.Nm() == "Batch: send the 3 emails in leads.csv on mail.example.com (0 of 3 done)" && Find(obw, "own-browser-batch-0") == null,
            $"\"{job?.Nm()}\"", critical: false);
        InView(obw, "own-ask-once-s1")?.Click(true);
        Rec("own browser: Allow once runs `browser own answer s1 once`", WaitRan(5, "browser", "own", "answer", "s1", "once"), "");
        InView(obw, "own-browser-stop")?.Click(true);
        bool stopped = WaitRan(5, "browser", "own", "stop");
        var stopSaid = Wait(() => Find(obw, "own-browser-stopped"), 5);
        bool asksGone = WaitTrue(() => Find(obw, "own-ask-r1") == null, 4);
        Rec("own browser: Stop runs `browser own stop`; the bar says you pressed Stop and the questions go",
            stopped && stopSaid.Nm() == "Shelly is not using your browser (you pressed Stop)." && asksGone, $"\"{stopSaid.Nm()}\"");
        InView(obw, "own-browser-resume")?.Click(true);
        bool resumed = WaitRan(5, "browser", "own", "resume") && WaitTrue(() => Find(obw, "own-browser-stopped") == null, 5);
        Rec("own browser: Resume runs `browser own resume`", resumed, "");
    }
    else Rec("own browser: the window shows (own-browser sample)", false, Diag(ob));
    if (!ob.HasExited) ob.Kill(true);
}

// ---------------------------------------------------------------- 7. a PC WITH the installer's admin step (W8): the
// toolkit says offline_tasks ready and lets "Use your own browser" be switched. Safety says what such tasks can reach
// (the separate hidden account, the name-lookup limit) and has no safe-mode refusal line; the browser alert's Stop is
// on and runs `browser own stop`; the switch is pressable and runs `turtle capabilities on own_browser`
{
    var okSample = Path.Combine(outDir, "sample_offline_ready.json");
    var j = System.Text.Json.Nodes.JsonNode.Parse(File.ReadAllText(sample))!;
    j["sample_own_browser"]!["offline_tasks"] = System.Text.Json.Nodes.JsonNode.Parse("{\"ready\": true, \"why\": \"\"}");
    foreach (var row in j["sample_own_browser"]!["capabilities"]!.AsArray().OfType<System.Text.Json.Nodes.JsonObject>())
        if ((string?)row["id"] == "own_browser") { row["can_switch"] = true; row["status"] = "off"; row["on"] = false; }
    j["sample_own_browser"]!["state"]!["enabled"] = false;      // off at first: the person switches it on here
    File.WriteAllText(okSample, j.ToJsonString());
    Thread.Sleep(1500);                                 // one app per sample: the last one's tray window must be gone
    var ok7 = StartWith(okSample, "--show");
    var w7 = Wait(() => TurtleWindow(ok7.Id), 10);
    AutomationElement? Settings7() => desktop.FindAllChildren(cf => cf.ByProcessId(ok7.Id).And(cf.ByControlType(ControlType.Window)))
        .FirstOrDefault(w => w.Nm() == "Settings" && !w.IsOffscreen);
    if (w7 != null)
    {
        try { w7.SetForeground(); } catch (Exception) { }
        Thread.Sleep(800);
        ById(w7, "safety-alert-open")?.Click(true);
        var s7 = Wait(Settings7, 6);
        if (s7 != null)
        {
            // the Safety place redraws once the capabilities (with offline_tasks) are read
            var ready = Wait(() => Enumerable.Range(0, 10).Select(i => Find(s7, $"safety-windows-{i}")?.Nm() ?? "")
                .Any(t => t.Contains("separate hidden Windows account", StringComparison.Ordinal)) ? "yes" : null, 10) != null;
            var texts = Enumerable.Range(0, 10).Select(i => Find(s7, $"safety-windows-{i}")?.Nm() ?? "").ToList();
            bool lookups = texts.Any(t => t.Contains("look up web addresses by name", StringComparison.Ordinal));
            bool noRefusal = !texts.Any(t => t.Contains("refused on this PC", StringComparison.Ordinal));
            Rec("admin step done: Safety says tasks without internet run as a separate hidden account, with the name-lookup limit, and no refusal",
                ready && lookups && noRefusal && WaitRan(4, "turtle", "capabilities", "--json"), $"account {ready}, lookups {lookups}, no refusal {noRefusal}");
            bool noSafeLine = Wait(() => ById(s7, "clear-taint-researcher"), 4) != null && Find(s7, "safe-mode-windows") == null;
            Rec("admin step done: In safe mode lists the helper without the 'starts no tasks' line", noSafeLine, "");
            var stop = InView(s7, "alert-a4-stop-browser");
            bool stopOn = stop is { IsEnabled: true } && Find(s7, "alert-a4-refused") == null;
            stop?.Click(true);
            bool stopRan = WaitRan(5, "browser", "own", "stop");
            var said7 = Wait(() => Find(s7, "alert-a4-done") is { } x && x.Nm().Length > 0 ? x : null, 5);
            Rec("admin step done: the browser alert's Stop is on and runs `browser own stop`; the card says Shelly stopped",
                stopOn && stopRan && said7?.Nm() == "Shelly stopped using your browser.", $"on {stopOn}, ran {stopRan}, \"{said7?.Nm()}\"");
            Shot(s7, "settings-safety-offline-ready");
            var sw7 = InView(s7, "own-browser-switch");
            bool wasOff = sw7?.Patterns.Toggle.PatternOrDefault?.ToggleState.ValueOrDefault == ToggleState.Off;
            bool enabled = wasOff && sw7 is { IsEnabled: true } && Find(s7, "own-browser-refused") is null or { IsOffscreen: true }
                && (Find(s7, "own-browser-refused")?.Nm() ?? "") == "";
            // a real click on the toggle's knob; the switch's Toggle as a fallback, said in the detail
            if (sw7 != null)
            {
                var r7 = sw7.BoundingRectangle;
                Mouse.Click(new Point(r7.Left + 22, r7.Bottom - 14));      // the knob (left, under the header)
            }
            bool switched = WaitRan(5, "turtle", "capabilities", "on", "own_browser");
            string how7 = "click";
            if (!switched && sw7 != null)
            {
                try { sw7.Patterns.Toggle.Pattern.Toggle(); how7 = "Toggle pattern"; } catch (Exception e) { how7 = "toggle failed: " + e.Message; }
                switched = WaitRan(5, "turtle", "capabilities", "on", "own_browser");
            }
            Rec("admin step done: Use your own browser can be switched on (runs `turtle capabilities on own_browser`), no refusal line",
                enabled && switched, $"enabled {sw7?.IsEnabled}, no refusal {enabled}, ran {switched} by {how7}, state {sw7?.Patterns.Toggle.PatternOrDefault?.ToggleState.ValueOrDefault}");
            if (Settings7() is { } shot7) { ById(shot7, "own-browser-switch"); Shot(shot7, "settings-own-browser-offline-ready"); }
        }
        else Rec("admin step done: the window's Open opens Settings", false, Diag(ok7));
    }
    else Rec("admin step done: the window shows (offline-ready sample)", false, Diag(ok7));
    if (!ok7.HasExited) ok7.Kill(true);
}

Finish();
return allOk ? 0 : 1;

void Finish()
{
    var report = new { ok = allOk, steps, commands = Commands() };
    File.WriteAllText(Path.Combine(outDir, "ui-check.json"), JsonSerializer.Serialize(report, new JsonSerializerOptions { WriteIndented = true }));
    Console.WriteLine($"ui-check: {(allOk ? "PASS" : "FAIL")} ({steps.Count(s => (bool)s["ok"])}/{steps.Count} steps ok)");
}

static class ElementName
{
    /// The element's accessible name, "" when UI Automation does not report one (WinUI's unnamed groups).
    public static string Nm(this AutomationElement? e)
    {
        if (e == null) return "";
        try { return e.Properties.Name.ValueOrDefault ?? ""; } catch (Exception) { return ""; }
    }
}
