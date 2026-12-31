using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Automation;
using Microsoft.UI.Xaml.Automation.Peers;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Input;
using Microsoft.UI.Xaml.Media;
using TurtleCore;

namespace CoherentTurtle;

/// What happened in a task (W025; the Mac's StoryViews.swift, 0.2.4-test.6, owner bug 2026-12-29: "make it possible
/// for the user to see what went wrong instead of a silent fail"). A dialog inside the Turtle window (never a second
/// surface), opened from a Results row: what the task was asked, how it ended and why, where it stopped, its result,
/// its steps, its last words and notes, then Try Again (when it did not finish), Copy details and Save logs for
/// support. The words come cleaned from the toolkit (core/turtle/plain.py) and are shown as plain text.
internal sealed partial class TurtleWindow
{
    ContentDialog? storyDialog;
    readonly GroupStack storyBody = new() { Spacing = 10, Width = 340 };
    string storyKey = "";
    bool storySteps = true, storySaid, storyNotes;

    /// The model asked for What happened (a Results row): show the dialog; its content follows the model.
    async void OnStoryRequested(string turnId)
    {
        storyKey = "";
        storySteps = true; storySaid = false; storyNotes = false;
        RenderStory();
        if (storyDialog != null || Content?.XamlRoot is not XamlRoot xr) return;     // already open: it shows the new task
        if (artifactDialog != null || VisualTreeHelper.GetOpenPopupsForXamlRoot(xr).Any(p => p.Child is ContentDialog))
        {
            m.Say("Close the open window first, then choose What happened again.");
            m.CloseStory();
            return;
        }
        EnsureRoom(620);
        var d = new ContentDialog
        {
            XamlRoot = xr, Title = StoryWords.Title, CloseButtonText = "Close", DefaultButton = ContentDialogButton.Close,
            Content = new ScrollViewer { Content = storyBody, MaxHeight = 480, Padding = new Thickness(0, 0, 6, 0) },
        };
        AutomationProperties.SetAutomationId(d, "story-dialog");
        AutomationProperties.SetName(d, StoryWords.Title);
        storyDialog = d;
        try { await d.ShowAsync(); }
        catch (Exception e) when (e is System.Runtime.InteropServices.COMException or InvalidOperationException) { }
        finally
        {
            storyDialog = null;
            m.CloseStory();
            DispatcherQueue.TryEnqueue(FitSize);
        }
    }

    /// The dialog's content, rebuilt only when what it shows changed (a poll must not reset an open part or focus).
    /// Redraws the dialog's body; the control that had the keyboard focus gets it back by its AutomationId (check
    /// W025 m6: pressing Save logs rebuilt the body and the focus jumped away).
    void RenderStory()
    {
        var fe = Content?.XamlRoot is XamlRoot xr0 ? FocusManager.GetFocusedElement(xr0) as FrameworkElement : null;
        string? fid = null;
        for (DependencyObject? q = fe; q != null; q = VisualTreeHelper.GetParent(q))
            if (ReferenceEquals(q, storyBody)) { fid = AutomationProperties.GetAutomationId(fe); break; }
        if (!RenderStoryBody() || string.IsNullOrEmpty(fid)) return;
        var state = fe is Control fc && fc.FocusState != FocusState.Unfocused ? fc.FocusState : FocusState.Programmatic;
        DispatcherQueue.TryEnqueue(Microsoft.UI.Dispatching.DispatcherQueuePriority.Low, () =>
        {
            if (FindId(storyBody, fid!) is Control c && c.IsEnabled) c.Focus(state);
        });
    }

    bool RenderStoryBody()
    {
        var s = m.Story;
        var key = System.Text.Json.JsonSerializer.Serialize(new
        {
            t = m.StoryTurn, m.StoryLoading, m.StoryNote, m.StoryBusy, storySteps, storySaid, storyNotes,
            s = s == null ? null : System.Text.Json.JsonSerializer.Serialize(s),
        });
        if (key == storyKey) return false;
        storyKey = key;
        storyBody.Children.Clear();
        if (s == null)
        {
            if (m.StoryLoading)
                storyBody.Children.Add(Row(6, new ProgressRing { IsActive = true, Width = 14, Height = 14 }, Text(StoryWords.Reading, 12, secondary: true)));
            return true;
        }
        string Shown(string? x, int max = 2000) => ArtifactText.ShownText(x, max) ?? "";
        UIElement Part(string head, string text, string id, string? detail = null)
        {
            var p = Stack(2, Text(head, 12, secondary: true));
            var t = Text(text, 13, id: id);
            t.IsTextSelectionEnabled = true;
            p.Children.Add(t);
            if (ArtifactText.ShownText(detail, 400) is string dt) p.Children.Add(Text(dt, 12, secondary: true, maxLines: 3));
            AutomationProperties.SetName(p, head + ": " + text);
            return p;
        }
        if (s.Asked != null) storyBody.Children.Add(Part("Task", Shown(s.Asked), "story-asked", s.Detail));
        if (s.EndedLine is string ended)
        {
            var icon = new FontIcon
            {
                Glyph = s.Good == true ? "" : "", FontSize = 14,
                Foreground = Res(s.Good == true ? "SystemFillColorSuccessBrush" : "SystemFillColorCautionBrush"),
            };
            AutomationProperties.SetAccessibilityView(icon, Microsoft.UI.Xaml.Automation.Peers.AccessibilityView.Raw);
            storyBody.Children.Add(Row(6, icon, Text(Shown(ended), 13, bold: true, id: "story-ended")));
        }
        if (s.Why != null) storyBody.Children.Add(Part(s.WhyHead, Shown(s.Why), "story-why"));
        if (s.Where != null) storyBody.Children.Add(Part("Where it stopped", Shown(s.Where), "story-where"));
        if (s.Result != null) storyBody.Children.Add(Part("Result", Shown(s.Result), "story-result"));
        if (s.StepLines.Count > 0)
            storyBody.Children.Add(Fold($"Steps ({s.StepCount})", "story-steps", storySteps, () => storySteps = !storySteps,
                string.Join("\n", s.StepLines), mono: false));
        if (!string.IsNullOrEmpty(s.Said))
            storyBody.Children.Add(Fold("Its last words", "story-said", storySaid, () => storySaid = !storySaid, s.Said!, mono: false));
        if (!string.IsNullOrEmpty(s.Notes))
            storyBody.Children.Add(Fold("Its notes", "story-notes", storyNotes, () => storyNotes = !storyNotes, s.Notes, mono: true));
        if (m.StoryNote is string note)
        {
            var n = Text(note, 12, secondary: true, id: "story-note");
            n.IsTextSelectionEnabled = true;                  // the folder a zip went to can be copied
            AutomationProperties.SetLiveSetting(n, AutomationLiveSetting.Polite);
            storyBody.Children.Add(n);
        }
        storyBody.Children.Add(StoryActions(s));
        return true;
    }

    /// A part that opens and closes (the Mac's DisclosureGroup): a link with its state, then the text.
    UIElement Fold(string head, string id, bool open, Action toggle, string text, bool mono)
    {
        var p = Stack(4);
        var b = new HyperlinkButton { Content = (open ? "Hide " : "Show ") + head, FontSize = 12, Padding = new Thickness(0) };
        AutomationProperties.SetAutomationId(b, id + "-toggle");
        AutomationProperties.SetName(b, (open ? "Hide " : "Show ") + head);
        b.Click += (_, _) => { toggle(); RenderStory(); };
        p.Children.Add(b);
        if (open)
        {
            // the toolkit's lines, each cleaned of control and direction characters, line breaks kept
            var t = new TextBlock
            {
                Text = string.Join("\n", text.Replace("\r\n", "\n").Split('\n').Select(l => ArtifactText.ShownText(l, 600) ?? "")).Trim('\n'),
                FontSize = mono ? 11 : 12, TextWrapping = TextWrapping.Wrap, IsTextSelectionEnabled = true,
            };
            if (mono) t.FontFamily = new FontFamily("Cascadia Mono, Consolas");
            AutomationProperties.SetAutomationId(t, id);
            p.Children.Add(new Border { Child = t, Padding = new Thickness(6), CornerRadius = new CornerRadius(5), Background = Res("SubtleFillColorSecondaryBrush") });
        }
        return p;
    }

    UIElement StoryActions(TaskStory s)
    {
        var row = new StackPanel { Spacing = 6 };
        var line = Row(6);
        void Add(Button b)
        {
            if (line.Children.Count == 2) { row.Children.Add(line); line = Row(6); }     // two per line in a 400 px window
            line.Children.Add(b);
        }
        foreach (var a in s.Actions)
        {
            switch (a.Id)
            {
                case "try_again" when !string.IsNullOrEmpty(a.Again):
                {
                    var again = a.Again!;
                    var b = Btn(a.Label ?? "Try Again", "story-try-again", async () => { storyDialog?.Hide(); await m.TryAgain(again); }, accent: true,
                        help: "Ask again: " + Presenter.OneLine(again, 80));
                    Add(b);
                    break;
                }
                case "choose_model":
                    Add(Btn(a.Label ?? "Choose a model", "story-choose-model", () => { storyDialog?.Hide(); OpenSettings(SettingsFocus.ChooseModel); }));
                    break;
                case "allow_folder":
                    // Windows adds a folder in Settings > Folders (the person picks it there: that is their consent)
                    Add(Btn("Folders in Settings...", "story-folders", () => { storyDialog?.Hide(); OpenSettings(SettingsFocus.Folders); },
                        help: a.Folder is string f ? $"It needed {ArtifactText.ShownText(f, 200)}. Settings > Folders lets {m.TurtleName} use more folders." : null));
                    break;
                case "copy":
                    Add(Btn(a.Label ?? StoryWords.Copy, "story-copy", () => CopyStory(s), help: "Copy a short account of this task"));
                    break;
                case "save_logs":
                {
                    var b = Btn(a.Label ?? StoryWords.SaveLogs, "story-save-logs", async () =>
                    {
                        if (await m.SaveSupportLogs() is string path) Reveal(path);
                    }, help: StoryWords.LogsHelp);
                    b.IsEnabled = !m.StoryBusy;
                    Add(b);
                    break;
                }
            }
        }
        if (line.Children.Count > 0) row.Children.Add(line);
        return row;
    }

    void CopyStory(TaskStory s)
    {
        if (m.Preview) { _ = m.Toolkit.Run(new[] { "(app)", "copy", "story" }); m.StoryCopied(true); return; }
        var dp = new Windows.ApplicationModel.DataTransfer.DataPackage();
        dp.SetText(s.CopyText);
        try { Windows.ApplicationModel.DataTransfer.Clipboard.SetContent(dp); m.StoryCopied(true); }
        catch (Exception e) when (e is System.Runtime.InteropServices.COMException or UnauthorizedAccessException) { m.StoryCopied(false, e.Message); }
    }
}
