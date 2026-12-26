namespace TurtleCore;

/// The Repeat menu's choices and the `--every` words the toolkit takes (LoopsAndFiles.swift LoopSchedule).
public enum RepeatChoice { Every15, Every30, Hourly, Daily, Weekdays }

public static class LoopWords
{
    public static readonly RepeatChoice[] All =
        { RepeatChoice.Every15, RepeatChoice.Every30, RepeatChoice.Hourly, RepeatChoice.Daily, RepeatChoice.Weekdays };

    public static string Title(RepeatChoice c) => c switch
    {
        RepeatChoice.Every15 => "Every 15 minutes",
        RepeatChoice.Every30 => "Every 30 minutes",
        RepeatChoice.Hourly => "Every hour",
        RepeatChoice.Daily => "Every day at...",
        _ => "Weekdays at...",
    };

    public static bool NeedsTime(RepeatChoice c) => c is RepeatChoice.Daily or RepeatChoice.Weekdays;

    /// Minutes for the choices that need no time (null for Daily/Weekdays, which ask for a time first).
    public static int? Minutes(RepeatChoice c) => c switch
    {
        RepeatChoice.Every15 => 15,
        RepeatChoice.Every30 => 30,
        RepeatChoice.Hourly => 60,
        _ => null,
    };

    public static string Every(int minutes) => minutes == 60 ? "hourly" : minutes % 60 == 0 ? $"{minutes / 60}h" : $"{minutes}m";

    public static string Words(int minutes)
    {
        if (minutes == 60) return "Every hour";
        if (minutes % 60 == 0) return $"Every {minutes / 60} hours";
        return minutes == 1 ? "Every minute" : $"Every {minutes} minutes";
    }

    public static string LoopMade(string words, string name = Presenter.DefaultName) =>
        $"Loop made: {name} will do this {(words.Length == 0 ? "" : words[..1].ToLowerInvariant() + words[1..])}. See Loops.";
}
