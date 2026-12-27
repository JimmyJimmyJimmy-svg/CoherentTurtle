import Foundation

// 0.1.7 M3: the menu next to each connected turtle, and the own-relay check in Settings > Turtle mesh > Advanced.
// Each menu item runs exactly one toolkit verb (`organism mesh ... --json`, core/mesh/mesh.py); the view only draws.

public enum MeshContactAction: String, CaseIterable, Equatable, Identifiable {
    public var id: String { rawValue }
    case sendMessage, inviteToProject, showShared, pause, resume, remove

    public var title: String {
        switch self {
        case .sendMessage: return "Send Message..."
        case .inviteToProject: return "Invite to Project..."
        case .showShared: return "Show What We Share..."
        case .pause: return "Pause"
        case .resume: return "Resume"
        case .remove: return "Remove..."
        }
    }

    /// What the item does, said plainly (the menu's help text and the owner's "say what this does" test).
    public var explain: String {
        switch self {
        case .sendMessage: return "Write a short message to this turtle. Only the words you type are sent."
        case .inviteToProject: return "Offer this turtle a part of one of your projects. They read it and decide."
        case .showShared: return "See what travels between your turtles and which projects you share."
        case .pause: return "Stop reading and sending anything to this turtle until you resume."
        case .resume: return "Read and send again."
        case .remove: return "Forget this turtle. Your record keeps what happened."
        }
    }
}

public enum MeshContactMenu {
    /// The items for one connection. `state`: contact / waiting / live / paused / blocked (mesh.py link states).
    public static func items(state: String, readsMessages: Bool) -> [MeshContactAction] {
        var out: [MeshContactAction] = []
        if state == "live" && readsMessages { out += [.sendMessage, .inviteToProject] }
        if state != "contact" { out.append(.showShared) }
        if state == "paused" || state == "blocked" {
            out.append(.resume)
        } else if state != "contact" {
            out.append(.pause)
        }
        out.append(.remove)
        return out
    }

    /// The toolkit arguments (after `mesh`, before `--json`) one action runs. Send and Invite need their inputs.
    public static func args(_ a: MeshContactAction, link: String, text: String = "", project: String = "",
                            part: String = "") -> [String] {
        switch a {
        case .sendMessage: return ["message", link, "--text", text]
        case .inviteToProject: return ["invite-to", link, "--project", project, "--part", part]
        case .showShared: return ["shared", link]
        case .pause: return ["block", link]
        case .resume: return ["resume", link]
        case .remove: return ["remove", link]
        }
    }

    /// Bytes allowed in one message (mesh.py TEXT_MAX); the sheet counts down and the toolkit refuses more.
    public static let textMax = 500

    public static func bytesLeft(_ text: String) -> Int { textMax - text.utf8.count }
}

/// Messages from the window's mesh menu (owner 2026-12-27: "I can ping. I don't have a way to actually send a
/// message"; "Should be doable from the main screen under mesh"): each connection that can read messages has
/// Message... right there (the Settings row keeps its own entry), and unread messages show on the mesh button and on
/// that connection. Jimmy-only connections carry no messages (mesh.py need_messages).
public enum MeshMenuMessages {
    /// Message... is offered when a message can be sent, and also when unread ones wait (to read them).
    public static func offers(state: String, readsMessages: Bool, jimmyOnly: Bool, unread: Int) -> Bool {
        if jimmyOnly { return false }
        return (state == "live" && readsMessages) || unread > 0
    }

    public static func itemTitle(unread: Int) -> String {
        unread > 0 ? "Message... (\(unread) new)" : "Message..."
    }

    /// The count on the mesh button: unread messages of every connection that carries messages.
    public static func total(_ links: [(unread: Int, jimmyOnly: Bool)]) -> Int {
        links.reduce(0) { $0 + ($1.jimmyOnly ? 0 : max(0, $1.unread)) }
    }

    public static func buttonTitle(_ base: String, unread: Int) -> String {
        unread > 0 ? "\(base) · \(unread) new" : base
    }

    /// What the connection's entry in the menu adds after its name.
    public static func entrySuffix(unread: Int) -> String? {
        unread <= 0 ? nil : unread == 1 ? "1 new message" : "\(unread) new messages"
    }
}

/// The own-relay rule of 0.1.6.1 (project.relay_ok + net.parse_relay): https and a public DNS name, an optional port
/// and an optional "#<64-character pairing id>". Returns why the text is not usable, or nil.
public enum RelayInput {
    static let localSuffixes = [".local", ".localhost", ".localdomain", ".internal", ".intranet", ".lan", ".home",
                                ".corp", ".private", ".arpa", ".test", ".invalid"]

    public static func problem(_ raw: String) -> String? {
        let spec = raw.filter { !$0.isWhitespace }
        if spec.isEmpty { return nil }                              // empty = back to Turtle's relay
        let parts = spec.split(separator: "#", maxSplits: 1, omittingEmptySubsequences: false).map(String.init)
        let url = parts[0]
        let asciiDigit: (Character) -> Bool = { $0.isASCII && $0.isNumber }
        if parts.count == 2 && !parts[1].isEmpty {                 // "#" with nothing after it: no pairing id (as Python)
            let rv = parts[1].lowercased()
            let hex = rv.unicodeScalars.allSatisfy { ("0"..."9").contains($0) || ("a"..."f").contains($0) }
            if rv.unicodeScalars.count != 64 || !hex {
                return "The part after # must be the relay's 64-character pairing id."
            }
        }
        guard url.hasPrefix("https://") else { return "A relay address starts with https://." }
        if url.count > 200 { return "That address is too long." }
        var rest = String(url.dropFirst("https://".count))
        if rest.hasSuffix("/") { rest.removeLast() }
        if rest.contains("/") || rest.contains("@") || rest.contains("?") { return "Use only the server's name, like https://relay.example.com." }
        var host = rest
        if let colon = rest.lastIndex(of: ":") {
            host = String(rest[..<colon])
            let port = rest[rest.index(after: colon)...]
            guard !port.isEmpty, port.count <= 5, port.allSatisfy(asciiDigit), let p = Int(port), p > 0, p < 65536 else {
                return "The port after : is not valid."
            }
        }
        host = host.lowercased()                                   // a trailing "." is refused, as in Python
        let labels = host.split(separator: ".", omittingEmptySubsequences: false).map(String.init)
        if labels.count <= 1 || host.allSatisfy({ $0.isNumber || $0 == "." }) {
            return "Use a public server name (not an IP address or a name on your own network)."
        }
        for l in labels {
            let ok = !l.isEmpty && l.count <= 63 && l.first != "-" && l.last != "-"
                && l.allSatisfy({ ($0.isASCII && ($0.isLetter || $0.isNumber)) || $0 == "-" })
            if !ok { return "That server name is not valid." }
        }
        let tld = labels.last!
        if !(tld.hasPrefix("xn--") || (tld.count > 1 && tld.allSatisfy { $0.isASCII && $0.isLetter })) {
            return "Use a public server name (not an IP address or a name on your own network)."
        }
        if host == "localhost" || localSuffixes.contains(where: { host.hasSuffix($0) }) {
            return "Use a public server name (not an IP address or a name on your own network)."
        }
        return nil
    }
}
