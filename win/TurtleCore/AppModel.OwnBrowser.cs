using System.Text.Json.Nodes;

namespace TurtleCore;

/// "Use your own browser" in the app model (W8; the Mac AppModel's readOwnBrowser / answerOwnBrowser / stopOwnBrowser
/// / resumeOwnBrowser, the capability switch, and its tick). Every action is one `organism browser own ...` (or
/// `turtle capabilities ...`), as the Mac runs it. Called on the UI thread; each await comes back to it.
public sealed partial class AppModel
{
    /// The broker's `app-state` while it is switched on (null otherwise: no bar, no cards), and its red line.
    public OwnBrowserState? OwnBrowserNow { get; private set; }
    public string? OwnBrowserNote { get; private set; }
    /// The two capability rows (null until read): "own_browser" and "own_browser_cloud".
    public CapabilityRow? OwnBrowserCap { get; private set; }
    public CapabilityRow? OwnBrowserCloudCap { get; private set; }
    /// Tasks without internet on this PC (the toolkit's offline_tasks; null until read = not ready).
    public OfflineTasks? OfflineTasksNow { get; private set; }
    public bool OfflineReady => OfflineTasksNow?.Ready == true;
    public string? CapabilitiesNote { get; private set; }
    /// What the helper install said ("The helper is installed for Chrome and Edge."), and the folder it reported.
    public string? HelperLine { get; private set; }
    public string? HelperFolder { get; private set; }
    public bool OwnBrowserBusy { get; private set; }
    /// The extension folder to load in the browser: the broker's word, else what the helper install reported.
    public string? ExtensionFolder => OwnBrowserNow?.ExtensionFolder ?? HelperFolder;
    int ownBrowserTick;
    bool ownBrowserReading;
    JsonObject? sampleOwnBrowser;

    bool OwnReady => Preview || Toolkit.Organism != null;

    /// The toolkit's refusal in its own words (`browser own` prints {"ok": false, "error": ...}).
    static string Why(CommandResult r)
    {
        if (r.TimedOut) return "Turtle took too long to answer. Try again in a moment.";
        foreach (var t in Toolkit.JsonCandidates(r.Out))
            if (MJ.Parse(t) is JsonObject o && MJ.S(o, "error") is string e && e.Length > 0) return CommandResult.Plain(e);
        var m = r.Message;
        return m.Length == 0 ? "Turtle didn't respond. Try again in a moment." : m;
    }

    /// `browser own app-state`: kept while it is switched on or still has questions or approved jobs (OwnBrowser.Keep).
    public async Task ReadOwnBrowser()
    {
        if (!OwnReady) return;
        if (ownBrowserReading) { ownBrowserAgain = true; return; }   // read again after the one in flight (review m3)
        ownBrowserReading = true;
        try
        {
            do
            {
                ownBrowserAgain = false;
                var r = await Toolkit.Run(OwnBrowser.StateArgs, TimeSpan.FromSeconds(30));
                OwnBrowserState? s = null;
                if (r.Ok) foreach (var t in Toolkit.JsonCandidates(r.Out)) if ((s = OwnBrowserState.Parse(t)) != null) break;
                if (!r.Ok && s == null && OwnBrowserNow != null) continue;   // a failed read keeps the last state (m6)
                // shown while it is on, and whenever something still waits for an answer or an approved job is open
                // (the Mac's readOwnBrowser, 0.2.4)
                var keep = OwnBrowser.Keep(s) ? s : null;
                if (keep?.Key() != OwnBrowserNow?.Key()) { OwnBrowserNow = keep; Fire(); }
            } while (ownBrowserAgain);
        }
        finally { ownBrowserReading = false; }
    }

    readonly HashSet<string> answeredAsks = new();
    bool ownBrowserAgain;

    async Task OwnAct(IReadOnlyList<string> args, Func<string, string> note, bool isStop = false)
    {
        if (!OwnReady) return;
        if (!isStop && OwnBrowserBusy) return;            // one answer at a time: no double click (review m4)
        if (!isStop) OwnBrowserBusy = true;
        Fire();
        try
        {
            var r = await Toolkit.Run(args, TimeSpan.FromSeconds(30));
            OwnBrowserNote = r.Ok ? null : note(Why(r));
        }
        finally { if (!isStop) OwnBrowserBusy = false; }
        await ReadOwnBrowser();
        Fire();
    }

    /// The person's answer to a card: site once | always | never; risky yes | no; batch yes | no.
    public async Task AnswerOwnBrowser(string id, string choice)
    {
        if (!answeredAsks.Add(id)) return;                        // each ask is answered once (a failed one may retry)
        await OwnAct(OwnBrowser.AnswerArgs(id, choice), w => OwnBrowser.AnswerNote(TurtleName, w));
        if (OwnBrowserNote != null) answeredAsks.Remove(id);
    }

    /// Stop: Turtle lets go of the browser now, every approved batch ends, open questions go; stays off until Resume.
    public Task StopOwnBrowser() => OwnAct(OwnBrowser.StopArgs, w => OwnBrowser.StopNote(TurtleName, w), isStop: true);
    public Task ResumeOwnBrowser() => OwnAct(OwnBrowser.ResumeArgs, w => OwnBrowser.OtherNote(TurtleName, w));
    public Task ForgetOwnBrowserSite(string site) => OwnAct(OwnBrowser.ForgetArgs(site), w => OwnBrowser.OtherNote(TurtleName, w));

    /// Install the helper (host.py install: the manifest in AppData\Local, keys for Chrome and Edge, the extension
    /// folder). The app's own verb, never a task's.
    public async Task InstallOwnBrowserHelper()
    {
        if (!OwnReady) return;
        OwnBrowserBusy = true;
        HelperLine = null;
        Fire();
        try
        {
            var r = await Toolkit.Run(OwnBrowser.InstallArgs, TimeSpan.FromSeconds(60));
            JsonObject? o = null;
            foreach (var t in Toolkit.JsonCandidates(r.Out)) if ((o = MJ.Parse(t)) != null) break;
            if (r.Ok && o != null && MJ.B(o, "ok") != false)
            {
                HelperLine = OwnBrowserWin.InstalledLine(o);
                HelperFolder = MJ.S(o, "extension_folder") ?? HelperFolder;
                OwnBrowserNote = null;
            }
            else OwnBrowserNote = "The helper could not be installed: " + Why(r);
        }
        finally { OwnBrowserBusy = false; }
        await ReadOwnBrowser();
        Fire();
    }

    /// `turtle capabilities --json`: the two rows this app shows.
    public async Task LoadCapabilities()
    {
        if (!OwnReady) return;
        var r = await Toolkit.Run(CapabilityRow.Args(), TimeSpan.FromSeconds(60));
        TakeCapabilities(r);
        Fire();
    }

    void TakeCapabilities(CommandResult r)
    {
        List<CapabilityRow>? rows = null;
        string? text = null;
        if (r.Ok) foreach (var t in Toolkit.JsonCandidates(r.Out)) if ((rows = CapabilityRow.ParseList(t)) != null) { text = t; break; }
        if (rows == null)
        {
            CapabilitiesNote = "What Turtle can do couldn't be read: " + Why(r);
            OfflineTasksNow = null;              // unknown again: not ready (never the last "ready"; review r2 m5)
            return;
        }
        CapabilitiesNote = null;
        OfflineTasksNow = OfflineTasks.Parse(text!);     // absent (an older toolkit) = not ready
        OwnBrowserCap = rows.FirstOrDefault(x => x.Id == "own_browser");
        OwnBrowserCloudCap = rows.FirstOrDefault(x => x.Id == "own_browser_cloud");
    }

    /// The switch (only where the toolkit lets it be switched). On: the toolkit also installs the helper and resumes;
    /// off: Turtle lets go of the browser now.
    public async Task SetOwnBrowserCapability(string id, bool on)
    {
        if (!OwnReady) return;
        var row = id == "own_browser" ? OwnBrowserCap : OwnBrowserCloudCap;
        if (!OwnBrowserWin.CanSwitch(row, OfflineReady)) return;
        OwnBrowserBusy = true;
        Fire();
        try
        {
            var r = await Toolkit.Run(CapabilityRow.Args(id, on), TimeSpan.FromSeconds(60));
            if (!r.Ok) CapabilitiesNote = "That didn't work: " + Why(r);
            else
            {
                CapabilitiesNote = null;
                var back = await Toolkit.Run(CapabilityRow.Args(), TimeSpan.FromSeconds(60));
                TakeCapabilities(back);
            }
        }
        finally { OwnBrowserBusy = false; }
        await ReadOwnBrowser();
        Fire();
    }

    /// Every 5 s while it is on (the bar, Stop and the cards stay current), about once a minute otherwise (the Mac's tick).
    public async Task OwnBrowserTick()
    {
        ownBrowserTick++;
        bool on = OwnBrowserCap?.On == true;
        if (on || OwnBrowserNow != null || ownBrowserTick % 12 == 5) await ReadOwnBrowser();
        if (ownBrowserTick % 120 == 7) await LoadCapabilities();       // the switch changed elsewhere (about every 10 min)
    }

    // ---- sample mode (`sample_own_browser`: {state, capabilities}); the UI check sees each button's one command

    void LoadSampleOwnBrowser(string text)
    {
        try { sampleOwnBrowser = JsonNode.Parse(text)?["sample_own_browser"]?.DeepClone() as JsonObject; }
        catch (System.Text.Json.JsonException) { sampleOwnBrowser = null; }
    }

    CommandResult SampleOwnBrowserReply(IReadOnlyList<string> a)
    {
        static CommandResult Ok(JsonNode? n) => new(0, n?.ToJsonString() ?? "{}", "", false);
        static CommandResult No(string why) => new(1, new JsonObject { ["ok"] = false, ["error"] = why }.ToJsonString(), "", false);
        var so = sampleOwnBrowser;
        if (so == null) return No("the person has not switched on 'Use your own browser'");
        var st = so["state"] as JsonObject ?? new JsonObject();
        so["state"] = st;
        var asks = st["asks"] as JsonArray ?? new JsonArray();
        st["asks"] = asks;
        switch (a.Count > 2 ? a[2] : "")
        {
            case "app-state":
                var o = (JsonObject)st.DeepClone();
                o["ok"] = true;
                return Ok(o);
            case "answer" when a.Count > 4:
                var ask = asks.OfType<JsonObject>().FirstOrDefault(x => MJ.S(x, "id") == a[3]);
                if (ask == null) return No("no such question (it may have expired)");
                asks.Remove(ask);
                if (MJ.S(ask, "kind") == "batch" && a[4] == "yes" && ask["sample_batch"] is JsonObject b)
                    (st["batches"] as JsonArray ?? (JsonArray)(st["batches"] = new JsonArray())).Add(b.DeepClone());
                if (MJ.S(ask, "kind") == "site" && a[4] is "always" or "never" && MJ.S(ask, "site") is string site)
                    (st["sites"] as JsonObject ?? (JsonObject)(st["sites"] = new JsonObject()))[site] = a[4];
                return Ok(new JsonObject { ["ok"] = true });
            case "stop":
                st["stopped"] = true; st["asks"] = new JsonArray(); st["batches"] = new JsonArray(); st["driving"] = 0;
                return Ok(new JsonObject { ["ok"] = true, ["stopping"] = true });
            case "resume": st["stopped"] = false; return Ok(new JsonObject { ["ok"] = true });
            case "forget-site" when a.Count > 3:
                (st["sites"] as JsonObject)?.Remove(a[3]);
                return Ok(new JsonObject { ["ok"] = true });
            case "install-host":
                return Ok(so["install"]?.DeepClone() ?? new JsonObject { ["ok"] = true });
        }
        return No("usage: answer <id> <once|always|no|yes>; forget-site <site>");
    }

    CommandResult SampleCapabilitiesReply(IReadOnlyList<string> a)
    {
        var so = sampleOwnBrowser;
        var rows = so?["capabilities"] as JsonArray;
        if (rows == null) return new CommandResult(0, "{\"capabilities\": []}", "", false);
        var reply = new JsonObject { ["capabilities"] = rows.DeepClone() };
        if (so!["offline_tasks"] is JsonObject ot) reply["offline_tasks"] = ot.DeepClone();
        if (a.Count > 3 && a[2] is "on" or "off")
        {
            var on = a[2] == "on";
            if (rows.OfType<JsonObject>().FirstOrDefault(x => MJ.S(x, "id") == a[3]) is JsonObject row)
            {
                row["on"] = on;
                row["status"] = on ? "works" : "off";
            }
            if (a[3] == "own_browser" && so!["state"] is JsonObject st) st["enabled"] = on;
            if (a[3] == "own_browser" && rows.OfType<JsonObject>().FirstOrDefault(x => MJ.S(x, "id") == "own_browser_cloud") is JsonObject cl)
                cl["can_switch"] = on;
        }
        reply["capabilities"] = rows.DeepClone();
        return new CommandResult(0, reply.ToJsonString(), "", false);
    }
}
