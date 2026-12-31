using System.Text.Json.Nodes;
using TurtleCore;

/// W8 unit tests: "Use your own browser" on Windows. The decisions the Mac also makes are shared parity cases
/// (tests/parity/own_browser.json); these are the Windows-only ones: the switch's honest state (today's toolkit and
/// Windows' refusal), the card's buttons and batch limits, the setup words, damaged answers, and the sample model's
/// flows the UI check relies on (every button runs exactly one command).
static class OwnBrowserTests
{
    static OwnBrowserState.Ask Ask(string json) => OwnBrowserState.From(JsonNode.Parse("{\"asks\":[" + json + "]}")!.AsObject()).Asks[0];

    public static void Run(Action<bool, string> check, string root)
    {
        // ---- the switch: honest about Windows
        check(OwnBrowserWin.RefusedLine(false) == SafetyWindows.StopBrowserRefused, "the refusal sentence is Safety's, one source");
        check(OwnBrowserWin.RefusedLine(true) == null, "no refusal once turns can run offline");
        // offline_tasks: the toolkit's word on the installer's admin step; absent or damaged = not ready (fail closed)
        check(OfflineTasks.Parse("""{"capabilities":[],"offline_tasks":{"ready":true,"why":""}}""") is { Ready: true }
              && OfflineTasks.Parse("""{"capabilities":[]}""") == null
              && OfflineTasks.Parse("""{"offline_tasks":{"ready":"yes"}}""") is { Ready: false }
              && OfflineTasks.Parse("""{"offline_tasks":[true]}""") == null && OfflineTasks.Parse("nope") == null,
              "offline_tasks: only a real true is ready");
        check(OwnBrowserWin.AllowLine(null) == OfflineTasks.NotSetUp
              && OwnBrowserWin.AllowLine(new(false, "the tasks account is not set up (one administrator step)")) == OfflineTasks.NotSetUp
              && OwnBrowserWin.AllowLine(new(false, "Windows Firewall is off for a network profile")) == OfflineTasks.FirewallOff
              && OwnBrowserWin.AllowLine(new(false, "the firewall rule for the tasks account is missing")) == OfflineTasks.Changed,
              "offline_tasks: the reason in plain words (set up / firewall off / not complete)");
        foreach (var t in new[] { OfflineTasks.NotSetUp, OfflineTasks.FirewallOff, OfflineTasks.Changed })
            foreach (var word in new[] { "SID", "rule", "account", "token", "kit" })
                check(!System.Text.RegularExpressions.Regex.IsMatch(t, @"\b" + word + @"\b"), $"offline_tasks words: no \"{word}\" in: {t}");
        // today's toolkit on Windows (access.py: mac only): not switchable, off, "Not on this PC yet"
        var today = CapabilityRow.ParseList("""{"capabilities":[{"id":"files","on":true},{"id":"own_browser","name":"Use your own browser","on":false,"can_switch":false,"status":"not_on_this_mac","detail":"x"},{"id":"own_browser_cloud","on":false,"can_switch":false,"status":"not_on_this_mac"}]}""")!;
        var row = today.First(r => r.Id == "own_browser");
        check(!OwnBrowserWin.CanSwitch(row, false) && !OwnBrowserWin.IsOn(row, null, false) && !OwnBrowserWin.CanSwitch(row, true)
              && OwnBrowserWin.StatusWord(row) == "Not on this PC yet",
              "today's toolkit: the switch is off and cannot be pressed, and says why");
        var later = CapabilityRow.ParseList("""{"capabilities":[{"id":"own_browser","on":true,"can_switch":true,"status":"works"}]}""")![0];
        check(OwnBrowserWin.CanSwitch(later, true) && OwnBrowserWin.IsOn(later, null, true)
              && OwnBrowserWin.StatusWord(later) == "Works", "a toolkit that allows it, once turns can run offline: switchable, on");
        check(!OwnBrowserWin.CanSwitch(later, false) && !OwnBrowserWin.IsOn(later, null, false)
              && !OwnBrowserWin.IsOn(later, OwnBrowserState.Parse("""{"enabled": true}"""), false),
              "while Windows refuses browser turns: never pressable or shown on, whatever the toolkit or broker says (review W8 M2)");
        check(!OwnBrowserWin.IsOn(later, OwnBrowserState.Parse("""{"enabled":false}"""), true), "the broker's own word wins over the row");
        check(OwnBrowserWin.StatusWord(null) == "Reading..." && !OwnBrowserWin.CanSwitch(null, true), "not read yet: Reading..., not switchable");
        check(CapabilityRow.ParseList("""{"other":1}""") == null && CapabilityRow.ParseList("nope") == null, "capabilities: not a list is null");
        check(CapabilityRow.ParseList("""{"capabilities":[{"id":3},{"on":true},{"id":"own_browser","can_switch":"yes"}]}""") is { Count: 1 } bad
              && !OwnBrowserWin.CanSwitch(bad[0], true), "capabilities: a wrong-typed can_switch is not a yes");

        // ---- cards: buttons, limits, learn more
        var site = Ask("""{"id":"s1","kind":"site","site":"mail.example.com"}""");
        var risky = Ask("""{"id":"r1","kind":"risky","site":"shop.example.com","why":"it may pay","url":"https://shop.example.com/cart"}""");
        var batch = Ask("""{"id":"b1","kind":"batch","what":"do a batch job: send 3 emails","typed":"Still asks you each time for: paying or buying. Where: mail.example.com."}""");
        var oldBatch = Ask("""{"id":"b2","kind":"batch","what":"do a batch job: x"}""");
        check(OwnBrowser.Buttons(site).Select(b => b.Choice).SequenceEqual(new[] { "once", "always", "never" })
              && OwnBrowser.Buttons(site)[0].Label == "Allow once", "site card: Allow once, Always, Never (the Mac's)");
        check(OwnBrowser.Buttons(risky).Select(b => b.Label).SequenceEqual(new[] { "Yes, once", "No" }), "risky card: Yes, once / No");
        check(OwnBrowser.Buttons(batch).Select(b => (b.Label, b.Choice)).SequenceEqual(new[] { ("Approve the whole batch", "yes"), ("No", "no") }),
              "batch card: ONE yes for the whole job");
        check(OwnBrowser.WhyLine(risky) == "Turtle asks first because it may pay." && OwnBrowser.WhyLine(site) == null, "why line only on a risky step");
        var lim = OwnBrowser.BatchLimitLines(batch);
        check(lim.Count == 1 && lim[0].Contains("belongs to this job", StringComparison.Ordinal) && lim[0].Contains("24 hours", StringComparison.Ordinal)
              && lim[0].Contains("press Stop", StringComparison.Ordinal) && lim[0].Contains("later sessions", StringComparison.Ordinal),
              "batch limits: belongs to the job, later sessions continue it, ends at used up / Stop / 24 hours");
        var limOld = OwnBrowser.BatchLimitLines(oldBatch);
        check(limOld.Count == 2 && limOld[1] == OwnBrowser.BatchStillAsks, "batch from a broker without scope lines: the still-asks line is added");
        check(OwnBrowser.BatchLimitLines(site).Count == 0, "no limits on a site card");
        check(OwnBrowser.LearnMore(batch).Contains("cancelling", StringComparison.Ordinal) && OwnBrowser.LearnMore(batch).Contains("24 hours", StringComparison.Ordinal)
              && !OwnBrowser.LearnMore(batch).Contains("Chrome", StringComparison.Ordinal),
              "batch Learn more: cancelling is covered, it lasts up to 24 hours, no 'Chrome'");
        check(OwnBrowser.LearnMore(risky).EndsWith("The page was https://shop.example.com/cart.", StringComparison.Ordinal), "risky Learn more names the page");
        check(OwnBrowser.Shown("a\u202eb\nc") == "ab c", "broker text is shown without direction marks, on one line");

        // ---- the bar line
        var st = OwnBrowserState.Parse("""{"enabled":true,"asks":[{"id":"x","kind":"site"}],"batches":[{"what":"w","sites":["any"],"count":2,"used":1}]}""")!;
        check(OwnBrowser.BarLine(st, "Shelly") == "Batch: w on any site (1 of 2 done)", "bar: a running batch before waiting");
        check(OwnBrowser.BarLine(OwnBrowserState.Parse("""{"enabled":true,"asks":[{"id":"x"}]}"""), "Shelly") == "Shelly is waiting for your answer about your browser",
              "bar: waiting for an answer");
        check(OwnBrowser.BarLine(OwnBrowserState.Parse("""{"enabled":true,"stopped":true,"driving":2}"""), "Shelly") == null
              && OwnBrowser.StoppedLine("Shelly") == "Shelly is not using your browser (you pressed Stop).", "bar: stopped says so instead");
        check(OwnBrowser.BarLine(OwnBrowserState.Parse("""{"enabled":true}"""), "Shelly") == null, "bar: nothing to say, nothing shown");
        check(OwnBrowser.SiteWord("always") == "allowed" && OwnBrowser.SiteWord("never") == "not allowed", "site words as the Mac");
        check(OwnBrowser.ActivityLine(new OwnBrowserState.Row { Ts = "t", Site = "s", Action = "a", Result = "r" }) == "t  s  a  r", "activity line as the Mac");

        // ---- 0.2.3-0.2.5 (the Mac's 0.2.4 OwnBrowser): One's cards and jobs, Approved jobs, the waiting line, what is kept
        var one = Ask("""{"id":"o1","kind":"one","site":"One","what":"add 3 people to the CRM","typed":"Ann, Bob, Dee"}""");
        check(OwnBrowser.Question(one, "Shelly") == "Shelly wants to make a change in One: add 3 people to the CRM."
              && OwnBrowser.TypedLine(one) == "Ann, Bob, Dee"
              && OwnBrowser.Buttons(one).Select(b => (b.Label, b.Choice)).SequenceEqual(new[] { ("Yes, this change", "yes"), ("No", "no") })
              && OwnBrowser.LearnMore(one).Contains("covers exactly the change shown", StringComparison.Ordinal),
              "a One card (Mac only today) still reads plainly: question, what it changes, Yes, this change / No");
        check(OwnBrowser.Question(Ask("""{"id":"b9","kind":"batch","site":"One","what":"do a batch job: research 5"}"""), "Shelly")
              == "Shelly asks to do a batch job in One: research 5", "a batch in One says in One");
        var jobs = OwnBrowserState.Parse("""{"enabled":true,"batches":[{"what":"a","sites":["x.example.com"],"count":3,"used":1},{"what":"b","sites":["any"],"count":2,"used":2},{"what":"One job","sites":[],"count":4,"used":0}]}""")!;
        check(OwnBrowser.BatchLines(jobs).Count == 2 && OwnBrowser.OpenBatchLines(jobs).SequenceEqual(new[] { "Batch: a on x.example.com (1 of 3 done)" }),
              "Approved jobs: One's jobs (no sites) are no browser line; a finished job drops off");
        check(OwnBrowser.ApprovedJobs(OwnBrowserState.Parse("""{"stopped":true,"batches":[{"what":"a","sites":["any"],"count":3}]}""")).Count == 0
              && OwnBrowser.ApprovedJobs(null).Count == 0, "Approved jobs: none after Stop");
        check(OwnBrowser.WaitingLine(OwnBrowserState.Parse("""{"asks":[{"id":"1","kind":"one"},{"id":"2","site":"One"}]}"""), "Shelly") == "Shelly is waiting for your answer about One"
              && OwnBrowser.WaitingLine(OwnBrowserState.Parse("""{"asks":[{"id":"1","kind":"one"},{"id":"2","kind":"site"}]}"""), "Shelly") == "Shelly is waiting for your answer about your browser"
              && OwnBrowser.WaitingLine(OwnBrowserState.Parse("""{"asks":[]}"""), "Shelly") == null, "waiting line: One only when every question is about One");
        check(OwnBrowser.Keep(OwnBrowserState.Parse("""{"enabled":true}""")) && OwnBrowser.Keep(OwnBrowserState.Parse("""{"enabled":false,"asks":[{"id":"a"}]}"""))
              && OwnBrowser.Keep(OwnBrowserState.Parse("""{"batches":[{"what":"x"}]}""")) && !OwnBrowser.Keep(OwnBrowserState.Parse("""{"enabled":false}"""))
              && !OwnBrowser.Keep(null), "kept while on, or while a question or approved job is open");

        // ---- damaged answers
        check(OwnBrowserState.Parse("not json") == null && OwnBrowserState.Parse("[]") == null, "app-state: not an object is null");
        var dmg = OwnBrowserState.Parse("""{"enabled":"yes","driving":"lots","asks":[{"kind":"site"},{"id":"ok","kind":3}, "x"],"sites":{"a.example.com":1,"b.example.com":"always"},"batches":[{"count":"x","sites":[1]}]}""")!;
        check(dmg.Enabled == null && dmg.Driving == null && dmg.Asks.Count == 1 && dmg.Asks[0].Kind == null && dmg.Sites.Count == 1
              && dmg.Batches.Count == 1 && OwnBrowser.BatchLines(dmg).Count == 0,
              "app-state: wrong-typed fields are null, rows without an id are left out (a job without readable sites is no browser line)");
        bool threw = false;
        try { _ = OwnBrowserState.Parse("""{"enabled": true, "enabled": false}"""); } catch (Exception) { threw = true; }
        check(!threw, "app-state: a repeated key is not a crash");

        // ---- setup words and the browsers' places
        check(OwnBrowserWin.InstalledLine(JsonNode.Parse("""{"registry":["HKCU\\Software\\Google\\Chrome\\NativeMessagingHosts\\to.organism.turtle.browser","HKCU\\Software\\Microsoft\\Edge\\NativeMessagingHosts\\to.organism.turtle.browser"]}""") as JsonObject)
              == "The helper is installed for Chrome and Edge.", "helper: both browsers named");
        check(OwnBrowserWin.InstalledLine(JsonNode.Parse("""{"registry":["HKCU\\Software\\Microsoft\\Edge\\NativeMessagingHosts\\x"]}""") as JsonObject)
              == "The helper is installed for Edge." && OwnBrowserWin.InstalledLine(null) == "The helper is installed for your browser.", "helper: one browser, or none named");
        var env = new Dictionary<string, string?> { ["LOCALAPPDATA"] = @"C:\Users\a\AppData\Local", ["ProgramFiles"] = @"C:\Program Files", ["ProgramFiles(x86)"] = null };
        check(OwnBrowserWin.Candidates("chrome", k => env.GetValueOrDefault(k)).SequenceEqual(new[] {
                @"C:\Users\a\AppData\Local\Google\Chrome\Application\chrome.exe", @"C:\Program Files\Google\Chrome\Application\chrome.exe" })
              && OwnBrowserWin.Candidates("edge", k => env.GetValueOrDefault(k))[0] == @"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
              "browser places: per-user Chrome first; a missing folder is left out");
        check(OwnBrowserWin.ExtensionsPage("edge") == "edge://extensions" && OwnBrowserWin.ExtensionsPage("chrome") == "chrome://extensions", "extensions pages");
        check(!OwnBrowserWin.Detail.Contains("your Mac", StringComparison.Ordinal) && OwnBrowserWin.Detail.Contains("Chrome or Edge", StringComparison.Ordinal),
              "the capability's words name Chrome or Edge");

        // ---- the sample model: each button runs exactly one command and the state follows
        var sample = Path.Combine(root, "win", "UiCheck", "sample_state.json");
        var j = JsonNode.Parse(File.ReadAllText(sample))!.AsObject();
        var asks = j["sample_own_browser"]?["sample_asks"]?.DeepClone() as JsonArray;
        check(asks != null && asks.Count >= 3, "sample: the UI check's questions are in the sample (sample_asks)");
        j["sample_own_browser"]!["state"]!["asks"] = asks;
        var tmp = Path.Combine(Path.GetTempPath(), "w8_sample_" + Guid.NewGuid().ToString("N") + ".json");
        File.WriteAllText(tmp, j.ToJsonString());
        try
        {
            var m = AppModel.Sample(tmp, null);
            int ran0 = m.Toolkit.Ran.Count;
            m.LoadCapabilities().GetAwaiter().GetResult();
            check(m.OwnBrowserCap != null && m.OwnBrowserCloudCap != null && m.Toolkit.Ran.Count == ran0 + 1,
                  "sample: capabilities read with one `turtle capabilities --json`");
            check(!m.OfflineReady && m.OfflineTasksNow == null, "sample: no offline_tasks in the sample = not ready");
            m.ReadOwnBrowser().GetAwaiter().GetResult();
            var s = m.OwnBrowserNow;
            check(s != null && s.Asks.Count == asks!.Count && s.Activity.Count > 0 && s.Sites.Count > 0, "sample: app-state read (asks, sites, activity)");
            var batchAsk = s!.Asks.First(a => a.Kind == "batch");
            int before = m.Toolkit.Ran.Count;
            m.AnswerOwnBrowser(batchAsk.Id, "yes").GetAwaiter().GetResult();
            var cmds = m.Toolkit.Ran.Skip(before).Select(r => string.Join(" ", r.Args)).ToList();
            check(cmds.Count == 2 && cmds[0] == $"browser own answer {batchAsk.Id} yes" && cmds[1] == "browser own app-state",
                  $"sample: Approve the whole batch runs one answer, then reads the state ({string.Join(" | ", cmds)})");
            check(m.OwnBrowserNow!.Asks.All(a => a.Id != batchAsk.Id) && OwnBrowser.BatchLines(m.OwnBrowserNow).Count >= 1,
                  "sample: the batch card goes and the batch line shows");
            m.StopOwnBrowser().GetAwaiter().GetResult();
            check(m.OwnBrowserNow!.Stopped == true && m.OwnBrowserNow.Asks.Count == 0 && m.OwnBrowserNow.Batches.Count == 0,
                  "sample: Stop ends every batch and question");
            m.ResumeOwnBrowser().GetAwaiter().GetResult();
            check(m.OwnBrowserNow!.Stopped == false, "sample: Resume");
            m.AnswerOwnBrowser("nope", "yes").GetAwaiter().GetResult();
            check(m.OwnBrowserNote == "That answer didn't reach Shelly: No such question (it may have expired)", $"sample: a refused answer is said ({m.OwnBrowserNote})");
            m.InstallOwnBrowserHelper().GetAwaiter().GetResult();
            check(m.HelperLine == "The helper is installed for Chrome and Edge." && m.ExtensionFolder != null && m.OwnBrowserNote == null,
                  $"sample: Install the Helper says which browsers ({m.HelperLine})");
            var siteKey = m.OwnBrowserNow!.Sites.Keys.First();
            m.ForgetOwnBrowserSite(siteKey).GetAwaiter().GetResult();
            check(!m.OwnBrowserNow!.Sites.ContainsKey(siteKey), "sample: Forget removes the site");
            int ran1 = m.Toolkit.Ran.Count;
            m.SetOwnBrowserCapability("own_browser", false).GetAwaiter().GetResult();
            check(m.Toolkit.Ran.Count == ran1, "sample: while Windows refuses browser turns the switch runs nothing");
        }
        finally { File.Delete(tmp); }

        // a model whose toolkit says "not switchable" never runs the switch
        var m2 = AppModel.Sample(Path.Combine(root, "win", "UiCheck", "sample_state.json"), null);
        m2.SetOwnBrowserCapability("own_browser", true).GetAwaiter().GetResult();
        check(!m2.Toolkit.Ran.Any(r => r.Args.Count > 2 && r.Args[1] == "capabilities" && r.Args[2] == "on"),
              "the switch runs nothing before the toolkit said it can be switched");
    }
}
