using Microsoft.UI.Text;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Automation;
using Microsoft.UI.Xaml.Automation.Peers;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Media;
using TurtleCore;

namespace CoherentTurtle;

/// The snapshot password (Mac PasswordControls, PasswordSettingsSection and DNASecretSheet): shown in Settings right
/// under the turtle's name (owner 2026-12-25) and in Snapshots. Set, change or remove it; type it to restore a
/// protected snapshot. Setting and changing it first show the toolkit's severe warning and need its sentence typed
/// exactly. There is no skip and nothing is remembered: the password goes to the toolkit on stdin only.
internal static class PasswordUi
{
    static Brush Res(string key) =>
        Application.Current.Resources.TryGetValue(key, out var v) && v is Brush b ? b : new SolidColorBrush(Microsoft.UI.Colors.Gray);

    static Button Btn(string label, string id, string? help = null)
    {
        var b = new Button { Content = label, Padding = new Thickness(10, 3, 10, 4), FontSize = 12 };
        AutomationProperties.SetName(b, label);
        AutomationProperties.SetAutomationId(b, id);
        if (help != null) ToolTipService.SetToolTip(b, help);
        return b;
    }

    /// The Settings section (signature shared with the Settings unit): the password's state, its buttons, the note, and
    /// a way to Snapshots, where the password is used.
    public static UIElement Section(AppModel m) => Section(m, inSnapshots: false);

    /// The password's state and its buttons (Set / Change / Remove). Updates itself in place while it is on screen.
    public static UIElement Section(AppModel m, bool inSnapshots)
    {
        var state = new TextBlock { FontSize = 13, TextWrapping = TextWrapping.Wrap };
        AutomationProperties.SetAutomationId(state, "password-state");
        var lockIcon = new FontIcon { Glyph = "", FontSize = 13 };
        AutomationProperties.SetAccessibilityView(lockIcon, Microsoft.UI.Xaml.Automation.Peers.AccessibilityView.Raw);
        var stateRow = new StackPanel { Orientation = Orientation.Horizontal, Spacing = 6 };
        stateRow.Children.Add(lockIcon);
        stateRow.Children.Add(state);
        var set = Btn("Set Password...", "password-set");
        var change = Btn("Change Password...", "password-change");
        var remove = Btn("Remove Password...", "password-remove");
        var buttons = new StackPanel { Orientation = Orientation.Horizontal, Spacing = 6 };
        buttons.Children.Add(set);
        buttons.Children.Add(change);
        buttons.Children.Add(remove);
        var note = new TextBlock { Text = DnaWords.PasswordNote, FontSize = 12, TextWrapping = TextWrapping.Wrap, Foreground = Res("TextFillColorSecondaryBrush") };
        var s = new GroupStack { Spacing = 6 };
        s.Children.Add(stateRow);
        s.Children.Add(buttons);
        s.Children.Add(note);
        if (!inSnapshots)
        {
            var open = new HyperlinkButton { Content = "Open Snapshots", FontSize = 12, Padding = new Thickness(0) };
            AutomationProperties.SetName(open, "Open Snapshots");
            AutomationProperties.SetAutomationId(open, "password-open-snapshots");
            ToolTipService.SetToolTip(open, "The password locks snapshots and copies for another PC");
            open.Click += (_, _) => m.ShowSnapshots();
            s.Children.Add(open);
        }
        AutomationProperties.SetAutomationId(s, inSnapshots ? "password-section-snapshots" : "password-section");
        AutomationProperties.SetName(s, "Password");

        void Update()
        {
            var dna = m.Dna;
            bool on = dna?.Password == true;
            state.Text = on ? DnaWords.PasswordProtected : DnaWords.PasswordTitle;
            AutomationProperties.SetName(state, state.Text);
            lockIcon.Visibility = on ? Visibility.Visible : Visibility.Collapsed;
            set.Visibility = on ? Visibility.Collapsed : Visibility.Visible;
            change.Visibility = remove.Visibility = on ? Visibility.Visible : Visibility.Collapsed;
            bool can = m.DnaBusy == null && !string.IsNullOrEmpty(dna?.OrgId);
            set.IsEnabled = change.IsEnabled = remove.IsEnabled = can;
        }
        async void Open(Button from, DnaSecretPurpose p)
        {
            if (from.XamlRoot is XamlRoot root) await Ask(root, m, p);
        }
        set.Click += (_, _) => Open(set, DnaSecretPurpose.Set);
        change.Click += (_, _) => Open(change, DnaSecretPurpose.Change);
        remove.Click += (_, _) => Open(remove, DnaSecretPurpose.Remove);
        void Changed() => s.DispatcherQueue?.TryEnqueue(Update);
        s.Loaded += (_, _) => { m.Changed -= Changed; m.Changed += Changed; Update(); };
        s.Unloaded += (_, _) => m.Changed -= Changed;
        Update();
        return s;
    }

    static ContentDialog? open;

    /// The password question as a dialog inside the window it was asked from. Returns the toolkit's outcome, or null
    /// when cancelled (or another question is open). A wrong password or a refusal is said in the dialog, which stays
    /// open; an older snapshot (restore) closes it and is returned for the window's own question.
    public static async Task<DnaOutcome?> Ask(XamlRoot root, AppModel m, DnaSecretPurpose purpose, DnaSnapshot? snap = null, bool olderOk = false)
    {
        if (open != null) return null;
        var dna = m.Dna;
        bool accepted = !DnaSecret.Warns(purpose);
        bool busy = false;
        DnaOutcome? result = null;

        // the warning stage: the toolkit's own warning and sentence, typed exactly
        var warning = new TextBlock { Text = dna?.Warning ?? "", FontWeight = FontWeights.Bold, TextWrapping = TextWrapping.Wrap };
        AutomationProperties.SetAutomationId(warning, "password-warning");
        var warnIcon = new FontIcon { Glyph = "", FontSize = 26, Foreground = Res("SystemFillColorCriticalBrush") };
        AutomationProperties.SetAccessibilityView(warnIcon, Microsoft.UI.Xaml.Automation.Peers.AccessibilityView.Raw);
        var warnRow = new Grid { ColumnSpacing = 10 };
        warnRow.ColumnDefinitions.Add(new ColumnDefinition { Width = GridLength.Auto });
        warnRow.ColumnDefinitions.Add(new ColumnDefinition { Width = new GridLength(1, GridUnitType.Star) });
        warnRow.Children.Add(warnIcon);
        Grid.SetColumn(warning, 1);
        warnRow.Children.Add(warning);
        var warnBox = new Border { Padding = new Thickness(12), CornerRadius = new CornerRadius(8), Background = Res("SystemFillColorCriticalBackgroundBrush"), Child = warnRow };
        var sentence = new TextBlock { Text = dna?.Sentence ?? "", FontFamily = new FontFamily("Consolas"), TextWrapping = TextWrapping.Wrap, IsTextSelectionEnabled = true };
        AutomationProperties.SetAutomationId(sentence, "password-sentence-text");
        var typed = new TextBox { PlaceholderText = "Type the sentence", IsSpellCheckEnabled = false, IsTextPredictionEnabled = false };
        AutomationProperties.SetName(typed, "Type the sentence");
        AutomationProperties.SetAutomationId(typed, "password-sentence");
        var matchLine = new TextBlock { FontSize = 12, TextWrapping = TextWrapping.Wrap };
        AutomationProperties.SetAutomationId(matchLine, "password-sentence-match");
        AutomationProperties.SetLiveSetting(matchLine, AutomationLiveSetting.Polite);
        var warnPart = new StackPanel { Spacing = 10 };
        warnPart.Children.Add(warnBox);
        warnPart.Children.Add(new TextBlock { Text = DnaWords.TypeSentence, TextWrapping = TextWrapping.Wrap });
        warnPart.Children.Add(sentence);
        warnPart.Children.Add(typed);
        warnPart.Children.Add(matchLine);

        // the fields stage
        PasswordBox Field(string label, string id)
        {
            var f = new PasswordBox { PlaceholderText = label };
            AutomationProperties.SetName(f, label);
            AutomationProperties.SetAutomationId(f, id);
            return f;
        }
        var old = Field("Current password", "password-old");
        var pw = Field(DnaSecret.NeedsNew(purpose) ? "New password" : "Password", DnaSecret.NeedsNew(purpose) ? "password-new" : "password-open");
        var again = Field("New password again", "password-again");
        var fields = new StackPanel { Spacing = 8 };
        if (DnaSecret.NeedsOld(purpose)) fields.Children.Add(old);
        if (DnaSecret.NeedsNew(purpose))
        {
            fields.Children.Add(pw);
            fields.Children.Add(again);
            fields.Children.Add(new TextBlock { Text = DnaWords.PasswordNote, FontSize = 12, TextWrapping = TextWrapping.Wrap, Foreground = Res("TextFillColorSecondaryBrush") });
        }
        else if (!DnaSecret.NeedsOld(purpose)) fields.Children.Add(pw);

        var problem = new TextBlock { TextWrapping = TextWrapping.Wrap, Foreground = Res("SystemFillColorCriticalBrush"), Visibility = Visibility.Collapsed };
        AutomationProperties.SetAutomationId(problem, "password-problem");
        AutomationProperties.SetLiveSetting(problem, AutomationLiveSetting.Assertive);
        var ring = new ProgressRing { IsActive = true, Width = 16, Height = 16, Visibility = Visibility.Collapsed, HorizontalAlignment = HorizontalAlignment.Left };

        var body = new StackPanel { Spacing = 12, Width = 420 };
        body.Children.Add(warnPart);
        body.Children.Add(fields);
        body.Children.Add(problem);
        body.Children.Add(ring);

        var title = DnaSecret.Title(purpose);
        var d = new ContentDialog
        {
            XamlRoot = root, Title = title, Content = new ScrollViewer { Content = body },
            CloseButtonText = "Cancel", DefaultButton = ContentDialogButton.Primary,
        };
        AutomationProperties.SetAutomationId(d, "password-dialog");
        AutomationProperties.SetName(d, title);

        void Say(string? text)
        {
            problem.Text = text ?? "";
            AutomationProperties.SetName(problem, text ?? "");
            problem.Visibility = text != null ? Visibility.Visible : Visibility.Collapsed;
        }
        void Refresh()
        {
            bool warnStage = !accepted;
            warnPart.Visibility = warnStage ? Visibility.Visible : Visibility.Collapsed;
            fields.Visibility = warnStage ? Visibility.Collapsed : Visibility.Visible;
            bool matches = DnaRules.SentenceMatches(typed.Text, dna?.Sentence);
            matchLine.Text = matches ? DnaWords.SentenceMatches : DnaWords.SentenceWaits;
            AutomationProperties.SetName(matchLine, matchLine.Text);
            matchLine.Foreground = Res(matches ? "SystemFillColorSuccessBrush" : "TextFillColorSecondaryBrush");
            d.PrimaryButtonText = warnStage ? "Continue" : DnaSecret.Action(purpose);
            d.IsPrimaryButtonEnabled = !busy && (warnStage ? matches : DnaSecret.Ready(purpose, old.Password, pw.Password, again.Password));
            ring.Visibility = busy ? Visibility.Visible : Visibility.Collapsed;
        }
        typed.TextChanged += (_, _) => Refresh();
        old.PasswordChanged += (_, _) => Refresh();
        pw.PasswordChanged += (_, _) => Refresh();
        again.PasswordChanged += (_, _) => Refresh();
        d.Closing += (_, a) => { if (busy) a.Cancel = true; };       // no Cancel while the toolkit works on it

        d.PrimaryButtonClick += async (_, a) =>
        {
            a.Cancel = true;                    // the dialog closes itself when the answer says so
            if (busy) return;
            if (!accepted)
            {
                if (!DnaRules.SentenceMatches(typed.Text, dna?.Sentence)) return;
                accepted = true;
                Say(null);
                Refresh();
                ((Control?)(DnaSecret.NeedsOld(purpose) ? old : pw))?.Focus(FocusState.Programmatic);
                return;
            }
            busy = true;
            Say(null);
            Refresh();
            DnaOutcome o;
            try
            {
                o = purpose switch
                {
                    DnaSecretPurpose.Set => await m.DnaPassword(purpose, DnaRules.SetSecret(pw.Password, again.Password, typed.Text)),
                    DnaSecretPurpose.Change => await m.DnaPassword(purpose, DnaRules.ChangeSecret(old.Password, pw.Password, again.Password, typed.Text)),
                    DnaSecretPurpose.Remove => await m.DnaPassword(purpose, DnaRules.RemoveSecret(old.Password)),
                    _ => snap != null ? await m.DnaRestore(snap, pw.Password, olderOk) : DnaOutcome.No("That can't be done from here."),
                };
            }
            finally { busy = false; }
            switch (o.Kind)
            {
                case DnaOutcomeKind.Ok:
                    old.Password = pw.Password = again.Password = "";
                    result = o;
                    d.Hide();
                    return;
                case DnaOutcomeKind.WrongSecret:
                    Say(o.Message);
                    if (DnaSecret.NeedsOld(purpose)) old.Password = ""; else pw.Password = "";
                    break;
                case DnaOutcomeKind.Older when purpose == DnaSecretPurpose.Restore:
                    pw.Password = "";
                    result = o;
                    d.Hide();
                    return;
                default:
                    Say(o.Message);
                    break;
            }
            Refresh();
        };

        Refresh();
        open = d;
        try { await d.ShowAsync(); }
        catch (Exception) { return null; }        // another question was open in this window
        finally
        {
            open = null;
            old.Password = pw.Password = again.Password = "";
        }
        return result;
    }
}
