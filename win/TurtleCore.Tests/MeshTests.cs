using System.Text.Json.Nodes;
using TurtleCore;

/// W7 unit tests: the mesh and sharing on Windows. The decisions the Mac also makes are shared parity cases
/// (tests/parity/mesh.json); these are the Windows-only ones (the main window's mesh menu: badge, direct Ping and
/// Message..., the "..." menu without projects), reading answers that are damaged, and the sample model's flows the UI
/// check relies on (every button runs exactly one `mesh ... --json`).
static class MeshTests
{
    static MeshLink Link(string json) => MeshLink.From((JsonObject)JsonNode.Parse(json)!)!;

    public static void Run(Action<bool, string> check, string root)
    {
        // ---- the mesh menu's decisions
        var bob = Link("""{"id":"l-bob","name":"Bob","state":"live","unread":1,"reads_messages":true}""");
        var ann = Link("""{"id":"l-ann","name":"Ann","state":"live","unread":0,"reads_messages":false}""");
        var dee = Link("""{"id":"l-dee","name":"Dee","state":"waiting"}""");
        var paused = Link("""{"id":"p","name":"P","state":"blocked","unread":2,"reads_messages":true}""");
        var jimmy = Link("""{"id":"j","name":"Jimmy","state":"live","is_jimmy":true,"reads_messages":true}""");
        check(MeshMenu.Quick(bob).SequenceEqual(new[] { MeshQuick.Ping, MeshQuick.Message }), "menu: a live connection that reads messages has Ping and Message...");
        check(MeshMenu.Quick(ann).SequenceEqual(new[] { MeshQuick.Ping }), "menu: an older Turtle (no messages) has Ping only");
        check(MeshMenu.Quick(dee).Count == 0, "menu: a connection still waiting has neither");
        check(MeshMenu.Quick(paused).SequenceEqual(new[] { MeshQuick.Message }), "menu: unread messages can be read on a paused connection");
        check(MeshMenu.Quick(jimmy).SequenceEqual(new[] { MeshQuick.Ping }), "menu: the Jimmy connection carries no messages");
        // the Mac's 0.2.3 MeshMenuMessages cases (offers, total, entry suffix) on the Windows menu
        MeshLink L(string state, bool reads, bool jimmy, int unread) => new()
        { Id = "x", State = state, ReadsMessages = reads, JoinedViaJimmy = jimmy, Unread = unread };
        check(MeshMenu.OffersMessage(L("live", true, false, 0)) && !MeshMenu.OffersMessage(L("live", false, false, 0))
              && MeshMenu.OffersMessage(L("live", false, false, 1)) && !MeshMenu.OffersMessage(L("waiting", true, false, 0))
              && MeshMenu.OffersMessage(L("paused", true, false, 2)) && !MeshMenu.OffersMessage(L("live", true, true, 3)),
              "menu: Message... when it can be sent or unread ones wait, never on a Jimmy-only connection (Mac 0.2.3)");
        check(!MeshMenu.Quick(L("live", true, true, 3)).Contains(MeshQuick.Message), "menu: unread on a Jimmy-only connection offers no Message...");
        var tot = new MeshStatus { On = true, Links = new() { L("live", true, false, 2), L("live", true, true, 5), L("live", true, false, 1), L("live", true, false, -1) } };
        check(MeshMenu.UnreadTotal(tot) == 3 && MeshMenu.UnreadTotal(new MeshStatus { On = false, Links = tot.Links }) == 0,
              "badge: unread of every connection that carries messages, only while the mesh runs");
        check(MeshMenu.UnreadLine(0) == null && MeshMenu.UnreadLine(1) == "1 new message" && MeshMenu.UnreadLine(4) == "4 new messages",
              "the connection's unread words (Mac entrySuffix)");
        check(MeshMenu.More(bob).SequenceEqual(new[] { MeshContactAction.SendMessage, MeshContactAction.ShowShared, MeshContactAction.Pause, MeshContactAction.Remove }),
              "menu: the ... menu is the Mac's without Invite to Project (projects come later on Windows)");
        check(MeshMenu.More(jimmy).SequenceEqual(new[] { MeshContactAction.ShowShared, MeshContactAction.Pause, MeshContactAction.Remove }),
              "menu: the Jimmy connection's ... menu has no Send Message");
        check(MeshMenu.More(paused).SequenceEqual(new[] { MeshContactAction.ShowShared, MeshContactAction.Resume, MeshContactAction.Remove }),
              "menu: a paused connection offers Resume");
        var st = new MeshStatus { On = true, Links = new() { bob, ann, dee, paused } };
        check(MeshMenu.UnreadTotal(st) == 3 && MeshMenu.Badge(3) == "3" && MeshMenu.Badge(0) == null && MeshMenu.Badge(120) == "99+",
              $"badge: unread over every connection ({MeshMenu.UnreadTotal(st)})");
        var huge = new MeshStatus { On = true, Links = new() { Link("""{"id":"x","state":"live","unread":5000}"""), Link("""{"id":"y","state":"live","unread":-4}""") } };
        check(MeshMenu.UnreadTotal(huge) == 99, "badge: a count out of range is held to 0...99 per connection");
        check(MeshMenu.UnreadLine(1) == "1 new message" && MeshMenu.UnreadLine(3) == "3 new messages" && MeshMenu.UnreadLine(0) == null, "unread line as on the Mac");
        check(MeshMenu.ButtonTitle(null) == "Mesh off" && MeshMenu.ButtonTitle(new MeshStatus { On = true }) == "Mesh on"
              && MeshMenu.ButtonTitle(st) == "Mesh · 4" && MeshMenu.ButtonTitle(new MeshStatus { On = true, Paused = true, Links = st.Links }) == "Mesh off",
              "button title as the Mac's MeshBar");
        check(MeshMenu.ButtonName(st) == "Turtle mesh, 3 new messages" && MeshMenu.ButtonName(null) == "Turtle mesh", "button: a screen reader hears the unread count");
        check(MeshMenu.StateLine(dee) == "Waiting for the other turtle to say hello" && MeshMenu.StateLine(paused) == "Paused by you"
              && MeshMenu.Dot(dee) == "yellow" && MeshMenu.Dot(paused) == "gray", "state words and dots as the Mac");
        check(MeshMenu.Plain("mesh: that turtle is paused") == "That turtle is paused" && MeshMenu.Plain(null) == "No answer", "refusals said without \"mesh: \"");
        check(MeshMenu.CleanMessage("hi\u202e there\r\nsecond\u0007 line\n") == "hi there\nsecond line", "a message keeps its lines, loses control and direction marks");
        check(MeshMenu.Name(Link("""{"id":"x","state":"live","name":"\u202eEvil\u202c"}""")) == "Evil", "a turtle's name is cleaned");
        check(MeshMenu.When("2026-12-17T01:51:47Z", new Clocks(TimeZoneInfo.Utc, true)) == "Dec 17, 2026, 1:51 AM"
              && MeshMenu.When("nope") == null, $"times in the person's zone ({MeshMenu.When("2026-12-17T01:51:47Z", new Clocks(TimeZoneInfo.Utc, true))})");

        // ---- damaged answers: never a crash, the rest read
        check(MeshStatus.Parse("""{"on": true, "links": [{"id": "a", "state": "live"}, {"id": 3, "state": "live"}, {"state": "live"}, "x"]}""")?.Links.Count == 1,
              "status: rows without an id or state are left out");
        check(MeshStatus.Parse("""{"on": "yes"}""") == null && MeshStatus.Parse("not json") == null && MeshStatus.Parse("[]") == null, "status: not a status is null");
        bool threw = false;
        try { _ = MeshStatus.Parse("""{"on": true, "on": false}"""); } catch (Exception) { threw = true; }
        check(!threw, "status: a repeated key is not a crash");
        check(MeshStatus.Parse("{\"on\": true, \"me\": {\"name\": \"\\ud800x\"}, \"links\": [{\"id\": \"a\", \"state\": \"live\", \"name\": \"\\udc00\"}]}") is { } bad
              && bad.Links.Count == 1, "status: a lone UTF-16 half is repaired, not a crash");
        check(MeshStatus.Parse("""{"on": true, "links": [{"id": "a", "state": "live", "unread": "lots", "reads_messages": 1}]}""") is { } w
              && w.Links[0].Unread == null && w.Links[0].ReadsMessages == null && MeshMenu.Quick(w.Links[0]).SequenceEqual(new[] { MeshQuick.Ping }),
              "status: a field of the wrong type is null (no Message... without a real yes)");
        check(MeshMessages.Parse("""{"id": "l", "messages": [{"dir": "in", "kind": "msg", "text": 5}, 7]}""")?.Messages.Count == 1, "messages: odd rows read as far as they go");
        check(ShareList.Parse("""{"in": [{"offer": "a", "progress": "x"}], "links": {"b": 3, "c": {"ask_first": true}}}""") is { } sl
              && sl.Incoming.Count == 1 && sl.Links.Count == 1 && sl.Links["c"].AskFirst == true, "share list: odd fields and rows are dropped");
        check(MeshConsentText.Parse("""{"version": "v1", "lines": ["a", 2]}""") is { } ct && ct.Lines.Count == 0 && ct.Version == "v1",
              "consent: lines with a non-text element are not shown (as Swift's [String])");

        // ---- the sample model: what each button runs (the UI check's state)
        var rec = Path.Combine(Path.GetTempPath(), $"turtle-mesh-rec-{Guid.NewGuid():N}.jsonl");
        var m = AppModel.Sample(Path.Combine(root, "win", "UiCheck", "sample_state.json"), rec);
        string Last() => string.Join(" ", m.Toolkit.Ran[^1].Args);
        m.LoadMesh().Wait();
        check(m.Mesh?.Links.Count == 3 && m.MeshUnread == 1 && Last() == "mesh status --json", $"sample: status read, 1 unread ({m.MeshUnread})");
        var sb = m.Mesh!.Links.First(l => l.Id == "l-bob");
        check(MeshMenu.Quick(sb).Count == 2 && MeshMenu.Quick(m.Mesh.Links.First(l => l.Id == "l-ann")).Count == 1, "sample: Bob has Ping and Message..., Ann Ping");
        m.Ping(sb).Wait();
        check(m.Toolkit.Ran.Any(r => string.Join(" ", r.Args) == "mesh ping l-bob --json") && m.Flash?.StartsWith("Pinged Bob.") == true, "sample: Ping runs `mesh ping l-bob --json`");
        var (msgs, me) = m.LoadMessages(sb).Result;
        check(msgs?.Messages.Count == 2 && me == null && m.MeshUnread == 0, $"sample: reading Bob's messages clears the badge ({m.MeshUnread})");
        check(MeshMenu.MessageText(msgs!.Messages[1], "Bob") == "Yes, it has a browser and a 64K model.", "sample: what they wrote is shown cleaned");
        check(m.SendMessage(sb, "See you at 5").Result == null && Last() == "mesh message l-bob --text See you at 5 --json", "sample: Send runs `mesh message l-bob --text ...`");
        check(m.LoadMessages(sb).Result.Value?.Messages.Count == 3, "sample: the sent message shows in the history");
        var annL = m.Mesh!.Links.First(l => l.Id == "l-ann");
        check(m.SendMessage(annL, "hi").Result == "That turtle's Turtle can't read messages yet", "sample: a refusal is the toolkit's sentence without \"mesh: \"");
        var a1 = m.Artifacts?.FirstOrDefault(x => x.Id == "a1") ?? new Artifact { Id = "a1", Kind = "image", Origin = "own", Exists = true };
        var (prep, pe) = m.PrepareShare(a1, keep: false).Result;
        check(prep != null && pe == null && Last() == "mesh share prepare a1 --json" && Share.DefaultRecipient(prep, null) == "l-bob", "sample: Share prepares a1, Bob chosen first");
        check(m.SendShare(a1, prep!, "l-bob", "for you", keep: false).Result == null
              && m.Toolkit.Ran.Any(r => string.Join(" ", r.Args) == "mesh share send a1 --to l-bob --seen h1 --note for you --json")
              && m.ArtifactsFlash == "Sharing with Bob" && m.Shares?.Incoming.Count == 1, "sample: Send runs `mesh share send a1 --to l-bob --seen h1 --note ...` and says Sharing with Bob");
        check(m.MeshAct(new[] { "block", "l-ann" }).Result && m.Mesh!.Links.First(l => l.Id == "l-ann").State == "blocked", "sample: Pause blocks and the status is read again");
        m.MeshTick().Wait();
        check(Last() != "mesh sync --json", "sample: the mesh tick never runs in sample mode");
        File.Delete(rec);

        // ---- TURTLE_APP_VERSION reaches every mesh command (the other turtle reads what this one understands)
        if (!OperatingSystem.IsWindows())
        {
            var kit = Directory.CreateTempSubdirectory("turtle-kit-");
            Directory.CreateDirectory(Path.Combine(kit.FullName, "bin"));
            var org = Path.Combine(kit.FullName, "bin", "organism");
            File.WriteAllText(org, "#!/bin/sh\nprintf '{\"on\": true, \"me\": {\"name\": \"%s\"}, \"links\": []}\\n' \"$TURTLE_APP_VERSION|$*\"\n");
            File.SetUnixFileMode(org, UnixFileMode.UserRead | UnixFileMode.UserWrite | UnixFileMode.UserExecute);
            var real = new AppModel(new Toolkit(kit.FullName, Path.GetTempPath()), new AppConfig { FirstRunDone = true }) { AppVersion = "0.2.1" };
            real.LoadMesh().Wait();
            check(real.Mesh?.MeName == "0.2.1|mesh status --json", $"a mesh command gets TURTLE_APP_VERSION ({real.Mesh?.MeName})");
            kit.Delete(true);
        }
    }
}
