import Foundation
import Security

// 0.1.8-test.6 (mesh/keys out of a task's reach, parent go 2026-12-23): the frontier-model API keys are the APP's own
// Keychain items. The signed app makes them with the Keychain API, so macOS lets only this app read them without asking
// the person (an item made by /usr/bin/security, as before, could be read silently by any program the user runs,
// including a task's). The toolkit never reads the Keychain when the app runs it (TURTLE_KEYS=app): the app hands a
// command the key(s) it needs on stdin, one JSON line (`router send|prices refresh --keys-stdin`). Older items are taken
// over once (`router keys legacy`, then `--forget`), see RouterModel.adoptLegacyKeys.
// Known cost while the app is signed ad hoc (no Developer ID yet): after an update macOS may ask once to let the new
// build read its items ("Always Allow"); a Developer ID signature removes that.

public enum KeyStore {
    public static let service = "Coherent Turtle frontier keys"

    /// Turtle x One: One's keys for Turtle (teammate key, approval key) are items of their own service.
    public static let oneService = "Coherent Turtle One keys"

    static func query(_ provider: String, service svc: String = service) -> [String: Any] {
        [kSecClass as String: kSecClassGenericPassword,
         kSecAttrService as String: svc,
         kSecAttrAccount as String: provider]
    }

    /// Keep the key (replacing an earlier one) and read it back; false = not kept.
    @discardableResult
    public static func put(_ provider: String, _ key: String, service svc: String = service) -> Bool {
        let k = key.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !k.isEmpty else { return false }
        let data = Data(k.utf8)
        // an existing item is updated in place (its access list stays this app's); a new one is added
        let up = SecItemUpdate(query(provider, service: svc) as CFDictionary, [kSecValueData as String: data] as CFDictionary)
        if up == errSecItemNotFound {
            var q = query(provider, service: svc)
            q[kSecValueData as String] = data
            q[kSecAttrLabel as String] = svc == service ? "Coherent Turtle: \(provider) API key" : "Coherent Turtle: \(provider)"
            guard SecItemAdd(q as CFDictionary, nil) == errSecSuccess else { return false }
        } else if up != errSecSuccess {
            return false
        }
        return get(provider, service: svc) == k
    }

    public static func get(_ provider: String, service svc: String = service) -> String? {
        var q = query(provider, service: svc)
        q[kSecReturnData as String] = true
        q[kSecMatchLimit as String] = kSecMatchLimitOne
        var out: CFTypeRef?
        guard SecItemCopyMatching(q as CFDictionary, &out) == errSecSuccess, let d = out as? Data else { return nil }
        return String(data: d, encoding: .utf8)
    }

    /// Whether this app keeps an item for the provider: true / false, or nil when macOS did not say (the person
    /// declined a Keychain prompt, or the Keychain is locked): then nothing may be overwritten.
    public static func has(_ provider: String) -> Bool? {
        var q = query(provider)
        q[kSecReturnAttributes as String] = true
        q[kSecMatchLimit as String] = kSecMatchLimitOne
        var out: CFTypeRef?
        switch SecItemCopyMatching(q as CFDictionary, &out) {
        case errSecSuccess: return true
        case errSecItemNotFound: return false
        default: return nil
        }
    }

    /// true when no item is left (deleted now, or there was none)
    @discardableResult
    public static func delete(_ provider: String, service svc: String = service) -> Bool {
        let st = SecItemDelete(query(provider, service: svc) as CFDictionary)
        return st == errSecSuccess || st == errSecItemNotFound
    }

    /// The stdin line for `--keys-stdin`: {"keys": {"<provider>": "<key>"}} with the keys this app holds for these
    /// providers (none held = an empty object: the toolkit then says the provider needs connecting again).
    public static func input(_ providers: [String], lookup: (String) -> String? = { KeyStore.get($0) }) -> Data {
        var keys: [String: String] = [:]
        for p in providers { if let k = lookup(p) { keys[p] = k } }
        return inputLine(keys)
    }

    public static func inputLine(_ keys: [String: String]) -> Data {
        let d = (try? JSONSerialization.data(withJSONObject: ["keys": keys], options: [.sortedKeys])) ?? Data("{}".utf8)
        return d + Data("\n".utf8)
    }
}

/// `router keys legacy` answers {"keys": {...}}; with --forget {"forgotten": [...]}.
public struct RouterLegacyKeys: Decodable, Equatable {
    public let keys: [String: String]
    enum CodingKeys: String, CodingKey { case keys }
    public init(from d: Decoder) throws {
        let c = try d.container(keyedBy: CodingKeys.self)
        keys = ((try? c.decodeIfPresent([String: String].self, forKey: .keys)) ?? nil) ?? [:]
    }
}

public struct RouterLegacyForgotten: Decodable, Equatable {
    public let forgotten: [String]
    enum CodingKeys: String, CodingKey { case forgotten }
    public init(from d: Decoder) throws {
        let c = try d.container(keyedBy: CodingKeys.self)
        forgotten = ((try? c.decodeIfPresent([String].self, forKey: .forgotten)) ?? nil) ?? []
    }
}
