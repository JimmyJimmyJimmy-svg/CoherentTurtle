using Microsoft.UI.Xaml.Automation.Peers;
using Microsoft.UI.Xaml.Controls;

namespace CoherentTurtle;

/// Panels a screen reader (and the UI check) can see: WinUI's StackPanel and Grid have no automation peer, so a
/// named part of the window (the status card, "You asked", a place) would be invisible to UI Automation. These are
/// the same panels with a Group peer that takes its name and AutomationId from AutomationProperties.
internal sealed class GroupStack : StackPanel
{
    protected override AutomationPeer OnCreateAutomationPeer() => new GroupPeer(this);
}

internal sealed class GroupGrid : Grid
{
    protected override AutomationPeer OnCreateAutomationPeer() => new GroupPeer(this);
}

internal sealed class GroupPeer : FrameworkElementAutomationPeer
{
    public GroupPeer(Microsoft.UI.Xaml.FrameworkElement owner) : base(owner) { }
    protected override AutomationControlType GetAutomationControlTypeCore() => AutomationControlType.Group;
    protected override string GetClassNameCore() => "TurtleGroup";
    protected override bool IsControlElementCore() => true;
    protected override bool IsContentElementCore() => true;
}
