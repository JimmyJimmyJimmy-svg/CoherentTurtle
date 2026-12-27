using System.Runtime.InteropServices;
using TurtleCore;

namespace CoherentTurtle;

/// The app's own secret items in Windows Credential Manager (the Mac app's Keychain items): generic credentials of the
/// signed-in user, persisted CRED_PERSIST_LOCAL_MACHINE (this PC only, never roamed to other PCs), read and written
/// without any prompt, named "Coherent Turtle <service>/<account>" (lib/win/winsecret.py naming; plan W5 record).
/// Measured (W5): a task in Turtle's jail is refused reading these items (CredRead -> access denied). No copy of a key
/// is ever written to a file or sealed with DPAPI here.
internal sealed class CredStore : IKeyStore
{
    const uint CRED_TYPE_GENERIC = 1, CRED_PERSIST_LOCAL_MACHINE = 2;
    const int ERROR_NOT_FOUND = 1168;
    const int CRED_MAX_BLOB = 5 * 512;                     // CRED_MAX_CREDENTIAL_BLOB_SIZE

    [StructLayout(LayoutKind.Sequential)]
    struct CREDENTIAL
    {
        public uint Flags;
        public uint Type;
        public IntPtr TargetName;
        public IntPtr Comment;
        public System.Runtime.InteropServices.ComTypes.FILETIME LastWritten;
        public uint CredentialBlobSize;
        public IntPtr CredentialBlob;
        public uint Persist;
        public uint AttributeCount;
        public IntPtr Attributes;
        public IntPtr TargetAlias;
        public IntPtr UserName;
    }

    [DllImport("advapi32.dll", EntryPoint = "CredReadW", CharSet = CharSet.Unicode, SetLastError = true)]
    static extern bool CredRead(string target, uint type, uint flags, out IntPtr credential);

    [DllImport("advapi32.dll", EntryPoint = "CredWriteW", CharSet = CharSet.Unicode, SetLastError = true)]
    static extern bool CredWrite(ref CREDENTIAL credential, uint flags);

    [DllImport("advapi32.dll", SetLastError = false)]
    static extern void CredFree(IntPtr buffer);

    /// "Coherent Turtle snapshot keys/<turtle id>"; null for a name Turtle never makes.
    public static string? Target(string service, string account)
    {
        if (!service.StartsWith("Coherent Turtle", StringComparison.Ordinal) || account.Length == 0
            || account.Any(c => char.IsControl(c) || c == '/' || c == '\\')) return null;
        return service + "/" + account;
    }

    /// The item's bytes: (true, value), (false, null) when there is none, (null, null) when Windows did not answer.
    static (bool? Found, byte[]? Value) Read(string service, string account)
    {
        if (Target(service, account) is not string t) return (null, null);
        if (!CredRead(t, CRED_TYPE_GENERIC, 0, out var p))
            return Marshal.GetLastWin32Error() == ERROR_NOT_FOUND ? (false, null) : (null, null);
        try
        {
            var c = Marshal.PtrToStructure<CREDENTIAL>(p);
            var v = new byte[c.CredentialBlobSize];
            if (v.Length > 0 && c.CredentialBlob != IntPtr.Zero) Marshal.Copy(c.CredentialBlob, v, 0, v.Length);
            return (true, v);
        }
        finally { CredFree(p); }
    }

    public bool? Has(string service, string account) => Read(service, account).Found;

    public byte[]? Get(string service, string account) => Read(service, account).Value;

    public bool Put(string service, string account, byte[] value)
    {
        if (Target(service, account) is not string t || value.Length == 0 || value.Length > CRED_MAX_BLOB) return false;
        var blob = Marshal.AllocHGlobal(value.Length);
        var target = Marshal.StringToHGlobalUni(t);
        var user = Marshal.StringToHGlobalUni("Coherent Turtle");
        try
        {
            Marshal.Copy(value, 0, blob, value.Length);
            var c = new CREDENTIAL
            {
                Type = CRED_TYPE_GENERIC, TargetName = target, UserName = user, Persist = CRED_PERSIST_LOCAL_MACHINE,
                CredentialBlobSize = (uint)value.Length, CredentialBlob = blob,
            };
            return CredWrite(ref c, 0);
        }
        finally
        {
            Marshal.Copy(new byte[value.Length], 0, blob, value.Length);      // no key left in freed memory
            Marshal.FreeHGlobal(blob);
            Marshal.FreeHGlobal(target);
            Marshal.FreeHGlobal(user);
        }
    }
}
