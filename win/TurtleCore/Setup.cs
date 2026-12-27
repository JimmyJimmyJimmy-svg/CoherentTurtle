using System.Text.Json;
using System.Text.Json.Serialization;

namespace TurtleCore;

// The first-run setup, UI-free (a port of mac/Sources/CoherentTurtle/AppModel.swift's setup part and Views.swift
// SetupView's decisions). Windows adds one step the Mac does not have: this PC's honest verdict
// (`organism machine check --json`) is shown BEFORE anything is created or downloaded (owner 2026-12-26, plan section 4),
// and what it allows is decided here (SetupGate), so the window and the tests read the same rule.

public enum SetupKind { Welcome, Existing, Model, Working, Background, Done, Failed }

/// Where setup is. Text: the Working line or the Failed details. Folders: the Existing step's turtle folders.
public sealed record SetupStep(SetupKind Kind, string? Text = null, IReadOnlyList<string>? Folders = null)
{
    public static readonly SetupStep Welcome = new(SetupKind.Welcome);
    public static readonly SetupStep Model = new(SetupKind.Model);
    public static readonly SetupStep Background = new(SetupKind.Background);
    public static readonly SetupStep Done = new(SetupKind.Done);
    public static SetupStep Working(string text) => new(SetupKind.Working, text);
    public static SetupStep Failed(string why) => new(SetupKind.Failed, why);
    public static SetupStep Existing(IReadOnlyList<string> folders) => new(SetupKind.Existing, null, folders);
}

public enum SetupItemState { Waiting, Doing, Done, Failed }

/// One row of the last step's checklist (Mac SetupItem).
public sealed class SetupItem
{
    public string Id { get; init; } = "";
    public string Text { get; set; } = "";
    public SetupItemState State { get; set; } = SetupItemState.Waiting;
    public string? Detail { get; set; }
    public double? Progress { get; set; }
}

/// `organism turtle loading --json`: the engine's own progress while it loads (Mac LoadingState).
public sealed class LoadingState
{
    [JsonPropertyName("load")] public LoadInfo? Load { get; set; }

    public sealed class LoadInfo
    {
        [JsonPropertyName("model")] public string? Model { get; set; }
        /// stopped | loading | ready
        [JsonPropertyName("phase")] public string? Phase { get; set; }
        [JsonPropertyName("pct")] public int? Pct { get; set; }
        [JsonPropertyName("detail")] public string? Detail { get; set; }
        [JsonPropertyName("since_sec")] public int? SinceSec { get; set; }
    }

    public static LoadingState? Parse(string output)
    {
        foreach (var t in Toolkit.JsonCandidates(output))
        {
            try { if (JsonSerializer.Deserialize<LoadingState>(Json.Clean(t), Json.Options) is { } v) return v; }
            catch (JsonException) { }
        }
        return null;
    }
}

/// What the verdict allows (owner: "adults decide"): a check still running allows nothing; "works", "slowly" and "not
/// yet tested" continue; "will not give good results" and Windows on ARM continue only as "Continue Anyway", after the
/// words were on screen; a missing or too-old driver is fixed first (Check Again; Turtle never quietly falls back to a
/// slower path); a Windows older than 11 24H2 is refused (owner D8: "older refused with a plain message").
public sealed record SetupGate(bool Checking, bool CanContinue, string ContinueLabel, bool CheckAgain, bool Refused)
{
    public static SetupGate Of(MachineCheck? m, string? checkFailed, bool checking)
    {
        if (checking || (m == null && checkFailed == null)) return new(true, false, "Continue", false, false);
        if (m?.Verdict == null) return new(false, true, "Continue Anyway", true, false);       // could not be checked: said so
        return m.Verdict.Verdict switch
        {
            "works_well" or "works_slowly" or "not_yet_tested" => new(false, true, "Continue", false, false),
            "poor" => new(false, true, "Continue Anyway", false, false),
            "fix_first" => new(false, false, "Continue", true, false),
            "not_supported" when m.IsArm && !m.WindowsTooOld => new(false, true, "Continue Anyway", false, false),
            "not_supported" => new(false, false, "Continue", false, true),
            _ => new(false, true, "Continue Anyway", true, false),           // a verdict this app does not know yet
        };
    }
}

/// The words setup shows (Views.swift SetupView + Presenter.swift setup lines), "this PC" for "this Mac".
public static class SetupText
{
    public const string Welcome = "Turtle works for you in the background, one task at a time, with an AI model that runs on this PC. "
        + "What you write goes to that model, not to an online AI, unless you connect one yourself; tasks can still use the internet.";
    public const string Checking = "Checking this PC...";
    public const string Binder = "Do what the owner asks, one task at a time, and keep the work in this folder.";
    public const string LaterBring = "Bringing a turtle from another computer comes in a later Windows test build.";
    public const string LaterFresh = "Start Fresh on Windows comes in a later Windows test build: for now, keep this folder.";
    public const string LaterFiles = "Looking in a folder or choosing a model file comes in a later Windows test build.";
    public const string DownloadOnce = "This happens once. You can keep using your PC.";

    /// The verdict card's heading and words: "Will not give good results" + what hwcheck says.
    public static (string Head, string Say) Verdict(MachineCheck? m, string? checkFailed)
    {
        if (m?.Verdict is { } v) return ("This PC: " + MachineCheck.Head(v.Verdict), v.Say ?? "");
        if (checkFailed != null) return ("This PC could not be checked", checkFailed + " Turtle makes no promise about how well it works here.");
        return ("This PC", Checking);
    }

    /// What the person reads under the verdict about going on (null when nothing more needs saying).
    public static string? GateNote(SetupGate g) =>
        g.Refused ? "Turtle can't be set up on this PC."
        : g.CheckAgain && !g.CanContinue ? "Install what is named above, then click Check Again. Nothing has been downloaded."
        : g.ContinueLabel == "Continue Anyway" ? "You can still set Turtle up: you have read what to expect. Nothing has been downloaded yet."
        : null;

    /// "Recommended for this PC" (or the smallest one when nothing fits).
    public static string RecommendationTitle(Recommendation r) =>
        r.Fits == false ? "Smallest model (needs more memory than this PC has free for models)" : "Recommended for this PC";

    /// "Good for coding · 2.5 GB download · this machine has 16 GB of memory" (Views.swift recommendationLine).
    public static string RecommendationLine(Recommendation r)
    {
        var parts = new List<string>();
        if (!string.IsNullOrEmpty(r.Model.ForWhat)) parts.Add("Good for " + r.Model.ForWhat);
        if (r.Model.Size is long size) parts.Add(Presenter.Printf(size / 1_073_741_824.0, 1) + " GB download");
        if (!string.IsNullOrEmpty(r.Why)) parts.Add(r.Why!);
        return string.Join(" · ", parts);
    }

    /// The checklist line while the model loads (Presenter.swift setupLoadLine).
    public static (string Text, double? Progress) LoadLine(LoadingState.LoadInfo l, int seconds)
    {
        var model = Presenter.FriendlyName(string.IsNullOrEmpty(l.Model) ? "the model" : l.Model!);
        return (l.Phase ?? "") switch
        {
            "ready" => ($"{model} loaded · {Presenter.Clock(seconds)}", null),
            "loading" => l.Pct is int p ? ($"Loading {model} into memory · {p}% · {Presenter.Clock(seconds)}", p / 100.0)
                                         : ($"Loading {model} into memory · {Presenter.Clock(seconds)}", null),
            _ => ($"Starting {model} · {Presenter.Clock(seconds)}", null),
        };
    }

    /// The plain sentence for a setup that failed (Presenter.swift setupProblem), Windows words.
    public static string Problem(string raw, string folder = @"~\Turtle")
    {
        var l = raw.ToLowerInvariant();
        if (l.Contains("permission denied") || l.Contains("operation not permitted") || l.Contains("access is denied")
            || l.Contains("read-only"))
            return $"Windows didn't let Turtle write to its folder ({folder}). Check that your account may change your user "
                + "folder, then click Try Again.";
        if (l.Contains("no space") || l.Contains("disk full") || l.Contains("not enough space"))
            return "Your disk is full. Free up some space, then try again.";
        if (l.Contains("timed out") || l.Contains("timeout") || l.Contains("took too long"))
            return "This took longer than expected. Try again; if it keeps happening, restart your PC.";
        return "Something unexpected happened. Try again. If it keeps happening, the details below show what went wrong.";
    }
}

/// Where a new turtle's folder goes, and the turtle folders already on this PC. Windows keeps tasks out of Desktop,
/// Documents, Downloads, OneDrive and the other private places (core/turtle/winturn.py PRIVATE, the same list as
/// PrivateNames), so the folder is
/// %USERPROFILE%\Turtle (or Turtle-2 ... when taken), as ~/Turtle on the Mac; never inside one of those places.
public static class SetupPlaces
{
    public static bool IsOrganism(string dir) => File.Exists(Path.Combine(dir, ".organism", "organism.json"));

    /// %USERPROFILE%\Turtle, or Turtle-2 ... Turtle-50 when taken (an empty folder is used as it is).
    public static string FreshOrganism(string home, Func<string, bool>? taken = null)
    {
        taken ??= p => File.Exists(p) || (Directory.Exists(p) && Directory.EnumerateFileSystemEntries(p).Any());
        for (int i = 1; i <= 50; i++)
        {
            var p = Path.Combine(home, i == 1 ? "Turtle" : $"Turtle-{i}");
            if (!taken(p)) return p;
        }
        return Path.Combine(home, $"Turtle-{DateTimeOffset.UtcNow.ToUnixTimeSeconds()}");
    }

    /// The private place `path` is in (null when none): tasks can never use a turtle folder there. Compares text: give it
    /// real paths (RealPath, PrivatePlaces) so a link or junction cannot hide a private place (review m7).
    public static string? InsidePrivate(string path, IEnumerable<string> privatePlaces)
    {
        static string N(string p) => p.Replace('/', '\\').TrimEnd('\\');
        var t = N(path);
        foreach (var pp in privatePlaces)
        {
            if (string.IsNullOrEmpty(pp)) continue;
            var q = N(pp);
            if (string.Equals(t, q, StringComparison.OrdinalIgnoreCase) || t.StartsWith(q + "\\", StringComparison.OrdinalIgnoreCase))
                return pp;
        }
        return null;
    }

    /// The toolkit's list of private places, relative to the user folder: exactly core/turtle/winturn.py PRIVATE and
    /// PRIVATE_GLOBS (SetupTests compares them, so the two never drift apart; review m7).
    public static readonly string[] PrivateNames =
    {
        "Desktop", "Documents", "Downloads", "Music", "Pictures", "Videos", "Favorites", "Contacts", "Links",
        "Saved Games", "Searches", "OneDrive", ".ssh", ".gnupg", ".aws", ".config", ".docker", ".kube", ".azure",
        ".netrc", ".git-credentials", ".npmrc", ".pypirc", ".bash_history", ".python_history", ".psql_history",
        ".mysql_history", "AppData/Roaming", "AppData/Local/Google", "AppData/Local/Microsoft/Edge",
        "AppData/Local/BraveSoftware", "AppData/Local/Mozilla", "AppData/Local/Microsoft/Credentials",
        "AppData/Local/Microsoft/Vault", "AppData/Local/Microsoft/Outlook", "AppData/Local/Packages",
        "AppData/Local/Microsoft/TokenBroker", "AppData/Local/Microsoft/IdentityCache",
        "AppData/Local/Microsoft/OneAuth", "AppData/Local/.IdentityService", "AppData/Local/Microsoft/Windows/INetCookies",
        "AppData/Local/Microsoft/Windows/WebCache", "AppData/Local/Microsoft/Teams",
    };
    public static readonly string[] PrivateGlobs = { "OneDrive - *" };

    /// This person's private places by their real paths: the toolkit's list (PrivateNames, PrivateGlobs) in the user
    /// folder, the whole AppData (the toolkit never gives a task a folder there either), and the known folders and
    /// OneDrive folders wherever Windows has moved them. home: the user folder (tests); default this account's.
    public static List<string> PrivatePlaces(string? home = null, bool knownFolders = true)
    {
        var list = new List<string>();
        home ??= Environment.GetFolderPath(Environment.SpecialFolder.UserProfile);
        if (!string.IsNullOrEmpty(home))
        {
            foreach (var n in PrivateNames) list.Add(Path.Combine(home, n.Replace('/', Path.DirectorySeparatorChar)));
            list.Add(Path.Combine(home, "AppData"));
            foreach (var g in PrivateGlobs)
            {
                try { if (Directory.Exists(home)) list.AddRange(Directory.EnumerateDirectories(home, g)); }
                catch (Exception e) when (e is IOException or UnauthorizedAccessException) { }
            }
        }
        if (knownFolders)
        {
            foreach (var f in new[] { Environment.SpecialFolder.DesktopDirectory, Environment.SpecialFolder.MyDocuments,
                                      Environment.SpecialFolder.MyMusic, Environment.SpecialFolder.MyPictures, Environment.SpecialFolder.MyVideos })
            {
                var p = Environment.GetFolderPath(f);
                if (!string.IsNullOrEmpty(p)) list.Add(p);
            }
            foreach (var v in new[] { "OneDrive", "OneDriveConsumer", "OneDriveCommercial" })
                if (Environment.GetEnvironmentVariable(v) is { Length: > 0 } od) list.Add(od);
        }
        var real = new List<string>();
        foreach (var p in list)
        {
            var r = RealPath(p);
            if (!real.Any(x => string.Equals(x, r, StringComparison.OrdinalIgnoreCase))) real.Add(r);
        }
        return real;
    }

    /// The path with every link and junction on the way followed to where it really is (the part that does not exist
    /// yet is kept as written), as the toolkit compares (os.path.realpath).
    public static string RealPath(string path, int depth = 0)
    {
        string full;
        try { full = Path.GetFullPath(path); }
        catch (Exception e) when (e is ArgumentException or NotSupportedException or PathTooLongException) { return path; }
        if (depth > 32) return full;
        var root = Path.GetPathRoot(full) ?? "";
        var parts = full.Substring(root.Length).Split(new[] { '\\', '/' }, StringSplitOptions.RemoveEmptyEntries);
        var cur = root;
        for (int i = 0; i < parts.Length; i++)
        {
            var next = Path.Combine(cur, parts[i]);
            try
            {
                FileSystemInfo fi = Directory.Exists(next) ? new DirectoryInfo(next) : new FileInfo(next);
                if (!fi.Exists && fi.LinkTarget == null)
                    return Path.Combine(new[] { next }.Concat(parts.Skip(i + 1)).ToArray());
                if (fi.LinkTarget != null && fi.ResolveLinkTarget(true) is FileSystemInfo t)
                    next = RealPath(t.FullName, depth + 1);
            }
            catch (Exception e) when (e is IOException or UnauthorizedAccessException) { }
            cur = next;
        }
        return cur;
    }

    /// Turtle folders already on this PC: the one this app used before (unless it is the half-made one setup carries
    /// on with), then %USERPROFILE%\Turtle, Turtle-2 ... (Windows has no background service to list them by, as the
    /// Mac's `organism_common.py known` does).
    public static List<string> Existing(string home, string? appFolder, string? carryOn, Func<string, bool>? isOrganism = null)
    {
        isOrganism ??= IsOrganism;
        var found = new List<string>();
        void Add(string? p)
        {
            if (string.IsNullOrEmpty(p) || !isOrganism(p)) return;
            if (carryOn != null && FolderText.Same(p, carryOn)) return;
            if (found.Any(f => FolderText.Same(f, p))) return;
            found.Add(p);
        }
        Add(appFolder);
        for (int i = 1; i <= 50; i++) Add(Path.Combine(home, i == 1 ? "Turtle" : $"Turtle-{i}"));
        return found;
    }
}

/// Keeping the turtle's loop alive on Windows. There is no launchd/systemd here: core/turtle/service.py has no Windows
/// service, and `organism turtle ensure` starts the loop in its own process group (lib/win winjobs, breakaway) when none
/// runs, or replaces a hung one. The app is the supervisor: it runs `turtle ensure` when it starts and then every 5
/// minutes (the Mac's ensure agent's period), sooner (at most once a minute) when the status says the loop is not
/// running; starting the app when the person signs in (Settings > Background) brings the loop back after a restart.
public static class LoopKeeper
{
    public static readonly string[] Ensure = { "turtle", "ensure" };
    public static readonly TimeSpan Every = TimeSpan.FromMinutes(5);
    public static readonly TimeSpan Retry = TimeSpan.FromMinutes(1);
    /// ensure also runs the periodic jobs the Mac's ensure agent runs (host check, refresh, archive, prune: up to 2
    /// minutes each); the loop itself is started before them
    public static readonly TimeSpan Timeout = TimeSpan.FromMinutes(10);

    /// Whether `turtle ensure` is due now. Paused turtles keep their loop (it waits); a stopped loop comes back.
    public static bool Due(DateTime? lastRun, DateTime now, AppState? s)
    {
        if (lastRun is not DateTime last) return true;
        var since = now - last;
        if (since >= Every) return true;
        return s?.Mode == "turtle" && s.LoopRunning == false && since >= Retry;
    }
}
