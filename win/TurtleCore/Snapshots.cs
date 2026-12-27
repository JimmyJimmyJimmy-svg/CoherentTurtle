using System.Globalization;
using System.Security.Cryptography;
using System.Text;
using System.Text.Encodings.Web;
using System.Text.Json;
using System.Text.Json.Nodes;

namespace TurtleCore;

// Turtle's snapshots (a port of mac/Sources/TurtleCore/DNA.swift + DNAKeyStore.swift; core/turtle/dna.py app_state()
// and cli() are the contract). The toolkit keeps signed, encrypted snapshots of the files that make the turtle itself,
// restores them and keeps an optional password. The app holds the turtle's snapshot keys in its own Credential Manager
// item (DnaKeyStore over IKeyStore) and hands them to a command on stdin; passwords go on stdin too, never in arguments
// or the environment. Everything that can be decided without WinUI lives here and is tested on any OS.

/// One snapshot row (a row without an id cannot be restored: it is left out).
public sealed class DnaSnapshot
{
    public string Id { get; set; } = "";
    public int? Seq { get; set; }
    public string? CreatedAt { get; set; }
    /// manual | auto | before restore (a newer toolkit may add more)
    public string? Reason { get; set; } = "auto";
    public int? Files { get; set; }
    public long? Bytes { get; set; }
    public int? Skipped { get; set; }
    /// keychain | password
    public string? Lock { get; set; } = "keychain";
    public long? Size { get; set; }
    public bool Damaged { get; set; }
    public bool NeedsPassword => Lock == "password";

    internal static DnaSnapshot? From(JsonNode? n)
    {
        if (n is not JsonObject o || J.S(o, "id") is not string id) return null;
        return new DnaSnapshot
        {
            Id = id, Seq = J.I(o, "seq"), CreatedAt = J.S(o, "created_at"), Reason = J.S(o, "reason"), Files = J.I(o, "files"),
            Bytes = J.L(o, "bytes"), Skipped = J.I(o, "skipped"), Lock = J.S(o, "lock"), Size = J.L(o, "size"),
            Damaged = J.B(o, "damaged") ?? false,
        };
    }
}

/// `app-state`'s "dna" object (null when it cannot be read). Every field decodes leniently.
public sealed class Dna
{
    public string? OrgId { get; set; }
    public List<DnaSnapshot> Snapshots { get; set; } = new();
    public bool Password { get; set; }
    /// Set when this turtle was exported for a move to another computer.
    public bool Moved { get; set; }
    public string? MovedAt { get; set; }
    public int? Seq { get; set; }
    public double? LastAt { get; set; }
    /// "app" (the keys are this app's own item) | "file"
    public string? Keys { get; set; }
    /// The toolkit's own words: shown exactly as given.
    public string? Sentence { get; set; }
    public string? Warning { get; set; }
    public string? UndoSentence { get; set; }
    public int? Keep { get; set; }
    /// after an import: what was held back until the person puts it back ("tree/.mcp.json", ...)
    public List<string> Held { get; set; } = new();
    /// the web addresses held model settings would send work to (shown before Put Back)
    public List<string> HeldUrls { get; set; } = new();
    /// plain sentences about held settings that would run commands or turn the sandbox off (shown before Put Back)
    public List<string> HeldNotes { get; set; } = new();

    /// From app-state's "dna": null or missing = null; anything that is not an object = an empty one (no turtle id:
    /// nothing can be run for it), as DNA.swift decodes it.
    public static Dna? From(JsonElement? e)
    {
        if (e is not JsonElement el || el.ValueKind is JsonValueKind.Null or JsonValueKind.Undefined) return null;
        try { return From(JsonNode.Parse(Json.Clean(el.GetRawText()))); }
        catch (Exception x) when (x is JsonException or InvalidOperationException or ArgumentException) { return new Dna(); }
    }

    public static Dna? From(JsonNode? n)
    {
        if (n == null) return null;
        if (n is not JsonObject o) return new Dna();
        try { return Read(o); }
        catch (Exception x) when (x is InvalidOperationException or ArgumentException) { return new Dna(); }
    }

    static Dna Read(JsonObject o)
    {
        var d = new Dna
        {
            OrgId = J.S(o, "org_id"), Password = J.B(o, "password") ?? false, Seq = J.I(o, "seq"), Keys = J.S(o, "keys"),
            Sentence = J.S(o, "sentence"), Warning = J.S(o, "warning"), UndoSentence = J.S(o, "undo_sentence"),
            Keep = J.I(o, "keep"), Held = J.Strings(o, "held") ?? new(), HeldUrls = J.Strings(o, "held_urls") ?? new(),
            HeldNotes = J.Strings(o, "held_notes") ?? new(),
        };
        if (o["last_at"] is JsonValue la && la.TryGetValue<double>(out var lad)) d.LastAt = lad;
        if (o["snapshots"] is JsonArray a) d.Snapshots = a.Select(DnaSnapshot.From).Where(x => x != null).Select(x => x!).ToList();
        if (o["moved"] is JsonObject mv) { d.Moved = true; d.MovedAt = J.S(mv, "at"); }
        return d;
    }
}

/// Lenient field readers (a field of the wrong type is null; Swift's per-field try?).
static class J
{
    public static string? S(JsonObject o, string k)
    {
        try { return o[k] is JsonValue v && v.TryGetValue<string>(out var s) ? s : null; }
        catch (InvalidOperationException) { return null; }
    }
    public static bool? B(JsonObject o, string k) => o[k] is JsonValue v && v.GetValueKind() is JsonValueKind.True or JsonValueKind.False ? v.GetValue<bool>() : null;
    public static long? L(JsonObject o, string k)
    {
        if (o[k] is not JsonValue v || v.GetValueKind() != JsonValueKind.Number) return null;
        if (v.TryGetValue<long>(out var l)) return l;
        if (v.TryGetValue<double>(out var d) && d == Math.Floor(d) && Math.Abs(d) < 9.2e18) return (long)d;
        return null;
    }
    public static int? I(JsonObject o, string k) => L(o, k) is long l && l >= int.MinValue && l <= int.MaxValue ? (int)l : null;
    public static List<string>? Strings(JsonObject o, string k)
    {
        if (o[k] is not JsonArray a) return null;
        var r = new List<string>();
        foreach (var x in a)
        {
            // like [String] in Swift: one element of another type and the whole field is not read
            string? s;
            try { s = x is JsonValue v && v.TryGetValue<string>(out var t) ? t : null; }
            catch (InvalidOperationException) { s = null; }
            if (s == null) return null;
            r.Add(s);
        }
        return r;
    }
}

/// The turtle's snapshot keys: the item's value, JSON {"box": 64 hex, "sign": 64 hex, "seq": int}.
public sealed record DnaKeys
{
    public string Box { get; }
    public string Sign { get; }
    public int Seq { get; init; }

    DnaKeys(string box, string sign, int seq) { Box = box; Sign = sign; Seq = Math.Max(0, seq); }

    public static DnaKeys? Of(string box, string sign, int seq = 0) => Hex64(box) && Hex64(sign) ? new DnaKeys(box, sign, seq) : null;

    /// 64 lower-case hex digits (what the toolkit accepts).
    public static bool Hex64(string? s) => s != null && s.Length == 64 && s.All(c => c is >= '0' and <= '9' or >= 'a' and <= 'f');

    public static string Hex(ReadOnlySpan<byte> b) => Convert.ToHexString(b).ToLowerInvariant();

    /// New keys from 64 random bytes (32 each); null when the bytes are not there.
    public static DnaKeys? Fresh(byte[]? random, int seq = 0) =>
        random is { Length: 64 } r ? Of(Hex(r.AsSpan(0, 32)), Hex(r.AsSpan(32, 32)), seq) : null;

    internal void Write(Utf8JsonWriter w)
    {
        w.WriteStartObject();
        w.WriteString("box", Box);
        w.WriteNumber("seq", Seq);
        w.WriteString("sign", Sign);
        w.WriteEndObject();
    }

    /// The item's value (sorted keys, as the Mac app keeps it).
    public byte[] Value() => DnaRules.Compact(Write);

    /// From an item's value (or an import's "keys"); null when it is not whole.
    public static DnaKeys? Decode(byte[]? data)
    {
        if (data == null) return null;
        try { return From(JsonNode.Parse(Json.Clean(Encoding.UTF8.GetString(data))) as JsonObject); }
        catch (Exception e) when (e is JsonException or InvalidOperationException or ArgumentException) { return null; }
    }

    public static DnaKeys? From(JsonObject? o)
    {
        if (o == null || J.S(o, "box") is not string b || J.S(o, "sign") is not string s) return null;
        return Of(b, s, J.I(o, "seq") ?? 0);
    }

    /// The same keys with the highest sequence number seen (never lower).
    public DnaKeys WithSeq(int? answer) => answer is int a && a > Seq ? this with { Seq = a } : this;
}

/// What to do about the turtle's snapshot keys before a command.
public enum DnaKeysPlanKind { Use, Make, Unreachable }
public readonly record struct DnaKeysPlan(DnaKeysPlanKind Kind, DnaKeys? Keys = null);

/// One toolkit answer, as the app acts on it.
public enum DnaOutcomeKind
{
    Ok,
    /// exit 1: the toolkit's plain words (shown as they are)
    Refused,
    /// exit 4: the password did not open it (ask again, the question stays open)
    WrongSecret,
    /// restore of an older snapshot: ask "Go back to this older snapshot?", then again with --older-ok
    Older,
}

public sealed record DnaOutcome(DnaOutcomeKind Kind, DnaAnswer? Answer = null, string? Message = null)
{
    public static DnaOutcome Okay(DnaAnswer a) => new(DnaOutcomeKind.Ok, a);
    public static DnaOutcome No(string m) => new(DnaOutcomeKind.Refused, null, m);
}

/// Any `turtle dna ...` answer: every field optional (each command fills its own).
public sealed class DnaAnswer
{
    public bool? Taken { get; set; }
    public string? Why { get; set; }
    public string? Id { get; set; }
    public int? Seq { get; set; }
    public string? CreatedAt { get; set; }
    public int? Files { get; set; }
    public string? Restored { get; set; }
    public List<string>? Written { get; set; }
    public string? Undo { get; set; }
    public bool? Password { get; set; }
    public string? Lock { get; set; }
    public string? OrgId { get; set; }
    public DnaKeys? Keys { get; set; }
    public string? Note { get; set; }

    public static DnaAnswer? Parse(string json)
    {
        try
        {
            if (JsonNode.Parse(Json.Clean(json)) is not JsonObject o) return null;
            return new DnaAnswer
            {
                Taken = J.B(o, "taken"), Why = J.S(o, "why"), Id = J.S(o, "id"), Seq = J.I(o, "seq"), CreatedAt = J.S(o, "created_at"),
                Files = J.I(o, "files"), Restored = J.S(o, "restored"), Written = J.Strings(o, "written"), Undo = J.S(o, "undo"),
                Password = J.B(o, "password"), Lock = J.S(o, "lock"), OrgId = J.S(o, "org_id"),
                Keys = DnaKeys.From(o["keys"] as JsonObject), Note = J.S(o, "note"),
            };
        }
        catch (Exception e) when (e is JsonException or InvalidOperationException or ArgumentException) { return null; }
    }

    /// The sequence number this answer carries (an import's keys.seq included); null when none.
    public int? CarriedSeq => new[] { Seq, Keys?.Seq }.Where(x => x != null).Max();
}

/// The words the app says (the toolkit's own sentence, warning and undo sentence come from app-state). The Mac's words,
/// with "this PC" for "this Mac" and Credential Manager for the Keychain.
public static class DnaWords
{
    public const string Title = "Snapshots";
    public const string About = "Snapshots keep the files that make your turtle who it is: its instructions, helpers, "
        + "settings and connections to other turtles. Never your work files, models or keys for online AI.";
    public const string TakeNow = "Take a snapshot now";
    public const string None = "No snapshots yet. Turtle takes one by itself every hour when something changed.";
    public const string KeysUnreachable = "Turtle cannot reach its snapshot keys in Credential Manager";
    public const string KeysHelp = "Make sure you are signed in to Windows with your own account, then try again.";
    public const string PasswordTitle = "Protect snapshots with a password";
    public const string PasswordNote = "The password is not kept anywhere. Turtle on this PC keeps working without it.";
    public const string PasswordProtected = "Snapshots are protected with your password.";
    public const string OlderTitle = "Go back to this older snapshot?";
    public const string SaveCopy = "Save a copy for another PC...";
    public const string Move = "Move this turtle to another PC...";
    public const string BringTitle = "Bring a turtle from another PC...";
    public const string MovedBanner = "This turtle moved to another computer. Its connections are off here.";
    public const string DidNotMove = "It did not move...";
    public const string OtherPc = "Another PC";
    public const string CopyLocked = "A copy is always locked: with your password, or with a transfer code Turtle shows you once.";
    /// Save a copy, Move and Bring are the next Windows test build (W8): the controls are there and say so.
    public const string OtherPcLater = "Saving a copy for another PC, moving this turtle and bringing a turtle from another "
        + "PC come in a later Windows test build.";
    public const string UnmoveLater = "Saying this turtle did not move comes in a later Windows test build.";
    public const string RestoreFromAlert = "Restore a snapshot from before this";
    public const string Unreadable = "Snapshots cannot be read right now.";
    public const string HeldTitle = "Held back after the move";
    public const string HeldQuestion = "Hooks, plugins and tool servers run commands on this PC, and shared folders let "
        + "Turtle's helpers work in them. Put them back only if you saved this turtle yourself.";
    public const string Highlight = "The newest snapshot from before the safety alert.";
    public const string TypeSentence = "To continue, type this sentence exactly as it is written:";
    public const string SentenceMatches = "The sentence matches.";
    public const string SentenceWaits = "Continue stays off until the sentence matches exactly.";
}

/// What a password question is for (SnapshotViews.swift DNASecretPurpose; export is W8).
public enum DnaSecretPurpose { Set, Change, Remove, Restore }

public static class DnaSecret
{
    /// The severe warning and the typed sentence come first.
    public static bool Warns(DnaSecretPurpose p) => p is DnaSecretPurpose.Set or DnaSecretPurpose.Change;
    public static bool NeedsOld(DnaSecretPurpose p) => p is DnaSecretPurpose.Change or DnaSecretPurpose.Remove;
    /// a new password, typed twice
    public static bool NeedsNew(DnaSecretPurpose p) => p is DnaSecretPurpose.Set or DnaSecretPurpose.Change;

    public static string Title(DnaSecretPurpose p) => p switch
    {
        DnaSecretPurpose.Set => DnaWords.PasswordTitle,
        DnaSecretPurpose.Change => "Change the password",
        DnaSecretPurpose.Remove => "Remove the password",
        _ => "This snapshot is protected with your password",
    };

    public static string Action(DnaSecretPurpose p) => p switch
    {
        DnaSecretPurpose.Set => "Set Password",
        DnaSecretPurpose.Change => "Change Password",
        DnaSecretPurpose.Remove => "Remove Password",
        _ => "Restore",
    };

    /// Whether the action button may be pressed (DNASecretSheet.ready).
    public static bool Ready(DnaSecretPurpose p, string old, string pw, string again)
    {
        if (NeedsOld(p) && old.Length == 0) return false;
        if (NeedsNew(p)) return pw.Length > 0 && again.Length > 0;
        if (p == DnaSecretPurpose.Remove) return true;
        return pw.Length > 0;
    }
}

public static class DnaRules
{
    public const string KeysService = "Coherent Turtle snapshot keys";
    /// `dna auto` runs hourly while the app runs, the first time 10 minutes after launch (the toolkit takes one only
    /// when something changed).
    public static readonly TimeSpan AutoEvery = TimeSpan.FromHours(1);
    public static readonly TimeSpan AutoFirstAfter = TimeSpan.FromMinutes(10);

    // ---- keys

    /// has: the store's answer (null = it did not answer); stored: the item's value decoded (when has == true).
    public static DnaKeysPlan KeysPlan(bool? has, DnaKeys? stored) => has switch
    {
        true => stored != null ? new(DnaKeysPlanKind.Use, stored) : new(DnaKeysPlanKind.Unreachable),
        false => new(DnaKeysPlanKind.Make),
        null => new(DnaKeysPlanKind.Unreachable),
    };

    /// The seq to keep after an answer: the highest seen (null = nothing to write).
    public static int? SeqToStore(int stored, DnaAnswer? answer) => answer?.CarriedSeq is int a && a > stored ? a : null;

    // ---- stdin (line 1 = keys for --keys-stdin, then one JSON object for --secret-stdin)

    static readonly JsonWriterOptions WriterOptions = new() { Encoder = JavaScriptEncoder.UnsafeRelaxedJsonEscaping };

    internal static byte[] Compact(Action<Utf8JsonWriter> write)
    {
        using var ms = new MemoryStream();
        using (var w = new Utf8JsonWriter(ms, WriterOptions)) write(w);
        return ms.ToArray();
    }

    static byte[] Line(byte[] json) => json.Concat("\n"u8.ToArray()).ToArray();

    public static byte[] KeysLine(DnaKeys k) => Line(Compact(w =>
    {
        w.WriteStartObject();
        w.WritePropertyName("dna");
        k.Write(w);
        w.WriteEndObject();
    }));

    /// One JSON object, one line ({} when there is no secret); keys sorted. Null when the text cannot be written
    /// (a lone UTF-16 half typed into a field).
    public static byte[]? SecretLine(IReadOnlyDictionary<string, string> secret)
    {
        if (secret.Any(kv => !WholeText(kv.Key) || !WholeText(kv.Value))) return null;
        try
        {
            return Line(Compact(w =>
            {
                w.WriteStartObject();
                foreach (var kv in secret.OrderBy(x => x.Key, StringComparer.Ordinal)) w.WriteString(kv.Key, kv.Value);
                w.WriteEndObject();
            }));
        }
        catch (Exception e) when (e is ArgumentException or InvalidOperationException) { return null; }
    }

    /// Text without a lone UTF-16 half (which would reach the toolkit as something other than what was typed).
    public static bool WholeText(string s)
    {
        for (int i = 0; i < s.Length; i++)
        {
            if (char.IsHighSurrogate(s[i]) && i + 1 < s.Length && char.IsLowSurrogate(s[i + 1])) { i++; continue; }
            if (char.IsSurrogate(s[i])) return false;
        }
        return true;
    }

    /// What a command gets on stdin; null when there is nothing to send. A secret that cannot be written whole is
    /// never replaced by something else: check SecretLine first (DnaRun refuses it in plain words).
    public static byte[]? Input(DnaKeys? keys, IReadOnlyDictionary<string, string>? secret)
    {
        if (keys == null && secret == null) return null;
        var d = new List<byte>();
        if (keys != null) d.AddRange(KeysLine(keys));
        if (secret != null) d.AddRange(SecretLine(secret) ?? throw new ArgumentException("the secret cannot be written whole", nameof(secret)));
        return d.ToArray();
    }

    // ---- commands (`organism` is added by Toolkit.Run; secrets never appear here)

    public static readonly string[] AutoArgs = { "turtle", "dna", "auto", "--keys-stdin" };
    public static readonly string[] SnapshotArgs = { "turtle", "dna", "snapshot", "--keys-stdin" };
    /// after an import, the person checked: put back what was held (hooks, tool servers, folders, abilities, loops)
    public static readonly string[] PutBackHeldArgs = { "turtle", "dna", "held", "--put-back" };

    /// A snapshot id as the toolkit writes them ("000012-20261224T104200Z"): anything else is never sent.
    public static bool ValidId(string? id)
    {
        if (id == null) return false;
        var parts = id.Split('-');
        if (parts.Length != 2 || parts[0].Length != 6 || !parts[0].All(c => c is >= '0' and <= '9') || parts[1].Length == 0) return false;
        return parts[1].All(c => c is >= '0' and <= '9' or 'T' or 'Z');
    }

    public static List<string>? RestoreArgs(string id, bool olderOk = false)
    {
        if (!ValidId(id)) return null;
        var a = new List<string> { "turtle", "dna", "restore", id };
        if (olderOk) a.Add("--older-ok");
        a.Add("--keys-stdin");
        a.Add("--secret-stdin");
        return a;
    }

    public static List<string> PasswordArgs(DnaSecretPurpose a) => a switch
    {
        DnaSecretPurpose.Set => new() { "turtle", "dna", "password", "set", "--keys-stdin", "--secret-stdin" },
        DnaSecretPurpose.Change => new() { "turtle", "dna", "password", "change", "--keys-stdin", "--secret-stdin" },
        DnaSecretPurpose.Remove => new() { "turtle", "dna", "password", "remove", "--keys-stdin", "--secret-stdin" },
        _ => throw new ArgumentException("not a password change", nameof(a)),
    };

    /// "tree/.claude/settings.json" -> ".claude/settings.json"; "private/turtle/folders.json" -> "shared folders"
    public static string HeldWords(IEnumerable<string> rows)
    {
        var named = new Dictionary<string, string>
        {
            ["private/turtle/folders.json"] = "shared folders",
            ["private/turtle/capabilities.json"] = "what Turtle may do",
            ["private/turtle/loops.json"] = "loops",
            ["private/turtle/own_browser.json"] = "your browser settings",
        };
        return string.Join(", ", rows.Select(r => named.TryGetValue(r, out var n) ? n : r.StartsWith("tree/", StringComparison.Ordinal) ? r[5..] : r));
    }

    // ---- secrets (the stdin objects)

    public static Dictionary<string, string> SetSecret(string password, string confirm, string sentence) =>
        new() { ["password"] = password, ["confirm"] = confirm, ["sentence"] = sentence };

    public static Dictionary<string, string> ChangeSecret(string old, string password, string confirm, string sentence) =>
        new() { ["old"] = old, ["password"] = password, ["confirm"] = confirm, ["sentence"] = sentence };

    public static Dictionary<string, string> RemoveSecret(string old) => new() { ["old"] = old };

    /// Restoring: the password, or the transfer code, by the file's lock.
    public static Dictionary<string, string> OpenSecret(string? lockKind, string? typed) =>
        typed == null ? new() : lockKind == "code" ? new() { ["code"] = typed } : new() { ["password"] = typed };

    // ---- answers

    /// exit 0 = the answer; exit 1 = {"error"} (said as it is); exit 4 = {"error", "wrong_secret": true}.
    public static DnaOutcome Outcome(CommandResult r)
    {
        if (r.TimedOut) return DnaOutcome.No("Turtle took too long to answer. Try again in a moment.");
        if (r.Code == 0)
        {
            foreach (var t in Toolkit.JsonCandidates(r.Out))
                if (DnaAnswer.Parse(t) is DnaAnswer a) return DnaOutcome.Okay(a);
            return DnaOutcome.Okay(new DnaAnswer());
        }
        string? said = null;
        bool wrong = false;
        foreach (var t in Toolkit.JsonCandidates(r.Out))
        {
            try
            {
                if (JsonNode.Parse(Json.Clean(t)) is JsonObject o && J.S(o, "error") is string e)
                {
                    said = e;
                    wrong = J.B(o, "wrong_secret") == true;
                    break;
                }
            }
            catch (Exception x) when (x is JsonException or InvalidOperationException or ArgumentException) { }
        }
        var m = said != null ? CommandResult.Plain(said) : r.Message;
        var text = m.Length == 0 ? "Turtle didn't respond. Try again in a moment." : m;
        if (r.Code == 4 || wrong) return new DnaOutcome(DnaOutcomeKind.WrongSecret, null, text);
        if (said != null && IsOlder(said)) return new DnaOutcome(DnaOutcomeKind.Older, null, text);
        return DnaOutcome.No(text);
    }

    /// The toolkit's "this is an older snapshot (...): confirm to go back to it".
    public static bool IsOlder(string error) => error.ToLowerInvariant().StartsWith("this is an older snapshot", StringComparison.Ordinal);

    // ---- what to show

    /// The typed sentence matches exactly (case and spacing as given).
    public static bool SentenceMatches(string typed, string? sentence) => !string.IsNullOrEmpty(sentence) && typed == sentence;

    public static string? ReasonWords(string? reason) => reason switch
    {
        "auto" => "taken automatically",
        "manual" => "you took it",
        "before restore" => "before a restore",
        _ => null,
    };

    public static string? FilesWords(int? n) => n is int k ? (k == 1 ? "1 file" : $"{k} files") : null;

    /// "24 Dec at 10:42" ("24 Dec 2025 at 10:42" in another year); "" when the date cannot be read.
    public static string When(string? iso, DateTimeOffset now, Clocks c) => Presenter.Date(iso) is DateTimeOffset d ? When(d, now, c) : "";

    public static string When(DateTimeOffset d, DateTimeOffset now, Clocks c)
    {
        var w = c.Wall(d);
        var day = w.Day.ToString(CultureInfo.InvariantCulture) + " " + CultureInfo.InvariantCulture.DateTimeFormat.GetAbbreviatedMonthName(w.Month);
        if (w.Year != c.Wall(now).Year) day += " " + w.Year.ToString(CultureInfo.InvariantCulture);
        return day + " at " + LoopText.ShownClock(w.Hour, w.Minute, c);
    }

    /// A snapshot id's time ("000012-20261224T104200Z" -> 2026-12-24 10:42:00 UTC).
    public static DateTimeOffset? IdDate(string? id)
    {
        if (!ValidId(id)) return null;
        var t = id!.Split('-')[1];
        return DateTimeOffset.TryParseExact(t, "yyyyMMdd'T'HHmmss'Z'", CultureInfo.InvariantCulture,
            DateTimeStyles.AssumeUniversal | DateTimeStyles.AdjustToUniversal, out var d) ? d : null;
    }

    /// One row: "taken automatically · 48 files" (the date is shown on its own).
    public static string RowDetail(DnaSnapshot s)
    {
        if (s.Damaged) return "This snapshot is damaged and cannot be restored.";
        return string.Join(" · ", new[] { ReasonWords(s.Reason), FilesWords(s.Files) }.Where(x => x != null));
    }

    public static string RowTitle(DnaSnapshot s, DateTimeOffset now, Clocks c)
    {
        var w = When(s.CreatedAt, now, c);
        if (w.Length > 0) return w;
        if (IdDate(s.Id) is DateTimeOffset d) return When(d, now, c);
        return "Snapshot";
    }

    public static string RestoreTitle(DnaSnapshot s, DateTimeOffset now, Clocks c) =>
        $"Put your turtle back as it was on {RowTitle(s, now, c)}?";

    public const string RestoreMessage = "Its charters, helper settings, rules, folders, loops and AI tool settings go back "
        + "to that moment; files added since are moved aside, not deleted. Your connections to other turtles, safe mode "
        + "and what you closed since (a browser Stop, a site set to never, abilities you switched off, holds) stay as "
        + "they are now. Turtle takes a snapshot of now first, so you can undo this.";

    public static string RestoreQuestion(DnaSnapshot s, DateTimeOffset now, Clocks c) => RestoreTitle(s, now, c) + " " + RestoreMessage;

    /// "Restored. Undo: restore the snapshot from 24 Dec at 10:42"
    public static string Restored(string? undo, DateTimeOffset now, Clocks c) =>
        IdDate(undo) is DateTimeOffset d ? $"Restored. Undo: restore the snapshot from {When(d, now, c)}" : "Restored.";

    /// The newest snapshot taken before an alert ("at"), to undo what the alert is about. Damaged ones are skipped.
    public static DnaSnapshot? SnapshotBefore(string? at, IEnumerable<DnaSnapshot> snaps)
    {
        if (Presenter.Date(at) is not DateTimeOffset t) return null;
        DnaSnapshot? best = null;
        DateTimeOffset bestAt = default;
        foreach (var s in snaps)
        {
            if (s.Damaged) continue;
            if ((Presenter.Date(s.CreatedAt) ?? IdDate(s.Id)) is not DateTimeOffset d || d >= t) continue;
            if (best == null || d > bestAt) { best = s; bestAt = d; }
        }
        return best;
    }

    /// Whether a safety alert offers "Restore a snapshot from before this".
    public static DnaSnapshot? RestoreOffer(Safety.Alert a, Dna? dna) =>
        a.Sensor == "dna" ? SnapshotBefore(a.At, dna?.Snapshots ?? new()) : null;

    /// Whether `dna auto` is due: never tried, then hourly; only for a set-up turtle the app can read.
    public static bool AutoDue(DateTimeOffset? lastTried, DateTimeOffset now, bool setUp, Dna? dna)
    {
        if (!setUp || dna == null || string.IsNullOrEmpty(dna.OrgId)) return false;
        return lastTried is not DateTimeOffset last || now - last >= AutoEvery;
    }
}

/// Each turtle's snapshot keys are one of this app's own secret items: service "Coherent Turtle snapshot keys", account
/// = the turtle's id, value = DnaKeys JSON. An item the store did not let the app read is never replaced: KeysPlan
/// decides.
public static class DnaKeyStore
{
    /// A turtle id the app names an item after (the toolkit's ids are short hex/words): anything else is never used.
    public static bool ValidAccount(string? org) =>
        org is { Length: > 0 and <= 128 } && org.All(c => c is >= 'a' and <= 'z' or >= 'A' and <= 'Z' or >= '0' and <= '9' or '-' or '_' or '.');

    public static byte[]? RandomBytes()
    {
        try { return RandomNumberGenerator.GetBytes(64); }
        catch (CryptographicException) { return null; }
    }

    public static DnaKeys? Get(IKeyStore store, string org) => DnaKeys.Decode(store.Get(DnaRules.KeysService, org));

    /// Keep the keys and read them back; false = not kept.
    public static bool Put(IKeyStore store, string org, DnaKeys keys)
    {
        var v = keys.Value();
        if (v.Length == 0 || !store.Put(DnaRules.KeysService, org, v)) return false;
        return Get(store, org) == keys;
    }

    /// The keys for this turtle: read, or made and kept when there is no item yet. Null = they cannot be reached
    /// (say DnaWords.KeysUnreachable). startSeq: the toolkit's highest seq, for new keys.
    public static DnaKeys? Keys(IKeyStore store, string org, int startSeq = 0, Func<byte[]?>? random = null)
    {
        if (!ValidAccount(org)) return null;
        var has = store.Has(DnaRules.KeysService, org);
        var plan = DnaRules.KeysPlan(has, has == true ? Get(store, org) : null);
        switch (plan.Kind)
        {
            case DnaKeysPlanKind.Use: return plan.Keys;
            case DnaKeysPlanKind.Make:
                var k = DnaKeys.Fresh((random ?? RandomBytes)(), startSeq);
                return k != null && Put(store, org, k) ? k : null;
            default: return null;
        }
    }

    /// After an answer that carries a seq: keep the highest seen. Returns the keys as kept now.
    public static DnaKeys NoteSeq(IKeyStore store, string org, DnaKeys keys, DnaAnswer? answer)
    {
        if (DnaRules.SeqToStore(keys.Seq, answer) is not int s) return keys;
        var k = keys.WithSeq(s);
        return Put(store, org, k) ? k : keys;
    }
}
