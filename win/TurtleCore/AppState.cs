using System.Text.Json;
using System.Text.Json.Serialization;

namespace TurtleCore;

/// What `organism turtle app-state` prints (core/turtle/turtle.py app_state). A port of mac/Sources/TurtleCore/
/// AppState.swift: every field is optional, so an older or newer toolkit still decodes and the app shows what it has.
public sealed class AppState
{
    [JsonPropertyName("v")] public int? V { get; set; }
    [JsonPropertyName("at")] public string? At { get; set; }
    [JsonPropertyName("organism")] public string? Organism { get; set; }
    [JsonPropertyName("name")] public string? Name { get; set; }
    /// What the person calls their turtle; show it with Presenter.TurtleName.
    [JsonPropertyName("turtle_name")] public string? TurtleName { get; set; }
    [JsonPropertyName("mode")] public string? Mode { get; set; }
    [JsonPropertyName("loop_running")] public bool? LoopRunning { get; set; }
    /// Why the loop is not running, in plain words; null while it runs.
    [JsonPropertyName("loop_why")] public string? LoopWhy { get; set; }
    [JsonPropertyName("paused")] public bool? Paused { get; set; }
    [JsonPropertyName("parked_reason")] public string? ParkedReason { get; set; }
    [JsonPropertyName("now")] public NowInfo? Now { get; set; }
    [JsonPropertyName("waiting")] public int? Waiting { get; set; }
    [JsonPropertyName("default_pipe")] public string? DefaultPipe { get; set; }
    [JsonPropertyName("spend")] public SpendInfo? Spend { get; set; }
    [JsonPropertyName("results")] public List<TurnResult>? Results { get; set; }
    [JsonPropertyName("decisions")] public List<Decision>? Decisions { get; set; }
    [JsonPropertyName("notices")] public List<Notice>? Notices { get; set; }
    [JsonPropertyName("model")] public ModelInfo? Model { get; set; }
    [JsonPropertyName("waiting_on")] public WaitingOn? WaitingOnInfo { get; set; }
    [JsonPropertyName("requests")] public List<Request>? Requests { get; set; }
    [JsonPropertyName("roster")] public List<RosterEntry>? Roster { get; set; }
    [JsonPropertyName("images_waiting")] public int? ImagesWaiting { get; set; }
    [JsonPropertyName("loops_on")] public int? LoopsOn { get; set; }
    /// How many artifacts were ever added (only goes up; the Artifacts tab's badge counts the new ones).
    [JsonPropertyName("artifacts_total")] public int? ArtifactsTotal { get; set; }
    [JsonPropertyName("engine_problem")] public EngineProblem? EngineProblemInfo { get; set; }
    /// 0.2 M4 safety checks (lossy, like Safety.swift: an alert without an id is left out).
    [JsonPropertyName("safety")] public Safety? SafetyInfo { get; set; }
    /// 0.2 M5 snapshots/password/moved (read by the Snapshots place; kept raw until that place is ported).
    [JsonPropertyName("dna")] public JsonElement? Dna { get; set; }

    public static AppState Decode(string json) =>
        JsonSerializer.Deserialize<AppState>(Json.Clean(json), Json.Options) ?? throw new JsonException("null app-state");

    public sealed class RosterEntry
    {
        [JsonPropertyName("id")] public string Id { get; set; } = "";
        [JsonPropertyName("role")] public string? Role { get; set; }
        [JsonPropertyName("loaded")] public bool? Loaded { get; set; }
    }

    /// Something you asked for (core/turtle/turtle.py feed).
    public sealed class Request
    {
        [JsonPropertyName("id")] public string Id { get; set; } = "";
        [JsonPropertyName("asked")] public string? Asked { get; set; }
        [JsonPropertyName("at")] public string? At { get; set; }
        /// waiting | working | done | failed | stopped | abandoned
        [JsonPropertyName("state")] public string? State { get; set; }
        [JsonPropertyName("reason_kind")] public string? ReasonKind { get; set; }
        [JsonPropertyName("reason")] public string? Reason { get; set; }
        [JsonPropertyName("outcome")] public string? Outcome { get; set; }
        [JsonPropertyName("turn_id")] public string? TurnId { get; set; }
        [JsonPropertyName("ended_at")] public string? EndedAt { get; set; }
        [JsonPropertyName("image")] public string? Image { get; set; }
        [JsonPropertyName("detail")] public string? Detail { get; set; }
        [JsonPropertyName("needs_folder")] public string? NeedsFolder { get; set; }
        [JsonPropertyName("loop_id")] public string? LoopId { get; set; }
        [JsonPropertyName("loop_name")] public string? LoopName { get; set; }
        [JsonPropertyName("waiting_on")] public string? WaitingOn { get; set; }
        [JsonPropertyName("continue_kind")] public string? ContinueKind { get; set; }
        [JsonPropertyName("fix")] public string? Fix { get; set; }
    }

    /// Why your requests are not running (core/turtle/turtle.py waiting_on).
    public sealed class WaitingOn
    {
        [JsonPropertyName("kind")] public string? Kind { get; set; }
        [JsonPropertyName("why")] public string? Why { get; set; }
        [JsonPropertyName("requests")] public int? Requests { get; set; }
        [JsonPropertyName("retry_in_sec")] public int? RetryInSec { get; set; }
        [JsonPropertyName("server")] public string? Server { get; set; }
        [JsonPropertyName("waiting_on")] public string? WaitingOnWhat { get; set; }
        [JsonPropertyName("line")] public string? Line { get; set; }
        [JsonPropertyName("reason")] public string? Reason { get; set; }
        [JsonPropertyName("fix")] public string? Fix { get; set; }
        [JsonPropertyName("engine_state")] public string? EngineState { get; set; }
        [JsonPropertyName("engine_text")] public string? EngineText { get; set; }
    }

    public sealed class NowInfo
    {
        [JsonPropertyName("member")] public string? Member { get; set; }
        [JsonPropertyName("asked")] public string? Asked { get; set; }
        [JsonPropertyName("started_at")] public string? StartedAt { get; set; }
        [JsonPropertyName("minutes")] public double? Minutes { get; set; }
        [JsonPropertyName("kind")] public string? Kind { get; set; }
        [JsonPropertyName("activity")] public TurnActivity? Activity { get; set; }
    }

    public sealed class SpendInfo
    {
        [JsonPropertyName("spent_usd")] public double? SpentUsd { get; set; }
        [JsonPropertyName("cap_usd")] public double? CapUsd { get; set; }
        [JsonPropertyName("period")] public string? Period { get; set; }
    }

    public sealed class TurnResult
    {
        [JsonPropertyName("turn_id")] public string TurnId { get; set; } = "";
        [JsonPropertyName("member")] public string? Member { get; set; }
        [JsonPropertyName("outcome")] public string? Outcome { get; set; }
        [JsonPropertyName("ended_at")] public string? EndedAt { get; set; }
        [JsonPropertyName("seconds")] public double? Seconds { get; set; }
        [JsonPropertyName("cost_usd")] public double? CostUsd { get; set; }
        [JsonPropertyName("asked")] public string? Asked { get; set; }
        [JsonPropertyName("summary")] public string? Summary { get; set; }
        [JsonPropertyName("title")] public string? Title { get; set; }
        [JsonPropertyName("changed")] public List<string>? Changed { get; set; }
        /// the main result: a file or folder path, or an app's address (http://127.0.0.1:<port>/)
        [JsonPropertyName("open")] public string? Open { get; set; }
        /// app | file | folder
        [JsonPropertyName("open_kind")] public string? OpenKind { get; set; }
        [JsonPropertyName("files")] public List<string>? Files { get; set; }
        [JsonPropertyName("kind")] public string? Kind { get; set; }
        [JsonPropertyName("image")] public string? Image { get; set; }
        [JsonPropertyName("prompt")] public string? Prompt { get; set; }
        [JsonPropertyName("reason")] public string? Reason { get; set; }
        [JsonPropertyName("stopped_by_you")] public bool? StoppedByYou { get; set; }
        [JsonPropertyName("details")] public List<string>? Details { get; set; }
        [JsonPropertyName("log")] public string? Log { get; set; }
        [JsonPropertyName("reason_kind")] public string? ReasonKind { get; set; }
        [JsonPropertyName("needs_folder")] public string? NeedsFolder { get; set; }
        [JsonPropertyName("loop_id")] public string? LoopId { get; set; }
        [JsonPropertyName("loop_name")] public string? LoopName { get; set; }
        [JsonPropertyName("engine_problem")] public bool? EngineProblem { get; set; }
        [JsonPropertyName("waiting_on")] public string? WaitingOn { get; set; }
        /// what Try Again sends: your own task's words; null for a step or a check
        [JsonPropertyName("again")] public string? Again { get; set; }
        /// Background work (One's Research all on the Mac): listed, never a notification each (ONE_JOBS v0.4 B5).
        [JsonPropertyName("quiet")] public bool? Quiet { get; set; }
        /// Did not finish (and the owner did not stop it): show why, the details and Try Again.
        [JsonIgnore] public bool Failed => Reason != null && StoppedByYou != true;
    }

    public sealed class Decision
    {
        [JsonPropertyName("path")] public string? Path { get; set; }
        [JsonPropertyName("urgency")] public string? Urgency { get; set; }
        [JsonPropertyName("input_type")] public string? InputType { get; set; }
        [JsonPropertyName("from")] public string? From { get; set; }
        [JsonPropertyName("created_at")] public string? CreatedAt { get; set; }
        [JsonPropertyName("question")] public string? Question { get; set; }
        [JsonPropertyName("options")] public List<Option>? Options { get; set; }
        [JsonPropertyName("error")] public string? Error { get; set; }
        [JsonIgnore] public string Id => Path ?? Error ?? "?";

        public sealed class Option
        {
            [JsonPropertyName("id")] public string Id { get; set; } = "";
            [JsonPropertyName("label")] public string? Label { get; set; }
            [JsonPropertyName("recommended")] public bool? Recommended { get; set; }
        }
    }

    public sealed class Notice
    {
        [JsonPropertyName("ts")] public string? Ts { get; set; }
        [JsonPropertyName("kind")] public string? Kind { get; set; }
        [JsonPropertyName("text")] public string? Text { get; set; }
        /// What the person reads (core/turtle/plain.py; null from a toolkit before 0.2.4-test.6): never a file or word
        /// they cannot open in the app (owner bug test.5: "look at its HANDOFF.md and walls").
        [JsonPropertyName("person")] public string? Person { get; set; }
        /// The task it is about (its What happened).
        [JsonPropertyName("turn")] public string? Turn { get; set; }
        /// The words shown: the person's, else the organism's line (an older toolkit).
        [JsonIgnore] public string? Shown => Person ?? Text;
    }

    public sealed class ModelInfo
    {
        [JsonPropertyName("model")] public string? Model { get; set; }
        [JsonPropertyName("engine")] public string? Engine { get; set; }
        [JsonPropertyName("port")] public int? Port { get; set; }
        [JsonPropertyName("context")] public int? Context { get; set; }
        [JsonPropertyName("path")] public string? Path { get; set; }
    }
}

/// The model engine could not run the chosen model (C1 engine_problem.json; null when the engine is fine).
public sealed class EngineProblem
{
    [JsonPropertyName("at")] public string? At { get; set; }
    [JsonPropertyName("model")] public string? Model { get; set; }
    [JsonPropertyName("engine")] public string? Engine { get; set; }
    [JsonPropertyName("line")] public string? Line { get; set; }
    [JsonPropertyName("kind")] public string? Kind { get; set; }
    [JsonPropertyName("fix")] public string? Fix { get; set; }
}

/// What the running step is, in the person's words (core/turtle/activity.py).
public sealed class TurnActivity
{
    [JsonPropertyName("kind")] public string? Kind { get; set; }
    [JsonPropertyName("line")] public string? Line { get; set; }
    [JsonPropertyName("what")] public string? What { get; set; }
    [JsonPropertyName("task")] public string? Task { get; set; }
    [JsonPropertyName("step")] public int? Step { get; set; }
    [JsonPropertyName("steps")] public int? Steps { get; set; }
    [JsonPropertyName("items")] public List<string>? Items { get; set; }
}

/// Turtle's safety checks (core/turtle/immune.py app_state), decoded lossily like Safety.swift: a field of the wrong
/// type is left out, an alert without an id is dropped, the rest is kept.
[JsonConverter(typeof(SafetyConverter))]
public sealed class Safety
{
    public bool? Late { get; set; }
    public string? LastAt { get; set; }
    public List<Alert> Alerts { get; set; } = new();
    public int? OpenTotal { get; set; }

    public sealed class Alert
    {
        public string Id { get; set; } = "";
        public string? At { get; set; }
        public string? Sensor { get; set; }
        public string? Severity { get; set; }
        public string? Text { get; set; }
    }

    public bool HasCritical => Alerts.Any(a => a.Severity == "critical");
    /// Open alerts in all (at least the ones sent).
    public int TotalOpen => Math.Max(OpenTotal ?? 0, Alerts.Count);
}

internal sealed class SafetyConverter : JsonConverter<Safety>
{
    static string? Str(JsonElement o, string k) =>
        o.ValueKind == JsonValueKind.Object && o.TryGetProperty(k, out var v) && v.ValueKind == JsonValueKind.String
            ? v.GetString() : null;

    public override Safety? Read(ref Utf8JsonReader reader, Type typeToConvert, JsonSerializerOptions options)
    {
        using var doc = JsonDocument.ParseValue(ref reader);
        var o = doc.RootElement;
        if (o.ValueKind != JsonValueKind.Object) return null;
        var s = new Safety();
        if (o.TryGetProperty("checks", out var c) && c.ValueKind == JsonValueKind.Object)
        {
            if (c.TryGetProperty("late", out var l) && (l.ValueKind == JsonValueKind.True || l.ValueKind == JsonValueKind.False))
                s.Late = l.GetBoolean();
            s.LastAt = Str(c, "last_at");
        }
        if (o.TryGetProperty("open_total", out var t) && t.ValueKind == JsonValueKind.Number && t.TryGetInt32(out var n))
            s.OpenTotal = n;
        if (o.TryGetProperty("alerts", out var a) && a.ValueKind == JsonValueKind.Array)
        {
            foreach (var e in a.EnumerateArray())
            {
                var id = Str(e, "id");
                if (id == null) continue;
                s.Alerts.Add(new Safety.Alert
                {
                    Id = id, At = Str(e, "at"), Sensor = Str(e, "sensor"), Severity = Str(e, "severity"),
                    Text = Str(e, "text"),
                });
            }
        }
        return s;
    }

    /// Written in the toolkit's own shape (the window compares states as text to know when to redraw).
    public override void Write(Utf8JsonWriter writer, Safety value, JsonSerializerOptions options)
    {
        writer.WriteStartObject();
        writer.WriteStartObject("checks");
        if (value.Late is bool l) writer.WriteBoolean("late", l);
        if (value.LastAt != null) writer.WriteString("last_at", value.LastAt);
        writer.WriteEndObject();
        if (value.OpenTotal is int n) writer.WriteNumber("open_total", n);
        writer.WriteStartArray("alerts");
        foreach (var a in value.Alerts)
        {
            writer.WriteStartObject();
            writer.WriteString("id", a.Id);
            if (a.At != null) writer.WriteString("at", a.At);
            if (a.Sensor != null) writer.WriteString("sensor", a.Sensor);
            if (a.Severity != null) writer.WriteString("severity", a.Severity);
            if (a.Text != null) writer.WriteString("text", a.Text);
            writer.WriteEndObject();
        }
        writer.WriteEndArray();
        writer.WriteEndObject();
    }
}

public static class Json
{
    /// The toolkit's JSON with every unpaired UTF-16 half (`\ud800`, which Python's json writes for a file name
    /// Windows allows) replaced by U+FFFD before parsing: System.Text.Json would otherwise throw for the whole answer
    /// (review W6b-2a B1, r2 N2). Paired halves and escaped backslashes are left as they are.
    public static string Clean(string s)
    {
        if (s.IndexOf("\\u", StringComparison.OrdinalIgnoreCase) < 0) return s;
        var b = new System.Text.StringBuilder(s.Length);
        static int Hex(string t, int at) =>
            at + 4 <= t.Length && int.TryParse(t.AsSpan(at, 4), System.Globalization.NumberStyles.AllowHexSpecifier, null, out var v) ? v : -1;
        for (int i = 0; i < s.Length;)
        {
            if (s[i] != '\\' || i + 1 >= s.Length) { b.Append(s[i]); i++; continue; }
            if (s[i + 1] != 'u') { b.Append(s, i, 2); i += 2; continue; }      // \\, \", \n ...: kept whole
            int c = Hex(s, i + 2);
            if (c >= 0xD800 && c <= 0xDBFF && i + 12 <= s.Length && s[i + 6] == '\\' && s[i + 7] == 'u'
                && Hex(s, i + 8) is int lo && lo >= 0xDC00 && lo <= 0xDFFF)
            {
                b.Append(s, i, 12); i += 12; continue;
            }
            if (c >= 0xD800 && c <= 0xDFFF) { b.Append("\\ufffd"); i += 6; continue; }
            int n = Math.Min(6, s.Length - i);
            b.Append(s, i, n); i += n;
        }
        return b.ToString();
    }

    public static readonly JsonSerializerOptions Options = new()
    {
        // like Swift's JSONDecoder: names exactly as the toolkit prints them, unknown fields ignored
        PropertyNameCaseInsensitive = false,
    };
}
