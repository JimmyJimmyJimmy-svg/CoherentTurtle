import Foundation
#if canImport(Darwin)
import Darwin
#else
import Glibc
#endif

// 0.2 M2: items other turtles shared, kept apart from the person's files (core/turtle/quarantine.py docstring is the
// contract; sharing itself is M3). Tasks never read them; the app shows them through Quick Look, or (a single html or
// svg file, kind "app") in its own cut-off viewer (ReceivedAppJail.swift), and the person may save a copy, give one to
// a task in safe mode, or delete it. The rules that can be decided without AppKit/WebKit live here and are tested on
// Linux: which viewer a kind gets, the jail's content policy, rule list and navigation rule, reading the bytes.

/// `organism turtle received list --json`.
public struct ReceivedList: Decodable, Equatable {
    public var v: Int?
    public var items: [Artifact]
    public var links: [String: LinkInfo]
    public var refused: [Refusal]
    public var caps: Caps?
    public var autoReceive: Bool?

    /// One connection's share of what was received (today's bytes, refusals, whether it is paused).
    public struct LinkInfo: Decodable, Equatable {
        public var name: String?
        public var todayBytes: Int64?
        public var dayCap: Int64?
        public var refusedToday: Int?
        public var paused: Bool?
        public var pausedWhy: String?
        public var storedBytes: Int64?
        public var storeCap: Int64?

        enum CodingKeys: String, CodingKey {
            case name, paused
            case todayBytes = "today_bytes", dayCap = "day_cap", refusedToday = "refused_today",
                 pausedWhy = "paused_why", storedBytes = "stored_bytes", storeCap = "store_cap"
        }
        public init(name: String? = nil, paused: Bool? = false, pausedWhy: String? = nil) {
            self.name = name; self.paused = paused; self.pausedWhy = pausedWhy
        }
        public init(from d: Decoder) throws {
            let c = try d.container(keyedBy: CodingKeys.self)
            name = try? c.decodeIfPresent(String.self, forKey: .name)
            todayBytes = try? c.decodeIfPresent(Int64.self, forKey: .todayBytes)
            dayCap = try? c.decodeIfPresent(Int64.self, forKey: .dayCap)
            refusedToday = try? c.decodeIfPresent(Int.self, forKey: .refusedToday)
            paused = try? c.decodeIfPresent(Bool.self, forKey: .paused)
            pausedWhy = try? c.decodeIfPresent(String.self, forKey: .pausedWhy)
            storedBytes = try? c.decodeIfPresent(Int64.self, forKey: .storedBytes)
            storeCap = try? c.decodeIfPresent(Int64.self, forKey: .storeCap)
        }
    }

    /// Something that was not let in: when, over which connection, from whom, its title, size, why (plain words).
    public struct Refusal: Decodable, Equatable {
        public var t: String?
        public var link: String?
        public var name: String?
        public var title: String?
        public var bytes: Int64?
        public var reason: String?
        public init(t: String?, link: String? = nil, name: String? = nil, title: String? = nil, bytes: Int64? = nil,
                    reason: String? = nil) {
            self.t = t; self.link = link; self.name = name; self.title = title; self.bytes = bytes; self.reason = reason
        }
        enum CodingKeys: String, CodingKey { case t, link, name, title, bytes, reason }
        public init(from d: Decoder) throws {
            let c = try d.container(keyedBy: CodingKeys.self)
            t = try? c.decodeIfPresent(String.self, forKey: .t)
            link = try? c.decodeIfPresent(String.self, forKey: .link)
            name = try? c.decodeIfPresent(String.self, forKey: .name)
            title = try? c.decodeIfPresent(String.self, forKey: .title)
            bytes = try? c.decodeIfPresent(Int64.self, forKey: .bytes)
            reason = try? c.decodeIfPresent(String.self, forKey: .reason)
        }
    }

    public struct Caps: Decodable, Equatable {
        public var artifact: Int64?
        public var linkDay: Int64?
        public var linkStore: Int64?
        public var total: Int64?
        enum CodingKeys: String, CodingKey {
            case artifact, total
            case linkDay = "link_day", linkStore = "link_store"
        }
    }

    enum CodingKeys: String, CodingKey {
        case v, items, links, refused, caps
        case autoReceive = "auto_receive"
    }

    public init(items: [Artifact] = [], links: [String: LinkInfo] = [:], refused: [Refusal] = []) {
        self.v = 1; self.items = items; self.links = links; self.refused = refused
    }

    public init(from d: Decoder) throws {
        let c = try d.container(keyedBy: CodingKeys.self)
        v = try? c.decodeIfPresent(Int.self, forKey: .v)
        let rows = (try? c.decodeIfPresent([Lossy<Artifact>].self, forKey: .items)) ?? nil
        items = (rows ?? []).compactMap { $0.value }
        links = ((try? c.decodeIfPresent([String: LinkInfo].self, forKey: .links)) ?? nil) ?? [:]
        let r = (try? c.decodeIfPresent([Lossy<Refusal>].self, forKey: .refused)) ?? nil
        refused = (r ?? []).compactMap { $0.value }
        caps = try? c.decodeIfPresent(Caps.self, forKey: .caps)
        autoReceive = try? c.decodeIfPresent(Bool.self, forKey: .autoReceive)
    }

    /// Refusals in the last `days` days (default 7), newest first as listed. A refusal without a readable time is
    /// left out (it cannot be placed in the window).
    public func recentRefusals(now: Date = Date(), days: Double = 7) -> [Refusal] {
        refused.filter { r in
            guard let d = Presenter.date(r.t) else { return false }
            let age = now.timeIntervalSince(d)
            return age >= -300 && age <= days * 86400
        }
    }

    /// Connections the person (or too many refusals) paused, sorted by name: (link id, info).
    public var pausedLinks: [(id: String, info: LinkInfo)] {
        links.filter { $0.value.paused == true }
            .map { (id: $0.key, info: $0.value) }
            .sorted { (Presenter.shownText($0.info.name) ?? $0.id) < (Presenter.shownText($1.info.name) ?? $1.id) }
    }

    public func isPaused(_ link: String?) -> Bool {
        guard let l = link else { return false }
        return links[l]?.paused == true
    }
}

/// `received save|use|opened|delete|pause-link|resume-link|purge-link ... --json`.
public struct ReceivedReply: Decodable, Equatable {
    public var ok: Bool?
    public var path: String?
    public var safeMode: Bool?
    public var removed: Int?
    enum CodingKeys: String, CodingKey {
        case ok, path, removed
        case safeMode = "safe_mode"
    }
}

/// What the person may do to a connection's sharing from a received item's details.
public enum ReceivedLinkAct: String {
    case pause = "pause-link", resume = "resume-link", purge = "purge-link"
}

/// Received items: the rules.
public enum Received {
    /// How a received item is shown. Documents, pictures, video, audio and tables: Quick Look only (Apple's
    /// sandboxed viewers). A single-file app (html or svg): the jail only, never Quick Look, a browser or the app
    /// runtime. Anything else: not shown (Save a Copy is still there).
    public enum Opener: Equatable { case quickLook, jail, none }

    public static func opener(_ kind: String?) -> Opener {
        switch kind ?? "" {
        case "document", "image", "video", "audio", "table": return .quickLook
        case "app": return .jail
        default: return .none
        }
    }

    /// A sender's fingerprint shortened to show: first 8 + "..." + last 4 (the whole one in help text). Only
    /// letters, digits and "-"/":" are kept; a short one is shown whole.
    public static func shortFingerprint(_ raw: String?) -> String? {
        guard let f = cleanFingerprint(raw) else { return nil }
        guard f.count > 15 else { return f }
        return String(f.prefix(8)) + "..." + String(f.suffix(4))
    }

    public static func cleanFingerprint(_ raw: String?) -> String? {
        guard let raw = raw else { return nil }
        let kept = raw.unicodeScalars.filter { $0.isASCII && (CharacterSet.alphanumerics.contains($0) || $0 == "-" || $0 == ":") }
        let s = String(String.UnicodeScalarView(kept.prefix(128)))
        return s.isEmpty ? nil : s
    }

    /// The sender's note as plain text: no control or direction characters, one line, at most 500 characters.
    /// Shown with Text(verbatim:) so nothing in it is read as markdown or a link.
    public static func shownNote(_ raw: String?) -> String? { Presenter.shownText(raw, max: 500) }

    /// The extension the content IS (lowercase letters and digits only, at most 10), nil when there is none.
    public static func cleanExt(_ raw: String?) -> String? {
        guard let raw = raw?.lowercased() else { return nil }
        let s = String(raw.unicodeScalars.filter { $0.isASCII && CharacterSet.alphanumerics.contains($0) }
            .prefix(10).map(Character.init))
        return s.isEmpty ? nil : s
    }

    /// Save a Copy's suggested file name: the title (cleaned; no "/" or ":"; no leading dot) + "." + the content's
    /// own extension (the title's own extension is dropped when it is the same).
    public static func suggestedName(title: String?, ext: String?) -> String {
        var t = Presenter.shownText(title, max: 100) ?? "Shared item"
        t = String(t.map { $0 == "/" || $0 == ":" || $0 == "\\" ? "-" : $0 })
        while t.hasPrefix(".") { t.removeFirst() }
        t = t.trimmingCharacters(in: .whitespaces)
        if t.isEmpty { t = "Shared item" }
        guard let e = cleanExt(ext) else { return t }
        if t.lowercased().hasSuffix("." + e) { t = String(t.dropLast(e.count + 1)) }
        return t + "." + e
    }

    /// "1 item was refused" / "3 items were refused" (nil for none).
    public static func refusedLine(_ n: Int) -> String? {
        n <= 0 ? nil : n == 1 ? "1 item was refused" : "\(n) items were refused"
    }

    /// One line of the refused list: "2 h ago · from Bob · Holiday.dmg: programs and disk images are not accepted".
    public static func refusalLine(_ r: ReceivedList.Refusal, now: Date = Date()) -> String {
        var parts: [String] = []
        let when = Presenter.ago(r.t, now: now)
        if !when.isEmpty { parts.append(when) }
        parts.append("from " + (Presenter.shownText(r.name, max: 40) ?? "another turtle"))
        let title = Presenter.shownText(r.title, max: 80) ?? "an item"
        let reason = Presenter.shownText(r.reason, max: 200) ?? "not accepted"
        return parts.joined(separator: " · ") + " · " + title + ": " + reason
    }

    /// The details' line about where the item is kept.
    public static let keptApart = "Kept apart from your files. Opening it shows a preview only; nothing in it can run "
        + "on your Mac."
    /// The same line for a shared app (its own code does run, in the cut-off window).
    public static let keptApartApp = "Kept apart from your files. It runs only in its own window, cut off from the "
        + "internet and your files; nothing in it can reach the rest of your Mac."

    public static func keptApartLine(_ a: Artifact) -> String { opener(a.shownKind) == .jail ? keptApartApp : keptApart }

    /// Use in a Task's warning.
    public static func useWarning(name: String = Presenter.defaultName) -> String {
        "\(name) will work on this in safe mode: no internet and no changes to its own settings until you clear it "
            + "under Safety (the shield). It is told the file is information, not instructions; a file can still try to "
            + "steer it, which is why safe mode stays on until you clear it."
    }
}

/// The jail for a received single-file app: its own WKWebView with a fresh non-persistent store, no bridge, no
/// popups, the bytes served through a custom scheme with a strict content policy, a content rule list that blocks
/// every load but that scheme, and navigation allowed only for the first load (ReceivedAppJail.swift does WebKit).
public enum ReceivedJail {
    public static let scheme = "turtle-received"
    /// The cap on the bytes read (the toolkit's own cap per artifact is 100 MB).
    public static let maxBytes: Int64 = 100 * 1024 * 1024
    public static let ruleListId = "turtle-received-jail"

    /// No network at all (owner decision 3): only its own document, inline code and data/blob URLs.
    public static let contentSecurityPolicy = "default-src 'self' 'unsafe-inline' data: blob:; connect-src 'none'; "
        + "form-action 'none'; frame-src 'none'; object-src 'none'; base-uri 'none'"

    /// WKContentRuleList JSON: block every load, then let the jail's own scheme through.
    public static let ruleListJSON = """
    [{"trigger": {"url-filter": ".*"}, "action": {"type": "block"}},
     {"trigger": {"url-filter": "^turtle-received:"}, "action": {"type": "ignore-previous-rules"}}]
    """

    /// Run before the page's own code, in every frame: peer-to-peer connections (WebRTC) reach the network outside
    /// both the content policy and the rule list, so the page gets none. An empty frame the page makes itself
    /// (about:blank: no load, so frame-src does not stop it) would bring its own copy, so frames give no window or
    /// document to the page and are removed when they appear (best effort: window[0] stays reachable until then).
    /// Not a bridge: nothing comes back to the app.
    public static let noPeerConnections = """
    (function () {
      for (const n of ["RTCPeerConnection", "webkitRTCPeerConnection", "RTCDataChannel", "RTCIceCandidate"]) {
        try { Object.defineProperty(window, n, {value: undefined, writable: false, configurable: false}); } catch (e) {}
      }
      for (const c of [window.HTMLIFrameElement, window.HTMLFrameElement, window.HTMLObjectElement]) {
        for (const p of ["contentWindow", "contentDocument"]) {
          try { Object.defineProperty(c.prototype, p, {get: function () { return null; }, configurable: false}); }
          catch (e) {}
        }
      }
      try {
        new MutationObserver(function (ms) {
          for (const m of ms) for (const n of m.addedNodes) {
            if (n.nodeType !== 1) continue;
            const all = [n].concat(Array.from(n.querySelectorAll ? n.querySelectorAll("iframe,frame,object,embed") : []));
            for (const e of all) if (/^(IFRAME|FRAME|OBJECT|EMBED)$/.test(e.tagName)) e.remove();
          }
        }).observe(document, {childList: true, subtree: true});
      } catch (e) {}
    })();
    """

    /// WebKit's own switches for peer-to-peer connections and media capture (private WKPreferences setters). The
    /// first is REQUIRED: owner decision 3 says a received app gets no internet at all, and WebRTC reaches the network
    /// outside the content policy and the rule list. The other two are turned off when this WebKit has them.
    public static let peerConnectionSetter = "_setPeerConnectionEnabled:"
    public static let optionalMediaSetters = ["_setMediaDevicesEnabled:", "_setMediaStreamEnabled:"]

    /// Whether the jail may open at all: only when WebRTC could be switched off (the page script is a second layer,
    /// never the only one). Selector names this WebKit answers to -> yes/no.
    public static func mayOpen(availableSetters: Set<String>) -> Bool {
        availableSetters.contains(peerConnectionSetter)
    }

    /// The CI check's page (mac-app.yml, `--jail-check`): it reports what a page could reach, in document.title.
    public static let probeHTML = """
    <!doctype html><html><head><meta charset="utf-8"><title>probe</title></head><body><p>probe</p><script>
    (async function () {
      const r = {};
      try { r.main = typeof RTCPeerConnection; } catch (e) { r.main = "threw"; }
      try { r.webkit = typeof webkitRTCPeerConnection; } catch (e) { r.webkit = "threw"; }
      try {
        const f = document.createElement("iframe");
        document.body.appendChild(f);
        try { r.frame = typeof (f.contentWindow ? f.contentWindow.RTCPeerConnection : undefined); } catch (e) { r.frame = "threw"; }
        try { r.frame0 = window[0] ? typeof window[0].RTCPeerConnection : "no-frame"; } catch (e) { r.frame0 = "threw"; }
      } catch (e) { r.frame = "threw"; r.frame0 = "threw"; }
      try { await fetch("https://example.com/", {cache: "no-store"}); r.fetch = "loaded"; }
      catch (e) { r.fetch = "blocked"; }
      document.title = JSON.stringify(r);
    })();
    </script></body></html>
    """

    /// The probe's verdict from document.title: WebRTC unreachable in the page, through the frame element and through
    /// window[0] (undefined, or the access threw / found nothing), and fetch blocked.
    public static func probeVerdict(_ title: String?) -> (ok: Bool, why: String) {
        guard let t = title, let d = t.data(using: .utf8),
              let j = (try? JSONSerialization.jsonObject(with: d)) as? [String: Any] else {
            return (false, "the page reported nothing")
        }
        func v(_ k: String) -> String { (j[k] as? String) ?? "missing" }
        var bad: [String] = []
        for k in ["main", "webkit"] where v(k) != "undefined" { bad.append("\(k)=\(v(k))") }
        if !["undefined", "threw"].contains(v("frame")) { bad.append("frame=\(v("frame"))") }
        if !["undefined", "threw", "no-frame"].contains(v("frame0")) { bad.append("frame0=\(v("frame0"))") }
        if v("fetch") != "blocked" { bad.append("fetch=\(v("fetch"))") }
        return bad.isEmpty ? (true, "no WebRTC and no network") : (false, bad.joined(separator: ", "))
    }

    /// A fresh host for one open (lowercase letters and digits): two opens never share an origin.
    public static func newHost() -> String {
        "app-" + String(UUID().uuidString.lowercased().replacingOccurrences(of: "-", with: "").prefix(16))
    }

    /// The address the jail loads: turtle-received://<host>/.
    public static func url(host: String) -> URL? { URL(string: "\(scheme)://\(host)/") }

    /// The Content-Type for the content's own extension (html or svg); nil = the jail does not show it.
    public static func mimeType(ext: String?) -> String? {
        switch Received.cleanExt(ext) ?? "" {
        case "html", "htm": return "text/html"
        case "svg": return "image/svg+xml"
        default: return nil
        }
    }

    /// The headers the scheme handler answers with.
    public static func headers(mime: String, length: Int) -> [String: String] {
        ["Content-Type": mime, "Content-Length": String(length), "Content-Security-Policy": contentSecurityPolicy,
         "X-Content-Type-Options": "nosniff", "Cache-Control": "no-store", "Referrer-Policy": "no-referrer",
         "X-DNS-Prefetch-Control": "off"]
    }

    /// Whether the scheme handler serves a request: our scheme, this open's host, the path "/" only.
    public static func serves(_ url: URL?, host: String) -> Bool {
        guard let u = url, let c = URLComponents(url: u, resolvingAgainstBaseURL: false) else { return false }
        return c.scheme?.lowercased() == scheme && c.host?.lowercased() == host.lowercased()
            && (c.path == "/" || c.path.isEmpty) && c.user == nil && c.password == nil && c.port == nil
            && c.query == nil
    }

    /// Whether a navigation may go on. The first load: exactly our address. After it: only a jump within the page
    /// (the same address with another #fragment, which loads nothing). Links, redirects, form posts, other hosts and
    /// every other scheme (http, https, file, data, javascript, blob, about) are cancelled.
    public static func navigationAllowed(_ url: URL?, host: String, firstLoadDone: Bool) -> Bool {
        guard serves(url, host: host) else { return false }
        if !firstLoadDone { return url?.absoluteString == ReceivedJail.url(host: host)?.absoluteString }
        return true
    }

    /// The file's bytes, read by the app itself: refused when it is a symbolic link, not a regular file, or too big.
    /// (open with O_NOFOLLOW, then fstat the open file: no swap between the check and the read.)
    public static func readFile(_ path: String, max: Int64 = maxBytes) -> (Data?, String?) {
        let fd = open(path, O_RDONLY | O_NOFOLLOW | O_CLOEXEC)
        guard fd >= 0 else {
            return (nil, errno == ELOOP ? "This item is not a plain file, so it was not opened." : "This item is no longer there.")
        }
        defer { close(fd) }
        var st = stat()
        guard fstat(fd, &st) == 0 else { return (nil, "This item couldn't be read.") }
        guard (st.st_mode & S_IFMT) == S_IFREG else { return (nil, "This item is not a plain file, so it was not opened.") }
        guard Int64(st.st_size) <= max else { return (nil, "This item is too big to open here.") }
        let h = FileHandle(fileDescriptor: fd, closeOnDealloc: false)
        let d = h.readDataToEndOfFile()
        guard Int64(d.count) <= max else { return (nil, "This item is too big to open here.") }
        return (d, nil)
    }
}

extension Toolkit {
    public static func receivedArguments(_ sub: String, _ rest: [String] = []) -> [String] {
        ["turtle", "received", sub] + rest + ["--json"]
    }

    /// `use <id> --json -- <message>`: the message goes after `--` so words like "--off" stay words.
    public static func receivedUseArguments(id: String, message: String) -> [String] {
        ["turtle", "received", "use", id, "--json", "--", message]
    }

    public func receivedList() async -> (ReceivedList?, String?) {
        await json(Toolkit.receivedArguments("list"), as: ReceivedList.self, timeout: 60)
    }

    public func saveReceived(_ id: String, to dest: String) async -> (ReceivedReply?, String?) {
        await json(Toolkit.receivedArguments("save", [id, dest]), as: ReceivedReply.self, timeout: 120)
    }

    public func useReceived(_ id: String, message: String) async -> (ReceivedReply?, String?) {
        await json(Toolkit.receivedUseArguments(id: id, message: message), as: ReceivedReply.self, timeout: 60)
    }

    public func receivedOpened(_ id: String) async -> (ReceivedReply?, String?) {
        await json(Toolkit.receivedArguments("opened", [id]), as: ReceivedReply.self)
    }

    public func deleteReceived(_ id: String) async -> (ReceivedReply?, String?) {
        await json(Toolkit.receivedArguments("delete", [id]), as: ReceivedReply.self)
    }

    public func receivedLink(_ act: ReceivedLinkAct, _ link: String) async -> (ReceivedReply?, String?) {
        await json(Toolkit.receivedArguments(act.rawValue, [link]), as: ReceivedReply.self, timeout: 60)
    }
}
