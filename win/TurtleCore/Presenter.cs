using System.Globalization;
using System.Text;
using System.Text.RegularExpressions;

namespace TurtleCore;

/// The tray turtle's looks. Waiting (a task cannot start yet) is not a problem.
public enum Mood { Resting, Working, Waiting, NeedsYou, Problem }

/// One way out of an engine problem (EngineFit.swift EngineIssue).
public sealed record EngineIssue(string Line, string? Fix, string? Kind);

/// A button a decision can be answered with.
public sealed record Choice(string Id, string Label, bool Suggested);

/// Plain words for what the turtle is doing: a port of mac/Sources/TurtleCore/Presenter.swift (and the helpers it
/// uses from EngineFit/AppConfig/Apps/Access/Artifacts/Safety). Pure functions: the views only lay them out. The cases
/// in tests/parity/presenter.json are run against this file and against the Swift one; they must answer the same.
public static class Presenter
{
    public const string DefaultName = "Turtle";
    public const int NameMaxLength = 24;
    public const string EngineReasonPrefix = "The AI model could not run: ";
    public static readonly string NameRule = $"A name has 1 to {NameMaxLength} characters, on one line.";

    // ---- text helpers (Swift semantics: counts are user-perceived characters, whitespace runs fold to one space)

    static int Chars(string s) => new StringInfo(s).LengthInTextElements;

    static string PrefixChars(string s, int n)
    {
        var si = new StringInfo(s);
        return n >= si.LengthInTextElements ? s : si.SubstringByTextElements(0, Math.Max(0, n));
    }

    static string FoldSpace(string s)
    {
        var parts = new List<string>();
        var cur = new StringBuilder();
        foreach (var ch in s)
        {
            if (char.IsWhiteSpace(ch)) { if (cur.Length > 0) { parts.Add(cur.ToString()); cur.Clear(); } }
            else cur.Append(ch);
        }
        if (cur.Length > 0) parts.Add(cur.ToString());
        return string.Join(" ", parts);
    }

    static string UpperFirst(string s)
    {
        if (s.Length == 0) return s;
        var first = StringInfo.GetNextTextElement(s, 0);
        return first.ToUpperInvariant() + s[first.Length..];
    }

    static bool FirstIsLower(string s)
    {
        if (s.Length == 0) return false;
        var r = Rune.GetRuneAt(s, 0);
        return Rune.IsLower(r);
    }

    /// Swift's String(format: "%.<digits>f"): the double's exact value rounded half to even (C's printf). .NET's own
    /// "F" formatting rounds an exact half away from zero (2.25 -> "2.3" where the Mac says "2.2").
    public static string Printf(double v, int digits)
    {
        if (double.IsNaN(v) || double.IsInfinity(v)) return v.ToString(CultureInfo.InvariantCulture);
        long bits = BitConverter.DoubleToInt64Bits(v);
        bool neg = bits < 0;
        int exp = (int)((bits >> 52) & 0x7FF);
        long man = bits & 0xFFFFFFFFFFFFFL;
        if (exp == 0) exp = 1; else man |= 1L << 52;
        exp -= 1075;                                            // v = man * 2^exp
        var num = new System.Numerics.BigInteger(man) * System.Numerics.BigInteger.Pow(10, digits);
        var den = System.Numerics.BigInteger.One;
        if (exp >= 0) num <<= exp; else den <<= -exp;
        var q = System.Numerics.BigInteger.DivRem(num, den, out var r);
        int c = (r * 2).CompareTo(den);
        if (c > 0 || (c == 0 && !q.IsEven)) q += 1;
        var t = q.ToString(CultureInfo.InvariantCulture).PadLeft(digits + 1, '0');
        var body = digits > 0 ? t[..^digits] + "." + t[^digits..] : t;
        return (neg ? "-" : "") + body;
    }

    internal static string? NonEmpty(string? s)
    {
        var t = s?.Trim();
        return string.IsNullOrEmpty(t) ? null : t;
    }

    /// Last part of a path; '/' and (on Windows paths) '\' both separate. "a/b/" -> "b" like NSString.
    public static string LastPathComponent(string p)
    {
        var t = p.TrimEnd('/', '\\');
        if (t.Length == 0) return p.Length > 0 ? p[..1] : "";
        var i = t.LastIndexOfAny(new[] { '/', '\\' });
        return i < 0 ? t : t[(i + 1)..];
    }

    // ---- name

    /// A name the person typed, made showable, or null: control/format characters refused (ZWJ allowed), whitespace
    /// runs folded, 1-24 characters as a person counts them.
    public static string? CleanName(string? raw)
    {
        if (raw == null) return null;
        for (int i = 0; i < raw.Length; i++)
        {
            char c = raw[i];
            if (char.IsSurrogate(c))
            {
                if (char.IsHighSurrogate(c) && i + 1 < raw.Length && char.IsLowSurrogate(raw[i + 1]))
                {
                    var cat = CharUnicodeInfo.GetUnicodeCategory(raw, i);
                    if (cat == UnicodeCategory.Format || cat == UnicodeCategory.Control) return null;
                    i++;
                    continue;
                }
                return null;            // a lone surrogate
            }
            var k = CharUnicodeInfo.GetUnicodeCategory(c);
            if (k is UnicodeCategory.Control or UnicodeCategory.LineSeparator or UnicodeCategory.ParagraphSeparator)
                return null;
            if (k == UnicodeCategory.Format && c != '‍') return null;
        }
        var s = FoldSpace(raw);
        var n = Chars(s);
        return n >= 1 && n <= NameMaxLength ? s : null;
    }

    public static string TurtleName(AppState? s) => CleanName(s?.TurtleName) ?? DefaultName;

    public static string TaskPrompt(string name) => $"What should {name} do?";

    // ---- mood and headline

    public static Mood MoodOf(AppState? s, string? error)
    {
        if (s == null) return error == null ? Mood.Resting : Mood.Problem;
        if (s.Mode == "turtle" && s.LoopRunning == false && s.Paused != true) return Mood.Problem;
        if (OpenDecisions(s).Count > 0) return Mood.NeedsYou;
        if (s.Now == null && s.Paused != true && s.WaitingOnInfo != null) return Mood.Waiting;
        if (s.Now != null) return Mood.Working;
        return Mood.Resting;
    }

    public static List<AppState.Decision> OpenDecisions(AppState s) =>
        (s.Decisions ?? new()).Where(d => d.Error == null && d.Path != null).ToList();

    public static List<string> ActivityItems(AppState? s)
    {
        if (s?.Now == null) return new();
        var outp = (s.Now.Activity?.Items ?? new()).Select(NonEmpty).Where(x => x != null).Select(x => x!).ToList();
        var d = OpenDecisions(s).FirstOrDefault();
        if (d != null)
        {
            var q = NonEmpty(d.Question);
            outp.Insert(0, "Waiting for your answer" + (q != null ? ": " + OneLine(q, 120) : ""));
        }
        return outp;
    }

    /// One line: whitespace runs folded, cut at `max` characters with an ellipsis.
    public static string OneLine(string s, int max)
    {
        var t = FoldSpace(s);
        return Chars(t) <= max ? t : PrefixChars(t, max - 1) + "…";
    }

    public static string Headline(AppState? s, string? error)
    {
        if (error != null) return error;
        if (s == null) return "Starting...";
        var name = TurtleName(s);
        if (s.Mode == "turtle" && s.LoopRunning == false && s.Paused != true)
        {
            var why = NonEmpty(s.LoopWhy);
            if (why != null) return $"{name} isn't running, so new tasks will wait. Why: {Sentence(why)}";
            return $"{name} isn't running, so new tasks will wait.";
        }
        if (s.Now != null)
        {
            var line = NonEmpty(s.Now.Activity?.Line);
            if (line != null) return line;
            var what = string.IsNullOrEmpty(s.Now.Asked) ? "the next step" : s.Now.Asked;
            return $"Working on: {what}";
        }
        if (s.Paused == true) return $"Paused. {name} starts nothing new until you resume.";
        var d = OpenDecisions(s).FirstOrDefault();
        if (d != null)
        {
            var q = NonEmpty(d.Question);
            return "Waiting for your answer" + (q != null ? ": " + OneLine(q, 120) : "");
        }
        if (s.WaitingOnInfo != null) return WaitingText(s.WaitingOnInfo, name);
        var issue = EngineIssueOf(s);
        if (issue != null) return EngineHeadline(issue, name);
        if (!string.IsNullOrEmpty(s.ParkedReason)) return $"Resting: {s.ParkedReason}";
        var w = s.Waiting ?? 0;
        return w > 0 ? "Getting ready for the next step." : $"Resting. Tell {name} what to do.";
    }

    public static string WaitingText(AppState.WaitingOn w, string name = DefaultName)
    {
        int n = w.Requests ?? 1;
        var head = n > 1 ? $"Your {n} tasks are waiting: " : "Your task is waiting: ";
        var again = "";
        if (w.RetryInSec is int sec && sec > 0) again = $" {name} checks again in {Math.Max(1, (sec + 59) / 60)} min.";
        if (WaitsOnEngine(w))
        {
            var lead = n > 1 ? $"Your {n} tasks are waiting" : "Your task is waiting";
            var line = NonEmpty(w.Line) ?? EngineLine(w.Reason);
            return lead + $" because {name}'s AI model could not run." + (line != null ? $" The model engine said: {line}" : "");
        }
        switch (w.Kind ?? "")
        {
            case "model_down":
                if (w.Server != null && w.Server != "engine")
                {
                    var app = MigrationAppName(w.Server);
                    if (app == "your model server")
                        return head + $"the app {name} uses to think isn't open. Open it, or switch {name} to a model on "
                            + "this PC." + again;
                    var lead = n > 1 ? $"Your {n} tasks are waiting for {app}" : $"Your task is waiting for {app}";
                    return lead + $", which {name} uses to think. Open {app}, or switch {name} to a model on this PC." + again;
                }
                var t = NonEmpty(w.EngineText);
                if (t != null) return head + $"{name}'s AI model isn't answering: " + Sentence(t) + again;
                return head + $"{name}'s AI model isn't answering. Choose a model in Settings." + again;
            case "not_installed":
                return head + $"the AI {name} is set to use isn't on this PC. Choose a model in Settings." + again;
            case "rate_limit":
            case "overloaded":
                return head + "the online AI is busy or at its limit." + again;
            case "credit":
            case "no_credential":
                return head + "the online AI needs you to sign in or add credit." + again;
            case "parked":
                return head + $"{name} paused itself after repeated problems. Open Advanced to see why, then resume.";
            default:
                return head + $"{name} can't start it yet." + again;
        }
    }

    // ---- engine (EngineFit.swift)

    public static string? EngineLine(string? reason)
    {
        var r = reason?.Trim();
        if (string.IsNullOrEmpty(r)) return null;
        return r.StartsWith(EngineReasonPrefix, StringComparison.Ordinal) ? r[EngineReasonPrefix.Length..] : r;
    }

    public static bool WaitsOnEngine(AppState.WaitingOn? w) => w != null && (w.WaitingOnWhat == "model" || w.Kind == "model");

    public static EngineIssue? EngineIssueOf(AppState? s)
    {
        if (s == null) return null;
        var c1 = s.EngineProblemInfo;
        if (s.WaitingOnInfo is { } w && WaitsOnEngine(w))
        {
            var line = NonEmpty(w.Line) ?? EngineLine(w.Reason) ?? NonEmpty(c1?.Line)
                ?? "the model engine stopped without saying why";
            return new EngineIssue(line, w.Fix ?? c1?.Fix, c1?.Kind);
        }
        if (c1 != null && NonEmpty(c1.Line) is { } l) return new EngineIssue(l, c1.Fix, c1.Kind);
        return null;
    }

    public static string EngineHeadline(EngineIssue i, string name = DefaultName) =>
        $"{name}'s AI model could not run. The model engine said: {i.Line}";

    /// Waiting because Turtle's own engine isn't answering (not another app's server).
    public static bool OwnEngineDown(AppState.WaitingOn? w) =>
        w != null && w.Kind == "model_down" && (w.EngineState != null || w.Server == null || w.Server == "engine");

    /// Whether choosing a model is the way out.
    public static bool NeedsModel(AppState.WaitingOn? w) =>
        new[] { "model_down", "not_installed", "model" }.Contains(w?.Kind ?? "") || w?.WaitingOnWhat == "model";

    static readonly Dictionary<string, string> KnownApps = new()
    {
        ["lmstudio"] = "LM Studio", ["ollama"] = "Ollama", ["unsloth"] = "Unsloth", ["jan"] = "Jan",
        ["gpt4all"] = "GPT4All", ["llamafile"] = "llamafile",
    };

    public static string MigrationAppName(string raw)
    {
        var k = raw.ToLowerInvariant().Replace("-", "").Replace("_", "");
        return KnownApps.TryGetValue(k, out var v) ? v : "your model server";
    }

    // ---- abandon

    public static bool ShowsAbandonQuestion(string? asked, string here, bool menuBarWindow) => asked == here && !menuBarWindow;

    /// Could these words be "stop working on X"? (core/turtle/abandon.py decides; this only saves a call)
    public static bool MayBeStop(string text)
    {
        var t = text.ToLowerInvariant().Trim().Replace("’", "'");
        foreach (var p in new[] { "please ", "ok, ", "okay, ", "ok ", "okay ", "hey, ", "hey " })
            if (t.StartsWith(p, StringComparison.Ordinal)) { t = t[p.Length..]; break; }
        return new[] { "stop ", "quit ", "don't ", "dont ", "do not ", "never ", "no need to ", "you don't need to ",
            "abandon ", "give up on ", "forget about ", "never mind", "nevermind" }.Any(x => t.StartsWith(x, StringComparison.Ordinal));
    }

    /// The plain why under a request you said no to, or one waiting for your yes on a card (owner 2026-12-28; the Mac's
    /// RequestRow); null otherwise.
    public static string? RequestWhy(AppState.Request r) =>
        (r.State == "stopped" || (r.State == "waiting" && r.WaitingOn == "approval")) && !string.IsNullOrEmpty(r.Reason)
            ? r.Reason : null;

    public static bool CanAbandon(AppState.Request r) =>
        r.Id != "pending" && new[] { "working", "waiting", "failed", "stopped" }.Contains(r.State ?? "");

    /// The line under a request in the feed: its state in plain words, why it waits, and when.
    public static string RequestMeta(AppState.Request r, AppState.WaitingOn? waitingOn, DateTimeOffset now,
                                     string name = DefaultName)
    {
        var parts = new List<string>();
        switch (r.State ?? "")
        {
            case "working":
                if (r.Detail == "making the picture") parts.Add("Making the picture");
                else if (!string.IsNullOrEmpty(r.Detail)) parts.Add(r.Detail);
                else parts.Add("Working on it");
                break;
            case "done":
                if (r.Image != null) parts.Add("Picture ready");
                if (!string.IsNullOrEmpty(r.Detail)) parts.Add(r.Detail);
                break;
            case "stopped": parts.Add("Stopped"); break;
            case "abandoned": parts.Add($"Abandoned: {name} will not go back to it"); break;
            case "failed": parts.Add("Did not finish"); break;
            default:
                if (r.WaitingOn == "approval")        // its session asked you on a card; it goes on after your yes
                {
                    parts.Add("Waiting for your yes");
                    break;
                }
                if (r.WaitingOn == "continue")
                {
                    if (r.ContinueKind == "parts" && NonEmpty(r.Detail) is { } d) { parts.Add(d); break; }
                    parts.Add(r.ContinueKind switch
                    {
                        "context" => "Continuing: the session used its context budget",
                        "parts" => "Working in parts: each part runs in its own session",
                        "plan" => "Continuing: making a clearer plan first",
                        _ => "Continuing: the answer reached the model's length limit",
                    });
                    break;
                }
                bool onEngine = r.WaitingOn == "model" || (r.ReasonKind ?? waitingOn?.Kind) == "model";
                var key = onEngine ? "model" : r.ReasonKind ?? waitingOn?.Kind ?? "";
                parts.Add(key switch
                {
                    "model" => "Waiting: the AI model could not run",
                    "model_down" => "Waiting: the AI model isn't answering",
                    "not_installed" => "Waiting: no AI model set up",
                    "rate_limit" or "overloaded" => "Waiting: the online AI is busy",
                    "credit" or "no_credential" => "Waiting: the online AI needs sign-in or credit",
                    "parked" => $"Waiting: {name} paused itself",
                    "" => "Waiting to start",
                    _ => $"Waiting: {name} can't start it yet",
                });
                break;
        }
        bool ended = new[] { "done", "stopped", "failed" }.Contains(r.State ?? "");
        var when = Ago(ended ? (r.EndedAt ?? r.At) : r.At, now);
        if (when.Length > 0) parts.Add(when);
        return parts.Count == 0 && r.State == "done" ? "Done" : string.Join(" · ", parts);
    }

    // ---- time and numbers

    public static string Clock(int? seconds)
    {
        int s = Math.Max(0, seconds ?? 0);
        if (s >= 3600) return $"{s / 3600}:{(s / 60) % 60:00}:{s % 60:00}";
        return $"{s / 60}:{s % 60:00}";
    }

    public static string Sentence(string s)
    {
        var t = s.Trim();
        if (FirstIsLower(t)) t = UpperFirst(t);
        if (t.Length > 0 && !".!?".Contains(t[^1])) t += ".";
        return t;
    }

    public static string? Since(double? minutes) => minutes is double m ? "for " + Duration(m * 60) : null;

    public static string Duration(double? seconds)
    {
        if (seconds is not double s || s < 0) return "";
        if (s < 60) return "under a minute";
        int m = (int)Math.Round(s / 60, MidpointRounding.AwayFromZero);
        if (m < 60) return $"{m} min";
        int h = m / 60, r = m % 60;
        return r == 0 ? $"{h} h" : $"{h} h {r} min";
    }

    public static string OutcomeText(string? outcome)
    {
        switch (outcome ?? "")
        {
            case "ok": return "Done";
            case "stopped": return "Stopped";
            case "limit": case "rate_limited": case "quota": case "usage_limit": return "Stopped at a limit";
            case "auth": case "auth_error": case "no_credit": case "billing": return "Could not reach the AI";
            case "crash": case "unknown": return "Did not finish";
            case "waiting_for_yes": return "Asked for your yes";     // that session ended on a card (0.2.4-test.2)
            case "no_change": return "Nothing was changed";
            case "continues_after_yes": return "Goes on after your yes";
            default:
                if (outcome == null) return "Finished";
                return Capitalized(outcome.Replace("_", " "));
        }
    }

    public static bool IsGood(string? outcome) => outcome == "ok";

    /// Foundation's `capitalized`: a letter after anything that is not a letter (start, space, '-', a digit) is
    /// upper case, every other letter lower case ("out-of-memory" -> "Out-Of-Memory", "e2e" -> "E2E").
    public static string Capitalized(string s)
    {
        var sb = new StringBuilder(s.Length);
        bool prevLetter = false;
        foreach (var r in s.EnumerateRunes())
        {
            bool letter = Rune.IsLetter(r);
            sb.Append((letter ? (prevLetter ? Rune.ToLowerInvariant(r) : Rune.ToUpperInvariant(r)) : r).ToString());
            prevLetter = letter;
        }
        return sb.ToString();
    }

    public static string TimeLeft(double seconds)
    {
        if (seconds < 60) return "Less than a minute left";
        int min = (int)Math.Ceiling(seconds / 60);
        if (min < 60) return min == 1 ? "About a minute left" : $"About {min} minutes left";
        int h = min / 60, m = min % 60;
        var hours = h == 1 ? "1 hour" : $"{h} hours";
        return m == 0 ? $"About {hours} left" : $"About {hours} {m} min left";
    }

    static readonly Regex IsoFull = new(@"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(Z|[+-]\d{2}:?\d{2})$", RegexOptions.CultureInvariant);

    /// An internet date-time without fractional seconds (Swift's ISO8601DateFormatter .withInternetDateTime).
    public static DateTimeOffset? Date(string? iso)
    {
        if (iso == null || !IsoFull.IsMatch(iso)) return null;
        return DateTimeOffset.TryParse(iso, CultureInfo.InvariantCulture, DateTimeStyles.AssumeUniversal, out var d)
            ? d : null;
    }

    /// "just now", "12 min ago", "3 h ago", "yesterday", "4 days ago".
    public static string Ago(string? iso, DateTimeOffset now)
    {
        if (Date(iso) is not DateTimeOffset d) return "";
        var s = (now - d).TotalSeconds;
        if (s < 90) return "just now";
        if (s < 3600) return $"{(int)(s / 60)} min ago";
        if (s < 86400) return $"{(int)(s / 3600)} h ago";
        if (s < 2 * 86400) return "yesterday";
        return $"{(int)(s / 86400)} days ago";
    }

    // ---- decisions, results, pill, spend

    public static List<Choice> Choices(AppState.Decision d) => (d.InputType ?? "single-select") switch
    {
        "single-select" => (d.Options ?? new()).Select(o => new Choice(o.Id, o.Label ?? o.Id, o.Recommended == true)).ToList(),
        "yes-no" => new() { new("yes", "Yes", false), new("no", "No", false) },
        "approve-with-notes" => new() { new("approve", "Approve", false), new("reject", "Reject", false) },
        _ => new(),
    };

    public static bool IsAppUrl(string? s)
    {
        var t = s?.Trim(' ');
        if (t == null || !t.ToLowerInvariant().StartsWith("http://", StringComparison.Ordinal)) return false;
        if (!Uri.TryCreate(t, UriKind.Absolute, out var u) || u.Scheme != "http" || u.UserInfo.Length > 0) return false;
        var h = u.Host.ToLowerInvariant();
        return h == "127.0.0.1" || h == "localhost";
    }

    public static string OpenLabel(AppState.TurnResult r)
    {
        var o = r.Open;
        if (string.IsNullOrEmpty(o)) return "Open";
        var kind = r.OpenKind ?? (IsAppUrl(o) ? "app" : null);
        var name = LastPathComponent(o);
        var fileLabel = name.Length == 0 || name.StartsWith('.') ? "Open file" : $"Open {name}";
        return kind switch
        {
            "app" => "Open app",
            "folder" => "Open folder",
            "file" => fileLabel,
            _ => r.Changed is { Count: > 0 } ? fileLabel : "Open folder",
        };
    }

    public static bool IsHiddenPath(string path) =>
        path.Split('/', '\\').Any(p => p.StartsWith('.') && p != "." && p != "..");

    /// Every file a finished task made or changed, without dot-files, app addresses or repeats.
    public static List<string> ShownFiles(AppState.TurnResult r)
    {
        var seen = new HashSet<string>();
        return (r.Files ?? new()).Where(f => f.Length > 0 && !IsHiddenPath(f) && !IsAppUrl(f) && seen.Add(f)).ToList();
    }

    /// File types that run something when opened: Open shows them in Explorer instead (Apps.swift launcherExtensions
    /// plus what Windows runs on a double click).
    public static readonly HashSet<string> LauncherExtensions = new(StringComparer.OrdinalIgnoreCase)
    {
        "command", "tool", "terminal", "app", "webloc", "inetloc", "fileloc", "workflow", "scpt", "scptd", "applescript",
        "pkg", "mpkg", "dmg", "sh", "bash", "zsh", "csh", "jar", "url", "desktop", "action", "prefpane", "saver", "kext",
        "shortcut", "exe", "bat", "ps1", "py", "pyw", "pl", "rb",
        // Windows
        "cmd", "com", "lnk", "pif", "scr", "msi", "msp", "msix", "msixbundle", "appx", "appxbundle", "appinstaller",
        "vbs", "vbe", "js", "jse", "wsf", "wsh", "hta", "cpl", "msc", "reg", "psm1", "psd1", "application", "appref-ms",
        "settingcontent-ms", "library-ms", "search-ms", "searchconnector-ms", "diagcab", "gadget", "inf", "xll",
    };

    public static bool IsLauncher(string path)
    {
        var name = LastPathComponent(path);
        var dot = name.LastIndexOf('.');
        return dot > 0 && LauncherExtensions.Contains(name[(dot + 1)..]);
    }

    public static string? NeededFolder(string? reasonKind, string? needsFolder) =>
        reasonKind == "folder_not_granted" && !string.IsNullOrEmpty(needsFolder) ? needsFolder : null;

    public static string? WantedFolder(string? needsFolder) => string.IsNullOrEmpty(needsFolder) ? null : needsFolder;

    public static string Pill(Mood mood, bool paused) => mood switch
    {
        Mood.Resting => paused ? "Paused" : "Resting",
        Mood.Working => "Working",
        Mood.Waiting => "Waiting",
        Mood.NeedsYou => "Needs you",
        _ => "Problem",
    };

    /// The tray icon's picture for a mood (mac MoodIcon.key).
    public static string IconKey(Mood mood, bool paused)
    {
        if (paused && mood == Mood.Resting) return "paused";
        return mood switch
        {
            Mood.Resting => "resting",
            Mood.Working => "working",
            Mood.Waiting or Mood.NeedsYou => "needs",
            _ => "problem",
        };
    }

    public static string? SpendLine(AppState s)
    {
        if ((s.DefaultPipe ?? "open") == "open" && !((s.Spend?.CapUsd ?? 0) > 0)) return null;
        var spent = Printf(s.Spend?.SpentUsd ?? 0, 2);
        var period = s.Spend?.Period ?? "month";
        if (s.Spend?.CapUsd is double cap && cap > 0)
            return $"Spent {spent} of {Printf(cap, 2)} USD this {period}";
        return $"Spent {spent} USD this {period}";
    }

    public static string ModelLine(AppState.ModelInfo? m, IReadOnlyDictionary<string, string>? names = null)
    {
        if (m?.Model is not string id) return "No model chosen yet";
        if (names != null && names.TryGetValue(id, out var n) && n.Length > 0) return n;
        return id.EndsWith(".gguf", StringComparison.Ordinal) ? id[..^5] : id;
    }

    /// Artifacts added since the Artifacts tab was last opened (null = nothing to say).
    public static int? ArtifactsNew(int? total, int? seen)
    {
        if (total is not int t) return null;
        var n = t - (seen ?? t);
        return n > 0 ? n : null;
    }

    /// The Safety button's count and whether any open alert is critical (null: no alerts).
    public static (int Count, bool Critical)? SafetyBadge(Safety? s) =>
        s == null || s.Alerts.Count == 0 ? null : (s.TotalOpen, s.HasCritical);

    /// What a screen reader says for the Safety button.
    public static string SafetySpoken(Safety? s) => SafetyBadge(s) switch
    {
        null => "Safety",
        { Count: 1 } => "Safety, 1 alert",
        var b => $"Safety, {b.Value.Count} alerts",
    };

    /// The Turtle window's one safety line (owner 2026-12-27; Mac SafetyAlertLine.line): null with no open alerts,
    /// else "Safety alert: <the most serious alert>" / "<n> safety alerts: <...>" (critical first, else the first).
    public static string? SafetyAlertLine(Safety? s)
    {
        if (SafetyBadge(s) is not { } b) return null;
        var pick = s!.Alerts.FirstOrDefault(a => a.Severity == "critical") ?? s.Alerts.FirstOrDefault();
        var first = (pick?.Text ?? "").Trim();
        var head = b.Count == 1 ? "Safety alert" : $"{b.Count} safety alerts";
        return first.Length == 0 ? head + "." : head + ": " + first;
    }

    // ---- model names

    static readonly Regex Junk = new(@"^(gguf|mlx|instruct|chat|it|ud|hf|bf16|f16|fp16|f32|\d+bit|i?q\d(_[a-z0-9]+)*|q\d_\d)$",
        RegexOptions.IgnoreCase | RegexOptions.CultureInvariant);
    static readonly Regex QuantHead = new(@"^(i?q\d|ud)$", RegexOptions.IgnoreCase | RegexOptions.CultureInvariant);
    static readonly Regex QuantTail = new(@"^[a-z0-9]{1,2}$", RegexOptions.IgnoreCase | RegexOptions.CultureInvariant);
    static readonly Regex SizeWord = new(@"^\d+[bB]$", RegexOptions.CultureInvariant);
    static readonly Regex SizeUpper = new(@"^[a-z]?\d+(\.\d+)?[bm]$", RegexOptions.CultureInvariant);
    static readonly Regex TrailParen = new(@"\s*\([^)]*\)\s*$", RegexOptions.CultureInvariant);

    /// "Qwen3 8B" from "unsloth/Qwen3-8B-GGUF · Qwen3-8B-Q4_K_M" (the raw name stays available as a tooltip).
    public static string FriendlyName(string raw)
    {
        var s = raw.Split(" · ")[0];
        var mm = TrailParen.Match(s);
        if (mm.Success) s = s.Remove(mm.Index, mm.Length);
        if (s.Contains('/')) s = LastPathComponent(s);
        foreach (var ext in new[] { ".gguf", ".safetensors" })
            if (s.ToLowerInvariant().EndsWith(ext, StringComparison.Ordinal)) s = s[..^ext.Length];
        if (s.EndsWith(":latest", StringComparison.Ordinal)) s = s[..^7];
        bool spaced = s.Contains(' ');
        var pieces = spaced
            ? s.Split(' ', StringSplitOptions.RemoveEmptyEntries).ToList()
            : s.Replace(":", "-").Split(new[] { '-', '_' }, StringSplitOptions.RemoveEmptyEntries).ToList();
        var words = new List<string>();
        int i = 0;
        while (i < pieces.Count)
        {
            var p = pieces[i];
            if (!spaced && QuantHead.IsMatch(p))
            {
                i++;
                while (i < pieces.Count && pieces[i].Length <= 2 && QuantTail.IsMatch(pieces[i]) && !SizeWord.IsMatch(pieces[i])) i++;
                continue;
            }
            i++;
            if (Junk.IsMatch(p)) continue;
            var w = p;
            if (SizeUpper.IsMatch(w)) w = w.ToUpperInvariant();
            if (FirstIsLower(w)) w = UpperFirst(w);
            if (words.Count == 0 || !string.Equals(words[^1].ToLowerInvariant(), w.ToLowerInvariant(), StringComparison.Ordinal))
                words.Add(w);
        }
        int half = words.Count / 2;
        if (words.Count >= 2 && words.Count % 2 == 0 && words.Take(half).SequenceEqual(words.Skip(half))) words = words.Take(half).ToList();
        var outp = string.Join(" ", words);
        return outp.Length == 0 ? raw : outp;
    }
}
