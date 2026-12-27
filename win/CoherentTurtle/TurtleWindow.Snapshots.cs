using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Automation;
using Microsoft.UI.Xaml.Controls;
using TurtleCore;

namespace CoherentTurtle;

/// Snapshots (and the password), shown in the Turtle window in place of Now (Mac SnapshotViews.swift).
/// W6b-2b unit: Snapshots + password.
internal sealed partial class TurtleWindow
{
    UIElement SnapshotsPlace(string name)
    {
        var p = Stack(8, Text("Snapshots", 16, bold: true),
            Text("Snapshots, the password and moving to another computer come in the next Windows test build.", 13, secondary: true),
            Btn($"Back to {name}", "back", m.ToggleSnapshots));
        AutomationProperties.SetAutomationId(p, "snapshots-place");
        return p;
    }
}
