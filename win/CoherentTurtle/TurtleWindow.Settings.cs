using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Automation;
using Microsoft.UI.Xaml.Controls;
using TurtleCore;

namespace CoherentTurtle;

/// What Settings opens on (Choose a Model... in the status card, Open Settings... under a loop that needed a folder).
internal enum SettingsFocus { None, ChooseModel, Folders, Password }

/// Settings (Mac SettingsView in Views.swift + ModelSettings.swift): its own window, like Watch. W6b-2b unit: Settings.
internal sealed partial class TurtleWindow
{
    void OpenSettings(SettingsFocus focus) => m.Say("Settings on Windows come in the next Windows test build.");
}
