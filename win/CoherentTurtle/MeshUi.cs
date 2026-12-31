using Microsoft.UI;
using Microsoft.UI.Text;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Automation;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Controls.Primitives;
using Microsoft.UI.Xaml.Media;
using Microsoft.UI.Xaml.Shapes;
using TurtleCore;
using Windows.System;

namespace CoherentTurtle;

/// The Turtle mesh's views on Windows (W7): one connection's row (the mesh menu and Settings > Turtle mesh), the
/// message view, New Connection (the one consent first when it is needed), What we share, the Share view and Shared
/// With. Each is a dialog inside the window that asked (the Mac's sheets); every button runs one toolkit verb through
/// the AppModel. Words are the Mac's (mac/Sources/CoherentTurtle/Mesh*.swift, ShareViews.swift) with "this PC".
/// What another turtle wrote is cleaned first (ArtifactText.ShownText, MeshMenu.CleanMessage) and shown as plain text.
/// Everything here runs on the UI thread (event handlers, awaits that come back to it, DispatcherQueue timers).
internal sealed class MeshUi
{
    readonly AppModel m;
    readonly Func<XamlRoot?> root;
    readonly Action<double>? ensureRoom;
    readonly Action? opened, closed;
    ContentDialog? open;

    /// `root`: the window's XamlRoot; `ensureRoom`: makes the window at least this tall for a dialog (the Turtle window
    /// sizes to its content); `opened`: a dialog is about to show (the mesh menu closes itself).
    /// `closed`: the dialog went (the window fits its content again).
    public MeshUi(AppModel model, Func<XamlRoot?> root, Action<double>? ensureRoom = null, Action? opened = null, Action? closed = null)
    {
        m = model;
        this.root = root;
        this.ensureRoom = ensureRoom;
        this.opened = opened;
        this.closed = closed;
    }

    public bool IsOpen => open != null;

    // ---------- building blocks

    internal static Brush Res(string key) =>
        Application.Current.Resources.TryGetValue(key, out var v) && v is Brush b ? b : new SolidColorBrush(Colors.Gray);

    internal static TextBlock Text(string s, double size = 13, bool secondary = false, bool bold = false, string? id = null, int maxLines = 0)
    {
        var t = new TextBlock { Text = s, FontSize = size, TextWrapping = TextWrapping.Wrap };
        if (secondary) t.Foreground = Res("TextFillColorSecondaryBrush");
        if (bold) t.FontWeight = FontWeights.SemiBold;
        if (maxLines > 0) { t.MaxLines = maxLines; t.TextTrimming = TextTrimming.CharacterEllipsis; }
        if (id != null) AutomationProperties.SetAutomationId(t, id);
        return t;
    }

    static TextBlock Red(string s, string? id = null)
    {
        var t = Text(s, 12, id: id);
        t.Foreground = Res("SystemFillColorCriticalBrush");
        AutomationProperties.SetLiveSetting(t, Microsoft.UI.Xaml.Automation.Peers.AutomationLiveSetting.Assertive);
        return t;
    }

    internal static Button Btn(string label, string id, Action onClick, bool accent = false, string? help = null, string? spoken = null)
    {
        var b = new Button { Content = label, Padding = new Thickness(10, 3, 10, 4), FontSize = 12 };
        if (accent) b.Style = (Style)Application.Current.Resources["AccentButtonStyle"];
        AutomationProperties.SetAutomationId(b, id);
        AutomationProperties.SetName(b, spoken ?? label);
        if (help != null) { ToolTipService.SetToolTip(b, help); AutomationProperties.SetHelpText(b, help); }
        b.Click += (_, _) => onClick();
        return b;
    }

    static GroupStack Stack(double spacing, params UIElement[] items)
    {
        var s = new GroupStack { Spacing = spacing };
        foreach (var i in items) s.Children.Add(i);
        return s;
    }

    static StackPanel Row(double spacing, params UIElement[] items)
    {
        var s = new StackPanel { Orientation = Orientation.Horizontal, Spacing = spacing };
        foreach (var i in items) s.Children.Add(i);
        return s;
    }

    internal static Ellipse Dot(string dot)
    {
        var e = new Ellipse
        {
            Width = 8, Height = 8, VerticalAlignment = VerticalAlignment.Center,
            Fill = Res(dot switch { "green" => "SystemFillColorSuccessBrush", "yellow" => "SystemFillColorCautionBrush", _ => "TextFillColorTertiaryBrush" }),
        };
        AutomationProperties.SetAccessibilityView(e, Microsoft.UI.Xaml.Automation.Peers.AccessibilityView.Raw);
        return e;
    }

    /// The small count on the Mesh button and on a connection ("1" for one unread message).
    internal static GroupGrid Badge(int n, string id)
    {
        var t = Text(MeshMenu.Badge(n) ?? "", 11, bold: true, id: id);
        t.Foreground = Res("TextOnAccentFillColorPrimaryBrush");
        t.HorizontalAlignment = HorizontalAlignment.Center;
        AutomationProperties.SetName(t, MeshMenu.UnreadLine(n) ?? "");
        var g = new GroupGrid
        {
            MinWidth = 18, Height = 18, CornerRadius = new CornerRadius(9), Padding = new Thickness(5, 0, 5, 0),
            Background = Res("AccentFillColorDefaultBrush"), VerticalAlignment = VerticalAlignment.Center,
        };
        g.Children.Add(t);
        t.VerticalAlignment = VerticalAlignment.Center;
        return g;
    }

    /// Shows a dialog inside the window (one at a time: a second one, or one while another dialog of the window is up,
    /// is not shown). Returns the result, or None when it could not show.
    async Task<ContentDialogResult> Show(ContentDialog d, string id, string name, double room = 560)
    {
        var xr = root();
        if (xr == null || open != null) return ContentDialogResult.None;
        if (VisualTreeHelper.GetOpenPopupsForXamlRoot(xr).Any(p => p.Child is ContentDialog)) return ContentDialogResult.None;
        opened?.Invoke();
        ensureRoom?.Invoke(room);
        d.XamlRoot = xr;
        AutomationProperties.SetAutomationId(d, id);
        AutomationProperties.SetName(d, name);
        open = d;
        try { return await d.ShowAsync(); }
        catch (Exception e) when (e is System.Runtime.InteropServices.COMException or InvalidOperationException) { return ContentDialogResult.None; }
        finally { open = null; closed?.Invoke(); }
    }

    // ---------- one connection (the mesh menu and Settings > Turtle mesh)

    /// A connection: dot, name, what state it is in, unread count; Ping and Message... as direct buttons (MeshMenu.Quick);
    /// the "..." menu with the rest (Send Message, What we share, Pause/Resume, Remove), its ID and last answer.
    public UIElement LinkRow(MeshLink l, string prefix, Action? beforeDialog = null)
    {
        var name = MeshMenu.Name(l);
        var grid = new GroupGrid { ColumnSpacing = 8 };
        grid.ColumnDefinitions.Add(new ColumnDefinition { Width = GridLength.Auto });
        grid.ColumnDefinitions.Add(new ColumnDefinition { Width = new GridLength(1, GridUnitType.Star) });
        grid.ColumnDefinitions.Add(new ColumnDefinition { Width = GridLength.Auto });
        grid.Children.Add(Dot(MeshMenu.Dot(l)));
        var words = Stack(1);
        var top = Row(6, Text(MeshMenu.NameLine(l), 13, bold: true, maxLines: 1));
        int unread = Math.Max(0, Math.Min(99, l.Unread ?? 0));
        if (unread > 0) top.Children.Add(Badge(unread, $"{prefix}-unread-{l.Id}"));
        words.Children.Add(top);
        var state = MeshMenu.StateLine(l) + (l.Verified == true ? " · Paired by code" : "");
        words.Children.Add(Text(state, 11, secondary: true, maxLines: 1));
        if (l.State is "paused" or "blocked" && ArtifactText.ShownText(l.Note, 160) is string note)
        {
            var t = Text(note, 11, maxLines: 2);
            t.Foreground = Res("SystemFillColorCautionBrush");
            words.Children.Add(t);
        }
        if (l.State == "live" && l.ReadsMessages != true && !l.JimmyOnly)
            words.Children.Add(Text("Messages need Turtle 0.1.7 on their computer", 11, secondary: true, maxLines: 2));
        Grid.SetColumn(words, 1);
        grid.Children.Add(words);

        var buttons = Row(4);
        foreach (var q in MeshMenu.Quick(l))
        {
            if (q == MeshQuick.Ping)
                buttons.Children.Add(Btn("Ping", $"{prefix}-ping-{l.Id}", async () => await m.Ping(l), help: $"Check that {name} answers", spoken: "Ping " + name));
            else
                buttons.Children.Add(Btn("Message...", $"{prefix}-message-{l.Id}", async () => { beforeDialog?.Invoke(); await OpenMessages(l); },
                    accent: unread > 0, help: $"Read and write messages with {name}", spoken: "Message " + name + (unread > 0 ? ", " + MeshMenu.UnreadLine(unread) : "")));
        }
        var menu = new MenuFlyout();
        var items = MeshMenu.More(l);
        for (int i = 0; i < items.Count; i++)
        {
            var a = items[i];
            if (a is MeshContactAction.Pause or MeshContactAction.Resume && i > 0) menu.Items.Add(new MenuFlyoutSeparator());
            var it = new MenuFlyoutItem { Text = MeshContactMenu.Title(a) };
            AutomationProperties.SetAutomationId(it, $"{prefix}-act-{a.ToString().ToLowerInvariant()}-{l.Id}");
            ToolTipService.SetToolTip(it, MeshContactMenu.Explain(a));
            it.Click += async (_, _) => { beforeDialog?.Invoke(); await Act(a, l); };
            menu.Items.Add(it);
        }
        if (ArtifactText.ShortFingerprint(l.Fingerprint) is string fp)
        {
            menu.Items.Add(new MenuFlyoutSeparator());
            menu.Items.Add(new MenuFlyoutItem { Text = "ID " + fp, IsEnabled = false });
        }
        if (MeshMenu.When(l.LastPong) is string w) menu.Items.Add(new MenuFlyoutItem { Text = "Last answered " + w, IsEnabled = false });
        var more = new Button
        {
            Content = new FontIcon { Glyph = "", FontSize = 13 }, Flyout = menu, Padding = new Thickness(6, 3, 6, 3),
            Background = new SolidColorBrush(Colors.Transparent), BorderThickness = new Thickness(0),
        };
        AutomationProperties.SetName(more, "Actions for " + name);
        AutomationProperties.SetAutomationId(more, $"{prefix}-more-{l.Id}");
        ToolTipService.SetToolTip(more, "Actions for " + name);
        buttons.Children.Add(more);
        buttons.VerticalAlignment = VerticalAlignment.Center;
        Grid.SetColumn(buttons, 2);
        grid.Children.Add(buttons);
        AutomationProperties.SetAutomationId(grid, $"{prefix}-link-{l.Id}");
        AutomationProperties.SetName(grid, name + ", " + MeshMenu.StateLine(l) + (unread > 0 ? ", " + MeshMenu.UnreadLine(unread) : ""));
        if (MeshMenu.When(l.LastPong) is string lw) ToolTipService.SetToolTip(grid, "Last answered " + lw);
        return grid;
    }

    async Task Act(MeshContactAction a, MeshLink l)
    {
        switch (a)
        {
            case MeshContactAction.SendMessage: await OpenMessages(l); break;
            case MeshContactAction.ShowShared: await ShowShared(l); break;
            case MeshContactAction.Remove:
                if (await Confirm($"Remove {MeshMenu.Name(l)}?", "Your turtle forgets this contact. Your record keeps what happened.", "Remove", "mesh-remove-dialog"))
                    await m.MeshContact(a, l);
                break;
            default: await m.MeshContact(a, l); break;
        }
    }

    public async Task<bool> Confirm(string title, string text, string yes, string id)
    {
        var d = new ContentDialog
        {
            Title = title, Content = new TextBlock { Text = text, TextWrapping = TextWrapping.Wrap },
            PrimaryButtonText = yes, CloseButtonText = "Cancel", DefaultButton = ContentDialogButton.Close,
        };
        return await Show(d, id, title, 300) == ContentDialogResult.Primary;
    }

    // ---------- messages with one turtle (MeshMessagesSheet)

    /// What you both sent (newest last) and a box for a short message; new messages show within a few seconds while
    /// it is open. Opening it reads them, so the unread badge goes.
    /// Message...: messages are new in 0.1.7, so when the one consent is out of date it is asked first, then the
    /// messages open (Mac 0.2.3 MeshBar messageAfterConsent). Closing the consent without a yes opens nothing.
    public async Task OpenMessages(MeshLink l)
    {
        if (m.Mesh is { On: true } s && !s.ConsentIsCurrent)
        {
            await ShowConnect(connect: false);
            await m.LoadMesh();
            if (m.Mesh?.ConsentIsCurrent != true) return;
            l = m.Mesh?.Links.FirstOrDefault(x => x.Id == l.Id) ?? l;
        }
        await ShowMessages(l);
    }

    public async Task ShowMessages(MeshLink l)
    {
        var name = MeshMenu.Name(l);
        MeshMessages? reply = null;
        string? problem = null;
        bool busy = false;
        var history = new GroupStack { Spacing = 8 };
        AutomationProperties.SetAutomationId(history, "mesh-messages");
        AutomationProperties.SetName(history, "Messages with " + name);
        var scroll = new ScrollViewer { Content = history, MinHeight = 160, MaxHeight = 300 };
        var box = new TextBox
        {
            PlaceholderText = "Message", AcceptsReturn = true, TextWrapping = TextWrapping.Wrap, MinHeight = 56, MaxHeight = 120,
        };
        AutomationProperties.SetAutomationId(box, "mesh-message-box");
        AutomationProperties.SetName(box, "Message to " + name);
        var left = Text("", 11, secondary: true, id: "mesh-message-left");
        var send = Btn("Send", "mesh-message-send", () => { }, accent: true, help: "Send (Ctrl+Enter)", spoken: "Send message to " + name);
        var sendRow = new Grid();
        sendRow.ColumnDefinitions.Add(new ColumnDefinition { Width = new GridLength(1, GridUnitType.Star) });
        sendRow.ColumnDefinitions.Add(new ColumnDefinition { Width = GridLength.Auto });
        sendRow.Children.Add(left);
        left.VerticalAlignment = VerticalAlignment.Center;
        Grid.SetColumn(send, 1);
        sendRow.Children.Add(send);
        var cannot = Text("", 12, secondary: true, id: "mesh-message-cannot");
        var problemText = Red("", "mesh-message-problem");
        var content = Stack(10, scroll, box, sendRow, cannot, problemText);
        content.Width = 340;
        int shown = -1;

        void Draw()
        {
            var msgs = reply?.Messages ?? new();
            if (msgs.Count != shown)
            {
                shown = msgs.Count;
                history.Children.Clear();
                if (reply != null && msgs.Count == 0) history.Children.Add(Text("No messages yet.", 13, secondary: true));
                for (int i = 0; i < msgs.Count; i++)
                {
                    var x = msgs[i];
                    var words = Text(MeshMenu.MessageText(x, name), 13, id: $"mesh-msg-{i}");
                    words.IsTextSelectionEnabled = true;
                    var bubble = new GroupGrid
                    {
                        Padding = new Thickness(10, 6, 10, 6), CornerRadius = new CornerRadius(10), MaxWidth = 280,
                        Background = Res(x.Mine ? "AccentFillColorTertiaryBrush" : "SubtleFillColorSecondaryBrush"),
                        HorizontalAlignment = x.Mine ? HorizontalAlignment.Right : HorizontalAlignment.Left,
                    };
                    if (x.Mine) words.Foreground = Res("TextOnAccentFillColorPrimaryBrush");
                    bubble.Children.Add(words);
                    var when = MeshMenu.When(x.At) is string w ? (x.Mine ? "You, " : name + ", ") + w : (x.Mine ? "You" : name);
                    var at = Text(when, 10, secondary: true);
                    at.HorizontalAlignment = bubble.HorizontalAlignment;
                    var one = Stack(2, bubble, at);
                    AutomationProperties.SetName(one, (x.Mine ? "You" : name) + ": " + MeshMenu.MessageText(x, name));
                    history.Children.Add(one);
                }
                scroll.UpdateLayout();
                scroll.ChangeView(null, scroll.ScrollableHeight, null, true);
            }
            bool canSend = reply?.CanSend ?? l.ReadsMessages == true;
            box.Visibility = sendRow.Visibility = canSend ? Visibility.Visible : Visibility.Collapsed;
            cannot.Visibility = canSend ? Visibility.Collapsed : Visibility.Visible;
            cannot.Text = ArtifactText.ShownText(reply?.WhyNot, 300) ?? $"{name} needs Turtle 0.1.7 or later to read messages.";
            var n = MeshContactMenu.BytesLeft(box.Text);
            left.Text = n >= 0 ? $"Only these words are sent. {n} left." : $"Too long by {-n}.";
            left.Foreground = Res(n >= 0 ? "TextFillColorSecondaryBrush" : "SystemFillColorCriticalBrush");
            send.IsEnabled = !busy && box.Text.Trim().Length > 0 && n >= 0;
            problemText.Text = problem ?? "";
            problemText.Visibility = problem != null ? Visibility.Visible : Visibility.Collapsed;
        }

        // one refresh at a time (a sync can take long on a slow relay); only the newest started answer is drawn
        bool refreshing = false;
        int refreshSeq = 0;
        async Task Refresh(bool sync)
        {
            if (refreshing && sync) return;
            refreshing = true;
            int mine = ++refreshSeq;
            try
            {
                var (v, e) = await m.LoadMessages(l, sync);
                if (mine != refreshSeq) return;
                if (v != null) reply = v; else if (e != null) problem = e;
                Draw();
            }
            finally { if (mine == refreshSeq) refreshing = false; }
        }

        async Task Send()
        {
            if (busy || box.Text.Trim().Length == 0 || MeshContactMenu.BytesLeft(box.Text) < 0) return;
            busy = true;
            problem = null;
            Draw();
            var e = await m.SendMessage(l, box.Text);
            busy = false;
            if (e != null) { problem = e; Draw(); return; }
            box.Text = "";
            await Refresh(sync: false);
        }

        send.Click += async (_, _) => await Send();
        box.TextChanged += (_, _) => Draw();
        box.KeyDown += async (_, e) =>
        {
            if (e.Key != VirtualKey.Enter) return;
            var ctrl = Microsoft.UI.Input.InputKeyboardSource.GetKeyStateForCurrentThread(VirtualKey.Control).HasFlag(Windows.UI.Core.CoreVirtualKeyStates.Down);
            if (!ctrl) return;
            e.Handled = true;
            await Send();
        };
        var d = new ContentDialog { Title = name, Content = content, CloseButtonText = "Done", DefaultButton = ContentDialogButton.None };
        var timer = d.DispatcherQueue.CreateTimer();
        timer.Interval = TimeSpan.FromSeconds(5);
        timer.Tick += async (_, _) => { if (!busy && !refreshing) await Refresh(sync: !m.Preview); };
        d.Opened += async (_, _) => { timer.Start(); await Refresh(sync: false); box.Focus(FocusState.Programmatic); };
        d.Closed += (_, _) => timer.Stop();
        Draw();
        await Show(d, "mesh-messages-dialog", "Messages with " + name);
        timer.Stop();
    }

    // ---------- New Connection (with the one consent first when needed)

    enum Stage { Consent, Choose, Invite, Join, Done }

    /// A part of a dialog shown only at its stage. Input controls are built once and stay in the tree (only shown or
    /// hidden): moving a text box or list to a new parent on every redraw lost focus and typing (W6b-1 M3).
    static void Vis(UIElement e, bool on) => e.Visibility = on ? Visibility.Visible : Visibility.Collapsed;

    /// Turn Mesh On... (consent only) or New Connection... (consent if needed, then Invite or Join).
    public async Task ShowConnect(bool connect = true)
    {
        var s = m.Mesh;
        bool needConsent = s?.ConsentIsCurrent != true;
        if (!connect && !needConsent) { await m.MeshOn(); return; }        // agreed already: just on again
        var stage = needConsent ? Stage.Consent : Stage.Choose;
        bool oneLine = s is { On: true, ConsentCurrent: false };
        MeshConsentText? consent = null;
        string? problem = null, code = null, pairing = null, doneName = null;
        bool doneVerified = false, busy = false, copied = false;
        var d = new ContentDialog { DefaultButton = ContentDialogButton.Primary };
        var timer = d.DispatcherQueue.CreateTimer();
        timer.Interval = TimeSpan.FromSeconds(3);

        // consent
        var consentReading = Row(6, new ProgressRing { IsActive = true, Width = 14, Height = 14 }, Text("Reading...", 12, secondary: true));
        var consentLines = Stack(6);
        var nameBox = new TextBox { PlaceholderText = "Name others see", Text = s?.MeName ?? m.TurtleName, Header = "Name others see" };
        AutomationProperties.SetAutomationId(nameBox, "mesh-consent-name");
        var consentDetails = Stack(8);
        var exp = new Expander
        {
            Header = "Learn more", Content = new ScrollViewer { Content = Stack(8, nameBox, consentDetails), MaxHeight = 220 },
            HorizontalAlignment = HorizontalAlignment.Stretch, HorizontalContentAlignment = HorizontalAlignment.Stretch,
        };
        AutomationProperties.SetAutomationId(exp, "mesh-consent-more");
        var consentPart = Stack(10, consentReading, consentLines, exp);
        // choose
        Button Big(string label, string glyph, string id, string help)
        {
            var b = new Button
            {
                Content = Stack(6, new FontIcon { Glyph = glyph, FontSize = 24 }, Text(label, 14, bold: true)),
                HorizontalAlignment = HorizontalAlignment.Stretch, HorizontalContentAlignment = HorizontalAlignment.Center, MinHeight = 84,
            };
            AutomationProperties.SetAutomationId(b, id);
            AutomationProperties.SetName(b, label);
            AutomationProperties.SetHelpText(b, help);
            ToolTipService.SetToolTip(b, help);
            return b;
        }
        var inviteBtn = Big("Invite", "", "mesh-invite", "Make a one-time code to send to the other person");
        var joinBtn = Big("Join", "", "mesh-join", "Use a code someone sent you");
        var choosePart = new Grid { ColumnSpacing = 12 };
        choosePart.ColumnDefinitions.Add(new ColumnDefinition { Width = new GridLength(1, GridUnitType.Star) });
        choosePart.ColumnDefinitions.Add(new ColumnDefinition { Width = new GridLength(1, GridUnitType.Star) });
        choosePart.Children.Add(inviteBtn);
        Grid.SetColumn(joinBtn, 1);
        choosePart.Children.Add(joinBtn);
        // invite
        var codeText = Text("", 22, id: "mesh-code");
        codeText.FontFamily = new FontFamily("Consolas");
        codeText.IsTextSelectionEnabled = true;
        var copy = Btn("Copy", "mesh-code-copy", () => { }, help: "Copy the code to send it", spoken: "Copy the code");
        var codeLine = new GroupGrid { Padding = new Thickness(12), CornerRadius = new CornerRadius(8), Background = Res("SubtleFillColorSecondaryBrush") };
        codeLine.ColumnDefinitions.Add(new ColumnDefinition { Width = new GridLength(1, GridUnitType.Star) });
        codeLine.ColumnDefinitions.Add(new ColumnDefinition { Width = GridLength.Auto });
        codeLine.Children.Add(codeText);
        copy.VerticalAlignment = VerticalAlignment.Center;
        Grid.SetColumn(copy, 1);
        codeLine.Children.Add(copy);
        var codeShown = Stack(10, codeLine,
            Text("Send it to the other person in a way you trust. Works once, for 10 minutes.", 12, secondary: true),
            Row(6, new ProgressRing { IsActive = true, Width = 14, Height = 14 }, Text("Waiting…", 12, secondary: true, id: "mesh-code-waiting")));
        var codeMaking = new ProgressRing { IsActive = true, Width = 18, Height = 18, HorizontalAlignment = HorizontalAlignment.Left };
        var invitePart = Stack(10, codeShown, codeMaking);
        // join
        var codeBox = new TextBox { PlaceholderText = "Code", FontFamily = new FontFamily("Consolas"), FontSize = 16 };
        AutomationProperties.SetAutomationId(codeBox, "mesh-join-code");
        AutomationProperties.SetName(codeBox, "Code");
        var joinRing = new ProgressRing { IsActive = true, Width = 16, Height = 16, HorizontalAlignment = HorizontalAlignment.Left };
        var joinPart = Stack(10, Text("Paste the code the other person sent you.", 12, secondary: true), codeBox, joinRing);
        // done
        var doneText = Text("", 15, bold: true, id: "mesh-connected");
        var doneVerifiedText = Text("Paired by code: only someone who had the code could answer it. To be sure it reached the right person, compare your IDs with them.", 12, secondary: true);
        var doneMine = Text("", 12, secondary: true);
        var donePart = Stack(10, Row(10, new FontIcon { Glyph = "", FontSize = 26, Foreground = Res("SystemFillColorSuccessBrush") }, doneText), doneVerifiedText, doneMine);
        var problemText = Red("", "mesh-connect-problem");
        var body = Stack(10, consentPart, choosePart, invitePart, joinPart, donePart, problemText);
        body.Width = 340;

        void Draw()
        {
            Vis(consentPart, stage == Stage.Consent);
            Vis(choosePart, stage == Stage.Choose);
            Vis(invitePart, stage == Stage.Invite);
            Vis(joinPart, stage == Stage.Join);
            Vis(donePart, stage == Stage.Done);
            d.PrimaryButtonText = "";
            switch (stage)
            {
                case Stage.Consent:
                    d.Title = "Turtle mesh";
                    d.CloseButtonText = "Not Now";
                    Vis(consentReading, consent == null && problem == null);
                    Vis(exp, consent != null);
                    if (consent != null) d.PrimaryButtonText = oneLine ? "Agree" : "Turn On";
                    break;
                case Stage.Choose:
                    d.Title = "New connection";
                    d.CloseButtonText = "Cancel";
                    inviteBtn.IsEnabled = joinBtn.IsEnabled = !busy;
                    break;
                case Stage.Invite:
                    d.Title = "Invite";
                    d.CloseButtonText = "Done";
                    codeText.Text = code ?? "";
                    copy.Content = copied ? "Copied" : "Copy";
                    Vis(codeShown, code != null);
                    Vis(codeMaking, code == null && problem == null);
                    break;
                case Stage.Join:
                    d.Title = "Join";
                    d.CloseButtonText = "Cancel";
                    Vis(joinRing, busy);
                    d.PrimaryButtonText = "Connect";
                    break;
                case Stage.Done:
                    d.Title = "Connected";
                    d.CloseButtonText = "Done";
                    doneText.Text = $"Connected to {ArtifactText.ShownText(doneName, 40) ?? "the other turtle"}";
                    Vis(doneVerifiedText, doneVerified);
                    doneMine.Text = ArtifactText.ShortFingerprint(m.Mesh?.MeFingerprint) is string mine ? "Your ID " + mine : "";
                    Vis(doneMine, doneMine.Text.Length > 0);
                    break;
            }
            d.IsPrimaryButtonEnabled = !busy && (stage != Stage.Join || codeBox.Text.Trim().Length > 0);
            problemText.Text = problem ?? "";
            Vis(problemText, problem != null);
        }

        void FillConsent()
        {
            consentLines.Children.Clear();
            consentDetails.Children.Clear();
            if (consent == null) return;
            if (oneLine) consentLines.Children.Add(Text(consent.NewLine ?? "", 13, id: "mesh-consent-line"));
            else for (int i = 0; i < consent.Lines.Count; i++) consentLines.Children.Add(Text(consent.Lines[i], 13, id: $"mesh-consent-line-{i}"));
            foreach (var (title, sections) in consent.Details)
            {
                consentDetails.Children.Add(Text(title, 13, bold: true));
                foreach (var (h, t) in sections) consentDetails.Children.Add(Stack(2, Text(h, 12, bold: true), Text(t, 12, secondary: true)));
            }
        }

        async Task MakeCode()
        {
            busy = true;
            Draw();
            var (c, id, e) = await m.MeshInvite();
            busy = false;
            code = c;
            pairing = id;
            problem = e;
            Draw();
            if (code != null) timer.Start();
        }

        copy.Click += (_, _) =>
        {
            if (code == null) return;
            if (m.Preview) _ = m.Toolkit.Run(new[] { "(app)", "copy", code });
            else
            {
                var dp = new Windows.ApplicationModel.DataTransfer.DataPackage();
                dp.SetText(code);
                try { Windows.ApplicationModel.DataTransfer.Clipboard.SetContent(dp); }
                catch (Exception e) when (e is System.Runtime.InteropServices.COMException or UnauthorizedAccessException) { }
            }
            copied = true;
            Draw();
        };
        inviteBtn.Click += async (_, _) => { if (busy) return; stage = Stage.Invite; problem = null; code = null; copied = false; Draw(); await MakeCode(); };
        joinBtn.Click += (_, _) => { if (busy) return; stage = Stage.Join; problem = null; Draw(); codeBox.Focus(FocusState.Programmatic); };
        timer.Tick += async (_, _) =>
        {
            if (stage != Stage.Invite || pairing == null || busy) return;
            busy = true;
            try
            {
                var (link, gone) = await m.MeshInviteCheck(pairing);
                if (stage != Stage.Invite) return;
                if (link != null) { timer.Stop(); doneName = link.Name; doneVerified = true; stage = Stage.Done; }
                else if (gone) { timer.Stop(); code = null; problem = "The code wasn't used in time. Make a new one."; stage = Stage.Choose; }
            }
            finally { busy = false; Draw(); }
        };
        codeBox.TextChanged += (_, _) => Draw();
        d.PrimaryButtonClick += async (_, a) =>
        {
            a.Cancel = true;                  // the dialog stays: the next step shows in it
            if (busy) return;
            var def = a.GetDeferral();
            try
            {
                busy = true;
                problem = null;
                Draw();
                if (stage == Stage.Consent && consent != null)
                {
                    var n = nameBox.Text.Trim();
                    bool ok = await m.AgreeAll(consent, n.Length == 0 ? m.TurtleName : n);
                    busy = false;
                    if (!ok) { problem = (m.MeshNote ?? "That didn't work.").Replace("That didn't work: ", ""); m.ClearMeshNote(); }
                    else if (connect) stage = Stage.Choose;
                    else { d.Hide(); return; }
                }
                else if (stage == Stage.Join)
                {
                    var (name, verified, e) = await m.MeshJoin(codeBox.Text);
                    busy = false;
                    if (e != null) problem = e;
                    else { doneName = name; doneVerified = verified; stage = Stage.Done; }
                }
            }
            finally { busy = false; Draw(); def.Complete(); }
        };
        d.Closed += (_, _) => timer.Stop();
        d.Content = new ScrollViewer { Content = body };
        Draw();
        if (needConsent)
            d.Opened += async (_, _) =>
            {
                var (t, e) = await m.LoadConsent();
                consent = t;
                problem = e;
                FillConsent();
                Draw();
            };
        await Show(d, "mesh-connect-dialog", connect ? "New connection" : "Turtle mesh");
        timer.Stop();
    }

    // ---------- what we share with one turtle (MeshSharedSheet)

    public async Task ShowShared(MeshLink l)
    {
        var name = MeshMenu.Name(l);
        var body = new GroupStack { Spacing = 8, Width = 340 };
        body.Children.Add(new ProgressRing { IsActive = true, Width = 16, Height = 16, HorizontalAlignment = HorizontalAlignment.Left });
        var d = new ContentDialog { Title = "You and " + name, Content = new ScrollViewer { Content = body }, CloseButtonText = "Done" };
        bool asking = false;
        string? askProblem = null;

        void Fill(System.Text.Json.Nodes.JsonObject? r, string? e)
        {
            body.Children.Clear();
            if (r == null) { body.Children.Add(Red(e ?? "That couldn't be read.", "mesh-shared-problem")); return; }
            string? S(string k) => r[k] is System.Text.Json.Nodes.JsonValue v && v.TryGetValue<string>(out var s) ? s : null;
            int I(string k) => r[k] is System.Text.Json.Nodes.JsonValue v && v.TryGetValue<int>(out var n) ? n : 0;
            void Line(string head, string val)
            {
                var g = new Grid { ColumnSpacing = 12 };
                g.ColumnDefinitions.Add(new ColumnDefinition { Width = new GridLength(120) });
                g.ColumnDefinitions.Add(new ColumnDefinition { Width = new GridLength(1, GridUnitType.Star) });
                g.Children.Add(Text(head, 12, secondary: true));
                var t = Text(val, 12);
                Grid.SetColumn(t, 1);
                g.Children.Add(t);
                body.Children.Add(g);
            }
            Line("Connected", S("carrier") == "internet" ? "Over the internet, paired by code" : "Through a shared folder");
            if (ArtifactText.ShownText(S("their_version"), 20) is string tv) Line("Their Turtle", tv);
            if (MeshMenu.When(S("last_seen")) is string ls) Line("Last heard from", ls);
            Line("Messages", $"{I("messages_sent")} sent, {I("messages_received")} received");
            body.Children.Add(Text("What travels between you", 13, bold: true));
            if (r["what_travels"] is System.Text.Json.Nodes.JsonArray wt)
                foreach (var x in wt)
                    if (x is System.Text.Json.Nodes.JsonValue xv && xv.TryGetValue<string>(out var s) && ArtifactText.ShownText(s, 200) is string ss)
                        body.Children.Add(Text("✓ " + ss, 12));
            if (ArtifactText.ShownText(S("never"), 300) is string nv) body.Children.Add(Text("Never: " + nv, 12, secondary: true));
            body.Children.Add(Text("Projects you share", 13, bold: true));
            body.Children.Add(Text("Projects come in a later Windows test build.", 12, secondary: true));
            if (l.State != "contact")
            {
                body.Children.Add(Text("Shared items", 13, bold: true));
                var info = m.Shares?.Links.GetValueOrDefault(l.Id);
                var ask = new CheckBox { Content = "Ask me before receiving shared items", IsChecked = info?.AskFirst == true, IsEnabled = info != null && !asking };
                AutomationProperties.SetAutomationId(ask, "mesh-ask-first");
                ask.Click += async (_, _) =>
                {
                    asking = true;
                    askProblem = await m.SetAskFirst(l.Id, ask.IsChecked == true);
                    asking = false;
                    Fill(r, null);
                };
                body.Children.Add(ask);
                if (m.Shares?.AutoReceive == false) body.Children.Add(Text(Share.WaitsForAccept, 11, secondary: true));
                if (info?.ReadsShares == false) body.Children.Add(Text($"{name} needs Turtle 0.2 to share items with you.", 11, secondary: true));
                if (askProblem != null) body.Children.Add(Red(askProblem));
            }
        }

        d.Opened += async (_, _) =>
        {
            await m.LoadShares();
            var (r, e) = await m.LoadShared(l);
            Fill(r, e);
        };
        await Show(d, "mesh-shared-dialog", "You and " + name);
    }

    // ---------- Share (ShareSheet) and Shared With (ShareStatusSheet)

    /// To whom, an optional note, and exactly what leaves (hidden details removed unless kept), what they can and cannot
    /// do with it. Send starts the share; the view closes and Artifacts says "Sharing with <name>".
    public async Task ShowShare(Artifact a)
    {
        var title = ArtifactText.Title(a);
        SharePrepare? p = null;
        string? problem = null, to = null;
        bool keep = false, loading = false, busy = false, filling = false;
        var d = new ContentDialog { Title = "Share " + title, CloseButtonText = "Cancel", DefaultButton = ContentDialogButton.Primary };
        // built once; only the text parts are rebuilt (input controls stay in the tree: W6b-1 M3)
        var loadingRow = Row(6, new ProgressRing { IsActive = true, Width = 14, Height = 14 }, Text("Getting a copy ready...", 12, secondary: true, id: "share-loading"));
        var hint = Text("", 13, secondary: true, id: "share-hint");
        var pick = new ComboBox { HorizontalAlignment = HorizontalAlignment.Stretch, Header = "Share with" };
        AutomationProperties.SetAutomationId(pick, "share-to");
        AutomationProperties.SetName(pick, "Share with");
        var whyNots = Stack(3);
        var noteBox = new TextBox { PlaceholderText = "Note (optional)", AcceptsReturn = true, TextWrapping = TextWrapping.Wrap, MaxHeight = 90 };
        AutomationProperties.SetAutomationId(noteBox, "share-note");
        AutomationProperties.SetName(noteBox, "Note (optional)");
        var noteLeft = Text("", 11, secondary: true, id: "share-note-left");
        var leavesText = Stack(5);
        var keepBox = new CheckBox { Content = "Keep hidden details", FontSize = 12 };
        AutomationProperties.SetAutomationId(keepBox, "share-keep");
        ToolTipService.SetToolTip(keepBox, "Off: details like the place a photo was taken or the author's name are removed from the copy");
        var cantText = Text("", 11);
        cantText.Foreground = Res("SystemFillColorCautionBrush");
        var leaves = new GroupGrid { Padding = new Thickness(10), CornerRadius = new CornerRadius(8), Background = Res("SubtleFillColorSecondaryBrush") };
        leaves.Children.Add(Stack(5, Text("What leaves your PC", 12, bold: true), leavesText, keepBox, cantText));
        AutomationProperties.SetAutomationId(leaves, "share-leaves");
        AutomationProperties.SetName(leaves, "What leaves your PC");
        var canCol = Stack(3);
        var cannotCol = Stack(3);
        var two = new Grid { ColumnSpacing = 12 };
        two.ColumnDefinitions.Add(new ColumnDefinition { Width = new GridLength(1, GridUnitType.Star) });
        two.ColumnDefinitions.Add(new ColumnDefinition { Width = new GridLength(1, GridUnitType.Star) });
        two.Children.Add(canCol);
        Grid.SetColumn(cannotCol, 1);
        two.Children.Add(cannotCol);
        var sendWhy = Text("", 11, secondary: true, id: "share-why-not-send");
        var ring = new ProgressRing { IsActive = true, Width = 14, Height = 14, HorizontalAlignment = HorizontalAlignment.Left };
        var problemText = Red("", "share-problem");
        var ready = Stack(10, pick, whyNots, Stack(3, noteBox, noteLeft), leaves, two, sendWhy);
        var body = Stack(10, loadingRow, hint, ready, ring, problemText);
        body.Width = 360;

        string? SendProblem() => p == null ? "Getting a copy ready..." : Share.SendProblem(p, to, noteBox.Text);

        void Buttons()
        {
            var n = Share.BytesLeft(noteBox.Text);
            noteLeft.Text = n >= 0 ? $"Sent with the item. {n} left." : $"Too long by {-n}.";
            noteLeft.Foreground = Res(n >= 0 ? "TextFillColorSecondaryBrush" : "SystemFillColorCriticalBrush");
            bool canChoose = p != null && Share.NoRecipientHint(p) == null;
            d.PrimaryButtonText = canChoose ? "Send" : "";
            d.IsPrimaryButtonEnabled = canChoose && !busy && !loading && SendProblem() == null;
            var why = p != null && canChoose && p.CanSend && to != null ? SendProblem() : null;
            sendWhy.Text = why ?? "";
            Vis(sendWhy, why != null);
        }

        void Draw()
        {
            Vis(loadingRow, p == null && problem == null);
            Vis(ready, p != null);
            Vis(ring, (loading && p != null) || busy);
            problemText.Text = problem ?? "";
            Vis(problemText, problem != null);
            hint.Text = p != null ? Share.NoRecipientHint(p) ?? "" : "";
            Vis(hint, hint.Text.Length > 0);
            if (p != null)
            {
                bool choose = Share.NoRecipientHint(p) == null;
                Vis(pick, choose);
                filling = true;
                pick.Items.Clear();
                if (choose)
                    foreach (var r in p.Recipients)
                    {
                        var it = new ComboBoxItem { Content = Share.RecipientLine(r), Tag = r.Id, IsEnabled = r.Can };
                        AutomationProperties.SetAutomationId(it, "share-to-" + r.Id);
                        pick.Items.Add(it);
                        if (r.Id == to) pick.SelectedItem = it;
                    }
                filling = false;
                whyNots.Children.Clear();
                if (choose)
                    foreach (var r in p.Recipients.Where(r => !r.Can))
                        whyNots.Children.Add(Text(Share.Name(r) + ": " + (ArtifactText.ShownText(r.WhyNot, 200) ?? "can't receive now."), 11, secondary: true));
                leavesText.Children.Clear();
                leavesText.Children.Add(Text(Share.FileLine(p), 13, id: "share-file"));
                if (Share.RealPathNote(p, a.Path) is string rp) leavesText.Children.Add(Text(rp, 11, secondary: true, maxLines: 2));
                foreach (var s in p.Leaves) if (ArtifactText.ShownText(s, 300) is string ls) leavesText.Children.Add(Text("· " + ls, 11, secondary: true));
                if (Share.RemovedLine(p) is string rm) leavesText.Children.Add(Text(rm, 11, id: "share-removed"));
                if (Share.KeptLine(p) is string kp) { var t = Text(kp, 11); t.Foreground = Res("SystemFillColorCautionBrush"); leavesText.Children.Add(t); }
                keepBox.IsChecked = keep;
                keepBox.IsEnabled = !loading && !busy;
                cantText.Text = !p.CanSend ? ArtifactText.ShownText(p.WhyNot, 300) ?? "" : "";
                Vis(cantText, cantText.Text.Length > 0);
                void Col(GroupStack c, string head, List<string> items, string mark)
                {
                    c.Children.Clear();
                    c.Children.Add(Text(head, 11, secondary: true));
                    foreach (var s in items) if (ArtifactText.ShownText(s, 200) is string x) c.Children.Add(Text(mark + " " + x, 11));
                }
                Col(canCol, "They can", p.TheyCan, "✓");
                Col(cannotCol, "They cannot", p.TheyCannot, "✗");
            }
            Buttons();
        }

        async Task Load()
        {
            loading = true;
            Draw();
            var (v, e) = await m.PrepareShare(a, keep);
            loading = false;
            if (v != null) { p = v; to = Share.DefaultRecipient(v, to); problem = null; }
            else problem = e;
            Draw();
        }

        pick.SelectionChanged += (_, _) =>
        {
            if (filling) return;
            to = (pick.SelectedItem as ComboBoxItem)?.Tag as string;
            Buttons();
        };
        noteBox.TextChanged += (_, _) => Buttons();
        keepBox.Click += async (_, _) => { keep = keepBox.IsChecked == true; await Load(); };
        d.PrimaryButtonClick += async (_, args) =>
        {
            args.Cancel = true;
            if (p == null || to == null || busy || SendProblem() != null) return;
            var def = args.GetDeferral();
            try
            {
                busy = true;
                problem = null;
                Draw();
                var e = await m.SendShare(a, p, to, noteBox.Text, keep);
                busy = false;
                if (e != null) { problem = e; Draw(); return; }
                d.Hide();
            }
            finally { busy = false; def.Complete(); }
        };
        d.Content = new ScrollViewer { Content = body };
        d.Opened += async (_, _) => await Load();
        Draw();
        m.ShareViewOpen = true;
        try { await Show(d, "share-dialog", "Share " + title, 620); }
        finally { m.ShareViewOpen = false; }
    }

    /// Who an artifact was shared with and how far it got: Withdraw while it has not reached them, "Ask <name> to
    /// delete their copy" once it has (asked first, inside the view).
    public async Task ShowShareStatus(Artifact a)
    {
        var body = new GroupStack { Spacing = 8, Width = 340 };
        string? problem = null, busy = null, asking = null;
        var d = new ContentDialog { Title = ArtifactText.Title(a), Content = new ScrollViewer { Content = body }, CloseButtonText = "Done" };

        void Draw()
        {
            body.Children.Clear();
            body.Children.Add(Text("Shared with", 13, bold: true));
            var rows = Share.Outgoing(m.Shares, a.Id);
            if (rows.Count == 0) body.Children.Add(Text("Not shared with anyone yet.", 12, secondary: true));
            foreach (var o in rows)
            {
                var who = ArtifactText.ShownText(o.Name, 40) ?? "them";
                var line = Stack(4, Text(Share.OutLine(o), 12, id: "share-out-" + o.Offer));
                if (asking == o.Offer)
                {
                    line.Children.Add(Text(Share.DeleteConfirm, 11, secondary: true));
                    line.Children.Add(Row(6,
                        Btn("Cancel", "share-ask-cancel-" + o.Offer, () => { asking = null; Draw(); }),
                        Btn("Ask to Delete", "share-ask-yes-" + o.Offer, () => Do(o, true), accent: true)));
                }
                else if (Share.CanWithdraw(o))
                    line.Children.Add(Btn("Withdraw", "share-withdraw-" + o.Offer, () => Do(o, false), help: "Stop sending it. Nothing has reached them yet."));
                else if (Share.CanAskDelete(o))
                    line.Children.Add(Btn($"Ask {who} to delete their copy", "share-ask-" + o.Offer, () => { asking = o.Offer; Draw(); }, help: Share.DeleteConfirm));
                if (busy != null) foreach (var b in line.Children.OfType<StackPanel>().SelectMany(r => r.Children.OfType<Button>())) b.IsEnabled = false;
                body.Children.Add(line);
            }
            if (problem != null) body.Children.Add(Red(problem));
        }

        async void Do(ShareList.Out o, bool delete)
        {
            busy = o.Offer;
            asking = null;
            Draw();
            problem = await m.WithdrawShare(o, delete);
            busy = null;
            Draw();
        }

        d.Opened += async (_, _) => { await m.LoadShares(); Draw(); };
        Draw();
        m.ShareViewOpen = true;
        try { await Show(d, "share-status-dialog", "Shared with: " + ArtifactText.Title(a)); }
        finally { m.ShareViewOpen = false; }
    }

    // ---------- Shared with me: items waiting for your Accept or on their way (ShareIncomingSection)

    /// Cards for items another turtle wants to share (Accept / Decline) or that are arriving (a bar, Stop), and a
    /// short line for those that did not arrive in the last 7 days. Null when there is nothing to show.
    public UIElement? Incoming(Action redraw, HashSet<string> busy)
    {
        var cards = Share.IncomingCards(m.Shares);
        var ended = Share.IncomingEnded(m.Shares, DateTimeOffset.UtcNow).Take(10).ToList();
        if (cards.Count == 0 && ended.Count == 0) return null;
        var p = Stack(6);
        AutomationProperties.SetAutomationId(p, "share-incoming");
        AutomationProperties.SetName(p, "Shared with you");
        foreach (var r in cards)
        {
            var c = Stack(5);
            var head = Text(Share.CardLine(r), 13, bold: true, maxLines: 2, id: "share-in-" + r.Offer);
            if (ArtifactText.ShortFingerprint(r.Fingerprint) is string fp) ToolTipService.SetToolTip(head, "Their ID " + fp);
            c.Children.Add(head);
            if (ArtifactText.ShownText(r.Note, 500) is string note)
            {
                var n = new GroupGrid { Padding = new Thickness(6), CornerRadius = new CornerRadius(6), Background = Res("SubtleFillColorSecondaryBrush") };
                n.Children.Add(Text(note, 12));
                c.Children.Add(n);
            }
            bool b = busy.Count > 0;
            async void Answer(bool accept)
            {
                busy.Add(r.Offer);
                redraw();
                var e = await m.AnswerShare(r, accept);
                busy.Remove(r.Offer);
                if (e != null) m.Say(e);
                redraw();
            }
            if (r.State == "ask")
            {
                var g = new Grid { ColumnSpacing = 6 };
                g.ColumnDefinitions.Add(new ColumnDefinition { Width = new GridLength(1, GridUnitType.Star) });
                g.ColumnDefinitions.Add(new ColumnDefinition { Width = GridLength.Auto });
                g.Children.Add(Text("It will be kept apart from your files.", 11, secondary: true));
                var btns = Row(6,
                    Btn("Decline", "share-decline-" + r.Offer, () => Answer(false), spoken: "Decline " + Share.InTitle(r)),
                    Btn("Accept", "share-accept-" + r.Offer, () => Answer(true), accent: true, spoken: "Accept " + Share.InTitle(r)));
                foreach (var x in btns.Children.OfType<Button>()) x.IsEnabled = !b;
                Grid.SetColumn(btns, 1);
                g.Children.Add(btns);
                c.Children.Add(g);
            }
            else
            {
                var bar = new ProgressBar { Minimum = 0, Maximum = 1, Value = Share.Progress(r) };
                AutomationProperties.SetName(bar, "Arriving: " + Share.InTitle(r));
                c.Children.Add(bar);
                var g = new Grid();
                g.ColumnDefinitions.Add(new ColumnDefinition { Width = new GridLength(1, GridUnitType.Star) });
                g.ColumnDefinitions.Add(new ColumnDefinition { Width = GridLength.Auto });
                g.Children.Add(Text(ArtifactText.ShownText(r.StateWords, 60) ?? "Arriving", 11, secondary: true));
                if (r.State == "fetching")
                {
                    var stop = Btn("Stop", "share-stop-" + r.Offer, () => Answer(false), help: "Stop receiving it. The sender is told you declined.");
                    stop.IsEnabled = !b;
                    Grid.SetColumn(stop, 1);
                    g.Children.Add(stop);
                }
                c.Children.Add(g);
            }
            var card = new GroupGrid { Padding = new Thickness(8), CornerRadius = new CornerRadius(9), Background = Res("SubtleFillColorSecondaryBrush") };
            card.Children.Add(c);
            p.Children.Add(card);
        }
        foreach (var r in ended) p.Children.Add(Text(Share.EndedLine(r, DateTimeOffset.UtcNow), 11, secondary: true));
        return p;
    }
}
