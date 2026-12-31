using System.Text.Json.Nodes;
using TurtleCore;

/// W025: the Mac's 0.2.3-0.2.5-test.1 TurtleCore changes on Windows. Ports of mac/Tests TaskStoryTests (What happened,
/// Copy details, Save logs for support, the person's notice words), NoFakeDoneTests (waiting for your yes, nothing was
/// changed) and BackgroundJobsTests (quiet results decode). The Mac's notification checks (NotificationPlanner) have no
/// Windows twin: the Windows app shows no notifications yet.
static class StoryTests
{
    const string StoryJson = """
    {"ok": true, "turn_id": "2026-12-29T20-02-12Z_root_e93f2a", "asked": "From One: Research",
     "detail": "Find public facts", "minutes": 9.9, "ended": "Finished", "good": true,
     "why": "Its answer was handed back to One.", "where": null,
     "steps": ["Searched the web for x", "Read acme.example"], "more_steps": 2,
     "result": "title: Owner (1 source)", "said": "Handed back.", "notes": null,
     "next": [{"id": "copy", "label": "Copy details"}, {"id": "save_logs", "label": "Save logs for support"}],
     "text": "Task: From One: Research\nHow it ended: Finished"}
    """;

    public static void Run(Action<bool, string> check, string root)
    {
        // ---- TaskStoryTests.testDecodesTheToolkitsStory
        var s = TaskStory.Parse(StoryJson, "x");
        check(s.TurnId == "2026-12-29T20-02-12Z_root_e93f2a" && s.Asked == "From One: Research" && s.Good == true
              && s.Steps?.Count == 2 && s.MoreSteps == 2 && s.Result == "title: Owner (1 source)" && s.Where == null,
              "story: the toolkit's story decodes");
        check(s.Actions.Select(a => a.Id).SequenceEqual(new[] { "copy", "save_logs" }), "story: the toolkit's actions, in order");
        check(s.CopyText.StartsWith("Task: From One: Research", StringComparison.Ordinal), "story: Copy details is the toolkit's text");
        check(s.StepLines.SequenceEqual(new[] { "3. Searched the web for x", "4. Read acme.example" }) && s.StepCount == 4,
              "story: steps are numbered after the ones left out");
        check(s.EndedLine == "Finished · 10 min" && s.WhyHead == "What it did", "story: how it ended, with its length");
        check(TaskStory.Parse("""{"ok":true,"ended":"Did not finish","minutes":0.4,"good":false}""", "t") is { EndedLine: "Did not finish · under a minute", WhyHead: "Why" },
              "story: a short task that did not finish");
        check(TaskStory.Parse("""{"ok":true,"ended":"Finished","minutes":0}""", "t").EndedLine == "Finished", "story: no length when it took none");

        // ---- testUnreadableOrRefusedIsShownNotEmpty
        var a = TaskStory.Parse("not json", "t1");
        check(a.Ok == false && a.Why == StoryWords.Unreadable && a.Actions.Last().Id == "save_logs", "story: unreadable is shown as such, with Save logs");
        var b = TaskStory.Parse("""{"ok": false, "error": "That task is no longer in Turtle's record."}""", "t2");
        check(b.Why == "That task is no longer in Turtle's record." && b.TurnId == "t2" && b.CopyText.Contains("t2", StringComparison.Ordinal),
              "story: the toolkit's refusal is the why; the task id is in Copy details");
        // damaged fields: the rest still shows (lossy, as the other Windows readers)
        var d = TaskStory.Parse("""{"ok":true,"asked":"x","steps":"nope","minutes":"9","next":[{"label":"no id"},{"id":"try_again","label":"Try Again","again":"x"}]}""", "t3");
        check(d.Asked == "x" && d.Steps == null && d.Minutes == null && d.Actions.Select(x => x.Id).SequenceEqual(new[] { "try_again", "copy", "save_logs" }),
              "story: wrong-typed fields are null, an action without an id is left out");
        check(TaskStory.Parse("noise before\n" + StoryJson.Trim(), "x").Asked == "From One: Research", "story: found after other output lines");

        // ---- testCopyAndSaveAlwaysOffered
        var t = new TaskStory { Ok = true, TurnId = "t", Asked = "x", Ended = "Did not finish", Good = false,
            Next = new() { new TaskStory.Action("try_again", "Try Again", "x") } };
        check(t.Actions.Select(x => x.Id).SequenceEqual(new[] { "try_again", "copy", "save_logs" }), "story: Copy details and Save logs always offered");
        check(t.CopyText == "Task: x\nHow it ended: Did not finish\nTask id: t", "story: Copy details made here when the toolkit sent none");

        // ---- testBundleResult
        check(StoryCommands.BundleResult("""{"ok": true, "path": "C:\\Users\\a\\Downloads\\C.zip"}""") is { Path: @"C:\Users\a\Downloads\C.zip", Elsewhere: false },
              "support bundle: the zip's path");
        check(StoryCommands.BundleResult("""{"ok": false, "error": "disk full"}""").Error == "disk full", "support bundle: the toolkit's error");
        check(StoryCommands.BundleResult("").Error != null && StoryCommands.BundleResult("""{"ok":true}""").Error != null, "support bundle: no answer is an error");
        var fb = StoryCommands.BundleResult("""{"ok": true, "path": "C:\\Users\\a\\Turtle\\Support logs\\C.zip", "note": "C:\\Users\\a\\Downloads could not be written (denied); saved in C:\\Users\\a\\Turtle\\Support logs instead"}""");
        check(fb.Elsewhere && StoryWords.Saved(fb.Path!, fb.Elsewhere) == @"Downloads could not be written, so C.zip is saved in C:\Users\a\Turtle\Support logs. Send it to whoever helps you.",
              "support bundle: saved in the Turtle folder instead, and the person is told where");
        check(StoryWords.Saved(@"C:\Users\a\Downloads\C.zip") == "Saved C.zip in Downloads. Send it to whoever helps you.", "support bundle: saved in Downloads");
        check(StoryCommands.SupportBundle("0.2.5").Take(2).SequenceEqual(new[] { "turtle", "support-bundle" })
              && StoryCommands.SupportBundle("0.2.5").SequenceEqual(new[] { "turtle", "support-bundle", "--json", "--app-version", "0.2.5" })
              && StoryCommands.Story("t1").SequenceEqual(new[] { "turtle", "story", "t1", "--json" }), "story and support-bundle command lines");
        check(!StoryWords.LogsHelp.Contains("Finder", StringComparison.Ordinal) && StoryWords.LogsHelp.Contains("File Explorer", StringComparison.Ordinal),
              "Save logs help names File Explorer");
        // the toolkit's flags exist (no fork of the command line)
        var py = File.ReadAllText(Path.Combine(root, "core", "turtle", "turtle.py"));
        check(py.Contains("if cmd == \"story\":", StringComparison.Ordinal) && py.Contains("if cmd == \"support-bundle\":", StringComparison.Ordinal)
              && py.Contains("\"--app-version\"", StringComparison.Ordinal) && py.Contains("fallback_dir=", StringComparison.Ordinal),
              "the toolkit has turtle story, turtle support-bundle --app-version and its Support logs fallback");

        // ---- notices: the person's words and the task (TaskStoryTests notice cases, decode part)
        var st = AppState.Decode("""
        {"notices": [{"ts": "2026-12-29T20:12:11Z", "kind": "held",
          "text": "root made no progress in 6 turns and is held. Look at its HANDOFF.md and walls; give it a clearer task or close the work.",
          "person": "Jimmy paused its own background work: its last 6 sessions changed nothing. Your requests still run.",
          "turn": "2026-12-29T20-02-12Z_root_e93f2a"}, {"ts": "a", "kind": "held", "text": "x is held"}]}
        """);
        var n0 = st.Notices![0];
        check(n0.Shown == n0.Person && !n0.Shown!.Contains("HANDOFF", StringComparison.Ordinal) && n0.Turn == "2026-12-29T20-02-12Z_root_e93f2a",
              "notice: the person's words and the task it is about");
        check(st.Notices[1].Shown == "x is held" && st.Notices[1].Turn == null, "notice: an older toolkit's line is still shown");

        // ---- BackgroundJobsTests (decode; the Windows app posts no notifications)
        var q = AppState.Decode("""{"results": [{"turn_id": "t-bg", "outcome": "ok", "quiet": true}, {"turn_id": "t-own", "outcome": "ok"}]}""");
        check(q.Results![0].Quiet == true && q.Results[1].Quiet == null, "results: quiet background work decodes");

        // ---- NoFakeDoneTests
        var nf = AppState.Decode("""
        {"requests":[
         {"id":"r1","asked":"Add Ann to my CRM","state":"waiting","waiting_on":"approval",
          "reason":"Waiting for your yes: do a batch job: add the people to the CRM."},
         {"id":"r2","asked":"Add Dee to my CRM","state":"stopped","outcome":"declined",
          "reason":"You said no to: do a batch job: add Dee."},
         {"id":"r3","asked":"Add Eve to my CRM","state":"failed","outcome":"no_change",
          "reason":"It ended without making the change you asked for (nothing was changed)."}]}
        """);
        var r = nf.Requests!;
        var now = DateTimeOffset.Parse("2026-12-31T00:00:00Z", System.Globalization.CultureInfo.InvariantCulture);
        check(Presenter.RequestMeta(r[0], null, now) == "Waiting for your yes", "no fake done: waiting for your yes, not a tick");
        check(Presenter.RequestMeta(r[1], null, now).StartsWith("Stopped", StringComparison.Ordinal)
              && Presenter.RequestMeta(r[2], null, now).StartsWith("Did not finish", StringComparison.Ordinal), "no fake done: a no is stopped, nothing changed did not finish");
        check(Presenter.CanAbandon(r[0]), "no fake done: a request waiting for your yes can be abandoned");
        check(Presenter.RequestWhy(r[0]) == "Waiting for your yes: do a batch job: add the people to the CRM."
              && Presenter.RequestWhy(r[1]) == "You said no to: do a batch job: add Dee." && Presenter.RequestWhy(r[2]) == null,
              "no fake done: the plain why under a request you said no to or that waits for your yes");
        check(Presenter.OutcomeText("waiting_for_yes") == "Asked for your yes" && Presenter.OutcomeText("no_change") == "Nothing was changed"
              && Presenter.OutcomeText("continues_after_yes") == "Goes on after your yes", "no fake done: the new outcome words");
        check(!Presenter.IsGood("waiting_for_yes") && !Presenter.IsGood("no_change"), "no fake done: neither is a tick");

        // ---- the sample model: What happened and Save logs run exactly one command each
        var sample = Path.Combine(root, "win", "UiCheck", "sample_state.json");
        var m = AppModel.Sample(sample, null);
        var turn = m.State?.Results?.FirstOrDefault(x => x.Kind != "image")?.TurnId;
        check(turn != null, "sample: a result to open What happened for");
        string? asked = null;
        m.StoryRequested += x => asked = x;
        int ran0 = m.Toolkit.Ran.Count;
        m.ShowStory(turn!).GetAwaiter().GetResult();
        var cmds = m.Toolkit.Ran.Skip(ran0).Select(x => string.Join(" ", x.Args)).ToList();
        check(cmds.SequenceEqual(new[] { $"turtle story {turn} --json" }) && asked == turn && !m.StoryLoading,
              $"sample: What happened runs one `turtle story <id> --json` ({string.Join(" | ", cmds)})");
        check(m.Story is { Ok: true } && m.Story.Steps?.Count > 0 && m.Story.Actions.Any(x => x.Id == "try_again"),
              "sample: the sample's story shows steps and Try Again (sample_story)");
        int ran1 = m.Toolkit.Ran.Count;
        var path = m.SaveSupportLogs().GetAwaiter().GetResult();
        var cmd2 = m.Toolkit.Ran.Skip(ran1).Select(x => string.Join(" ", x.Args)).ToList();
        check(path != null && cmd2.Count == 1 && cmd2[0].StartsWith("turtle support-bundle --json --app-version ", StringComparison.Ordinal)
              && m.StoryNote == "Saved Coherent-Turtle-support.zip in Downloads. Send it to whoever helps you." && !m.StoryBusy,
              $"sample: Save logs runs one support-bundle and says where the zip is ({m.StoryNote})");
        m.StoryCopied(true);
        check(m.StoryNote == StoryWords.Copied, "Copy details says it was copied");
        m.CloseStory();
        check(m.Story == null && m.StoryTurn == null && m.StoryNote == null, "closing What happened forgets it");
    }
}
