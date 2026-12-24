import Foundation
#if canImport(Security)
import Security
#endif

// 0.2 M5: each turtle's snapshot keys are one of this app's own Keychain items (like the frontier keys, KeyStore.swift):
// service "Coherent Turtle snapshot keys", account = the turtle's id, value = DNAKeys JSON. The toolkit gets them only
// on stdin (`--keys-stdin`). An item macOS did not let the app read (locked Keychain, declined prompt) is never
// replaced: DNARules.keysPlan decides. Security.framework is behind canImport so TurtleCore's tests run on Linux.

public enum DNAKeyStore {
    public static var service: String { DNARules.keychainService }

#if canImport(Security)
    static func query(_ org: String) -> [String: Any] {
        [kSecClass as String: kSecClassGenericPassword,
         kSecAttrService as String: service,
         kSecAttrAccount as String: org]
    }

    /// true / false, or nil when macOS did not say (then nothing may be overwritten).
    public static func has(_ org: String) -> Bool? {
        var q = query(org)
        q[kSecReturnAttributes as String] = true
        q[kSecMatchLimit as String] = kSecMatchLimitOne
        var out: CFTypeRef?
        switch SecItemCopyMatching(q as CFDictionary, &out) {
        case errSecSuccess: return true
        case errSecItemNotFound: return false
        default: return nil
        }
    }

    public static func get(_ org: String) -> DNAKeys? {
        var q = query(org)
        q[kSecReturnData as String] = true
        q[kSecMatchLimit as String] = kSecMatchLimitOne
        var out: CFTypeRef?
        guard SecItemCopyMatching(q as CFDictionary, &out) == errSecSuccess else { return nil }
        return DNAKeys.decode(out as? Data)
    }

    /// Keep the keys (replacing the item's value in place, or adding it) and read them back; false = not kept.
    @discardableResult
    public static func put(_ org: String, _ keys: DNAKeys) -> Bool {
        let data = keys.value
        guard !data.isEmpty else { return false }
        let up = SecItemUpdate(query(org) as CFDictionary, [kSecValueData as String: data] as CFDictionary)
        if up == errSecItemNotFound {
            var q = query(org)
            q[kSecValueData as String] = data
            q[kSecAttrLabel as String] = "Coherent Turtle: snapshot keys"
            guard SecItemAdd(q as CFDictionary, nil) == errSecSuccess else { return false }
        } else if up != errSecSuccess {
            return false
        }
        return get(org) == keys
    }

    /// 64 random bytes from the system's secure generator (nil when it failed).
    public static func randomBytes() -> [UInt8]? {
        var b = [UInt8](repeating: 0, count: 64)
        guard SecRandomCopyBytes(kSecRandomDefault, b.count, &b) == errSecSuccess else { return nil }
        return b
    }
#else
    // Linux (TurtleCore's tests): there is no Keychain; nothing is ever kept or read.
    public static func has(_ org: String) -> Bool? { nil }
    public static func get(_ org: String) -> DNAKeys? { nil }
    @discardableResult
    public static func put(_ org: String, _ keys: DNAKeys) -> Bool { false }
    public static func randomBytes() -> [UInt8]? { nil }
#endif

    /// The keys for this turtle: read, or made and kept when there is no item yet. nil = they cannot be reached
    /// (say DNAWords.keysUnreachable). startSeq: the toolkit's highest seq, for new keys.
    public static func keys(for org: String, startSeq: Int = 0,
                            has: (String) -> Bool? = { DNAKeyStore.has($0) },
                            get: (String) -> DNAKeys? = { DNAKeyStore.get($0) },
                            put: (String, DNAKeys) -> Bool = { DNAKeyStore.put($0, $1) },
                            random: () -> [UInt8]? = { DNAKeyStore.randomBytes() }) -> DNAKeys? {
        let h = has(org)
        switch DNARules.keysPlan(has: h, stored: h == true ? get(org) : nil) {
        case .use(let k): return k
        case .unreachable: return nil
        case .make:
            guard let k = DNAKeys.fresh(random(), seq: startSeq), put(org, k) else { return nil }
            return k
        }
    }

    /// After an answer that carries a seq: keep the highest seen. Returns the keys as kept now.
    @discardableResult
    public static func noteSeq(_ org: String, _ keys: DNAKeys, answer: DNAAnswer?,
                               put: (String, DNAKeys) -> Bool = { DNAKeyStore.put($0, $1) }) -> DNAKeys {
        guard let s = DNARules.seqToStore(stored: keys.seq, answer: answer) else { return keys }
        let k = keys.with(seq: s)
        return put(org, k) ? k : keys
    }
}
