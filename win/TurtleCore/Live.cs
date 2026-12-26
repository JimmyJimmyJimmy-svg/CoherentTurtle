using System.Globalization;
using System.Text.Json;
using System.Text.Json.Serialization;

namespace TurtleCore;

/// The running task as it happens (`organism turtle live`, core/turtle/turtle.py live): what Watch shows. A port of
/// AppState.swift LiveState.
public sealed class LiveState
{
    [JsonPropertyName("activity")] public TurnActivity? Activity { get; set; }
    [JsonPropertyName("running")] public bool? Running { get; set; }
    [JsonPropertyName("asked")] public string? Asked { get; set; }
    [JsonPropertyName("started_at")] public string? StartedAt { get; set; }
    [JsonPropertyName("minutes")] public double? Minutes { get; set; }
    [JsonPropertyName("steps")] public int? Steps { get; set; }
    [JsonPropertyName("last_activity_sec")] public int? LastActivitySec { get; set; }
    [JsonPropertyName("stall_after_sec")] public int? StallAfterSec { get; set; }
    /// null (a turn) | image
    [JsonPropertyName("kind")] public string? Kind { get; set; }
    /// Your words, when the step is for something you asked.
    [JsonPropertyName("request")] public string? Request { get; set; }
    [JsonPropertyName("progress")] public ProgressInfo? Progress { get; set; }
    /// The model is being made ready before the task (no session yet).
    [JsonPropertyName("preparing")] public bool? Preparing { get; set; }
    /// What the local model is doing (model_live.py); null on a cloud model.
    [JsonPropertyName("model")] public ModelActivity? Model { get; set; }
    [JsonPropertyName("context")] public ContextUse? Context { get; set; }
    [JsonPropertyName("events")] public List<Event>? Events { get; set; }

    public sealed class ContextUse
    {
        [JsonPropertyName("used")] public int? Used { get; set; }
        [JsonPropertyName("budget")] public int? Budget { get; set; }
        [JsonPropertyName("window")] public int? Window { get; set; }
        [JsonPropertyName("source")] public string? Source { get; set; }
    }

    public sealed class ModelActivity
    {
        /// checking | loading | testing | reading | thinking | writing | idle
        [JsonPropertyName("phase")] public string? Phase { get; set; }
        [JsonPropertyName("name")] public string? Name { get; set; }
        [JsonPropertyName("pct")] public int? Pct { get; set; }
        [JsonPropertyName("detail")] public string? Detail { get; set; }
        [JsonPropertyName("since_sec")] public int? SinceSec { get; set; }
        [JsonPropertyName("prompt_pct")] public int? PromptPct { get; set; }
        [JsonPropertyName("tokens")] public int? Tokens { get; set; }
        [JsonPropertyName("tokens_per_sec")] public double? TokensPerSec { get; set; }
        [JsonPropertyName("text")] public string? Text { get; set; }
        [JsonPropertyName("thinking")] public bool? Thinking { get; set; }
        [JsonPropertyName("slow_why")] public string? SlowWhy { get; set; }
        [JsonPropertyName("last_token_sec")] public int? LastTokenSec { get; set; }
    }

    public sealed class Event
    {
        /// action | said | command (a shell run: behind "Show Technical Steps")
        [JsonPropertyName("kind")] public string? Kind { get; set; }
        [JsonPropertyName("text")] public string? Text { get; set; }
        [JsonPropertyName("at")] public double? At { get; set; }
    }

    public sealed class ProgressInfo
    {
        [JsonPropertyName("step")] public int Step { get; set; }
        [JsonPropertyName("steps")] public int Steps { get; set; }
    }

    /// Swift's JSONDecoder on the whole of stdout (Toolkit.swift live()): null when it is not one JSON object.
    public static LiveState? Parse(string json)
    {
        try { return JsonSerializer.Deserialize<LiveState>(json, Json.Options); }
        catch (Exception e) when (e is JsonException or InvalidOperationException) { return null; }
    }
}

/// Watch's words (Presenter.swift liveTitle, liveMeta, contextLine, modelLine, activity); same as the Mac app.
public static class LiveText
{
    /// The live window's title: your words when the step is for something you asked, else what the step is.
    public static string Title(LiveState l)
    {
        if (l.Activity is TurnActivity a && Presenter.NonEmpty(a.Line) is string line && a.Kind is not ("task" or "continue" or "scheduled"))
            return line;
        var t = (l.Request ?? Presenter.NonEmpty(l.Activity?.What) ?? l.Asked ?? "").Trim();
        if (t.Length == 0) return "Working";
        var first = StringInfo.GetNextTextElement(t);
        return first.ToUpperInvariant() + t[first.Length..];
    }

    /// "Working for 12 min · 9 steps so far · active 3 s ago".
    public static string Meta(LiveState l)
    {
        var parts = new List<string>();
        if (Presenter.Since(l.Minutes) is string s) parts.Add("Working " + s);
        if (l.Steps is int n && n > 0) parts.Add(n == 1 ? "1 step so far" : $"{n} steps so far");
        if (l.LastActivitySec is int a && a < Math.Max(120, (l.StallAfterSec ?? 300) / 2))
            parts.Add("active " + (a < 60 ? $"{a} s ago" : Presenter.Duration(a) + " ago"));
        return string.Join(" · ", parts);
    }

    /// "Context: 12,300 of 54,000 tokens (23%)"; null before the session's first step or with no budget.
    public static string? ContextLine(LiveState l)
    {
        if (l.Context is not { Budget: int b, Used: int u } || b <= 0 || u <= 0) return null;
        var f = CultureInfo.InvariantCulture;               // "12,300" as en_US says it
        return $"Context: {u.ToString("N0", f)} of {b.ToString("N0", f)} tokens ({Math.Min(100, (long)u * 100 / b)}%)";
    }

    /// What the local model is doing, in one line, and a 0...1 progress when there is a real one; null when there is
    /// nothing to say (the agent is using a tool).
    public static (string Text, double? Progress)? ModelLine(LiveState.ModelActivity a, string fallback = "the model")
    {
        var model = Presenter.FriendlyName(string.IsNullOrEmpty(a.Name) ? fallback : a.Name);
        var t = Presenter.Clock(a.SinceSec);
        string? rate = a.TokensPerSec is double r
            ? Presenter.Printf(r, r < 10 ? 1 : 0) + " tokens a second" : null;
        switch (a.Phase ?? "")
        {
            case "checking": return ("Checking the model is ready...", null);
            case "loading":
                return a.Pct is int p ? ($"Loading {model} into memory · {p}% · {t}", p / 100.0) : ($"Loading {model} into memory · {t}", null);
            case "testing": return ($"{model} is loaded; checking it answers...", null);
            case "reading":
                return a.PromptPct is int q ? ($"Reading your request and its files · {q}% · {t}", q / 100.0)
                    : ($"Waiting for the model to read your request · {t}", null);
            case "thinking": return ("Thinking" + (rate != null ? " · " + rate : "") + $" · {t}", null);
            case "writing": return ("Writing" + (rate != null ? " · " + rate : "") + $" · {t}", null);
            default: return null;
        }
    }

    /// "Last activity 4 s ago", and whether that is long enough to look stuck (the loop's own stall limit, or 5 min).
    public static (string Text, bool Stalled) Activity(LiveState l, string name = Presenter.DefaultName)
    {
        if (l.Preparing == true) return ("Getting the model ready before the task starts", false);
        if (l.LastActivitySec is not int s) return ("Starting up...", false);
        var limit = l.StallAfterSec ?? 300;
        var ago = s < 60 ? $"{s} s ago" : Presenter.Duration(s) + " ago";
        if (s >= Math.Max(120, limit / 2))
            return ($"No activity for {Presenter.Duration(s)}. {name} may be stuck; it stops a stuck task by itself "
                    + $"after {Presenter.Duration(limit)}, or you can stop it now.", true);
        return ("Last activity " + ago, false);
    }

    /// The text the model writes, as Watch shows it: the last 320 characters, trimmed.
    public static string Tail(string text)
    {
        var e = StringInfo.ParseCombiningCharacters(text);
        var start = e.Length > 320 ? e[e.Length - 320] : 0;
        return text[start..].Trim();
    }

    /// The step list: technical steps (commands) only when asked for; how many are hidden.
    public static (List<LiveState.Event> Shown, int Hidden) Steps(List<LiveState.Event>? events, bool technical)
    {
        var all = events ?? new();
        var plain = all.Where(e => e.Kind != "command").ToList();
        return (technical ? all : plain, all.Count - plain.Count);
    }
}
