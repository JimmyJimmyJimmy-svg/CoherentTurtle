using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Automation;
using Microsoft.UI.Xaml.Controls;
using TurtleCore;

namespace CoherentTurtle;

/// Safety, shown in the Turtle window in place of Now (Mac SafetyViews.swift). W6b-2b unit: Safety actions.
internal sealed partial class TurtleWindow
{
    UIElement SafetyPlace(string name)
    {
        var p = Stack(8, Text("Safety", 16, bold: true));
        AutomationProperties.SetAutomationId(p, "safety-place");
        var sf = m.State?.SafetyInfo;
        if (sf == null) p.Children.Add(Text("Safety checks cannot be read.", 13));
        else
        {
            if (sf.Late == true) p.Children.Add(Text("Safety checks stopped.", 13));
            if (sf.Alerts.Count == 0) p.Children.Add(Text($"No safety alerts. {name}'s checks look after its own files, its helpers and what it shares.", 13, secondary: true));
            foreach (var a in sf.Alerts)
            {
                var sev = a.Severity == "critical" ? "Critical" : a.Severity == "elevated" ? "Needs a look" : "For your information";
                var card = Card(Stack(4, Text(sev, 12, bold: true), Text(a.Text ?? "", 13), Text(Presenter.Ago(a.At, DateTimeOffset.UtcNow), 12, secondary: true)),
                    a.Severity == "critical" ? "SystemFillColorCriticalBrush" : a.Severity == "elevated" ? "SystemFillColorCautionBrush" : null, "alert-" + a.Id);
                p.Children.Add(card);
            }
            if (sf.TotalOpen > sf.Alerts.Count) p.Children.Add(Text($"{sf.TotalOpen - sf.Alerts.Count} more not shown.", 12, secondary: true));
        }
        p.Children.Add(Text("Acting on alerts (put back, pause, dismiss) comes in the next Windows test build.", 12, secondary: true));
        p.Children.Add(Btn($"Back to {name}", "back", m.ToggleSafety));
        return p;
    }
}
