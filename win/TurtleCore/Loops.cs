using System.Globalization;
using System.Text.Json.Serialization;
using System.Text.RegularExpressions;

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

/// One loop: a task Turtle does again on a schedule (`organism turtle loops --json` rows; LoopsAndFiles.swift TurtleLoop).
public sealed class TurtleLoop
{
    [JsonPropertyName("id")] public string Id { get; set; } = "";
    [JsonPropertyName("name")] public string? Name { get; set; }
    [JsonPropertyName("task")] public string? Task { get; set; }
    /// The toolkit's own words: "Every 30 minutes".
    [JsonPropertyName("schedule")] public string? Schedule { get; set; }
    [JsonPropertyName("every_min")] public int? EveryMin { get; set; }
    /// "HH:MM"
    [JsonPropertyName("daily")] public string? Daily { get; set; }
    /// all | weekdays
    [JsonPropertyName("days")] public string? Days { get; set; }
    [JsonPropertyName("on")] public bool? On { get; set; }
    [JsonPropertyName("notify")] public bool? Notify { get; set; }
    [JsonPropertyName("next_run_at")] public string? NextRunAt { get; set; }
    [JsonPropertyName("next_in_min")] public int? NextInMin { get; set; }
    [JsonPropertyName("last_run_at")] public string? LastRunAt { get; set; }
    /// queued | working | done | failed | stopped | skipped_busy
    [JsonPropertyName("last_result")] public string? LastResult { get; set; }
    [JsonPropertyName("last_result_at")] public string? LastResultAt { get; set; }
    [JsonPropertyName("last_skipped_at")] public string? LastSkippedAt { get; set; }
    [JsonPropertyName("last_reason")] public string? LastReason { get; set; }
    /// folder_not_granted | null
    [JsonPropertyName("last_reason_kind")] public string? LastReasonKind { get; set; }
    [JsonPropertyName("last_needs_folder")] public string? LastNeedsFolder { get; set; }
    [JsonPropertyName("last_details")] public List<string>? LastDetails { get; set; }
    [JsonPropertyName("last_turn_id")] public string? LastTurnId { get; set; }
    /// `loops run-now` reply only: nothing new was queued (its previous run still waits or runs).
    [JsonPropertyName("skipped")] public bool? Skipped { get; set; }

    [JsonIgnore] public bool IsOn => On != false;
    [JsonIgnore] public bool LastFailed => LastResult == "failed";
    [JsonIgnore] public string? LastWantedFolder => Presenter.WantedFolder(LastNeedsFolder);
    [JsonIgnore] public bool Running => LastResult is "working" or "queued";

    /// The row's title: its name, else the start of its task (60 characters, as Swift's prefix counts them).
    [JsonIgnore]
    public string Title
    {
        get
        {
            var n = Name?.Trim();
            if (!string.IsNullOrEmpty(n)) return n;
            var t = (Task ?? "").Trim();
            return t.Length == 0 ? "Loop" : LoopText.Prefix(t, 60);
        }
    }

    /// The schedule in plain words (the toolkit's, else said from the fields).
    [JsonIgnore] public string ScheduleWords => !string.IsNullOrEmpty(Schedule) ? Schedule : LoopSchedule.Of(this)?.Words ?? "No schedule";

    public TurtleLoop Copy() => (TurtleLoop)MemberwiseClone();
}

/// `loops --json`.
public sealed class LoopList
{
    [JsonPropertyName("loops")] public List<TurtleLoop>? Loops { get; set; }
}

/// `loops add|edit|run-now` print `{"loop": {...}}`; `loops remove` prints `{"removed": "<id>"}`.
public sealed class LoopReply
{
    [JsonPropertyName("loop")] public TurtleLoop? Loop { get; set; }
    [JsonPropertyName("removed")] public string? Removed { get; set; }
}

public enum ScheduleKind { Minutes, Daily, Weekdays }

/// A schedule as the New Loop form offers it, and the `--every` words the toolkit takes (LoopsAndFiles.swift LoopSchedule).
public sealed record LoopSchedule(ScheduleKind Kind, int Minutes = 0, string? At = null)
{
    public static LoopSchedule Every(int minutes) => new(ScheduleKind.Minutes, minutes);
    public static LoopSchedule DailyAt(string t) => new(ScheduleKind.Daily, 0, t);
    public static LoopSchedule WeekdaysAt(string t) => new(ScheduleKind.Weekdays, 0, t);

    public static LoopSchedule From(RepeatChoice c, string time = "09:00") => c switch
    {
        RepeatChoice.Every15 => Every(15),
        RepeatChoice.Every30 => Every(30),
        RepeatChoice.Hourly => Every(60),
        RepeatChoice.Daily => DailyAt(time),
        _ => WeekdaysAt(time),
    };

    /// The schedule a loop has now (null when it has none the app can say).
    public static LoopSchedule? Of(TurtleLoop l)
    {
        if (l.Daily is string t && LoopText.ParseClock(t) != null) return l.Days == "weekdays" ? WeekdaysAt(t) : DailyAt(t);
        if (l.EveryMin is int m && m > 0) return Every(m);
        return null;
    }

    /// `--every` as the toolkit takes it: 30m, 2h, hourly, daily@08:00, weekdays@08:00.
    public string EveryArg => Kind switch
    {
        ScheduleKind.Minutes => LoopWords.Every(Minutes),
        ScheduleKind.Daily => "daily@" + At,
        _ => "weekdays@" + At,
    };

    /// "Every 30 minutes", "Every hour", "Every 2 hours", "Every day at 08:00", "Weekdays at 08:00".
    public string Words => Kind switch
    {
        ScheduleKind.Minutes => LoopWords.Words(Minutes),
        ScheduleKind.Daily => "Every day at " + At,
        _ => "Weekdays at " + At,
    };

    /// The menu choice this schedule is (null: one the form does not offer, e.g. every 45 minutes; kept as it is).
    public RepeatChoice? Choice => Kind switch
    {
        ScheduleKind.Minutes => Minutes switch { 15 => RepeatChoice.Every15, 30 => RepeatChoice.Every30, 60 => RepeatChoice.Hourly, _ => null },
        ScheduleKind.Daily => RepeatChoice.Daily,
        _ => RepeatChoice.Weekdays,
    };

    public string? Time => Kind == ScheduleKind.Minutes ? null : At;
}

/// How times are shown: the zone and whether this PC shows 12-hour times (Windows: the user's short time format in
/// Settings > Time & language; the Mac: Language & Region).
public readonly record struct Clocks(TimeZoneInfo Zone, bool Twelve)
{
    public static Clocks Local => new(TimeZoneInfo.Local, TwelveHour(CultureInfo.CurrentCulture));

    /// 12-hour when the short time pattern has an hour of the 12-hour clock ("h:mm tt"), not "HH:mm".
    public static bool TwelveHour(CultureInfo c)
    {
        var p = c.DateTimeFormat.ShortTimePattern;
        return p.Contains('h') && !p.Contains('H');
    }

    public DateTime Wall(DateTimeOffset d) => TimeZoneInfo.ConvertTime(d, Zone).DateTime;
}

/// The loop words the Loops tab shows (LoopsAndFiles.swift Presenter extension); same words as the Mac app.
public static class LoopText
{
    /// The first n characters as a person counts them (Swift's String.prefix counts grapheme clusters).
    public static string Prefix(string s, int n)
    {
        var e = StringInfo.GetTextElementEnumerator(s);
        int count = 0, end = 0;
        while (count < n && e.MoveNext()) { count++; end = e.ElementIndex + ((string)e.Current).Length; }
        return s[..end];
    }

    /// "08:05" from an hour and minute (the toolkit's form: daily@08:00).
    public static string Clock(int hour, int minute) => $"{hour:00}:{minute:00}";

    /// A time as this PC shows times: "8:05 AM" (12-hour) or "08:05".
    public static string ShownClock(int hour, int minute, Clocks c)
    {
        if (!c.Twelve) return Clock(hour, minute);
        var h = hour % 12 == 0 ? 12 : hour % 12;
        return $"{h}:{minute:00}" + (hour < 12 ? " AM" : " PM");
    }

    static readonly Regex ClockWord = new(@"\b([01]?[0-9]|2[0-3]):([0-5][0-9])\b", RegexOptions.CultureInvariant);

    /// Schedule words with their times as this PC shows times ("Every day at 18:30" -> "Every day at 6:30 PM").
    public static string ShownSchedule(string words, Clocks c)
    {
        if (!c.Twelve) return words;
        return ClockWord.Replace(words, m => ParseClock(m.Value) is (int h, int mi) ? ShownClock(h, mi, c) : m.Value);
    }

    /// (8, 5) from "08:05"; null when it is not a time of day.
    public static (int Hour, int Minute)? ParseClock(string s)
    {
        // as Swift's split(separator:) (empty parts dropped) and Int("+8") (one leading sign allowed)
        var p = s.Split(':', StringSplitOptions.RemoveEmptyEntries);
        if (p.Length != 2 || p[0].Length > 2 || p[1].Length != 2) return null;
        if (!SwiftInt(p[0], out var h) || !SwiftInt(p[1], out var m)) return null;
        return h is >= 0 and <= 23 && m is >= 0 and <= 59 ? (h, m) : null;
    }

    static bool SwiftInt(string s, out int v)
    {
        v = 0;
        var digits = s.Length > 0 && (s[0] == '+' || s[0] == '-') ? s[1..] : s;
        if (digits.Length == 0 || !digits.All(char.IsAsciiDigit)) return false;
        v = int.Parse(digits, CultureInfo.InvariantCulture) * (s[0] == '-' ? -1 : 1);
        return true;
    }

    /// "Next run in 12 min", "Next run in 2 h 5 min", "Next run Monday at 08:00", "Off", "Running now".
    public static string LoopNext(TurtleLoop l, DateTimeOffset now, Clocks c)
    {
        if (!l.IsOn) return "Off";
        if (l.LastResult == "working") return "Running now";
        var minutes = l.NextInMin;
        var at = Presenter.Date(l.NextRunAt);
        if (minutes == null && at is DateTimeOffset d) minutes = (int)Math.Ceiling((d - now).TotalSeconds / 60);
        if (minutes is not int m) return "Not scheduled yet";
        if (m <= 0) return "Next run any moment";
        if (m < 60) return $"Next run in {m} min";
        if (m < 12 * 60)
        {
            int h = m / 60, r = m % 60;
            return r == 0 ? $"Next run in {h} h" : $"Next run in {h} h {r} min";
        }
        return "Next run " + DayAndTime(at ?? now.AddMinutes(m), now, c);
    }

    /// "Last: done 10:42", "Last: did not finish yesterday", "Waiting to start", "Not run yet".
    public static string LoopLast(TurtleLoop l, DateTimeOffset now, Clocks c)
    {
        if (l.LastResult is not string r) return "Not run yet";
        if (r == "queued") return "Waiting to start";
        if (r == "working") return "Working on it now";
        var word = r switch
        {
            "done" => "done",
            "failed" => "did not finish",
            "stopped" => "stopped",
            "skipped_busy" => "skipped, the last run was still going",
            _ => r.Replace("_", " "),
        };
        if (Presenter.Date(l.LastResultAt ?? l.LastRunAt) is not DateTimeOffset d) return "Last: " + word;
        return "Last: " + word + " " + ShortWhen(d, now, c);
    }

    /// Whether the last run needs a look (an orange mark on the row).
    public static bool LoopLastBad(TurtleLoop l) => l.LastResult == "failed";

    /// "10:42" today, "yesterday 10:42", "Mon 10:42" this week, "12 Dec" before.
    public static string ShortWhen(DateTimeOffset d, DateTimeOffset now, Clocks c)
    {
        DateTime wd = c.Wall(d), wn = c.Wall(now);
        var time = ShownClock(wd.Hour, wd.Minute, c);
        if (wd.Date == wn.Date) return time;
        if (wd.Date == wn.Date.AddDays(-1)) return "yesterday " + time;
        if (Math.Abs((now - d).TotalSeconds) < 6 * 86400)
            return wd.ToString("ddd", CultureInfo.InvariantCulture) + " " + time;
        return wd.ToString("d MMM", CultureInfo.InvariantCulture);
    }

    /// "today at 08:00", "tomorrow at 08:00", "Monday at 08:00" (a run more than 12 hours away).
    public static string DayAndTime(DateTimeOffset d, DateTimeOffset now, Clocks c)
    {
        DateTime wd = c.Wall(d), wn = c.Wall(now);
        var time = ShownClock(wd.Hour, wd.Minute, c);
        if (wd.Date == wn.Date) return "today at " + time;
        if (wd.Date == wn.Date.AddDays(1)) return "tomorrow at " + time;
        return wd.ToString("dddd", CultureInfo.InvariantCulture) + " at " + time;
    }

    /// "812 bytes", "2.4 KB", "1.1 MB", "3.0 GB" (1 KB = 1000 bytes).
    public static string Size(long bytes)
    {
        if (bytes < 1000) return bytes == 1 ? "1 byte" : $"{bytes} bytes";
        string[] units = { "KB", "MB", "GB", "TB" };
        double v = bytes / 1000.0;
        int i = 0;
        while (v >= 999.95 && i < units.Length - 1) { v /= 1000; i++; }
        return Presenter.Printf(v, 1) + " " + units[i];
    }

    /// Run Now answered that nothing new was queued (its previous run still waits or runs).
    public static bool RunNowSkipped(LoopReply? reply) =>
        reply?.Loop is TurtleLoop l && (l.Skipped == true || l.LastResult == "skipped_busy");

    /// The flash after Run Now.
    public static string RunNowText(LoopReply? reply, string name = Presenter.DefaultName) =>
        RunNowSkipped(reply) ? "Already waiting to run; not added again." : $"Started. {name} does it next.";
}

/// The New Loop / Edit Loop form (AppModel.swift LoopDraft; Editing null = a new loop).
public sealed class LoopDraft
{
    public string? Editing { get; set; }
    public string Name { get; set; } = "";
    public string Task { get; set; } = "";
    /// null = keep the loop's own schedule (one the menu does not offer).
    public RepeatChoice? Choice { get; set; } = RepeatChoice.Hourly;
    public LoopSchedule? Keep { get; set; }
    /// The toolkit's own words for Keep (as the Loops row says it).
    public string? KeepWords { get; set; }
    /// Opened by Repeat with the task box's text: Cancel puts it back.
    public string? FromTaskBox { get; set; }
    public int Hour { get; set; } = 9;
    public int Minute { get; set; }
    public bool Notify { get; set; } = true;

    public LoopSchedule? Schedule => Choice is RepeatChoice c ? LoopSchedule.From(c, LoopText.Clock(Hour, Minute)) : Keep;

    public LoopDraft() { }

    public LoopDraft(TurtleLoop l)
    {
        Editing = l.Id;
        Name = l.Name ?? "";
        Task = l.Task ?? "";
        Notify = l.Notify != false;
        var s = LoopSchedule.Of(l);
        Choice = s?.Choice;
        Keep = s != null && s.Choice == null ? s : null;
        if (Keep != null) KeepWords = l.ScheduleWords;
        if (s == null) Choice = RepeatChoice.Hourly;
        if (s?.Time is string t && LoopText.ParseClock(t) is (int h, int m)) { Hour = h; Minute = m; }
    }
}
