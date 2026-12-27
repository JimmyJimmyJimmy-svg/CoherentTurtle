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

Process Start(params string[] extra)
{
    var psi = new ProcessStartInfo(exe) { UseShellExecute = false };
    foreach (var a in new[] { "--sample", sample, "--record", record }.Concat(extra)) psi.ArgumentList.Add(a);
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
    ("turtle-name", "Shelly"), ("mood", "Needs you"), ("snapshots", "Snapshots"), ("safety", "Safety, 2 alerts"),
    ("mesh", "Mesh"), ("tabs", "Show"), ("tab-now", "Now"), ("tab-loops", "Loops"), ("tab-artifacts", "Artifacts (2)"),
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
var snap = Find(tw, "snapshots");
var safe = Find(tw, "safety");
if (snap != null && safe != null)
{
    var a = snap.BoundingRectangle; var b = safe.BoundingRectangle;
    var nameRect = Find(tw, "turtle-name")?.BoundingRectangle ?? Rectangle.Empty;
    Rec("Snapshots and Safety side by side, under the name", Math.Abs((a.Top + a.Bottom) / 2 - (b.Top + b.Bottom) / 2) < 4 && a.Top >= nameRect.Bottom,
        $"Snapshots {a}, Safety {b}, name {nameRect}");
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

// places: Safety and Snapshots open in this same window; Loops and Artifacts tabs
ById(tw, "safety")?.Click(true);
bool sp = Wait(() => ById(tw, "safety-place"), 4) != null && Wait(() => ById(tw, "alert-a1"), 2) != null;
Rec("Safety opens its place in this window, with the alerts", sp && ById(tw, "tabs") is null or { IsOffscreen: true }, $"place {sp}");
Shot(tw, "safety-light");
ById(tw, "safety")?.Click(true);
Rec("Safety again goes back", WaitTrue(() => ById(tw, "safety-place") == null && ById(tw, "tab-now") is { IsOffscreen: false }, 4), "");
ById(tw, "snapshots")?.Click(true);
Rec("Snapshots opens its place in this window", Wait(() => ById(tw, "snapshots-place"), 4) != null, "");
ById(tw, "back")?.Click(true);
Rec("Back returns to the tabs", WaitTrue(() => ById(tw, "snapshots-place") == null, 4), "");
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
if (TurtleWindow(app.Id) is { } aw) Shot(aw, "artifacts");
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
ById(tw, "filter-shared")?.Click(true);
Rec("Artifacts: Shared with me reads `--which shared`", WaitRan(5, "turtle", "artifacts", "--json", "--limit", "21", "--which", "shared")
    && WaitTrue(() => ById(tw, "artifacts-empty") != null, 4), "");
ById(tw, "filter-all")?.Click(true);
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

// [W6b-2b snapshots] Snapshots + password steps (unit: Snapshots)

// [W6b-2b safety] Safety actions steps (unit: Safety)

// [W6b-2b settings] Settings + model choice + Advanced steps (unit: Settings)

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
