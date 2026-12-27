using System.Diagnostics;
using System.Text.Json;
using System.Text.Json.Nodes;
using System.Text.Json.Serialization;

namespace TurtleCore;

/// Settings and Advanced (Mac AppModel.swift "settings" part + openAdvanced). W6b-2b unit: Settings + Advanced.
/// No UI types: the Settings window reads these and calls these; `Changed` says when to draw again.
public sealed partial class AppModel
{
    // ---- Name (setTurtleName, loadName)

    /// the name being typed in Settings, and why the typed name was not saved
    public string NameDraft { get; set; } = "";
    public string? NameError { get; private set; }
    /// a Settings action that went wrong (red, in the Settings window: the spend limit, Advanced, the sign-in switch)
    public string? SettingsError { get; private set; }

    /// The name already set, for the name field (reset: the field shows the saved name, as Settings opening does).
    public void LoadName(bool reset = false)
    {
        if (reset || NameDraft.Length == 0) NameDraft = TurtleName == Presenter.DefaultName ? "" : TurtleName;
        if (reset) NameError = null;
        Fire();
    }

    /// Whether Save can be pressed: a usable name that differs from the one in use.
    public bool NameSavable(string typed)
    {
        var t = typed.Trim();
        if (t.Length > 0 && Presenter.CleanName(t) == null) return false;
        return (Presenter.CleanName(t) ?? Presenter.DefaultName) != TurtleName;
    }

    /// Name the turtle (`turtle set name`; empty = back to Turtle). False when the name can't be used.
    public async Task<bool> SetTurtleName(string text)
    {
        var t = text.Trim();
        var clean = Presenter.CleanName(t);
        if (t.Length > 0 && clean == null) { NameError = Presenter.NameRule; Fire(); return false; }
        var r = await Toolkit.Run(Toolkit.NameArguments(clean), TimeSpan.FromSeconds(30));
        if (!r.Ok) { NameError = "The name wasn't saved: " + r.Message; Fire(); return false; }
        NameError = null;
        if (State != null) State.TurtleName = clean ?? Presenter.DefaultName;     // shown now; the next read confirms it
        NameDraft = clean ?? "";
        if (SetUp) FlashFor("Name saved.");
        await Refresh();
        return true;
    }

    // ---- Spending (setSpendCap)

    public async Task SetSpendCap(string text)
    {
        var r = await Toolkit.Run(Toolkit.SpendCapArguments(text), TimeSpan.FromSeconds(30));
        if (!r.Ok) { SettingsError = r.Message; Fire(); }
        else { SettingsError = null; FlashFor("Spend limit saved."); }
        await Refresh();
    }

    // ---- Folders (loadAccess / reloadFolders / addFolder / removeFolder / checkFolders)

    public FolderList? Folders { get; private set; }
    public string? FoldersNote { get; private set; }
    public bool CheckingFolders { get; private set; }
    bool folderWatch;

    public async Task LoadFolders()
    {
        var (f, e) = await Toolkit.Folders();
        if (f != null)
        {
            Folders = f;
            FoldersNote = null;
            if (f.Checking) WatchFolderCheck();
        }
        else FoldersNote = $"Folders couldn't be read: {e ?? TurtleName + " didn't answer. Try again in a moment."}";
        Fire();
    }

    async Task<bool> ApplyFolders((FolderList? Value, string? Error) r)
    {
        if (r.Error != null) { FoldersNote = r.Error; Fire(); return false; }
        FoldersNote = null;
        if (r.Value is FolderList f)
        {
            Folders = f;
            if (f.Checking) WatchFolderCheck();
            Fire();
        }
        else await LoadFolders();
        return true;
    }

    /// The background turtle has not answered yet: list again every few seconds until no folder is being checked (at
    /// most 10 minutes). Runs on the caller's context (the UI thread in the app).
    async void WatchFolderCheck()
    {
        if (folderWatch || Preview) return;
        folderWatch = true;
        try
        {
            for (int i = 0; i < 200; i++)
            {
                await Task.Delay(3000);
                var (f, _) = await Toolkit.Folders();
                if (f != null) { Folders = f; Fire(); if (!f.Checking) return; }
            }
        }
        finally { folderWatch = false; }
    }

    /// `folders add <path>` (the person picked it in Windows' folder picker: that is their consent). When it fails or
    /// took too long, the list is read again first: the folder may have been added all the same.
    public async Task AddFolder(string path)
    {
        if (CheckingFolders) return;
        CheckingFolders = true;
        Fire();
        try
        {
            var r = await Toolkit.AddFolder(path);
            if (r.Error == null) { await ApplyFolders(r); return; }
            await LoadFolders();
            FoldersNote = Folders?.Find(path) != null ? null : r.Error;
        }
        finally { CheckingFolders = false; Fire(); }
    }

    public async Task RemoveFolder(string path) => await ApplyFolders(await Toolkit.RemoveFolder(path));

    /// The background turtle opens each folder (rows say "checking" until it has answered).
    public async Task CheckFolders()
    {
        if (CheckingFolders) return;
        CheckingFolders = true;
        Fire();
        try
        {
            var r = await Toolkit.CheckFolders();
            if (r.Error != null)
            {
                await LoadFolders();                   // it may have finished after all
                if (Folders?.Checking != true) FoldersNote = r.Error;
            }
            else await ApplyFolders(r);
        }
        finally { CheckingFolders = false; Fire(); }
    }

    // ---- Model (loadModels / useModel / unloadModel / deletePlan / deleteModel; Models.cs)

    ModelChoice? models;
    /// Settings > Model and the model picker (the setup flow reuses the same core).
    public ModelChoice Models
    {
        get
        {
            if (models == null)
            {
                models = new ModelChoice(Toolkit);
                models.Changed += Fire;
            }
            return models;
        }
    }

    /// Settings opening: the name field, the folders, the models and this PC's check.
    public async Task LoadSettings()
    {
        LoadName(reset: true);
        SettingsError = null;
        await Task.WhenAll(LoadFolders(), Models.LoadFinder(), Models.LoadMachine());
    }

    /// Use a model (downloading it first when needed); the status is read again after.
    public async Task<bool> UseModel(string id, int? context = null)
    {
        var ok = await Models.Use(id, context);
        await Refresh();
        return ok;
    }

    // ---- Background: start when I sign in (HKCU Run entry for the app; per user, no admin)

    IRunKey? runKey;
    public IRunKey RunKey
    {
        get
        {
            if (runKey != null) return runKey;
            if (!Preview && OperatingSystem.IsWindows()) runKey = new RegistryRunKey();
            else runKey = new MemoryRunKey();          // sample mode never touches the PC's registry
            return runKey;
        }
        set => runKey = value;
    }
    /// The app's own program (CoherentTurtle.exe); set by the app (tests set it).
    public string? AppExe { get; set; } = Environment.ProcessPath;
    public string? SignInNote { get; private set; }

    public SignInState StartAtSignIn => SignIn.Read(RunKey, AppExe);

    public async Task SetStartAtSignIn(bool on)
    {
        if (Preview) await Toolkit.Run(new[] { "(app)", "start-at-sign-in", on ? "on" : "off" });
        if (AppExe == null) { SettingsError = "Windows did not say where this app is, so it can't start it when you sign in."; Fire(); return; }
        try
        {
            if (on) RunKey.Set(SignIn.ValueName, SignIn.Command(AppExe));
            else RunKey.Delete(SignIn.ValueName);
            SettingsError = null;
            SignInNote = on ? null : "Turtle no longer starts when you sign in. It starts when you open the app.";
        }
        catch (Exception e) when (e is UnauthorizedAccessException or System.Security.SecurityException or IOException)
        {
            SettingsError = "Windows didn't let the app change this: " + e.Message;
        }
        Fire();
    }

    // ---- Advanced (openAdvanced): the existing web console, on this PC only, signed in with a fresh owner code

    Spawned? console;
    bool consoleQuitHooked;
    /// Where the console's output goes (%LOCALAPPDATA%\Coherent Turtle\logs\console.log; tests set their own).
    public string ConsoleLog { get; set; } =
        Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "Coherent Turtle", "logs", "console.log");

    /// Asks "is the console answering?" (a test can replace it); true for any HTTP answer.
    public Func<string, Task<bool>> ConsoleAnswers { get; set; } = async url =>
    {
        try
        {
            using var c = new System.Net.Http.HttpClient { Timeout = TimeSpan.FromSeconds(1) };
            using var r = await c.GetAsync(url);
            return true;
        }
        catch (Exception e) when (e is System.Net.Http.HttpRequestException or TaskCanceledException or OperationCanceledException) { return false; }
    };

    /// Opens an address in the default browser (a test can replace it).
    public Func<string, bool> OpenBrowser { get; set; } = url =>
    {
        try { Process.Start(new ProcessStartInfo(url) { UseShellExecute = true })?.Dispose(); return true; }
        catch (Exception e) when (e is System.ComponentModel.Win32Exception or InvalidOperationException or PlatformNotSupportedException) { return false; }
    };

    /// The advanced console, signed in with a fresh owner code (Mac openAdvanced). The code rides in the address's
    /// fragment, which the browser never sends to the server; the console takes it off the address bar at once. A new
    /// one replaces it (and the old one stops working) every time Advanced is opened.
    public async Task OpenAdvanced()
    {
        if (advancedOpening) return;            // a second click would revoke the code the first one is opening with
        advancedOpening = true;
        try { await OpenAdvancedOnce(); }
        finally { advancedOpening = false; }
    }

    bool advancedOpening;

    void AdvancedFailed(string why)
    {
        SettingsError = Error = why;
        Fire();
    }

    async Task OpenAdvancedOnce()
    {
        if (Preview) UseSettingsSample();
        int port = Toolkit.ConsolePort;
        var home = $"http://127.0.0.1:{port}/";
        // the owner code goes only to our own console: something else answering on its port (another program, or
        // another person signed in to this PC: loopback ports are shared) is refused before any code is made
        bool ours = console?.Running == true;
        if (!Preview && !ours && await ConsoleAnswers(home))
        {
            AdvancedFailed($"The advanced console can't start: another program on this PC is using port {port}.");
            return;
        }
        // the sign-in code first: the console refuses to start while no code exists
        await Toolkit.Run(Toolkit.ConsoleRevoke, TimeSpan.FromSeconds(30));
        var r = await Toolkit.Run(Toolkit.ConsoleCreate, TimeSpan.FromSeconds(30));
        var code = r.Out.Replace("\r\n", "\n").Split('\n').FirstOrDefault()?.Trim() ?? "";
        if (!r.Ok || code.Length == 0)
        {
            AdvancedFailed("The advanced console did not start: " + (r.Message.Length > 0 ? r.Message : "no sign-in code was made."));
            return;
        }
        if (Preview)
        {
            // sample mode: the commands are recorded; no server, no browser (the address without its code)
            Toolkit.Spawn(Toolkit.ConsoleServe(port), null);
            await Toolkit.Run(new[] { "(app)", "open-browser", home });
        }
        else
        {
            if (!ours)
            {
                console?.Dispose();
                var (child, err) = Toolkit.Spawn(Toolkit.ConsoleServe(port), ConsoleLog);
                if (child == null) { AdvancedFailed("The advanced console did not start: " + err); return; }
                console = child;
                if (!consoleQuitHooked) { consoleQuitHooked = true; QuitRequested += StopConsole; }
            }
            // wait until it answers (a first start can take several seconds): never a browser on an error page
            bool up = false;
            for (int i = 0; i < 40 && !up && console?.Running == true; i++)
            {
                up = await ConsoleAnswers(home);
                if (!up) await Task.Delay(500);
            }
            // the answer must be our console's: if ours ended (its port was taken meanwhile), the answer was not ours
            if (up && !ours) await Task.Delay(ConsoleSettle);
            if (!up || console?.Running != true)
            {
                AdvancedFailed(console?.Running == true
                    ? $"The advanced console did not answer in time. What it said is in {ConsoleLog}."
                    : $"The advanced console did not start. What it said is in {ConsoleLog}.");
                return;
            }
            if (!OpenBrowser(home + "#key=" + Uri.EscapeDataString(code))) { AdvancedFailed("The browser could not be opened."); return; }
        }
        SettingsError = null;
        FlashFor("Advanced opened in your browser.");
    }

    /// How long a console that answered must still be running before the code is handed to it (tests shorten it).
    public TimeSpan ConsoleSettle { get; set; } = TimeSpan.FromSeconds(1);

    /// The folder picker could not open (said under the folders).
    public void FoldersProblem(string text) { FoldersNote = text; Fire(); }

    /// The console ends with the app (Quit; a crash or sign-out ends it through its job).
    public void StopConsole()
    {
        console?.Dispose();
        console = null;
    }

    // ---- sample mode: what the UI check's Settings steps read (`sample_settings` in the sample state file)

    JsonObject? sampleSettings;

    /// Sample mode: answer the Settings commands from `sample_settings` (the model list, this PC's check, the
    /// folders, a sign-in code), changing it as a real toolkit would; every other command goes to the answer before.
    /// (AppModel.Sample does not keep the file; it is read again from the app's `--sample FILE` argument.)
    public void UseSettingsSample()
    {
        if (!Preview || sampleSettings != null) return;
        var a = Environment.GetCommandLineArgs();
        int i = Array.IndexOf(a, "--sample");
        if (i < 0 || i + 1 >= a.Length) return;
        try { UseSettingsSample(File.ReadAllText(a[i + 1])); }
        catch (Exception e) when (e is IOException or UnauthorizedAccessException or JsonException) { }
    }

    public void UseSettingsSample(string stateJson)
    {
        if (!Preview || sampleSettings != null) return;
        if (JsonNode.Parse(stateJson)?["sample_settings"] is not JsonObject o) return;
        sampleSettings = (JsonObject)o.DeepClone();
        var before = Toolkit.SampleReply;
        Toolkit.SampleReply = a => SettingsSampleEffect(a) ?? before?.Invoke(a) ?? new CommandResult(0, "", "", false);
    }

    CommandResult? SettingsSampleEffect(IReadOnlyList<string> a)
    {
        var s = sampleSettings!;
        CommandResult Ok(JsonNode? n) => new(0, n?.ToJsonString() ?? "", "", false);
        if (a.Count >= 3 && a[0] == "model" && a[1] == "finder") return Ok(s["finder"]);
        if (a.Count >= 2 && a[0] == "machine") return Ok(s["machine"]);
        if (a.Count >= 2 && a[0] == "model" && a[1] == "recommend") return Ok(s["recommend"]);
        if (a.Count >= 2 && a[0] == "model" && a[1] == "hub") return Ok(new JsonObject { ["ok"] = true });
        if (a.Count >= 3 && a[0] == "model" && a[1] == "use" && s["finder"]?["rows"] is JsonArray rows)
        {
            JsonObject? chosen = null;
            foreach (var r in rows.OfType<JsonObject>())
            {
                bool me = (string?)r["id"] == a[2];
                r["in_use"] = me;
                if (me) { r["here"] = true; chosen = r; }
            }
            if (chosen == null) return new CommandResult(2, "", "[organism] error: no such model", false);
            s["finder"]!["current"] = chosen.DeepClone();
            return Ok(null);
        }
        if (a.Count >= 2 && a[0] == "model" && a[1] == "unload")
            return Ok(new JsonObject { ["ok"] = true, ["stopped"] = new JsonArray(1), ["freed_mb"] = 3100 });
        if (a.Count >= 4 && a[0] == "model" && a[1] == "delete" && s["finder"]?["rows"] is JsonArray rs)
        {
            var row = rs.OfType<JsonObject>().FirstOrDefault(r => (string?)r["id"] == a[2]);
            if (row == null) return new CommandResult(2, "", "[organism] error: no such model", false);
            var plan = new JsonObject { ["ok"] = true, ["action"] = "delete", ["id"] = a[2], ["name"] = (string?)row["name"], ["bytes"] = 2_147_483_648L };
            if (a.Contains("--yes")) { row["here"] = false; plan["done"] = true; plan["freed_bytes"] = 2_147_483_648L; }
            return Ok(plan);
        }
        if (a.Count >= 2 && a[0] == "serve" && a[1] == "token" && a.Count > 2 && a[2] == "create")
            return new CommandResult(0, "sample-sign-in-code\n", "", false);
        if (a.Count >= 2 && a[0] == "turtle" && a[1] == "folders" && s["folders"] is JsonObject fs)
        {
            var list = fs["folders"] as JsonArray ?? new JsonArray();
            fs["folders"] = list;
            var verb = a.Count > 2 ? a[2] : "";
            if (verb == "add" && a.Count > 3 && !list.OfType<JsonObject>().Any(f => (string?)f["path"] == a[3]))
                list.Add(new JsonObject { ["path"] = a[3], ["access"] = "ok", ["checked_by"] = "turtle", ["checking"] = false });
            if (verb == "remove" && a.Count > 3)
                foreach (var f in list.OfType<JsonObject>().Where(f => (string?)f["path"] == a[3]).ToList()) list.Remove(f);
            return Ok(fs);
        }
        return null;
    }
}

/// `organism turtle folders --json` (and what `folders add|remove|check` print): the folders the person let Turtle
/// use, and Turtle's own folder (always usable). Access.swift FolderList.
public sealed class FolderList
{
    [JsonPropertyName("folders")] public List<Folder> Folders { get; set; } = new();
    [JsonPropertyName("own")] public string? Own { get; set; }

    public sealed class Folder
    {
        [JsonPropertyName("path")] public string Path { get; set; } = "";
        [JsonPropertyName("label")] public string? Label { get; set; }
        [JsonPropertyName("added_at")] public string? AddedAt { get; set; }
        /// ok | denied | missing | unknown
        [JsonPropertyName("access")] public string? Access { get; set; }
        /// "turtle" (the background process that runs tasks) or "here" (the app's own command)
        [JsonPropertyName("checked_by")] public string? CheckedBy { get; set; }
        [JsonPropertyName("checked_at")] public string? CheckedAt { get; set; }
        [JsonPropertyName("checking")] public bool? CheckingNow { get; set; }
        public bool IsChecking => CheckingNow == true;
        /// "Taxes": the label the toolkit gave it, else the folder's own name.
        public string Name => FolderText.Name(string.IsNullOrEmpty(Label) ? Path : Label!);
    }

    /// Some folder is still being checked by the background turtle: list again in a few seconds.
    public bool Checking => Folders.Any(f => f.IsChecking);

    /// The row for a folder path (Windows paths: any case, either slash, no trailing slash).
    public Folder? Find(string path) => Folders.FirstOrDefault(f => FolderText.Same(f.Path, path));

    public static FolderList? Parse(string json)
    {
        try
        {
            var f = JsonSerializer.Deserialize<FolderList>(Json.Clean(json), Json.Options);
            if (f != null) f.Folders ??= new();
            return f;
        }
        catch (JsonException) { return null; }
    }
}

/// What the Folders section says (Presenter's folder part in Access.swift, worded for Windows).
public static class FolderText
{
    /// "Taxes" from "C:\Users\you\Documents\Taxes" (a trailing slash is ignored).
    public static string Name(string path)
    {
        var t = path.Length > 1 ? path.TrimEnd('\\', '/') : path;
        int i = t.LastIndexOfAny(new[] { '\\', '/' });
        var n = i >= 0 ? t[(i + 1)..] : t;
        return n.Length == 0 ? path : n;
    }

    public static bool Same(string a, string b)
    {
        static string N(string p) => p.Replace('/', '\\').TrimEnd('\\');
        return string.Equals(N(a), N(b), StringComparison.OrdinalIgnoreCase);
    }

    /// "~\Documents\Taxes" for a path inside the home folder.
    public static string Tilde(string path, string? home = null)
    {
        home ??= Environment.GetFolderPath(Environment.SpecialFolder.UserProfile);
        if (string.IsNullOrEmpty(home) || home.Length < 3) return path;
        var h = home.TrimEnd('\\', '/');
        if (string.Equals(path.TrimEnd('\\', '/'), h, StringComparison.OrdinalIgnoreCase)) return "~";
        foreach (var sep in new[] { '\\', '/' })
            if (path.StartsWith(h + sep, StringComparison.OrdinalIgnoreCase)) return "~" + path[h.Length..];
        return path;
    }

    /// The line under a granted folder (null when all is well), and whether it needs the person. Whether it can be
    /// opened is decided by the background turtle (the part that does the tasks).
    public static (string? Text, bool Warn) Access(FolderList.Folder f, string name = Presenter.DefaultName)
    {
        if (f.IsChecking) return ($"Checking whether {name} can open it...", false);
        return (f.Access ?? "unknown") switch
        {
            "ok" => f.CheckedBy == "here"
                ? ($"This app could open it. {name} checks again once it is running in the background.", false)
                : (null, false),
            "denied" => ((f.CheckedBy == "turtle"
                    ? $"Windows doesn't let {name} open this folder while it works in the background."
                    : $"Windows didn't let {name} open this folder.")
                + " Check that your account may open it (the folder's Properties > Security), then click Check Access.", true),
            "missing" => ("This folder is no longer there. Remove it, or put it back.", true),
            _ => ("Not checked yet.", false),
        };
    }
}

/// Whether Windows starts this app when the person signs in (HKCU\...\Run, per user, no admin).
public enum SignInStart { Off, On, OtherCopy }

public sealed record SignInState(SignInStart Start, string? OtherPath, bool OffInWindowsSettings)
{
    public bool On => Start == SignInStart.On;

    /// The line under the switch (null when there is nothing to say).
    public string? Note(string app = "Coherent Turtle") =>
        Start == SignInStart.OtherCopy
            ? $"When you sign in, Windows starts another copy of {app} ({OtherPath}). Switch this on to start this copy instead."
        : Start == SignInStart.On && OffInWindowsSettings
            ? $"Switched off in Windows Settings > Apps > Startup: switch {app} on there."
        : null;
}

/// The Run key, as the app reads and writes it (a store in memory for tests and sample mode).
public interface IRunKey
{
    string? Get(string name);
    void Set(string name, string value);
    void Delete(string name);
    /// false when the person switched it off in Windows Settings > Apps > Startup (StartupApproved), else true.
    bool Approved(string name);
}

public static class SignIn
{
    public const string ValueName = "Coherent Turtle";

    /// The command Windows runs at sign-in: the app's program, quoted (the app starts with its tray turtle only).
    public static string Command(string exe) => "\"" + exe + "\"";

    /// The program a Run value starts ("\"C:\a b\x.exe\" --flag" -> C:\a b\x.exe).
    public static string? ProgramOf(string? command)
    {
        var c = command?.Trim();
        if (string.IsNullOrEmpty(c)) return null;
        if (c[0] == '"')
        {
            int end = c.IndexOf('"', 1);
            return end > 1 ? c[1..end] : null;
        }
        int sp = c.IndexOf(' ');
        return sp > 0 ? c[..sp] : c;
    }

    public static SignInState Read(IRunKey key, string? exe)
    {
        string? v;
        try { v = key.Get(ValueName); }
        catch (Exception e) when (e is UnauthorizedAccessException or System.Security.SecurityException or IOException) { v = null; }
        var prog = ProgramOf(v);
        if (prog == null) return new SignInState(SignInStart.Off, null, false);
        if (exe != null && string.Equals(Path.GetFullPath(prog), Path.GetFullPath(exe), StringComparison.OrdinalIgnoreCase))
        {
            bool approved;
            try { approved = key.Approved(ValueName); } catch (Exception) { approved = true; }
            return new SignInState(SignInStart.On, null, !approved);
        }
        return new SignInState(SignInStart.OtherCopy, prog, false);
    }
}

public sealed class MemoryRunKey : IRunKey
{
    public Dictionary<string, string> Values { get; } = new();
    public HashSet<string> Disabled { get; } = new();
    public string? Get(string name) => Values.TryGetValue(name, out var v) ? v : null;
    public void Set(string name, string value) => Values[name] = value;
    public void Delete(string name) => Values.Remove(name);
    public bool Approved(string name) => !Disabled.Contains(name);
}

[System.Runtime.Versioning.SupportedOSPlatform("windows")]
public sealed class RegistryRunKey : IRunKey
{
    const string Run = @"Software\Microsoft\Windows\CurrentVersion\Run";
    const string Approval = @"Software\Microsoft\Windows\CurrentVersion\Explorer\StartupApproved\Run";

    public string? Get(string name)
    {
        using var k = Microsoft.Win32.Registry.CurrentUser.OpenSubKey(Run);
        return k?.GetValue(name) as string;
    }

    public void Set(string name, string value)
    {
        using var k = Microsoft.Win32.Registry.CurrentUser.CreateSubKey(Run, writable: true);
        k.SetValue(name, value, Microsoft.Win32.RegistryValueKind.String);
    }

    public void Delete(string name)
    {
        using var k = Microsoft.Win32.Registry.CurrentUser.OpenSubKey(Run, writable: true);
        k?.DeleteValue(name, throwOnMissingValue: false);
    }

    /// StartupApproved holds 12 bytes per entry; an odd first byte (03) = switched off in Settings > Apps > Startup.
    public bool Approved(string name)
    {
        using var k = Microsoft.Win32.Registry.CurrentUser.OpenSubKey(Approval);
        return k?.GetValue(name) is not byte[] b || b.Length == 0 || (b[0] & 1) == 0;
    }
}
