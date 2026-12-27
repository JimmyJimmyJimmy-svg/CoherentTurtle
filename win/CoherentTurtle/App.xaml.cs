using Microsoft.UI.Xaml;
using TurtleCore;

namespace CoherentTurtle;

/// Coherent Turtle for Windows. Starts with the tray turtle only (like the Mac menu-bar app); a click on it shows THE
/// Turtle window. A second start (or `--show`) asks the running one to show its window and ends: one app, one window.
///
/// Arguments (CI and testing; none are needed in normal use):
///   --sample FILE   show FILE as the turtle's state; commands are recorded, not run (the UI check)
///   --record FILE   with --sample: append each command the app would run to FILE (one JSON line each)
///   --theme dark|light   force a theme (screenshots in both)
///   --show          show the window at start (also what a second start does)
///   --kit DIR       the toolkit folder (default: the "kit" folder next to the app)
///   --setup         with --sample: show first-run setup from the sample's `sample_setup` (a copy that runs beside
///                   the sample app: its own tray class)
public partial class App : Application
{
    readonly string[] args = Environment.GetCommandLineArgs().Skip(1).ToArray();
    TrayIcon? tray;
    TurtleWindow? window;
    AppModel? model;
    Microsoft.UI.Dispatching.DispatcherQueueTimer? timer;

    string? Arg(string name)
    {
        int i = Array.IndexOf(args, name);
        return i >= 0 && i + 1 < args.Length ? args[i + 1] : null;
    }

    bool Has(string name) => args.Contains(name);

    /// Where a crash is written: next to the --record file in a check, else the app's own folder (never silent).
    string CrashLog => Arg("--record") is string r ? Path.Combine(Path.GetDirectoryName(r)!, "crash.log")
        : Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "Coherent Turtle", "logs", "crash.log");

    void Crash(string where, object? e)
    {
        try
        {
            Directory.CreateDirectory(Path.GetDirectoryName(CrashLog)!);
            File.AppendAllText(CrashLog, $"{DateTime.UtcNow:O} {where}: {e}\n");
        }
        catch (IOException) { }
    }

    public App()
    {
        AppDomain.CurrentDomain.UnhandledException += (_, a) => Crash("unhandled", a.ExceptionObject);
        UnhandledException += (_, a) => Crash("xaml", a.Exception);
        var theme = Arg("--theme");
        if (theme == "dark") RequestedTheme = ApplicationTheme.Dark;
        else if (theme == "light") RequestedTheme = ApplicationTheme.Light;
        InitializeComponent();
    }

    protected override void OnLaunched(LaunchActivatedEventArgs e)
    {
        try { Launch(); }
        catch (Exception x) { Crash("launch", x); throw; }
    }

    void Launch()
    {
        var sample = Arg("--sample");
        var trayClass = TrayIcon.WindowClass + (sample != null ? "Sample" + (Has("--setup") ? "Setup" : "") : "");
        // one app: a running Turtle is asked to show its window, and this start ends
        var running = Native.FindWindow(trayClass, null);
        if (running != IntPtr.Zero)
        {
            Native.PostMessage(running, TrayIcon.WM_SHOW_WINDOW, IntPtr.Zero, IntPtr.Zero);
            Exit();
            return;
        }

        var assets = Path.Combine(AppContext.BaseDirectory, "Assets");
        if (sample != null)
        {
            model = AppModel.Sample(sample, Arg("--record"));
            model.LoadSampleSnapshots(sample);         // W6b-2b snapshots: the sample's snapshots, keys in memory
            model.UseSampleSafety(File.ReadAllText(sample));    // Settings > Safety: the sample's `sample_safety`
            if (Has("--setup")) model.UseSetupSample(File.ReadAllText(sample));    // W6b-2b setup
        }
        else
        {
            var cfgPath = AppConfig.DefaultPath();
            var cfg = AppConfig.Load(cfgPath);
            var kit = Arg("--kit") ?? Path.Combine(AppContext.BaseDirectory, "kit");
            model = new AppModel(new Toolkit(kit, cfg.OrganismPath), cfg, cfgPath);
            model.SnapshotKeys = new CredStore();       // W6b-2b snapshots: keys in Credential Manager, this PC only
        }

        // the mesh tells other turtles this app's version (what it understands: messages, shared items), in three parts
        var v = typeof(App).Assembly.GetName().Version;
        if (v != null) model.AppVersion = $"{v.Major}.{v.Minor}.{Math.Max(0, v.Build)}";
        window = new TurtleWindow(model, assets);
        tray = new TrayIcon(Path.Combine(assets, "MenuBar"), trayClass);
        window.TrayRect = tray.Rect;
        tray.Clicked += () => window.ToggleFromTray();
        if (model.Preview) tray.Message += code => _ = model.Toolkit.Run(new[] { "(tray)", $"0x{code:X4}" });
        tray.OpenRequested += () => window.ShowPanel();
        tray.QuitRequested += Quit;
        tray.OpenTitle = () => $"Open {model.TurtleName}";
        model.QuitRequested += Quit;
        model.ShowWindowRequested += () => window.ShowPanel();
        // Snapshots and Safety live in Settings (owner 2026-12-27): the window's safety line and alerts open it there
        model.SettingsRequested += p => window.OpenSettings(p == SettingsPlace.Safety ? SettingsFocus.Safety : SettingsFocus.Snapshots);
        model.Changed += RefreshTray;
        RefreshTray();

        if (!model.Preview)
        {
            timer = window.DispatcherQueue.CreateTimer();
            timer.Interval = TimeSpan.FromSeconds(5);
            // + hourly snapshot (W6b-2b); + the loop kept running: `turtle ensure` (W6b-2b setup: no Windows service)
            // + the mesh (W7): `mesh sync` about once a minute (more often while an item travels), the unread count
            // + your own browser (W8): its state every tick while it is on (the bar, Stop, the cards), else about once a minute
            timer.Tick += async (_, _) => { await model.Poll(); await model.DnaAutoIfDue(); await model.KeepLoopAlive(); await model.MeshTick(); await model.OwnBrowserTick(); };
            timer.Start();
            _ = model.Poll();
            _ = model.LoadCapabilities();
        }
        // before setup there is nothing in the tray worth finding first: show the window with setup in it
        if (Has("--show") || model.NeedsSetup) window.ShowPanel();
        if (model.NeedsSetup) _ = model.BeginSetup();
    }

    void RefreshTray()
    {
        if (tray == null || model == null) return;
        var paused = model.State?.Paused == true;
        tray.Show($"{model.TurtleName}: {Presenter.Pill(model.Mood, paused)}", Presenter.IconKey(model.Mood, paused));
    }

    void Quit()
    {
        timer?.Stop();
        model?.StopConsole();      // Advanced's console ends with the app (its job ends it on a crash too)
        model?.StopMeshNet();      // turtle-net, the mesh's internet helper, stops with the app (as on the Mac)
        tray?.Dispose();
        tray = null;
        window?.CloseForQuit();
        Exit();
    }
}
