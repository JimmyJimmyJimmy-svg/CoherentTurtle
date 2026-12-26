using System.Drawing;
using System.Drawing.Drawing2D;
using System.Drawing.Imaging;
using System.Runtime.InteropServices;
using Microsoft.Win32;

namespace CoherentTurtle;

/// The tray turtle (Windows' notification area): its picture follows the turtle's mood (the Mac menu-bar images,
/// drawn white on a dark taskbar and black on a light one); a click shows or hides THE Turtle window next to it; a
/// right-click offers Open and Quit. Made with Shell_NotifyIcon on a hidden window of the UI thread, so its messages
/// arrive on that thread. Added again when Explorer restarts (TaskbarCreated).
internal sealed class TrayIcon : IDisposable
{
    public const string WindowClass = "CoherentTurtleTray";
    /// Posted by a second start of the app (`--show`, or a plain second start): show the window (one surface).
    public const int WM_SHOW_WINDOW = Native.WM_APP + 2;
    const int WM_TRAY = Native.WM_APP + 1;
    const int ID = 1;
    const int CMD_OPEN = 1, CMD_QUIT = 2;

    readonly Native.WndProc proc;          // kept alive: the window calls it
    readonly uint taskbarCreated;
    readonly Dictionary<string, IntPtr> icons = new();
    readonly string imageDir;
    IntPtr hwnd;
    string tip = "Coherent Turtle";
    string iconKey = "resting";
    bool added;

    public event Action? Clicked;
    /// Every tray callback as it arrives (event code), for the UI check's record in sample mode.
    public event Action<int>? Message;
    public event Action? OpenRequested;
    public event Action? QuitRequested;
    public Func<string> OpenTitle { get; set; } = () => "Open Turtle";
    public string QuitTitle { get; set; } = "Quit Coherent Turtle";

    public IntPtr MessageWindow => hwnd;

    public TrayIcon(string imageDir, string windowClass = WindowClass)
    {
        this.imageDir = imageDir;
        proc = WndProc;
        taskbarCreated = Native.RegisterWindowMessage("TaskbarCreated");
        var wc = new Native.WNDCLASSEX
        {
            cbSize = Marshal.SizeOf<Native.WNDCLASSEX>(),
            lpfnWndProc = Marshal.GetFunctionPointerForDelegate(proc),
            hInstance = Native.GetModuleHandle(null),
            lpszClassName = windowClass,
        };
        Native.RegisterClassEx(ref wc);
        // a top-level window that is never shown (a message-only window would not get TaskbarCreated)
        hwnd = Native.CreateWindowEx(0, windowClass, "Coherent Turtle", 0, 0, 0, 0, 0, IntPtr.Zero, IntPtr.Zero, wc.hInstance, IntPtr.Zero);
        if (hwnd == IntPtr.Zero) throw new InvalidOperationException($"tray window: error {Marshal.GetLastWin32Error()}");
    }

    public void Show(string tooltip, string key)
    {
        tip = tooltip.Length > 127 ? tooltip[..127] : tooltip;
        iconKey = key;
        var d = Data(Native.NIF_MESSAGE | Native.NIF_ICON | Native.NIF_TIP | Native.NIF_SHOWTIP);
        if (!added)
        {
            added = Native.Shell_NotifyIcon(Native.NIM_ADD, ref d);
            if (added)
            {
                d.uVersion = Native.NOTIFYICON_VERSION_4;
                Native.Shell_NotifyIcon(Native.NIM_SETVERSION, ref d);
            }
        }
        else
        {
            Native.Shell_NotifyIcon(Native.NIM_MODIFY, ref d);
        }
    }

    /// Where the icon is on screen (physical pixels); null when Windows does not say (e.g. it is in the overflow).
    public Native.RECT? Rect()
    {
        var id = new Native.NOTIFYICONIDENTIFIER { cbSize = Marshal.SizeOf<Native.NOTIFYICONIDENTIFIER>(), hWnd = hwnd, uID = ID };
        return Native.Shell_NotifyIconGetRect(ref id, out var r) == 0 && r.Right > r.Left ? r : null;
    }

    Native.NOTIFYICONDATA Data(int flags) => new()
    {
        cbSize = Marshal.SizeOf<Native.NOTIFYICONDATA>(),
        hWnd = hwnd,
        uID = ID,
        uFlags = flags,
        uCallbackMessage = WM_TRAY,
        hIcon = Icon(iconKey),
        szTip = tip,
        szInfo = "",
        szInfoTitle = "",
    };

    static bool LightTaskbar()
    {
        using var k = Registry.CurrentUser.OpenSubKey(@"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize");
        return k?.GetValue("SystemUsesLightTheme") is int v && v == 1;
    }

    /// The mood picture as an icon of the small-icon size for this screen, in the taskbar's ink colour.
    IntPtr Icon(string key)
    {
        bool light = LightTaskbar();
        uint dpi = Native.GetDpiForSystem();
        int size = Math.Max(16, Native.GetSystemMetricsForDpi(Native.SM_CXSMICON, dpi));
        var cacheKey = $"{key}|{light}|{size}";
        if (icons.TryGetValue(cacheKey, out var h)) return h;
        var path = Path.Combine(imageDir, key + ".png");
        if (!File.Exists(path)) path = Path.Combine(imageDir, "resting.png");
        using var src = new Bitmap(path);
        using var bmp = new Bitmap(size, size, PixelFormat.Format32bppArgb);
        using (var g = Graphics.FromImage(bmp))
        {
            g.InterpolationMode = InterpolationMode.HighQualityBicubic;
            g.PixelOffsetMode = PixelOffsetMode.HighQuality;
            g.Clear(Color.Transparent);
            g.DrawImage(src, new Rectangle(0, 0, size, size));
        }
        // the Mac images are templates (shape in the alpha channel): ink them for this taskbar
        var ink = light ? Color.FromArgb(0x1F, 0x1F, 0x1F) : Color.White;
        for (int y = 0; y < size; y++)
            for (int x = 0; x < size; x++)
            {
                var p = bmp.GetPixel(x, y);
                bmp.SetPixel(x, y, Color.FromArgb(p.A, ink.R, ink.G, ink.B));
            }
        h = bmp.GetHicon();
        icons[cacheKey] = h;
        return h;
    }

    IntPtr WndProc(IntPtr h, uint msg, IntPtr w, IntPtr l)
    {
        if (msg == taskbarCreated)
        {
            added = false;           // Explorer restarted: the icon is gone, add it again
            Show(tip, iconKey);
            return IntPtr.Zero;
        }
        switch ((int)msg)
        {
            case WM_TRAY:
                Message?.Invoke(Native.LowWord(l));
                switch (Native.LowWord(l))
                {
                    // version 4 sends WM_LBUTTONDOWN, WM_LBUTTONUP and then NIN_SELECT for one click (measured, run
                    // 51959927473): acting on both showed the window and hid it again. Only the select (and the
                    // keyboard's) counts; likewise WM_CONTEXTMENU, not WM_RBUTTONUP, for the menu.
                    case Native.NIN_SELECT:
                    case Native.NIN_KEYSELECT:
                        Clicked?.Invoke();
                        return IntPtr.Zero;
                    case Native.WM_CONTEXTMENU:
                        // version 4: wParam holds where the menu goes (the icon, also when opened from the keyboard)
                        Menu(Native.SignedLow(w), Native.SignedHigh(w));
                        return IntPtr.Zero;
                }
                break;
            case WM_SHOW_WINDOW:
                OpenRequested?.Invoke();
                return IntPtr.Zero;
            case Native.WM_SETTINGCHANGE:
                // the taskbar may have changed between light and dark: draw the icon again
                foreach (var i in icons.Values) Native.DestroyIcon(i);
                icons.Clear();
                if (added) Show(tip, iconKey);
                break;
        }
        return Native.DefWindowProc(h, msg, w, l);
    }

    void Menu(int x, int y)
    {
        var m = Native.CreatePopupMenu();
        Native.AppendMenu(m, Native.MF_STRING, CMD_OPEN, OpenTitle());
        Native.AppendMenu(m, Native.MF_SEPARATOR, IntPtr.Zero, null);
        Native.AppendMenu(m, Native.MF_STRING, CMD_QUIT, QuitTitle);
        if (x == 0 && y == 0) { Native.GetCursorPos(out var p); x = p.X; y = p.Y; }
        Native.SetForegroundWindow(hwnd);       // else the menu does not close when the person clicks elsewhere
        int cmd = Native.TrackPopupMenuEx(m, Native.TPM_RIGHTBUTTON | Native.TPM_RETURNCMD | Native.TPM_BOTTOMALIGN, x, y, hwnd, IntPtr.Zero);
        Native.PostMessage(hwnd, Native.WM_NULL, IntPtr.Zero, IntPtr.Zero);   // the documented follow-up to TrackPopupMenu
        Native.DestroyMenu(m);
        if (cmd == CMD_OPEN) OpenRequested?.Invoke();
        else if (cmd == CMD_QUIT) QuitRequested?.Invoke();
    }

    public void Dispose()
    {
        if (added)
        {
            var d = Data(0);
            Native.Shell_NotifyIcon(Native.NIM_DELETE, ref d);
            added = false;
        }
        foreach (var i in icons.Values) Native.DestroyIcon(i);
        icons.Clear();
        if (hwnd != IntPtr.Zero) { Native.DestroyWindow(hwnd); hwnd = IntPtr.Zero; }
    }
}
