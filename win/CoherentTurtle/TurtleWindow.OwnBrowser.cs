using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Automation;
using Microsoft.UI.Xaml.Automation.Peers;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Media;
using TurtleCore;

namespace CoherentTurtle;

/// "Use your own browser" in the Turtle window (W8; the Mac's OwnBrowserBar and OwnBrowserAskCard): under the mesh,
/// above the safety line. Nothing while Turtle is not using the browser and asks nothing. Otherwise: one line (Turtle
/// is using your browser / the batch running / waiting for your answer) with Stop, or "you pressed Stop" with Resume;
/// one card per question with its buttons (the approved jobs are in Now's Approved jobs card, Mac 0.2.4). A batch job
/// has ONE yes for the whole job.
internal sealed partial class TurtleWindow
{
    /// The questions whose Learn more is open.
    readonly HashSet<string> ownMore = new();

    UIElement? RenderOwnBrowserBar()
    {
        var s = m.OwnBrowserNow;
        if (s == null) return null;
        var name = m.TurtleName;
        var box = Stack(8);
        AutomationProperties.SetAutomationId(box, "own-browser-bar");
        AutomationProperties.SetName(box, "Your browser");

        Grid Line(string glyph, string brush, TextBlock words, Button? action)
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
            if (action != null)
            {
                action.VerticalAlignment = VerticalAlignment.Center;
                Grid.SetColumn(action, 2);
                g.Children.Add(action);
            }
            return g;
        }

        if (s.Stopped == true)
        {
            var resume = Btn("Resume", "own-browser-resume", async () => await m.ResumeOwnBrowser(),
                help: $"{name} may use your browser again (it still asks before each new site)");
            AutomationProperties.SetName(resume, "Resume using your browser");
            resume.IsEnabled = !m.OwnBrowserBusy;
            box.Children.Add(Line("", "TextFillColorSecondaryBrush", Text(OwnBrowser.StoppedLine(name), 13, id: "own-browser-stopped"), resume));
        }
        else if (OwnBrowser.BarLine(s, name) is string line)
        {
            // Stop is the browser's: shown while it is switched on (a question left after it was switched off has no
            // browser to stop; Mac 0.2.4)
            Button? stop = null;
            if (s.Enabled == true)
            {
                stop = Btn("Stop", "own-browser-stop", async () => await m.StopOwnBrowser(), help: OwnBrowser.StopHelp);
                AutomationProperties.SetName(stop, "Stop using your browser");
                stop.IsEnabled = true;            // Stop never waits for other browser work (W8 review M1)
            }
            var t = Text(OwnBrowser.Shown(line, 400), 13, id: "own-browser-line");
            box.Children.Add(Line("", "SystemFillColorSuccessBrush", t, stop));
        }
        // the approved jobs are listed in Now's Approved jobs card (TurtleWindow.RenderNow; Mac 0.2.4 ApprovedJobsCard)
        foreach (var a in s.Asks) box.Children.Add(AskCard(a, name));
        if (m.OwnBrowserNote is string note)
        {
            var n = Text(note, 12, id: "own-browser-note");
            n.Foreground = Res("SystemFillColorCriticalBrush");
            AutomationProperties.SetLiveSetting(n, AutomationLiveSetting.Assertive);
            box.Children.Add(n);
        }
        return box.Children.Count == 0 ? null : box;
    }

    UIElement AskCard(OwnBrowserState.Ask a, string name)
    {
        var c = Stack(6);
        var q = Text(OwnBrowser.Shown(OwnBrowser.Question(a, name)), 13, bold: true, id: "own-ask-q-" + a.Id);
        c.Children.Add(q);
        if (OwnBrowser.TypedLine(a) is string typed)
        {
            // a batch or a One change shows all it approves
            var t = Text(OwnBrowser.Shown(typed), 12, id: "own-ask-typed-" + a.Id, maxLines: a.Kind is "batch" or "one" ? 0 : 8);
            t.FontFamily = new FontFamily("Cascadia Mono, Consolas");
            t.IsTextSelectionEnabled = true;
            c.Children.Add(t);
        }
        if (OwnBrowser.WhyLine(a) is string why) c.Children.Add(Text(OwnBrowser.Shown(why), 12, secondary: true, id: "own-ask-why-" + a.Id));
        var limits = OwnBrowser.BatchLimitLines(a);
        if (limits.Count > 0) c.Children.Add(Text(string.Join(" ", limits), 12, id: "own-ask-limits-" + a.Id));

        // the answers, at most two side by side (a site card's three would be cut in a 400 px window), then Learn more
        var all = OwnBrowser.Buttons(a);
        for (int i = 0; i < all.Count; i += 2)
        {
            var line = new StackPanel { Orientation = Orientation.Horizontal, Spacing = 6 };
            foreach (var (label, choice) in all.Skip(i).Take(2))
            {
                var b = Btn(label, $"own-ask-{choice}-{a.Id}", async () => await m.AnswerOwnBrowser(a.Id, choice),
                    accent: i == 0 && a.Kind is ("batch" or "one") && choice == "yes");
                b.IsEnabled = !m.OwnBrowserBusy;
                line.Children.Add(b);
            }
            c.Children.Add(line);
        }
        bool open = ownMore.Contains(a.Id);
        var more = new HyperlinkButton { Content = open ? "Less" : "Learn more", FontSize = 12, Padding = new Thickness(4, 2, 4, 2) };
        AutomationProperties.SetAutomationId(more, "own-ask-more-" + a.Id);
        AutomationProperties.SetName(more, open ? "Less" : "Learn more");
        more.Click += (_, _) => { if (!ownMore.Remove(a.Id)) ownMore.Add(a.Id); Render(); };
        c.Children.Add(more);
        if (open) c.Children.Add(Text(OwnBrowser.Shown(OwnBrowser.LearnMore(a)), 12, secondary: true, id: "own-ask-learn-" + a.Id));
        var card = Card(c, "SystemFillColorCautionBrush", "own-ask-" + a.Id);
        AutomationProperties.SetName(card, OwnBrowser.Shown(OwnBrowser.Question(a, name), 300));
        return card;
    }
}
