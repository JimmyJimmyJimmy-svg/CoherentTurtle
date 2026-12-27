using System.Text.Json.Nodes;
using TurtleCore;

/// Runs one shared "Use your own browser" parity case (tests/parity/own_browser.json) against the C# core. The Swift twin
/// is mac/Tests/TurtleCoreTests/OwnBrowserParityTests.swift; both must give the case's `expect` (browser_word cases
/// with "your browser" for "your Chrome" here, see Expect).
static class OwnBrowserParity
{
    static string? Str(JsonObject i, string k) => i[k] is JsonValue v && v.TryGetValue<string>(out var s) ? s : null;
    static JsonNode? S(string? s) => s == null ? null : JsonValue.Create(s);
    static JsonNode L(IEnumerable<string> xs) => new JsonArray(xs.Select(x => (JsonNode?)JsonValue.Create(x)).ToArray());
    static OwnBrowserState? State(JsonObject i) => i["state"] is JsonObject o ? OwnBrowserState.From(o) : null;
    static OwnBrowserState.Ask Ask(JsonObject i) => OwnBrowserState.From(new JsonObject { ["asks"] = new JsonArray(i["ask"]!.DeepClone()) }).Asks[0];

    /// The Mac's words with Windows' browser word (a case marked browser_word).
    public static JsonNode? Expect(JsonNode? e) => e is JsonValue v && v.TryGetValue<string>(out var s)
        ? JsonValue.Create(s.Replace("your Chrome now (Chrome shows a bar", "your browser now (it shows a bar").Replace("your Chrome", "your browser"))
        : e;

    public static JsonNode? Run(string fn, JsonObject i)
    {
        switch (fn)
        {
            case "ownBrowserArgs":
                return L(Str(i, "verb") switch
                {
                    "state" => OwnBrowser.StateArgs, "stop" => OwnBrowser.StopArgs, "resume" => OwnBrowser.ResumeArgs,
                    "install" => OwnBrowser.InstallArgs, "answer" => OwnBrowser.AnswerArgs(Str(i, "id")!, Str(i, "choice")!),
                    "forget" => OwnBrowser.ForgetArgs(Str(i, "site")!), _ => throw new InvalidOperationException("verb"),
                });
            case "capabilityArgs":
                return L(CapabilityRow.Args(Str(i, "id"), i["on"]?.GetValue<bool>() ?? true));
            case "ownBrowserQuestion": return S(OwnBrowser.Question(Ask(i), Str(i, "turtle")!));
            case "ownBrowserTypedLine": return S(OwnBrowser.TypedLine(Ask(i)));
            case "ownBrowserBatchLines": return L(OwnBrowser.BatchLines(State(i)));
            case "ownBrowserDrivingLine": return S(OwnBrowser.DrivingLine(State(i), Str(i, "turtle")!));
            case "ownBrowserDecode":
            {
                var s = State(i)!;
                return new JsonArray(s.Enabled == true, s.Stopped == true, s.Connected == true, s.Driving ?? 0,
                    L(s.Asks.Select(a => a.Id)), L(s.Sites.Keys), s.Activity.Count, s.Batches.Count, s.ExtensionFolder ?? "");
            }
            default: throw new InvalidOperationException("unknown own-browser parity function " + fn);
        }
    }
}
