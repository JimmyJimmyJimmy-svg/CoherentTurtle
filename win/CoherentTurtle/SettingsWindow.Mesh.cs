using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Automation;
using Microsoft.UI.Xaml.Controls;
using TurtleCore;

namespace CoherentTurtle;

/// Settings > Turtle mesh (W7; the Mac's MeshSection): the switch, every connection with Message... (owner 2026-12-27:
/// keep a Settings entry for messages too), Ping and its "..." menu, New Connection..., your name and ID, Leave...
/// What the Windows app does not have yet is said in one line. The section's body is rebuilt only when the status
/// changed (its dialogs come from MeshUi, inside this window).
internal sealed partial class SettingsWindow
{
    GroupStack meshSection = null!, meshBody = null!;
    MeshUi? meshUiField;
    string meshKey = "";

    MeshUi meshUi => meshUiField ??= new MeshUi(m, () => Content?.XamlRoot);

    void BuildMeshSection()
    {
        (meshSection, _, meshBody) = Section("mesh", "Turtle mesh");
        form.Children.Add(meshSection);
    }

    void RenderMeshSection(string name)
    {
        var s = m.Mesh;
        var key = System.Text.Json.JsonSerializer.Serialize(new
        {
            s = MeshMenu.StableKey(s), m.MeshNote, m.MeshBusy, name,
        });
        if (key == meshKey) return;
        meshKey = key;
        Rebuild(meshBody, () =>
        {
            var b = Stack(8);
            var head = new Grid();
            head.ColumnDefinitions.Add(new ColumnDefinition { Width = new GridLength(1, GridUnitType.Star) });
            head.ColumnDefinitions.Add(new ColumnDefinition { Width = GridLength.Auto });
            var state = Text(s == null ? "Reading..." : s.Running ? "On" : "Off", 13, id: "settings-mesh-state");
            state.VerticalAlignment = VerticalAlignment.Center;
            head.Children.Add(state);
            Button sw;
            if (s?.Running == true) sw = Btn("Turn Off", "settings-mesh-off", async () => await m.MeshOff(), spoken: "Turn turtle mesh off");
            else if (s is { On: true, NeedsNewAgreement: not true }) sw = Btn("Turn On", "settings-mesh-on", async () => await m.MeshOn(), spoken: "Turn turtle mesh on");
            else sw = Btn("Turn On...", "settings-mesh-turn-on", async () => await meshUi.ShowConnect(connect: false), spoken: "Turn turtle mesh on");
            sw.IsEnabled = s != null && !m.MeshBusy;
            Grid.SetColumn(sw, 1);
            head.Children.Add(sw);
            b.Children.Add(head);
            if (s?.Running == true)
            {
                if (s.Links.Count == 0) b.Children.Add(Text("No connections yet.", 12, secondary: true));
                foreach (var l in s.Links) b.Children.Add(meshUi.LinkRow(l, "settings-mesh"));
                b.Children.Add(Btn("New Connection...", "settings-mesh-new", async () => await meshUi.ShowConnect(),
                    help: "Invite a turtle with a one-time code, or join with a code you got"));
            }
            else if (s != null)
                b.Children.Add(Text($"Link {name} with the turtles of people you choose: send each other messages and share items. Nothing is sent until you turn it on.", 12, secondary: true));
            if (s?.On == true)
            {
                var me = (ArtifactText.ShownText(s.MeName, 40) ?? "-") + (ArtifactText.ShortFingerprint(s.MeFingerprint) is string fp ? "  ·  ID " + fp : "");
                var meText = Text(me, 12, secondary: true, id: "settings-mesh-me");
                meText.IsTextSelectionEnabled = true;
                b.Children.Add(meText);
                if (s.InPerDay is int inD && s.OutPerDay is int outD)
                    b.Children.Add(Text($"Limits per connection: {inD} messages in and {outD} out a day, {s.MessageBytes ?? MeshContactMenu.TextMax} bytes each.", 11, secondary: true));
                b.Children.Add(Btn("Leave...", "settings-mesh-leave", async () =>
                {
                    if (await meshUi.Confirm("Leave turtle mesh?",
                            "Deletes your mesh keys, contacts and record from this PC. What other turtles already received stays in their own record.",
                            "Leave and Delete My Record", "mesh-leave-dialog"))
                        await m.MeshLeave();
                }));
            }
            b.Children.Add(Text("Your mesh record, your own relay, linking through a shared folder, Jimmy, what your turtle can do for others and projects come in a later Windows test build.", 11, secondary: true, id: "settings-mesh-later"));
            if (m.MeshNote is string note)
            {
                var t = Text(note, 12, id: "settings-mesh-note");
                t.Foreground = Res("SystemFillColorCriticalBrush");
                b.Children.Add(t);
            }
            return b;
        });
    }
}
