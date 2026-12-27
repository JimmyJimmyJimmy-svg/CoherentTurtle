using Microsoft.UI;
using Microsoft.UI.Text;
using Microsoft.UI.Windowing;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Automation;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Controls.Primitives;
using Microsoft.UI.Xaml.Input;
using Microsoft.UI.Xaml.Media;
using TurtleCore;
using Windows.Graphics;

namespace CoherentTurtle;

/// Settings (the Mac SettingsView, Views.swift, and ModelSettings.swift): its own window, like Watch. In the Mac's
/// order: Name; the snapshot password (PasswordUi); Snapshots and Safety (owner 2026-12-27: they left the Turtle
/// window; SettingsWindow.Snapshots.cs, SettingsWindow.Safety.cs); the folders the turtle may use; Model (the model in use, what this
/// PC can run, Change... = the model picker with download progress and Cancel); Turtle mesh (W7); Use your own browser
/// (W8, SettingsWindow.OwnBrowser.cs); what comes in a later Windows test
/// build; Background (start when I sign in); Spending (only with a spend line); Where things are; Start Fresh and
/// Remove. The model picker is shown in this window in place of the form (the Mac's sheet), with Done to go back.
/// Text boxes, the switch and the picker's search box are built once and kept (never moved to a new parent: W6b-1 M3);
/// lists are rebuilt only when what they show changes. Closing hides the window.
internal sealed partial class SettingsWindow : Window
{
    readonly AppModel m;
    readonly IntPtr hwnd;
    readonly Action<string, bool> reveal;
    bool quitting, built, showPicker;

    public SettingsWindow(AppModel model, string assets, Action<string, bool> reveal)
    {
        m = model;
        this.reveal = reveal;
        hwnd = WinRT.Interop.WindowNative.GetWindowHandle(this);
        Title = "Settings";
        SystemBackdrop = new MicaBackdrop();
        var ico = System.IO.Path.Combine(assets, "turtle.ico");
        if (File.Exists(ico)) AppWindow.SetIcon(ico);
        if (AppWindow.Presenter is OverlappedPresenter p) { p.IsMaximizable = false; p.IsMinimizable = true; }
        AppWindow.Closing += (_, a) =>
        {
            if (quitting) return;
            a.Cancel = true;
            AppWindow.Hide();
            showPicker = false;
            m.CloseSnapshots();                  // the snapshot pointed at from an alert is marked only while it shows
        };
        Build();
        m.Changed += () => DispatcherQueue.TryEnqueue(() => { if (AppWindow.IsVisible) Render(); });
    }

    public void ShowFor(SettingsFocus focus, PointInt32 near)
    {
        var s = (Content as FrameworkElement)?.XamlRoot?.RasterizationScale ?? Native.GetDpiForSystem() / 96.0;
        if (!AppWindow.IsVisible)
        {
            AppWindow.Resize(new SizeInt32((int)(520 * s), (int)(720 * s)));
            int x = near.X - AppWindow.Size.Width - 12;
            AppWindow.Move(new PointInt32(x >= 0 ? x : near.X, Math.Max(0, near.Y - 200)));
            // the fields show what is saved when Settings opens (a name typed and never saved is not kept)
            nameBox.Text = "";
            confirmDelete = null;
            removeOpen = freshOpen = false;
            uninstallScript = FindUninstall();
            signInState = m.StartAtSignIn;
            _ = m.LoadSettings();
            _ = m.LoadMesh();
            _ = m.LoadCapabilities();
            _ = m.ReadOwnBrowser();
            snapKey = "";
            OpenSafety();
        }
        showPicker = focus == SettingsFocus.ChooseModel;
        if (showPicker) { search.Text = ""; _ = m.Models.RefreshHub(); }
        Render();
        AppWindow.Show();
        Activate();
        Native.SetForegroundWindow(hwnd);
        // Folders / Password / Snapshots / Safety: that section in sight (after the layout has placed it)
        var target = focus switch
        {
            SettingsFocus.Folders => foldersSection,
            SettingsFocus.Password => passwordSection,
            SettingsFocus.Snapshots => snapshotsSection,
            SettingsFocus.Safety => safetySection,
            SettingsFocus.Mesh => meshSection,
            _ => (FrameworkElement?)null,
        };
        if (target != null)
            DispatcherQueue.TryEnqueue(Microsoft.UI.Dispatching.DispatcherQueuePriority.Low,
                () => target.StartBringIntoView(new BringIntoViewOptions { VerticalAlignmentRatio = 0, AnimationDesired = false }));
    }

    public void CloseForQuit()
    {
        quitting = true;
        Close();
    }

    // ---------- building blocks (as WatchWindow / TurtleWindow)

    static Brush Res(string key) =>
        Application.Current.Resources.TryGetValue(key, out var v) && v is Brush b ? b : new SolidColorBrush(Colors.Gray);

    static TextBlock Text(string s, double size = 14, bool secondary = false, bool bold = false, string? id = null, int maxLines = 0)
    {
        var t = new TextBlock { Text = s, FontSize = size, TextWrapping = TextWrapping.Wrap };
        if (secondary) t.Foreground = Res("TextFillColorSecondaryBrush");
        if (bold) t.FontWeight = FontWeights.SemiBold;
        if (maxLines > 0) { t.MaxLines = maxLines; t.TextTrimming = TextTrimming.CharacterEllipsis; }
        if (id != null) AutomationProperties.SetAutomationId(t, id);
        return t;
    }

    static TextBlock Caption(string s) => Text(s.ToUpperInvariant(), 11, secondary: true, bold: true);

    static GroupStack Stack(double spacing = 6, params UIElement[] items)
    {
        var s = new GroupStack { Spacing = spacing };
        foreach (var i in items) s.Children.Add(i);
        return s;
    }

    static GroupGrid Card(UIElement content, string? tint = null, string? id = null)
    {
        var b = new GroupGrid
        {
            Padding = new Thickness(12), CornerRadius = new CornerRadius(8), BorderThickness = new Thickness(1),
            Background = Res("CardBackgroundFillColorDefaultBrush"),
            BorderBrush = tint != null ? Res(tint) : Res("CardStrokeColorDefaultBrush"),
        };
        b.Children.Add(content);
        if (id != null) AutomationProperties.SetAutomationId(b, id);
        return b;
    }

    static FrameworkElement? FindId(DependencyObject root, string id)
    {
        if (root is UIElement u && u.Visibility != Visibility.Visible) return null;
        if (root is FrameworkElement f && AutomationProperties.GetAutomationId(f) == id) return f;
        int n = VisualTreeHelper.GetChildrenCount(root);
        for (int i = 0; i < n; i++)
            if (FindId(VisualTreeHelper.GetChild(root, i), id) is FrameworkElement x) return x;
        return null;
    }

    static bool Inside(DependencyObject d, DependencyObject host)
    {
        for (var p = d; p != null; p = VisualTreeHelper.GetParent(p)) if (ReferenceEquals(p, host)) return true;
        return false;
    }

    /// Rebuilds a section's body; the control that had the keyboard focus in it gets it back (same AutomationId), so a
    /// keyboard or screen-reader user keeps their place (as TurtleWindow.RestoreFocus).
    void Rebuild(Panel host, Func<UIElement> make)
    {
        var focused = Content?.XamlRoot is XamlRoot xr ? FocusManager.GetFocusedElement(xr) as FrameworkElement : null;
        var id = focused != null && Inside(focused, host) ? AutomationProperties.GetAutomationId(focused) : null;
        var how = focused is Control { FocusState: not FocusState.Unfocused } fc ? fc.FocusState : FocusState.Programmatic;
        host.Children.Clear();
        host.Children.Add(make());
        if (string.IsNullOrEmpty(id)) return;
        DispatcherQueue.TryEnqueue(Microsoft.UI.Dispatching.DispatcherQueuePriority.Low, () =>
        {
            if (FindId(host, id) is Control { IsEnabled: true } c) c.Focus(how);
        });
    }

    ContentDialog? askDialog;

    /// A yes/no question inside Settings (Cancel is the default).
    async Task<bool> Ask(string title, string text, string yes, string id)
    {
        if (Content?.XamlRoot == null || askDialog != null) return false;
        askDialog = new ContentDialog
        {
            XamlRoot = Content.XamlRoot, Title = title, Content = new TextBlock { Text = text, TextWrapping = TextWrapping.Wrap },
            PrimaryButtonText = yes, CloseButtonText = "Cancel", DefaultButton = ContentDialogButton.Close,
        };
        AutomationProperties.SetAutomationId(askDialog, id);
        AutomationProperties.SetName(askDialog, title);
        try { return await askDialog.ShowAsync() == ContentDialogResult.Primary; }
        finally { askDialog = null; }
    }

    static Button Btn(string label, string id, Action onClick, bool accent = false, string? help = null, string? spoken = null)
    {
        var b = new Button { Content = label, Padding = new Thickness(10, 3, 10, 4), FontSize = 12 };
        if (accent) b.Style = (Style)Application.Current.Resources["AccentButtonStyle"];
        AutomationProperties.SetAutomationId(b, id);
        AutomationProperties.SetName(b, spoken ?? label);
        if (help != null) ToolTipService.SetToolTip(b, help);
        b.Click += (_, _) => onClick();
        return b;
    }

    static StackPanel Row(double spacing, params UIElement[] items)
    {
        var s = new StackPanel { Orientation = Orientation.Horizontal, Spacing = spacing };
        foreach (var i in items) s.Children.Add(i);
        return s;
    }

    static void Show(UIElement e, bool on) => e.Visibility = on ? Visibility.Visible : Visibility.Collapsed;

    /// A section: a card with its heading, named for screen readers and the UI check ("settings-section-<key>").
    static (GroupStack Section, TextBlock Head, GroupStack Body) Section(string key, string title)
    {
        var body = new GroupStack { Spacing = 8 };
        var head = Text(title, 14, bold: true);
        var card = new GroupStack
        {
            Spacing = 8, Padding = new Thickness(14, 12, 14, 12), CornerRadius = new CornerRadius(8),
            BorderThickness = new Thickness(1), Background = Res("CardBackgroundFillColorDefaultBrush"),
            BorderBrush = Res("CardStrokeColorDefaultBrush"),
        };
        card.Children.Add(head);
        card.Children.Add(body);
        AutomationProperties.SetAutomationId(card, "settings-section-" + key);
        AutomationProperties.SetName(card, title);
        return (card, head, body);
    }

    // ---------- the parts (built once)

    readonly GroupStack form = new() { Spacing = 12, Padding = new Thickness(18) };
    readonly ScrollViewer formScroll = new();
    readonly GroupStack picker = new() { Spacing = 10, Padding = new Thickness(18) };
    readonly ScrollViewer pickerScroll = new();
    readonly Grid root = new();
    readonly TextBlock flash = Text("", 12, secondary: true, id: "settings-flash");
    readonly TextBlock error = Text("", 12, id: "settings-error");

    // Name
    readonly TextBox nameBox = new() { PlaceholderText = Presenter.DefaultName, MinWidth = 260 };
    Button nameSave = null!;
    readonly TextBlock nameHint = Text("", 12, secondary: true, id: "name-hint");
    GroupStack nameSection = null!;
    TextBlock nameHead = null!;
    // Password (the Snapshots unit's section, kept)
    readonly GroupStack passwordSection = new() { Spacing = 8 };
    // Snapshots and Safety: their bodies are rebuilt when what they show changes (SettingsWindow.Snapshots/Safety.cs)
    GroupStack snapshotsSection = null!, safetySection = null!, snapshotsBody = null!, safetyBody = null!;
    // Folders
    GroupStack foldersSection = null!;
    TextBlock foldersHead = null!;
    readonly StackPanel foldersList = new() { Spacing = 8 };
    Button addFolder = null!, checkFolders = null!;
    readonly ProgressRing foldersRing = new() { IsActive = true, Width = 14, Height = 14 };
    readonly TextBlock foldersOwn = Text("", 12, secondary: true);
    readonly TextBlock foldersNote = Text("", 12, id: "folders-note");
    string foldersKey = "";
    // Model
    readonly StackPanel modelPart = new() { Spacing = 8 };
    readonly TextBlock machineLine = Text("", 12, secondary: true, id: "machine-check");
    DownloadRow formDownload = null!;
    readonly TextBlock modelNote = Text("", 12, secondary: true, id: "model-note");
    readonly TextBlock modelError = Text("", 12, id: "model-error");
    string modelKey = "";
    // Later
    TextBlock laterText = null!;
    // Background
    readonly ToggleSwitch signIn = new();
    readonly TextBlock signInNote = Text("", 12, secondary: true, id: "sign-in-note");
    bool settingSignIn;
    /// read when Settings opens and after a change (not on every redraw: a redraw comes with every progress line)
    SignInState? signInState;
    // Spending
    GroupStack spendSection = null!;
    readonly TextBlock spendLine = Text("", 13, id: "spend-line");
    readonly TextBox spendBox = new() { PlaceholderText = "Limit in USD", Width = 140 };
    // Where things are
    readonly HyperlinkButton folderLink = new() { FontSize = 12, Padding = new Thickness(0) };
    readonly TextBlock noFolder = Text("-", 12, secondary: true);
    // Start Fresh / Remove
    readonly TextBlock freshNote = Text("", 12, secondary: true, id: "fresh-note");
    readonly GroupStack removeBox = new() { Spacing = 6 };
    readonly TextBlock removeText = Text("", 12, id: "remove-text");
    Button removeShow = null!;
    bool removeOpen, freshOpen;
    string? uninstallScript;

    // Picker
    readonly TextBox search = new() { PlaceholderText = "Search by name or account" };
    readonly StackPanel pickerHubNotes = new() { Spacing = 4 };
    readonly StackPanel pickerHubLooking = new() { Orientation = Orientation.Horizontal, Spacing = 6 };
    DownloadRow pickerDownload = null!;
    readonly TextBlock pickerError = Text("", 12, id: "picker-error");
    readonly TextBlock pickerReading = Text("", 13, secondary: true);
    readonly GroupStack pickerRec = new() { Spacing = 10 };
    readonly StackPanel recList = new() { Spacing = 10 };
    readonly CheckBox showAll = new() { FontSize = 12 };
    readonly StackPanel wontList = new() { Spacing = 10 };
    readonly GroupStack pickerHere = new() { Spacing = 10 };
    readonly StackPanel hereList = new() { Spacing = 10 };
    string pickerKey = "";
    string? confirmDelete;
    DeletePlan? plan;

    void Build()
    {
        built = true;
        AutomationProperties.SetAutomationId(form, "settings-window");
        AutomationProperties.SetName(form, "Settings");
        AutomationProperties.SetAutomationId(picker, "model-picker");
        AutomationProperties.SetName(picker, "Choose a model");
        error.Foreground = Res("SystemFillColorCriticalBrush");

        // Name
        (nameSection, nameHead, var nb) = Section("name", "Name");
        AutomationProperties.SetAutomationId(nameBox, "settings-name");
        AutomationProperties.SetName(nameBox, "Your turtle's name");
        nameBox.TextChanged += (_, _) => { m.NameDraft = nameBox.Text; UpdateName(); };
        nameBox.KeyDown += async (_, e) =>
        {
            if (e.Key != Windows.System.VirtualKey.Enter) return;
            e.Handled = true;
            if (m.NameSavable(nameBox.Text)) await SaveName();
        };
        nameSave = Btn("Save", "name-save", async () => await SaveName());
        nb.Children.Add(Row(8, nameBox, nameSave));
        nb.Children.Add(nameHint);
        form.Children.Add(nameSection);

        // Password: right under the turtle's name (owner 2026-12-25); the section is the Snapshots unit's
        AutomationProperties.SetAutomationId(passwordSection, "settings-section-password");
        AutomationProperties.SetName(passwordSection, "Password");
        passwordSection.Padding = new Thickness(14, 12, 14, 12);
        passwordSection.CornerRadius = new CornerRadius(8);
        passwordSection.BorderThickness = new Thickness(1);
        passwordSection.Background = Res("CardBackgroundFillColorDefaultBrush");
        passwordSection.BorderBrush = Res("CardStrokeColorDefaultBrush");
        passwordSection.Children.Add(PasswordUi.Section(m));
        form.Children.Add(passwordSection);

        // Snapshots, then Safety: right under the password (owner 2026-12-27; Mac 0.2.2 order)
        (snapshotsSection, _, snapshotsBody) = Section("snapshots", DnaWords.Title);
        form.Children.Add(snapshotsSection);
        (safetySection, _, safetyBody) = Section("safety", "Safety");
        form.Children.Add(safetySection);

        // Folders
        (foldersSection, foldersHead, var fb) = Section("folders", "Folders");
        AutomationProperties.SetAutomationId(foldersList, "folders-list");
        fb.Children.Add(foldersList);
        addFolder = Btn("Add Folder...", "add-folder", async () => await PickFolder());
        checkFolders = Btn("Check Access", "check-folders", async () => await m.CheckFolders(),
            help: "Turtle opens each folder in the background, the way it does when it works");
        fb.Children.Add(Row(10, addFolder, checkFolders, foldersRing));
        fb.Children.Add(foldersOwn);
        foldersNote.Foreground = Res("SystemFillColorCriticalBrush");
        fb.Children.Add(foldersNote);
        form.Children.Add(foldersSection);

        // Model
        var (modelSection, _, mb) = Section("model", "Model");
        AutomationProperties.SetAutomationId(modelPart, "model-current");
        mb.Children.Add(modelPart);
        mb.Children.Add(machineLine);
        formDownload = new DownloadRow(m, "form");
        mb.Children.Add(formDownload.Root);
        mb.Children.Add(modelNote);
        modelError.Foreground = Res("SystemFillColorCriticalBrush");
        mb.Children.Add(modelError);
        form.Children.Add(modelSection);

        // Turtle mesh (W7, SettingsWindow.Mesh.cs)
        BuildMeshSection();

        // Use your own browser (W8, SettingsWindow.OwnBrowser.cs)
        BuildOwnBrowserSection();

        // what this Windows test build does not have yet (said, never a silent gap)
        var (laterSection, _, lb) = Section("later", "More settings");
        laterText = Text("", 12, secondary: true, id: "settings-later");
        lb.Children.Add(laterText);
        form.Children.Add(laterSection);

        // Background
        var (bgSection, _, bb) = Section("background", "Background");
        AutomationProperties.SetAutomationId(signIn, "start-at-sign-in");
        signIn.Toggled += async (_, _) =>
        {
            if (settingSignIn) return;
            await m.SetStartAtSignIn(signIn.IsOn);
            signInState = m.StartAtSignIn;
            Render();
        };
        bb.Children.Add(signIn);
        bb.Children.Add(signInNote);
        form.Children.Add(bgSection);

        // Spending (only with a spend line, as on the Mac)
        (spendSection, _, var sb) = Section("spending", "Spending");
        AutomationProperties.SetAutomationId(spendBox, "spend-cap");
        AutomationProperties.SetName(spendBox, "Limit in USD");
        sb.Children.Add(spendLine);
        sb.Children.Add(Row(8, spendBox, Btn("Save", "spend-save", async () => await m.SetSpendCap(spendBox.Text), spoken: "Save the spend limit")));
        form.Children.Add(spendSection);

        // Where things are
        var (whereSection, _, wb) = Section("where", "Where things are");
        AutomationProperties.SetAutomationId(folderLink, "turtle-folder");
        folderLink.Click += (_, _) => { if (m.Config.OrganismPath is string p) reveal(p, true); };
        var where = new Grid { ColumnSpacing = 12 };
        where.ColumnDefinitions.Add(new ColumnDefinition { Width = GridLength.Auto });
        where.ColumnDefinitions.Add(new ColumnDefinition { Width = new GridLength(1, GridUnitType.Star) });
        var lbl = Text("Turtle folder", 13);
        lbl.VerticalAlignment = VerticalAlignment.Center;
        where.Children.Add(lbl);
        var val = Row(0, folderLink, noFolder);
        Grid.SetColumn(val, 1);
        where.Children.Add(val);
        wb.Children.Add(where);
        form.Children.Add(whereSection);

        // Start Fresh and Remove
        var (freshSection, freshHead, xb) = Section("fresh", "Start Fresh and Remove");
        Show(freshHead, false);                       // the Mac's last section has no heading; the name stays for readers
        xb.Children.Add(Row(8, Btn("Start Fresh...", "start-fresh", () => { freshOpen = true; Render(); })));
        xb.Children.Add(freshNote);
        removeShow = Btn("Remove Coherent Turtle...", "remove-app", () => { removeOpen = true; Render(); });
        xb.Children.Add(removeShow);
        AutomationProperties.SetAutomationId(removeBox, "remove-box");
        AutomationProperties.SetName(removeBox, "Remove Coherent Turtle?");
        removeBox.Children.Add(Text("Remove Coherent Turtle?", 13, bold: true));
        removeBox.Children.Add(removeText);
        removeBox.Children.Add(Row(8,
            Btn("Show That Folder", "remove-show-folder", () =>
            {
                if (uninstallScript != null) reveal(uninstallScript, false);
                else reveal(AppContext.BaseDirectory, true);
            }),
            Btn("Close", "remove-close", () => { removeOpen = false; Render(); })));
        xb.Children.Add(removeBox);
        form.Children.Add(freshSection);

        form.Children.Add(flash);
        form.Children.Add(error);
        formScroll.Content = form;

        // ---- the model picker (in place of the form)
        var head = new Grid();
        head.ColumnDefinitions.Add(new ColumnDefinition { Width = new GridLength(1, GridUnitType.Star) });
        head.ColumnDefinitions.Add(new ColumnDefinition { Width = GridLength.Auto });
        head.Children.Add(Text("Choose a model", 17, bold: true));
        var done = Btn("Done", "picker-done", () => { showPicker = false; confirmDelete = null; Render(); }, accent: true);
        Grid.SetColumn(done, 1);
        head.Children.Add(done);
        picker.Children.Add(head);
        picker.Children.Add(Text("Each model shows the context it will run at on this PC.", 12, secondary: true));
        picker.Children.Add(pickerHubNotes);
        pickerHubLooking.Children.Add(new ProgressRing { IsActive = true, Width = 14, Height = 14 });
        pickerHubLooking.Children.Add(Text("Looking up models on Hugging Face...", 12, secondary: true));
        picker.Children.Add(pickerHubLooking);
        AutomationProperties.SetAutomationId(search, "model-search");
        AutomationProperties.SetName(search, "Search by name or account");
        search.TextChanged += (_, _) => Render();
        picker.Children.Add(search);
        pickerDownload = new DownloadRow(m, "picker");
        picker.Children.Add(pickerDownload.Root);
        pickerError.Foreground = Res("SystemFillColorCriticalBrush");
        picker.Children.Add(pickerError);
        picker.Children.Add(pickerReading);
        // Recommended for this PC: its rows, the "don't fit" checkbox (built once, kept in place) and those rows
        AutomationProperties.SetAutomationId(pickerRec, "picker-recommended");
        AutomationProperties.SetName(pickerRec, "Recommended for this PC");
        pickerRec.Children.Add(Text("Recommended for this PC", 13, bold: true));
        pickerRec.Children.Add(recList);
        AutomationProperties.SetAutomationId(showAll, "show-wont-fit");
        AutomationProperties.SetName(showAll, "Show models that don't fit");
        showAll.Checked += (_, _) => Render();
        showAll.Unchecked += (_, _) => Render();
        pickerRec.Children.Add(showAll);
        pickerRec.Children.Add(wontList);
        picker.Children.Add(pickerRec);
        picker.Children.Add(new Border { Height = 1, Background = Res("DividerStrokeColorDefaultBrush") });
        AutomationProperties.SetAutomationId(pickerHere, "picker-here");
        AutomationProperties.SetName(pickerHere, "On this PC");
        pickerHere.Children.Add(Text("On this PC", 13, bold: true));
        pickerHere.Children.Add(hereList);
        pickerHere.Children.Add(Text("Models other apps keep on this PC, and model files you choose, come in a later Windows test build.", 12, secondary: true));
        picker.Children.Add(pickerHere);
        pickerScroll.Content = picker;

        root.Children.Add(formScroll);
        root.Children.Add(pickerScroll);
        Content = root;
    }

    // ---------- drawing

    void Render()
    {
        if (!built) return;
        var name = m.TurtleName;
        Show(formScroll, !showPicker);
        Show(pickerScroll, showPicker);
        flash.Text = m.Flash ?? "";
        Show(flash, m.Flash != null);
        error.Text = m.SettingsError ?? "";
        Show(error, m.SettingsError != null);
        if (showPicker) { RenderPicker(); return; }

        // Name
        if (nameBox.FocusState == FocusState.Unfocused && nameBox.Text != m.NameDraft) nameBox.Text = m.NameDraft;
        UpdateName();

        // Folders
        foldersHead.Text = $"Folders {name} can use";
        AutomationProperties.SetName(foldersSection, foldersHead.Text);
        RenderFolders(name);

        // Snapshots and Safety
        RenderSnapshots(name);
        RenderSafety(name);

        // Model
        RenderModel(name);

        RenderMeshSection(name);
        RenderOwnBrowserSection(name);

        laterText.Text = $"Models for each step, frontier models, pictures, the rest of what {name} can do, apps {name} built, "
            + "projects and updates come in a later Windows test build.";

        // Background
        var st = signInState ??= m.StartAtSignIn;
        settingSignIn = true;
        signIn.Header = $"Start {name} when I sign in";
        AutomationProperties.SetName(signIn, $"Start {name} when I sign in");
        if (signIn.IsOn != st.On) signIn.IsOn = st.On;
        settingSignIn = false;
        var sn = st.Note() ?? m.SignInNote;
        signInNote.Text = sn ?? "";
        Show(signInNote, sn != null);

        // Spending
        var spend = m.State is { } s ? Presenter.SpendLine(s) : null;
        Show(spendSection, spend != null);
        spendLine.Text = spend ?? "";

        // Where things are
        var org = m.Config.OrganismPath;
        folderLink.Content = org != null ? FolderText.Tilde(org) : "";
        AutomationProperties.SetName(folderLink, org != null ? $"Turtle folder: {org}" : "Turtle folder");
        ToolTipService.SetToolTip(folderLink, org);
        Show(folderLink, org != null);
        Show(noFolder, org == null);

        // Start Fresh / Remove
        freshNote.Text = freshOpen
            ? "Start Fresh on Windows comes in a later Windows test build: it moves everything into a backup folder, "
              + "then setup starts as on a new PC, and that setup comes with it."
            : $"Moves {name}'s folder, tasks and history into one backup folder (nothing is deleted), then setup starts "
              + "as on a new PC. On Windows it comes in a later Windows test build.";
        removeText.Text = $"{name} stops when you quit it. To remove Coherent Turtle: Start menu > Coherent Turtle > "
            + "\"Uninstall Coherent Turtle\""
            + (uninstallScript != null ? $" (it is also in {System.IO.Path.GetDirectoryName(uninstallScript)})" : "")
            + ". It stops Turtle first and asks before it deletes anything of yours.";
        Show(removeBox, removeOpen);
        Show(removeShow, !removeOpen);
    }

    /// "Uninstall Coherent Turtle.cmd" next to the app or one folder up (where the zip was unpacked).
    static string? FindUninstall()
    {
        var d = new DirectoryInfo(AppContext.BaseDirectory);
        for (int i = 0; i < 2 && d != null; i++, d = d.Parent)
        {
            var f = System.IO.Path.Combine(d.FullName, "Uninstall Coherent Turtle.cmd");
            if (File.Exists(f)) return f;
        }
        return null;
    }

    void UpdateName()
    {
        var typed = nameBox.Text.Trim();
        bool bad = typed.Length > 0 && Presenter.CleanName(typed) == null;
        nameSave.IsEnabled = !bad && m.NameSavable(typed);
        nameHint.Text = bad ? Presenter.NameRule
            : m.NameError ?? $"Shown in the Turtle window, notifications and messages. Leave it empty for {Presenter.DefaultName}.";
        nameHint.Foreground = bad || m.NameError != null ? Res("SystemFillColorCriticalBrush") : Res("TextFillColorSecondaryBrush");
    }

    async Task SaveName()
    {
        if (await m.SetTurtleName(nameBox.Text)) nameBox.Text = m.NameDraft;
        UpdateName();
    }

    async Task PickFolder()
    {
        var fp = new Windows.Storage.Pickers.FolderPicker { CommitButtonText = "Allow" };
        fp.FileTypeFilter.Add("*");
        WinRT.Interop.InitializeWithWindow.Initialize(fp, hwnd);
        Windows.Storage.StorageFolder? f;
        try { f = await fp.PickSingleFolderAsync(); }
        catch (Exception e) when (e is System.Runtime.InteropServices.COMException or UnauthorizedAccessException)
        {
            m.FoldersProblem("The folder picker could not open: " + e.Message);
            return;
        }
        if (f?.Path is string p && p.Length > 0) await m.AddFolder(p);
    }

    void RenderFolders(string name)
    {
        var list = m.Folders?.Folders ?? new();
        addFolder.IsEnabled = !m.CheckingFolders;
        checkFolders.IsEnabled = !m.CheckingFolders && m.Folders?.Checking != true;
        Show(checkFolders, list.Count > 0);
        Show(foldersRing, m.CheckingFolders);
        foldersOwn.Text = m.Folders?.Own is string own ? $"{name} can always use its own folder, {FolderText.Tilde(own)}." : "";
        Show(foldersOwn, m.Folders?.Own != null);
        foldersNote.Text = m.FoldersNote ?? "";
        Show(foldersNote, m.FoldersNote != null);
        var key = name + System.Text.Json.JsonSerializer.Serialize(list.Select(f => new object?[] { f.Path, f.Label, f.Access, f.CheckedBy, f.IsChecking }))
            + (m.Folders == null);
        if (key == foldersKey) return;
        foldersKey = key;
        foldersList.Children.Clear();
        int i = 0;
        foreach (var f in list)
        {
            var row = new Grid { ColumnSpacing = 8 };
            row.ColumnDefinitions.Add(new ColumnDefinition { Width = GridLength.Auto });
            row.ColumnDefinitions.Add(new ColumnDefinition { Width = new GridLength(1, GridUnitType.Star) });
            row.ColumnDefinitions.Add(new ColumnDefinition { Width = GridLength.Auto });
            row.Children.Add(new FontIcon { Glyph = "", FontSize = 15, Foreground = Res("AccentFillColorDefaultBrush"), VerticalAlignment = VerticalAlignment.Top });
            var col = new StackPanel { Spacing = 1 };
            col.Children.Add(Text(f.Name, 13));
            var path = Text(FolderText.Tilde(f.Path), 12, secondary: true);
            path.TextWrapping = TextWrapping.NoWrap;
            path.TextTrimming = TextTrimming.CharacterEllipsis;
            ToolTipService.SetToolTip(path, f.Path);
            col.Children.Add(path);
            var (t, warn) = FolderText.Access(f, name);
            if (t != null)
            {
                var at = Text(t, 12, secondary: !warn);
                if (warn) at.Foreground = Res("SystemFillColorCautionBrush");
                col.Children.Add(f.IsChecking ? Row(5, new ProgressRing { IsActive = true, Width = 12, Height = 12 }, at) : at);
            }
            Grid.SetColumn(col, 1);
            row.Children.Add(col);
            var path0 = f.Path;
            var rm = Btn("Remove", "folder-remove-" + i, async () => await m.RemoveFolder(path0),
                         help: $"{name} stops using this folder (nothing in it is changed)", spoken: $"Remove {f.Name}");
            rm.VerticalAlignment = VerticalAlignment.Top;
            Grid.SetColumn(rm, 2);
            row.Children.Add(rm);
            var g = new GroupGrid();
            AutomationProperties.SetAutomationId(g, "folder-" + i);
            AutomationProperties.SetName(g, f.Name);
            g.Children.Add(row);
            foldersList.Children.Add(g);
            i++;
        }
        if (m.Folders != null && list.Count == 0)
            foldersList.Children.Add(Text($"Add a folder to let {name} read and change the files in it.", 13, secondary: true));
    }

    // ---------- Model (ModelSection)

    void RenderModel(string name)
    {
        var mc = m.Models;
        machineLine.Text = mc.Machine is { } mach ? "This PC: " + mach.Line : mc.MachineNote ?? "Checking what this PC can run...";
        formDownload.Update();
        modelNote.Text = mc.Note ?? "";
        Show(modelNote, mc.Note != null);
        modelError.Text = mc.Error ?? "";
        Show(modelError, mc.Error != null);
        var issue = Presenter.EngineIssueOf(m.State);
        var key = System.Text.Json.JsonSerializer.Serialize(new object?[]
        {
            mc.Finder?.Current?.Id, mc.Finder?.Current?.Context, mc.Finder?.Current?.Fit.State, mc.Finder?.Current?.Source,
            mc.Finder?.SuggestionInfo?.Id, mc.Finder?.SuggestionInfo?.Text, mc.Finder?.AdviceInfo?.Text, mc.Finder == null,
            mc.FinderNote, mc.Downloading, m.State?.Now != null, issue?.Line, name,
        });
        if (key == modelKey) return;
        modelKey = key;
        modelPart.Children.Clear();
        if (issue != null)
        {
            var t = Text($"The model could not run. The model engine said: {issue.Line}", 12, id: "model-engine-issue");
            t.Foreground = Res("SystemFillColorCautionBrush");
            t.IsTextSelectionEnabled = true;
            modelPart.Children.Add(t);
        }
        if (mc.Finder?.Current is ModelFinder.Row c)
        {
            var row = new Grid { ColumnSpacing = 8 };
            row.ColumnDefinitions.Add(new ColumnDefinition { Width = new GridLength(1, GridUnitType.Star) });
            row.ColumnDefinitions.Add(new ColumnDefinition { Width = GridLength.Auto });
            var left = new StackPanel { Spacing = 3 };
            left.Children.Add(ModelLine(c, showWhy: true, id: "model-in-use"));
            if (ModelFinder.ContextLine(c.Fit, c.Context) is string cl)
                left.Children.Add(new TextBlock { Text = cl, FontSize = 12, FontWeight = FontWeights.SemiBold, Margin = new Thickness(30, 0, 0, 0) });
            row.Children.Add(left);
            bool busy = m.State?.Now != null;
            var unload = Btn("Unload", "model-unload", async () => await mc.Unload(),
                help: busy ? $"{name} is working on a task with this model; unload it when the task ends."
                           : "Stop the model now: its memory goes back to your apps. The next task loads it again.");
            unload.IsEnabled = !busy && c.Source != "server";
            var change = Btn("Change...", "model-change", OpenPicker);
            var btns = Row(6, unload, change);
            btns.VerticalAlignment = VerticalAlignment.Top;
            Grid.SetColumn(btns, 1);
            row.Children.Add(btns);
            modelPart.Children.Add(row);
        }
        else
        {
            var row = new Grid { ColumnSpacing = 8 };
            row.ColumnDefinitions.Add(new ColumnDefinition { Width = new GridLength(1, GridUnitType.Star) });
            row.ColumnDefinitions.Add(new ColumnDefinition { Width = GridLength.Auto });
            row.Children.Add(Text(mc.Finder == null ? (mc.FinderNote ?? "Reading the models...") : "No model yet.", 13, secondary: true, id: "model-none"));
            var find = Btn("Find Models...", "model-change", OpenPicker);
            Grid.SetColumn(find, 1);
            row.Children.Add(find);
            modelPart.Children.Add(row);
        }
        if (mc.Finder?.SuggestionInfo is ModelFinder.Suggestion sg) modelPart.Children.Add(SuggestionCard(sg));
        if (mc.Finder?.AdviceInfo is { Kind: "small_steps", Text: string adv })
            modelPart.Children.Add(Row(6, new FontIcon { Glyph = "", FontSize = 12 }, Text(adv, 12, secondary: true)));
    }

    void OpenPicker()
    {
        showPicker = true;
        confirmDelete = null;
        search.Text = "";
        _ = m.Models.RefreshHub();
        Render();
    }

    UIElement SuggestionCard(ModelFinder.Suggestion s)
    {
        var card = new GroupStack { Spacing = 6, Padding = new Thickness(10), CornerRadius = new CornerRadius(8), Background = Res("SubtleFillColorSecondaryBrush") };
        AutomationProperties.SetAutomationId(card, "model-suggestion");
        AutomationProperties.SetName(card, s.Title);
        card.Children.Add(Row(6, new FontIcon { Glyph = "", FontSize = 13 }, Text(s.Title, 13, bold: true)));
        if (s.Text != null) card.Children.Add(Text(s.Text, 13));
        var row = Row(8);
        if (s.Id is string id)
        {
            // a measured setup names its context; the fit rule's pick keeps following this PC's fit
            var b = Btn(s.ButtonLabel, "suggestion-use", async () => await m.UseModel(id, s.Why == "advisor" ? s.StartContext : null));
            b.IsEnabled = !m.Models.Downloading;
            row.Children.Add(b);
        }
        if (s.DownloadGb is double gb && s.Here != true) row.Children.Add(Text(Presenter.Printf(gb, 1) + " GB download", 12, secondary: true));
        card.Children.Add(row);
        card.Children.Add(Text("Turtle never switches by itself.", 12, secondary: true));
        return card;
    }

    static readonly Windows.UI.Color[] Tones =
    {
        Windows.UI.Color.FromArgb(255, 0x1F, 0x9E, 0x93), Colors.RoyalBlue, Colors.DarkOrange, Colors.MediumPurple,
        Colors.HotPink, Colors.Indigo, Colors.SeaGreen, Colors.SaddleBrown,
    };

    /// One model: our neutral family badge, its name, the fit chip with the facts, and why it does not fit.
    static UIElement ModelLine(ModelFinder.Row r, bool showWhy, string? id = null)
    {
        var g = new Grid { ColumnSpacing = 8 };
        g.ColumnDefinitions.Add(new ColumnDefinition { Width = GridLength.Auto });
        g.ColumnDefinitions.Add(new ColumnDefinition { Width = new GridLength(1, GridUnitType.Star) });
        var badge = new Border
        {
            Width = 22, Height = 22, CornerRadius = new CornerRadius(6), VerticalAlignment = VerticalAlignment.Top,
            Background = new SolidColorBrush(r.Badge.Tone >= 0 ? Tones[r.Badge.Tone % Tones.Length] : Colors.Gray),
            Child = new TextBlock
            {
                Text = r.Badge.Initial, FontSize = 12, FontWeight = FontWeights.SemiBold, Foreground = new SolidColorBrush(Colors.White),
                HorizontalAlignment = HorizontalAlignment.Center, VerticalAlignment = VerticalAlignment.Center,
            },
        };
        ToolTipService.SetToolTip(badge, r.Badge.Label);
        AutomationProperties.SetName(badge, r.Badge.Label);
        g.Children.Add(badge);
        var col = new StackPanel { Spacing = 2 };
        var friendly = Presenter.FriendlyName(r.Name);
        var title = Text(friendly, 13, id: id);
        title.TextWrapping = TextWrapping.NoWrap;
        title.TextTrimming = TextTrimming.CharacterEllipsis;
        ToolTipService.SetToolTip(title, r.Name);
        col.Children.Add(title);
        var tone = r.Fit.State switch
        {
            "fits" => "SystemFillColorSuccessBrush",
            "tight" => "SystemFillColorCautionBrush",
            "wont_fit" => "SystemFillColorCriticalBrush",
            _ => "TextFillColorSecondaryBrush",
        };
        var chip = new Border
        {
            BorderThickness = new Thickness(1), CornerRadius = new CornerRadius(8), Padding = new Thickness(6, 0, 6, 1),
            BorderBrush = Res(tone), Child = new TextBlock { Text = r.Fit.Label, FontSize = 11, FontWeight = FontWeights.SemiBold, Foreground = Res(tone) },
        };
        if (!string.IsNullOrEmpty(r.Fit.Why)) ToolTipService.SetToolTip(chip, r.Fit.Why);
        var facts = Text(r.Facts, 12, secondary: true);
        facts.TextWrapping = TextWrapping.NoWrap;
        facts.TextTrimming = TextTrimming.CharacterEllipsis;
        col.Children.Add(Row(6, chip, facts));
        if (showWhy && r.Fit.State != "fits" && !string.IsNullOrEmpty(r.Fit.Why)) col.Children.Add(Text(r.Fit.Why!, 12, secondary: true));
        Grid.SetColumn(col, 1);
        g.Children.Add(col);
        return g;
    }

    // ---------- the model picker (ModelPickerSheet, "use" mode)

    void RenderPicker()
    {
        var mc = m.Models;
        pickerDownload.Update();
        pickerError.Text = mc.Error ?? "";
        Show(pickerError, mc.Error != null);
        Show(pickerHubLooking, mc.HubLooking);
        var notes = mc.Finder?.HubNotes ?? new();
        if (!pickerHubNotes.Children.OfType<TextBlock>().Select(t => t.Text).SequenceEqual(notes))
        {
            pickerHubNotes.Children.Clear();
            foreach (var n in notes) pickerHubNotes.Children.Add(Text(n, 12, secondary: true));
        }
        var rows = ModelFinder.Filter(mc.Finder?.Rows ?? new(), search.Text);
        var key = System.Text.Json.JsonSerializer.Serialize(rows.Select(r => new object?[]
            {
                r.Id, r.Name, r.Source, r.Here, r.InUse, r.Fit.State, r.Fit.Context, r.Fit.Why, r.Facts, r.SourceLine, r.Deletable,
                r.OtherSizes?.Select(o => o.Id + "|" + o.Label + "|" + o.Runs),
            }))
            + search.Text + showAll.IsChecked + mc.Downloading + confirmDelete + plan?.Sentence + (mc.Finder == null) + mc.FinderNote;
        if (key == pickerKey) return;
        pickerKey = key;
        pickerReading.Text = mc.FinderNote ?? "Reading the models...";
        Show(pickerReading, mc.Finder == null);

        var get = ModelFinder.ToGet(rows);
        recList.Children.Clear();
        if (get.Runs.Count == 0)
            recList.Children.Add(Text(search.Text.Trim().Length == 0 ? "No other model to download fits this PC." : "No model to download matches that.", 13, secondary: true));
        foreach (var r in get.Runs) recList.Children.Add(PickerRow(r));
        Show(showAll, get.WontRun.Count > 0);
        showAll.Content = $"Show models that don't fit ({get.WontRun.Count})";
        wontList.Children.Clear();
        if (showAll.IsChecked == true) foreach (var r in get.WontRun) wontList.Children.Add(PickerRow(r));

        var here = rows.Where(r => r.IsHere).ToList();
        hereList.Children.Clear();
        if (here.Count == 0)
            hereList.Children.Add(Text(search.Text.Trim().Length == 0 ? "No model downloaded yet." : "No model on this PC matches that.", 13, secondary: true));
        foreach (var r in here) hereList.Children.Add(PickerRow(r));
    }

    /// One model in the picker: the model line, the context it runs at here, who made it, and its buttons.
    UIElement PickerRow(ModelFinder.Row r)
    {
        var mc = m.Models;
        var g = new GroupGrid { ColumnSpacing = 8 };
        AutomationProperties.SetAutomationId(g, "model-row-" + r.Id);
        AutomationProperties.SetName(g, Presenter.FriendlyName(r.Name));
        g.ColumnDefinitions.Add(new ColumnDefinition { Width = new GridLength(1, GridUnitType.Star) });
        g.ColumnDefinitions.Add(new ColumnDefinition { Width = GridLength.Auto });
        var left = new StackPanel { Spacing = 3 };
        left.Children.Add(ModelLine(r, showWhy: true));
        if (ModelFinder.ContextLine(r.Fit) is string cl)
        {
            var t = new TextBlock { Text = cl, FontSize = 12, FontWeight = FontWeights.SemiBold, Margin = new Thickness(30, 0, 0, 0) };
            if (!r.Fit.Runs) t.Foreground = Res("TextFillColorSecondaryBrush");
            left.Children.Add(t);
        }
        if (r.SourceLine is string src) left.Children.Add(new TextBlock { Text = src, FontSize = 12, Foreground = Res("TextFillColorSecondaryBrush"), Margin = new Thickness(30, 0, 0, 0) });
        g.Children.Add(left);
        var right = new StackPanel { Spacing = 4, HorizontalAlignment = HorizontalAlignment.Right, VerticalAlignment = VerticalAlignment.Top };
        var friendly = Presenter.FriendlyName(r.Name);
        if (r.Here)
        {
            if (r.InUse) right.Children.Add(Text("In use", 12, secondary: true, id: "model-inuse-" + r.Id));
            else if (confirmDelete != r.Id)
            {
                var use = Btn("Use", "model-use-" + r.Id, async () => await UseFromPicker(r.Id), spoken: "Use " + friendly,
                              help: r.Fit.Runs ? null : r.Fit.Why);
                use.IsEnabled = r.Fit.Runs && !mc.Downloading;
                var del = Btn(r.Source == "imported" ? "Forget..." : "Delete...", "model-delete-" + r.Id, async () => await AskDelete(r.Id),
                              spoken: (r.Source == "imported" ? "Forget " : "Delete ") + friendly);
                del.IsEnabled = r.Deletable;
                right.Children.Add(Row(6, use, del));
            }
        }
        else
        {
            if (r.Fit.Runs)
            {
                var dl = Btn("Download and Use", "model-use-" + r.Id, async () => await UseFromPicker(r.Id), spoken: "Download and use " + friendly);
                dl.IsEnabled = !mc.Downloading;
                right.Children.Add(dl);
            }
            if (r.OtherSizes is { Count: > 0 } others)
            {
                var menu = new MenuFlyout();
                foreach (var o in others)
                {
                    var it = new MenuFlyoutItem { Text = o.Label, IsEnabled = o.Runs && !mc.Downloading };
                    AutomationProperties.SetAutomationId(it, "model-size-" + o.Id);
                    var oid = o.Id;
                    it.Click += async (_, _) => await UseFromPicker(oid);
                    menu.Items.Add(it);
                }
                var sizes = new DropDownButton { Content = "Other sizes", Flyout = menu, FontSize = 12, Padding = new Thickness(10, 3, 10, 4) };
                AutomationProperties.SetAutomationId(sizes, "model-sizes-" + r.Id);
                AutomationProperties.SetName(sizes, "Other sizes of " + friendly);
                right.Children.Add(sizes);
            }
        }
        Grid.SetColumn(right, 1);
        g.Children.Add(right);
        if (confirmDelete == r.Id && plan != null)
        {
            // the question inside the row (the Mac's DeleteModelSheet)
            var q = new GroupStack { Spacing = 6, Padding = new Thickness(10), CornerRadius = new CornerRadius(6), Background = Res("SubtleFillColorSecondaryBrush") };
            AutomationProperties.SetAutomationId(q, "model-delete-question");
            AutomationProperties.SetName(q, plan.Title);
            q.Children.Add(Text(plan.Title, 13, bold: true));
            q.Children.Add(Text(plan.Sentence, 12));
            var row = Row(8);
            row.Children.Add(Btn(plan.Ok ? "Cancel" : "OK", "model-delete-cancel", () => { confirmDelete = null; plan = null; Render(); }));
            if (plan.Ok)
            {
                var id = plan.Id;
                row.Children.Add(Btn(plan.ConfirmLabel, "model-delete-confirm", async () =>
                {
                    confirmDelete = null;
                    plan = null;
                    Render();
                    await mc.Delete(id);
                }, accent: true));
            }
            q.Children.Add(row);
            var wrap = new GroupStack { Spacing = 6 };
            AutomationProperties.SetAutomationId(wrap, "model-row-" + r.Id);
            AutomationProperties.SetName(wrap, friendly);
            AutomationProperties.SetAutomationId(g, "model-row-main-" + r.Id);
            wrap.Children.Add(g);
            wrap.Children.Add(q);
            return wrap;
        }
        return g;
    }

    async Task UseFromPicker(string id)
    {
        if (await m.UseModel(id)) { showPicker = false; Render(); }
    }

    async Task AskDelete(string id)
    {
        var p = await m.Models.PlanDelete(id);
        if (p == null) return;
        plan = p;
        confirmDelete = id;
        Render();
    }

    /// A download in progress: bar, "1.2 of 5.3 GB · About 4 minutes left", and Cancel (what was downloaded is kept).
    /// One for the form and one for the picker: each built once.
    sealed class DownloadRow
    {
        readonly AppModel m;
        public GroupStack Root { get; } = new() { Spacing = 4 };
        readonly ProgressBar bar = new() { Maximum = 1 };
        readonly TextBlock text = new() { FontSize = 12 };
        readonly Button cancel;

        public DownloadRow(AppModel model, string where)
        {
            m = model;
            AutomationProperties.SetAutomationId(Root, "download-" + where);
            AutomationProperties.SetName(Root, "Download");
            text.Foreground = Res("TextFillColorSecondaryBrush");
            AutomationProperties.SetAutomationId(text, "download-text-" + where);
            cancel = Btn("Cancel", "download-cancel-" + where, () => m.Models.CancelDownload(), spoken: "Cancel the download");
            var g = new Grid();
            g.ColumnDefinitions.Add(new ColumnDefinition { Width = new GridLength(1, GridUnitType.Star) });
            g.ColumnDefinitions.Add(new ColumnDefinition { Width = GridLength.Auto });
            g.Children.Add(text);
            Grid.SetColumn(cancel, 1);
            g.Children.Add(cancel);
            Root.Children.Add(bar);
            Root.Children.Add(g);
            Root.Visibility = Visibility.Collapsed;
        }

        public void Update()
        {
            var mc = m.Models;
            Root.Visibility = mc.Downloading ? Visibility.Visible : Visibility.Collapsed;
            if (!mc.Downloading) return;
            var p = mc.Download;
            bar.IsIndeterminate = p?.Fraction == null;
            bar.Value = p?.Fraction ?? 0;
            var line = p?.Text ?? "Starting the download...";
            text.Text = line;
            AutomationProperties.SetName(bar, "Downloading " + Presenter.FriendlyName(mc.DownloadItem ?? "the model") + ": " + line);
        }
    }
}
