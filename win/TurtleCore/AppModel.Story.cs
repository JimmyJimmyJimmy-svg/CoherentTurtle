namespace TurtleCore;

/// What happened in a task (the Mac's StoryViews.swift AppModel part, 0.2.4-test.6; owner bug 2026-12-29: "make it
/// possible for the user to see what went wrong instead of a silent fail with a 1 sentence notification"). A Results
/// row opens it; the window shows it as a dialog inside the Turtle window (never a second surface). Copy details puts
/// the toolkit's account on the clipboard (the window does that: no UI types here); Save logs for support runs
/// `turtle support-bundle`: a zip in Downloads, else in the Turtle folder's "Support logs", nothing sent anywhere.
public sealed partial class AppModel
{
    /// The task shown in What happened (null = none; StoryLoading while the toolkit answers).
    public TaskStory? Story { get; private set; }
    public string? StoryTurn { get; private set; }
    public bool StoryLoading { get; private set; }
    /// What Copy details / Save logs did (shown in the dialog), and whether Save logs is running.
    public string? StoryNote { get; private set; }
    public bool StoryBusy { get; private set; }
    int storyGen;
    string? sampleStory;

    /// Asks the window to show What happened (it reads Story / StoryLoading / StoryNote as they change).
    public event Action<string>? StoryRequested;

    /// Opens What happened for one task (a Results row). The same task again shows its newest account.
    public async Task ShowStory(string turnId)
    {
        if (string.IsNullOrEmpty(turnId)) return;
        int gen = ++storyGen;
        StoryTurn = turnId;
        Story = null;
        StoryNote = null;
        StoryLoading = true;
        Fire();
        StoryRequested?.Invoke(turnId);
        var r = await Toolkit.Run(StoryCommands.Story(turnId), TimeSpan.FromSeconds(60));
        if (gen != storyGen) return;                          // another task's story was asked for meanwhile
        Story = r.Out.Trim().Length == 0
            ? TaskStory.Failed(turnId, r.TimedOut ? "Turtle took too long to answer." : r.Err.Trim().Length > 0 ? r.Message : StoryWords.Unreadable)
            : TaskStory.Parse(r.Out, turnId);
        StoryLoading = false;
        Fire();
    }

    /// The dialog closed.
    public void CloseStory()
    {
        ++storyGen;
        Story = null;
        StoryTurn = null;
        StoryLoading = false;
        StoryNote = null;
        Fire();
    }

    /// Copy details went to the clipboard (or did not: the window says why).
    public void StoryCopied(bool ok, string? why = null)
    {
        StoryNote = ok ? StoryWords.Copied : "Windows did not take the text: " + (why ?? "the clipboard is busy") + ".";
        Fire();
    }

    /// Save logs for support. Returns the zip's path (the window shows it in File Explorer), or null.
    public async Task<string?> SaveSupportLogs()
    {
        if (StoryBusy) return null;
        StoryBusy = true;
        StoryNote = StoryWords.Saving;
        Fire();
        try
        {
            var r = await Toolkit.Run(StoryCommands.SupportBundle(AppVersion), TimeSpan.FromSeconds(300));
            var (path, err, elsewhere) = StoryCommands.BundleResult(r.Out);
            if (path != null) { StoryNote = StoryWords.Saved(path, elsewhere); return path; }
            bool noJson = !Toolkit.JsonCandidates(r.Out).Any(t => MJ.Parse(t) != null);
            StoryNote = StoryWords.NotSaved(r.TimedOut ? "Turtle took too long."
                : noJson && r.Err.Trim().Length > 0 ? r.Message : err ?? "no answer");
            return null;
        }
        finally { StoryBusy = false; Fire(); }
    }
}
