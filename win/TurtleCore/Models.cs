using System.Text.Json;
using System.Text.Json.Serialization;

namespace TurtleCore;

// The model choice, UI-free (a port of mac/Sources/TurtleCore/ModelFinder.swift + AppState.swift's DownloadProgress /
// DownloadClock / Recommendation, and AppModel.swift's model part). Settings > Model uses it; the setup flow (next
// wave) reuses it for the first model download: the list, the recommendation for this PC, use, download with
// progress and Cancel, and what the machine check says. Every action is an existing toolkit command.

/// `organism model finder --json` (core/model/finder.py): every model Turtle can get or has, with our own neutral
/// family badge and whether it fits this PC; the model in use; the advisor's words; a suggestion only when it helps.
public sealed class ModelFinder
{
    [JsonPropertyName("machine")] public MachineInfo? Machine { get; set; }
    [JsonPropertyName("current")] public Row? Current { get; set; }
    [JsonPropertyName("rows")] public List<Row> Rows { get; set; } = new();
    [JsonPropertyName("advice")] public Advice? AdviceInfo { get; set; }
    [JsonPropertyName("suggestion")] public Suggestion? SuggestionInfo { get; set; }
    /// what the Hugging Face lookup said (e.g. it could not be reached and the kept list is shown)
    [JsonPropertyName("hub_notes")] public List<string>? HubNotes { get; set; }
    [JsonPropertyName("work_context")] public int? WorkContext { get; set; }

    public sealed class MachineInfo
    {
        [JsonPropertyName("total_mb")] public int? TotalMb { get; set; }
        [JsonPropertyName("budget_mb")] public int? BudgetMb { get; set; }
    }

    /// A coloured tile with the family's initial plus its text name (no brand logos). tone -1 = the neutral badge.
    public sealed class Badge
    {
        [JsonPropertyName("key")] public string Key { get; set; } = "other";
        [JsonPropertyName("label")] public string Label { get; set; } = "Model";
        [JsonPropertyName("initial")] public string Initial { get; set; } = "·";
        [JsonPropertyName("tone")] public int Tone { get; set; } = -1;
    }

    public sealed class Fit
    {
        /// fits | tight | wont_fit | unknown
        [JsonPropertyName("state")] public string State { get; set; } = "unknown";
        [JsonPropertyName("context")] public int? Context { get; set; }
        [JsonPropertyName("why")] public string? Why { get; set; }

        public string Label => State switch
        {
            "fits" => "Fits this PC",
            "tight" => "Tight fit",
            "wont_fit" => "Won't fit",
            _ => "Fit unknown",
        };
        public bool Runs => State != "wont_fit";
    }

    public sealed class Row
    {
        [JsonPropertyName("id")] public string Id { get; set; } = "";
        [JsonPropertyName("name")] public string Name { get; set; } = "";
        [JsonPropertyName("badge")] public Badge Badge { get; set; } = new();
        [JsonPropertyName("format")] public string? Format { get; set; }
        [JsonPropertyName("quant")] public string? Quant { get; set; }
        [JsonPropertyName("size_gb")] public double? SizeGb { get; set; }
        [JsonPropertyName("context_max")] public int? ContextMax { get; set; }
        [JsonPropertyName("fit")] public Fit Fit { get; set; } = new();
        [JsonPropertyName("here")] public bool Here { get; set; }
        [JsonPropertyName("in_use")] public bool InUse { get; set; }
        /// catalog | imported | server | hub
        [JsonPropertyName("source")] public string? Source { get; set; }
        [JsonPropertyName("experimental")] public bool? Experimental { get; set; }
        /// false for models Turtle has not tested: shown as "not tested by Turtle"
        [JsonPropertyName("tested")] public bool? Tested { get; set; }
        [JsonPropertyName("licence")] public string? Licence { get; set; }
        [JsonPropertyName("for")] public string? ForWhat { get; set; }
        [JsonPropertyName("tags")] public List<string>? Tags { get; set; }
        /// the model in use only: the context it runs at, and whether its engine is loaded now
        [JsonPropertyName("context")] public int? Context { get; set; }
        [JsonPropertyName("loaded")] public bool? Loaded { get; set; }
        [JsonPropertyName("family")] public string? Family { get; set; }
        [JsonPropertyName("account")] public string? Account { get; set; }
        [JsonPropertyName("repo")] public string? Repo { get; set; }
        [JsonPropertyName("catalog_id")] public string? CatalogId { get; set; }
        [JsonPropertyName("other_sizes")] public List<OtherSize>? OtherSizes { get; set; }

        /// "2.6 GB · Q4_K_M · 16K": size, compression, and the context it runs at here (or its own maximum).
        public string Detail
        {
            get
            {
                var p = new List<string>();
                if (SizeGb is double s && s > 0) p.Add(Presenter.Printf(s, 1) + " GB");
                if (!string.IsNullOrEmpty(Quant)) p.Add(Quant!);
                if ((Context ?? Fit.Context ?? ContextMax) is int c && c > 0) p.Add($"{c / 1024}K");
                return string.Join(" · ", p);
            }
        }
        public bool IsTested => Tested != false;
        /// Downloaded (or imported) and usable from this PC: the picker's "On this PC".
        public bool IsHere => Here && Source != "server";
        /// "from unsloth · 16.4 GB download": who made it and what it costs to get (models not here yet).
        public string? SourceLine
        {
            get
            {
                var p = new List<string>();
                if (!string.IsNullOrEmpty(Account)) p.Add("from " + Account);
                if (!Here && SizeGb is double s && s > 0) p.Add(Presenter.Printf(s, 1) + " GB download");
                return p.Count == 0 ? null : string.Join(" · ", p);
            }
        }
        public bool Deletable => Here && !InUse && Source != "server";
        /// What the action button says (null = no button).
        public string? ActionLabel => InUse ? null : Here ? "Use" : "Download and Use";
        /// The badge label, the detail, and test / untested labels (ModelLine.facts).
        public string Facts
        {
            get
            {
                var p = new List<string> { Badge.Label };
                if (Detail.Length > 0) p.Add(Detail);
                if (Experimental == true) p.Add("test model");
                if (!IsTested) p.Add("not tested by Turtle");
                return string.Join(" · ", p);
            }
        }
    }

    /// Another size of a hub model: its own id for `organism model use`, and its fit here.
    public sealed class OtherSize
    {
        [JsonPropertyName("id")] public string Id { get; set; } = "";
        [JsonPropertyName("quant")] public string? Quant { get; set; }
        [JsonPropertyName("size_gb")] public double? SizeGb { get; set; }
        [JsonPropertyName("fit")] public Fit? Fit { get; set; }
        public bool Runs => Fit?.Runs ?? false;
        /// "UD-Q8_K_XL · 21.3 GB · 128K", or the reason it can't run here.
        public string Label
        {
            get
            {
                var p = new List<string> { Quant ?? Id };
                if (SizeGb is double s && s > 0) p.Add(Presenter.Printf(s, 1) + " GB");
                if (Runs && Fit?.Context is int c && c > 0) p.Add($"{c / 1024}K");
                var line = string.Join(" · ", p);
                return !Runs && !string.IsNullOrEmpty(Fit?.Why) ? line + ": " + Fit!.Why : line;
            }
        }
    }

    public sealed class Advice
    {
        /// switch | small_steps | none
        [JsonPropertyName("advice")] public string Kind { get; set; } = "none";
        [JsonPropertyName("text")] public string? Text { get; set; }
        [JsonPropertyName("command")] public string? Command { get; set; }
    }

    public sealed class Suggestion
    {
        /// advisor | no_model | does_not_fit
        [JsonPropertyName("why")] public string Why { get; set; } = "";
        [JsonPropertyName("id")] public string? Id { get; set; }
        [JsonPropertyName("name")] public string? Name { get; set; }
        [JsonPropertyName("context")] public int? Context { get; set; }
        [JsonPropertyName("text")] public string? Text { get; set; }
        [JsonPropertyName("command")] public string? Command { get; set; }
        [JsonPropertyName("download_gb")] public double? DownloadGb { get; set; }
        [JsonPropertyName("here")] public bool? Here { get; set; }

        /// The context to start with: the suggestion's own, else the one in its command ("... --context 16384").
        public int? StartContext
        {
            get
            {
                if (Context is int c) return c;
                if (Command == null) return null;
                var w = Command.Split(' ', StringSplitOptions.RemoveEmptyEntries);
                int i = Array.IndexOf(w, "--context");
                return i >= 0 && i + 1 < w.Length && int.TryParse(w[i + 1], out var v) ? v : null;
            }
        }
        public string ButtonLabel => Here == true ? "Use It" : "Download and Use";
        public string Title => Why == "advisor" ? "A better setup for this PC" : "Suggested for this PC";
    }

    public static ModelFinder? Parse(string json)
    {
        try { return JsonSerializer.Deserialize<ModelFinder>(Json.Clean(json), Json.Options); }
        catch (JsonException) { return null; }
    }

    /// Models on this PC, the one in use first.
    public List<Row> Downloaded => Rows.Where(r => r.IsHere).ToList();

    /// "Runs at 256K context": the context a model will run at on this PC, shown before it is loaded.
    public static string? ContextLine(Fit fit, int? inUse = null)
    {
        if (inUse is int c0 && c0 > 0) return $"Runs at {c0 / 1024}K context";
        if (fit.Context is not int c || c <= 0) return null;
        return fit.Runs ? $"Runs at {c / 1024}K context" : $"Would run at only {c / 1024}K context";
    }

    /// The picker's "Recommended for this PC": models Turtle can download, split into those that run here and those
    /// that don't (shown only on request, with why).
    public static (List<Row> Runs, List<Row> WontRun) ToGet(IEnumerable<Row> rows)
    {
        var get = rows.Where(r => !r.Here && r.Source != "server" && r.Source != "imported").ToList();
        return (get.Where(r => r.Fit.Runs).ToList(), get.Where(r => !r.Fit.Runs).ToList());
    }

    /// The list after the search box (done here, so typing needs no toolkit call).
    public static List<Row> Filter(IEnumerable<Row> rows, string search, bool fitsOnly = false, string? tag = null)
    {
        var q = search.Trim().ToLowerInvariant();
        return rows.Where(r =>
        {
            if (q.Length > 0)
            {
                var hay = string.Join(" ", r.Name, r.Id, r.Badge.Label, r.Quant ?? "", r.ForWhat ?? "", r.Account ?? "").ToLowerInvariant();
                if (!hay.Contains(q, StringComparison.Ordinal)) return false;
            }
            if (fitsOnly && !(r.Fit.State is "fits" or "tight")) return false;
            if (tag != null && !(r.Tags ?? new()).Contains(tag)) return false;
            return true;
        }).ToList();
    }
}

/// `organism model delete <id> [--yes] --json`: what deleting would free (or why not), and what it did.
public sealed class DeletePlan
{
    [JsonPropertyName("ok")] public bool Ok { get; set; }
    /// delete | forget | null (refused)
    [JsonPropertyName("action")] public string? Action { get; set; }
    [JsonPropertyName("id")] public string Id { get; set; } = "";
    [JsonPropertyName("name")] public string? Name { get; set; }
    [JsonPropertyName("path")] public string? Path { get; set; }
    [JsonPropertyName("bytes")] public long? Bytes { get; set; }
    [JsonPropertyName("why")] public string? Why { get; set; }
    [JsonPropertyName("done")] public bool? Done { get; set; }
    [JsonPropertyName("freed_bytes")] public long? FreedBytes { get; set; }
    [JsonPropertyName("warning")] public string? Warning { get; set; }

    public string Title => Action == "forget" ? "Forget this model?" : "Delete this model?";

    /// The question's sentence.
    public string Sentence
    {
        get
        {
            var n = Name ?? Id;
            if (!Ok) return $"{n} can't be deleted: {Why ?? "Turtle refused"}.";
            if (Action == "forget") return $"Turtle forgets {n}. Your file stays where it is.";
            var s = $"Delete {n} from this PC? This frees {Presenter.Printf((Bytes ?? 0) / 1_073_741_824.0, 1)} GB. You can download it again later.";
            return string.IsNullOrEmpty(Warning) ? s : s + " Note: " + Warning + ".";
        }
    }
    public string ConfirmLabel => Action == "forget" ? "Forget" : "Delete";
}

/// `organism model unload --json`.
public sealed class UnloadReply
{
    [JsonPropertyName("ok")] public bool Ok { get; set; }
    [JsonPropertyName("stopped")] public List<int>? Stopped { get; set; }
    [JsonPropertyName("freed_mb")] public int? FreedMb { get; set; }
    [JsonPropertyName("why")] public string? Why { get; set; }
    public string Sentence =>
        (Stopped?.Count ?? 0) > 0 ? $"Unloaded. {FreedMb ?? 0} MB went back to your apps; the next task loads the model again."
        : Ok ? "No model is loaded right now." : $"Not unloaded: {Why ?? "the model did not stop"}.";
}

/// `organism model recommend --json`: the model that suits this PC (setup's first download).
public sealed class Recommendation
{
    [JsonPropertyName("model")] public Entry Model { get; set; } = new();
    [JsonPropertyName("why")] public string? Why { get; set; }
    /// false when nothing fits this PC's memory budget: the model is then the smallest one, not a recommendation.
    [JsonPropertyName("fits")] public bool? Fits { get; set; }

    public sealed class Entry
    {
        [JsonPropertyName("id")] public string Id { get; set; } = "";
        [JsonPropertyName("name")] public string? Name { get; set; }
        [JsonPropertyName("size")] public long? Size { get; set; }
        [JsonPropertyName("for")] public string? ForWhat { get; set; }
    }
}

/// `organism machine check --json` (core/turtle/hwcheck.py): what this PC is and an honest verdict before any
/// download. Nothing personal is in it.
public sealed class MachineCheck
{
    [JsonPropertyName("result")] public Result? Verdict { get; set; }
    [JsonPropertyName("ram_mb")] public int? RamMb { get; set; }
    [JsonPropertyName("disk_free_mb")] public long? DiskFreeMb { get; set; }
    [JsonPropertyName("cpu")] public CpuInfo? Cpu { get; set; }
    [JsonPropertyName("os")] public OsInfo? Os { get; set; }

    public sealed class OsInfo
    {
        [JsonPropertyName("system")] public string? System { get; set; }
        [JsonPropertyName("build")] public int? Build { get; set; }
    }

    /// The oldest Windows Turtle runs on: 11 24H2 / Server 2025 (hwcheck MIN_BUILD; owner D8).
    public const int MinBuild = 26100;

    public sealed class CpuInfo
    {
        /// the real machine's processor (amd64 / arm64), also under x64 emulation (hwcheck arch_from_machines)
        [JsonPropertyName("arch")] public string? Arch { get; set; }
        [JsonPropertyName("emulated")] public bool? Emulated { get; set; }
    }

    /// Windows on ARM (Snapdragon): not supported in 0.2, an honest verdict the person may still go past (owner D4).
    public bool IsArm => Cpu?.Arch?.ToLowerInvariant() is "arm64" or "arm";

    /// This Windows is older than Turtle needs (hwcheck checks the version before the processor: an ARM PC on an older
    /// Windows gets the version's refusal, not the ARM verdict).
    public bool WindowsTooOld => Os?.System == "windows" && Os.Build is int b && b > 0 && b < MinBuild;

    public sealed class Result
    {
        /// works_well | works_slowly | poor | not_yet_tested | fix_first | not_supported
        [JsonPropertyName("verdict")] public string Verdict { get; set; } = "";
        [JsonPropertyName("say")] public string? Say { get; set; }
        [JsonPropertyName("class_label")] public string? ClassLabel { get; set; }
        [JsonPropertyName("engine")] public string? Engine { get; set; }
        [JsonPropertyName("gpu")] public string? Gpu { get; set; }
    }

    /// The verdict in words (hwcheck.words' heading).
    public static string Head(string verdict) => verdict switch
    {
        "works_well" => "Works well",
        "works_slowly" => "Works, but slowly",
        "poor" => "Will not give good results",
        "not_yet_tested" => "Not yet tested",
        "fix_first" => "Fix this first",
        "not_supported" => "Not supported",
        _ => "Not checked",
    };

    /// "Not yet tested: Turtle has not yet been measured on ..." (what the person reads before downloading).
    public string Line => Verdict == null ? "This PC could not be checked." : $"{Head(Verdict.Verdict)}: {Verdict.Say ?? ""}".TrimEnd(' ', ':');

    /// Whether a download should be offered without a warning first.
    public bool Good => Verdict?.Verdict is "works_well" or "works_slowly";

    public static MachineCheck? Parse(string json)
    {
        foreach (var t in Toolkit.JsonCandidates(json))
        {
            try
            {
                var m = JsonSerializer.Deserialize<MachineCheck>(Json.Clean(t), Json.Options);
                if (m?.Verdict != null) return m;
            }
            catch (JsonException) { }
        }
        return null;
    }
}

/// One line of download progress (SEEDLING_PROGRESS=json in core/model/model.py).
public sealed record DownloadProgress(long Progress, long? Total, string? File = null, double? SecondsLeft = null)
{
    public double? Fraction => Total is long t && t > 0 ? Math.Min(1, (double)Progress / t) : null;

    public static DownloadProgress? Parse(string line)
    {
        var s = line.Trim(' ', '\t', '\r');
        if (!s.StartsWith("{\"progress\"", StringComparison.Ordinal)) return null;
        try
        {
            using var d = JsonDocument.Parse(s);
            var r = d.RootElement;
            if (!r.TryGetProperty("progress", out var p) || p.ValueKind != JsonValueKind.Number) return null;
            long? total = r.TryGetProperty("total", out var t) && t.ValueKind == JsonValueKind.Number ? t.GetInt64() : null;
            string? file = r.TryGetProperty("file", out var f) && f.ValueKind == JsonValueKind.String ? f.GetString() : null;
            return new DownloadProgress(p.GetInt64(), total, file);
        }
        catch (Exception e) when (e is JsonException or FormatException or InvalidOperationException) { return null; }
    }

    /// "1.2 of 5.3 GB · About 4 minutes left" (the time part only once it can be estimated).
    public string Text
    {
        get
        {
            static string Gb(long b) => Presenter.Printf(b / 1_073_741_824.0, 1);
            var s = Total is long t ? $"{Gb(Progress)} of {Gb(t)} GB" : $"{Gb(Progress)} GB";
            if (SecondsLeft is double left) s += " · " + Presenter.TimeLeft(left);
            return s;
        }
    }
}

/// Time left for a download from its speed since it started (or resumed): no guess in the first 3 seconds or before
/// any bytes arrive; a new file of a several-part download starts its own clock.
public sealed class DownloadClock
{
    DateTime? start;
    long startBytes;
    string? file;
    long? total;

    public double? SecondsLeft(DownloadProgress p, DateTime? now = null)
    {
        var at = now ?? DateTime.UtcNow;
        if (p.Total is not long t || t <= p.Progress) return null;
        if (start is not DateTime s || p.Progress < startBytes || p.File != file || p.Total != total)
        {
            file = p.File;
            total = p.Total;
            start = at;
            startBytes = p.Progress;
            return null;
        }
        double elapsed = (at - s).TotalSeconds;
        long got = p.Progress - startBytes;
        if (elapsed < 3 || got <= 0) return null;
        return (t - p.Progress) / (got / elapsed);
    }
}

/// Which toolkit verb each model control runs (one control, one verb).
public static class ModelCommands
{
    public static readonly string[] Finder = { "model", "finder", "--json" };
    public static readonly string[] Unload = { "model", "unload", "--json" };
    public static readonly string[] Recommend = { "model", "recommend", "--json" };
    public static readonly string[] HubRefresh = { "model", "hub", "--refresh", "--json" };
    public static readonly string[] MachineCheck = { "machine", "check", "--json" };
    public static string[] DeletePlan(string id) => new[] { "model", "delete", id, "--json" };
    public static string[] Delete(string id) => new[] { "model", "delete", id, "--yes", "--json" };
    /// Use (downloading first when needed). A context is passed only when the advisor or the fit rule named one.
    public static string[] Use(string id, int? context = null) =>
        context is int c ? new[] { "model", "use", id, "--context", c.ToString(System.Globalization.CultureInfo.InvariantCulture) }
                         : new[] { "model", "use", id };
}

/// The model choice: what Settings > Model and setup's model step read and do. No UI types; `Changed` says when to
/// draw again and is raised on the caller's thread (the context the action was started on: the UI thread in the app),
/// never from a pool thread (review W6b-1 M1).
public sealed class ModelChoice
{
    readonly Toolkit tk;
    public ModelChoice(Toolkit toolkit) { tk = toolkit; }

    public event Action? Changed;
    public ModelFinder? Finder { get; private set; }
    public string? FinderNote { get; private set; }
    public MachineCheck? Machine { get; private set; }
    public string? MachineNote { get; private set; }
    public Recommendation? Recommendation { get; private set; }
    /// The download running now (null when none), what it is for, and how far it is.
    public DownloadProgress? Download { get; private set; }
    public string? DownloadItem { get; private set; }
    public bool Downloading => cancel != null;
    /// a stopped download or an unload/delete result, shown under the models until the next action
    public string? Note { get; private set; }
    /// what went wrong (red)
    public string? Error { get; private set; }
    public bool HubLooking { get; private set; }
    public bool Reading { get; private set; }

    /// Runs a download command instead of the toolkit (null = the toolkit). Setup's sample mode sets one that records
    /// the command and then reports progress slowly, so the UI check can see the bar and press Cancel (a recorded
    /// sample command otherwise ends at once).
    public Func<string[], CancellationToken, Action<string>, Task<CommandResult>>? DownloadRunner { get; set; }

    CancellationTokenSource? cancel;
    int downloadGen;
    DateTime? hubLookedAt;
    DownloadClock clock = new();

    public const string StoppedWords = "Download stopped. What was downloaded is kept; it continues from there next time.";

    void Fire() => Changed?.Invoke();

    public void ClearMessages() { Note = null; Error = null; Fire(); }

    /// The list (badges, fit, the model in use, the advisor, a suggestion only when it helps).
    public async Task LoadFinder()
    {
        Reading = true;
        Fire();
        var r = await tk.Run(ModelCommands.Finder, TimeSpan.FromSeconds(120));
        Reading = false;
        var (f, err) = Parse(r, ModelFinder.Parse);
        if (f != null) { Finder = f; FinderNote = null; }
        else FinderNote = "Models couldn't be listed: " + (err ?? "Turtle's answer couldn't be read.");
        Fire();
    }

    /// What this PC is and the honest verdict (before any download).
    public async Task LoadMachine()
    {
        var r = await tk.Run(ModelCommands.MachineCheck, TimeSpan.FromSeconds(120));
        var (mc, err) = Parse(r, MachineCheck.Parse);
        if (mc != null) { Machine = mc; MachineNote = null; }
        else MachineNote = "This PC couldn't be checked: " + (err ?? "Turtle's answer couldn't be read.");
        Fire();
    }

    /// The one model setup offers first (`model recommend --json`).
    public async Task LoadRecommendation()
    {
        var r = await tk.Run(ModelCommands.Recommend, TimeSpan.FromSeconds(60));
        var (rec, _) = Parse(r, s =>
        {
            try { return JsonSerializer.Deserialize<Recommendation>(Json.Clean(s), Json.Options) is { Model.Id.Length: > 0 } x ? x : null; }
            catch (JsonException) { return null; }
        });
        if (rec != null) Recommendation = rec;
        Fire();
    }

    /// Ask Hugging Face again for the trusted accounts' models, then read the list. At most every 10 minutes; when it
    /// fails (offline) the kept list is shown as it is.
    public async Task RefreshHub(DateTime? now = null)
    {
        var at = now ?? DateTime.UtcNow;
        if (HubLooking) return;
        if (hubLookedAt is DateTime t && (at - t).TotalSeconds < 600) return;
        HubLooking = true;
        Fire();
        await tk.Run(ModelCommands.HubRefresh, TimeSpan.FromSeconds(60));
        hubLookedAt = at;
        HubLooking = false;
        await LoadFinder();
    }

    /// Download (when needed) and use a model: `organism model use <id>`, progress read from its JSON lines. True when
    /// the model is in use now.
    public async Task<bool> Use(string id, int? context = null)
    {
        Note = null;
        Error = null;
        var (r, cancelled) = await RunDownload(ModelCommands.Use(id, context), id);
        if (cancelled) Note = StoppedWords;
        else if (!r.Ok) Error = "The model could not be set up: " + (r.TimedOut ? "it took too long." : r.Message);
        Fire();
        await LoadFinder();
        return r.Ok && !cancelled;
    }

    /// A toolkit command that downloads, with progress, time left and Cancel (the partial file is kept and resumed).
    async Task<(CommandResult R, bool Cancelled)> RunDownload(string[] args, string item)
    {
        if (cancel != null)        // one download at a time, so Cancel always reaches it
            return (new CommandResult(1, "", "Another download is still running. Wait for it or cancel it first.", false), false);
        Download = null;
        int gen = ++downloadGen;
        var token = new CancellationTokenSource();
        cancel = token;
        DownloadItem = item;
        clock = new DownloadClock();
        Fire();
        var ctx = SynchronizationContext.Current;
        void OnLine(string line)
        {
            if (DownloadProgress.Parse(line) is not DownloadProgress p) return;
            void Apply()
            {
                if (gen != downloadGen) return;            // a late line from an ended download
                Download = p with { SecondsLeft = clock.SecondsLeft(p) };
                Fire();
            }
            if (ctx != null) ctx.Post(_ => Apply(), null); else lock (clock) Apply();
        }
        var r = DownloadRunner != null ? await DownloadRunner(args, token.Token, OnLine)
            : await tk.Run(args, TimeSpan.FromHours(6), cancel: token.Token, onLine: OnLine,
                           env: new Dictionary<string, string> { ["SEEDLING_PROGRESS"] = "json" }, killTree: true);
        downloadGen++;                                     // late progress lines from this download are dropped
        bool cancelled = token.IsCancellationRequested && !r.Ok;   // finished just as Cancel was pressed: it is done
        Download = null;
        cancel = null;
        DownloadItem = null;
        token.Dispose();
        Fire();
        return (r, cancelled);
    }

    public void CancelDownload()
    {
        try { cancel?.Cancel(); } catch (ObjectDisposedException) { }
    }

    /// Stop the model now; the next task loads it again.
    public async Task Unload()
    {
        var r = await tk.Run(ModelCommands.Unload, TimeSpan.FromSeconds(120));
        var u = First(r.Out, s => JsonSerializer.Deserialize<UnloadReply>(s, Json.Options));
        Note = u?.Sentence ?? (r.Ok ? "Unloaded." : "Not unloaded: " + r.Message);
        Fire();
        await LoadFinder();
    }

    /// What deleting would do (size freed, or why not), for the question. Nothing changes.
    public async Task<DeletePlan?> PlanDelete(string id)
    {
        var r = await tk.Run(ModelCommands.DeletePlan(id), TimeSpan.FromSeconds(60));
        if (First(r.Out, s => JsonSerializer.Deserialize<DeletePlan>(s, Json.Options)) is DeletePlan p) return p;
        Error = "Turtle couldn't check that model: " + r.Message;
        Fire();
        return null;
    }

    public async Task Delete(string id)
    {
        Error = null;
        var r = await tk.Run(ModelCommands.Delete(id), TimeSpan.FromSeconds(300));
        var p = First(r.Out, s => JsonSerializer.Deserialize<DeletePlan>(s, Json.Options));
        if (p is { Done: true })
            Note = p.Action == "forget" ? "Forgotten. Your file was not touched."
                : $"Deleted. {Presenter.Printf((p.FreedBytes ?? p.Bytes ?? 0) / 1_073_741_824.0, 1)} GB freed.";
        else Error = p?.Sentence ?? "That model was not deleted: " + r.Message;
        Fire();
        await LoadFinder();
    }

    static T? First<T>(string output, Func<string, T?> parse) where T : class
    {
        foreach (var t in Toolkit.JsonCandidates(output))
        {
            try { if (parse(Json.Clean(t)) is T v) return v; } catch (JsonException) { }
        }
        return null;
    }

    static (T? Value, string? Error) Parse<T>(CommandResult r, Func<string, T?> parse) where T : class
    {
        if (!r.Ok)
        {
            if (r.TimedOut) return (null, "Turtle took too long to answer. Try again in a moment.");
            var m = r.Message;
            return (null, m.Length == 0 ? "Turtle didn't respond. Try again in a moment." : m);
        }
        foreach (var t in Toolkit.JsonCandidates(r.Out)) if (parse(t) is T v) return (v, null);
        return (null, null);
    }
}
