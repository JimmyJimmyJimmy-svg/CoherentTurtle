using System.Text.Json;
using System.Text.Json.Nodes;
using TurtleCore;

/// Runs one shared parity case (tests/parity/presenter.json) against the C# core. The Swift twin is
/// mac/Tests/PresenterParityTests.swift; both must give the case's `expect`.
static class Parity
{
    static T? Obj<T>(JsonObject i, string k) where T : class =>
        i[k] is JsonNode n ? JsonSerializer.Deserialize<T>(n.ToJsonString()) : null;
    static string? Str(JsonObject i, string k) => i[k]?.GetValue<string>();
    static double? Num(JsonObject i, string k) => i[k]?.GetValue<double>();
    static DateTimeOffset Now(JsonObject i) => Presenter.Date(Str(i, "now")) ?? throw new InvalidOperationException("bad now");
    static AppState? State(JsonObject i) => i["state"] is JsonNode n ? AppState.Decode(n.ToJsonString()) : null;
    static JsonNode? S(string? s) => s == null ? null : JsonValue.Create(s);
    static JsonNode L(IEnumerable<string> xs) => new JsonArray(xs.Select(x => (JsonNode?)JsonValue.Create(x)).ToArray());

    public static string MoodWord(Mood m) => m switch
    {
        Mood.Resting => "resting", Mood.Working => "working", Mood.Waiting => "waiting", Mood.NeedsYou => "needsYou",
        _ => "problem",
    };

    static Mood MoodFrom(string s) => s switch
    {
        "resting" => Mood.Resting, "working" => Mood.Working, "waiting" => Mood.Waiting, "needsYou" => Mood.NeedsYou,
        _ => Mood.Problem,
    };

    static TurtleLoop Loop(JsonObject i) => JsonSerializer.Deserialize<TurtleLoop>(i["loop"]!.ToJsonString())!;
    /// The case's clock: a fixed offset from UTC in minutes and whether times are 12-hour.
    static Clocks Cal(JsonObject i)
    {
        var mins = (int)(Num(i, "tz_minutes") ?? 0);
        var zone = mins == 0 ? TimeZoneInfo.Utc
            : TimeZoneInfo.CreateCustomTimeZone("parity", TimeSpan.FromMinutes(mins), "parity", "parity");
        return new Clocks(zone, i["twelve"]?.GetValue<bool>() ?? false);
    }
    static bool? Bool(JsonObject i, string k) => i[k]?.GetValue<bool>();
    static string ActWord(ArtifactAct x) => x switch
    {
        ArtifactAct.ShareStatus => "shareStatus",
        _ => x.ToString().ToLowerInvariant(),
    };

    public static JsonNode? Run(string fn, JsonObject i)
    {
        var name = Str(i, "name") ?? Presenter.DefaultName;
        switch (fn)
        {
            case "headline": return S(Presenter.Headline(State(i), Str(i, "error")));
            case "mood": return S(MoodWord(Presenter.MoodOf(State(i), Str(i, "error"))));
            case "pill": return S(Presenter.Pill(MoodFrom(Str(i, "mood")!), i["paused"]!.GetValue<bool>()));
            case "waitingText": return S(Presenter.WaitingText(Obj<AppState.WaitingOn>(i, "waiting_on")!, name));
            case "requestMeta":
                return S(Presenter.RequestMeta(Obj<AppState.Request>(i, "request")!, Obj<AppState.WaitingOn>(i, "waiting_on"), Now(i), name));
            case "activityItems": return L(Presenter.ActivityItems(State(i)));
            case "cleanName": return S(Presenter.CleanName(Str(i, "raw")));
            case "oneLine": return S(Presenter.OneLine(Str(i, "s")!, (int)Num(i, "max")!));
            case "duration": return S(Presenter.Duration(Num(i, "seconds")));
            case "outcomeText": return S(Presenter.OutcomeText(Str(i, "outcome")));
            case "friendlyName": return S(Presenter.FriendlyName(Str(i, "raw")!));
            case "ago": return S(Presenter.Ago(Str(i, "iso"), Now(i)));
            case "openLabel": return S(Presenter.OpenLabel(Obj<AppState.TurnResult>(i, "result")!));
            case "choices":
                return new JsonArray(Presenter.Choices(Obj<AppState.Decision>(i, "decision")!)
                    .Select(c => (JsonNode?)new JsonArray(JsonValue.Create(c.Id), JsonValue.Create(c.Label), JsonValue.Create(c.Suggested))).ToArray());
            case "mayBeStop": return JsonValue.Create(Presenter.MayBeStop(Str(i, "text")!));
            case "canAbandon": return JsonValue.Create(Presenter.CanAbandon(Obj<AppState.Request>(i, "request")!));
            case "sentence": return S(Presenter.Sentence(Str(i, "s")!));
            case "clock": return S(Presenter.Clock(i["seconds"] is JsonNode n ? n.GetValue<int>() : null));
            case "timeLeft": return S(Presenter.TimeLeft(Num(i, "seconds")!.Value));
            case "spendLine": return S(Presenter.SpendLine(State(i)!));
            case "shownFiles": return L(Presenter.ShownFiles(Obj<AppState.TurnResult>(i, "result")!));
            case "safetyBadge":
                var b = Presenter.SafetyBadge(State(i)!.SafetyInfo);
                return b == null ? null : new JsonArray(JsonValue.Create(b.Value.Count), JsonValue.Create(b.Value.Critical));
            case "loopEvery": return S(LoopWords.Every((int)Num(i, "minutes")!));
            case "loopWords": return S(LoopWords.Words((int)Num(i, "minutes")!));
            case "loopMade": return S(LoopWords.LoopMade(Str(i, "words")!, name));
            case "loopAddArguments":
                return L(Toolkit.LoopAddArguments(Str(i, "every")!, Str(i, "name"), Str(i, "task")!, i["notify"]?.GetValue<bool>() ?? true));
            case "decideArguments":
                var d = Toolkit.DecideArguments(Str(i, "path")!, Str(i, "input_type"), Str(i, "option")!);
                return d == null ? null : L(d);
            case "abandonArguments": return L(Toolkit.AbandonArguments(Str(i, "id")!, Str(i, "reason")));
            case "jsonCandidates": return L(Toolkit.JsonCandidates(Str(i, "out")!));
            case "loopNext": return S(LoopText.LoopNext(Loop(i), Now(i), Cal(i)));
            case "loopLast": return S(LoopText.LoopLast(Loop(i), Now(i), Cal(i)));
            case "loopTitle": return S(Loop(i).Title);
            case "loopScheduleWords": return S(Loop(i).ScheduleWords);
            case "loopScheduleEvery": return S(LoopSchedule.Of(Loop(i))?.EveryArg);
            case "shownSchedule": return S(LoopText.ShownSchedule(Str(i, "words")!, Cal(i)));
            case "parseClock":
                return LoopText.ParseClock(Str(i, "s")!) is (int h, int m) ? new JsonArray(h, m) : null;
            case "size": return S(LoopText.Size((long)Num(i, "bytes")!));
            case "runNowText":
                return S(LoopText.RunNowText(Obj<LoopReply>(i, "reply"), name));
            case "loopEditArguments":
                return L(Toolkit.LoopEditArguments(Str(i, "id")!, Str(i, "name"), Str(i, "every"), Bool(i, "on"),
                                                   Bool(i, "notify"), Str(i, "task")));
            case "liveTitle": return S(LiveText.Title(LiveState.Parse(i["live"]!.ToJsonString())!));
            case "liveMeta": return S(LiveText.Meta(LiveState.Parse(i["live"]!.ToJsonString())!));
            case "contextLine": return S(LiveText.ContextLine(LiveState.Parse(i["live"]!.ToJsonString())!));
            case "liveActivity":
            {
                var (t, st) = LiveText.Activity(LiveState.Parse(i["live"]!.ToJsonString())!, name);
                return new JsonArray(t, st);
            }
            case "modelLine":
            {
                var a = JsonSerializer.Deserialize<LiveState.ModelActivity>(i["model"]!.ToJsonString())!;
                return LiveText.ModelLine(a) is { } ml ? new JsonArray(ml.Text, ml.Progress) : null;
            }
            case "artifactTitle": return S(ArtifactText.Title(Artifact.From(i["artifact"])!));
            case "artifactMeta": return S(ArtifactText.Meta(Artifact.From(i["artifact"])!, Now(i)));
            case "artifactHeldLine": return S(ArtifactText.HeldLine(Artifact.From(i["artifact"])!));
            case "artifactWarning": return S(ArtifactText.Warning(Artifact.From(i["artifact"])!));
            case "shownText": return S(ArtifactText.ShownText(Str(i, "raw"), (int)(Num(i, "max") ?? 80)));
            case "sharedByLine": return S(ArtifactText.SharedByLine(Artifact.From(i["artifact"])!));
            case "artifactActs":
                return L(ArtifactText.Acts(Artifact.From(i["artifact"])!, Bool(i, "window") ?? false).Select(ActWord));
            case "artifactPrimary":
                return S(ArtifactText.Primary(Artifact.From(i["artifact"])!, Bool(i, "window") ?? false) is ArtifactAct pa ? ActWord(pa) : null);
            case "artifactThumbnail":
                return JsonValue.Create(ArtifactText.Thumbnail(Artifact.From(i["artifact"])!, Str(i, "own")));
            case "artifactsEmpty":
                return S(ArtifactText.Empty(Str(i, "filter") == "shared" ? ArtifactFilter.Shared : Str(i, "filter") == "mine" ? ArtifactFilter.Mine : ArtifactFilter.All, name));
            case "artifactsArguments":
                return L(ArtifactText.Arguments(Num(i, "limit") is double lim ? (int)lim : null,
                    Str(i, "which") == "shared" ? ArtifactFilter.Shared : Str(i, "which") == "mine" ? ArtifactFilter.Mine : ArtifactFilter.All));
            case "artifactsPage":
            {
                var (items, more) = ArtifactList.Page(ArtifactList.Parse(i["list"]!.ToJsonString())!, (int)Num(i, "n")!);
                return new JsonArray(new JsonArray(items.Select(x => (JsonNode?)JsonValue.Create(x.Id)).ToArray()), more);
            }
            case "cardShare": return S(ArtifactText.ShareOffWhy(Artifact.From(i["artifact"])!) ?? "on");
            case "message":
                return S(new CommandResult((int)Num(i, "code")!, Str(i, "out")!, Str(i, "err")!, false).Message);
            default: throw new InvalidOperationException("unknown parity function " + fn);
        }
    }
}
