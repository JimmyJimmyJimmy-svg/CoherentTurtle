using System.Diagnostics;
using Microsoft.UI;
using Microsoft.UI.Input;
using Microsoft.UI.Text;
using Microsoft.UI.Windowing;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Automation;
using Microsoft.UI.Xaml.Automation.Peers;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Controls.Primitives;
using Microsoft.UI.Xaml.Input;
using Microsoft.UI.Xaml.Media;
using Microsoft.UI.Xaml.Media.Imaging;
using Microsoft.UI.Xaml.Shapes;
using TurtleCore;
using Windows.Graphics;
using Windows.System;
using Windows.UI.Core;

namespace CoherentTurtle;

/// THE Turtle window (the Mac 0.2.0 PanelView, one surface): what a click on the tray turtle shows, and what every
/// other opening shows. Top to bottom: the turtle's name and mood; the mesh; one safety line only when the checks
/// stopped or found something (owner 2026-12-27: Snapshots and Safety live in Settings); the Show switch
/// (Now · Loops · Artifacts); on Now the task box (Repeat, Send), the status card (Watch, Stop Task, Abandon), the
/// decisions waiting, what you asked and recent results; then Pause, Folder and More. Every control has a name a
/// screen reader says and an AutomationId the UI check finds it by (win/UiCheck).
internal sealed partial class TurtleWindow : Window
{
    const double Width = 400;
    readonly AppModel m;
    readonly string assets;
    readonly IntPtr hwnd;
    readonly StackPanel body = new() { Spacing = 12, Padding = new Thickness(16) };
    readonly ScrollViewer scroll = new();
    // kept between redraws (focus and typing survive a poll)
    readonly TextBox taskBox = new();
    readonly Button send = new();
    readonly Button repeat = new();
    readonly SelectorBar tabs = new();
    readonly SelectorBarItem tabNow = new() { Text = "Now" };
    readonly SelectorBarItem tabLoops = new() { Text = "Loops" };
    readonly SelectorBarItem tabArtifacts = new() { Text = "Artifacts" };
    readonly InfoBar notYet = new() { Severity = InfoBarSeverity.Informational, IsClosable = true };
    readonly StackPanel dynamicTop = new() { Spacing = 12 };
    readonly StackPanel nowParts = new() { Spacing = 12 };
    readonly StackPanel placeParts = new() { Spacing = 12 };
    // what placeParts shows: a part rebuilt on each redraw, and the loop form, which stays in the tree for good (only
    // shown or hidden): moving a ComboBox/TimePicker to a new parent on every redraw lost the caret and focus (review
    // W6b-1 M3) and left the window unanswering after a Save (UI check run 51969539961)
    readonly StackPanel placeDynamic = new() { Spacing = 12 };
    readonly GroupGrid loopEditorCard = new();
    readonly TextBlock loopEditorTitle = new() { FontSize = 15, FontWeight = FontWeights.SemiBold };
    readonly TextBlock loopEditorPrompt = new() { FontSize = 12, TextWrapping = TextWrapping.Wrap };
    readonly TextBlock loopEditorNote = new() { FontSize = 12, TextWrapping = TextWrapping.Wrap };
    readonly ProgressRing loopSavingRing = new() { IsActive = true, Width = 14, Height = 14 };
    // the Artifacts header (the All / Mine / Shared with me menu, Add a file...): stays in the tree like the loop form
    readonly GroupStack artifactsHead = new() { Spacing = 8 };
    readonly DropDownButton artifactFilter = new();
    readonly TextBlock artifactFilterText = new() { FontSize = 12 };
    readonly List<RadioMenuFlyoutItem> artifactFilterItems = new();
    readonly Button addArtifact = new();
    readonly Grid footer = new() { ColumnSpacing = 14 };
    readonly StackPanel headerText = new() { Spacing = 1, VerticalAlignment = VerticalAlignment.Center };
    readonly GroupGrid moodPill = new();
    GroupStack nowAll = new();
    readonly TextBlock flash = new() { TextWrapping = TextWrapping.Wrap, FontSize = 12 };
    readonly TextBlock error = new() { TextWrapping = TextWrapping.Wrap, FontSize = 12 };
    readonly HashSet<string> openDetails = new();
    readonly HashSet<string> confirmDelete = new();
    // the New/Edit Loop form: built once, so typing and focus survive a redraw (bound to m.LoopDraft)
    readonly TextBox loopTask = new() { AcceptsReturn = true, TextWrapping = TextWrapping.Wrap, MinHeight = 56, MaxHeight = 110 };
    readonly TextBox loopName = new() { PlaceholderText = "Name (optional)" };
    readonly ComboBox loopRepeat = new() { MinWidth = 220 };
    readonly TimePicker loopTime = new() { MinuteIncrement = 1 };
    readonly CheckBox loopNotify = new() { Content = "Tell me when each run is done" };
    readonly Button loopSave = new();
    LoopDraft? shownDraft;
    bool fillingDraft;
    bool settingTab;
    bool quitting;
    DateTime lastDeactivated = DateTime.MinValue;
    ContentDialog? abandonDialog;
    string lastKey = "";

    public Func<Native.RECT?>? TrayRect { get; set; }

    public TurtleWindow(AppModel model, string assets)
    {
        m = model;
        this.assets = assets;
        hwnd = WinRT.Interop.WindowNative.GetWindowHandle(this);
        Title = m.TurtleName;
        SystemBackdrop = new MicaBackdrop();
        var ico = System.IO.Path.Combine(assets, "turtle.ico");
        if (File.Exists(ico)) AppWindow.SetIcon(ico);
        if (AppWindow.Presenter is OverlappedPresenter p) { p.IsMaximizable = false; p.IsResizable = true; }
        AppWindow.Closing += (_, a) => { if (!quitting) { a.Cancel = true; AppWindow.Hide(); } };
        AppWindow.Changed += (w, a) =>
        {
            if (!a.DidVisibilityChange) return;
            m.WindowShown = AppWindow.IsVisible;
            if (m.WindowShown) _ = m.LoadMesh();                // the Mesh button's count is current when seen
            if (m.WindowShown) _ = m.ReadOwnBrowser();          // your own browser's bar and questions (W8)
            if (m.WindowShown && m.Tab == PanelTab.Loops && m.LoopDraft == null) _ = m.LoadLoops();     // read on show, as tabOpened
            if (m.WindowShown && m.Tab == PanelTab.Artifacts) _ = m.LoadArtifacts();
        };
        Activated += (_, a) => { if (a.WindowActivationState == WindowActivationState.Deactivated) lastDeactivated = DateTime.UtcNow; };

        BuildStatic();
        BuildLoopEditor();
        BuildArtifactsHead();
        scroll.Content = body;
        AutomationProperties.SetAutomationId(scroll, "window-scroll");      // the UI check measures what is in view
        // Pause, Folder and More stay at the bottom, outside the scrolling part (always reachable)
        var root = new GroupGrid();
        AutomationProperties.SetAutomationId(root, "turtle-window");
        root.RowDefinitions.Add(new RowDefinition { Height = new GridLength(1, GridUnitType.Star) });
        root.RowDefinitions.Add(new RowDefinition { Height = GridLength.Auto });
        root.Children.Add(scroll);
        var bottom = new StackPanel { Padding = new Thickness(16, 0, 16, 10), Spacing = 8 };
        // notices (a refusal, a place not on Windows yet) show here, by the footer: always in sight, whatever part of
        // the window was scrolled to, and nothing above the person's next click moves (UI check run 51962160361)
        bottom.Children.Add(notYet);
        bottom.Children.Add(new Border { Height = 1, Background = Res("DividerStrokeColorDefaultBrush") });
        bottom.Children.Add(footer);
        Grid.SetRow(bottom, 1);
        root.Children.Add(bottom);
        Content = root;
        m.Changed += () => DispatcherQueue.TryEnqueue(Render);
        m.StoryRequested += t => DispatcherQueue.TryEnqueue(() => OnStoryRequested(t));     // What happened (W025)
        m.NotYet += s => DispatcherQueue.TryEnqueue(() => { Announce(s, false); notYet.Message = s; notYet.IsOpen = true; notYet.Visibility = Visibility.Visible; FitSize(); });
        Render();
        if (m.Preview) _ = m.LoadMesh();                    // sample mode has no poll: the sample's mesh is read once
    }

    static readonly System.Text.Json.JsonSerializerOptions ShareJson = new() { IncludeFields = true };

    /// Says a short result to a screen reader (UI Automation notification): "Sent.", an error, a not-yet note.
    void Announce(string text, bool important)
    {
        if (Content is not UIElement root) return;
        var peer = FrameworkElementAutomationPeer.FromElement(root) ?? FrameworkElementAutomationPeer.CreatePeerForElement(root);
        peer?.RaiseNotificationEvent(AutomationNotificationKind.ActionCompleted,
            important ? AutomationNotificationProcessing.ImportantMostRecent : AutomationNotificationProcessing.MostRecent,
            text, "turtle-" + (important ? "error" : "notice"));
    }

    // ---------- showing, hiding, placing

    bool Shown => AppWindow.IsVisible;

    /// A click on the tray turtle: show the window next to it; a second click while it is in front hides it. (The click
    /// itself makes the taskbar the foreground window, so "in front" = it was the foreground window just before.)
    public void ToggleFromTray()
    {
        bool front = Native.GetForegroundWindow() == hwnd || (DateTime.UtcNow - lastDeactivated).TotalMilliseconds < 600;
        if (Shown && front) { AppWindow.Hide(); return; }
        ShowPanel(nearTray: true);
    }

    public void ShowPanel() => ShowPanel(nearTray: !Shown);

    void ShowPanel(bool nearTray)
    {
        Render();
        FitSize();
        if (nearTray) PlaceNearTray();
        AppWindow.Show();
        Activate();
        Native.SetForegroundWindow(hwnd);
        if (m.AbandonAsk != null) MaybeAskAbandon();
    }

    public void CloseForQuit()
    {
        quitting = true;
        watch?.CloseForQuit();
        Close();
    }

    WatchWindow? watch;

    /// Watch: the running task step by step, in its own window (the Mac's live window).
    void ShowWatch()
    {
        watch ??= new WatchWindow(m, assets);
        watch.ShowNear(AppWindow.Position, AppWindow.Size);
    }

    double Scale => (Content as FrameworkElement)?.XamlRoot?.RasterizationScale ?? Native.GetDpiForSystem() / 96.0;

    /// Width fixed, height to the content (as the Mac window sizes to its content), never taller than the screen.
    void FitSize()
    {
        body.Measure(new Windows.Foundation.Size(Width, double.PositiveInfinity));
        footer.Measure(new Windows.Foundation.Size(Width - 32, double.PositiveInfinity));
        var s = Scale;
        var work = WorkArea(null);
        int maxH = work.HasValue ? (int)((work.Value.Bottom - work.Value.Top) * 0.92) : 900;
        int h = Math.Min(maxH, (int)Math.Ceiling((body.DesiredSize.Height + footer.DesiredSize.Height + 60) * s));
        AppWindow.ResizeClient(new SizeInt32((int)Math.Ceiling(Width * s), Math.Max(200, h)));
    }

    static Native.RECT? WorkArea(Native.RECT? near)
    {
        var pt = near.HasValue ? new Native.POINT { X = (near.Value.Left + near.Value.Right) / 2, Y = (near.Value.Top + near.Value.Bottom) / 2 }
                               : new Native.POINT();
        if (!near.HasValue) Native.GetCursorPos(out pt);
        var mon = Native.MonitorFromPoint(pt, Native.MONITOR_DEFAULTTONEAREST);
        var mi = new Native.MONITORINFO { cbSize = System.Runtime.InteropServices.Marshal.SizeOf<Native.MONITORINFO>() };
        return Native.GetMonitorInfo(mon, ref mi) ? mi.rcWork : null;
    }

    /// Next to the tray turtle: above it when the taskbar is at the bottom (below it at the top, beside it at a side),
    /// centred on the icon, inside the screen. Without the icon's place (in the overflow) the corner by the clock.
    void PlaceNearTray()
    {
        var icon = TrayRect?.Invoke();
        var work = WorkArea(icon);
        if (work is not Native.RECT wa) return;
        var size = AppWindow.Size;
        const int gap = 8;
        int x, y;
        if (icon is Native.RECT r)
        {
            int cx = (r.Left + r.Right) / 2;
            if (r.Top >= wa.Bottom - 2) { x = cx - size.Width / 2; y = wa.Bottom - size.Height - gap; }
            else if (r.Bottom <= wa.Top + 2) { x = cx - size.Width / 2; y = wa.Top + gap; }
            else if (r.Left >= wa.Right - 2) { x = wa.Right - size.Width - gap; y = r.Top; }
            else { x = wa.Left + gap; y = r.Top; }
        }
        else { x = wa.Right - size.Width - gap; y = wa.Bottom - size.Height - gap; }
        x = Math.Max(wa.Left + gap, Math.Min(x, wa.Right - size.Width - gap));
        y = Math.Max(wa.Top, Math.Min(y, wa.Bottom - size.Height));
        AppWindow.Move(new PointInt32(x, y));
    }

    // ---------- building blocks

    /// A theme brush by its WinUI name; a plain grey if this Windows App SDK lacks it (never a crash).
    static Brush Res(string key) =>
        Application.Current.Resources.TryGetValue(key, out var v) && v is Brush b ? b : new SolidColorBrush(Colors.Gray);

    static TextBlock Text(string s, double size = 14, bool secondary = false, bool bold = false, int maxLines = 0, string? id = null)
    {
        var t = new TextBlock { Text = s, FontSize = size, TextWrapping = TextWrapping.Wrap, IsTextSelectionEnabled = false };
        if (secondary) t.Foreground = Res("TextFillColorSecondaryBrush");
        if (bold) t.FontWeight = FontWeights.SemiBold;
        if (maxLines > 0) { t.MaxLines = maxLines; t.TextTrimming = TextTrimming.CharacterEllipsis; }
        if (id != null) AutomationProperties.SetAutomationId(t, id);
        return t;
    }

    static TextBlock Caption(string s) => Text(s.ToUpperInvariant(), 11, secondary: true, bold: true);

    static Button Btn(string label, string id, Action onClick, bool accent = false, string? help = null, bool small = true)
    {
        var b = new Button { Content = label };
        if (small) { b.Padding = new Thickness(10, 3, 10, 4); b.FontSize = 12; }
        if (accent) b.Style = (Style)Application.Current.Resources["AccentButtonStyle"];
        AutomationProperties.SetAutomationId(b, id);
        AutomationProperties.SetName(b, label);
        if (help != null) ToolTipService.SetToolTip(b, help);
        b.Click += (_, _) => onClick();
        return b;
    }

    static Button IconBtn(string glyph, string name, string id, Action onClick, string? help = null)
    {
        var b = new Button
        {
            Content = new FontIcon { Glyph = glyph, FontSize = 14 },
            Padding = new Thickness(6, 4, 6, 4),
            Background = new SolidColorBrush(Colors.Transparent),
            BorderThickness = new Thickness(0),
        };
        AutomationProperties.SetName(b, name);
        AutomationProperties.SetAutomationId(b, id);
        ToolTipService.SetToolTip(b, help ?? name);
        b.Click += (_, _) => onClick();
        return b;
    }

    static GroupGrid Card(UIElement content, string? tint = null, string? id = null)
    {
        var b = new GroupGrid
        {
            Padding = new Thickness(12),
            CornerRadius = new CornerRadius(8),
            BorderThickness = new Thickness(1),
            Background = Res("CardBackgroundFillColorDefaultBrush"),
            BorderBrush = tint != null ? Res(tint) : Res("CardStrokeColorDefaultBrush"),
        };
        b.Children.Add(content);
        if (id != null) AutomationProperties.SetAutomationId(b, id);
        return b;
    }

    static GroupStack Stack(double spacing = 6, params UIElement[] items)
    {
        var s = new GroupStack { Spacing = spacing };
        foreach (var i in items) s.Children.Add(i);
        return s;
    }

    static StackPanel Row(double spacing = 8, params UIElement[] items)
    {
        var s = new StackPanel { Orientation = Orientation.Horizontal, Spacing = spacing };
        foreach (var i in items) s.Children.Add(i);
        return s;
    }

    // ---------- the parts that stay (built once)

    void BuildStatic()
    {
        // header: the turtle, its name, the mood pill
        var header = new Grid();
        header.ColumnDefinitions.Add(new ColumnDefinition { Width = GridLength.Auto });
        header.ColumnDefinitions.Add(new ColumnDefinition { Width = new GridLength(1, GridUnitType.Star) });
        header.ColumnDefinitions.Add(new ColumnDefinition { Width = GridLength.Auto });
        var img = new Image { Width = 30, Height = 30, Margin = new Thickness(0, 0, 10, 0) };
        var png = System.IO.Path.Combine(assets, "turtle.png");
        if (File.Exists(png)) img.Source = new BitmapImage(new Uri(png));
        AutomationProperties.SetAccessibilityView(img, AccessibilityView.Raw);
        header.Children.Add(img);
        Grid.SetColumn(headerText, 1);
        header.Children.Add(headerText);
        Grid.SetColumn(moodPill, 2);
        moodPill.VerticalAlignment = VerticalAlignment.Center;
        header.Children.Add(moodPill);
        body.Children.Add(header);
        BuildMesh();                                       // the Mesh button (TurtleWindow.Mesh.cs), built once

        body.Children.Add(dynamicTop);
        AutomationProperties.SetAutomationId(notYet, "not-yet");
        notYet.Visibility = Visibility.Collapsed;          // takes no room until it has something to say
        notYet.Closed += (_, _) => { notYet.Visibility = Visibility.Collapsed; FitSize(); };

        // Now · Loops · Artifacts
        tabs.Items.Add(tabNow);
        tabs.Items.Add(tabLoops);
        tabs.Items.Add(tabArtifacts);
        AutomationProperties.SetName(tabs, "Show");
        AutomationProperties.SetAutomationId(tabs, "tabs");
        AutomationProperties.SetAutomationId(tabNow, "tab-now");
        AutomationProperties.SetAutomationId(tabLoops, "tab-loops");
        AutomationProperties.SetAutomationId(tabArtifacts, "tab-artifacts");
        tabs.SelectionChanged += (_, _) =>
        {
            if (settingTab) return;
            var t = tabs.SelectedItem == tabLoops ? PanelTab.Loops : tabs.SelectedItem == tabArtifacts ? PanelTab.Artifacts : PanelTab.Now;
            m.SetTab(t);
        };
        body.Children.Add(tabs);

        // the task box: Return sends, Shift+Return is a new line
        taskBox.AcceptsReturn = true;
        taskBox.TextWrapping = TextWrapping.Wrap;
        taskBox.MaxHeight = 120;
        AutomationProperties.SetAutomationId(taskBox, "task-box");
        taskBox.TextChanged += (_, _) => { m.TaskText = taskBox.Text; UpdateTaskButtons(); };
        taskBox.PreviewKeyDown += async (_, e) =>
        {
            if (e.Key != VirtualKey.Enter) return;
            var shift = InputKeyboardSource.GetKeyStateForCurrentThread(VirtualKey.Shift).HasFlag(CoreVirtualKeyStates.Down);
            if (shift) return;
            e.Handled = true;
            await m.Send();
        };
        var flyout = new MenuFlyout();
        foreach (var c in LoopWords.All)
        {
            var it = new MenuFlyoutItem { Text = LoopWords.Title(c) };
            AutomationProperties.SetAutomationId(it, "repeat-" + c.ToString().ToLowerInvariant());
            it.Click += async (_, _) => await m.RepeatTask(c);
            flyout.Items.Add(it);
        }
        repeat.Content = new FontIcon { Glyph = "", FontSize = 16 };
        repeat.Flyout = flyout;
        repeat.Padding = new Thickness(8, 6, 8, 6);
        AutomationProperties.SetName(repeat, "Repeat...");
        AutomationProperties.SetAutomationId(repeat, "repeat");
        ToolTipService.SetToolTip(repeat, "Repeat... Do this task again on a schedule");
        send.Content = new FontIcon { Glyph = "", FontSize = 16 };
        send.Style = (Style)Application.Current.Resources["AccentButtonStyle"];
        send.Padding = new Thickness(10, 6, 10, 6);
        AutomationProperties.SetName(send, "Send");
        AutomationProperties.SetAutomationId(send, "send");
        ToolTipService.SetToolTip(send, "Send (Enter)");
        send.Click += async (_, _) => await m.Send();
        var boxRow = new Grid { ColumnSpacing = 8 };
        boxRow.ColumnDefinitions.Add(new ColumnDefinition { Width = new GridLength(1, GridUnitType.Star) });
        boxRow.ColumnDefinitions.Add(new ColumnDefinition { Width = GridLength.Auto });
        boxRow.ColumnDefinitions.Add(new ColumnDefinition { Width = GridLength.Auto });
        boxRow.Children.Add(taskBox);
        Grid.SetColumn(repeat, 1);
        repeat.VerticalAlignment = VerticalAlignment.Bottom;
        boxRow.Children.Add(repeat);
        Grid.SetColumn(send, 2);
        send.VerticalAlignment = VerticalAlignment.Bottom;
        boxRow.Children.Add(send);
        flash.Foreground = Res("TextFillColorSecondaryBrush");
        error.Foreground = Res("SystemFillColorCriticalBrush");
        AutomationProperties.SetAutomationId(flash, "flash");
        AutomationProperties.SetLiveSetting(flash, AutomationLiveSetting.Polite);
        AutomationProperties.SetLiveSetting(error, AutomationLiveSetting.Assertive);
        AutomationProperties.SetAutomationId(error, "error");
        var taskPart = Stack(6, boxRow, flash, error);
        AutomationProperties.SetAutomationId(taskPart, "task-part");
        nowAll = Stack(12, taskPart, nowParts);
        AutomationProperties.SetAutomationId(nowAll, "now-place");
        body.Children.Add(nowAll);
        placeParts.Children.Add(artifactsHead);
        placeParts.Children.Add(placeDynamic);
        placeParts.Children.Add(loopEditorCard);
        body.Children.Add(placeParts);
    }

    void UpdateTaskButtons()
    {
        bool can = m.TaskText.Trim().Length > 0 && m.Busy == null;
        send.IsEnabled = can;
        repeat.IsEnabled = can;
    }

    // ---------- drawing the parts that change

    void Render()
    {
        var name = m.TurtleName;
        Title = name;
        taskBox.PlaceholderText = Presenter.TaskPrompt(name);
        AutomationProperties.SetName(taskBox, Presenter.TaskPrompt(name));
        if (taskBox.Text != m.TaskText) taskBox.Text = m.TaskText;
        UpdateTaskButtons();
        if ((m.Flash ?? "") != flash.Text && m.Flash != null) Announce(m.Flash, false);
        if ((m.Error ?? "") != error.Text && m.Error != null) Announce(m.Error, true);
        flash.Text = m.Flash ?? "";
        flash.Visibility = m.Flash != null ? Visibility.Visible : Visibility.Collapsed;
        RenderMesh();
        error.Text = m.Error ?? "";
        error.Visibility = m.Error != null ? Visibility.Visible : Visibility.Collapsed;

        // the rest is redrawn only when something it shows changed (a poll every 5 s must not flicker or lose hover)
        var key = System.Text.Json.JsonSerializer.Serialize(new
        {
            s = m.State == null ? "" : System.Text.Json.JsonSerializer.Serialize(m.State),
            m.Error, m.Busy, m.SendFailed, m.PendingTask, tab = m.Tab.ToString(),
            health = m.WindowSafetyHealth().ToString(), m.SafetyBusy, m.SafetyNote, m.SafetyNoteIsError, m.SafetyNoteFromCheck,
            open = string.Join(",", openDetails), seen = m.Config.ArtifactsSeen,
            loops = m.Loops == null ? null : System.Text.Json.JsonSerializer.Serialize(m.Loops), m.LoopsNote,
            busyLoops = string.Join(",", m.LoopsBusy), draft = m.LoopDraft == null ? 0 : m.LoopDraft.GetHashCode(), m.LoopSaving,
            m.Flash, del = string.Join(",", confirmDelete),
            arts = m.Artifacts == null ? null : System.Text.Json.JsonSerializer.Serialize(m.Artifacts),
            m.ArtifactsNote, filter = m.ArtifactFilter.ToString(), m.ArtifactsMore, m.ArtifactAdding, m.ArtifactsWanted,
            shares = m.Shares == null ? null : System.Text.Json.JsonSerializer.Serialize(m.Shares, ShareJson), m.ArtifactsFlash,
            shareBusy = string.Join(",", shareBusy),
            minute = DateTime.UtcNow.ToString("yyyyMMddHHmm"),       // "12 min ago" moves on (review m14)
            own = m.OwnBrowserNow?.Key(), m.OwnBrowserNote, m.OwnBrowserBusy, ownMore = string.Join(",", ownMore),
        });
        if (key != lastKey)
        {
            lastKey = key;
            // the control with the keyboard focus is rebuilt below: give the focus back to its successor (same
            // AutomationId), so a keyboard or screen-reader user does not lose their place (review W6b-1 M3)
            var focused = Content?.XamlRoot is XamlRoot xr ? FocusManager.GetFocusedElement(xr) as FrameworkElement : null;
            var focusId = focused != null ? AutomationProperties.GetAutomationId(focused) : null;
            RenderHeader(name);
            RenderTop();
            RenderTabs();
            RenderNow(name);
            RenderPlace(name);
            RenderFooter(name);
            if (Shown) FitSize();
            if (!string.IsNullOrEmpty(focusId) && focused != null) RestoreFocus(focused, focusId);
        }
        else if (pendingFocus != null) RestoreFocus(null, pendingFocus.Value.Id, pendingFocus.Value.State);
        if (storyDialog != null) RenderStory();
        MaybeAskAbandon();
    }

    (string Id, FocusState State)? pendingFocus;
    static readonly HashSet<string> FormIds = new() { "loop-task", "loop-name", "loop-repeat", "loop-time", "loop-notify", "loop-save", "loop-cancel" };

    /// Gives the focus back after a redraw (review W6b-1 M3, r2 N1/N2): to the rebuilt control with the same id; to New
    /// Loop when the form closed; to Cancel when a delete question opened; a control that is off for a moment (Run
    /// Now while it runs) gets it back when it is on again. The way it had focus (mouse or keyboard) is kept.
    void RestoreFocus(FrameworkElement? old, string id, FocusState state = FocusState.Programmatic)
    {
        if (old is Control oc) state = oc.FocusState == FocusState.Unfocused ? FocusState.Programmatic : oc.FocusState;
        DispatcherQueue.TryEnqueue(Microsoft.UI.Dispatching.DispatcherQueuePriority.Low, () =>
        {
            if (old != null && old.XamlRoot != null && IsInTree(old) && ShownChain(old) && old is Control { IsEnabled: true }) { pendingFocus = null; return; }
            var target = id;
            if (FormIds.Contains(id) && loopEditorCard.Visibility != Visibility.Visible) target = "new-loop";
            else if (id.StartsWith("loop-delete-", StringComparison.Ordinal) && !id.StartsWith("loop-delete-cancel-", StringComparison.Ordinal)
                     && !id.StartsWith("loop-delete-yes-", StringComparison.Ordinal) && FindId(body, "loop-delete-cancel-" + id["loop-delete-".Length..]) != null)
                target = "loop-delete-cancel-" + id["loop-delete-".Length..];
            var c = (FindId(body, target) ?? FindId(footer, target)) as Control;
            if (c is { IsEnabled: true }) { c.Focus(state); pendingFocus = null; }
            else pendingFocus = c != null ? (target, state) : null;        // off for a moment: try again on the next redraw
        });
    }

    bool ShownChain(FrameworkElement e)
    {
        for (DependencyObject? p = e; p != null; p = VisualTreeHelper.GetParent(p))
            if (p is UIElement u && u.Visibility != Visibility.Visible) return false;
        return true;
    }

    bool IsInTree(DependencyObject d)
    {
        for (var p = d; p != null; p = VisualTreeHelper.GetParent(p)) if (ReferenceEquals(p, Content)) return true;
        return false;
    }

    static FrameworkElement? FindId(DependencyObject root, string id)
    {
        if (root is UIElement u && u.Visibility != Visibility.Visible) return null;          // hidden parts are not searched
        if (root is FrameworkElement f && AutomationProperties.GetAutomationId(f) == id) return f;
        int n = VisualTreeHelper.GetChildrenCount(root);
        for (int i = 0; i < n; i++)
            if (FindId(VisualTreeHelper.GetChild(root, i), id) is FrameworkElement x) return x;
        return null;
    }

    void RenderHeader(string name)
    {
        headerText.Children.Clear();
        headerText.Children.Add(Text(name, 15, bold: true, id: "turtle-name"));
        if (m.State?.Name is string n && n != "Turtle" && n != name) headerText.Children.Add(Text(n, 12, secondary: true));
        var mood = m.Mood;
        var paused = m.State?.Paused == true;
        var word = Presenter.Pill(mood, paused);
        var dot = new Ellipse
        {
            Width = 7, Height = 7, VerticalAlignment = VerticalAlignment.Center,
            Fill = Res(mood switch
            {
                Mood.Working => "SystemFillColorSuccessBrush",
                Mood.Waiting or Mood.NeedsYou => "SystemFillColorCautionBrush",
                Mood.Problem => "SystemFillColorCriticalBrush",
                _ => "TextFillColorTertiaryBrush",
            }),
        };
        moodPill.Children.Clear();
        moodPill.Children.Add(Row(5, dot, Text(word, 12, secondary: true)));
        moodPill.Padding = new Thickness(8, 3, 8, 3);
        moodPill.CornerRadius = new CornerRadius(10);
        moodPill.Background = Res("SubtleFillColorSecondaryBrush");
        AutomationProperties.SetName(moodPill, word);
        AutomationProperties.SetAutomationId(moodPill, "mood");
    }

    void RenderTop()
    {
        // the Mesh button is built once above this part (TurtleWindow.Mesh.cs); here only the safety line
        dynamicTop.Children.Clear();
        if (RenderOwnBrowserBar() is UIElement ob) dynamicTop.Children.Add(ob);     // W8, TurtleWindow.OwnBrowser.cs (Mac order)
        if (RenderSafetyLine() is UIElement line) dynamicTop.Children.Add(line);
    }

    /// Safety in this window (owner 2026-12-27; Mac SafetyAlertLine): nothing while all is fine. When the checks
    /// stopped (or cannot be read): one sentence and Run Checks Now. When they found something: one sentence (how many,
    /// and the most serious) and Open, which opens Settings at Safety, where every alert and its actions are.
    UIElement? RenderSafetyLine()
    {
        var health = m.WindowSafetyHealth();
        var alert = Presenter.SafetyAlertLine(m.State?.SafetyInfo);
        bool stopped = health is SafetyHealth.Late or SafetyHealth.Unreadable;
        if (!stopped && alert == null) return null;
        var box = Stack(6);
        AutomationProperties.SetAutomationId(box, "safety-line");
        AutomationProperties.SetName(box, "Safety");

        Grid Line(string glyph, string brush, TextBlock words, Button action)
        {
            var g = new Grid { ColumnSpacing = 8 };
            g.ColumnDefinitions.Add(new ColumnDefinition { Width = GridLength.Auto });
            g.ColumnDefinitions.Add(new ColumnDefinition { Width = new GridLength(1, GridUnitType.Star) });
            g.ColumnDefinitions.Add(new ColumnDefinition { Width = GridLength.Auto });
            var icon = new FontIcon { Glyph = glyph, FontSize = 14, Foreground = Res(brush), VerticalAlignment = VerticalAlignment.Center };
            AutomationProperties.SetAccessibilityView(icon, AccessibilityView.Raw);
            g.Children.Add(icon);
            words.VerticalAlignment = VerticalAlignment.Center;
            Grid.SetColumn(words, 1);
            g.Children.Add(words);
            action.VerticalAlignment = VerticalAlignment.Center;
            Grid.SetColumn(action, 2);
            g.Children.Add(action);
            return g;
        }

        if (stopped)
        {
            var said = Text(health == SafetyHealth.Late ? SafetyWords.Stopped : SafetyWords.Unreadable, 13, id: "safety-line-stopped");
            var run = Btn(SafetyWords.RunNow, "safety-line-run", async () => await m.RunSafetyChecks(), help: SafetyWords.Help);
            run.IsEnabled = m.SafetyBusy == null;
            box.Children.Add(Line("\uE7BA", "SystemFillColorCriticalBrush", said, run));
            // what Run Checks Now did (it ran but the checks still look stopped, or it failed: red); notes from the
            // actions in Settings stay there
            if (m.SafetyNoteFromCheck && m.SafetyNote is string note && m.SafetyBusy == null)
            {
                var t = Text(note, 12, secondary: !m.SafetyNoteIsError, id: "safety-line-note");
                if (m.SafetyNoteIsError) t.Foreground = Res("SystemFillColorCriticalBrush");
                AutomationProperties.SetLiveSetting(t, AutomationLiveSetting.Polite);
                box.Children.Add(t);
            }
        }
        if (alert != null)
        {
            var critical = m.State?.SafetyInfo?.HasCritical == true;
            var said = Text(alert, 13, maxLines: 2, id: "safety-alert-text");
            ToolTipService.SetToolTip(said, alert);
            var open = Btn("Open", "safety-alert-open", m.ShowSafety, help: "Settings > Safety: every alert and what you can do about it");
            AutomationProperties.SetName(open, "Open Safety in Settings");
            box.Children.Add(Line("\uEA18", critical ? "SystemFillColorCriticalBrush" : "SystemFillColorCautionBrush", said, open));
        }
        return box;
    }

    void RenderTabs()
    {
        tabs.Visibility = Visibility.Visible;              // (setup hides them while it shows: RenderSetup)
        nowAll.Visibility = m.Tab == PanelTab.Now ? Visibility.Visible : Visibility.Collapsed;
        var n = m.Tab != PanelTab.Artifacts ? m.ArtifactsNew : null;
        tabArtifacts.Text = n is int k ? $"Artifacts ({k})" : "Artifacts";
        AutomationProperties.SetName(tabArtifacts, tabArtifacts.Text);
        settingTab = true;
        tabs.SelectedItem = m.Tab switch { PanelTab.Loops => tabLoops, PanelTab.Artifacts => tabArtifacts, _ => tabNow };
        settingTab = false;
    }

    void RenderNow(string name)
    {
        nowParts.Children.Clear();
        if (m.NeedsSetup) { RenderSetup(); return; }      // first-run setup in place of Now (SetupView.cs)
        var s = m.State;
        // the status card
        if (m.SendFailed)
        {
            nowParts.Children.Add(Card(Text("Your task is still in the box. Press Enter to try again.", 13), "SystemFillColorCautionBrush", "status-card"));
        }
        else if (!m.OnlyDecision)
        {
            var mood = m.Mood;
            var card = Stack(6, Text(Presenter.Headline(s, null), 13, id: "headline"));
            foreach (var item in Presenter.ActivityItems(s)) card.Children.Add(Text("· " + item, 12, secondary: true));
            if (s?.Now is { } now)
            {
                var row = new Grid();
                row.ColumnDefinitions.Add(new ColumnDefinition { Width = new GridLength(1, GridUnitType.Star) });
                row.ColumnDefinitions.Add(new ColumnDefinition { Width = GridLength.Auto });
                if (Presenter.Since(now.Minutes) is string since) row.Children.Add(Text(since, 12, secondary: true));
                var btns = Row(6,
                    Btn("Watch", "watch", ShowWatch,
                        help: $"Watch {name} at work"),
                    Btn("Stop Task", "stop-task", async () => await m.StopTask()));
                if (m.RunningRequest is { } rq)
                    btns.Children.Add(Btn("Abandon", "abandon-running", () => m.AskAbandon(rq),
                        help: $"Stop this task for good: {name} will not go back to it"));
                Grid.SetColumn(btns, 1);
                row.Children.Add(btns);
                card.Children.Add(row);
            }
            else if (mood == Mood.Problem && s?.LoopRunning == false)
            {
                card.Children.Add(Btn($"Start {name}", "start-turtle", () => _ = m.StartTurtle(), accent: true));
            }
            else if (Presenter.EngineIssueOf(s) != null || Presenter.NeedsModel(s?.WaitingOnInfo))
            {
                card.Children.Add(Btn("Choose a Model...", "choose-model", () => OpenSettings(SettingsFocus.ChooseModel), accent: true));
            }
            nowParts.Children.Add(Card(card, mood == Mood.Problem ? "SystemFillColorCriticalBrush" : mood == Mood.Waiting ? "SystemFillColorCautionBrush" : null, "status-card"));
        }
        // approved browser jobs still open, with where each stands (the Mac's ApprovedJobsCard, 0.2.4-test.2: they showed
        // as grey lines under the browser bar and read as queued tasks; a finished one drops off)
        var jobs = OwnBrowser.ApprovedJobs(m.OwnBrowserNow);
        if (jobs.Count > 0)
        {
            var card = Stack(4, Caption("Approved jobs"));
            int i = 0;
            foreach (var l in jobs)
            {
                var icon = new FontIcon { Glyph = "\uE823", FontSize = 13, Foreground = Res("TextFillColorSecondaryBrush"), VerticalAlignment = VerticalAlignment.Top, Margin = new Thickness(0, 2, 0, 0) };
                AutomationProperties.SetAccessibilityView(icon, AccessibilityView.Raw);
                var t = Text(OwnBrowser.Shown(l, 400), 13, id: $"approved-job-{i++}");
                var row = Row(6, icon, t);
                t.MaxWidth = Width - 80;
                card.Children.Add(row);
            }
            nowParts.Children.Add(Card(card, null, "approved-jobs"));
        }
        // decisions waiting for the person
        if (s != null)
            foreach (var d in Presenter.OpenDecisions(s))
            {
                var card = Stack(8, Text($"{name} needs your decision", 12, bold: true), Text(d.Question ?? "", 13));
                var cs = Presenter.Choices(d);
                if (cs.Count == 0)
                    card.Children.Add(Btn("Answer in Advanced...", "answer-advanced", () => _ = m.OpenAdvanced()));
                foreach (var c in cs)
                {
                    var b = Btn(c.Label, "choice-" + c.Id, async () => await m.Decide(d.Path ?? "", d.InputType, c.Id), accent: c.Suggested, small: false);
                    b.HorizontalAlignment = HorizontalAlignment.Stretch;
                    b.HorizontalContentAlignment = HorizontalAlignment.Left;
                    card.Children.Add(b);
                }
                nowParts.Children.Add(Card(card, "SystemFillColorCautionBrush", "decision-card"));
            }
        // what you asked
        var feed = m.Feed;
        if (feed.Count > 0)
        {
            var list = Stack(4, Caption("You asked"));
            AutomationProperties.SetAutomationId(list, "you-asked");
            foreach (var r in feed) list.Children.Add(RequestRow(r, name));
            nowParts.Children.Add(list);
        }
        // recent results (a result of something in "You asked" is shown there, not twice)
        var inFeed = feed.Select(r => r.TurnId).Where(t => t != null).ToHashSet();
        var rs = (s?.Results ?? new()).Where(r => !inFeed.Contains(r.TurnId)).ToList();
        var results = Stack(4);
        AutomationProperties.SetAutomationId(results, "results");
        if (rs.Count == 0)
        {
            if (feed.Count == 0)
            {
                results.Children.Add(Caption("Recent results"));
                results.Children.Add(Text("Finished tasks appear here.", 13, secondary: true));
            }
        }
        else
        {
            results.Children.Add(Caption("Recent results"));
            foreach (var r in rs) results.Children.Add(ResultRow(r, name));
        }
        nowParts.Children.Add(results);
    }

    UIElement StateIcon(string glyph, string brush) =>
        new FontIcon { Glyph = glyph, FontSize = 14, Foreground = Res(brush), Margin = new Thickness(0, 2, 0, 0), VerticalAlignment = VerticalAlignment.Top };

    UIElement RequestRow(AppState.Request r, string name)
    {
        var (glyph, brush) = (r.State ?? "") switch
        {
            "working" => ("", "SystemFillColorSuccessBrush"),
            "done" => ("", "SystemFillColorSuccessBrush"),
            "stopped" => ("", "TextFillColorSecondaryBrush"),
            "abandoned" => ("", "TextFillColorSecondaryBrush"),
            "failed" => ("", "SystemFillColorCautionBrush"),
            _ => ("", m.State?.WaitingOnInfo != null ? "SystemFillColorCautionBrush" : "TextFillColorSecondaryBrush"),
        };
        var res = r.TurnId != null ? m.State?.Results?.FirstOrDefault(x => x.TurnId == r.TurnId) : null;
        var mid = Stack(2, Text(r.Asked ?? "", 13, maxLines: 2), Text(Presenter.RequestMeta(r, m.State?.WaitingOnInfo, DateTimeOffset.UtcNow, name), 12, secondary: true));
        if (!string.IsNullOrEmpty(r.LoopName)) mid.Children.Add(Text("Loop: " + r.LoopName, 12, secondary: true));
        if (r.State == "failed")
            mid.Children.Add(Failure("req-" + r.Id, r.Reason ?? res?.Reason, res?.Details, res?.Log, r.Asked, Presenter.OneLine(r.Asked ?? "", 60)));
        else if (r.State == "waiting" && r.WaitingOn == "model")
        {
            var line = Presenter.EngineLine(r.Reason) ?? Presenter.EngineIssueOf(m.State)?.Line;
            if ((r.Reason ?? (line != null ? Presenter.EngineReasonPrefix + line : null)) is string why) mid.Children.Add(Text(why, 12));
        }
        else if (Presenter.RequestWhy(r) is string said)
        {
            // you said no to its card / it waits for your answer: the plain why (owner 2026-12-28, Mac 0.2.4)
            var t = Text(ArtifactText.ShownText(said, 600) ?? "", 12, secondary: true, id: "request-why-" + r.Id);
            t.IsTextSelectionEnabled = true;
            mid.Children.Add(t);
        }
        var right = Row(2);
        if (r.State == "working")
            right.Children.Add(IconBtn("", $"Watch {name} at work", "watch-" + r.Id,
                ShowWatch));
        if (Presenter.CanAbandon(r))
            right.Children.Add(IconBtn("", "Abandon task: " + (r.Asked ?? ""), "abandon-" + r.Id, () => m.AskAbandon(r),
                $"Abandon: {name} will not go back to this task"));
        else if (r.State == "abandoned")
            right.Children.Add(Btn("Resume", "resume-" + r.Id, async () => await m.ResumeTask(r), help: $"Bring this task back: {name} picks it up again"));
        if (res?.Open is string o)
            right.Children.Add(IconBtn("", Presenter.OpenLabel(res), "open-" + res.TurnId, () => OpenPath(o)));
        return RowLayout(StateIcon(glyph, brush), mid, right, "request-" + r.Id,
            Presenter.OneLine(r.Asked ?? "", 80) + ". " + Presenter.RequestMeta(r, m.State?.WaitingOnInfo, DateTimeOffset.UtcNow, name));
    }

    UIElement ResultRow(AppState.TurnResult r, string name)
    {
        var good = Presenter.IsGood(r.Outcome);
        var icon = StateIcon(good ? "" : r.Failed ? "" : "",
            good ? "SystemFillColorSuccessBrush" : r.Failed ? "SystemFillColorCautionBrush" : "TextFillColorSecondaryBrush");
        var parts = new List<string>();
        var word = r.Failed ? "Did not finish" : Presenter.OutcomeText(r.Outcome);
        if (!good && !(r.Title ?? "").StartsWith(word, StringComparison.Ordinal)) parts.Add(word);
        var ago = Presenter.Ago(r.EndedAt, DateTimeOffset.UtcNow);
        if (ago.Length > 0) parts.Add(ago);
        var meta = Text(string.Join(" · ", parts), 12, secondary: true);
        UIElement metaLine = meta;
        if (r.Kind != "image")
        {
            // every task can say what happened in it (Mac 0.2.4-test.6): steps, how it ended and why, Copy details, Save logs
            var title = Presenter.OneLine(r.Title ?? r.Asked ?? "", 60);
            var story = new HyperlinkButton { Content = StoryWords.Title, FontSize = 12, Padding = new Thickness(0) };
            AutomationProperties.SetAutomationId(story, "story-" + r.TurnId);
            AutomationProperties.SetName(story, StoryWords.Title + ": " + title);
            ToolTipService.SetToolTip(story, "What this task did, how it ended and why");
            var turn = r.TurnId;
            story.Click += async (_, _) => await m.ShowStory(turn);
            metaLine = parts.Count > 0 ? (UIElement)Row(8, meta, story) : story;
        }
        var mid = Stack(2, Text(r.Title ?? r.Asked ?? "", 13, maxLines: 2), metaLine);
        if (r.Failed) mid.Children.Add(Failure("res-" + r.TurnId, r.Reason, r.Details, r.Log, r.Kind == "image" ? r.Asked : r.Again, Presenter.OneLine(r.Title ?? r.Asked ?? "", 60)));
        var right = Row(2);
        if (r.Open is string o)
        {
            right.Children.Add(IconBtn("", Presenter.OpenLabel(r), "open-" + r.TurnId, () => OpenPath(o)));
            right.Children.Add(IconBtn("", "Show in File Explorer", "reveal-" + r.TurnId, () => Reveal(o)));
        }
        return RowLayout(icon, mid, right, "result-" + r.TurnId,
            Presenter.OneLine(r.Title ?? r.Asked ?? "", 80) + ". " + (parts.Count > 0 ? string.Join(" · ", parts) : "Done"));
    }

    static UIElement RowLayout(UIElement icon, UIElement mid, UIElement right, string id, string spoken)
    {
        var g = new GroupGrid { ColumnSpacing = 8, Padding = new Thickness(6, 4, 6, 4) };
        g.ColumnDefinitions.Add(new ColumnDefinition { Width = GridLength.Auto });
        g.ColumnDefinitions.Add(new ColumnDefinition { Width = new GridLength(1, GridUnitType.Star) });
        g.ColumnDefinitions.Add(new ColumnDefinition { Width = GridLength.Auto });
        g.Children.Add(icon);
        Grid.SetColumn((FrameworkElement)mid, 1);
        g.Children.Add(mid);
        Grid.SetColumn((FrameworkElement)right, 2);
        ((FrameworkElement)right).VerticalAlignment = VerticalAlignment.Top;
        g.Children.Add(right);
        AutomationProperties.SetAutomationId(g, id);
        AutomationProperties.SetName(g, spoken);
        return g;
    }

    /// Why a task did not finish, then Show Details (the last log lines), Try Again and the log file.
    UIElement Failure(string key, string? reason, List<string>? details, string? log, string? again, string? label = null)
    {
        var s = Stack(4, Text(reason ?? "It ended without saying why.", 12));
        var links = Row(10);
        if (details is { Count: > 0 })
        {
            bool open = openDetails.Contains(key);
            var b = new HyperlinkButton { Content = open ? "Hide Details" : "Show Details", FontSize = 12, Padding = new Thickness(0) };
            AutomationProperties.SetAutomationId(b, "details-" + key);
            AutomationProperties.SetName(b, (open ? "Hide Details" : "Show Details") + (label != null ? ": " + label : ""));
            b.Click += (_, _) => { if (!openDetails.Remove(key)) openDetails.Add(key); Render(); };
            links.Children.Add(b);
        }
        if (!string.IsNullOrEmpty(again))
        {
            var b = new HyperlinkButton { Content = "Try Again", FontSize = 12, Padding = new Thickness(0) };
            AutomationProperties.SetAutomationId(b, "again-" + key);
            AutomationProperties.SetName(b, "Try Again: " + Presenter.OneLine(again, 80));
            b.Click += async (_, _) => await m.TryAgain(again);
            links.Children.Add(b);
        }
        if (log != null)
        {
            var b = new HyperlinkButton { Content = "Open Log", FontSize = 12, Padding = new Thickness(0) };
            AutomationProperties.SetAutomationId(b, "log-" + key);
            AutomationProperties.SetName(b, "Open Log" + (label != null ? ": " + label : ""));
            b.Click += (_, _) => OpenPath(log);
            links.Children.Add(b);
        }
        if (links.Children.Count > 0) s.Children.Add(links);
        if (openDetails.Contains(key) && details != null)
        {
            var t = new TextBlock
            {
                Text = string.Join("\n", details), FontFamily = new FontFamily("Cascadia Mono, Consolas"), FontSize = 11,
                IsTextSelectionEnabled = true, TextWrapping = TextWrapping.Wrap,
            };
            s.Children.Add(new Border { Child = t, Padding = new Thickness(6), CornerRadius = new CornerRadius(5), Background = Res("SubtleFillColorSecondaryBrush"), MaxHeight = 140 });
        }
        return s;
    }

    /// Loops and Artifacts: shown in this same window in place of Now (Snapshots and Safety are in Settings).
    void RenderPlace(string name)
    {
        placeDynamic.Children.Clear();
        bool editing = false, artifactsShown = false;
        if (m.Tab == PanelTab.Loops)
        {
            if (m.LoopDraft != null) { editing = true; UpdateLoopEditor(name); }
            else placeDynamic.Children.Add(LoopsList(name));
        }
        else if (m.Tab == PanelTab.Artifacts)
        {
            artifactsShown = true;
            UpdateArtifactsHead();
            placeDynamic.Children.Add(ArtifactsPlace(name));
        }
        loopEditorCard.Visibility = editing ? Visibility.Visible : Visibility.Collapsed;
        artifactsHead.Visibility = artifactsShown ? Visibility.Visible : Visibility.Collapsed;
        placeDynamic.Visibility = placeDynamic.Children.Count > 0 ? Visibility.Visible : Visibility.Collapsed;
    }

    // ---------- Loops (Tabs.swift LoopsView, LoopRow, LoopEditor)

    UIElement LoopsList(string name)
    {
        var p = Stack(8);
        AutomationProperties.SetAutomationId(p, "loops-place");
        AutomationProperties.SetName(p, "Loops");
        var head = new Grid();
        head.ColumnDefinitions.Add(new ColumnDefinition { Width = new GridLength(1, GridUnitType.Star) });
        head.ColumnDefinitions.Add(new ColumnDefinition { Width = GridLength.Auto });
        var cap = Caption("Loops");
        cap.VerticalAlignment = VerticalAlignment.Center;
        head.Children.Add(cap);
        var add = Btn("New Loop", "new-loop", m.NewLoop);
        Grid.SetColumn(add, 1);
        head.Children.Add(add);
        p.Children.Add(head);
        if (m.Flash is string f) p.Children.Add(Text(f, 12, secondary: true, id: "loops-flash"));
        if (m.LoopsNote is string note)
        {
            var t = Text(note, 12, id: "loops-note");
            t.Foreground = Res("SystemFillColorCriticalBrush");
            p.Children.Add(t);
        }
        if (m.Loops is List<TurtleLoop> loops)
        {
            if (loops.Count == 0)
            {
                p.Children.Add(Text($"A loop is a task {name} does again on a schedule. For example: every morning, read my notes "
                    + "and write a summary. Or: every 30 minutes, check the BTC price.", 13, secondary: true, id: "loops-empty"));
                p.Children.Add(Text("Type a task in Now and choose Repeat, or click New Loop.", 12, secondary: true));
            }
            else foreach (var l in loops) p.Children.Add(LoopRow(l, name));
        }
        else if (m.LoopsNote == null)
        {
            p.Children.Add(Row(6, new ProgressRing { IsActive = true, Width = 14, Height = 14 }, Text("Reading loops...", 13, secondary: true)));
        }
        return p;
    }

    UIElement LoopRow(TurtleLoop l, string name)
    {
        var now = DateTimeOffset.UtcNow;
        bool bad = LoopText.LoopLastBad(l), changing = m.LoopsBusy.Contains(l.Id);
        var title = Text(l.Title, 13, bold: true, maxLines: 1);
        if (!string.IsNullOrEmpty(l.Task)) ToolTipService.SetToolTip(title, l.Task);
        var sched = LoopText.ShownSchedule(l.ScheduleWords, m.Clocks) + " · " + LoopText.LoopNext(l, now, m.Clocks);
        var last = LoopText.LoopLast(l, now, m.Clocks);
        var lastLine = Row(4);
        if (bad) lastLine.Children.Add(new FontIcon { Glyph = "\uE814", FontSize = 12, Foreground = Res("SystemFillColorCautionBrush") });
        if (l.Running)
        {
            // working on it (the Mac's small turtle; hidden from screen readers there too: the words say it)
            var ring = new ProgressRing { IsActive = true, Width = 10, Height = 10 };
            AutomationProperties.SetAccessibilityView(ring, AccessibilityView.Raw);
            lastLine.Children.Add(ring);
        }
        var lt = Text(last, 12, secondary: !bad);
        if (bad) lt.Foreground = Res("SystemFillColorCautionBrush");
        lastLine.Children.Add(lt);
        var mid = Stack(2, title, Text(sched, 12, secondary: true), lastLine);

        var sw = new ToggleSwitch { IsOn = l.IsOn, IsEnabled = !changing, OnContent = "", OffContent = "", MinWidth = 0 };
        AutomationProperties.SetName(sw, l.Title + ": on");
        AutomationProperties.SetAutomationId(sw, "loop-on-" + l.Id);
        ToolTipService.SetToolTip(sw, l.IsOn ? $"On: {name} runs this on its schedule" : "Off: this loop does not run");
        sw.Toggled += async (_, _) => { if (sw.IsOn != l.IsOn) await m.SetLoop(l, sw.IsOn); };

        var g = new Grid { ColumnSpacing = 8 };
        g.ColumnDefinitions.Add(new ColumnDefinition { Width = new GridLength(1, GridUnitType.Star) });
        g.ColumnDefinitions.Add(new ColumnDefinition { Width = GridLength.Auto });
        g.Children.Add(mid);
        Grid.SetColumn(sw, 1);
        sw.VerticalAlignment = VerticalAlignment.Top;
        g.Children.Add(sw);
        var box = Stack(6, g);
        // why the last run did not finish; Run Now below is this loop's Try Again
        if (l.LastFailed) box.Children.Add(Failure("loop-" + l.Id, l.LastReason, l.LastDetails, null, null, l.Title));
        if (l.LastWantedFolder is string folder && (l.LastFailed || l.LastResult == "done"))
            box.Children.Add(Text($"It needed the folder {folder}. Settings > Folders lets {name} use more folders.", 12, secondary: true));
            box.Children.Add(Btn("Open Settings...", "loop-folders-" + l.Id, () => OpenSettings(SettingsFocus.Folders)));
        if (confirmDelete.Contains(l.Id))
        {
            var q = Row(8, Text("Delete this loop? Files it made are kept.", 12));
            q.Children.Add(Btn("Cancel", "loop-delete-cancel-" + l.Id, () => { confirmDelete.Remove(l.Id); Render(); }));
            var del = Btn("Delete", "loop-delete-yes-" + l.Id, async () => { confirmDelete.Remove(l.Id); await m.RemoveLoop(l); });
            del.IsEnabled = !changing;
            AutomationProperties.SetName(del, "Delete loop: " + l.Title);
            q.Children.Add(del);
            box.Children.Add(q);
        }
        else
        {
            var links = Row(14);
            links.Children.Add(Link("Run Now", "loop-run-" + l.Id, "Run Now: " + l.Title, async () => await m.RunLoopNow(l),
                !(l.Running || changing), l.Running ? "This loop is running now" : "Run it once now; the schedule stays the same"));
            links.Children.Add(Link("Edit", "loop-edit-" + l.Id, "Edit: " + l.Title, () => m.EditLoop(l), !changing));
            links.Children.Add(Link("Delete", "loop-delete-" + l.Id, "Delete: " + l.Title, () => { confirmDelete.Add(l.Id); Render(); }, !changing));
            box.Children.Add(links);
        }
        var card = new GroupGrid { Padding = new Thickness(10, 8, 10, 8), CornerRadius = new CornerRadius(7), Background = Res("SubtleFillColorSecondaryBrush") };
        card.Children.Add(box);
        AutomationProperties.SetAutomationId(card, "loop-" + l.Id);
        AutomationProperties.SetName(card, $"{l.Title}. {sched}. {last}");
        return card;
    }

    static HyperlinkButton Link(string text, string id, string spoken, Action onClick, bool enabled = true, string? help = null)
    {
        var b = new HyperlinkButton { Content = text, FontSize = 12, Padding = new Thickness(0), IsEnabled = enabled };
        AutomationProperties.SetAutomationId(b, id);
        AutomationProperties.SetName(b, spoken);
        if (help != null) ToolTipService.SetToolTip(b, help);
        b.Click += (_, _) => onClick();
        return b;
    }

    void BuildLoopEditor()
    {
        AutomationProperties.SetAutomationId(loopTask, "loop-task");
        AutomationProperties.SetAutomationId(loopName, "loop-name");
        AutomationProperties.SetName(loopName, "Name (optional)");
        AutomationProperties.SetAutomationId(loopRepeat, "loop-repeat");
        AutomationProperties.SetName(loopRepeat, "Repeat");
        AutomationProperties.SetAutomationId(loopTime, "loop-time");
        AutomationProperties.SetName(loopTime, "At");
        AutomationProperties.SetAutomationId(loopNotify, "loop-notify");
        AutomationProperties.SetAutomationId(loopSave, "loop-save");
        loopSave.Style = (Style)Application.Current.Resources["AccentButtonStyle"];
        loopTask.PlaceholderText = "For example: check the BTC price and tell me if it moved more than 3%";
        loopTask.TextChanged += (_, _) => { if (!fillingDraft && m.LoopDraft is LoopDraft d) d.Task = loopTask.Text; UpdateLoopSave(); };
        loopName.TextChanged += (_, _) => { if (!fillingDraft && m.LoopDraft is LoopDraft d) d.Name = loopName.Text; };
        loopRepeat.SelectionChanged += (_, _) =>
        {
            if (fillingDraft || m.LoopDraft is not LoopDraft d) return;
            d.Choice = loopRepeat.SelectedItem is ComboBoxItem { Tag: RepeatChoice c } ? c : null;
            loopTime.Visibility = d.Choice is RepeatChoice ch && LoopWords.NeedsTime(ch) ? Visibility.Visible : Visibility.Collapsed;
            UpdateLoopSave();
            FitSize();
        };
        loopTime.SelectedTimeChanged += (_, _) =>
        {
            if (fillingDraft || m.LoopDraft is not LoopDraft d || loopTime.SelectedTime is not TimeSpan t) return;
            d.Hour = t.Hours; d.Minute = t.Minutes;
        };
        loopNotify.Checked += (_, _) => { if (!fillingDraft && m.LoopDraft is LoopDraft d) d.Notify = true; };
        loopNotify.Unchecked += (_, _) => { if (!fillingDraft && m.LoopDraft is LoopDraft d) d.Notify = false; };
        loopSave.Click += async (_, _) => await m.SaveLoopDraft();
        loopEditorPrompt.Foreground = Res("TextFillColorSecondaryBrush");
        loopEditorNote.Foreground = Res("SystemFillColorCriticalBrush");
        AutomationProperties.SetAutomationId(loopEditorNote, "loops-note");
        AutomationProperties.SetLiveSetting(loopEditorNote, AutomationLiveSetting.Assertive);
        var buttons = Row(8, Btn("Cancel", "loop-cancel", m.CancelLoopDraft), loopSave, loopSavingRing);
        buttons.HorizontalAlignment = HorizontalAlignment.Right;
        var form = Stack(8, loopEditorTitle, Stack(4, loopEditorPrompt, loopTask), loopName, Row(10, loopRepeat), loopTime,
                         loopNotify, loopEditorNote, buttons);
        loopEditorCard.Padding = new Thickness(12);
        loopEditorCard.CornerRadius = new CornerRadius(8);
        loopEditorCard.BorderThickness = new Thickness(1);
        loopEditorCard.Background = Res("CardBackgroundFillColorDefaultBrush");
        loopEditorCard.BorderBrush = Res("CardStrokeColorDefaultBrush");
        loopEditorCard.Children.Add(form);
        loopEditorCard.Visibility = Visibility.Collapsed;
        AutomationProperties.SetAutomationId(loopEditorCard, "loop-editor");
        AutomationProperties.SetName(loopEditorCard, "Loop");
        loopTask.PreviewKeyDown += async (_, e) =>
        {
            if (e.Key != VirtualKey.Enter) return;
            if (InputKeyboardSource.GetKeyStateForCurrentThread(VirtualKey.Shift).HasFlag(CoreVirtualKeyStates.Down)) return;
            e.Handled = true;
            if (loopSave.IsEnabled) await m.SaveLoopDraft();
        };
    }

    void UpdateLoopSave()
    {
        var d = m.LoopDraft;
        loopSave.IsEnabled = d != null && d.Task.Trim().Length > 0 && d.Schedule != null && !m.LoopSaving;
    }

    /// Puts a newly opened form's values into the controls (only when a different form opens: typing is never undone).
    void FillLoopEditor(LoopDraft d, string name)
    {
        fillingDraft = true;
        try
        {
            loopTask.Text = d.Task;
            loopName.Text = d.Name;
            loopRepeat.Items.Clear();
            if (d.Keep is LoopSchedule k)
                loopRepeat.Items.Add(new ComboBoxItem { Content = LoopText.ShownSchedule(d.KeepWords ?? k.Words, m.Clocks) + " (as now)", Tag = null });
            foreach (var c in LoopWords.All)
            {
                var it = new ComboBoxItem { Content = LoopWords.Title(c), Tag = c };
                AutomationProperties.SetAutomationId(it, "loop-repeat-" + c.ToString().ToLowerInvariant());
                loopRepeat.Items.Add(it);
            }
            loopRepeat.SelectedItem = loopRepeat.Items.Cast<ComboBoxItem>().FirstOrDefault(i => Equals(i.Tag, d.Choice));
            loopTime.SelectedTime = new TimeSpan(d.Hour, d.Minute, 0);
            loopTime.Visibility = d.Choice is RepeatChoice ch && LoopWords.NeedsTime(ch) ? Visibility.Visible : Visibility.Collapsed;
            loopNotify.IsChecked = d.Notify;
        }
        finally { fillingDraft = false; }
    }

    /// The open form's words and state, set in place (the controls never move).
    void UpdateLoopEditor(string name)
    {
        var d = m.LoopDraft!;
        if (!ReferenceEquals(d, shownDraft)) { shownDraft = d; FillLoopEditor(d, name); }
        var editing = d.Editing != null;
        loopEditorTitle.Text = editing ? "Edit Loop" : "New Loop";
        loopEditorPrompt.Text = $"What should {name} do each time?";
        AutomationProperties.SetName(loopTask, $"What should {name} do each time?");
        loopSave.Content = editing ? "Save" : "Make Loop";
        AutomationProperties.SetName(loopSave, editing ? "Save" : "Make Loop");
        loopEditorNote.Text = m.LoopsNote ?? "";
        loopEditorNote.Visibility = m.LoopsNote != null ? Visibility.Visible : Visibility.Collapsed;
        loopSavingRing.Visibility = m.LoopSaving ? Visibility.Visible : Visibility.Collapsed;
        UpdateLoopSave();
    }

    // ---------- Artifacts (Tabs.swift ArtifactsView, ArtifactCard)

    /// The Artifacts header (owner 2026-12-27; Mac 0.2.2): a small All / Mine / Shared with me menu at the left, clearly
    /// below the Now · Loops · Artifacts switch (not a second row of tabs), and Add a file... at the right.
    void BuildArtifactsHead()
    {
        var head = new Grid { ColumnSpacing = 8 };
        head.ColumnDefinitions.Add(new ColumnDefinition { Width = GridLength.Auto });
        head.ColumnDefinitions.Add(new ColumnDefinition { Width = new GridLength(1, GridUnitType.Star) });
        head.ColumnDefinitions.Add(new ColumnDefinition { Width = GridLength.Auto });

        var menu = new MenuFlyout { Placement = Microsoft.UI.Xaml.Controls.Primitives.FlyoutPlacementMode.BottomEdgeAlignedLeft };
        foreach (var f in new[] { ArtifactFilter.All, ArtifactFilter.Mine, ArtifactFilter.Shared })
        {
            var it = new RadioMenuFlyoutItem { Text = ArtifactText.FilterTitle(f), GroupName = "artifact-filter", Tag = f };
            AutomationProperties.SetAutomationId(it, "filter-" + f.ToString().ToLowerInvariant());
            it.Click += async (_, _) => { if (f != m.ArtifactFilter) await m.SetArtifactFilter(f); else UpdateArtifactsHead(); };
            artifactFilterItems.Add(it);
            menu.Items.Add(it);
        }
        artifactFilter.Content = Row(6, new FontIcon { Glyph = "\uE71C", FontSize = 12 }, artifactFilterText);
        artifactFilter.Flyout = menu;
        artifactFilter.Padding = new Thickness(8, 3, 8, 4);
        artifactFilter.Background = new SolidColorBrush(Colors.Transparent);
        artifactFilter.BorderThickness = new Thickness(0);
        AutomationProperties.SetAutomationId(artifactFilter, "artifact-filter");
        ToolTipService.SetToolTip(artifactFilter, "Show all artifacts, only yours, or only what other turtles shared with you");
        head.Children.Add(artifactFilter);

        addArtifact.Content = Row(6, new FontIcon { Glyph = "\uE710", FontSize = 12 }, Text("Add a file...", 12));
        addArtifact.Padding = new Thickness(10, 3, 10, 4);
        AutomationProperties.SetAutomationId(addArtifact, "add-artifact");
        AutomationProperties.SetName(addArtifact, "Add a file...");
        ToolTipService.SetToolTip(addArtifact, "Put a file you choose on this list (the file stays where it is)");
        addArtifact.Click += async (_, _) => await PickAndAddArtifact();
        Grid.SetColumn(addArtifact, 2);
        head.Children.Add(addArtifact);
        artifactsHead.Children.Add(head);
        artifactsHead.Visibility = Visibility.Collapsed;
    }

    void UpdateArtifactsHead()
    {
        addArtifact.IsEnabled = !m.ArtifactAdding;
        var title = ArtifactText.FilterTitle(m.ArtifactFilter);
        artifactFilterText.Text = title;
        AutomationProperties.SetName(artifactFilter, "Show artifacts: " + title);
        foreach (var it in artifactFilterItems) it.IsChecked = Equals(it.Tag, m.ArtifactFilter);
    }

    /// "Add a file...": Windows' own file picker (files only), then `artifacts promote <path>`.
    async Task PickAndAddArtifact()
    {
        var picker = new Windows.Storage.Pickers.FileOpenPicker { CommitButtonText = "Add" };
        picker.FileTypeFilter.Add("*");
        WinRT.Interop.InitializeWithWindow.Initialize(picker, hwnd);
        Windows.Storage.StorageFile? file;
        try { file = await picker.PickSingleFileAsync(); }
        catch (Exception e) when (e is System.Runtime.InteropServices.COMException or UnauthorizedAccessException)
        {
            m.Say("The file picker could not open: " + e.Message);
            return;
        }
        if (file?.Path is string p && p.Length > 0) await m.AddArtifact(p);
    }

    UIElement ArtifactsPlace(string name)
    {
        var p = Stack(8);
        AutomationProperties.SetAutomationId(p, "artifacts-place");
        AutomationProperties.SetName(p, "Artifacts");
        if (m.ArtifactAdding) p.Children.Add(Row(6, new ProgressRing { IsActive = true, Width = 14, Height = 14 }, Text("Adding...", 12, secondary: true)));
        if (m.ArtifactsNote is string note)
        {
            var t = Text(note, 12, id: "artifacts-note");
            t.Foreground = Res("SystemFillColorCriticalBrush");
            p.Children.Add(t);
        }
        if (m.ArtifactsFlash is string said)
        {
            var t = Text(said, 12, secondary: true, id: "artifacts-flash");
            AutomationProperties.SetLiveSetting(t, AutomationLiveSetting.Polite);
            p.Children.Add(t);
        }
        // items another turtle wants to share (Accept / Decline) or that are on their way (W7; Mac ShareIncomingSection)
        if (m.ArtifactFilter == ArtifactFilter.Shared && IncomingShares() is UIElement incoming) p.Children.Add(incoming);
        if (m.Artifacts is List<Artifact> items)
        {
            if (items.Count == 0) p.Children.Add(Text(ArtifactText.Empty(m.ArtifactFilter, name), 13, secondary: true, id: "artifacts-empty"));
            else
            {
                // two cards side by side (the Mac's 150-170 pt cards in the panel), one height, 12 px apart (owner
                // 2026-12-27: the grid reads calm)
                var grid = new Grid { ColumnSpacing = 12, RowSpacing = 12 };
                grid.ColumnDefinitions.Add(new ColumnDefinition { Width = new GridLength(1, GridUnitType.Star) });
                grid.ColumnDefinitions.Add(new ColumnDefinition { Width = new GridLength(1, GridUnitType.Star) });
                for (int k = 0; k < items.Count; k++)
                {
                    if (k % 2 == 0) grid.RowDefinitions.Add(new RowDefinition { Height = GridLength.Auto });
                    var card = (FrameworkElement)ArtifactCard(items[k], name);
                    Grid.SetRow(card, k / 2);
                    Grid.SetColumn(card, k % 2);
                    grid.Children.Add(card);
                }
                p.Children.Add(grid);
                if (m.ArtifactsMore) p.Children.Add(Btn("Show more", "artifacts-more", async () => await m.MoreArtifacts()));
            }
        }
        else if (m.ArtifactsNote == null)
            p.Children.Add(Row(6, new ProgressRing { IsActive = true, Width = 14, Height = 14 }, Text("Reading the list...", 13, secondary: true)));
        var work = Row(4, Text($"Work files are in the {name} folder.", 12, secondary: true));
        work.Children.Add(Link($"Open {name} folder", "artifacts-folder", $"Open {name} folder", () =>
        {
            if (m.Config.OrganismPath is string f) Reveal(f, folderItself: true);
            else m.Say($"{name} has no folder yet: it is not set up on this PC.");
        }, m.Config.OrganismPath != null));
        p.Children.Add(work);
        return p;
    }

    static string ActLabel(ArtifactAct x, Artifact a) => x switch
    {
        ArtifactAct.Open => a.AppAddress != null ? "Open App" : "Open",
        ArtifactAct.Reveal => "Show in File Explorer",
        ArtifactAct.Remove => "Remove from Artifacts",
        ArtifactAct.Details => "Details...",
        ArtifactAct.Delete => "Delete...",
        _ => x.ToString(),
    };

    /// One height for every card: picture, a shared-by line, two title lines, the facts, one notice, the actions.
    const double ArtifactCardHeight = 232;

    UIElement ArtifactCard(Artifact a, string name)
    {
        var title = ArtifactText.Title(a);
        var meta = ArtifactText.Meta(a, DateTimeOffset.UtcNow);
        var acts = ArtifactText.Acts(a, window: false);         // no previewer on Windows yet: the Mac's rule without one
        var primary = ArtifactText.Primary(a, window: false);

        // the picture: own pictures in Turtle's folder are drawn; everything else shows its kind
        var pic = new Grid { Height = 86, CornerRadius = new CornerRadius(6), Background = Res("SubtleFillColorSecondaryBrush") };
        if (ArtifactText.Thumbnail(a, m.Config.OrganismPath, System.IO.Path.DirectorySeparatorChar) && !m.Preview && a.Path is string ip0
            && SafeOwnFile(ip0) is string ip)
        {
            var img = new Image { Stretch = Stretch.UniformToFill };
            pic.Children.Add(img);
            _ = ShowOwnPicture(img, ip);
        }
        if (pic.Children.Count == 0)
            pic.Children.Add(new FontIcon { Glyph = ArtifactText.Glyph(a.ShownKind), FontSize = 28, Foreground = Res(a.IsThere ? "AccentTextFillColorPrimaryBrush" : "TextFillColorSecondaryBrush") });
        if (a.IsShared)
            pic.Children.Add(new FontIcon { Glyph = "\uE716", FontSize = 11, Margin = new Thickness(6), HorizontalAlignment = HorizontalAlignment.Left, VerticalAlignment = VerticalAlignment.Top, Foreground = Res("AccentTextFillColorPrimaryBrush") });
        AutomationProperties.SetAccessibilityView(pic, AccessibilityView.Raw);

        var words = Stack(3, pic);
        var spoken = new List<string>();
        if (a.IsShared)
        {
            // who shared it comes first and looks different from anything the sender can write (a title cannot pose
            // as it, review W6b-2a m3); a received title is one line
            var by = Text(ArtifactText.SharedByLine(a), 11, bold: true, maxLines: 1);
            by.Foreground = Res("AccentTextFillColorPrimaryBrush");
            words.Children.Add(by);
            spoken.Add(ArtifactText.SharedByLine(a));
        }
        words.Children.Add(Text(title, 13, bold: true, maxLines: a.IsShared ? 1 : 2));
        words.Children.Add(Text(meta, 11, secondary: true, maxLines: 1));
        spoken.Insert(a.IsShared ? 1 : 0, title);
        spoken.Add(meta);
        // one notice line at most (the content-vs-name warning first, Mac 0.2.2); the pointer shows every notice in full
        // and a screen reader hears them all
        var notes = new[] { ArtifactText.Warning(a), ArtifactText.HeldLine(a) }.OfType<string>().ToList();
        if (notes.Count > 0)
        {
            var t = Text(notes[0], 11, maxLines: 1, id: "artifact-notice-" + a.Id);
            t.Foreground = Res("SystemFillColorCautionBrush");
            ToolTipService.SetToolTip(t, string.Join("\n", notes));
            words.Children.Add(t);
            spoken.AddRange(notes);
        }
        words.Opacity = a.IsThere ? 1 : 0.6;
        // the card's own click: a real button a screen reader can press (Open own items; Details for received ones)
        var about = new Button
        {
            Content = words, HorizontalAlignment = HorizontalAlignment.Stretch, HorizontalContentAlignment = HorizontalAlignment.Stretch,
            Padding = new Thickness(0), Background = new SolidColorBrush(Colors.Transparent), BorderThickness = new Thickness(0),
            IsEnabled = primary != null || (a.KeptApart && a.IsThere),         // a held card still says why when clicked
        };
        AutomationProperties.SetAutomationId(about, "artifact-" + a.Id);
        AutomationProperties.SetName(about, string.Join(". ", spoken));
        ToolTipService.SetToolTip(about, primary switch
        {
            ArtifactAct.Open => a.AppAddress != null ? "Open the app" : "Open",
            ArtifactAct.Details => "Details",
            _ => a.IsHeld && a.IsThere ? "Made in safe mode: it opens only after you clear safe mode" : "No longer there",
        });
        about.Click += (_, _) =>
        {
            if (primary is ArtifactAct x) RunArtifact(x, a);
            else if (a.KeptApart && a.IsThere)
                m.Say(a.IsHeld ? "Made in safe mode: it opens only after you clear safe mode." : "Turtle keeps this item apart: it is not opened here.");
        };

        // Share (visible, never hidden; off with its reason) and More (everything it can do)
        var why = ArtifactText.ShareOffWhy(a);
        var share = Btn("Share", "share-" + a.Id, () => _ = ShareArtifact(a),
            help: why ?? "Share it with a turtle you are linked with");
        share.IsEnabled = why == null;
        AutomationProperties.SetName(share, "Share: " + title);
        AutomationProperties.SetHelpText(share, why ?? "Share it with a turtle you are linked with");
        var menu = new MenuFlyout();
        foreach (var x in acts)
        {
            if (x == ArtifactAct.Reveal && string.IsNullOrEmpty(a.Path)) continue;     // an app's address has no file to show
            var it = new MenuFlyoutItem { Text = ActLabel(x, a) };
            AutomationProperties.SetAutomationId(it, "act-" + x.ToString().ToLowerInvariant() + "-" + a.Id);
            it.Click += (_, _) => RunArtifact(x, a);
            menu.Items.Add(it);
        }
        if (why == null && Share.Outgoing(m.Shares, a.Id).Count > 0)
        {
            var sw = new MenuFlyoutItem { Text = "Shared With..." };
            AutomationProperties.SetAutomationId(sw, "act-sharedwith-" + a.Id);
            sw.Click += (_, _) => _ = ShowSharedWith(a);
            menu.Items.Add(sw);
        }
        var more = new Button
        {
            Content = new FontIcon { Glyph = "\uE712", FontSize = 14 }, Flyout = menu, Padding = new Thickness(6, 3, 6, 3),
            Background = new SolidColorBrush(Colors.Transparent), BorderThickness = new Thickness(0),
        };
        AutomationProperties.SetName(more, "More: " + title);
        AutomationProperties.SetAutomationId(more, "more-" + a.Id);
        ToolTipService.SetToolTip(more, "More: everything you can do with it");
        var actionRow = new Grid();
        actionRow.ColumnDefinitions.Add(new ColumnDefinition { Width = GridLength.Auto });
        actionRow.ColumnDefinitions.Add(new ColumnDefinition { Width = new GridLength(1, GridUnitType.Star) });
        actionRow.ColumnDefinitions.Add(new ColumnDefinition { Width = GridLength.Auto });
        actionRow.Children.Add(share);
        Grid.SetColumn(more, 2);
        actionRow.Children.Add(more);
        // every card the same minimum height, its actions on the bottom line (owner 2026-12-27; Mac cardHeight)
        var card = new GroupGrid { Padding = new Thickness(10), CornerRadius = new CornerRadius(9), Background = Res("SubtleFillColorSecondaryBrush"),
                                   MinHeight = ArtifactCardHeight, RowSpacing = 6 };
        card.RowDefinitions.Add(new RowDefinition { Height = new GridLength(1, GridUnitType.Star) });
        card.RowDefinitions.Add(new RowDefinition { Height = GridLength.Auto });
        about.VerticalAlignment = VerticalAlignment.Top;
        card.Children.Add(about);
        Grid.SetRow(actionRow, 1);
        card.Children.Add(actionRow);
        card.ContextFlyout = menu;                       // right-click: the same menu
        AutomationProperties.SetAutomationId(card, "card-" + a.Id);
        AutomationProperties.SetName(card, title);
        return card;
    }

    /// The picture file a card may draw: inside Turtle's folder once resolved (no "..", no other drive), on this PC, and
    /// with no link anywhere from Turtle's folder down (a link could lead to another computer and send the Windows
    /// login, or outside the folder: review W6b-2a M1). Null = draw the kind instead.
    readonly Dictionary<string, (DateTime At, string? Ok)> safeFiles = new();

    string? SafeOwnFile(string path)
    {
        // checked once a minute per path, not on every redraw (review r2 N4)
        if (safeFiles.TryGetValue(path, out var hit) && DateTime.UtcNow - hit.At < TimeSpan.FromMinutes(1)) return hit.Ok;
        var ok = CheckOwnFile(path);
        if (safeFiles.Count > 500) safeFiles.Clear();
        safeFiles[path] = (DateTime.UtcNow, ok);
        return ok;
    }

    /// Reads the picture through a handle that does not follow a link at the file itself, checks where the handle
    /// really is (inside Turtle's folder, on this PC), and only then decodes the bytes: a folder swapped for a link
    /// after the check cannot lead the picture elsewhere unseen (review r2 N4). Pictures over 20 MB are not drawn.
    async Task ShowOwnPicture(Image img, string full)
    {
        var root = m.Config.OrganismPath is string own ? System.IO.Path.TrimEndingDirectorySeparator(System.IO.Path.GetFullPath(own)) : null;
        if (root == null) return;
        var bytes = await Task.Run(() => ReadOwnPicture(full, root));
        if (bytes == null) return;
        try
        {
            var bmp = new BitmapImage { DecodePixelWidth = 320 };
            using var ms = new MemoryStream(bytes);
            await bmp.SetSourceAsync(ms.AsRandomAccessStream());
            img.Source = bmp;
        }
        catch (Exception e) when (e is System.Runtime.InteropServices.COMException or ArgumentException or IOException) { }
    }

    static byte[]? ReadOwnPicture(string full, string root)
    {
        using var h = Native.CreateFileW(full, Native.GENERIC_READ, Native.FILE_SHARE_READ, IntPtr.Zero, Native.OPEN_EXISTING,
            Native.FILE_FLAG_OPEN_REPARSE_POINT | Native.FILE_FLAG_SEQUENTIAL_SCAN, IntPtr.Zero);
        if (h.IsInvalid) return null;
        if (!Native.GetFileInformationByHandleEx(h, 9, out var tag, (uint)System.Runtime.InteropServices.Marshal.SizeOf<Native.FILE_ATTRIBUTE_TAG_INFO>())
            || (tag.FileAttributes & Native.FILE_ATTRIBUTE_REPARSE_POINT) != 0) return null;
        var buf = new char[1024];
        uint n = Native.GetFinalPathNameByHandleW(h, buf, (uint)buf.Length, 0);
        if (n == 0 || n >= buf.Length) return null;
        var final = new string(buf, 0, (int)n);
        if (final.StartsWith(@"\\?\UNC\", StringComparison.OrdinalIgnoreCase) || !final.StartsWith(@"\\?\", StringComparison.Ordinal)) return null;
        final = final[4..];
        if (!final.StartsWith(root + System.IO.Path.DirectorySeparatorChar, StringComparison.OrdinalIgnoreCase)) return null;
        using var fs = new FileStream(h, FileAccess.Read);
        if (fs.Length > 20_000_000) return null;
        var data = new byte[fs.Length];
        fs.ReadExactly(data);
        return data;
    }

    string? CheckOwnFile(string path)
    {
        try
        {
            if (m.Config.OrganismPath is not string own) return null;
            var root = System.IO.Path.TrimEndingDirectorySeparator(System.IO.Path.GetFullPath(own));
            var full = System.IO.Path.GetFullPath(path);
            if (!full.StartsWith(root + System.IO.Path.DirectorySeparatorChar, StringComparison.OrdinalIgnoreCase)) return null;
            if (Opening.NotLocal(full) != null || Opening.NotLocal(root) != null) return null;
            for (var p = full; p.Length > root.Length; p = System.IO.Path.GetDirectoryName(p) ?? root)
                if ((File.GetAttributes(p) & FileAttributes.ReparsePoint) != 0) return null;
            return full;
        }
        catch (Exception e) when (e is IOException or UnauthorizedAccessException or ArgumentException or NotSupportedException)
        {
            return null;
        }
    }

    async void RunArtifact(ArtifactAct x, Artifact a)
    {
        switch (x)
        {
            case ArtifactAct.Open:
                if (a.KeptApart || !a.IsThere) return;                          // never a received or safe-mode item
                if ((a.AppAddress ?? a.Path) is string o && o.Length > 0) OpenPath(o);
                break;
            case ArtifactAct.Reveal:
                if (a.KeptApart) return;                                        // Explorer would open it on a double-click
                if (!string.IsNullOrEmpty(a.Path)) Reveal(a.Path); else if (a.AppAddress is string u) Reveal(u);
                break;
            case ArtifactAct.Remove: await m.RemoveArtifact(a); break;
            case ArtifactAct.Details: await ShowArtifactDetails(a); break;
            case ArtifactAct.Delete:
                if (await Ask($"Delete {ArtifactText.Title(a)}?", "It is removed from this PC.", "Delete", "artifact-delete-dialog"))
                    await m.DeleteReceived(a);
                break;
        }
    }

    ContentDialog? artifactDialog;

    async Task<bool> Ask(string title, string text, string yes, string id)
    {
        if (Content.XamlRoot == null || artifactDialog != null) return false;
        artifactDialog = new ContentDialog
        {
            XamlRoot = Content.XamlRoot, Title = title, Content = new TextBlock { Text = text, TextWrapping = TextWrapping.Wrap },
            PrimaryButtonText = yes, CloseButtonText = "Cancel", DefaultButton = ContentDialogButton.Close,
        };
        AutomationProperties.SetAutomationId(artifactDialog, id);
        AutomationProperties.SetName(artifactDialog, title);
        var r = await artifactDialog.ShowAsync();
        artifactDialog = null;
        return r == ContentDialogResult.Primary;
    }

    /// Details of a received item: who shared it, what it is, the sender's note (untrusted: shown as plain cleaned text).
    async Task ShowArtifactDetails(Artifact a)
    {
        if (Content.XamlRoot == null || artifactDialog != null) return;
        var s = Stack(6);
        if (a.IsShared)
        {
            s.Children.Add(Text(ArtifactText.SharedByLine(a), 13));
            if (ArtifactText.ShortFingerprint(a.SharedByFingerprint) is string fp)
            {
                var t = Text("Their key: " + fp, 12, secondary: true, id: "artifact-fingerprint");
                ToolTipService.SetToolTip(t, ArtifactText.ShownText(a.SharedByFingerprint, 128));
                s.Children.Add(t);
            }
        }
        s.Children.Add(Text(ArtifactText.Meta(a, DateTimeOffset.UtcNow), 13, secondary: true));
        if (ArtifactText.ShownText(a.Note, 500) is string note)
        {
            s.Children.Add(Text("Their note:", 12, secondary: true));
            var t = Text(note, 13, id: "artifact-note");
            t.IsTextSelectionEnabled = true;
            s.Children.Add(t);
        }
        if (ArtifactText.Warning(a) is string w) s.Children.Add(Text(w, 12));
        s.Children.Add(Text("On this PC, shared items are kept apart: they are not opened or shown in File Explorer. A safe preview comes in a later Windows test build.", 12, secondary: true));
        artifactDialog = new ContentDialog
        {
            XamlRoot = Content.XamlRoot, Title = ArtifactText.Title(a), Content = s, CloseButtonText = "Close",
            DefaultButton = ContentDialogButton.Close,
        };
        AutomationProperties.SetAutomationId(artifactDialog, "artifact-details-dialog");
        AutomationProperties.SetName(artifactDialog, "Details: " + ArtifactText.Title(a));
        await artifactDialog.ShowAsync();
        artifactDialog = null;
    }

    void RenderFooter(string name)
    {
        footer.Children.Clear();
        footer.ColumnDefinitions.Clear();
        footer.ColumnDefinitions.Add(new ColumnDefinition { Width = GridLength.Auto });
        footer.ColumnDefinitions.Add(new ColumnDefinition { Width = GridLength.Auto });
        footer.ColumnDefinitions.Add(new ColumnDefinition { Width = new GridLength(1, GridUnitType.Star) });
        footer.ColumnDefinitions.Add(new ColumnDefinition { Width = GridLength.Auto });
        var paused = m.State?.Paused == true;
        var word = paused ? "Resume" : "Pause";
        var pause = new Button
        {
            Content = Row(6, new FontIcon { Glyph = paused ? "" : "", FontSize = 13 }, Text(word, 13)),
            IsEnabled = !(m.State?.LoopRunning == false && !paused),
            Background = new SolidColorBrush(Colors.Transparent), BorderThickness = new Thickness(0),
        };
        AutomationProperties.SetName(pause, word);
        AutomationProperties.SetAutomationId(pause, "pause");
        pause.Click += async (_, _) => await m.TogglePause();
        footer.Children.Add(pause);
        var folder = new Button
        {
            Content = Row(6, new FontIcon { Glyph = "", FontSize = 13 }, Text("Folder", 13)),
            Background = new SolidColorBrush(Colors.Transparent), BorderThickness = new Thickness(0),
        };
        AutomationProperties.SetName(folder, "Folder");
        AutomationProperties.SetAutomationId(folder, "folder");
        ToolTipService.SetToolTip(folder, $"Open {name}'s folder");
        folder.Click += (_, _) =>
        {
            if (m.Config.OrganismPath is string p) Reveal(p, folderItself: true);
            else m.Say($"{name} has no folder yet: it is not set up on this PC.");
        };
        Grid.SetColumn(folder, 1);
        footer.Children.Add(folder);

        var more = new MenuFlyout();
        void Item(string text, string id, Action a)
        {
            var it = new MenuFlyoutItem { Text = text };
            AutomationProperties.SetAutomationId(it, id);
            it.Click += (_, _) => a();
            more.Items.Add(it);
        }
        Item("Settings...", "more-settings", () => OpenSettings(SettingsFocus.None));
        Item("Advanced...", "more-advanced", () => _ = m.OpenAdvanced());
        Item("Check for Updates...", "more-updates", () => m.Say("Automatic updates come in a later Windows test build. To update now, install the next test build over this one: your tasks and settings stay."));
        more.Items.Add(new MenuFlyoutSeparator());
        Item("Quit Coherent Turtle", "more-quit", m.Quit);
        var moreBtn = new Button
        {
            Content = new FontIcon { Glyph = "", FontSize = 14 }, Flyout = more,
            Background = new SolidColorBrush(Colors.Transparent), BorderThickness = new Thickness(0),
        };
        AutomationProperties.SetName(moreBtn, "More");
        AutomationProperties.SetAutomationId(moreBtn, "more");
        if (m.State is { } s && Presenter.SpendLine(s) is string spend)
        {
            var sp = Text(spend, 11, secondary: true);
            sp.VerticalAlignment = VerticalAlignment.Center;
            sp.HorizontalAlignment = HorizontalAlignment.Right;
            Grid.SetColumn(sp, 2);
            footer.Children.Add(sp);
        }
        Grid.SetColumn(moreBtn, 3);
        footer.Children.Add(moreBtn);
    }

    // ---------- the Abandon question (a dialog inside this window, like the Mac sheet)

    async void MaybeAskAbandon()
    {
        if (m.AbandonAsk is not AbandonAsk a || a.From != "panel" || abandonDialog != null || Content.XamlRoot == null || !Shown
            || meshUiField?.IsOpen == true) return;
        // one ContentDialog at a time (WinUI throws on a second ShowAsync; check W025 m7): wait until the open one closes
        if (storyDialog != null || artifactDialog != null
            || VisualTreeHelper.GetOpenPopupsForXamlRoot(Content.XamlRoot).Any(p => p.Child is ContentDialog)) return;
        var name = m.TurtleName;
        abandonDialog = new ContentDialog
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
        if (a.Typed != null) abandonDialog.SecondaryButtonText = "Send as a New Task";
        AutomationProperties.SetAutomationId(abandonDialog, "abandon-dialog");
        AutomationProperties.SetName(abandonDialog, "Abandon this task?");
        var r = await abandonDialog.ShowAsync();
        abandonDialog = null;
        if (r == ContentDialogResult.Primary) await m.Abandon(a);
        else if (r == ContentDialogResult.Secondary && a.Typed != null) { m.CancelAbandon(a); await m.Submit(a.Typed); }
        else m.CancelAbandon(a);
    }

    // ---------- files

    /// Open a result (TurtleCore Opening): an app's address is started, then shown in the browser; a document or picture
    /// opens with the program Windows uses for it; anything that could run something is shown selected in File
    /// Explorer, never run; another computer's path is refused (it would send the Windows login there). In sample mode
    /// the decision is made the same way and recorded instead of carried out.
    async void OpenPath(string path)
    {
        var d = m.Preview ? Opening.ByName(path) : Opening.Decide(path);
        if (m.Preview)
        {
            // recorded instead of carried out; what the person is told is the same as in normal use
            _ = m.Toolkit.Run(new[] { "(app)", d.Action.ToString().ToLowerInvariant(), path });
            if (d.Action == OpenAction.Refuse) m.Say(d.Why ?? "Turtle does not open that.");
            return;
        }
        try
        {
            switch (d.Action)
            {
                case OpenAction.App:
                    if (await m.AppAddress(d.Path) is string url) Process.Start(new ProcessStartInfo(url) { UseShellExecute = true });
                    break;
                case OpenAction.Open:
                    Process.Start(new ProcessStartInfo(d.Path) { UseShellExecute = true });
                    break;
                case OpenAction.Folder: ShowInExplorer(d.Path, select: false); break;
                case OpenAction.Reveal: ShowInExplorer(d.Path, select: true); break;
                default: m.Say(d.Why ?? "Turtle does not open that."); break;
            }
        }
        catch (Exception e) when (e is System.ComponentModel.Win32Exception or InvalidOperationException)
        {
            m.Say("Windows could not open it: " + e.Message);
        }
    }

    /// Show in File Explorer: never for another computer's path or an app's address.
    void Reveal(string path, bool folderItself = false)
    {
        var d = Opening.ByName(path);
        bool no = d.Action is OpenAction.Refuse or OpenAction.App;
        if (m.Preview) _ = m.Toolkit.Run(new[] { "(app)", no ? "refuse" : folderItself ? "folder" : "reveal", path });
        if (no) { m.Say(d.Why ?? "There is no file to show."); return; }
        if (m.Preview) return;
        // the shell touches the path: only once every part of it is on this PC (review W6a r2 R1)
        string full;
        try { full = System.IO.Path.GetFullPath(d.Path); } catch (Exception) { m.Say("That is not a file name Windows allows."); return; }
        if (Opening.NotLocal(full) is string why) { m.Say(why); return; }
        ShowInExplorer(d.Path, select: !folderItself);
    }

    /// File Explorer at the folder, or at its parent with the item selected (the shell's own call: no command line,
    /// so commas and quotes in a name cannot be misread, review m15).
    void ShowInExplorer(string path, bool select)
    {
        if (!select)
        {
            var explorer = System.IO.Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.Windows), "explorer.exe");
            var psi = new ProcessStartInfo(explorer) { UseShellExecute = false };
            psi.ArgumentList.Add(path);
            try { Process.Start(psi); } catch (System.ComponentModel.Win32Exception e) { m.Say("File Explorer could not open: " + e.Message); }
            return;
        }
        if (Native.SHParseDisplayName(path, IntPtr.Zero, out var pidl, 0, out _) != 0 || pidl == IntPtr.Zero)
        {
            m.Say("That file is no longer there.");
            return;
        }
        try
        {
            int hr = Native.SHOpenFolderAndSelectItems(pidl, 0, null, 0);
            if (hr != 0) m.Say($"File Explorer could not show it (error 0x{hr:X8}).");
        }
        finally { Native.CoTaskMemFree(pidl); }
    }
}
