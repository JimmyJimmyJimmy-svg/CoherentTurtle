using Microsoft.UI;
using Microsoft.UI.Text;
using Microsoft.UI.Windowing;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Automation;
using Microsoft.UI.Xaml.Automation.Peers;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Media;
using TurtleCore;
using Windows.Graphics;

namespace CoherentTurtle;

/// Watch: the running task as it happens (the Mac's LiveView, Views.swift): its title, what it is doing, how long and
/// how many steps, the context it holds, whether it looks stuck, what the local model is doing (with its real
/// percentage), the words the model writes, and the steps in plain words (commands behind "Show Technical Steps").
/// Abandon Task and Stop Task at the bottom. Reads `turtle live` every 2 s while it is open; closing hides it and
/// stops the reads.
internal sealed class WatchWindow : Window
{
    readonly AppModel m;
    readonly IntPtr hwnd;
    readonly GroupStack body = new() { Spacing = 10, Padding = new Thickness(20) };
    readonly ScrollViewer stepsScroll = new() { MaxHeight = 220 };
    readonly CheckBox technical = new() { FontSize = 12 };
    bool showTechnical, quitting;

    ContentDialog? dialog;

    public WatchWindow(AppModel model, string assets)
    {
        m = model;
        hwnd = WinRT.Interop.WindowNative.GetWindowHandle(this);
        Title = $"Watch {m.TurtleName}";
        SystemBackdrop = new MicaBackdrop();
        var ico = System.IO.Path.Combine(assets, "turtle.ico");
        if (File.Exists(ico)) AppWindow.SetIcon(ico);
        if (AppWindow.Presenter is OverlappedPresenter p) { p.IsMaximizable = false; p.IsMinimizable = true; }
        AppWindow.Closing += (_, a) =>
        {
            if (quitting) return;
            a.Cancel = true;
            dialog?.Hide();                    // a question asked here does not stay open on a hidden window
            AppWindow.Hide();
            m.StopLive();
        };
        AutomationProperties.SetAutomationId(body, "watch-window");
        AutomationProperties.SetName(body, "Watch");
        AutomationProperties.SetAutomationId(technical, "watch-technical");
        technical.Checked += (_, _) => { showTechnical = true; Render(); };
        technical.Unchecked += (_, _) => { showTechnical = false; Render(); };
        Content = new ScrollViewer { Content = body };
        m.Changed += () => DispatcherQueue.TryEnqueue(() => { if (AppWindow.IsVisible) Render(); });
    }

    public void ShowNear(PointInt32 pos, SizeInt32 size)
    {
        var s = (Content as FrameworkElement)?.XamlRoot?.RasterizationScale ?? Native.GetDpiForSystem() / 96.0;
        AppWindow.Resize(new SizeInt32((int)(500 * s), (int)(520 * s)));
        if (!AppWindow.IsVisible)
        {
            // beside the Turtle window when there is room on its left, else over it
            int x = pos.X - AppWindow.Size.Width - 12;
            AppWindow.Move(new PointInt32(x >= 0 ? x : pos.X, Math.Max(0, pos.Y)));
        }
        Render();
        AppWindow.Show();
        Activate();
        Native.SetForegroundWindow(hwnd);
        m.StartLive();
    }

    public void CloseForQuit()
    {
        quitting = true;
        m.StopLive();
        Close();
    }

    static Brush Res(string key) =>
        Application.Current.Resources.TryGetValue(key, out var v) && v is Brush b ? b : new SolidColorBrush(Colors.Gray);

    static TextBlock Text(string s, double size = 14, bool secondary = false, bool bold = false, string? id = null)
    {
        var t = new TextBlock { Text = s, FontSize = size, TextWrapping = TextWrapping.Wrap };
        if (secondary) t.Foreground = Res("TextFillColorSecondaryBrush");
        if (bold) t.FontWeight = FontWeights.SemiBold;
        if (id != null) AutomationProperties.SetAutomationId(t, id);
        return t;
    }

    static Button Btn(string label, string id, Action onClick, string? help = null)
    {
        var b = new Button { Content = label };
        AutomationProperties.SetAutomationId(b, id);
        AutomationProperties.SetName(b, label);
        if (help != null) ToolTipService.SetToolTip(b, help);
        b.Click += (_, _) => onClick();
        return b;
    }

    /// Glyph for a step (LiveSteps.icon): said, read, wrote, edited, looked up, searched, planned, else a command.
    static string Glyph(LiveState.Event e)
    {
        if (e.Kind == "said") return "";
        var t = e.Text ?? "";
        if (t.StartsWith("Read ", StringComparison.Ordinal)) return "";
        if (t.StartsWith("Wrote ", StringComparison.Ordinal)) return "";
        if (t.StartsWith("Edited ", StringComparison.Ordinal)) return "";
        if (t.StartsWith("Looked up ", StringComparison.Ordinal)) return "";
        if (t.StartsWith("Searched", StringComparison.Ordinal) || t.StartsWith("Looked through", StringComparison.Ordinal)) return "";
        if (t.StartsWith("Planned", StringComparison.Ordinal)) return "";
        return "";
    }

    // ---------- built once; Render sets words and visibility in place (a 2 s read must not move focus or a selection:
    // review W6b-1 M2); the step list is rebuilt only when the steps change

    readonly TextBlock title = Text("", 16, bold: true, id: "watch-title");
    readonly TextBlock hint = Text("", 13, secondary: true, id: "watch-hint");
    readonly StackPanel items = new() { Spacing = 2 };
    readonly TextBlock meta = Text("", 12, secondary: true, id: "watch-meta");
    readonly TextBlock context = Text("", 12, secondary: true, id: "watch-context");
    readonly StackPanel stalledRow = new() { Orientation = Orientation.Horizontal, Spacing = 6 };
    readonly TextBlock stalled = Text("", 13, id: "watch-stalled");
    readonly TextBlock activity = Text("", 13, secondary: true, id: "watch-activity");
    readonly StackPanel image = new() { Spacing = 6 };
    readonly TextBlock imageLine = Text("", 13);
    readonly ProgressBar imageBar = new();
    readonly StackPanel model = new() { Spacing = 6 };
    readonly StackPanel modelRow = new() { Orientation = Orientation.Horizontal, Spacing = 6 };
    readonly ProgressRing modelRing = new() { IsActive = true, Width = 14, Height = 14 };
    readonly TextBlock modelLine = Text("", 13, id: "watch-model");
    readonly ProgressBar modelBar = new() { Maximum = 1 };
    readonly TextBlock modelDetail = Text("", 12, secondary: true);
    readonly TextBlock modelText = new()
    {
        FontFamily = new FontFamily("Cascadia Mono, Consolas"), FontSize = 11, TextWrapping = TextWrapping.Wrap,
    };
    readonly Border modelTextBox = new() { Padding = new Thickness(8), CornerRadius = new CornerRadius(6) };
    readonly TextBlock modelSlow = Text("", 12, secondary: true);
    readonly StackPanel buttons = new() { Orientation = Orientation.Horizontal, Spacing = 8, HorizontalAlignment = HorizontalAlignment.Right, Margin = new Thickness(0, 6, 0, 0) };
    Button? abandonBtn, stopBtn;
    string stepsKey = "";
    bool built;

    void Build()
    {
        built = true;
        title.MaxLines = 3;
        title.TextTrimming = TextTrimming.CharacterEllipsis;
        stalledRow.Children.Add(new FontIcon { Glyph = "\uE7BA", FontSize = 14, Foreground = Res("SystemFillColorCautionBrush"), VerticalAlignment = VerticalAlignment.Top });
        stalled.MaxWidth = 420;
        stalledRow.Children.Add(stalled);
        image.Children.Add(imageLine);
        image.Children.Add(imageBar);
        image.Children.Add(Text("This can take a few minutes.", 12, secondary: true));
        modelRow.Children.Add(modelRing);
        modelRow.Children.Add(modelLine);
        modelText.Foreground = Res("TextFillColorSecondaryBrush");
        AutomationProperties.SetAutomationId(modelText, "watch-model-text");
        modelTextBox.Background = Res("SubtleFillColorSecondaryBrush");
        modelTextBox.Child = modelText;
        foreach (var e in new UIElement[] { modelRow, modelBar, modelDetail, modelTextBox, modelSlow }) model.Children.Add(e);
        abandonBtn = Btn("Abandon Task", "watch-abandon", () => { if (m.RunningRequest is { } rq) m.AskAbandon(rq, "watch"); });
        stopBtn = Btn("Stop Task", "watch-stop", async () => await m.StopTask());
        buttons.Children.Add(abandonBtn);
        buttons.Children.Add(stopBtn);
        AutomationProperties.SetName(technical, "Show Technical Steps");
        foreach (var e in new UIElement[] { title, hint, items, meta, context, stalledRow, activity, image, model, stepsScroll, technical, buttons })
            body.Children.Add(e);
    }

    static void Show(UIElement e, bool on) => e.Visibility = on ? Visibility.Visible : Visibility.Collapsed;

    void Render()
    {
        if (!built) Build();
        var name = m.TurtleName;
        Title = $"Watch {name}";
        var l = m.Live;
        bool running = l?.Running == true;
        foreach (var e in new UIElement[] { items, meta, context, stalledRow, activity, image, model, stepsScroll, technical, buttons }) Show(e, running);
        Show(hint, !running);
        if (!running || l == null)
        {
            // as the Mac: "Nothing is running" also before the first read
            title.Text = "Nothing is running right now.";
            ToolTipService.SetToolTip(title, null);
            hint.Text = $"When {name} starts a task, you can watch it here step by step.";
            MaybeAskAbandon();
            return;
        }
        title.Text = LiveText.Title(l);
        ToolTipService.SetToolTip(title, l.Activity?.Task ?? l.Request);
        var its = (l.Activity?.Items ?? new()).Where(x => !string.IsNullOrEmpty(x)).ToList();
        if (items.Children.Count != its.Count || items.Children.Cast<TextBlock>().Select(t => t.Text).Where((t, i) => t != "• " + its[i]).Any())
        {
            items.Children.Clear();
            foreach (var it in its) items.Children.Add(Text("• " + it, 12, secondary: true));
        }
        Show(items, its.Count > 0);
        meta.Text = LiveText.Meta(l);
        var ctx = LiveText.ContextLine(l);
        context.Text = ctx ?? "";
        Show(context, ctx != null);
        var act = LiveText.Activity(l, name);
        stalled.Text = act.Text;
        Show(stalledRow, act.Stalled);
        activity.Text = act.Text;
        Show(activity, !act.Stalled && l.LastActivitySec == null);

        bool isImage = l.Kind == "image";
        Show(image, isImage);
        if (isImage)
        {
            if (l.Progress is { Steps: > 0 } p)
            {
                imageLine.Text = "Making the picture...";
                imageBar.Maximum = p.Steps;
                imageBar.Value = p.Step;
                AutomationProperties.SetName(imageBar, "Making the picture");
                Show(imageBar, true);
            }
            else { imageLine.Text = "Getting the picture model ready..."; Show(imageBar, false); }
        }
        Show(model, !isImage && l.Model != null);
        if (!isImage && l.Model is LiveState.ModelActivity a) UpdateModel(a);
        bool steps = !isImage && l.Preparing != true;
        Show(stepsScroll, steps);
        Show(technical, false);
        if (steps) UpdateSteps(l, name);
        Show(abandonBtn!, m.RunningRequest != null);
        if (m.RunningRequest != null) ToolTipService.SetToolTip(abandonBtn, $"Stop this task for good: {name} will not go back to it");
        MaybeAskAbandon();
    }

    void UpdateModel(LiveState.ModelActivity a)
    {
        var line = LiveText.ModelLine(a);
        Show(modelRow, line != null);
        modelLine.Text = line?.Text ?? "";
        modelRing.IsActive = line is { Progress: null };
        Show(modelRing, line is { Progress: null });
        Show(modelBar, line is { Progress: not null });
        if (line is { Progress: double p }) { modelBar.Value = p; AutomationProperties.SetName(modelBar, line.Value.Text); }
        modelDetail.Text = a.Detail ?? "";
        Show(modelDetail, a.Detail != null && a.Phase == "loading");
        bool txt = !string.IsNullOrEmpty(a.Text) && a.Phase is "thinking" or "writing";
        Show(modelTextBox, txt);
        if (txt)
        {
            // the newest words stay in sight (the Mac cuts the head): the last six lines of the last 320 characters
            var lines = LiveText.Tail(a.Text!).Split('\n');
            modelText.Text = string.Join("\n", lines.Skip(Math.Max(0, lines.Length - 6)));
            modelText.FontStyle = a.Thinking == true ? Windows.UI.Text.FontStyle.Italic : Windows.UI.Text.FontStyle.Normal;
            AutomationProperties.SetName(modelText, a.Thinking == true ? "What the model is thinking" : "What the model is writing");
        }
        modelSlow.Text = a.SlowWhy ?? "";
        Show(modelSlow, a.SlowWhy != null);
    }

    void UpdateSteps(LiveState l, string name)
    {
        var (shown, hidden) = LiveText.Steps(l.Events, showTechnical);
        var key = System.Text.Json.JsonSerializer.Serialize(shown.Select(e => new[] { e.Kind, e.Text })) + showTechnical + name;
        if (key != stepsKey)
        {
            stepsKey = key;
            var list = new GroupStack { Spacing = 8 };
            AutomationProperties.SetAutomationId(list, "watch-steps");
            AutomationProperties.SetName(list, "Steps");
            if (shown.Count == 0) list.Children.Add(Text($"{name}'s steps appear here as it works.", 13, secondary: true));
            foreach (var e in shown)
            {
                var row = new Grid { ColumnSpacing = 8 };
                row.ColumnDefinitions.Add(new ColumnDefinition { Width = new GridLength(18) });
                row.ColumnDefinitions.Add(new ColumnDefinition { Width = new GridLength(1, GridUnitType.Star) });
                row.Children.Add(new FontIcon { Glyph = Glyph(e), FontSize = 13, Foreground = Res("TextFillColorSecondaryBrush"), VerticalAlignment = VerticalAlignment.Top });
                var t = new TextBlock { Text = e.Text ?? "", FontSize = 13, TextWrapping = TextWrapping.Wrap, IsTextSelectionEnabled = true };
                if (e.Kind == "command") t.Foreground = Res("TextFillColorSecondaryBrush");
                Grid.SetColumn(t, 1);
                row.Children.Add(t);
                list.Children.Add(row);
            }
            stepsScroll.Content = list;
            // the newest step in sight when one arrives (ScrollViewReader on the Mac)
            DispatcherQueue.TryEnqueue(() => stepsScroll.ChangeView(null, stepsScroll.ScrollableHeight, null, true));
        }
        Show(technical, hidden > 0);
        technical.Content = showTechnical ? "Show Technical Steps" : $"Show Technical Steps ({hidden})";
        if (technical.IsChecked != showTechnical) technical.IsChecked = showTechnical;
    }

    // the Abandon question asked from Watch is asked here (AbandonConfirm(from: "watch"))
    async void MaybeAskAbandon()
    {
        if (m.AbandonAsk is not AbandonAsk a || a.From != "watch" || dialog != null || Content.XamlRoot == null || !AppWindow.IsVisible) return;
        var name = m.TurtleName;
        dialog = new ContentDialog
        {
            XamlRoot = Content.XamlRoot,
            Title = "Abandon this task?",
            Content = new TextBlock
            {
                Text = $"\"{Presenter.OneLine(a.Asked, 120)}\"\n\n{name} stops it now and will not go back to it, even after a restart. You can bring it back with Resume.",
                TextWrapping = TextWrapping.Wrap,
            },
            PrimaryButtonText = "Abandon Task",
            CloseButtonText = "Cancel",
            DefaultButton = ContentDialogButton.Close,
        };
        AutomationProperties.SetAutomationId(dialog, "abandon-dialog");
        AutomationProperties.SetName(dialog, "Abandon this task?");
        var r = await dialog.ShowAsync();
        dialog = null;
        if (r == ContentDialogResult.Primary) await m.Abandon(a);
        else m.CancelAbandon(a);
    }
}
