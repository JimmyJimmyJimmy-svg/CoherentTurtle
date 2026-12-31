using System.Text.Json;
using System.Text.Json.Nodes;

namespace TurtleCore;

// Turtle mesh on Windows (W7): the same toolkit verbs the Mac app runs (`organism mesh ... --json`, core/mesh/mesh.py;
// mac/Sources/CoherentTurtle/Mesh.swift, MeshSimple.swift, MeshContactViews.swift; TurtleCore/MeshContact.swift).
// Every answer is read field by field (a missing or odd field is null, one bad row does not lose the list), and every
// word another turtle wrote is shown through ArtifactText.ShownText.

/// Reading one JSON field without throwing (a lone UTF-16 half or a wrong type is null, as Swift's per-field try?).
internal static class MJ
{
    public static string? S(JsonObject? o, string k)
    {
        try { return o?[k] is JsonValue v && v.TryGetValue<string>(out var s) ? s : null; }
        catch (Exception e) when (e is InvalidOperationException or ArgumentException) { return null; }
    }

    public static bool? B(JsonObject? o, string k)
    {
        try { return o?[k] is JsonValue v && v.TryGetValue<bool>(out var b) ? b : null; }
        catch (Exception e) when (e is InvalidOperationException or ArgumentException) { return null; }
    }

    public static long? L(JsonObject? o, string k)
    {
        try
        {
            if (o?[k] is not JsonValue v) return null;
            if (v.TryGetValue<long>(out var l)) return l;
            if (v.TryGetValue<double>(out var d) && d == Math.Floor(d) && Math.Abs(d) < 9.2e18) return (long)d;
            return null;
        }
        catch (Exception e) when (e is InvalidOperationException or ArgumentException) { return null; }
    }

    public static int? I(JsonObject? o, string k) => L(o, k) is long l && l >= int.MinValue && l <= int.MaxValue ? (int)l : null;

    public static double? D(JsonObject? o, string k)
    {
        try { return o?[k] is JsonValue v && v.TryGetValue<double>(out var d) ? d : null; }
        catch (Exception e) when (e is InvalidOperationException or ArgumentException) { return null; }
    }

    public static JsonObject? O(JsonObject? o, string k)
    {
        try { return o?[k] as JsonObject; }
        catch (Exception e) when (e is InvalidOperationException or ArgumentException) { return null; }
    }

    public static IEnumerable<JsonObject> Rows(JsonObject? o, string k)
    {
        JsonArray? a;
        try { a = o?[k] as JsonArray; }
        catch (Exception e) when (e is InvalidOperationException or ArgumentException) { a = null; }
        return a == null ? Enumerable.Empty<JsonObject>() : a.OfType<JsonObject>();
    }

    /// A list of strings (empty when missing or when any element is not a string).
    public static List<string> Strings(JsonObject? o, string k)
    {
        JsonArray? a;
        try { a = o?[k] as JsonArray; }
        catch (Exception e) when (e is InvalidOperationException or ArgumentException) { return new(); }
        var r = new List<string>();
        if (a == null) return r;
        foreach (var n in a)
        {
            // like [String] in Swift: one element of another type and the whole field is not read (empty)
            string? s;
            try { s = n is JsonValue v && v.TryGetValue<string>(out var t) ? t : null; }
            catch (InvalidOperationException) { s = null; }
            if (s == null) return new();
            r.Add(s);
        }
        return r;
    }

    /// The toolkit's one JSON object (repairing lone UTF-16 halves first); null when it is not one. A repeated key makes
    /// JsonObject throw ArgumentException on first use: the whole answer is then unreadable, never a crash.
    public static JsonObject? Parse(string text)
    {
        try
        {
            var o = JsonNode.Parse(Json.Clean(text)) as JsonObject;
            _ = o?.Count;                 // touches the keys: a repeated one throws here, not later in a view
            if (o != null) foreach (var _ in o) { }
            return o;
        }
        catch (Exception e) when (e is JsonException or InvalidOperationException or ArgumentException) { return null; }
    }
}

/// One linked turtle (mesh.py public_link).
public sealed class MeshLink
{
    public string Id { get; set; } = "";
    public string? Name { get; set; }
    public string? Subtitle { get; set; }
    public string State { get; set; } = "";
    public string? Fingerprint { get; set; }
    public string? Version { get; set; }
    public string? LastSeen { get; set; }
    public string? LastPing { get; set; }
    public string? LastPong { get; set; }
    public string? Note { get; set; }
    public string? Carrier { get; set; }
    public bool? Verified { get; set; }
    public string? Dot { get; set; }
    public int? Unread { get; set; }
    public bool? ReadsMessages { get; set; }
    public bool? ReadsShares { get; set; }
    public bool? IsJimmy { get; set; }
    public bool? JoinedViaJimmy { get; set; }
    public bool? Online { get; set; }
    public string? LastOnline { get; set; }

    /// The connection with Jimmy (either side) carries names, online state and ability cards only (Mesh.swift jimmyOnly).
    public bool JimmyOnly => JoinedViaJimmy == true || (IsJimmy == true && State != "contact");

    public static MeshLink? From(JsonObject o)
    {
        if (MJ.S(o, "id") is not string id || MJ.S(o, "state") is not string state) return null;
        return new MeshLink
        {
            Id = id, Name = MJ.S(o, "name"), Subtitle = MJ.S(o, "subtitle"), State = state, Fingerprint = MJ.S(o, "fingerprint"),
            Version = MJ.S(o, "version"), LastSeen = MJ.S(o, "last_seen"), LastPing = MJ.S(o, "last_ping"),
            LastPong = MJ.S(o, "last_pong"), Note = MJ.S(o, "note"), Carrier = MJ.S(o, "carrier"), Verified = MJ.B(o, "verified"),
            Dot = MJ.S(o, "dot"), Unread = MJ.I(o, "unread"), ReadsMessages = MJ.B(o, "reads_messages"),
            ReadsShares = MJ.B(o, "reads_shares"), IsJimmy = MJ.B(o, "is_jimmy"), JoinedViaJimmy = MJ.B(o, "joined_via_jimmy"),
            Online = MJ.B(o, "online"), LastOnline = MJ.S(o, "last_online"),
        };
    }
}

/// `mesh status --json`.
public sealed class MeshStatus
{
    public bool On { get; set; }
    public bool Paused { get; set; }
    public bool? NeedsNewAgreement { get; set; }
    public string? MeName { get; set; }
    public string? MeFingerprint { get; set; }
    public List<MeshLink> Links { get; set; } = new();
    public bool? ConsentCurrent { get; set; }
    public string? ConsentNewLine { get; set; }
    public List<string> Pairing { get; set; } = new();
    public int? MessageBytes { get; set; }
    public int? InPerDay { get; set; }
    public int? OutPerDay { get; set; }
    public bool? ShareActive { get; set; }

    /// Null when the answer is not a status (no "on").
    public static MeshStatus? Parse(string text)
    {
        var o = MJ.Parse(text);
        if (o == null || MJ.B(o, "on") is not bool on) return null;
        var me = MJ.O(o, "me");
        var c = MJ.O(o, "consent");
        var lim = MJ.O(o, "limits");
        return new MeshStatus
        {
            On = on, Paused = MJ.B(o, "paused") ?? false, NeedsNewAgreement = MJ.B(o, "needs_new_agreement"),
            MeName = MJ.S(me, "name"), MeFingerprint = MJ.S(me, "fingerprint"),
            Links = MJ.Rows(o, "links").Select(MeshLink.From).OfType<MeshLink>().ToList(),
            ConsentCurrent = MJ.B(c, "current"), ConsentNewLine = MJ.S(c, "new_line"),
            Pairing = MJ.Rows(o, "pairing").Select(p => MJ.S(p, "id")).OfType<string>().ToList(),
            MessageBytes = MJ.I(lim, "message_bytes"), InPerDay = MJ.I(lim, "in_per_day"), OutPerDay = MJ.I(lim, "out_per_day"),
            ShareActive = MJ.B(o, "share_active"),
        };
    }

    /// On and not paused (Mac MeshBar running).
    public bool Running => On && !Paused;

    /// Everything agreed in its current version (Mac MeshModel.consentCurrent).
    public bool ConsentIsCurrent => On && ConsentCurrent == true;
}

/// `mesh consent --json`: the one consent (three lines, the full texts behind Learn more).
public sealed class MeshConsentText
{
    public string Version { get; set; } = "";
    public string Title { get; set; } = "";
    public List<string> Lines { get; set; } = new();
    public string? NewLine { get; set; }
    public List<(string Title, List<(string Heading, string Text)> Sections)> Details { get; set; } = new();

    public static MeshConsentText? Parse(string text)
    {
        var o = MJ.Parse(text);
        if (o == null || MJ.S(o, "version") is not string v) return null;
        return new MeshConsentText
        {
            Version = v, Title = MJ.S(o, "title") ?? "Turtle mesh", Lines = MJ.Strings(o, "lines"), NewLine = MJ.S(o, "new_line"),
            Details = MJ.Rows(o, "details").Select(g => (MJ.S(g, "title") ?? "",
                MJ.Rows(g, "sections").Select(p => (MJ.S(p, "heading") ?? "", MJ.S(p, "text") ?? "")).ToList())).ToList(),
        };
    }
}

/// One message or project invitation in `mesh messages <id> --json`.
public sealed class MeshMessage
{
    public string? Dir { get; set; }
    public string? Kind { get; set; }
    public string? At { get; set; }
    public string? Text { get; set; }
    public string? Project { get; set; }
    public string? Part { get; set; }
    public bool Expired { get; set; }
    public bool Mine => Dir == "out";
}

/// `mesh messages <id> --json` (reading them marks them read).
public sealed class MeshMessages
{
    public string Id { get; set; } = "";
    public string? Name { get; set; }
    public bool? CanSend { get; set; }
    public string? WhyNot { get; set; }
    public List<MeshMessage> Messages { get; set; } = new();

    public static MeshMessages? Parse(string text)
    {
        var o = MJ.Parse(text);
        if (o == null || MJ.S(o, "id") is not string id) return null;
        return new MeshMessages
        {
            Id = id, Name = MJ.S(o, "name"), CanSend = MJ.B(o, "can_send"), WhyNot = MJ.S(o, "why_not"),
            Messages = MJ.Rows(o, "messages").Select(x => new MeshMessage
            {
                Dir = MJ.S(x, "dir"), Kind = MJ.S(x, "kind"), At = MJ.S(x, "at"), Text = MJ.S(x, "text"),
                Project = MJ.S(x, "project"), Part = MJ.S(x, "part"), Expired = MJ.B(x, "expired") ?? false,
            }).ToList(),
        };
    }
}

/// The menu next to each connected turtle (MeshContact.swift MeshContactMenu): each item runs one toolkit verb.
public enum MeshContactAction { SendMessage, InviteToProject, ShowShared, Pause, Resume, Remove }

public static class MeshContactMenu
{
    public static string Title(MeshContactAction a) => a switch
    {
        MeshContactAction.SendMessage => "Send Message...",
        MeshContactAction.InviteToProject => "Invite to Project...",
        MeshContactAction.ShowShared => "Show What We Share...",
        MeshContactAction.Pause => "Pause",
        MeshContactAction.Resume => "Resume",
        _ => "Remove...",
    };

    public static string Explain(MeshContactAction a) => a switch
    {
        MeshContactAction.SendMessage => "Write a short message to this turtle. Only the words you type are sent.",
        MeshContactAction.InviteToProject => "Offer this turtle a part of one of your projects. They read it and decide.",
        MeshContactAction.ShowShared => "See what travels between your turtles and which projects you share.",
        MeshContactAction.Pause => "Stop reading and sending anything to this turtle until you resume.",
        MeshContactAction.Resume => "Read and send again.",
        _ => "Forget this turtle. Your record keeps what happened.",
    };

    /// The items for one connection. `state`: contact / waiting / live / paused / blocked (mesh.py link states).
    public static List<MeshContactAction> Items(string state, bool readsMessages)
    {
        var o = new List<MeshContactAction>();
        if (state == "live" && readsMessages) { o.Add(MeshContactAction.SendMessage); o.Add(MeshContactAction.InviteToProject); }
        if (state != "contact") o.Add(MeshContactAction.ShowShared);
        if (state is "paused" or "blocked") o.Add(MeshContactAction.Resume);
        else if (state != "contact") o.Add(MeshContactAction.Pause);
        o.Add(MeshContactAction.Remove);
        return o;
    }

    /// The toolkit arguments (after `mesh`, before `--json`) one action runs.
    public static List<string> Args(MeshContactAction a, string link, string text = "", string project = "", string part = "") => a switch
    {
        MeshContactAction.SendMessage => new() { "message", link, "--text", text },
        MeshContactAction.InviteToProject => new() { "invite-to", link, "--project", project, "--part", part },
        MeshContactAction.ShowShared => new() { "shared", link },
        MeshContactAction.Pause => new() { "block", link },
        MeshContactAction.Resume => new() { "resume", link },
        _ => new() { "remove", link },
    };

    /// Bytes allowed in one message (mesh.py TEXT_MAX); the view counts down and the toolkit refuses more.
    public const int TextMax = 500;

    public static int BytesLeft(string text) => TextMax - System.Text.Encoding.UTF8.GetByteCount(text);
}

/// What the Windows mesh menu decides (the main window's mesh button; owner 2026-12-27: "Message..." directly under
/// each live connection that reads messages, unread as a badge on the button and on that connection).
public enum MeshQuick { Ping, Message }

public static class MeshMenu
{
    /// The direct buttons on a connection in the mesh menu: Ping while linked; Message... when it can take messages
    /// (linked, its Turtle reads them, not a Jimmy-only connection), and also while messages from it are unread (to
    /// read them).
    public static List<MeshQuick> Quick(MeshLink l)
    {
        var o = new List<MeshQuick>();
        if (l.State == "live") o.Add(MeshQuick.Ping);
        if (OffersMessage(l)) o.Add(MeshQuick.Message);
        return o;
    }

    /// Message... is offered when a message can be sent, and also when unread ones wait (to read them); never on a
    /// Jimmy-only connection, which carries no messages (Mac 0.2.3 MeshMenuMessages.offers).
    public static bool OffersMessage(MeshLink l) => !l.JimmyOnly && (CanMessage(l) || (l.Unread ?? 0) > 0);

    public static bool CanMessage(MeshLink l) => l.State == "live" && l.ReadsMessages == true && !l.JimmyOnly;

    /// The "..." menu of a connection on Windows: the Mac's items without Invite to Project (projects come later on
    /// Windows) and, on a Jimmy-only connection, without messages (as the Mac's MeshLinkRow).
    public static List<MeshContactAction> More(MeshLink l)
    {
        var all = MeshContactMenu.Items(l.State, l.ReadsMessages == true);
        return all.Where(a => a != MeshContactAction.InviteToProject && !(l.JimmyOnly && a == MeshContactAction.SendMessage)).ToList();
    }

    /// Unread messages over every connection (the badge on the mesh button).
    /// A key for "did anything a person sees in the mesh panel change": the status without the times that move on every
    /// sync (last seen / ping / pong / online), so an open menu is not rebuilt under the person's pointer (W7 r1 m10).
    public static string StableKey(MeshStatus? s)
    {
        if (s == null) return "";
        var n = System.Text.Json.Nodes.JsonNode.Parse(System.Text.Json.JsonSerializer.Serialize(s));
        static void Strip(System.Text.Json.Nodes.JsonNode? x)
        {
            if (x is System.Text.Json.Nodes.JsonObject o)
            {
                foreach (var k in o.Select(p => p.Key).ToList())
                {
                    var c = k.Replace("_", "").ToLowerInvariant();
                    if (c.StartsWith("last") || c == "netseen") o.Remove(k); else Strip(o[k]);
                }
            }
            else if (x is System.Text.Json.Nodes.JsonArray a) foreach (var e in a) Strip(e);
        }
        Strip(n);
        return n?.ToJsonString() ?? "";
    }

    /// The count on the mesh button (Mac 0.2.3 MeshMenuMessages.total): only while the mesh runs (off, no connection is
    /// listed, so a count could not be opened), and never for Jimmy-only connections (they carry no messages).
    public static int UnreadTotal(MeshStatus? s) => s?.Running != true ? 0
        : s.Links.Where(l => !l.JimmyOnly).Sum(l => Math.Max(0, Math.Min(99, l.Unread ?? 0)));

    /// What the badge shows: nothing at 0, "99+" past 99.
    public static string? Badge(int n) => n <= 0 ? null : n > 99 ? "99+" : n.ToString(System.Globalization.CultureInfo.InvariantCulture);

    /// "1 new message" / "3 new messages" (Mac MeshLinkRow).
    public static string? UnreadLine(int n) => n <= 0 ? null : n == 1 ? "1 new message" : $"{n} new messages";

    /// The mesh button's words (Mac MeshBar title, without projects on Windows).
    public static string ButtonTitle(MeshStatus? s)
    {
        if (s == null || !s.Running) return "Mesh off";
        return s.Links.Count == 0 ? "Mesh on" : $"Mesh · {s.Links.Count}";
    }

    /// What a screen reader says for the mesh button.
    public static string ButtonName(MeshStatus? s)
    {
        var n = UnreadTotal(s);
        return n > 0 ? "Turtle mesh, " + UnreadLine(n) : "Turtle mesh";
    }

    /// A link's state in words (Mesh.swift stateLine).
    public static string StateLine(MeshLink l) => l.State switch
    {
        "contact" => "Contact",
        "waiting" => "Waiting for the other turtle to say hello",
        "live" => "Linked",
        "paused" => "Paused",
        "blocked" => "Paused by you",
        _ => ArtifactText.ShownText(l.State, 30) ?? "",
    };

    /// The dot colour: green / yellow / gray (the toolkit's own, else from the state as the Mac does).
    public static string Dot(MeshLink l) => l.Dot is "green" or "yellow" or "gray" ? l.Dot
        : l.State == "live" ? "green" : l.State == "waiting" ? "yellow" : "gray";

    /// A connection's name as shown ("Turtle" when it has none), with its subtitle when there is one.
    public static string Name(MeshLink l) => ArtifactText.ShownText(l.Name, 40) ?? "Turtle";

    public static string NameLine(MeshLink l) =>
        ArtifactText.ShownText(l.Subtitle, 40) is string sub ? Name(l) + " · " + sub : Name(l);

    /// The toolkit's refusal without its "mesh: " / "project: " start (MeshModel.plain), first letter up.
    public static string Plain(string? e)
    {
        var s = (e ?? "no answer").Trim();
        // (CommandResult.Message has already put the first letter up: "Mesh: ...")
        foreach (var p in new[] { "mesh: ", "project: ", "Mesh: ", "Project: " })
            if (s.StartsWith(p, StringComparison.Ordinal)) { s = s[p.Length..]; break; }
        return s.Length == 0 ? s : char.ToUpperInvariant(s[0]) + s[1..];
    }

    /// "2026-12-17T01:51:47Z" -> "Dec 17, 1:51 AM" in the person's own zone (Mesh.when); null when unreadable.
    public static string? When(string? iso, Clocks? clocks = null)
    {
        if (Presenter.Date(iso) is not DateTimeOffset d) return null;
        var c = clocks ?? Clocks.Local;
        var local = TimeZoneInfo.ConvertTime(d, c.Zone);
        var inv = System.Globalization.CultureInfo.InvariantCulture;
        return local.ToString("MMM d, yyyy", inv) + ", " + (c.Twelve ? local.ToString("h:mm tt", inv) : local.ToString("HH:mm", inv));
    }

    /// A message row's own words: the text for a message, the project and part for an invitation.
    public static string MessageText(MeshMessage x, string theirName)
    {
        if (x.Kind == "invite")
        {
            var head = x.Mine ? $"You invited {theirName} to a project" : "Invitation to a project";
            var what = $"{ArtifactText.ShownText(x.Project, 60) ?? "-"}, part \"{ArtifactText.ShownText(x.Part, 40) ?? "-"}\"";
            return head + ": " + what + (x.Expired ? ". This code has expired." : ". Projects come in a later Windows test build.");
        }
        // what they typed is plain text on screen, never instructions (Mac Text(verbatim:)); one message is at most 500 bytes
        return CleanMessage(x.Text) ?? "";
    }

    /// A message as written, with its line breaks, but without control or direction characters.
    public static string? CleanMessage(string? raw)
    {
        if (raw == null) return null;
        var lines = raw.Replace("\r\n", "\n").Split('\n').Select(l => ArtifactText.ShownText(l, 600) ?? "");
        var s = string.Join("\n", lines).Trim('\n');
        return s.Length == 0 ? null : s;
    }

    /// The toolkit arguments (after `mesh`, before `--json`) of the verbs the Windows app runs.
    public static List<string> AgreeArgs(string version, string name) => new() { "on", "--agree-all", version, "--name", name };
    public static List<string> JoinArgs(string code) => new() { "connect", "join", "--code", code.Trim() };
    public static readonly string[] InviteArgs = { "connect", "invite" };
    public static List<string> PingArgs(string link) => new() { "ping", link };
    public static List<string> MessagesArgs(string link) => new() { "messages", link };
}
