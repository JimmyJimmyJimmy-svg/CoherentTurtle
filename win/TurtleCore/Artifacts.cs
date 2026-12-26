using System.Globalization;
using System.Text;
using System.Text.Json;
using System.Text.Json.Nodes;

namespace TurtleCore;

/// One finished output of Turtle's work (Artifacts.swift Artifact). Contract: core/turtle/artifact_ledger.py
/// (`organism turtle artifacts --json [--limit N] [--which all|mine|shared]`, `promote <path> --json`,
/// `demote <id> --json`). Every field is read on its own: a field of the wrong type is null, as Swift's `try?` per field.
public sealed class Artifact
{
    public string Id { get; set; } = "";
    /// video | image | document | table | app | audio | other
    public string? Kind { get; set; }
    public string? Title { get; set; }
    public string? Path { get; set; }
    public string? AppId { get; set; }
    /// An app's current address.
    public string? Url { get; set; }
    public string? AppName { get; set; }
    public long? Bytes { get; set; }
    public string? Sha256 { get; set; }
    public string? MadeAt { get; set; }
    public string? FromTask { get; set; }
    public string? TurnId { get; set; }
    /// own | shared
    public string? Origin { get; set; }
    public string? SharedByName { get; set; }
    public string? SharedByFingerprint { get; set; }
    public bool HasSharedBy { get; set; }
    public bool? Promoted { get; set; }
    public string? Why { get; set; }
    public bool? Exists { get; set; }
    public string? KindWarning { get; set; }
    public string? Ext { get; set; }
    /// The sender's note (untrusted text: shown only through Presenter.ShownText).
    public string? Note { get; set; }
    public string? Link { get; set; }
    public string? OpenedAt { get; set; }
    public bool? SafeMode { get; set; }
    public string? SafeModeWhy { get; set; }

    /// Received from another turtle.
    public bool IsShared => Origin == "shared";
    /// Made by a task in safe mode and not yet cleared: kept apart like a received item.
    public bool IsHeld => !IsShared && SafeMode == true;
    /// Kept apart: received, made in safe mode, or rows whose origin or safe-mode field is not one the app knows
    /// (Windows hardening, review W6b-2a m2: a damaged row never offers Open; a candidate for the Mac too).
    public bool KeptApart => IsShared || IsHeld || Unknown;
    public bool Unknown { get; set; }
    public static readonly string[] Kinds = { "video", "image", "document", "table", "app", "audio", "other" };
    public string ShownKind => Kind != null && Kinds.Contains(Kind) ? Kind : "other";
    /// An app Turtle runs here, opened at its address (own apps only).
    public string? AppAddress => !KeptApart && Url is string u && Presenter.IsAppUrl(u) ? u : null;
    /// exists null = not looked at: treated as there.
    public bool IsThere => Exists != false;
    public bool SeenThere => Exists == true;

    /// One text field, or null when it is not text or cannot be read (a lone UTF-16 half, `"\ud800"`, throws
    /// InvalidOperationException in System.Text.Json: review W6b-2a B1; Swift's per-field try? gives nil).
    static string? S(JsonObject o, string k)
    {
        try { return o[k] is JsonValue v && v.TryGetValue<string>(out var s) ? s : null; }
        catch (InvalidOperationException) { return null; }
    }
    static bool? B(JsonObject o, string k) => o[k] is JsonValue v && v.TryGetValue<bool>(out var b) ? b : null;
    static long? L(JsonObject o, string k)
    {
        if (o[k] is not JsonValue v) return null;
        if (v.TryGetValue<long>(out var l)) return l;
        // Swift's Int64 decoding accepts a whole number written as a double (3.0), not 3.5
        if (v.TryGetValue<double>(out var d) && d == Math.Floor(d) && Math.Abs(d) < 9.2e18) return (long)d;
        return null;
    }

    /// A row, or null when it has no id (one bad row does not lose the list).
    public static Artifact? From(JsonNode? n)
    {
        if (n is not JsonObject o || S(o, "id") is not string id) return null;
        var a = new Artifact
        {
            Id = id, Kind = S(o, "kind"), Title = S(o, "title"), Path = S(o, "path"), AppId = S(o, "app_id"), Url = S(o, "url"),
            AppName = S(o, "app_name"), Bytes = L(o, "bytes"), Sha256 = S(o, "sha256"), MadeAt = S(o, "made_at"),
            FromTask = S(o, "from_task"), TurnId = S(o, "turn_id"), Origin = S(o, "origin"), Promoted = B(o, "promoted"),
            Why = S(o, "why"), Exists = B(o, "exists"), KindWarning = S(o, "kind_warning"), Ext = S(o, "ext"), Note = S(o, "note"),
            Link = S(o, "link"), OpenedAt = S(o, "opened_at"), SafeMode = B(o, "safe_mode"), SafeModeWhy = S(o, "safe_mode_why"),
        };
        if (o["shared_by"] is JsonObject sb) { a.HasSharedBy = true; a.SharedByName = S(sb, "name"); a.SharedByFingerprint = S(sb, "fingerprint"); }
        a.Unknown = (o["origin"] is JsonNode on && on.GetValueKind() != JsonValueKind.Null && a.Origin is not ("own" or "shared"))
                    || (o["safe_mode"] is JsonNode sm && sm.GetValueKind() is not (JsonValueKind.True or JsonValueKind.False or JsonValueKind.Null));
        return a;
    }
}

/// `organism turtle artifacts --json`.
public sealed class ArtifactList
{
    public int? Total { get; set; }
    public bool? More { get; set; }
    public List<Artifact> Artifacts { get; set; } = new();

    public static ArtifactList? Parse(string json)
    {
        // a repeated key makes JsonObject's indexer throw ArgumentException (review r2 N1): the answer is then unreadable,
        // never a crash
        try { return Read(json); }
        catch (Exception e) when (e is JsonException or InvalidOperationException or ArgumentException) { return null; }
    }

    static ArtifactList? Read(string json)
    {
        if (JsonNode.Parse(Json.Clean(json)) is not JsonObject o) return null;
        var l = new ArtifactList();
        if (o["total"] is JsonValue t)
        {
            if (t.TryGetValue<int>(out var ti)) l.Total = ti;
            else if (t.TryGetValue<double>(out var td) && td == Math.Floor(td) && Math.Abs(td) < int.MaxValue) l.Total = (int)td;
        }
        if (o["more"] is JsonValue mv && mv.TryGetValue<bool>(out var mb)) l.More = mb;
        if (o["artifacts"] is JsonArray arr) l.Artifacts = arr.Select(Artifact.From).Where(x => x != null).Select(x => x!).ToList();
        return l;
    }

    /// The first n and whether there are more (the tab asks for n + 1 and shows n).
    public static (List<Artifact> Items, bool More) Page(ArtifactList list, int n)
    {
        var k = Math.Max(0, n);
        return (list.Artifacts.Take(k).ToList(), list.Artifacts.Count > k || list.More == true);
    }
}

public enum ArtifactFilter { All, Mine, Shared }

/// What a card can do (Artifacts.swift ArtifactAct).
public enum ArtifactAct { Open, Preview, Reveal, Remove, Jail, Details, Save, Use, Delete, Share, ShareStatus }

public enum Opener { QuickLook, Jail, None }

public static class ArtifactText
{
    public const int Page = 20;

    public static string FilterTitle(ArtifactFilter f) => f switch
    {
        ArtifactFilter.Mine => "Mine",
        ArtifactFilter.Shared => "Shared with me",
        _ => "All",
    };

    public static List<string> Arguments(int? limit = null, ArtifactFilter which = ArtifactFilter.All)
    {
        var a = new List<string> { "turtle", "artifacts", "--json" };
        if (limit is int n) { a.Add("--limit"); a.Add(n.ToString(CultureInfo.InvariantCulture)); }
        if (which != ArtifactFilter.All) { a.Add("--which"); a.Add(which.ToString().ToLowerInvariant()); }
        return a;
    }

    /// How a received item of this kind is previewed where a previewer exists (Received.swift opener).
    public static Opener OpenerOf(string? kind) => kind switch
    {
        "document" or "image" or "video" or "audio" or "table" => Opener.QuickLook,
        "app" => Opener.Jail,
        _ => Opener.None,
    };

    /// Text from another machine made safe to show on one line (Presenter.shownText): control characters and line
    /// breaks become spaces, invisible format characters (direction overrides...) are dropped except the joiner inside
    /// emoji, private and unassigned code points dropped, runs of white space made one, at most `max` characters
    /// ("…" when cut). Empty -> null.
    public static string? ShownText(string? raw, int max = 80)
    {
        if (raw == null) return null;
        var kept = new StringBuilder();
        foreach (var r in raw.EnumerateRunes())
        {
            switch (Rune.GetUnicodeCategory(r))
            {
                case UnicodeCategory.Control:
                case UnicodeCategory.LineSeparator:
                case UnicodeCategory.ParagraphSeparator:
                    kept.Append(' ');
                    break;
                case UnicodeCategory.Format:
                    if (r.Value == 0x200D) kept.Append(r.ToString());
                    break;
                case UnicodeCategory.Surrogate:
                case UnicodeCategory.PrivateUse:
                case UnicodeCategory.OtherNotAssigned:
                    break;
                default:
                    kept.Append(r.ToString());
                    break;
            }
        }
        // split on white space as Swift's Character.isWhitespace (Unicode White_Space), joined by one space
        var words = new List<string>();
        var cur = new StringBuilder();
        foreach (var r in kept.ToString().EnumerateRunes())
        {
            if (Rune.IsWhiteSpace(r)) { if (cur.Length > 0) { words.Add(cur.ToString()); cur.Clear(); } }
            else cur.Append(r.ToString());
        }
        if (cur.Length > 0) words.Add(cur.ToString());
        var s = string.Join(" ", words);
        if (s.Length == 0) return null;
        var elements = StringInfo.ParseCombiningCharacters(s);
        if (elements.Length <= max) return s;
        return s[..elements[max - 1]] + "…";
    }

    /// A sender's fingerprint to show: only letters, digits, "-" and ":" kept; a long one shortened to first 8 +
    /// "..." + last 4 (Received.swift shortFingerprint).
    public static string? ShortFingerprint(string? raw)
    {
        if (raw == null) return null;
        var f = new string(raw.Where(ch => char.IsAsciiLetterOrDigit(ch) || ch == '-' || ch == ':').Take(128).ToArray());
        if (f.Length == 0) return null;
        return f.Length > 15 ? f[..8] + "..." + f[^4..] : f;
    }

    public static string SharedByName(Artifact a) => ShownText(a.SharedByName, 40) ?? "another turtle";
    public static string SharedByLine(Artifact a) => "Shared by " + SharedByName(a);

    /// The last part of a path, as NSString.lastPathComponent: trailing slashes ignored; "/" alone stays "/".
    public static string LastComponent(string p)
    {
        if (p.Length == 0) return "";
        var t = p.TrimEnd('/');
        if (t.Length == 0) return "/";
        var i = t.LastIndexOf('/');
        return i < 0 ? t : t[(i + 1)..];
    }

    /// The card's title: its own, else the file's name, else the app's name, else the kind.
    public static string Title(Artifact a)
    {
        if (ShownText(a.Title, 120) is string t) return t;
        if (a.Path is string p && ShownText(LastComponent(Local(p)), 120) is string n) return n;
        if (ShownText(a.AppName, 120) is string an) return an;
        return KindWord(a.ShownKind);
    }

    /// A Windows path read with "/" as the separator, so a name is the part after the last "\" or "/".
    static string Local(string p) => OperatingSystem.IsWindows() ? p.Replace('\\', '/') : p;

    public static string KindWord(string? kind) => kind switch
    {
        "video" => "Video",
        "image" => "Picture",
        "document" => "Document",
        "table" => "Table",
        "app" => "App",
        "audio" => "Audio",
        _ => "File",
    };

    /// Segoe Fluent glyph for a kind (the Mac's SF Symbols).
    public static string Glyph(string? kind) => kind switch
    {
        "video" => "",
        "image" => "",
        "document" => "",
        "table" => "",
        "app" => "",
        "audio" => "",
        _ => "",
    };

    /// "Video · 12.0 MB · 2 h ago", "App · yesterday", "No longer there".
    public static string Meta(Artifact a, DateTimeOffset now)
    {
        if (!a.IsThere) return "No longer there";
        var parts = new List<string> { KindWord(a.ShownKind) };
        if (a.Bytes is long b && a.ShownKind != "app") parts.Add(LoopText.Size(b));
        var when = Presenter.Ago(a.MadeAt, now);
        if (when.Length > 0) parts.Add(when);
        return string.Join(" · ", parts);
    }

    public static string? HeldLine(Artifact a) =>
        a.IsHeld ? "Made in safe mode: a preview only, and not shared, until you clear safe mode" : null;

    public static string? Warning(Artifact a) => ShownText(a.KindWarning, 140);

    /// Whether the card draws the picture itself: own pictures only, inside Turtle's own folder, that the listing saw.
    public static bool Thumbnail(Artifact a, string? ownFolder, char sep = '/')
    {
        if (a.KeptApart || a.ShownKind != "image" || !a.SeenThere || string.IsNullOrEmpty(a.Path)) return false;
        if (string.IsNullOrEmpty(ownFolder)) return false;
        var own = ownFolder.EndsWith(sep) ? ownFolder : ownFolder + sep;
        return a.Path.StartsWith(own, sep == '\\' ? StringComparison.OrdinalIgnoreCase : StringComparison.Ordinal);
    }

    /// What a card offers, in menu order (Presenter.artifactActs). `window` = a place that has a previewer (the Mac's
    /// Turtle window: Quick Look and the jail). The Windows app has neither yet, so it passes false: received and
    /// safe-mode items then offer Details/Delete or Remove only, never Open (exactly the Mac's rule without a previewer).
    public static List<ArtifactAct> Acts(Artifact a, bool window)
    {
        bool hasPath = !string.IsNullOrEmpty(a.Path);
        if (a.Unknown && !a.IsShared && !a.IsHeld) return new() { ArtifactAct.Remove };
        if (a.IsHeld)
        {
            if (!window || !a.IsThere || !hasPath) return new() { ArtifactAct.Remove };
            return OpenerOf(a.ShownKind) switch
            {
                Opener.QuickLook => new() { ArtifactAct.Preview, ArtifactAct.Remove },
                Opener.Jail => new() { ArtifactAct.Jail, ArtifactAct.Remove },
                _ => new() { ArtifactAct.Remove },
            };
        }
        if (a.IsShared)
        {
            if (!window || !a.IsThere) return new() { ArtifactAct.Details, ArtifactAct.Delete };
            var o = new List<ArtifactAct>();
            if (hasPath)
            {
                var op = OpenerOf(a.ShownKind);
                if (op == Opener.QuickLook) o.Add(ArtifactAct.Preview);
                else if (op == Opener.Jail) o.Add(ArtifactAct.Jail);
            }
            o.AddRange(new[] { ArtifactAct.Details, ArtifactAct.Save, ArtifactAct.Use, ArtifactAct.Delete });
            return o;
        }
        if (!a.IsThere) return new() { ArtifactAct.Remove };
        var outp = new List<ArtifactAct>();
        if (a.AppAddress != null || hasPath) outp.Add(ArtifactAct.Open);
        if (window && hasPath && a.AppAddress == null) outp.Add(ArtifactAct.Preview);
        if (hasPath || a.AppAddress != null) outp.Add(ArtifactAct.Reveal);
        outp.Add(ArtifactAct.Remove);
        return outp;
    }

    /// What a click on the card does (null: nothing, e.g. a missing own item).
    public static ArtifactAct? Primary(Artifact a, bool window)
    {
        foreach (var x in Acts(a, window)) if (x != ArtifactAct.Remove && x != ArtifactAct.Delete) return x;
        return null;
    }

    public static string Empty(ArtifactFilter f, string name = Presenter.DefaultName) => f == ArtifactFilter.Shared
        ? "Nothing shared with you yet. When a turtle you are connected to shares something, it shows here with its name."
        : $"When {name} finishes a task, what it made shows here: a video, a picture, an app, a document.";

    public const string HeldShareWhy = "Made in safe mode: it can't be shared until you clear it in Safety > In safe mode.";
    public const string GoneShareWhy = "It is no longer there, so it can't be shared.";

    /// Share on a card: off with its reason for what safe mode made or what is gone (Share.cardShare).
    public static string? ShareOffWhy(Artifact a) => a.IsHeld ? HeldShareWhy : !a.IsThere ? GoneShareWhy
        : a.Unknown ? "Turtle keeps this item apart, so it can't be shared." : null;
}
