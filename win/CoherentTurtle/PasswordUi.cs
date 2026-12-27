using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Automation;
using Microsoft.UI.Xaml.Controls;
using TurtleCore;

namespace CoherentTurtle;

/// The snapshot password section (Mac PasswordSettingsSection): built by the Snapshots unit, shown in Settings right
/// under the turtle's name (owner 2026-12-25) and reachable from Snapshots. Shared signature (frozen for W6b-2b).
internal static class PasswordUi
{
    public static UIElement Section(AppModel m) =>
        new TextBlock { Text = "The snapshot password comes in the next Windows test build.", TextWrapping = TextWrapping.Wrap, FontSize = 12 };
}
