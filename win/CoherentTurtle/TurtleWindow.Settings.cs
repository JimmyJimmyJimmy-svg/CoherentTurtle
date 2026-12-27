using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Automation;
using Microsoft.UI.Xaml.Controls;
using TurtleCore;

namespace CoherentTurtle;

/// What Settings opens on (Choose a Model... in the status card, Open Settings... under a loop that needed a folder,
/// Open on the window's safety line: Safety; a snapshot pointed at: Snapshots; the mesh menu's Details...: Turtle mesh).
internal enum SettingsFocus { None, ChooseModel, Folders, Password, Snapshots, Safety, Mesh }

/// Settings (Mac SettingsView in Views.swift + ModelSettings.swift): its own window, like Watch. W6b-2b unit: Settings.
internal sealed partial class TurtleWindow
{
    SettingsWindow? settings;

    /// Opens Settings (the one Settings window), on the model choice, the folders or the password when asked.
    internal void OpenSettings(SettingsFocus focus)
    {
        if (settings == null)
        {
            if (m.Preview) m.UseSettingsSample();
            settings = new SettingsWindow(m, assets, (path, folderItself) => Reveal(path, folderItself));
            // the app quits through this window's Close (TurtleWindow.CloseForQuit): Settings and the console go too
            Closed += (_, _) => { settings?.CloseForQuit(); m.StopConsole(); };
        }
        settings.ShowFor(focus, AppWindow.Position);
    }
}
