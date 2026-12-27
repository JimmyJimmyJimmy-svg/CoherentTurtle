using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Automation;
using Microsoft.UI.Xaml.Automation.Peers;
using Microsoft.UI.Xaml.Controls;
using TurtleCore;

namespace CoherentTurtle;

/// Snapshots (and the password), shown in the Turtle window in place of Now (Mac SnapshotViews.swift SnapshotsView,
/// SnapshotRow). The list, Take a snapshot now, Restore (asked first; an older snapshot asked again; a protected one
/// asks for the password), what was held back after a move, the password, and the other-PC controls, which say they
/// come in a later Windows test build (W8). Its questions are dialogs inside this window, like the Mac's sheets.
internal sealed partial class TurtleWindow
{
    bool snapHooked;
    string snapKey = "";

    /// What this place shows besides app-state (the window redraws only when its key changes: these are added here).
    string SnapKey() => System.Text.Json.JsonSerializer.Serialize(new
    {
        d = m.Dna, m.DnaNote, m.DnaNoteIsError, m.DnaBusy, m.DnaHighlight,
    });

    void HookSnapshots()
    {
        if (snapHooked) return;
        snapHooked = true;
        // after the window's own redraw (queued first): draw again only if something this place shows changed
        m.Changed += () => DispatcherQueue.TryEnqueue(() =>
        {
            if (m.SnapshotsShown && !m.SafetyShown && SnapKey() != snapKey) { lastKey = ""; Render(); }
        });
    }

    UIElement SnapshotsPlace(string name)
    {
        HookSnapshots();
        snapKey = SnapKey();
        var dna = m.Dna;
        var now = DateTimeOffset.UtcNow;
        bool busy = m.DnaBusy != null;
        bool noOrg = string.IsNullOrEmpty(dna?.OrgId);

        var take = Btn(DnaWords.TakeNow, "snapshot-take", () => _ = m.DnaTakeSnapshot());
        take.IsEnabled = !busy && !noOrg;
        var back = Btn($"Back to {name}", "back", m.CloseSnapshots);
        var top = new Grid();
        top.ColumnDefinitions.Add(new ColumnDefinition { Width = new GridLength(1, GridUnitType.Star) });
        top.ColumnDefinitions.Add(new ColumnDefinition { Width = GridLength.Auto });
        var title = Text(DnaWords.Title, 16, bold: true);
        title.VerticalAlignment = VerticalAlignment.Center;
        top.Children.Add(title);
        var buttons = Row(6, take, back);
        Grid.SetColumn(buttons, 1);
        top.Children.Add(buttons);

        var p = Stack(10, top, Text(DnaWords.About, 12, secondary: true));
        AutomationProperties.SetAutomationId(p, "snapshots-place");
        AutomationProperties.SetName(p, DnaWords.Title);

        if (dna?.Moved == true)
        {
            p.Children.Add(Card(Stack(6, Text(DnaWords.MovedBanner, 13),
                Btn(DnaWords.DidNotMove, "dna-unmove", () => m.Say(DnaWords.UnmoveLater))), "SystemFillColorCautionBrush", "dna-moved"));
        }

        // what is happening, or the last result (the Mac's note line)
        if (m.DnaBusy is "take")
        {
            p.Children.Add(Row(6, new ProgressRing { IsActive = true, Width = 14, Height = 14 },
                Text("Taking a snapshot...", 12, secondary: true, id: "snapshots-busy")));
        }
        else if (m.DnaNote is string note)
        {
            var t = Text(note, 12, id: "snapshots-note");
            t.IsTextSelectionEnabled = true;
            t.Foreground = Res(m.DnaNoteIsError ? "SystemFillColorCriticalBrush" : "TextFillColorSecondaryBrush");
            AutomationProperties.SetName(t, note);
            AutomationProperties.SetLiveSetting(t, m.DnaNoteIsError ? AutomationLiveSetting.Assertive : AutomationLiveSetting.Polite);
            p.Children.Add(t);
        }

        // held back after a move: put back only when the person says so
        if (dna is { Held.Count: > 0 })
        {
            var h = Stack(6, Caption(DnaWords.HeldTitle),
                Text("So nothing ran before you looked, Turtle held back: " + DnaRules.HeldWords(dna.Held) + ".", 13));
            if (dna.HeldUrls.Count > 0)
            {
                var u = Text("Its model settings would send your tasks to: " + string.Join(", ", dna.HeldUrls), 13, bold: true);
                u.Foreground = Res("SystemFillColorCautionBrush");
                h.Children.Add(u);
            }
            foreach (var n in dna.HeldNotes)
            {
                var u = Text("With them, " + n + ".", 13, bold: true);
                u.Foreground = Res("SystemFillColorCautionBrush");
                h.Children.Add(u);
            }
            h.Children.Add(Text("Put them back only if this turtle came from your own computer.", 12, secondary: true));
            var put = Btn("Put Them Back", "dna-put-back", () => PutBackHeld());
            put.IsEnabled = !busy;
            h.Children.Add(put);
            AutomationProperties.SetAutomationId(h, "dna-held");
            AutomationProperties.SetName(h, DnaWords.HeldTitle);
            p.Children.Add(h);
        }

        // the list
        var list = Stack(8);
        AutomationProperties.SetAutomationId(list, "snapshots-list");
        AutomationProperties.SetName(list, "Snapshots list");
        if (dna == null) list.Children.Add(Text(DnaWords.Unreadable, 13, secondary: true));
        else if (dna.Snapshots.Count == 0) list.Children.Add(Text(DnaWords.None, 13, secondary: true, id: "snapshots-none"));
        else
        {
            foreach (var s in dna.Snapshots) list.Children.Add(SnapshotRow(s, now, busy));
            if (dna.Keep is int k)
                list.Children.Add(Text($"Turtle keeps the {k} newest, plus one a day for a week and one a week for a month.", 12, secondary: true));
        }
        p.Children.Add(list);

        // the password (the same section Settings shows right under the turtle's name)
        p.Children.Add(Stack(6, Caption("Password"), PasswordUi.Section(m, inSnapshots: true)));

        // another PC: the controls are here, and say they come in a later Windows test build (W8)
        var other = Stack(6, Caption(DnaWords.OtherPc), Text(DnaWords.CopyLocked, 12, secondary: true),
            Row(6, Btn(DnaWords.SaveCopy, "dna-save-copy", () => m.Say(DnaWords.OtherPcLater)),
                   Btn(DnaWords.Move, "dna-move", () => m.Say(DnaWords.OtherPcLater))),
            Btn(DnaWords.BringTitle, "dna-bring", () => m.Say(DnaWords.OtherPcLater)));
        AutomationProperties.SetAutomationId(other, "dna-other-pc");
        AutomationProperties.SetName(other, DnaWords.OtherPc);
        p.Children.Add(other);
        return p;
    }

    /// One snapshot: when, how it was taken, how many files, a lock when it needs the password, Restore.
    UIElement SnapshotRow(DnaSnapshot s, DateTimeOffset now, bool busy)
    {
        var title = DnaRules.RowTitle(s, now, m.Clocks);
        var detail = DnaRules.RowDetail(s);
        bool lit = m.DnaHighlight == s.Id;
        var head = Row(5, Text(title, 13, bold: true));
        if (s.NeedsPassword)
        {
            var lockIcon = new FontIcon { Glyph = "", FontSize = 12 };
            AutomationProperties.SetName(lockIcon, "Protected with your password");
            ToolTipService.SetToolTip(lockIcon, "Protected with your password");
            head.Children.Add(lockIcon);
        }
        var d = Text(detail, 12, secondary: !s.Damaged);
        if (s.Damaged) d.Foreground = Res("SystemFillColorCautionBrush");
        var left = Stack(2, head, d);
        if (lit)
        {
            var hl = Text(DnaWords.Highlight, 12);
            hl.Foreground = Res("AccentTextFillColorPrimaryBrush");
            left.Children.Add(hl);
        }
        var grid = new Grid { ColumnSpacing = 8 };
        grid.ColumnDefinitions.Add(new ColumnDefinition { Width = new GridLength(1, GridUnitType.Star) });
        grid.ColumnDefinitions.Add(new ColumnDefinition { Width = GridLength.Auto });
        grid.Children.Add(left);
        var right = Row(6);
        right.VerticalAlignment = VerticalAlignment.Center;
        if (m.DnaBusy == s.Id) right.Children.Add(new ProgressRing { IsActive = true, Width = 14, Height = 14 });
        if (!s.Damaged)
        {
            var r = Btn("Restore...", "restore-" + s.Id, () => RestoreClicked(s));
            AutomationProperties.SetName(r, "Restore the snapshot from " + title);
            r.IsEnabled = !busy;
            right.Children.Add(r);
        }
        Grid.SetColumn(right, 1);
        grid.Children.Add(right);
        var card = Card(grid, lit ? "AccentFillColorDefaultBrush" : null, "snapshot-" + s.Id);
        var spoken = string.Join(". ", new[] { title, s.NeedsPassword ? "Protected with your password" : null, detail,
                                               lit ? DnaWords.Highlight : null }.Where(x => !string.IsNullOrEmpty(x)));
        AutomationProperties.SetName(card, spoken);
        return card;
    }

    async void PutBackHeld()
    {
        if (await Ask("Put back what was held?", DnaWords.HeldQuestion, "Put Back", "held-dialog")) await m.DnaPutBackHeld();
    }

    /// Restore...: asked first (what goes back, what stays); then as SnapshotViews.swift confirm/proceedRestore.
    async void RestoreClicked(DnaSnapshot s)
    {
        var now = DateTimeOffset.UtcNow;
        if (!await Ask(DnaRules.RestoreTitle(s, now, m.Clocks), DnaRules.RestoreMessage, "Restore", "restore-dialog")) return;
        await ProceedRestore(s, olderOk: false);
    }

    async Task ProceedRestore(DnaSnapshot s, bool olderOk)
    {
        await Task.Delay(250);                  // the question that just closed is still fading out
        DnaOutcome? o;
        if (s.NeedsPassword)
        {
            if (Content.XamlRoot is not XamlRoot root) return;
            o = await PasswordUi.Ask(root, m, DnaSecretPurpose.Restore, s, olderOk);
            if (o == null || o.Kind != DnaOutcomeKind.Older) return;    // cancelled, done, or said in the dialog
        }
        else o = await m.DnaRestore(s, null, olderOk);
        switch (o.Kind)
        {
            case DnaOutcomeKind.Ok: break;
            case DnaOutcomeKind.Older:
                if (olderOk) { m.DnaSay("That didn't work: " + o.Message, error: true); break; }
                await Task.Delay(250);
                if (await Ask(DnaWords.OlderTitle, o.Message ?? "", "Go Back", "older-dialog")) await ProceedRestore(s, olderOk: true);
                break;
            default: m.DnaSay("That didn't work: " + o.Message, error: true); break;
        }
    }
}
