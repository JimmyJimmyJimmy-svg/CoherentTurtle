namespace TurtleCore;

/// Settings and Advanced (Mac AppModel.swift "settings" part + openAdvanced). W6b-2b unit: Settings + Advanced.
public sealed partial class AppModel
{
    /// The advanced web console, signed in with a fresh owner code (Mac openAdvanced).
    public Task OpenAdvanced()
    {
        Say("The advanced console on Windows comes in the next Windows test build.");
        return Task.CompletedTask;
    }
}
