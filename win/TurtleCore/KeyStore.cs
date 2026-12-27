namespace TurtleCore;

/// The app's own secret items: on the Mac its Keychain items, on Windows generic credentials of the signed-in user in
/// Credential Manager, this PC only (never roamed), read without a prompt (win/CoherentTurtle/CredStore.cs, W5 record).
/// The toolkit never reads them when the app runs it (TURTLE_KEYS=app): the app hands a command what it needs on
/// stdin. Behind this interface so the rules (DnaKeyStore) are tested on any OS.
public interface IKeyStore
{
    /// true / false, or null when the store did not answer (then nothing may be overwritten).
    bool? Has(string service, string account);
    /// The item's value; null when there is none or it cannot be read.
    byte[]? Get(string service, string account);
    /// Keep the value (replacing the item's value in place, or adding it); false = not kept.
    bool Put(string service, string account, byte[] value);
}

/// No store (a system without one): nothing is ever kept or read, so keys are "unreachable", never made anew.
public sealed class NoKeyStore : IKeyStore
{
    public static readonly NoKeyStore Instance = new();
    public bool? Has(string service, string account) => null;
    public byte[]? Get(string service, string account) => null;
    public bool Put(string service, string account, byte[] value) => false;
}

/// A store in memory (the sample mode the UI check runs, and the tests). Unreachable = the store does not answer.
public sealed class MemoryKeyStore : IKeyStore
{
    readonly Dictionary<string, byte[]> items = new(StringComparer.Ordinal);
    public bool Unreachable { get; set; }
    /// The store answers but refuses to keep anything.
    public bool Refuses { get; set; }
    public int Puts { get; private set; }

    static string K(string service, string account) => service + "\n" + account;

    public bool? Has(string service, string account) => Unreachable ? null : items.ContainsKey(K(service, account));

    public byte[]? Get(string service, string account) =>
        !Unreachable && items.TryGetValue(K(service, account), out var v) ? v.ToArray() : null;

    public bool Put(string service, string account, byte[] value)
    {
        if (Unreachable || Refuses) return false;
        Puts++;
        items[K(service, account)] = value.ToArray();
        return true;
    }
}
