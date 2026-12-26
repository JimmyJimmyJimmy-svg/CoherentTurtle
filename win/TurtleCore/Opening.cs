namespace TurtleCore;

public enum OpenAction
{
    /// an app Turtle runs here (http://127.0.0.1 or localhost): start it (`app open`), then the browser
    App,
    /// a document or picture: opened with the program Windows uses for it
    Open,
    /// a folder: shown in File Explorer
    Folder,
    /// anything that could run something, or that Turtle cannot judge: shown selected in File Explorer, never opened
    Reveal,
    /// not opened and not shown (another computer's path, a hidden stream, a device): `Why` says so
    Refuse,
}

public sealed record OpenDecision(OpenAction Action, string Path, string? Why = null);

/// What Open does with a path a task named as its result (Windows). The Mac app opens a file unless it would run
/// something (AppModel.swift open(path:)); on Windows the rule is the other way round, an ALLOWLIST: only documents,
/// pictures, sound and video open on a click; everything else is shown in File Explorer (review W6a r1 B1: a blocklist
/// missed .chm, .rdp, .scf, macro Office files, "evil.exe." and ".exe"; a task's files carry no Mark of the Web, so
/// SmartScreen and Protected View never step in). Another computer's path (\\host\share) is refused outright:
/// touching it sends the Windows login to that host (review M2).
public static class Opening
{
    /// Opened on a click. Office files are left out on purpose (a task-made .docx opens outside Protected View).
    public static readonly HashSet<string> Documents = new(StringComparer.OrdinalIgnoreCase)
    {
        "txt", "md", "markdown", "csv", "tsv", "log", "json", "yaml", "yml", "toml", "xml", "css",
        "html", "htm", "svg", "pdf",
        "png", "jpg", "jpeg", "gif", "webp", "bmp", "tif", "tiff", "avif", "heic",
        "mp3", "wav", "m4a", "flac", "ogg", "opus", "aac",
        "mp4", "m4v", "mov", "webm", "mkv", "avi",
    };

    static bool IsSep(char c) => c == '\\' || c == '/';

    /// The decision from the path's text alone (no disk access): the rules a UI check can see in sample mode.
    public static OpenDecision ByName(string raw)
    {
        var p = raw.Trim();
        if (Presenter.IsAppUrl(p)) return new(OpenAction.App, p);
        if (p.Length == 0) return new(OpenAction.Refuse, raw, "There is no file to open.");
        if (p.Length >= 2 && IsSep(p[0]) && IsSep(p[1]))
            return new(OpenAction.Refuse, raw, "That file is on another computer; Turtle only opens files on this PC.");
        // a local path with a drive: C:\... (a relative path, "C:x" or a URL of another kind is not a result)
        if (!(p.Length >= 3 && char.IsAsciiLetter(p[0]) && p[1] == ':' && IsSep(p[2])))
            return new(OpenAction.Refuse, raw, "That is not a file on this PC.");
        if (p.IndexOf(':', 2) >= 0)
            return new(OpenAction.Refuse, raw, "That names a hidden part of a file; Turtle does not open it.");
        if (p.IndexOfAny(new[] { '*', '?', '"', '<', '>', '|' }) >= 0)
            return new(OpenAction.Refuse, raw, "That is not a file name Windows allows.");
        var name = Presenter.LastPathComponent(p);
        if (IsSep(p[^1])) return new(OpenAction.Folder, p);
        // a name ending in a dot or space is not what Windows will open ("evil.exe." opens evil.exe): only shown
        if (name.EndsWith('.') || name.EndsWith(' ')) return new(OpenAction.Reveal, p);
        int dot = name.LastIndexOf('.');
        if (dot <= 0 || dot == name.Length - 1) return new(OpenAction.Reveal, p);
        return Documents.Contains(name[(dot + 1)..]) ? new(OpenAction.Open, p) : new(OpenAction.Reveal, p);
    }

    /// The decision for a path on this PC now: by name, then on what is really there (a link is followed to its final
    /// target, which must pass the same rules; a folder is shown; a missing file is said).
    static readonly System.Text.RegularExpressions.Regex LocalTarget =
        new(@"^(\\\?\?\\|\\\\\?\\)?[A-Za-z]:\\", System.Text.RegularExpressions.RegexOptions.CultureInvariant);

    /// Is every part of this local path on this PC? Checked from the drive down WITHOUT following anything: a network
    /// drive, or a link/junction anywhere on the way whose target is another computer, is refused before any call
    /// that would open it (opening it sends the Windows login there; review W6a r2 R1). Reading a part's attributes
    /// and link text does not follow the link.
    public static string? NotLocal(string full)
    {
        var root = Path.GetPathRoot(full);
        if (string.IsNullOrEmpty(root)) return "That is not a file on this PC.";
        try
        {
            if (new DriveInfo(root).DriveType == DriveType.Network)
                return "That file is on another computer; Turtle only opens files on this PC.";
        }
        catch (ArgumentException) { return "That is not a file on this PC."; }
        var parts = full[root.Length..].Split('\\', StringSplitOptions.RemoveEmptyEntries);
        var cur = root;
        foreach (var part in parts)
        {
            cur = Path.Combine(cur, part);
            FileAttributes a;
            try { a = File.GetAttributes(cur); }
            catch (Exception e) when (e is FileNotFoundException or DirectoryNotFoundException) { return null; }   // nothing further exists
            catch (Exception e) when (e is IOException or UnauthorizedAccessException) { return "Turtle cannot look at that file."; }
            if ((a & FileAttributes.ReparsePoint) == 0) continue;
            string? target;
            try
            {
                target = (a & FileAttributes.Directory) != 0 ? new DirectoryInfo(cur).LinkTarget : new FileInfo(cur).LinkTarget;
            }
            catch (IOException) { return "Turtle cannot tell where that link leads."; }
            // a reparse point that is not a link (a OneDrive file, a deduplicated file) has no link text: it stays here
            if (target != null && !LocalTarget.IsMatch(target) && !(target.Length > 0 && target[0] != '\\' && target[0] != '/' && !target.Contains(':')))
                return "That file is reached through a link to another computer; Turtle only opens files on this PC.";
        }
        return null;
    }

    public static OpenDecision Decide(string raw)
    {
        var d = ByName(raw);
        if (d.Action is OpenAction.App or OpenAction.Refuse) return d;
        try
        {
            if (NotLocal(Path.GetFullPath(d.Path)) is string why) return new(OpenAction.Refuse, raw, why);
        }
        catch (Exception e) when (e is ArgumentException or NotSupportedException or PathTooLongException)
        {
            return new(OpenAction.Refuse, raw, "That is not a file name Windows allows.");
        }
        string full;
        try { full = Path.GetFullPath(d.Path); }
        catch (Exception e) when (e is ArgumentException or NotSupportedException or PathTooLongException)
        {
            return new(OpenAction.Refuse, raw, "That is not a file name Windows allows.");
        }
        FileSystemInfo info = Directory.Exists(full) ? new DirectoryInfo(full) : new FileInfo(full);
        if (!info.Exists) return new(OpenAction.Refuse, raw, "That file is no longer there.");
        if (info.LinkTarget != null)
        {
            FileSystemInfo? target;
            try { target = info.ResolveLinkTarget(returnFinalTarget: true); }
            catch (IOException) { target = null; }
            if (target == null || !target.Exists) return new(OpenAction.Refuse, raw, "That link leads nowhere.");
            var t = ByName(target.FullName);
            if (t.Action == OpenAction.Refuse) return t with { Path = raw };
            // the link itself is what File Explorer shows; what opens must pass on both names
            if (target is DirectoryInfo) return new(OpenAction.Folder, full);
            return t.Action == OpenAction.Open && d.Action == OpenAction.Open ? new(OpenAction.Open, full) : new(OpenAction.Reveal, full);
        }
        if (info is DirectoryInfo) return new(OpenAction.Folder, full);
        // the name Windows uses for it now must pass too (GetFullPath drops trailing dots and spaces)
        var now = ByName(full);
        return d.Action == OpenAction.Open && now.Action == OpenAction.Open ? new(OpenAction.Open, full) : new(OpenAction.Reveal, full);
    }
}
