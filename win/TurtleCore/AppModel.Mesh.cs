using System.Text.Json.Nodes;

namespace TurtleCore;

/// The Turtle mesh and sharing in the app model (W7; Mac MeshModel in Mesh.swift and AppModel.swift's mesh tick and
/// sharing part). Every action is one `organism mesh ... --json` with TURTLE_APP_VERSION, as the Mac app runs it.
/// Called on the UI thread; each await comes back to it, so Changed is raised there.
public sealed partial class AppModel
{
    /// The app's own version in three parts (the other turtle reads from it what this one understands: messages from
    /// 0.1.7, shared items from 0.2). Set by the app at start.
    public string AppVersion { get; set; } = "0.2.0";
    /// `mesh status` (null until read), the mesh's red line, an action on its way.
    public MeshStatus? Mesh { get; private set; }
    public string? MeshNote { get; private set; }
    public bool MeshBusy => meshBusyCount > 0;
    int meshBusyCount;
    /// `mesh share list` (null until read); a Share view is open (the list is then read after every sync).
    public ShareList? Shares { get; private set; }
    public bool ShareViewOpen { get; set; }
    /// Something was just sent or accepted: sync often until the list says nothing travels.
    public bool ShareActiveHint { get; private set; }
    /// "Sharing with Bob": said in Artifacts for a few seconds.
    public string? ArtifactsFlash { get; private set; }
    int meshTick;
    bool meshSyncing, meshAgain, sharesReading, sharesAgain;
    int shareHintGen;
    Task? meshReading;
    int artifactsFlashGen;
    DateTimeOffset? sharesReadAt;
    JsonObject? sampleMesh;

    /// Unread messages over every connection (the badge on the Mesh button).
    public int MeshUnread => MeshMenu.UnreadTotal(Mesh);

    /// One mesh verb: the answer, or the toolkit's sentence ("mesh: " left off).
    public async Task<(JsonObject? Value, string? Error)> MeshCall(IEnumerable<string> args, int seconds = 60)
    {
        var r = await Toolkit.Run(new[] { "mesh" }.Concat(args).Append("--json").ToList(), TimeSpan.FromSeconds(seconds),
                                  env: new Dictionary<string, string> { ["TURTLE_APP_VERSION"] = AppVersion });
        if (!r.Ok)
        {
            if (r.TimedOut) return (null, "Turtle took too long to answer. Try again in a moment.");
            var m = r.Message;
            return (null, MeshMenu.Plain(m.Length == 0 ? "Turtle didn't respond. Try again in a moment." : m));
        }
        foreach (var text in Toolkit.JsonCandidates(r.Out)) if (MJ.Parse(text) is JsonObject o) return (o, null);
        return (new JsonObject(), null);           // an answer without JSON: done, nothing to read
    }

    bool MeshReady => Preview || Toolkit.Organism != null;

    /// `mesh status`: the switch, the connections and their unread messages. A call while a read runs asks for one
    /// more read and waits for it (a caller deciding on the status never decides on the old one).
    public Task LoadMesh()
    {
        if (!MeshReady) return Task.CompletedTask;
        if (meshReading != null) { meshAgain = true; return meshReading; }
        var t = ReadMesh();
        if (!t.IsCompleted) meshReading = t;
        return t;
    }

    async Task ReadMesh()
    {
        try
        {
            do
            {
                meshAgain = false;
                var (o, e) = await MeshCall(new[] { "status" });
                if (o != null && MeshStatus.Parse(o.ToJsonString()) is MeshStatus s) { Mesh = s; MeshNote = null; }
                else if (e != null) MeshNote = "Turtle mesh couldn't be read: " + e;
                Fire();
            } while (meshAgain);
        }
        finally { meshReading = null; }
    }

    /// One action, then the status again; false (with the sentence in MeshNote) when the toolkit refused.
    public async Task<bool> MeshAct(IEnumerable<string> args)
    {
        meshBusyCount++;
        Fire();
        try
        {
            var (_, e) = await MeshCall(args);
            await LoadMesh();
            if (e != null) { MeshNote = "That didn't work: " + e; Fire(); return false; }
            return true;
        }
        finally { meshBusyCount--; Fire(); }
    }

    public void ClearMeshNote() { MeshNote = null; Fire(); }

    public Task<bool> MeshOn() => MeshAct(new[] { "on" });
    public Task<bool> MeshOff() => MeshAct(new[] { "off" });

    public async Task Ping(MeshLink l)
    {
        if (await MeshAct(MeshMenu.PingArgs(l.Id))) FlashFor($"Pinged {MeshMenu.Name(l)}. The answer shows under the Mesh button.");
    }

    public Task<bool> MeshContact(MeshContactAction a, MeshLink l) => MeshAct(MeshContactMenu.Args(a, l.Id));

    /// Leave turtle mesh: deletes the mesh keys, contacts and record from this PC.
    public Task<bool> MeshLeave() => MeshAct(new[] { "leave", "--delete" });

    /// The one consent's text (`mesh consent`).
    public async Task<(MeshConsentText? Text, string? Error)> LoadConsent()
    {
        var (o, e) = await MeshCall(new[] { "consent" });
        if (o != null && MeshConsentText.Parse(o.ToJsonString()) is MeshConsentText t) return (t, null);
        return (null, e ?? "Couldn't read the text. Try again in a moment.");
    }

    /// The yes to the one consent, with the name other turtles see.
    public Task<bool> AgreeAll(MeshConsentText t, string name) => MeshAct(MeshMenu.AgreeArgs(t.Version, name));

    /// Invite: a one-time code (works once, for 10 minutes) and the pairing it waits on.
    public async Task<(string? Code, string? Id, string? Error)> MeshInvite()
    {
        var (o, e) = await MeshCall(MeshMenu.InviteArgs);
        if (MJ.S(o, "code") is string c) return (c, MJ.S(o, "id"), null);
        return (null, null, e ?? "No code came back. Try again in a moment.");
    }

    /// While an invite code is shown: sync, then look whether the other turtle used it. Returns the new link, null
    /// while still waiting; `Gone` when the code is no longer waiting (used up or out of time).
    public async Task<(MeshLink? Link, bool Gone)> MeshInviteCheck(string pairingId)
    {
        await MeshCall(new[] { "sync" }, 150);
        await LoadMesh();
        if (Mesh?.Links.FirstOrDefault(x => x.Id == pairingId) is MeshLink l) return (l, false);
        return (null, Mesh != null && !Mesh.Pairing.Contains(pairingId));
    }

    /// Join with a code: the new turtle's name and whether it was paired by code; a project code is refused plainly
    /// (projects come later on Windows).
    public async Task<(string? Name, bool Verified, string? Error)> MeshJoin(string code)
    {
        var (o, e) = await MeshCall(MeshMenu.JoinArgs(code), 120);
        if (o == null) return (null, false, e ?? "That didn't work.");
        if (MJ.S(o, "kind") == "project")
            return (null, false, "This is a code for a project. Projects come in a later Windows test build.");
        await LoadMesh();
        return (MJ.S(o, "name") ?? "the other turtle", MJ.B(o, "verified") ?? false, null);
    }

    /// Messages with one turtle (reading them marks them read: the badge goes once the status is read again).
    public async Task<(MeshMessages? Value, string? Error)> LoadMessages(MeshLink l, bool sync = false)
    {
        if (sync) await MeshCall(new[] { "sync" }, 150);
        var (o, e) = await MeshCall(MeshMenu.MessagesArgs(l.Id));
        var v = o != null ? MeshMessages.Parse(o.ToJsonString()) : null;
        if (v != null && (Mesh?.Links.FirstOrDefault(x => x.Id == l.Id)?.Unread ?? 0) > 0) await LoadMesh();
        return (v, v == null ? e ?? "The messages couldn't be read." : null);
    }

    /// Send one message: null when sent, else the toolkit's sentence.
    public async Task<string?> SendMessage(MeshLink l, string text)
    {
        var (_, e) = await MeshCall(MeshContactMenu.Args(MeshContactAction.SendMessage, l.Id, text));
        return e;
    }

    /// What we share with one turtle (`mesh shared <id>`).
    public Task<(JsonObject? Value, string? Error)> LoadShared(MeshLink l) => MeshCall(MeshContactMenu.Args(MeshContactAction.ShowShared, l.Id));

    // ---- sharing

    /// `share prepare` (again when "Keep hidden details" changes): makes the copy to see what leaves, sends nothing.
    public async Task<(SharePrepare? Value, string? Error)> PrepareShare(Artifact a, bool keep)
    {
        // a 100 MB file is copied, cleaned and checked first
        var (o, e) = await MeshCall(Share.PrepareArgs(a.Id, keep), 120);
        return o != null ? (SharePrepare.From(o), null) : (null, e ?? "This item couldn't be read.");
    }

    /// Send: null when it started (the Artifacts place says "Sharing with <name>"), else the toolkit's sentence.
    public async Task<string?> SendShare(Artifact a, SharePrepare p, string to, string note, bool keep)
    {
        var who = p.Recipients.FirstOrDefault(r => r.Id == to) is SharePrepare.Recipient rr ? Share.Name(rr) : "the other turtle";
        var (o, e) = await MeshCall(Share.SendArgs(a.Id, to, note, keep, p.Seen ?? ""), 120);
        if (e != null) return e;
        ShareActiveHint = true; shareHintGen++;
        SayInArtifacts(o != null ? Share.SentLine(ShareSendReply.From(o), who) : $"Sharing with {who}");
        await LoadShares(force: true);
        return null;
    }

    async void SayInArtifacts(string text)
    {
        ArtifactsFlash = text;
        int gen = ++artifactsFlashGen;
        Fire();
        await Task.Delay(TimeSpan.FromSeconds(6));
        if (gen == artifactsFlashGen && ArtifactsFlash == text) { ArtifactsFlash = null; Fire(); }
    }

    /// `mesh share list`; a newly arrived item puts the Artifacts list to be read again.
    public async Task LoadShares(bool force = false)
    {
        if (!MeshReady) return;
        if (sharesReading) { if (force) sharesAgain = true; return; }   // read again after the read in flight (W7 r1 m6)
        sharesReading = true;
        try
        {
          do
          {
            sharesAgain = false;
            int hintGen = shareHintGen;
            var (o, _) = await MeshCall(Share.ListArgs);
            sharesReadAt = DateTimeOffset.UtcNow;
            if (o == null) return;                      // mesh off or unreadable: the lines stay as they were
            var before = Shares;
            Shares = ShareList.From(o);
            if (hintGen == shareHintGen) ShareActiveHint = false;   // only a read started after the hint clears it
            static HashSet<string> Received(ShareList? x) => (x?.Incoming ?? new()).Where(r => r.State == "received").Select(r => r.Offer).ToHashSet();
            Fire();
            if (before != null && Received(Shares).Except(Received(before)).Any() && Tab == PanelTab.Artifacts) await LoadArtifacts();
          } while (sharesAgain);
        }
        finally { sharesReading = false; }
    }

    public async Task<string?> AnswerShare(ShareList.In r, bool accept)
    {
        var (_, e) = await MeshCall(Share.AnswerArgs(r.Offer, accept));
        if (e != null) return e;
        if (accept) { ShareActiveHint = true; shareHintGen++; }
        await LoadShares(force: true);
        return null;
    }

    public async Task<string?> WithdrawShare(ShareList.Out o, bool delete)
    {
        var (_, e) = await MeshCall(Share.WithdrawArgs(o.Offer, delete));
        if (e != null) return e;
        await LoadShares(force: true);
        return null;
    }

    public async Task<string?> SetAskFirst(string link, bool on)
    {
        var (_, e) = await MeshCall(Share.AskFirstArgs(link, on));
        if (e != null) return e;
        await LoadShares(force: true);
        return null;
    }

    /// Shared with me or a Share view is on screen: the list is read after every sync.
    bool SharesWatched => ShareViewOpen || (WindowShown && Tab == PanelTab.Artifacts && ArtifactFilter == ArtifactFilter.Shared);

    /// The mesh's part of the 5-second tick (Mac AppModel.poll): read new notes, answer pings and move shared items
    /// with `mesh sync` about once a minute (every 10 s while something travels), then the status (the unread badge)
    /// and, when due, the share list. While the mesh is known to be off only the status is read, once a minute.
    public async Task MeshTick()
    {
        if (Preview || Toolkit.Organism == null || !SetUp) return;
        meshTick++;
        bool active = Shares?.Active == true || Mesh?.ShareActive == true || ShareActiveHint;
        if (Mesh is { On: false })
        {
            if (meshTick % SharePoll.QuietEvery == 1) await LoadMesh();
            return;
        }
        if (SharePoll.SyncDue(meshTick, active, meshSyncing))
        {
            meshSyncing = true;
            try { await MeshCall(new[] { "sync" }, 150); }
            finally { meshSyncing = false; }
            await LoadMesh();
            if (SharePoll.ListAfterSync(active, SharesWatched) || SharePoll.ListDue(sharesReadAt, DateTimeOffset.UtcNow)) await LoadShares();
        }
        else if (!meshSyncing && SharePoll.ListDue(sharesReadAt, DateTimeOffset.UtcNow)) await LoadShares();
    }

    /// Quitting stops turtle-net, the internet helper (Mac AppModel: `mesh project net stop`), when the mesh is on.
    public void StopMeshNet()
    {
        if (Preview || Toolkit.Organism == null || Mesh?.On != true) return;
        try { Toolkit.Run(new[] { "mesh", "project", "net", "stop" }, TimeSpan.FromSeconds(10)).Wait(TimeSpan.FromSeconds(12)); }
        catch (AggregateException) { }
    }

    // ---- sample mode (the UI check): `sample_mesh` in the sample file answers the mesh verbs and changes

    void LoadSampleMesh(string text)
    {
        try { sampleMesh = JsonNode.Parse(text)?["sample_mesh"]?.DeepClone() as JsonObject; }
        catch (System.Text.Json.JsonException) { sampleMesh = null; }
    }

    CommandResult SampleMeshReply(IReadOnlyList<string> a)
    {
        static CommandResult Ok(JsonNode? n) => new(0, n?.ToJsonString() ?? "{}", "", false);
        static CommandResult No(string why) => new(2, "", "mesh: " + why, false);
        var sm = sampleMesh;
        if (sm == null) return No("turtle mesh is off");
        var args = a.Where(x => x != "--json").ToList();
        var status = MJ.O(sm, "status") ?? new JsonObject();
        var links = status["links"] as JsonArray ?? new JsonArray();
        JsonObject? Link(int i) => args.Count > i ? links.OfType<JsonObject>().FirstOrDefault(l => MJ.S(l, "id") == args[i]) : null;
        string Now() => DateTimeOffset.UtcNow.ToString("yyyy-MM-ddTHH:mm:ssZ", System.Globalization.CultureInfo.InvariantCulture);
        switch (args.Count > 1 ? args[1] : "")
        {
            case "status": return Ok(status);
            case "consent": return Ok(sm["consent"]);
            case "sync": return Ok(new JsonObject { ["accepted"] = 0 });
            case "on":
                status["on"] = true; status["paused"] = false;
                if (args.Contains("--agree-all")) status["consent"] = new JsonObject { ["version"] = "x", ["current"] = true };
                return Ok(new JsonObject());
            case "off": status["paused"] = true; return Ok(new JsonObject());
            case "ping":
                if (Link(2) is not JsonObject pl) return No("no such turtle");
                pl["last_ping"] = Now();
                return Ok(new JsonObject { ["seq"] = 1 });
            case "messages":
                if (Link(2) is not JsonObject ml) return No("no such turtle");
                ml["unread"] = 0;
                var msgs = (MJ.O(sm, "messages")?[args[2]] as JsonObject)?.DeepClone() as JsonObject
                           ?? new JsonObject { ["id"] = args[2], ["name"] = MJ.S(ml, "name"), ["can_send"] = MJ.B(ml, "reads_messages") ?? false, ["messages"] = new JsonArray() };
                return Ok(msgs);
            case "message":
                if (Link(2) is not JsonObject sl) return No("no such turtle");
                if (MJ.B(sl, "reads_messages") != true) return No("that turtle's Turtle can't read messages yet");
                var box = (MJ.O(sm, "messages") ?? (JsonObject)(sm["messages"] = new JsonObject()));
                var mine = box[args[2]] as JsonObject ?? (JsonObject)(box[args[2]] = new JsonObject { ["id"] = args[2], ["name"] = MJ.S(sl, "name"), ["can_send"] = true, ["messages"] = new JsonArray() });
                int ti = args.IndexOf("--text");
                ((mine["messages"] as JsonArray) ?? (JsonArray)(mine["messages"] = new JsonArray()))
                    .Add(new JsonObject { ["dir"] = "out", ["kind"] = "msg", ["at"] = Now(), ["text"] = ti >= 0 && ti + 1 < args.Count ? args[ti + 1] : "" });
                return Ok(new JsonObject { ["seq"] = 2 });
            case "block": if (Link(2) is JsonObject bl) { bl["state"] = "blocked"; bl["dot"] = "gray"; } return Ok(new JsonObject());
            case "resume": if (Link(2) is JsonObject rl) { rl["state"] = "live"; rl["dot"] = "green"; } return Ok(new JsonObject());
            case "remove": if (Link(2) is JsonObject xl) links.Remove(xl); return Ok(new JsonObject { ["deleted"] = true });
            case "shared": return Link(2) != null ? Ok(sm["shared"]) : No("no such turtle");
            case "connect" when args.Count > 2 && args[2] == "invite":
                (status["pairing"] as JsonArray ?? (JsonArray)(status["pairing"] = new JsonArray())).Add(new JsonObject { ["id"] = "l-new" });
                return Ok(new JsonObject { ["code"] = "4721-amber-falcon", ["id"] = "l-new" });
            case "connect" when args.Count > 2 && args[2] == "join":
                links.Add(new JsonObject { ["id"] = "l-cy", ["name"] = "Cy", ["state"] = "live", ["dot"] = "green", ["verified"] = true, ["reads_messages"] = true, ["reads_shares"] = true, ["unread"] = 0 });
                return Ok(new JsonObject { ["name"] = "Cy", ["verified"] = true, ["kind"] = "turtle" });
            case "share":
                var verb = args.Count > 2 ? args[2] : "";
                if (verb == "prepare" && args.Count > 3)
                {
                    var p = (MJ.O(sm, "share_prepare")?.DeepClone() as JsonObject) ?? new JsonObject();
                    if (p["artifact"] is JsonObject pa) pa["id"] = args[3];
                    return Ok(p);
                }
                if (verb == "send")
                {
                    int to = args.IndexOf("--to");
                    var id = to >= 0 && to + 1 < args.Count ? args[to + 1] : "";
                    var name = MJ.S(links.OfType<JsonObject>().FirstOrDefault(l => MJ.S(l, "id") == id), "name") ?? "a turtle";
                    return Ok(new JsonObject { ["offers"] = new JsonArray(new JsonObject { ["offer"] = "o9", ["to"] = id, ["name"] = name, ["state"] = "queued" }) });
                }
                if (verb == "list") return Ok(sm["share_list"] ?? new JsonObject());
                return Ok(new JsonObject { ["ok"] = true });
        }
        return Ok(new JsonObject());
    }
}
