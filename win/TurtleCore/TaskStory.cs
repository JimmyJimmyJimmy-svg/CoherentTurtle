using System.Text.Json.Nodes;

namespace TurtleCore;

/// What happened in one task (`organism turtle story <id> --json`; the Mac's TaskStory.swift, owner bug 2026-12-29 on
/// 0.2.4-test.5: a notice pointed at a "wall handoff" the person could not see anywhere). Everything here is plain
/// words the toolkit already cleaned (core/turtle/plain.py): what it was asked, its steps, how and where it ended, why,
/// the result, what to do next, and a text for Copy details. Read field by field (MJ): a wrong-typed field is null, so a
/// damaged answer still shows the rest.
public sealed class TaskStory
{
    public bool? Ok { get; set; }
    public string? Error { get; set; }
    public string? TurnId { get; set; }
    public string? Asked { get; set; }
    public string? Detail { get; set; }
    public string? StartedAt { get; set; }
    public string? EndedAt { get; set; }
    public double? Minutes { get; set; }
    public string? Ended { get; set; }
    public bool? Good { get; set; }
    public string? Why { get; set; }
    public string? Where { get; set; }
    public List<string>? Steps { get; set; }
    public int? MoreSteps { get; set; }
    public string? Result { get; set; }
    public string? Said { get; set; }
    public string? Notes { get; set; }
    public List<Action>? Next { get; set; }
    public string? Text { get; set; }

    public string Id => TurnId ?? Error ?? "?";

    public sealed record Action(string Id, string? Label, string? Again = null, string? Folder = null);

    /// A story the toolkit could not make (an old record, a toolkit error): shown as such, never an empty view.
    public static TaskStory Failed(string turnId, string why) => new()
    {
        Ok = false, Error = why, TurnId = turnId, Why = why,
        Next = new() { new Action("copy", StoryWords.Copy), new Action("save_logs", StoryWords.SaveLogs) },
    };

    public static TaskStory Parse(string? output, string turnId)
    {
        JsonObject? o = null;
        foreach (var t in Toolkit.JsonCandidates(output ?? ""))
            if ((o = MJ.Parse(t)) != null) break;
        if (o == null) return Failed(turnId, StoryWords.Unreadable);
        if (MJ.B(o, "ok") == false) return Failed(turnId, MJ.S(o, "error") ?? StoryWords.Unreadable);
        return new TaskStory
        {
            Ok = MJ.B(o, "ok"), Error = MJ.S(o, "error"), TurnId = MJ.S(o, "turn_id"), Asked = MJ.S(o, "asked"),
            Detail = MJ.S(o, "detail"), StartedAt = MJ.S(o, "started_at"), EndedAt = MJ.S(o, "ended_at"),
            Minutes = MJ.D(o, "minutes"), Ended = MJ.S(o, "ended"), Good = MJ.B(o, "good"), Why = MJ.S(o, "why"),
            Where = MJ.S(o, "where"), Steps = o["steps"] is JsonArray ? MJ.Strings(o, "steps") : null,
            MoreSteps = MJ.I(o, "more_steps"), Result = MJ.S(o, "result"), Said = MJ.S(o, "said"), Notes = MJ.S(o, "notes"),
            Next = o["next"] is JsonArray
                ? MJ.Rows(o, "next").Where(a => !string.IsNullOrEmpty(MJ.S(a, "id")))
                    .Select(a => new Action(MJ.S(a, "id")!, MJ.S(a, "label"), MJ.S(a, "again"), MJ.S(a, "folder"))).ToList()
                : null,
            Text = MJ.S(o, "text"),
        };
    }

    /// The text Copy details puts on the clipboard (the toolkit's, else one made here).
    public string CopyText
    {
        get
        {
            if (!string.IsNullOrEmpty(Text)) return Text;
            var l = new List<string>();
            if (Asked != null) l.Add("Task: " + Asked);
            if (Ended != null) l.Add("How it ended: " + Ended);
            if (Why != null) l.Add("Why: " + Why);
            var steps = Steps ?? new();
            for (int i = 0; i < steps.Count; i++) l.Add($"  {i + 1}. " + steps[i]);
            if (TurnId != null) l.Add("Task id: " + TurnId);
            return string.Join("\n", l);
        }
    }

    /// The actions shown as buttons, in order (Copy details and Save logs always there).
    public List<Action> Actions
    {
        get
        {
            var a = (Next ?? new()).ToList();
            if (!a.Any(x => x.Id == "copy")) a.Add(new Action("copy", StoryWords.Copy));
            if (!a.Any(x => x.Id == "save_logs")) a.Add(new Action("save_logs", StoryWords.SaveLogs));
            return a;
        }
    }

    /// "How it ended" with its length ("Finished · 10 min").
    public string? EndedLine => Ended == null ? null
        : Ended + ((Minutes ?? 0) > 0 ? " · " + (Minutes < 1 ? "under a minute" : $"{(int)Math.Round(Minutes!.Value, MidpointRounding.AwayFromZero)} min") : "");

    /// The heading of the why line: what it did when it finished, else why.
    public string WhyHead => Good == true ? "What it did" : "Why";

    /// The step lines, numbered after the steps that were left out (the toolkit sends the last ones).
    public List<string> StepLines => (Steps ?? new()).Select((x, i) => $"{i + 1 + (MoreSteps ?? 0)}. {x}").ToList();

    public int StepCount => (Steps?.Count ?? 0) + (MoreSteps ?? 0);
}

public static class StoryWords
{
    public const string Title = "What happened";
    public const string Copy = "Copy details";
    public const string Copied = "Copied. Paste it into a message to whoever helps you.";
    public const string SaveLogs = "Save logs for support";
    public const string Saving = "Saving the logs...";
    public const string Reading = "Reading what happened...";
    public const string Unreadable = "Turtle could not read what happened in this task.";
    /// Windows: shown in File Explorer (the Mac says Finder).
    public const string LogsHelp = "Saves a zip in your Downloads folder and shows it in File Explorer. Nothing is sent: "
        + "you choose whether to send it. It holds your recent tasks and the pages they read, never your keys.";

    /// Where the zip went: Downloads, or (0.2.5: Downloads could not be written) the folder the toolkit used instead,
    /// named in full so the person can find it.
    public static string Saved(string path, bool elsewhere = false)
    {
        var name = Presenter.LastPathComponent(path);
        if (!elsewhere) return "Saved " + name + " in Downloads. Send it to whoever helps you.";
        var t = path.TrimEnd('/', '\\');
        var i = t.LastIndexOfAny(new[] { '/', '\\' });
        var dir = i > 0 ? t[..i] : path;
        return "Downloads could not be written, so " + name + " is saved in " + dir + ". Send it to whoever helps you.";
    }

    public static string NotSaved(string why) => "The logs could not be saved: " + why;
}

/// The command lines the app runs for the story and the support bundle.
public static class StoryCommands
{
    public static List<string> Story(string turnId) => new() { "turtle", "story", turnId, "--json" };

    /// The Mac adds --keys-stdin with its Keychain's frontier keys (redacted in the zip too). The Windows app keeps no
    /// frontier keys yet (Settings: "later"), so it has none to hand over: the toolkit redacts its own .env and state.
    public static List<string> SupportBundle(string appVersion) =>
        new() { "turtle", "support-bundle", "--json", "--app-version", appVersion };

    /// {ok, path[, note]} or {ok: false, error} from support-bundle. Elsewhere: the toolkit saved it in the Turtle
    /// folder's "Support logs" because Downloads could not be written (its note says so).
    public static (string? Path, string? Error, bool Elsewhere) BundleResult(string? output)
    {
        JsonObject? o = null;
        foreach (var t in Toolkit.JsonCandidates(output ?? ""))
            if ((o = MJ.Parse(t)) != null) break;
        if (o == null) return (null, "Turtle did not answer", false);
        if (MJ.B(o, "ok") == true && MJ.S(o, "path") is string p && p.Length > 0)
            return (p, null, !string.IsNullOrEmpty(MJ.S(o, "note")));
        return (null, MJ.S(o, "error") ?? "Turtle did not answer", false);
    }
}
