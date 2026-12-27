using System.Diagnostics;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Automation;
using Microsoft.UI.Xaml.Automation.Peers;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Media;
using TurtleCore;

namespace CoherentTurtle;

/// Settings > Use your own browser (W8; the Mac's capability switch "own_browser" with OwnBrowserSetup under it).
/// Top: the switch (pressable only where the toolkit lets it be switched), its status, what it does, and, while this PC
/// cannot run browser work (the toolkit's offline_tasks: the installer's admin step), the one plain sentence that says
/// so (SafetyWindows.StopBrowserRefused) with what to do about it. Then "Also with cloud models". When it is on: connected, or the guided setup (install the helper once; open
/// Chrome's or Edge's extensions page; load the Turtle extension folder); the sites answered; Recent browser activity.
/// The switches are built once and kept (W6b-1 M3); the part under them is rebuilt only when what it shows changed.
internal sealed partial class SettingsWindow
{
    GroupStack ownSection = null!, ownBody = null!;
    readonly ToggleSwitch ownSwitch = new();
    readonly ToggleSwitch ownCloudSwitch = new() { Margin = new Thickness(16, 0, 0, 0) };
    readonly TextBlock ownStatus = Text("", 12, secondary: true, id: "own-browser-status");
    readonly TextBlock ownRefused = Text("", 12, id: "own-browser-refused");
    readonly TextBlock ownLater = Text("", 12, secondary: true, id: "own-browser-later");
    readonly TextBlock ownCloudDetail = Text("", 11, secondary: true, id: "own-browser-cloud-detail");
    bool settingOwn, ownActivityOpen;
    string ownKey = "", ownSetupNote = "";

    void BuildOwnBrowserSection()
    {
        (ownSection, _, var b) = Section("own-browser", OwnBrowserWin.Title);
        AutomationProperties.SetAutomationId(ownSwitch, "own-browser-switch");
        AutomationProperties.SetName(ownSwitch, OwnBrowserWin.Title);
        ownSwitch.Header = OwnBrowserWin.Title;
        ownSwitch.Toggled += async (_, _) =>
        {
            if (settingOwn) return;
            await m.SetOwnBrowserCapability("own_browser", ownSwitch.IsOn);
            Render();
        };
        AutomationProperties.SetAutomationId(ownCloudSwitch, "own-browser-cloud-switch");
        AutomationProperties.SetName(ownCloudSwitch, OwnBrowserWin.CloudTitle);
        ownCloudSwitch.Header = OwnBrowserWin.CloudTitle;
        ownCloudSwitch.Toggled += async (_, _) =>
        {
            if (settingOwn) return;
            await m.SetOwnBrowserCapability("own_browser_cloud", ownCloudSwitch.IsOn);
            Render();
        };
        ownCloudDetail.Margin = new Thickness(16, 0, 0, 0);
        ownRefused.Foreground = Res("SystemFillColorCautionBrush");
        AutomationProperties.SetLiveSetting(ownRefused, AutomationLiveSetting.Polite);
        b.Children.Add(ownSwitch);
        b.Children.Add(ownStatus);
        b.Children.Add(Text(OwnBrowserWin.Detail, 12, secondary: true, id: "own-browser-detail"));
        b.Children.Add(ownRefused);
        b.Children.Add(ownLater);
        b.Children.Add(ownCloudSwitch);
        b.Children.Add(ownCloudDetail);
        ownBody = Stack(8);
        b.Children.Add(ownBody);
        form.Children.Add(ownSection);
    }

    void RenderOwnBrowserSection(string name)
    {
        var row = m.OwnBrowserCap;
        var cloud = m.OwnBrowserCloudCap;
        var s = m.OwnBrowserNow;
        bool ready = m.OfflineReady;
        bool on = OwnBrowserWin.IsOn(row, s, ready);

        settingOwn = true;
        ownSwitch.IsEnabled = OwnBrowserWin.CanSwitch(row, ready) && !m.OwnBrowserBusy;
        if (ownSwitch.IsOn != on) ownSwitch.IsOn = on;
        ownCloudSwitch.IsEnabled = OwnBrowserWin.CanSwitch(cloud, ready) && !m.OwnBrowserBusy;
        if (ownCloudSwitch.IsOn != (cloud?.On == true)) ownCloudSwitch.IsOn = cloud?.On == true;
        settingOwn = false;
        // with the switch on and a status that says otherwise, the switch's own word wins ("Works" once connected)
        ownStatus.Text = OwnBrowserWin.StatusWord(row);
        AutomationProperties.SetName(ownStatus, ownStatus.Text);
        var refused = OwnBrowserWin.RefusedLine(ready);
        ownRefused.Text = refused ?? "";
        Show(ownRefused, refused != null);
        ownLater.Text = refused != null ? OwnBrowserWin.AllowLine(m.OfflineTasksNow) : "";
        AutomationProperties.SetName(ownLater, ownLater.Text);
        Show(ownLater, refused != null);
        // the toolkit's own words for the cloud switch, said for this PC
        ownCloudDetail.Text = (cloud?.Detail ?? "").Replace("your Mac", "this PC").Replace("this Mac", "this PC");
        Show(ownCloudSwitch, cloud != null);
        Show(ownCloudDetail, cloud != null && ownCloudDetail.Text.Length > 0);

        var key = System.Text.Json.JsonSerializer.Serialize(new
        {
            on, ready, st = s?.Key(), m.OwnBrowserNote, m.CapabilitiesNote, m.HelperLine, m.ExtensionFolder, m.OwnBrowserBusy,
            ownActivityOpen, ownSetupNote, name,
        });
        if (key == ownKey) return;
        ownKey = key;
        Rebuild(ownBody, () => OwnBrowserBody(on, s));
    }

    UIElement OwnBrowserBody(bool on, OwnBrowserState? s)
    {
        var b = Stack(8);
        if (on)
        {
            if (s?.Connected == true)
            {
                var ok = Text("✔ " + OwnBrowserWin.ConnectedLine, 13, id: "own-browser-connected");
                ok.Foreground = Res("SystemFillColorSuccessBrush");
                AutomationProperties.SetName(ok, OwnBrowserWin.ConnectedLine);
                b.Children.Add(ok);
            }
            else b.Children.Add(Setup());

            if (s != null && s.Sites.Count > 0)
            {
                b.Children.Add(Text("Sites", 12, bold: true));
                var list = Stack(2);
                AutomationProperties.SetAutomationId(list, "own-browser-sites");
                AutomationProperties.SetName(list, "Sites");
                foreach (var (site, answer) in s.Sites)
                {
                    var g = new Grid { ColumnSpacing = 8 };
                    g.ColumnDefinitions.Add(new ColumnDefinition { Width = new GridLength(1, GridUnitType.Star) });
                    g.ColumnDefinitions.Add(new ColumnDefinition { Width = GridLength.Auto });
                    var shown = OwnBrowser.Shown(site, 80);
                    var t = Text($"{shown}   {OwnBrowser.SiteWord(answer)}", 12, id: "own-site-" + site);
                    t.VerticalAlignment = VerticalAlignment.Center;
                    g.Children.Add(t);
                    var forget = Btn("Forget", "own-forget-" + site, async () => await m.ForgetOwnBrowserSite(site),
                        spoken: $"Forget {shown}", help: "Turtle asks again the next time it wants to open this site");
                    forget.IsEnabled = !m.OwnBrowserBusy;
                    Grid.SetColumn(forget, 1);
                    g.Children.Add(forget);
                    list.Children.Add(g);
                }
                b.Children.Add(list);
            }

            var rows = s?.Activity ?? new();
            var lines = Stack(2);
            if (rows.Count == 0) lines.Children.Add(Text("Nothing yet.", 12, secondary: true, id: "own-activity-none"));
            int i = 0;
            foreach (var r in rows.Take(OwnBrowser.ActivityMax))
            {
                var t = Text(OwnBrowser.Shown(OwnBrowser.ActivityLine(r), 300), 11, secondary: true, id: $"own-activity-{i++}", maxLines: 1);
                t.FontFamily = new FontFamily("Cascadia Mono, Consolas");
                ToolTipService.SetToolTip(t, t.Text);
                lines.Children.Add(t);
            }
            var exp = new Expander
            {
                Header = "Recent browser activity", Content = lines, IsExpanded = ownActivityOpen,
                HorizontalAlignment = HorizontalAlignment.Stretch, HorizontalContentAlignment = HorizontalAlignment.Stretch,
            };
            AutomationProperties.SetAutomationId(exp, "own-browser-activity");
            AutomationProperties.SetName(exp, "Recent browser activity");
            exp.Expanding += (_, _) => ownActivityOpen = true;
            exp.Collapsed += (_, _) => ownActivityOpen = false;
            b.Children.Add(exp);
        }
        foreach (var (note, id) in new[] { (m.OwnBrowserNote, "own-browser-note"), (m.CapabilitiesNote, "own-browser-caps-note"),
                                           (ownSetupNote.Length > 0 ? ownSetupNote : null, "own-browser-setup-note") })
        {
            if (note == null) continue;
            var t = Text(note, 12, id: id);
            t.Foreground = Res("SystemFillColorCriticalBrush");
            AutomationProperties.SetLiveSetting(t, AutomationLiveSetting.Assertive);
            b.Children.Add(t);
        }
        return b;
    }

    /// The guided setup: the Mac's steps, with the helper Windows installs once and both Chrome and Edge.
    UIElement Setup()
    {
        var b = Stack(6);
        AutomationProperties.SetAutomationId(b, "own-browser-setup");
        AutomationProperties.SetName(b, OwnBrowserWin.SetupHead);
        b.Children.Add(Text(OwnBrowserWin.SetupHead, 13, bold: true));

        b.Children.Add(Text(OwnBrowserWin.StepHelper, 12, id: "own-step-helper"));
        var install = Btn("Install the Helper", "own-browser-install", async () => await m.InstallOwnBrowserHelper(),
            help: "Writes the helper's file in your app data folder and tells Chrome and Edge where it is (for you only)");
        install.IsEnabled = !m.OwnBrowserBusy;
        b.Children.Add(install);
        if (m.HelperLine is string hl) b.Children.Add(Text(hl, 12, secondary: true, id: "own-browser-helper"));

        b.Children.Add(Text(OwnBrowserWin.StepDeveloper, 12, id: "own-step-developer"));
        b.Children.Add(Row(8,
            Btn("Open Chrome's extensions page", "own-browser-open-chrome", () => OpenExtensionsPage("chrome")),
            Btn("Open Edge's", "own-browser-open-edge", () => OpenExtensionsPage("edge"), spoken: "Open Edge's extensions page")));

        b.Children.Add(Text(OwnBrowserWin.StepLoad, 12, id: "own-step-load"));
        var folder = m.ExtensionFolder;
        var path = Text(folder ?? "Install the helper first: it puts the extension folder in place.", 11, secondary: true, id: "own-browser-folder");
        path.IsTextSelectionEnabled = true;
        if (folder != null) path.FontFamily = new FontFamily("Cascadia Mono, Consolas");
        b.Children.Add(path);
        var copy = Btn("Copy the Folder's Path", "own-browser-copy-folder", () => CopyText(folder!));
        var showF = Btn("Show the Folder", "own-browser-show-folder", () => reveal(folder!, true),
            spoken: "Show the Turtle extension folder");
        copy.IsEnabled = showF.IsEnabled = folder != null;
        b.Children.Add(Row(8, copy, showF));
        b.Children.Add(Text(OwnBrowserWin.StepDone, 12, id: "own-step-done"));
        return b;
    }

    void CopyText(string text)
    {
        if (m.Preview) { _ = m.Toolkit.Run(new[] { "(app)", "copy", text }); return; }
        var dp = new Windows.ApplicationModel.DataTransfer.DataPackage();
        dp.SetText(text);
        try { Windows.ApplicationModel.DataTransfer.Clipboard.SetContent(dp); }
        catch (Exception e) when (e is System.Runtime.InteropServices.COMException or UnauthorizedAccessException) { }
    }

    /// The browser's own program with its extensions page (the Mac opens chrome://extensions in Chrome the same way).
    void OpenExtensionsPage(string browser)
    {
        var url = OwnBrowserWin.ExtensionsPage(browser);
        ownSetupNote = "";
        if (m.Preview) { _ = m.Toolkit.Run(new[] { "(app)", "open-extensions", url }); Render(); return; }
        var exe = OwnBrowserWin.Candidates(browser, Environment.GetEnvironmentVariable).FirstOrDefault(File.Exists);
        if (exe == null) { ownSetupNote = OwnBrowserWin.NotInstalled(browser); Render(); return; }
        var psi = new ProcessStartInfo(exe) { UseShellExecute = false };
        psi.ArgumentList.Add(url);
        try { Process.Start(psi); }
        catch (System.ComponentModel.Win32Exception e) { ownSetupNote = $"{OwnBrowserWin.BrowserName(browser)} could not open: {e.Message}"; }
        Render();
    }
}
