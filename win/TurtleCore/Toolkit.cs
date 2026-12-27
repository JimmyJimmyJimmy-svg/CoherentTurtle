using System.Diagnostics;
using System.Text;
using System.Text.Json;

namespace TurtleCore;

public sealed record CommandResult(int Code, string Out, string Err, bool TimedOut)
{
    public bool Ok => Code == 0 && !TimedOut;

    /// The last line a person can act on, without the toolkit's "[organism] error: " prefix, first letter up.
    public string Message
    {
        get
        {
            var pick = Err.Length == 0 ? Out : Err;
            var last = pick.Replace("\r\n", "\n").Split('\n', StringSplitOptions.RemoveEmptyEntries).LastOrDefault()?.Trim() ?? "";
            return Plain(last);
        }
    }

    public static string Plain(string line)
    {
        var s = line;
        foreach (var p in new[] { "[organism] error: ", "[organism] error:", "[organism] " })
            if (s.StartsWith(p, StringComparison.Ordinal)) { s = s[p.Length..].Trim(' '); break; }
        return s.Length == 0 ? s : char.ToUpperInvariant(s[0]) + s[1..];
    }
}

/// A command the app ran (recorded in sample mode instead of running it, so the UI check can assert what a button
/// does without a set-up turtle).
public sealed record RanCommand(IReadOnlyList<string> Args, DateTimeOffset At);

/// Runs the toolkit's own command with a clean environment: the app never reimplements the turtle (Toolkit.swift).
/// On Windows the command is the toolkit's pinned Python running bin\organism.py (lib/launch.py): Windows cannot start
/// the extensionless bash script.
public sealed class Toolkit
{
    public string Kit { get; }
    public string? Organism { get; set; }
    public Dictionary<string, string> ExtraEnvironment { get; } = new();
    /// Sample mode (CI ui-check, previews): commands are recorded, not run, and answer `SampleReply`.
    public bool Sample { get; set; }
    public Func<IReadOnlyList<string>, CommandResult>? SampleReply { get; set; }
    readonly List<RanCommand> ran = new();
    public IReadOnlyList<RanCommand> Ran { get { lock (ran) return ran.ToList(); } }
    public event Action<RanCommand>? CommandRan;

    /// The most stdin bytes a command takes (a key handed over on stdin; same limit as the Mac app).
    public const int InputMax = 8192;

    public Toolkit(string kit, string? organism = null) { Kit = kit; Organism = organism; }

    public static bool IsWindows => OperatingSystem.IsWindows();

    /// The program and the arguments before the command's own (lib/launch.py organism()).
    public (string Program, List<string> Prefix) Command()
    {
        if (IsWindows)
        {
            var py = Path.Combine(Kit, ".tools", "python", "python.exe");
            return (py, new List<string> { "-B", Path.Combine(Kit, "bin", "organism.py") });
        }
        return (Path.Combine(Kit, "bin", "organism"), new List<string>());
    }

    static readonly string[] KeepWindows =
    {
        "SystemRoot", "SystemDrive", "windir", "TEMP", "TMP", "USERPROFILE", "LOCALAPPDATA", "APPDATA", "HOMEDRIVE",
        "HOMEPATH", "USERNAME", "USERDOMAIN", "COMPUTERNAME", "PATHEXT", "ComSpec", "PROCESSOR_ARCHITECTURE",
        "NUMBER_OF_PROCESSORS", "ProgramData", "ProgramFiles", "ProgramFiles(x86)", "ProgramW6432", "PUBLIC", "OS",
    };
    static readonly string[] KeepPosix = { "HOME", "USER", "LOGNAME", "TMPDIR", "SHELL", "LANG", "LC_ALL", "LC_CTYPE" };

    /// The variables a command gets: only what it needs, so nothing from the app's own launch leaks in.
    public Dictionary<string, string> Environment(IReadOnlyDictionary<string, string>? extra = null)
    {
        var env = new Dictionary<string, string>(IsWindows ? StringComparer.OrdinalIgnoreCase : StringComparer.Ordinal);
        foreach (var k in IsWindows ? KeepWindows : KeepPosix)
        {
            var v = System.Environment.GetEnvironmentVariable(k);
            if (!string.IsNullOrEmpty(v)) env[k] = v;
        }
        if (IsWindows)
        {
            var root = env.TryGetValue("SystemRoot", out var r) ? r : @"C:\Windows";
            env["PATH"] = string.Join(";", Path.Combine(Kit, ".tools", "bin"), Path.Combine(Kit, "bin"),
                Path.Combine(root, "System32"), root, Path.Combine(root, "System32", "WindowsPowerShell", "v1.0"));
            env["PYTHONUTF8"] = "1";            // stdout is read as UTF-8
            env["PYTHONIOENCODING"] = "utf-8";
        }
        else
        {
            if (!env.ContainsKey("HOME")) env["HOME"] = System.Environment.GetFolderPath(System.Environment.SpecialFolder.UserProfile);
            if (!env.ContainsKey("LANG")) env["LANG"] = "en_US.UTF-8";
            env["PATH"] = string.Join(":", Path.Combine(Kit, ".tools", "bin"), Path.Combine(Kit, "bin"), "/usr/bin", "/bin", "/usr/sbin", "/sbin");
        }
        env["PYTHONDONTWRITEBYTECODE"] = "1";
        // Windows: Python's UTF-8 mode (lib/win refuses to start without it; the PC's code page cannot hold every text)
        if (IsWindows) env["PYTHONUTF8"] = "1";
        // the frontier keys are the app's own items (Credential Manager), handed to a command on stdin
        env["TURTLE_KEYS"] = "app";
        if (Organism != null) env["ORGANISM_ROOT"] = Organism;
        foreach (var kv in ExtraEnvironment) env[kv.Key] = kv.Value;
        if (extra != null) foreach (var kv in extra) env[kv.Key] = kv.Value;
        return env;
    }

    /// Run `organism <args>`. Never throws: a program that cannot start is code 127 with the reason in Err.
    /// `env`: variables for this command only (e.g. SEEDLING_PROGRESS=json). `killTree`: Cancel or the time limit
    /// stops the command and what it started (a download runs in a child of bin\organism.py on Windows, which has no
    /// exec); by default only the command stops, so what it started on purpose (a resumed loop) keeps running.
    public Task<CommandResult> Run(IReadOnlyList<string> args, TimeSpan? timeout = null, byte[]? input = null,
                                   CancellationToken cancel = default, Action<string>? onLine = null,
                                   IReadOnlyDictionary<string, string>? env = null, bool killTree = false)
    {
        if (Sample)
        {
            var rc = new RanCommand(args.ToList(), DateTimeOffset.UtcNow);
            lock (ran) ran.Add(rc);
            CommandRan?.Invoke(rc);
            return Task.FromResult(SampleReply?.Invoke(args) ?? new CommandResult(0, "", "", false));
        }
        var (prog, prefix) = Command();
        var cwd = Organism ?? System.Environment.GetFolderPath(System.Environment.SpecialFolder.UserProfile);
        return Task.Run(() => Exec(prog, prefix.Concat(args).ToList(), Environment(env), cwd,
            timeout ?? TimeSpan.FromSeconds(120), input, cancel, onLine, killTree));
    }

    public static CommandResult Exec(string program, IReadOnlyList<string> args, IReadOnlyDictionary<string, string> env,
                                     string cwd, TimeSpan timeout, byte[]? input = null,
                                     CancellationToken cancel = default, Action<string>? onLine = null,
                                     bool killTree = false)
    {
        if (input != null && input.Length > InputMax) return new CommandResult(2, "", "the input is too long", false);
        // Windows takes at most 32,767 characters on a command line; past that Process.Start fails with a message
        // that would say the program "could not start" (review W6a r1 M7): said plainly instead
        if (OperatingSystem.IsWindows() && CommandLineLength(program, args) > CommandLineMax)
            return new CommandResult(2, "", "the text is too long for a Windows command line.", false);
        var psi = new ProcessStartInfo(program)
        {
            UseShellExecute = false,
            CreateNoWindow = true,          // never a console window flashing up
            RedirectStandardOutput = true,
            RedirectStandardError = true,
            RedirectStandardInput = true,   // always: an empty stdin, never the app's own
            WorkingDirectory = Directory.Exists(cwd) ? cwd : System.Environment.CurrentDirectory,
            StandardOutputEncoding = Encoding.UTF8,
            StandardErrorEncoding = Encoding.UTF8,
        };
        foreach (var a in args) psi.ArgumentList.Add(a);
        psi.Environment.Clear();
        foreach (var kv in env) psi.Environment[kv.Key] = kv.Value;
        Process p;
        try
        {
            p = Process.Start(psi) ?? throw new InvalidOperationException("no process");
        }
        catch (Exception e)
        {
            return new CommandResult(127, "", $"{Path.GetFileName(program)} could not start: {e.Message}", false);
        }
        using (p)
        {
            var outB = new StringBuilder();
            var errB = new StringBuilder();
            var outDone = new ManualResetEventSlim();
            var errDone = new ManualResetEventSlim();
            p.OutputDataReceived += (_, e) =>
            {
                if (e.Data == null) { outDone.Set(); return; }
                lock (outB) outB.Append(e.Data).Append('\n');
                onLine?.Invoke(e.Data);
            };
            p.ErrorDataReceived += (_, e) =>
            {
                if (e.Data == null) { errDone.Set(); return; }
                lock (errB) errB.Append(e.Data).Append('\n');
            };
            p.BeginOutputReadLine();
            p.BeginErrorReadLine();
            // stdin is written beside the wait, never before it: a command that does not read it cannot block the app
            // past its time limit (review M6; the pipe's buffer may be smaller than InputMax)
            var stdin = p.StandardInput;
            var writer = Task.Run(() =>
            {
                try
                {
                    if (input != null) stdin.BaseStream.Write(input, 0, input.Length);
                    stdin.Close();
                }
                catch (Exception e) when (e is IOException or ObjectDisposedException or InvalidOperationException) { }
            });
            var deadline = DateTime.UtcNow + timeout;
            bool timedOut = false;
            while (!p.WaitForExit(100))
            {
                if (cancel.IsCancellationRequested || DateTime.UtcNow > deadline)
                {
                    timedOut = !cancel.IsCancellationRequested;
                    // only the command, as the Mac app's terminate(): what it started on purpose (a resumed loop)
                    // keeps running (review m12); a download asks for its whole tree (killTree)
                    try { p.Kill(entireProcessTree: killTree); } catch (Exception) { /* already gone */ }
                    p.WaitForExit(5000);
                    break;
                }
            }
            writer.Wait(2000);
            outDone.Wait(2000);
            errDone.Wait(2000);
            int code = p.HasExited ? p.ExitCode : -1;
            if (cancel.IsCancellationRequested && !timedOut) code = code == 0 ? 143 : code;
            string o, er;
            lock (outB) o = outB.ToString();
            lock (errB) er = errB.ToString();
            return new CommandResult(code, o, er, timedOut);
        }
    }

    public const int CommandLineMax = 32_000;

    /// The length of the command line Windows builds from these arguments (quoting as .NET does, upper bound).
    public static int CommandLineLength(string program, IReadOnlyList<string> args) =>
        Quoted(program) + args.Sum(a => 1 + Quoted(a));

    /// A bound on one argument's length as .NET writes it: surrounding quotes, one escape per quote and per backslash
    /// (review W6a r2 R2: the earlier estimate doubled every argument and refused 16,000-character tasks).
    static int Quoted(string a) => a.Length + 2 + a.Count(c => c == '"' || c == '\\');

    /// Where the answer may be in stdout, most likely first (Toolkit.swift jsonCandidates).
    public static List<string> JsonCandidates(string output)
    {
        var c = new List<string>();
        int start = 0;
        while (start < output.Length)
        {
            int lineEnd = output.IndexOf('\n', start);
            if (lineEnd < 0) lineEnd = output.Length;
            if (output[start] == '{')
            {
                var rest = output[start..];
                c.Add(rest);
                int close = rest.LastIndexOf('}');
                if (close >= 0) c.Add(rest[..(close + 1)]);
            }
            start = lineEnd < output.Length ? lineEnd + 1 : output.Length;
        }
        c.Add(output);
        return c;
    }

    /// A command that prints one JSON object: the decoded answer, or the sentence to show.
    public static (T? Value, string? Error) DecodeReply<T>(CommandResult r) where T : class
    {
        if (!r.Ok)
        {
            if (r.TimedOut) return (null, "Turtle took too long to answer. Try again in a moment.");
            var m = r.Message;
            return (null, m.Length == 0 ? "Turtle didn't respond. Try again in a moment." : m);
        }
        foreach (var text in JsonCandidates(r.Out))
        {
            try
            {
                var v = JsonSerializer.Deserialize<T>(Json.Clean(text), Json.Options);
                if (v != null) return (v, null);
            }
            catch (JsonException) { }
        }
        return (null, null);
    }

    // ---- the commands the app uses (each one is an existing toolkit command; same arguments as the Mac app)

    public async Task<(AppState? State, string? Error)> AppState()
    {
        var r = await Run(new[] { "turtle", "app-state" }, TimeSpan.FromSeconds(30));
        if (!r.Ok) return (null, "Turtle didn't respond. It will try again in a moment.");
        try { return (TurtleCore.AppState.Decode(r.Out), null); }
        catch (JsonException) { return (null, "Turtle's status couldn't be read. It will try again in a moment."); }
    }

    /// The task box: owner input to the organism's root, run next.
    public Task<CommandResult> Ask(string text) => Run(new[] { "turtle", "urgent", text }, TimeSpan.FromSeconds(30));
    public sealed class AppOpenReply
    {
        [System.Text.Json.Serialization.JsonPropertyName("url")] public string? Url { get; set; }
        [System.Text.Json.Serialization.JsonPropertyName("running")] public bool? Running { get; set; }
    }
    /// Starts the app Turtle runs at this address (or answers where it runs now): `app open <url> --json`.
    public async Task<(AppOpenReply? Reply, string? Error)> OpenApp(string idOrUrl) =>
        DecodeReply<AppOpenReply>(await Run(new[] { "app", "open", idOrUrl, "--json" }, TimeSpan.FromSeconds(60)));

    /// What is running now, for Watch (`turtle live`); null when it cannot be read.
    public async Task<LiveState?> Live()
    {
        var r = await Run(new[] { "turtle", "live" }, TimeSpan.FromSeconds(30));
        return r.Ok ? LiveState.Parse(r.Out) : null;
    }

    public Task<CommandResult> Pause() => Run(new[] { "turtle", "pause" }, TimeSpan.FromSeconds(30));
    public Task<CommandResult> Resume() => Run(new[] { "turtle", "resume" }, TimeSpan.FromSeconds(30));
    public Task<CommandResult> StopTurn() => Run(new[] { "turtle", "stop-turn" }, TimeSpan.FromSeconds(30));

    public static List<string> AbandonArguments(string id, string? reason)
    {
        var a = new List<string> { "turtle", "abandon", id };
        var r = reason?.Trim();
        if (!string.IsNullOrEmpty(r)) a.Add("--reason=" + r);
        return a;
    }
    public Task<CommandResult> Abandon(string id, string? reason = null) => Run(AbandonArguments(id, reason), TimeSpan.FromSeconds(60));
    public Task<CommandResult> ResumeTask(string id) => Run(new[] { "turtle", "resume-task", id }, TimeSpan.FromSeconds(60));

    public sealed class AbandonMatch
    {
        [System.Text.Json.Serialization.JsonPropertyName("phrase")] public bool Phrase { get; set; }
        [System.Text.Json.Serialization.JsonPropertyName("match")] public AppState.Request? Match { get; set; }
    }
    public async Task<AbandonMatch?> MatchAbandon(string text)
    {
        var r = await Run(new[] { "turtle", "match-abandon", text }, TimeSpan.FromSeconds(30));
        if (!r.Ok) return null;
        try { return JsonSerializer.Deserialize<AbandonMatch>(Json.Clean(r.Out), Json.Options); } catch (JsonException) { return null; }
    }

    /// Answer a decision; null when its type needs more than a button.
    public static List<string>? DecideArguments(string path, string? inputType, string optionId) => (inputType ?? "single-select") switch
    {
        "single-select" => new() { "decide", path, "--option", optionId },
        "yes-no" => optionId == "yes" ? new() { "decide", path, "--yes" } : optionId == "no" ? new() { "decide", path, "--no" } : null,
        "approve-with-notes" => optionId == "approve" ? new() { "decide", path, "--approve" }
            : optionId == "reject" ? new() { "decide", path, "--reject" } : null,
        _ => null,
    };

    public Task<CommandResult> Decide(string path, string? inputType, string optionId)
    {
        var a = DecideArguments(path, inputType, optionId);
        if (a == null) return Task.FromResult(new CommandResult(2, "", "this question needs a written answer: open Advanced", false));
        return Run(a, TimeSpan.FromSeconds(30));
    }

    public static List<string> LoopAddArguments(string every, string? name, string task, bool notify = true)
    {
        var a = new List<string> { "turtle", "loops", "add", "--every=" + every };
        var n = name?.Trim();
        if (!string.IsNullOrEmpty(n)) a.Add("--name=" + n);
        if (!notify) a.Add("--notify=off");
        a.Add("--");
        a.Add(task);
        return a;
    }

    /// `loops edit <id> [--name=N] [--every=S] [--on|--off] [--notify=on|off] [-- <task>]`: only what changed. An
    /// empty name (`--name=`) gives the loop the start of its task as its name again.
    public static List<string> LoopEditArguments(string id, string? name = null, string? every = null, bool? on = null,
                                                 bool? notify = null, string? task = null)
    {
        var a = new List<string> { "turtle", "loops", "edit", id };
        if (name != null) a.Add("--name=" + name.Trim());
        if (every != null) a.Add("--every=" + every);
        if (on is bool o) a.Add(o ? "--on" : "--off");
        if (notify is bool n) a.Add("--notify=" + (n ? "on" : "off"));
        if (task != null) { a.Add("--"); a.Add(task); }
        return a;
    }

    public async Task<(LoopList? Value, string? Error)> Loops() =>
        DecodeReply<LoopList>(await Run(new[] { "turtle", "loops", "--json" }, TimeSpan.FromSeconds(30)));
    public async Task<(LoopReply? Value, string? Error)> AddLoop(string every, string? name, string task, bool notify = true) =>
        DecodeReply<LoopReply>(await Run(LoopAddArguments(every, name, task, notify), TimeSpan.FromSeconds(30)));
    public async Task<(LoopReply? Value, string? Error)> EditLoop(string id, string? name = null, string? every = null,
                                                                  bool? on = null, bool? notify = null, string? task = null) =>
        DecodeReply<LoopReply>(await Run(LoopEditArguments(id, name, every, on, notify, task), TimeSpan.FromSeconds(30)));
    public async Task<(LoopReply? Value, string? Error)> RemoveLoop(string id) =>
        DecodeReply<LoopReply>(await Run(new[] { "turtle", "loops", "remove", id }, TimeSpan.FromSeconds(30)));
    public async Task<(LoopReply? Value, string? Error)> RunLoopNow(string id) =>
        DecodeReply<LoopReply>(await Run(new[] { "turtle", "loops", "run-now", id }, TimeSpan.FromSeconds(30)));

    // ---- Artifacts (Artifacts.swift Toolkit extension; Received.swift deleteReceived)

    /// A command answering one JSON object read by `parse`: the value, or the sentence to show.
    static (T? Value, string? Error) Parsed<T>(CommandResult r, Func<string, T?> parse) where T : class
    {
        if (!r.Ok)
        {
            if (r.TimedOut) return (null, "Turtle took too long to answer. Try again in a moment.");
            var m = r.Message;
            return (null, m.Length == 0 ? "Turtle didn't respond. Try again in a moment." : m);
        }
        foreach (var text in JsonCandidates(r.Out)) if (parse(text) is T v) return (v, null);
        return (null, null);
    }

    public async Task<(ArtifactList? Value, string? Error)> Artifacts(int? limit = null, ArtifactFilter which = ArtifactFilter.All) =>
        Parsed(await Run(ArtifactText.Arguments(limit, which), TimeSpan.FromSeconds(60)), ArtifactList.Parse);

    public sealed class ArtifactReply
    {
        [System.Text.Json.Serialization.JsonPropertyName("ok")] public bool? Ok { get; set; }
    }

    /// The person adds a file to Artifacts (a refusal comes back as the toolkit's sentence).
    public async Task<(ArtifactReply? Value, string? Error)> PromoteArtifact(string path) =>
        DecodeReply<ArtifactReply>(await Run(new[] { "turtle", "artifacts", "promote", path, "--json" }, TimeSpan.FromSeconds(60)));

    /// Off the list; the file stays where it is.
    public async Task<(ArtifactReply? Value, string? Error)> DemoteArtifact(string id) =>
        DecodeReply<ArtifactReply>(await Run(new[] { "turtle", "artifacts", "demote", id, "--json" }, TimeSpan.FromSeconds(30)));

    /// A received item is deleted from this PC (`received delete <id> --json`).
    public async Task<(ArtifactReply? Value, string? Error)> DeleteReceived(string id) =>
        DecodeReply<ArtifactReply>(await Run(new[] { "turtle", "received", "delete", id, "--json" }, TimeSpan.FromSeconds(30)));
    // ---- Settings (AppModel.swift settings part; Access.swift folders)

    public static List<string> FoldersArguments(string? verb = null, string? path = null) => verb switch
    {
        null => new() { "turtle", "folders", "--json" },
        "check" => new() { "turtle", "folders", "check", "--json" },
        _ => path == null ? new() { "turtle", "folders", verb } : new() { "turtle", "folders", verb, path },
    };
    /// add/check ask the background turtle to open the folders (up to ~20 s): 60 s so a slow answer is not cut off.
    public static readonly TimeSpan FolderCheckTimeout = TimeSpan.FromSeconds(60);

    public async Task<(FolderList? Value, string? Error)> Folders() =>
        Parsed(await Run(FoldersArguments(), TimeSpan.FromSeconds(30)), FolderList.Parse);
    public async Task<(FolderList? Value, string? Error)> AddFolder(string path) =>
        Parsed(await Run(FoldersArguments("add", path), FolderCheckTimeout), FolderList.Parse);
    public async Task<(FolderList? Value, string? Error)> RemoveFolder(string path) =>
        Parsed(await Run(FoldersArguments("remove", path), TimeSpan.FromSeconds(30)), FolderList.Parse);
    public async Task<(FolderList? Value, string? Error)> CheckFolders() =>
        Parsed(await Run(FoldersArguments("check"), FolderCheckTimeout), FolderList.Parse);

    /// `turtle set name <name>` (`none` = Turtle again).
    public static List<string> NameArguments(string? clean) => new() { "turtle", "set", "name", clean ?? "none" };
    /// `turtle set spend_cap_usd <limit>` (empty = no limit).
    public static List<string> SpendCapArguments(string text)
    {
        var v = text.Trim();
        return new() { "turtle", "set", "spend_cap_usd", v.Length == 0 ? "none" : v };
    }

    /// The Advanced console's sign-in code: the old one revoked, a new owner code made (its first line).
    public const string ConsoleTokenName = "win-app";
    public static readonly string[] ConsoleRevoke = { "serve", "token", "revoke", "--name", ConsoleTokenName };
    public static readonly string[] ConsoleCreate = { "serve", "token", "create", "--name", ConsoleTokenName, "--scope", "owner" };
    public const int ConsolePort = 7420;
    public static string[] ConsoleServe(int port = ConsolePort) =>
        new[] { "serve", "--port", port.ToString(System.Globalization.CultureInfo.InvariantCulture) };

    /// Start a long-running command (the Advanced console) and leave it running, its output appended to `log`. On
    /// Windows it is put in a job that ends it, and everything it started, when the app ends (even by a crash).
    /// Null (with the reason) when it cannot start. In sample mode the command is recorded and nothing starts.
    public (Spawned? Child, string? Error) Spawn(IReadOnlyList<string> args, string? log)
    {
        if (Sample)
        {
            var rc = new RanCommand(args.ToList(), DateTimeOffset.UtcNow);
            lock (ran) ran.Add(rc);
            CommandRan?.Invoke(rc);
            return (null, null);
        }
        var (prog, prefix) = Command();
        var psi = new ProcessStartInfo(prog)
        {
            UseShellExecute = false,
            CreateNoWindow = true,
            RedirectStandardOutput = true,
            RedirectStandardError = true,
            RedirectStandardInput = true,
            WorkingDirectory = Organism is string o && Directory.Exists(o) ? o
                : System.Environment.GetFolderPath(System.Environment.SpecialFolder.UserProfile),
            StandardOutputEncoding = Encoding.UTF8,
            StandardErrorEncoding = Encoding.UTF8,
        };
        foreach (var a in prefix.Concat(args)) psi.ArgumentList.Add(a);
        psi.Environment.Clear();
        foreach (var kv in Environment()) psi.Environment[kv.Key] = kv.Value;
        StreamWriter? w = null;
        if (log != null)
        {
            try
            {
                Directory.CreateDirectory(Path.GetDirectoryName(log)!);
                w = new StreamWriter(new FileStream(log, FileMode.Append, FileAccess.Write, FileShare.ReadWrite), new UTF8Encoding(false)) { AutoFlush = true };
            }
            catch (Exception e) when (e is IOException or UnauthorizedAccessException) { w = null; }
        }
        Process p;
        try { p = Process.Start(psi) ?? throw new InvalidOperationException("no process"); }
        catch (Exception e)
        {
            w?.Dispose();
            return (null, $"{Path.GetFileName(prog)} could not start: {e.Message}");
        }
        var child = new Spawned(p, w);
        try { p.StandardInput.Close(); } catch (Exception e) when (e is IOException or InvalidOperationException) { }
        return (child, null);
    }
}

/// A long-running command the app started (the Advanced console): running or not, and Stop (it and what it started).
public sealed class Spawned : IDisposable
{
    readonly Process p;
    readonly StreamWriter? log;
    readonly IntPtr job;
    int stopped;

    internal Spawned(Process process, StreamWriter? logWriter)
    {
        p = process;
        log = logWriter;
        if (OperatingSystem.IsWindows()) job = KillOnCloseJob.Assign(p);
        p.OutputDataReceived += (_, e) => Write(e.Data);
        p.ErrorDataReceived += (_, e) => Write(e.Data);
        p.BeginOutputReadLine();
        p.BeginErrorReadLine();
        // the app ends without Quit (a crash, a sign-out): the job closes with it; this covers the normal end too
        AppDomain.CurrentDomain.ProcessExit += OnExit;
    }

    void OnExit(object? sender, EventArgs e) => Stop();

    void Write(string? line)
    {
        if (line == null || log == null) return;
        lock (log) { try { log.WriteLine(line); } catch (Exception x) when (x is IOException or ObjectDisposedException) { } }
    }

    public bool Running { get { try { return !p.HasExited; } catch (InvalidOperationException) { return false; } } }
    public int Id => p.Id;

    /// Ends it and everything it started.
    public void Stop()
    {
        if (Interlocked.Exchange(ref stopped, 1) == 1) return;
        AppDomain.CurrentDomain.ProcessExit -= OnExit;
        try { if (!p.HasExited) p.Kill(entireProcessTree: true); } catch (Exception) { /* already gone */ }
        try { p.WaitForExit(3000); } catch (Exception) { }
        if (OperatingSystem.IsWindows() && job != IntPtr.Zero) KillOnCloseJob.Close(job);
        if (log != null) lock (log) { try { log.Dispose(); } catch (Exception) { } }
    }

    public void Dispose() { Stop(); p.Dispose(); }
}

/// A Windows job object that ends its processes when its last handle closes (the app's own handle: when the app
/// ends, however it ends). Children started later join the job by default.
[System.Runtime.Versioning.SupportedOSPlatform("windows")]
static class KillOnCloseJob
{
    const int JobObjectExtendedLimitInformation = 9;
    const uint JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE = 0x2000;

    [System.Runtime.InteropServices.StructLayout(System.Runtime.InteropServices.LayoutKind.Sequential)]
    struct BasicLimit
    {
        public long PerProcessUserTimeLimit, PerJobUserTimeLimit;
        public uint LimitFlags;
        public UIntPtr MinimumWorkingSetSize, MaximumWorkingSetSize;
        public uint ActiveProcessLimit;
        public UIntPtr Affinity;
        public uint PriorityClass, SchedulingClass;
    }

    [System.Runtime.InteropServices.StructLayout(System.Runtime.InteropServices.LayoutKind.Sequential)]
    struct IoCounters { public ulong R, W, O, RB, WB, OB; }

    [System.Runtime.InteropServices.StructLayout(System.Runtime.InteropServices.LayoutKind.Sequential)]
    struct ExtendedLimit
    {
        public BasicLimit Basic;
        public IoCounters Io;
        public UIntPtr ProcessMemoryLimit, JobMemoryLimit, PeakProcessMemoryUsed, PeakJobMemoryUsed;
    }

    [System.Runtime.InteropServices.DllImport("kernel32.dll", SetLastError = true, CharSet = System.Runtime.InteropServices.CharSet.Unicode)]
    static extern IntPtr CreateJobObjectW(IntPtr attributes, string? name);
    [System.Runtime.InteropServices.DllImport("kernel32.dll", SetLastError = true)]
    static extern bool SetInformationJobObject(IntPtr job, int cls, ref ExtendedLimit info, uint size);
    [System.Runtime.InteropServices.DllImport("kernel32.dll", SetLastError = true)]
    static extern bool AssignProcessToJobObject(IntPtr job, IntPtr process);
    [System.Runtime.InteropServices.DllImport("kernel32.dll", SetLastError = true)]
    static extern bool CloseHandle(IntPtr h);

    /// The process in a new kill-on-close job; IntPtr.Zero when that did not work (Stop still ends the tree).
    public static IntPtr Assign(Process p)
    {
        var job = CreateJobObjectW(IntPtr.Zero, null);
        if (job == IntPtr.Zero) return IntPtr.Zero;
        var info = new ExtendedLimit { Basic = new BasicLimit { LimitFlags = JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE } };
        if (!SetInformationJobObject(job, JobObjectExtendedLimitInformation, ref info,
                (uint)System.Runtime.InteropServices.Marshal.SizeOf<ExtendedLimit>())
            || !AssignProcessToJobObject(job, p.Handle))
        {
            CloseHandle(job);
            return IntPtr.Zero;
        }
        return job;
    }

    public static void Close(IntPtr job) => CloseHandle(job);
}
