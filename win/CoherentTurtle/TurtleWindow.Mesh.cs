using Microsoft.UI;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Automation;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Controls.Primitives;
using Microsoft.UI.Xaml.Media;
using TurtleCore;
using Windows.Graphics;

namespace CoherentTurtle;

/// The mesh in the Turtle window (W7; the Mac's MeshBar, "like Wi-Fi"): one Mesh button under the name, with the
/// unread count as a badge; it opens a panel with the switch, each connection (Ping and Message... right there, owner
/// 2026-12-27: "Should be doable from the main screen under mesh"; the rest behind "..."), New Connection... and
/// Details... (Settings > Turtle mesh). Built once; the button's words and the open panel follow the status.
internal sealed partial class TurtleWindow
{
    readonly Button meshButton = new();
    readonly TextBlock meshTitle = new() { FontSize = 12, VerticalAlignment = VerticalAlignment.Center };
    readonly Grid meshBadge = new() { VerticalAlignment = VerticalAlignment.Center };
    readonly Flyout meshFlyout = new() { Placement = FlyoutPlacementMode.BottomEdgeAlignedLeft };
    readonly GroupStack meshPanel = new() { Spacing = 8, Width = 340 };
    readonly HashSet<string> shareBusy = new();
    MeshUi? meshUiField;
    string meshKey = "";

    MeshUi meshUi => meshUiField ??= new MeshUi(m, () => Content?.XamlRoot, EnsureRoom, () => meshFlyout.Hide(), () => DispatcherQueue.TryEnqueue(FitSize));

    /// The window grows (never past the screen) so a dialog inside it has room; it fits its content again after.
    void EnsureRoom(double height)
    {
        var s = Scale;
        var work = WorkArea(null);
        int maxH = work.HasValue ? (int)((work.Value.Bottom - work.Value.Top) * 0.92) : 900;
        int want = Math.Min(maxH, (int)Math.Ceiling(height * s));
        if (AppWindow.ClientSize.Height >= want) return;
        AppWindow.ResizeClient(new SizeInt32(AppWindow.ClientSize.Width, want));
        // still inside the screen after growing
        if (work is Native.RECT wa && AppWindow.Position.Y + AppWindow.Size.Height > wa.Bottom)
            AppWindow.Move(new PointInt32(AppWindow.Position.X, Math.Max(wa.Top, wa.Bottom - AppWindow.Size.Height)));
    }

    void BuildMesh()
    {
        var icon = new FontIcon { Glyph = "", FontSize = 13 };
        AutomationProperties.SetAccessibilityView(icon, Microsoft.UI.Xaml.Automation.Peers.AccessibilityView.Raw);
        meshButton.Content = Row(6, icon, meshTitle, meshBadge);
        meshButton.Padding = new Thickness(10, 3, 8, 4);
        meshButton.Flyout = meshFlyout;
        AutomationProperties.SetAutomationId(meshButton, "mesh");
        ToolTipService.SetToolTip(meshButton, "Turtle mesh: the turtles you are linked with");
        AutomationProperties.SetAutomationId(meshPanel, "mesh-menu");
        AutomationProperties.SetName(meshPanel, "Turtle mesh");
        meshFlyout.Content = new ScrollViewer { Content = meshPanel, MaxHeight = 520, Padding = new Thickness(0, 0, 4, 0) };
        meshFlyout.Opening += (_, _) => { meshKey = ""; RenderMeshMenu(); _ = m.LoadMesh(); };
        body.Children.Add(Row(8, meshButton));
    }

    /// The button's words and badge (every redraw: cheap); the panel only while it is open and its status changed.
    void RenderMesh()
    {
        var s = m.Mesh;
        meshTitle.Text = MeshMenu.ButtonTitle(s);
        var n = MeshMenu.UnreadTotal(s);
        meshBadge.Children.Clear();
        if (n > 0) meshBadge.Children.Add(MeshUi.Badge(n, "mesh-badge"));
        AutomationProperties.SetName(meshButton, MeshMenu.ButtonName(s));
        if (meshFlyout.IsOpen) RenderMeshMenu();
    }

    void RenderMeshMenu()
    {
        var s = m.Mesh;
        var key = System.Text.Json.JsonSerializer.Serialize(new
        {
            s = MeshMenu.StableKey(s), m.MeshNote, m.MeshBusy, name = m.TurtleName,
        });
        if (key == meshKey) return;
        meshKey = key;
        meshPanel.Children.Clear();
        var head = new Grid();
        head.ColumnDefinitions.Add(new ColumnDefinition { Width = new GridLength(1, GridUnitType.Star) });
        head.ColumnDefinitions.Add(new ColumnDefinition { Width = GridLength.Auto });
        var title = Text("Turtle mesh", 14, bold: true);
        title.VerticalAlignment = VerticalAlignment.Center;
        head.Children.Add(title);
        Button sw;
        if (s?.Running == true) sw = Btn("Turn Mesh Off", "mesh-off", async () => await m.MeshOff(), help: "Stop reading and sending anything until you turn it on");
        else if (s is { On: true, NeedsNewAgreement: not true }) sw = Btn("Turn Mesh On", "mesh-on", async () => await m.MeshOn());
        else sw = Btn("Turn Mesh On...", "mesh-turn-on", async () => await meshUi.ShowConnect(connect: false), help: "What turning it on means, then your yes");
        sw.IsEnabled = !m.MeshBusy && s != null;
        Grid.SetColumn(sw, 1);
        head.Children.Add(sw);
        meshPanel.Children.Add(head);
        if (s == null && m.MeshNote == null)
            meshPanel.Children.Add(Row(6, new ProgressRing { IsActive = true, Width = 14, Height = 14 }, Text("Reading...", 12, secondary: true)));
        if (s?.Running == true)
        {
            if (s.Links.Count == 0) meshPanel.Children.Add(Text("No connections yet", 12, secondary: true, id: "mesh-none"));
            foreach (var l in s.Links)
                meshPanel.Children.Add(meshUi.LinkRow(l, "mesh", () => meshFlyout.Hide()));
        }
        else if (s != null)
            meshPanel.Children.Add(Text($"Off. Turn it on to link {m.TurtleName} with turtles of people you choose.", 12, secondary: true, id: "mesh-off-line"));
        meshPanel.Children.Add(new Border { Height = 1, Background = Res("DividerStrokeColorDefaultBrush") });
        var bottom = Row(8,
            Btn("New Connection...", "mesh-new", async () => await meshUi.ShowConnect(), help: "Invite a turtle with a one-time code, or join with a code you got"),
            Btn("Details...", "mesh-details", () => { meshFlyout.Hide(); OpenSettings(SettingsFocus.Mesh); }, help: "Settings > Turtle mesh"));
        foreach (var b in bottom.Children.OfType<Button>()) b.IsEnabled = !m.MeshBusy;
        meshPanel.Children.Add(bottom);
        if (m.MeshNote is string note)
        {
            var t = Text(note, 12, id: "mesh-note");
            t.Foreground = Res("SystemFillColorCriticalBrush");
            meshPanel.Children.Add(t);
        }
    }

    // ---------- Artifacts: Share, Shared With, and items others share with you

    /// The Share view for one card (visible on every card; off with its reason when it cannot be shared).
    async Task ShareArtifact(Artifact a)
    {
        if (ArtifactText.ShareOffWhy(a) is string why) { m.Say(why); return; }
        await meshUi.ShowShare(a);
    }

    Task ShowSharedWith(Artifact a) => meshUi.ShowShareStatus(a);

    /// In Shared with me: Accept / Decline, arriving bars, what did not arrive.
    UIElement? IncomingShares() => meshUi.Incoming(Render, shareBusy);
}
