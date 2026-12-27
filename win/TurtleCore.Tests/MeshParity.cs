using System.Text.Json.Nodes;
using TurtleCore;

/// Runs one shared mesh/share parity case (tests/parity/mesh.json) against the C# core. The Swift twin is
/// tests/parity/MeshParityTests.swift (run with mac/Tests/TurtleCoreTests); both must give the case's `expect`.
static class MeshParity
{
    static string? Str(JsonObject i, string k) => i[k] is JsonValue v && v.TryGetValue<string>(out var s) ? s : null;
    static bool Bool(JsonObject i, string k) => i[k] is JsonValue v && v.TryGetValue<bool>(out var b) && b;
    static JsonObject Obj(JsonObject i, string k) => i[k] as JsonObject ?? new JsonObject();
    static JsonNode? S(string? s) => s == null ? null : JsonValue.Create(s);
    static JsonNode L(IEnumerable<string> xs) => new JsonArray(xs.Select(x => (JsonNode?)JsonValue.Create(x)).ToArray());
    static SharePrepare Prep(JsonObject i) => SharePrepare.From(Obj(i, "prepare"));
    static ShareList List(JsonObject i) => ShareList.From(Obj(i, "list"));
    static ShareList.Out Out(JsonObject i) => ShareList.From(new JsonObject { ["out"] = new JsonArray(Obj(i, "out").DeepClone()) }).Outgoing[0];
    static ShareList.In In(JsonObject i) => ShareList.From(new JsonObject { ["in"] = new JsonArray(Obj(i, "in").DeepClone()) }).Incoming[0];
    static DateTimeOffset Now(JsonObject i) => Presenter.Date(Str(i, "now")) ?? throw new InvalidOperationException("bad now");

    public static string ActionWord(MeshContactAction a) => a switch
    {
        MeshContactAction.SendMessage => "sendMessage", MeshContactAction.InviteToProject => "inviteToProject",
        MeshContactAction.ShowShared => "showShared", MeshContactAction.Pause => "pause", MeshContactAction.Resume => "resume",
        _ => "remove",
    };

    static MeshContactAction Action(string w) =>
        Enum.GetValues<MeshContactAction>().First(a => ActionWord(a) == w);

    public static JsonNode? Run(string fn, JsonObject i)
    {
        switch (fn)
        {
            case "meshContactItems":
                return L(MeshContactMenu.Items(Str(i, "state")!, Bool(i, "reads_messages")).Select(MeshContactMenu.Title));
            case "meshContactArgs":
                return L(MeshContactMenu.Args(Action(Str(i, "action")!), Str(i, "link")!, Str(i, "text") ?? "", Str(i, "project") ?? "", Str(i, "part") ?? ""));
            case "meshBytesLeft": return JsonValue.Create(MeshContactMenu.BytesLeft(Str(i, "text")!));
            case "shareBytesLeft": return JsonValue.Create(Share.BytesLeft(Str(i, "note")!));
            case "sharePrepareArgs": return L(Share.PrepareArgs(Str(i, "artifact")!, Bool(i, "keep")));
            case "shareSendArgs":
                return L(Share.SendArgs(Str(i, "artifact")!, Str(i, "link")!, Str(i, "note")!, Bool(i, "keep"), Str(i, "seen") ?? ""));
            case "shareAnswerArgs": return L(Share.AnswerArgs(Str(i, "offer")!, Bool(i, "accept")));
            case "shareWithdrawArgs": return L(Share.WithdrawArgs(Str(i, "offer")!, Bool(i, "delete")));
            case "shareAskFirstArgs": return L(Share.AskFirstArgs(Str(i, "link")!, Bool(i, "on")));
            case "shareDefaultRecipient": return S(Share.DefaultRecipient(Prep(i), Str(i, "current")));
            case "shareSendProblem": return S(Share.SendProblem(Prep(i), Str(i, "recipient"), Str(i, "note") ?? ""));
            case "shareNoRecipientHint": return S(Share.NoRecipientHint(Prep(i)));
            case "shareRecipientLines": return L(Prep(i).Recipients.Select(Share.RecipientLine));
            case "shareFileLine": return S(Share.FileLine(Prep(i)));
            case "shareRemovedLine": return S(Share.RemovedLine(Prep(i)));
            case "shareKeptLine": return S(Share.KeptLine(Prep(i)));
            case "shareRealPathNote": return S(Share.RealPathNote(Prep(i), Str(i, "card_path")));
            case "shareSentLine":
                return S(Share.SentLine(ShareSendReply.From(Obj(i, "reply")), Str(i, "fallback")!));
            case "shareOutLine": return S(Share.OutLine(Out(i)));
            case "shareOutFlags":
            {
                var o = Out(i);
                return new JsonArray(Share.CanWithdraw(o), Share.CanAskDelete(o));
            }
            case "shareOutgoing": return L(Share.Outgoing(List(i), Str(i, "artifact")!).Select(o => o.Offer));
            case "shareIncomingCards": return L(Share.IncomingCards(List(i)).Select(r => r.Offer));
            case "shareIncomingEnded": return L(Share.IncomingEnded(List(i), Now(i)).Select(r => r.Offer));
            case "shareCardLine": return S(Share.CardLine(In(i)));
            case "shareEndedLine": return S(Share.EndedLine(In(i), Now(i)));
            case "shareProgress": return JsonValue.Create(Share.Progress(In(i)));
            case "sharePollSyncDue":
                return JsonValue.Create(SharePoll.SyncDue((int)i["tick"]!.GetValue<double>(), Bool(i, "active"), Bool(i, "syncing")));
            case "shareWaitsForAccept": return S(Share.WaitsForAccept);
            default: throw new InvalidOperationException("unknown mesh parity function " + fn);
        }
    }
}
