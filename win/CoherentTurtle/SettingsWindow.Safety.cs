using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Automation;
using Microsoft.UI.Xaml.Automation.Peers;
using Microsoft.UI.Xaml.Controls;
using TurtleCore;

namespace CoherentTurtle;

/// Safety, a section of Settings under Snapshots (owner 2026-12-27: not a place in the Turtle window; Mac 0.2.2
/// SafetyView(embedded: true)): how the checks are doing (Run Checks Now when they stopped), the alerts and their
/// actions, safe mode, recent changes, work nobody asked for, and what tasks can reach on Windows. The Turtle window
/// keeps one line only when the checks stopped or found something (TurtleWindow.RenderSafetyLine). The rules and words
/// are TurtleCore Safety.cs; the commands AppModel.Safety.cs. Questions (Put back, Clear safe mode) are asked inside
/// the card. Read when Settings opens, then at most every 30 s while it shows; rebuilt only when what it shows changes.
internal sealed partial class SettingsWindow
{
    /// the alert whose Put back waits for the yes; the helper whose safe mode waits for the yes ("all" for every one)
    string? putBackAsk, clearTaintAsk;
    string safetyKey = "";

    /// Settings just opened: forget open questions and read everything again.
    void OpenSafety()
    {
        putBackAsk = clearTaintAsk = null;
        safetyKey = "";
        m.ForgetSafetyDetail();       // no old alert list while the new one is read: app-state's short form meanwhile
        _ = m.LoadSafety(force: true);
        _ = m.LoadSafeMode(force: true);
    }

    /// Redraw the Safety section now (its open questions are not part of the model).
    void SafetyRedraw()
    {
        safetyKey = "";
        Render();
    }

    /// Draws the Safety section again when what it shows changed (a read that brings nothing new redraws nothing).
    void RenderSafety(string name)
    {
        _ = m.LoadSafety();       // at most every 30 s while Settings shows
        _ = m.LoadSafeMode();
        var key = System.Text.Json.JsonSerializer.Serialize(new
        {
            name, shown = m.ShownSafety, health = m.SafetyHealthNow().ToString(), m.SafetyNote, m.SafetyNoteIsError, m.SafetyBusy,
            acted = m.SafetyActed.OrderBy(k => k.Key, StringComparer.Ordinal).Select(k => k.Key + "=" + k.Value).ToList(), m.SafetyPaused,
            safeMode = m.SafeModeRows?.Select(r => r.Member + "=" + r.Reason).ToList(), m.SafeModeUnreadable, m.SafeModeProblem,
            m.SafeModeBusy, held = m.SafeModeHeld, putBackAsk, clearTaintAsk, offline = m.OfflineReady,
            minute = DateTime.UtcNow.ToString("yyyyMMddHHmm"),
        });
        if (key == safetyKey) return;
        safetyKey = key;
        Rebuild(safetyBody, () => SafetyPart(name));
    }

    UIElement SafetyPart(string name)
    {
        var now = DateTimeOffset.UtcNow;
        var sf = m.ShownSafety;
        var health = m.SafetyHealthNow(now);
        var p = Stack(10);
        AutomationProperties.SetAutomationId(p, "safety-place");
        AutomationProperties.SetName(p, "Safety");

        // top: how the checks are doing (the section's heading says "Safety")
        p.Children.Add(Text(SafetyRules.StatusLine(sf, health, now), 12, secondary: true, id: "safety-status"));

        // the checks stopped (or cannot be read): say so, and offer to run them now
        if (health == SafetyHealth.Late || health == SafetyHealth.Unreadable)
        {
            var run = Btn(SafetyWords.RunNow, "safety-run-now", async () => await m.RunSafetyChecks());
            run.IsEnabled = m.SafetyBusy == null;
            p.Children.Add(Card(Stack(6, Text(health == SafetyHealth.Late ? SafetyWords.Stopped : SafetyWords.Unreadable, 13, bold: true, id: "safety-stopped"),
                Text(SafetyWords.Help, 12, secondary: true), run), "SystemFillColorCriticalBrush", "safety-stopped-card"));
        }

        // what the last action did (red when it did not work), and the way back from a pause
        if (m.SafetyNote is string note)
        {
            var t = Text(note, 12, secondary: !m.SafetyNoteIsError, id: "safety-note");
            if (m.SafetyNoteIsError) t.Foreground = Res("SystemFillColorCriticalBrush");
            AutomationProperties.SetLiveSetting(t, AutomationLiveSetting.Polite);
            var row = Stack(6, t);
            if (!m.SafetyNoteIsError && m.SafetyPaused is string paused)
            {
                var rel = Btn($"Let {SafetyRules.MemberWords(paused, name)} work again", "safety-release", async () => await m.SafetyReleasePaused());
                rel.IsEnabled = m.SafetyBusy == null;
                rel.HorizontalAlignment = HorizontalAlignment.Left;
                row.Children.Add(rel);
            }
            p.Children.Add(row);
        }

        // the open alerts, most serious first
        var alerts = sf?.Alerts ?? new();
        if (alerts.Count == 0) p.Children.Add(Text(SafetyWords.NoAlerts, 13, secondary: true, id: "safety-none"));
        else
        {
            var head = Row(10, Caption(SafetyRules.AlertsCaption(sf!)));
            if (alerts.Count > 1 && sf!.AllShown)
            {
                var all = Btn("Dismiss all", "safety-dismiss-all", async () => await m.SafetyDismissAll());
                all.IsEnabled = m.SafetyBusy == null;
                AutomationProperties.SetName(all, $"Dismiss all {alerts.Count} alerts");      // the visible words first (label in name)
                head.Children.Add(all);
            }
            p.Children.Add(head);
            foreach (var a in alerts) p.Children.Add(AlertCard(a, name, now));
        }

        SafeModePart(p, name);

        // recent changes to who Turtle is
        if (sf != null && sf.Changes.Count > 0)
        {
            var cap = Caption(SafetyWords.ChangesTitle);
            ToolTipService.SetToolTip(cap, SafetyWords.ChangesHelp);
            var ch = Stack(3, cap);
            AutomationProperties.SetAutomationId(ch, "safety-changes");
            AutomationProperties.SetName(ch, SafetyWords.ChangesTitle);
            int i = 0;
            foreach (var c in sf.Changes) ch.Children.Add(Text(SafetyRules.ChangeLine(c, now, name), 12, maxLines: 2, id: $"safety-change-{i++}"));
            p.Children.Add(ch);
        }

        // work nobody asked for today
        if (SafetyRules.Unasked(sf, name) is (string line, List<string> helpers))
        {
            var u = Stack(2, Text(line, 13, id: "safety-unasked"));
            foreach (var h in helpers) u.Children.Add(Text(h, 12, secondary: true));
            p.Children.Add(u);
        }

        // what Windows does differently in this beta (owner decisions; the README quotes the same sentences)
        var win = Stack(4, Caption(SafetyWindows.Heading));
        AutomationProperties.SetAutomationId(win, "safety-windows");
        AutomationProperties.SetName(win, SafetyWindows.Heading);
        var lines = SafetyWindows.Lines(m.OfflineReady);
        for (int i = 0; i < lines.Length; i++) win.Children.Add(Text(lines[i], 12, secondary: true, id: $"safety-windows-{i}"));
        p.Children.Add(win);
        return p;
    }

    UIElement AlertCard(SafetyAlert a, string name, DateTimeOffset now)
    {
        var tone = SafetyRules.Tone(a.Severity);
        var sev = tone switch { SafetyTone.Critical => "Critical", SafetyTone.Elevated => "Needs a look", _ => "For your information" };
        var brush = tone switch { SafetyTone.Critical => "SystemFillColorCriticalBrush", SafetyTone.Elevated => "SystemFillColorCautionBrush", _ => (string?)null };
        var words = a.Text ?? "Something needs a look.";
        m.SafetyActed.TryGetValue(a.Id, out var acted);
        // after a pause the card says what was done; Dismiss closes it when the person is done looking
        var buttons = SafetyRules.Buttons(a);
        if (acted != null) buttons = buttons.Where(b => b.Kind == SafetyButtonKind.Dismiss).ToList();
        bool busy = m.SafetyBusy != null;

        var box = Stack(6, Text(sev, 12, bold: true), Text(words, 13));
        var meta = Row(8);
        var ago = Presenter.Ago(a.At, now);
        if (ago.Length > 0) meta.Children.Add(Text(ago, 12, secondary: true));
        if (acted != null) meta.Children.Add(Text(acted, 12, secondary: true, id: $"alert-{a.Id}-done"));
        if (m.SafetyBusy == a.Id)
        {
            var ring = new ProgressRing { IsActive = true, Width = 12, Height = 12 };
            AutomationProperties.SetName(ring, "Working");
            meta.Children.Add(ring);
        }
        if (meta.Children.Count > 0) box.Children.Add(meta);

        if (putBackAsk == a.Id)
        {
            // Put back asks first, inside the card (Cancel does nothing)
            var q = Stack(6, Text(SafetyRules.PutBackTitle(), 13, bold: true, id: $"alert-{a.Id}-putback-question"), Text(SafetyRules.PutBackMessage, 12, secondary: true));
            var yes = Btn("Put Back", $"alert-{a.Id}-putback-yes", async () => { putBackAsk = null; await m.SafetyPutBack(a); }, accent: true);
            yes.IsEnabled = !busy;
            AutomationProperties.SetName(yes, "Put back the earlier version");
            q.Children.Add(Row(8, Btn("Cancel", $"alert-{a.Id}-putback-cancel", () => { putBackAsk = null; SafetyRedraw(); }), yes));
            AutomationProperties.SetAutomationId(q, $"alert-{a.Id}-putback-ask");
            box.Children.Add(q);
        }
        else
        {
            // the buttons, wrapped onto a second row when there are more than two (labels can be long: "Pause <helper>")
            var rows = buttons.Count > 2 ? new[] { buttons.Take(buttons.Count - 2).ToList(), buttons.Skip(buttons.Count - 2).ToList() } : new[] { buttons };
            var prominent = acted != null ? SafetyButton.Dismiss : buttons.FirstOrDefault();
            string? refused = null;
            foreach (var row in rows)
            {
                var r = Row(6);
                foreach (var b in row)
                {
                    var label = SafetyRules.Label(b, name);
                    var no = SafetyWindows.Refused(b, m.OfflineReady);
                    var btn = Btn(label, $"alert-{a.Id}-{b.IdPart}", async () =>
                    {
                        if (b.Kind == SafetyButtonKind.PutBack) { putBackAsk = a.Id; SafetyRedraw(); }
                        else await m.SafetyAct(b, a);
                    }, accent: b == prominent && no == null, help: no);
                    // refused on Windows: shown off, with the reason under the buttons (never a silent no-op)
                    btn.IsEnabled = !busy && no == null;
                    if (no != null) { refused = no; AutomationProperties.SetHelpText(btn, no); }
                    r.Children.Add(btn);
                }
                box.Children.Add(r);
            }
            if (refused != null) box.Children.Add(Text(refused, 12, secondary: true, id: $"alert-{a.Id}-refused"));
        }
        var card = Card(box, brush, "alert-" + a.Id);
        AutomationProperties.SetName(card, $"{sev}: {words}");
        return card;
    }

    /// Helpers in safe mode (they read something received, or pages in your browser) and the person's way to clear it,
    /// knowing what that lets go. On Windows a helper in safe mode starts no tasks (said here).
    void SafeModePart(GroupStack p, string name)
    {
        var rows = m.SafeModeRows ?? new();
        if (!m.SafeModeUnreadable && rows.Count == 0) return;
        var s = Stack(4, Caption(SafetyRules.SafeModeTitle));
        AutomationProperties.SetAutomationId(s, "safety-safe-mode");
        AutomationProperties.SetName(s, SafetyRules.SafeModeTitle);
        if (m.SafeModeUnreadable)
        {
            s.Children.Add(Text(SafetyRules.SafeModeUnreadable, 13));
            if (clearTaintAsk != "all")
            {
                var b = Btn("Clear for All...", "clear-taint-all", () => { clearTaintAsk = "all"; SafetyRedraw(); });
                b.IsEnabled = !m.SafeModeBusy;
                b.HorizontalAlignment = HorizontalAlignment.Left;
                s.Children.Add(b);
            }
        }
        if (rows.Count > 0) s.Children.Add(Text(SafetyRules.SafeModeExplain, 12, secondary: true));
        if (SafetyWindows.SafeModeLine(m.OfflineReady) is string sml) s.Children.Add(Text(sml, 12, secondary: true, id: "safe-mode-windows"));
        foreach (var (member, reason) in rows)
        {
            var who = SafetyRules.SafeModeWho(member, name);
            var row = Stack(2, Text(who, 13));
            if (reason.Length > 0) row.Children.Add(Text(reason, 12, secondary: true, maxLines: 2));
            if (clearTaintAsk != member)
            {
                var b = Btn("Clear Safe Mode...", "clear-taint-" + member, () => { clearTaintAsk = member; SafetyRedraw(); });
                b.IsEnabled = !m.SafeModeBusy;
                AutomationProperties.SetName(b, "Clear safe mode: " + who);
                b.HorizontalAlignment = HorizontalAlignment.Left;
                row.Children.Add(b);
            }
            s.Children.Add(row);
        }
        if (clearTaintAsk is string ask && (ask == "all" ? m.SafeModeUnreadable : rows.Any(r => r.Member == ask)))
        {
            var q = Stack(6, Text(SafetyRules.ClearTitle, 13, bold: true), Text(SafetyRules.ClearMessage(ask, m.SafeModeHeld, name), 12, secondary: true, id: "clear-taint-message"));
            var yes = Btn("Clear Safe Mode", "clear-taint-yes", async () => { clearTaintAsk = null; await m.ClearSafeMode(ask); }, accent: true);
            yes.IsEnabled = !m.SafeModeBusy;
            AutomationProperties.SetName(yes, "Clear safe mode: " + SafetyRules.SafeModeWho(ask, name));
            q.Children.Add(Row(8, Btn("Cancel", "clear-taint-cancel", () => { clearTaintAsk = null; SafetyRedraw(); }), yes));
            AutomationProperties.SetAutomationId(q, "clear-taint-ask");
            s.Children.Add(Card(q, "SystemFillColorCautionBrush"));
        }
        if (m.SafeModeProblem is string prob)
        {
            var t = Text(prob, 12, id: "safe-mode-problem");
            t.Foreground = Res("SystemFillColorCriticalBrush");
            s.Children.Add(t);
        }
        p.Children.Add(s);
    }
}
