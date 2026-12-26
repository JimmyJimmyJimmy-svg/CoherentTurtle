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
    int lastStepCount = -1;
    string lastKey = "";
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
        AppWindow.Closing += (_, a) => { if (!quitting) { a.Cancel = true; AppWindow.Hide(); m.StopLive(); } };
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
        lastKey = "";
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

    void Render()
    {
        var name = m.TurtleName;
        Title = $"Watch {name}";
        var l = m.Live;
        var key = System.Text.Json.JsonSerializer.Serialize(new
        {
            live = l == null ? null : System.Text.Json.JsonSerializer.Serialize(l), m.LiveRead, showTechnical, name,
            rq = m.RunningRequest?.Id, ask = m.AbandonAsk?.From,
        });
        if (key != lastKey)
        {
            lastKey = key;
            Draw(l, name);
        }
        MaybeAskAbandon();
    }

    void Draw(LiveState? l, string name)
    {
        body.Children.Clear();
        if (l?.Running != true)
        {
            body.Children.Add(Text(m.LiveRead ? "Nothing is running right now." : "Reading...", 16, bold: true, id: "watch-title"));
            body.Children.Add(Text($"When {name} starts a task, you can watch it here step by step.", 13, secondary: true));
            return;
        }
        var title = Text(LiveText.Title(l), 16, bold: true, id: "watch-title");
        title.MaxLines = 3;
        title.TextTrimming = TextTrimming.CharacterEllipsis;
        if ((l.Activity?.Task ?? l.Request) is string full) ToolTipService.SetToolTip(title, full);
        body.Children.Add(title);
        foreach (var item in (l.Activity?.Items ?? new()).Where(x => !string.IsNullOrEmpty(x)))
            body.Children.Add(Text("• " + item, 12, secondary: true));
        body.Children.Add(Text(LiveText.Meta(l), 12, secondary: true, id: "watch-meta"));
        if (LiveText.ContextLine(l) is string ctx) body.Children.Add(Text(ctx, 12, secondary: true, id: "watch-context"));
        var act = LiveText.Activity(l, name);
        if (act.Stalled)
        {
            var row = new StackPanel { Orientation = Orientation.Horizontal, Spacing = 6 };
            row.Children.Add(new FontIcon { Glyph = "", FontSize = 14, Foreground = Res("SystemFillColorCautionBrush") });
            var t = Text(act.Text, 13, id: "watch-stalled");
            t.MaxWidth = 420;
            row.Children.Add(t);
            body.Children.Add(row);
        }
        else if (l.LastActivitySec == null) body.Children.Add(Text(act.Text, 13, secondary: true, id: "watch-activity"));

        if (l.Kind == "image")
        {
            if (l.Progress is { Steps: > 0 } p)
            {
                body.Children.Add(Text("Making the picture...", 13));
                var bar = new ProgressBar { Maximum = p.Steps, Value = p.Step };
                AutomationProperties.SetName(bar, "Making the picture");
                body.Children.Add(bar);
            }
            else body.Children.Add(Text("Getting the picture model ready...", 13, secondary: true));
            body.Children.Add(Text("This can take a few minutes.", 12, secondary: true));
        }
        else
        {
            if (l.Model is LiveState.ModelActivity a) ModelActivity(a);
            if (l.Preparing != true) Steps(l, name);
        }

        var buttons = new StackPanel { Orientation = Orientation.Horizontal, Spacing = 8, HorizontalAlignment = HorizontalAlignment.Right, Margin = new Thickness(0, 6, 0, 0) };
        if (m.RunningRequest is { } rq)
            buttons.Children.Add(Btn("Abandon Task", "watch-abandon", () => m.AskAbandon(rq, "watch"),
                $"Stop this task for good: {name} will not go back to it"));
        buttons.Children.Add(Btn("Stop Task", "watch-stop", async () => await m.StopTask()));
        body.Children.Add(buttons);
    }

    void ModelActivity(LiveState.ModelActivity a)
    {
        if (LiveText.ModelLine(a) is { } line)
        {
            if (line.Progress is double p)
            {
                body.Children.Add(Text(line.Text, 13, id: "watch-model"));
                var bar = new ProgressBar { Maximum = 1, Value = p };
                AutomationProperties.SetName(bar, line.Text);
                body.Children.Add(bar);
            }
            else
            {
                var row = new StackPanel { Orientation = Orientation.Horizontal, Spacing = 6 };
                row.Children.Add(new ProgressRing { IsActive = true, Width = 14, Height = 14 });
                row.Children.Add(Text(line.Text, 13, id: "watch-model"));
                body.Children.Add(row);
            }
        }
        if (a.Detail is string d && a.Phase == "loading") body.Children.Add(Text(d, 12, secondary: true));
        if (!string.IsNullOrEmpty(a.Text) && a.Phase is "thinking" or "writing")
        {
            var t = new TextBlock
            {
                Text = LiveText.Tail(a.Text), FontFamily = new FontFamily("Cascadia Mono, Consolas"), FontSize = 11,
                TextWrapping = TextWrapping.Wrap, MaxLines = 6, TextTrimming = TextTrimming.CharacterEllipsis,
                Foreground = Res("TextFillColorSecondaryBrush"), FontStyle = a.Thinking == true ? Windows.UI.Text.FontStyle.Italic : Windows.UI.Text.FontStyle.Normal,
            };
            AutomationProperties.SetName(t, a.Thinking == true ? "What the model is thinking" : "What the model is writing");
            AutomationProperties.SetAutomationId(t, "watch-model-text");
            body.Children.Add(new Border { Child = t, Padding = new Thickness(8), CornerRadius = new CornerRadius(6), Background = Res("SubtleFillColorSecondaryBrush") });
        }
        if (a.SlowWhy is string w) body.Children.Add(Text(w, 12, secondary: true));
    }

    void Steps(LiveState l, string name)
    {
        var (shown, hidden) = LiveText.Steps(l.Events, showTechnical);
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
        if (stepsScroll.Content is UIElement) stepsScroll.Content = null;
        stepsScroll.Content = list;
        body.Children.Add(stepsScroll);
        // the newest step in sight when one arrives (ScrollViewReader on the Mac); reading is not interrupted otherwise
        if (shown.Count != lastStepCount)
        {
            lastStepCount = shown.Count;
            DispatcherQueue.TryEnqueue(() => stepsScroll.ChangeView(null, stepsScroll.ScrollableHeight, null, true));
        }
        if (hidden > 0)
        {
            technical.Content = showTechnical ? "Show Technical Steps" : $"Show Technical Steps ({hidden})";
            AutomationProperties.SetName(technical, "Show Technical Steps");
            technical.IsChecked = showTechnical;
            if (technical.Parent is Panel old) old.Children.Remove(technical);
            body.Children.Add(technical);
        }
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
        else m.CancelAbandon();
    }
}
