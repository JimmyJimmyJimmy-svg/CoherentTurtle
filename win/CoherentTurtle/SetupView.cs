using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Automation;
using Microsoft.UI.Xaml.Automation.Peers;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Media;
using TurtleCore;

namespace CoherentTurtle;

/// First-run setup in THE Turtle window, in place of Now (one surface; Mac Views.swift SetupView, SetupChecklist,
/// DownloadRow). Steps: Welcome with this PC's verdict (before anything is made or downloaded) -> an earlier turtle
/// folder (Keep This Folder) -> the model for this PC (Download and Use, progress, Cancel) -> name and sign-in ->
/// the checklist (model loaded, first answer, loop started and running) -> ready, Open <name>. The name box, the
/// sign-in switch and the download row are built once and kept in the tree (only shown or hidden; W6b-1 M3).
internal sealed partial class TurtleWindow
{
    GroupStack? setupRoot;
    readonly StackPanel setupDynamic = new() { Spacing = 12 };
    // the download row (built once: progress arrives four times a second and Cancel must stay the same button)
    readonly GroupStack setupDownload = new() { Spacing = 6 };
    readonly ProgressBar setupBar = new() { Maximum = 1 };
    readonly TextBlock setupDownloadText = new() { FontSize = 12, TextWrapping = TextWrapping.Wrap };
    readonly Button setupCancel = new() { Content = "Cancel" };
    // the name step (built once: typing and focus survive a redraw)
    readonly GroupStack setupBackground = new() { Spacing = 8 };
    readonly TextBox setupNameBox = new() { PlaceholderText = Presenter.DefaultName, Width = 240, HorizontalAlignment = HorizontalAlignment.Left };
    readonly TextBlock setupNameNote = new() { FontSize = 12, TextWrapping = TextWrapping.Wrap };
    readonly CheckBox setupSignIn = new();
    readonly TextBlock setupSignInNote = new() { FontSize = 12, TextWrapping = TextWrapping.Wrap };
    readonly Button setupFinish = new() { Content = "Finish" };
    string setupKey = "";
    SetupKind? setupShownKind;
    bool setupDetailsOpen;
    bool settingSetupName;

    /// RenderNow's not-set-up branch: setup takes the place of Now; the header's places and the tabs wait.
    void RenderSetup()
    {
        BuildSetup();
        // the header's places, the tabs and the footer (Pause, Folder, More act on a turtle not made yet) wait for setup;
        // Quit is on the steps that need it
        foreach (var e in new UIElement[] { placesRow, dynamicTop, tabs, nowAll, moodPill, footer }) e.Visibility = Visibility.Collapsed;
        setupRoot!.Visibility = Visibility.Visible;
        RenderSetupParts();
    }

    void BuildSetup()
    {
        if (setupRoot != null) return;
        setupRoot = Stack(12, setupDynamic, setupDownload, setupBackground);
        AutomationProperties.SetAutomationId(setupRoot, "setup-place");
        AutomationProperties.SetName(setupRoot, "Setup");
        body.Children.Insert(body.Children.IndexOf(nowAll), setupRoot);

        AutomationProperties.SetAutomationId(setupBar, "setup-progress");
        AutomationProperties.SetName(setupBar, "Download progress");
        AutomationProperties.SetAutomationId(setupDownloadText, "setup-download-text");
        AutomationProperties.SetLiveSetting(setupDownloadText, AutomationLiveSetting.Polite);
        setupCancel.Padding = new Thickness(10, 3, 10, 4);
        setupCancel.FontSize = 12;
        AutomationProperties.SetAutomationId(setupCancel, "setup-cancel");
        AutomationProperties.SetName(setupCancel, "Cancel download");
        ToolTipService.SetToolTip(setupCancel, "Stop the download. What was downloaded is kept.");
        setupCancel.Click += (_, _) => m.Models.CancelDownload();
        var textRow = new Grid { ColumnSpacing = 8 };
        textRow.ColumnDefinitions.Add(new ColumnDefinition { Width = new GridLength(1, GridUnitType.Star) });
        textRow.ColumnDefinitions.Add(new ColumnDefinition { Width = GridLength.Auto });
        textRow.Children.Add(setupDownloadText);
        Grid.SetColumn(setupCancel, 1);
        textRow.Children.Add(setupCancel);
        setupDownload.Children.Add(setupBar);
        setupDownload.Children.Add(textRow);
        setupDownload.Children.Add(Text(SetupText.DownloadOnce, 12, secondary: true));
        AutomationProperties.SetAutomationId(setupDownload, "setup-download-row");
        setupDownload.Visibility = Visibility.Collapsed;

        setupBackground.Children.Add(Text("Almost done", 15, bold: true));
        setupBackground.Children.Add(Text("Give your turtle a name (optional)", 13));
        AutomationProperties.SetAutomationId(setupNameBox, "setup-name");
        AutomationProperties.SetName(setupNameBox, "Your turtle's name");
        setupNameBox.TextChanged += (_, _) =>
        {
            if (settingSetupName) return;
            m.NameDraft = setupNameBox.Text;
            UpdateSetupName();
        };
        setupBackground.Children.Add(setupNameBox);
        AutomationProperties.SetAutomationId(setupNameNote, "setup-name-note");
        setupBackground.Children.Add(setupNameNote);
        AutomationProperties.SetAutomationId(setupSignIn, "setup-sign-in");
        setupSignIn.IsChecked = m.SetupStartAtSignIn;
        setupSignIn.Checked += (_, _) => m.SetupStartAtSignIn = true;
        setupSignIn.Unchecked += (_, _) => m.SetupStartAtSignIn = false;
        setupBackground.Children.Add(setupSignIn);
        setupSignInNote.Foreground = Res("TextFillColorSecondaryBrush");
        setupBackground.Children.Add(setupSignInNote);
        setupFinish.Style = (Style)Application.Current.Resources["AccentButtonStyle"];
        AutomationProperties.SetAutomationId(setupFinish, "setup-finish");
        AutomationProperties.SetName(setupFinish, "Finish");
        setupFinish.HorizontalAlignment = HorizontalAlignment.Right;
        setupFinish.Click += async (_, _) => await m.FinishSetup();
        setupBackground.Children.Add(setupFinish);
        AutomationProperties.SetAutomationId(setupBackground, "setup-background");
        setupBackground.Visibility = Visibility.Collapsed;

        // setup redraws on its own changes (the window's redraw key does not hold setup's state)
        m.Changed += () => DispatcherQueue.TryEnqueue(SetupChanged);
    }

    void SetupChanged()
    {
        if (setupRoot == null || setupRoot.Visibility != Visibility.Visible) return;
        if (m.NeedsSetup) { RenderSetupParts(); return; }
        // setup is over: the turtle's own window comes back, the task box ready for the first task
        setupRoot.Visibility = Visibility.Collapsed;
        foreach (var e in new UIElement[] { placesRow, dynamicTop, moodPill, footer }) e.Visibility = Visibility.Visible;
        lastKey = "";
        Render();
        if (Shown) FitSize();
        DispatcherQueue.TryEnqueue(Microsoft.UI.Dispatching.DispatcherQueuePriority.Low, () => taskBox.Focus(FocusState.Programmatic));
    }

    void RenderSetupParts()
    {
        var name = m.SetupName ?? m.TurtleName;
        var step = m.Step;
        var mc = m.Models;
        bool downloading = step.Kind == SetupKind.Working && mc.Downloading;
        // the download row: values only (the bar and Cancel stay the same controls)
        setupDownload.Visibility = downloading ? Visibility.Visible : Visibility.Collapsed;
        if (downloading)
        {
            var p = mc.Download;
            setupBar.IsIndeterminate = p?.Fraction == null;
            setupBar.Value = p?.Fraction ?? 0;
            setupDownloadText.Text = p?.Text ?? "Starting the download...";
            AutomationProperties.SetName(setupDownloadText, setupDownloadText.Text);
        }
        // the name step
        setupBackground.Visibility = step.Kind == SetupKind.Background ? Visibility.Visible : Visibility.Collapsed;
        if (step.Kind == SetupKind.Background)
        {
            if (setupShownKind != SetupKind.Background)
            {
                settingSetupName = true;
                setupNameBox.Text = m.NameDraft;
                settingSetupName = false;
            }
            UpdateSetupName();
        }
        setupShownKind = step.Kind;

        var g = m.Gate;
        var key = System.Text.Json.JsonSerializer.Serialize(new
        {
            k = step.Kind.ToString(), step.Text, f = step.Folders == null ? null : string.Join("|", step.Folders), name,
            g, verdict = mc.Machine?.Verdict?.Verdict, say = mc.Machine?.Verdict?.Say, mc.MachineNote, m.MachineChecking,
            rec = mc.Recommendation?.Model.Id, finder = mc.Finder == null ? null : string.Join(",", mc.Finder.Rows.Select(r => r.Id + r.Here + r.InUse)),
            mc.FinderNote, mc.Note, mc.Error, m.SetupShowAll, downloading, setupDetailsOpen,
            items = string.Join("|", m.SetupItems.Select(i => $"{i.Id}{i.State}{i.Text}{i.Detail}{i.Progress}")),
        });
        if (key == setupKey) return;
        setupKey = key;
        setupDynamic.Children.Clear();
        switch (step.Kind)
        {
            case SetupKind.Welcome: SetupWelcome(g); break;
            case SetupKind.Existing: SetupExisting(step.Folders ?? Array.Empty<string>()); break;
            case SetupKind.Model: SetupModels(name); break;
            case SetupKind.Working:
                setupDynamic.Children.Add(Text(step.Text ?? "", 15, bold: true, id: "setup-working"));
                if (!downloading && m.SetupItems.Count > 0) setupDynamic.Children.Add(SetupChecklist());
                else if (!downloading) setupDynamic.Children.Add(Ring(step.Text ?? "Working", 20));
                break;
            case SetupKind.Background: break;
            case SetupKind.Done:
                setupDynamic.Children.Add(Text($"{name} is ready", 15, bold: true, id: "setup-ready"));
                setupDynamic.Children.Add(Text($"{name} lives in the notification area of the taskbar, at the bottom right of your screen "
                                               + "(if you don't see the turtle there, click ^ next to it). Click the turtle and tell it what "
                                               + "to do.", 13));
                setupDynamic.Children.Add(Right(Btn($"Open {name}", "setup-open", () => m.CloseSetup(), accent: true, small: false)));
                break;
            case SetupKind.Failed: SetupFailed(step.Text ?? ""); break;
        }
        if (Shown) FitSize();
    }

    /// A busy ring a screen reader names ("Checking this PC...").
    static ProgressRing Ring(string what, double size = 14)
    {
        var r = new ProgressRing { IsActive = true, Width = size, Height = size, HorizontalAlignment = HorizontalAlignment.Left };
        AutomationProperties.SetName(r, what);
        AutomationProperties.SetAutomationId(r, "setup-busy");
        return r;
    }

    static StackPanel Right(params UIElement[] items)
    {
        var r = Row(8, items);
        r.HorizontalAlignment = HorizontalAlignment.Right;
        return r;
    }

    /// This PC's verdict: the heading, what the machine check says, and what it allows (SetupGate).
    GroupGrid VerdictCard(SetupGate g)
    {
        // while a check runs (Check Again too) the earlier verdict is not shown as if it were this one
        var (head, say) = g.Checking ? ("This PC", SetupText.Checking)
            : SetupText.Verdict(m.Models.MachineNote != null ? null : m.Models.Machine, m.Models.MachineNote);
        var tint = g.Checking ? null : g.Refused || g.CheckAgain ? "SystemFillColorCriticalBrush"
            : g.ContinueLabel == "Continue Anyway" ? "SystemFillColorCautionBrush" : null;
        var inner = Stack(6, Text(head, 13, bold: true));
        if (g.Checking) inner.Children.Add(Row(8, Ring(SetupText.Checking), Text(say, 12, secondary: true)));
        else inner.Children.Add(Text(say, 12));
        if (SetupText.GateNote(g) is string note) inner.Children.Add(Text(note, 12, secondary: true, id: "setup-gate-note"));
        var card = Card(inner, tint, "setup-verdict");
        AutomationProperties.SetName(card, g.Checking ? SetupText.Checking : head + ": " + say);
        AutomationProperties.SetLiveSetting(card, AutomationLiveSetting.Polite);
        return card;
    }

    void SetupWelcome(SetupGate g)
    {
        setupDynamic.Children.Add(Text("Welcome", 15, bold: true, id: "setup-welcome"));
        setupDynamic.Children.Add(Text(SetupText.Welcome, 13));
        setupDynamic.Children.Add(VerdictCard(g));
        var buttons = Row(8);
        if (g.CheckAgain) buttons.Children.Add(Btn("Check Again", "setup-check-again", () => _ = m.CheckMachine(), accent: !g.CanContinue, small: false));
        if (g.Refused) buttons.Children.Add(Btn("Quit", "setup-quit", () => m.Quit(), small: false));
        else
        {
            var go = Btn(g.ContinueLabel, "setup-continue", () => _ = m.SetupContinue(), accent: g.CanContinue, small: false,
                         help: g.Checking ? "Wait for this PC's check" : null);
            go.IsEnabled = g.CanContinue;
            buttons.Children.Add(go);
        }
        var bottom = new Grid();
        bottom.ColumnDefinitions.Add(new ColumnDefinition { Width = GridLength.Auto });
        bottom.ColumnDefinitions.Add(new ColumnDefinition { Width = new GridLength(1, GridUnitType.Star) });
        var bring = Btn("Bring a Turtle from Another PC...", "setup-bring", () => m.Say(SetupText.LaterBring));
        bring.VerticalAlignment = VerticalAlignment.Center;
        bottom.Children.Add(bring);
        buttons.HorizontalAlignment = HorizontalAlignment.Right;
        Grid.SetColumn(buttons, 1);
        bottom.Children.Add(buttons);
        setupDynamic.Children.Add(bottom);
    }

    void SetupExisting(IReadOnlyList<string> folders)
    {
        setupDynamic.Children.Add(Text("Turtle is already set up on this PC.", 15, bold: true, id: "setup-existing"));
        setupDynamic.Children.Add(Text("Keep it: your folder, tasks and settings stay exactly as they are, and this app keeps Turtle "
                                       + "running. Or start fresh: everything from before moves into one backup folder (nothing is "
                                       + "deleted) and setup starts as on a new PC.", 12, secondary: true));
        for (int i = 0; i < folders.Count; i++)
        {
            var f = folders[i];
            var row = new Grid { ColumnSpacing = 8 };
            row.ColumnDefinitions.Add(new ColumnDefinition { Width = GridLength.Auto });
            row.ColumnDefinitions.Add(new ColumnDefinition { Width = new GridLength(1, GridUnitType.Star) });
            row.ColumnDefinitions.Add(new ColumnDefinition { Width = GridLength.Auto });
            row.Children.Add(new FontIcon { Glyph = "", FontSize = 14, VerticalAlignment = VerticalAlignment.Center });
            var t = Text(FolderText.Tilde(f), 13, maxLines: 1);
            t.VerticalAlignment = VerticalAlignment.Center;
            ToolTipService.SetToolTip(t, f);
            Grid.SetColumn(t, 1);
            row.Children.Add(t);
            var keep = Btn("Keep This Folder", "setup-keep-" + i, () => _ = m.Adopt(f), accent: folders.Count == 1, small: false);
            AutomationProperties.SetName(keep, "Keep This Folder: " + FolderText.Tilde(f));
            Grid.SetColumn(keep, 2);
            row.Children.Add(keep);
            setupDynamic.Children.Add(Card(row));
        }
        setupDynamic.Children.Add(Right(Btn("Start Fresh...", "setup-start-fresh", () => m.Say(SetupText.LaterFresh), small: false)));
    }

    void SetupModels(string name)
    {
        var mc = m.Models;
        setupDynamic.Children.Add(Text($"Choose {name}'s AI model", 15, bold: true, id: "setup-model-title"));
        if (mc.Machine?.Verdict is { } v)
            setupDynamic.Children.Add(Text("This PC: " + MachineCheck.Head(v.Verdict) + (m.Gate.ContinueLabel == "Continue Anyway"
                ? ". The model below is the one that fits; it will not give the results Turtle gives on a better computer." : "."),
                12, secondary: true, id: "setup-verdict-short"));
        if (mc.Recommendation is { } r)
        {
            var title = SetupText.RecommendationTitle(r);
            var mname = r.Model.Name ?? r.Model.Id;
            var inner = Stack(4, Text(title, 12, secondary: true), Text(mname, 17, bold: true), Text(SetupText.RecommendationLine(r), 12, secondary: true));
            var dl = Btn("Download and Use", "setup-download", () => _ = m.SetupModel(r.Model.Id), accent: true, small: false);
            AutomationProperties.SetName(dl, "Download and Use " + mname);
            dl.Margin = new Thickness(0, 6, 0, 0);
            inner.Children.Add(dl);
            var card = Card(inner, id: "setup-recommended");
            AutomationProperties.SetName(card, title + ": " + mname);
            setupDynamic.Children.Add(card);
        }
        else setupDynamic.Children.Add(Row(8, Ring("Finding the model for this PC"), Text("Finding the model for this PC...", 12, secondary: true)));

        var f = mc.Finder;
        if (f != null)
        {
            var here = f.Downloaded;
            if (here.Count > 0)
            {
                setupDynamic.Children.Add(Caption("On this PC"));
                foreach (var row in here) setupDynamic.Children.Add(SetupModelRow(row));
            }
            var others = ModelFinder.ToGet(f.Rows).Runs.Where(x => x.Id != mc.Recommendation?.Model.Id).ToList();
            if (others.Count > 0)
            {
                setupDynamic.Children.Add(Btn(m.SetupShowAll ? "Show Fewer Models" : $"Show Other Models That Fit This PC ({others.Count})",
                                              "setup-show-all", m.SetupToggleAll));
                if (m.SetupShowAll) foreach (var row in others) setupDynamic.Children.Add(SetupModelRow(row));
            }
        }
        else if (mc.FinderNote != null) setupDynamic.Children.Add(Text(mc.FinderNote, 12, secondary: true));
        var links = Row(14, Btn("Look in a Folder...", "setup-look", () => m.Say(SetupText.LaterFiles)),
                            Btn("Choose a File...", "setup-file", () => m.Say(SetupText.LaterFiles)));
        setupDynamic.Children.Add(links);
        if (mc.Note != null) setupDynamic.Children.Add(Text(mc.Note, 12, secondary: true, id: "setup-note"));
        if (mc.Error != null)
        {
            var e = Text(mc.Error, 12, id: "setup-error");
            e.Foreground = Res("SystemFillColorCriticalBrush");
            setupDynamic.Children.Add(e);
        }
    }

    GroupGrid SetupModelRow(ModelFinder.Row r)
    {
        var grid = new Grid { ColumnSpacing = 8 };
        grid.ColumnDefinitions.Add(new ColumnDefinition { Width = new GridLength(1, GridUnitType.Star) });
        grid.ColumnDefinitions.Add(new ColumnDefinition { Width = GridLength.Auto });
        var text = Stack(2, Text(r.Name.Length > 0 ? r.Name : r.Id, 13, bold: true), Text(r.Facts, 11, secondary: true));
        if (r.SourceLine is string sl) text.Children.Add(Text(sl, 11, secondary: true));
        grid.Children.Add(text);
        var label = r.IsHere ? "Use" : "Download and Use";
        var b = Btn(label, "setup-use-" + r.Id, () => _ = m.SetupModel(r.Id));
        AutomationProperties.SetName(b, label + " " + (r.Name.Length > 0 ? r.Name : r.Id));
        b.VerticalAlignment = VerticalAlignment.Center;
        Grid.SetColumn(b, 1);
        grid.Children.Add(b);
        var card = Card(grid, id: "setup-model-" + r.Id);
        AutomationProperties.SetName(card, r.Name.Length > 0 ? r.Name : r.Id);
        return card;
    }

    GroupStack SetupChecklist()
    {
        var list = Stack(8);
        AutomationProperties.SetAutomationId(list, "setup-checklist");
        foreach (var it in m.SetupItems)
        {
            UIElement mark = it.State switch
            {
                SetupItemState.Doing => Ring(it.Text),
                SetupItemState.Done => new FontIcon { Glyph = "", FontSize = 14, Foreground = Res("SystemFillColorSuccessBrush") },
                SetupItemState.Failed => new FontIcon { Glyph = "", FontSize = 14, Foreground = Res("SystemFillColorCriticalBrush") },
                _ => new FontIcon { Glyph = "", FontSize = 14, Foreground = Res("TextFillColorTertiaryBrush") },
            };
            var words = Stack(2, Text(it.Text, 13, secondary: it.State == SetupItemState.Waiting));
            if (it.Progress is double p)
            {
                var bar = new ProgressBar { Maximum = 1, Value = p, Width = 260, HorizontalAlignment = HorizontalAlignment.Left };
                AutomationProperties.SetName(bar, it.Text);
                AutomationProperties.SetAutomationId(bar, "setup-item-progress-" + it.Id);
                words.Children.Add(bar);
            }
            if (it.Detail != null) words.Children.Add(Text(it.Detail, 11, secondary: true));
            var row = new GroupGrid { ColumnSpacing = 8 };
            row.ColumnDefinitions.Add(new ColumnDefinition { Width = new GridLength(18) });
            row.ColumnDefinitions.Add(new ColumnDefinition { Width = new GridLength(1, GridUnitType.Star) });
            row.Children.Add(mark);
            Grid.SetColumn(words, 1);
            row.Children.Add(words);
            var state = it.State switch { SetupItemState.Done => "done", SetupItemState.Doing => "in progress", SetupItemState.Failed => "failed", _ => "waiting" };
            AutomationProperties.SetAutomationId(row, "setup-item-" + it.Id);
            AutomationProperties.SetName(row, $"{it.Text}: {state}" + (it.Detail != null ? ". " + it.Detail : ""));
            list.Children.Add(row);
        }
        return list;
    }

    void SetupFailed(string why)
    {
        setupDynamic.Children.Add(Text("Turtle couldn't finish setting up", 15, bold: true, id: "setup-failed"));
        var folder = m.Config.OrganismPath is string p ? FolderText.Tilde(p) : @"~\Turtle";
        setupDynamic.Children.Add(Text(SetupText.Problem(why, folder), 13));
        setupDynamic.Children.Add(Btn(setupDetailsOpen ? "Hide Details" : "Show Details", "setup-details",
                                      () => { setupDetailsOpen = !setupDetailsOpen; RenderSetupParts(); }));
        if (setupDetailsOpen)
        {
            var t = Text(why, 12, secondary: true, id: "setup-details-text");
            t.IsTextSelectionEnabled = true;
            setupDynamic.Children.Add(t);
            setupDynamic.Children.Add(Btn("Copy Details", "setup-copy", () =>
            {
                var d = new Windows.ApplicationModel.DataTransfer.DataPackage();
                d.SetText(why);
                Windows.ApplicationModel.DataTransfer.Clipboard.SetContent(d);
            }));
        }
        setupDynamic.Children.Add(Right(Btn("Quit", "setup-quit", () => m.Quit(), small: false),
                                        Btn("Try Again", "setup-try-again", () => _ = m.BeginSetup(), accent: true, small: false)));
    }

    void UpdateSetupName()
    {
        var typed = setupNameBox.Text.Trim();
        bool bad = typed.Length > 0 && Presenter.CleanName(typed) == null;
        var t = Presenter.CleanName(typed) ?? Presenter.DefaultName;
        setupNameNote.Text = bad ? Presenter.NameRule : m.NameError ?? "You can change it later in Settings.";
        setupNameNote.Foreground = Res(bad || m.NameError != null ? "SystemFillColorCriticalBrush" : "TextFillColorSecondaryBrush");
        setupSignIn.Content = $"Start {t} when I sign in to Windows";
        AutomationProperties.SetName(setupSignIn, $"Start {t} when I sign in to Windows");
        setupSignInNote.Text = $"{t} keeps working on your tasks even when this window is closed.";
        setupFinish.IsEnabled = !bad;
    }
}
