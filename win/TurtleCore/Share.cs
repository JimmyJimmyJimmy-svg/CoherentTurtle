using System.Text.Json.Nodes;

namespace TurtleCore;

// Share one artifact with a linked turtle (W7; the Mac's 0.2 M3: mac/Sources/TurtleCore/Share.swift, ShareViews.swift).
// Contract: core/mesh/share.py (`organism mesh share prepare|send|list|accept|decline|withdraw|ask-first ... --json`;
// a refusal = exit 2 + "mesh: <why>" on stderr). The window only draws and runs one verb per button; the rules are here
// and in tests/parity/mesh.json (run by the Swift tests too). Every field may be missing; one bad row is dropped.

/// `mesh share prepare <artifact> [--keep-details]`: what would leave, and to whom it could go.
public sealed class SharePrepare
{
    public sealed class Item
    {
        public string? Id, Title, Kind, Ext, File, RealPath, Origin;
        public long? Bytes;
    }

    public sealed class Recipient
    {
        public string Id = "";
        public string? Name;
        public bool Can;
        public string? WhyNot;
        public long? TodayLeft;
        public int? Queued;
    }

    public Item Artifact = new();
    public List<string> Found = new(), Removed = new(), Kept = new();
    public long? BytesAfter;
    public bool CanSend;
    public string? WhyNot;
    /// What the person was shown (a hash of the cleaned copy): send passes it back and the toolkit refuses when the
    /// file changed in between.
    public string? Seen;
    public List<Recipient> Recipients = new();
    public long? CapArtifact, CapLinkDay;
    public List<string> Leaves = new(), TheyCan = new(), TheyCannot = new();

    public static SharePrepare? Parse(string text) => MJ.Parse(text) is JsonObject o ? From(o) : null;

    public static SharePrepare From(JsonObject o)
    {
        var a = MJ.O(o, "artifact");
        var d = MJ.O(o, "details");
        var caps = MJ.O(o, "caps");
        return new SharePrepare
        {
            Artifact = new Item
            {
                Id = MJ.S(a, "id"), Title = MJ.S(a, "title"), Kind = MJ.S(a, "kind"), Ext = MJ.S(a, "ext"), Bytes = MJ.L(a, "bytes"),
                File = MJ.S(a, "file"), RealPath = MJ.S(a, "real_path"), Origin = MJ.S(a, "origin"),
            },
            Found = MJ.Strings(d, "found"), Removed = MJ.Strings(d, "removed"), Kept = MJ.Strings(d, "kept"),
            BytesAfter = MJ.L(o, "bytes_after"), CanSend = MJ.B(o, "can_send") ?? false, WhyNot = MJ.S(o, "why_not"),
            Seen = MJ.S(o, "seen"),
            Recipients = MJ.Rows(o, "recipients").Select(r => MJ.S(r, "id") is string id ? new Recipient
            {
                Id = id, Name = MJ.S(r, "name"), Can = MJ.B(r, "can") ?? false, WhyNot = MJ.S(r, "why_not"),
                TodayLeft = MJ.L(r, "today_left"), Queued = MJ.I(r, "queued"),
            } : null).OfType<Recipient>().ToList(),
            CapArtifact = MJ.L(caps, "artifact"), CapLinkDay = MJ.L(caps, "link_day"),
            Leaves = MJ.Strings(o, "leaves"), TheyCan = MJ.Strings(o, "they_can"), TheyCannot = MJ.Strings(o, "they_cannot"),
        };
    }
}

/// `mesh share send ...` -> {"offers": [{offer, to, name, state}]}.
public sealed class ShareSendReply
{
    public sealed class Sent { public string? Offer, To, Name, State; }
    public List<Sent> Offers = new();

    public static ShareSendReply? Parse(string text) => MJ.Parse(text) is JsonObject o ? From(o) : null;

    public static ShareSendReply From(JsonObject o) => new()
    {
        Offers = MJ.Rows(o, "offers").Select(x => new Sent { Offer = MJ.S(x, "offer"), To = MJ.S(x, "to"), Name = MJ.S(x, "name"), State = MJ.S(x, "state") }).ToList(),
    };
}

/// `mesh share list`: what you shared (out), what others share with you (in), per linked turtle whether you are asked
/// first and whether its Turtle can receive shared items, whether items arrive on their own here, whether something
/// travels now.
public sealed class ShareList
{
    public sealed class Out
    {
        public string Offer = "";
        public string? Artifact, Title, Kind, To, Name, State, StateWords, At, Why, Note, DeleteAsked;
        public long? Bytes;
    }

    public sealed class In
    {
        public string Offer = "";
        public string? From, Name, Fingerprint, Title, Note, Kind, State, StateWords, At, Why, ItemId, Via;
        public long? Bytes;
        public double? Progress;
    }

    public sealed class LinkInfo
    {
        public string? Name;
        public bool? AskFirst, ReadsShares;
    }

    public List<Out> Outgoing = new();
    public List<In> Incoming = new();
    public Dictionary<string, LinkInfo> Links = new();
    public bool? AutoReceive, Active;

    public static ShareList? Parse(string text) => MJ.Parse(text) is JsonObject o ? From(o) : null;

    public static ShareList From(JsonObject o)
    {
        var l = new ShareList
        {
            Outgoing = MJ.Rows(o, "out").Select(x => MJ.S(x, "offer") is string id ? new Out
            {
                Offer = id, Artifact = MJ.S(x, "artifact"), Title = MJ.S(x, "title"), Kind = MJ.S(x, "kind"), Bytes = MJ.L(x, "bytes"),
                To = MJ.S(x, "to"), Name = MJ.S(x, "name"), State = MJ.S(x, "state"), StateWords = MJ.S(x, "state_words"),
                At = MJ.S(x, "at"), Why = MJ.S(x, "why"), Note = MJ.S(x, "note"), DeleteAsked = MJ.S(x, "delete_asked"),
            } : null).OfType<Out>().ToList(),
            Incoming = MJ.Rows(o, "in").Select(x => MJ.S(x, "offer") is string id ? new In
            {
                Offer = id, From = MJ.S(x, "from"), Name = MJ.S(x, "name"), Fingerprint = MJ.S(x, "fingerprint"),
                Title = MJ.S(x, "title"), Note = MJ.S(x, "note"), Kind = MJ.S(x, "kind"), Bytes = MJ.L(x, "bytes"),
                State = MJ.S(x, "state"), StateWords = MJ.S(x, "state_words"), Progress = MJ.D(x, "progress"), At = MJ.S(x, "at"),
                Why = MJ.S(x, "why"), ItemId = MJ.S(x, "item"), Via = MJ.S(x, "via"),
            } : null).OfType<In>().ToList(),
            AutoReceive = MJ.B(o, "auto_receive"), Active = MJ.B(o, "active"),
        };
        if (MJ.O(o, "links") is JsonObject links)
            foreach (var (k, v) in links)
                if (v is JsonObject lo) l.Links[k] = new LinkInfo { Name = MJ.S(lo, "name"), AskFirst = MJ.B(lo, "ask_first"), ReadsShares = MJ.B(lo, "reads_shares") };
        return l;
    }
}

/// Sharing: the rules (Share.swift `Share`).
public static class Share
{
    // ---- the toolkit arguments (after `mesh`, before `--json`)

    public static List<string> PrepareArgs(string artifact, bool keepDetails)
    {
        var a = new List<string> { "share", "prepare", artifact };
        if (keepDetails) a.Add("--keep-details");
        return a;
    }

    /// The note goes only when it has words in it (the toolkit takes the text as typed).
    public static List<string> SendArgs(string artifact, string link, string note, bool keepDetails, string seen = "")
    {
        var a = new List<string> { "share", "send", artifact, "--to", link, "--seen", seen };
        if (note.Trim().Length > 0) { a.Add("--note"); a.Add(note); }
        if (keepDetails) a.Add("--keep-details");
        return a;
    }

    public static readonly string[] ListArgs = { "share", "list" };

    public static List<string> AnswerArgs(string offer, bool accept) => new() { "share", accept ? "accept" : "decline", offer };

    public static List<string> WithdrawArgs(string offer, bool delete)
    {
        var a = new List<string> { "share", "withdraw", offer };
        if (delete) a.Add("--delete");
        return a;
    }

    public static List<string> AskFirstArgs(string link, bool on) => new() { "share", "ask-first", link, on ? "on" : "off" };

    // ---- the Share view

    /// Bytes allowed in the note (share.py NOTE_MAX, UTF-8 bytes).
    public const int NoteMax = 500;

    public static int BytesLeft(string note) => NoteMax - System.Text.Encoding.UTF8.GetByteCount(note);

    /// The turtle chosen first: the one already chosen while it can still receive, else the first that can.
    public static string? DefaultRecipient(SharePrepare p, string? current)
    {
        if (current != null && p.Recipients.Any(r => r.Id == current && r.Can)) return current;
        return p.Recipients.FirstOrDefault(r => r.Can)?.Id;
    }

    /// Why Send is not possible now (null = it is): the file itself, then the chosen turtle, then the note.
    public static string? SendProblem(SharePrepare p, string? recipient, string note)
    {
        if (!p.CanSend) return ArtifactText.ShownText(p.WhyNot, 300) ?? "This item can't be shared.";
        var r = recipient == null ? null : p.Recipients.FirstOrDefault(x => x.Id == recipient);
        if (r == null) return NoRecipientHint(p) ?? "Choose a turtle to share with.";
        if (!r.Can) return ArtifactText.ShownText(r.WhyNot, 300) ?? $"{Name(r)} can't receive this now.";
        var left = BytesLeft(note);
        if (left < 0) return $"The note is too long by {-left}.";
        return null;
    }

    /// When no linked turtle can receive: what to do (null when one can). On Windows the mesh lives in the Turtle
    /// window's Mesh button (and in Settings > Turtle mesh).
    public static string? NoRecipientHint(SharePrepare p)
    {
        if (p.Recipients.Any(r => r.Can)) return null;
        if (p.Recipients.Count == 0)
            return "No linked turtle yet. Link with a turtle in Settings > Turtle mesh, then share with it.";
        if (p.Recipients.Count == 1)
            return ArtifactText.ShownText(p.Recipients[0].WhyNot, 300) ?? $"{Name(p.Recipients[0])} can't receive shared items now.";
        return "None of your linked turtles can receive this now. Each one says why in the list.";
    }

    /// A turtle's name as shown ("a turtle" when it has none).
    public static string Name(SharePrepare.Recipient r) => ArtifactText.ShownText(r.Name, 40) ?? "a turtle";

    /// The list's line for a turtle: its name, and that it can't receive now when so.
    public static string RecipientLine(SharePrepare.Recipient r) => r.Can ? Name(r) : Name(r) + " (can't receive now)";

    /// "Menu.pdf · 81.2 KB" (the size of the copy that leaves).
    public static string FileLine(SharePrepare p)
    {
        var file = ArtifactText.ShownText(p.Artifact.File, 80) ?? ArtifactText.ShownText(p.Artifact.Title, 80) ?? "This item";
        var b = p.BytesAfter ?? p.Artifact.Bytes;
        return b is long n && n > 0 ? file + " · " + LoopText.Size(n) : file;
    }

    /// "Hidden details removed: location, author" (null when none were removed).
    public static string? RemovedLine(SharePrepare p)
    {
        var r = p.Removed.Select(x => ArtifactText.ShownText(x, 60)).OfType<string>().ToList();
        return r.Count == 0 ? null : "Hidden details removed: " + string.Join(", ", r);
    }

    /// "Kept (can't be removed from this kind of file): author" (null when none).
    public static string? KeptLine(SharePrepare p)
    {
        var k = p.Kept.Select(x => ArtifactText.ShownText(x, 60)).OfType<string>().ToList();
        return k.Count == 0 ? null : "Kept (can't be removed from this kind of file): " + string.Join(", ", k);
    }

    /// The file the share reads, when it is not where the card says (a link to it, a moved file). Null when the same.
    public static string? RealPathNote(SharePrepare p, string? cardPath)
    {
        if (string.IsNullOrEmpty(p.Artifact.RealPath)) return null;
        var real = p.Artifact.RealPath;
        if (!string.IsNullOrEmpty(cardPath) && SamePath(cardPath, real)) return null;
        return "The file that leaves is " + real;
    }

    static bool SamePath(string a, string b)
    {
        static string Norm(string s)
        {
            try { s = System.IO.Path.GetFullPath(s); } catch (Exception e) when (e is ArgumentException or NotSupportedException or System.IO.PathTooLongException) { }
            return s.Length > 1 ? s.TrimEnd('/', '\\') : s;
        }
        return string.Equals(Norm(a), Norm(b), OperatingSystem.IsWindows() ? StringComparison.OrdinalIgnoreCase : StringComparison.Ordinal);
    }

    /// "Sharing with Bob" after Send.
    public static string SentLine(ShareSendReply r, string fallback)
    {
        var n = r.Offers.Select(o => ArtifactText.ShownText(o.Name, 40)).OfType<string>().FirstOrDefault() ?? fallback;
        return $"Sharing with {n}";
    }

    // ---- what you shared (out)

    public static readonly HashSet<string> OutActive = new() { "queued", "sending" };

    public static List<ShareList.Out> Outgoing(ShareList? l, string artifact) =>
        (l?.Outgoing ?? new()).Where(o => o.Artifact == artifact).ToList();

    /// Withdraw is offered while the item has not reached them.
    public static bool CanWithdraw(ShareList.Out o) => OutActive.Contains(o.State ?? "");

    /// "Ask <name> to delete their copy": once it reached them, and not asked yet.
    public static bool CanAskDelete(ShareList.Out o) => o.State == "delivered" && string.IsNullOrEmpty(o.DeleteAsked);

    public const string DeleteConfirm = "Their turtle deletes it if it is an honest Turtle; a copy they already saved elsewhere stays.";

    /// "Bob · Delivered" / "Bob · Refused: too big" / "Bob · Delivered · you asked them to delete it".
    public static string OutLine(ShareList.Out o)
    {
        var s = (ArtifactText.ShownText(o.Name, 40) ?? "a turtle") + " · "
            + (ArtifactText.ShownText(o.StateWords, 60) ?? ArtifactText.ShownText(o.State, 30) ?? "");
        if (ArtifactText.ShownText(o.Why, 200) is string w) s += ": " + w;
        if (!string.IsNullOrEmpty(o.DeleteAsked)) s += " · you asked them to delete it";
        return s;
    }

    // ---- what others share with you (in)

    public static readonly HashSet<string> InProgress = new() { "fetching", "checking" };
    public static readonly HashSet<string> InEnded = new() { "refused", "declined", "withdrawn", "deleted" };

    /// Cards in Shared with me: waiting for your Accept, or on the way (received ones are artifacts already).
    public static List<ShareList.In> IncomingCards(ShareList? l) =>
        (l?.Incoming ?? new()).Where(r => r.State == "ask" || InProgress.Contains(r.State ?? "")).ToList();

    /// Short lines for items that did not arrive (refused, declined, withdrawn, deleted), the last `days` days.
    public static List<ShareList.In> IncomingEnded(ShareList? l, DateTimeOffset now, double days = 7) =>
        (l?.Incoming ?? new()).Where(r =>
        {
            if (!InEnded.Contains(r.State ?? "") || Presenter.Date(r.At) is not DateTimeOffset d) return false;
            var age = (now - d).TotalSeconds;
            return age >= -300 && age <= days * 86400;
        }).ToList();

    public static string InName(ShareList.In r) => ArtifactText.ShownText(r.Name, 40) ?? "another turtle";
    public static string InTitle(ShareList.In r) => ArtifactText.ShownText(r.Title, 80) ?? "an item";

    /// "Bob wants to share Menu.pdf (81.2 KB)" / "Bob is sharing Menu.pdf (81.2 KB)".
    public static string CardLine(ShareList.In r)
    {
        var size = r.Bytes is long b ? " (" + LoopText.Size(b) + ")" : "";
        var verb = r.State == "ask" ? "wants to share" : "is sharing";
        return $"{InName(r)} {verb} {InTitle(r)}{size}";
    }

    /// The bar's value, 0...1.
    public static double Progress(ShareList.In r) => Math.Min(1, Math.Max(0, r.Progress ?? 0));

    /// "2 h ago · Holiday.dmg from Bob · Refused: disk images are not accepted".
    public static string EndedLine(ShareList.In r, DateTimeOffset now)
    {
        var parts = new List<string>();
        var when = Presenter.Ago(r.At, now);
        if (when.Length > 0) parts.Add(when);
        parts.Add(InTitle(r) + " from " + InName(r));
        var s = string.Join(" · ", parts) + " · " + (ArtifactText.ShownText(r.StateWords, 60) ?? r.State ?? "");
        if (ArtifactText.ShownText(r.Why, 200) is string w) s += ": " + w;
        return s;
    }

    /// The per-turtle line when items do not arrive on their own on this PC.
    public const string WaitsForAccept = "Shared items wait for your Accept on this PC.";
}

/// How often to look (SharePoll): the app ticks every 5 s; `mesh sync` every 12th tick, every 2nd while something is
/// being sent or arriving, never two at once; `share list` after each sync while something travels or the person looks
/// at Shared with me or a Share view, otherwise at most once a minute.
public static class SharePoll
{
    public const int QuietEvery = 12;
    public const int ActiveEvery = 2;
    public static readonly TimeSpan ListEvery = TimeSpan.FromSeconds(60);

    public static bool SyncDue(int tick, bool active, bool syncing) =>
        !syncing && (active ? tick % ActiveEvery == 1 : tick % QuietEvery == 1);

    public static bool ListAfterSync(bool active, bool watching) => active || watching;

    public static bool ListDue(DateTimeOffset? last, DateTimeOffset now) => last is not DateTimeOffset l || now - l >= ListEvery;
}
