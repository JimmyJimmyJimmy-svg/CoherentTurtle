import Foundation

// 0.1.8-test.1: frontier models (opt-in). A part of a job may go to a bigger model paid from the person's own account,
// only after they see exactly what leaves and say yes; one yes = one send. Every rule (what is left out, caps, the
// reply's files) lives in the toolkit (`organism router ... --json`, core/router/router.py); this file only reads its
// JSON, builds the command arrays and formats what the screens show. Nothing here decides whether a send may happen.

// MARK: - commands (the arguments after `organism`; pattern: ModelCommands / DraftCommands)

public enum RouterCommands {
    public static let status = ["router", "status", "--json"]
    public static let asks = ["router", "asks", "--json"]
    /// The key is NEVER an argument: it goes on stdin (Toolkit.run input:), one line.
    public static func connect(_ provider: String) -> [String] { ["router", "connect", provider, "--json"] }
    public static func revoke(_ provider: String) -> [String] { ["router", "revoke", provider, "--json"] }
    /// Either or both caps (USD). nil = leave that cap as it is.
    public static func cap(job: Double?, week: Double?) -> [String] {
        var a = ["router", "cap"]
        if let j = job { a += ["--job", number(j)] }
        if let w = week { a += ["--week", number(w)] }
        return a + ["--json"]
    }
    /// Read the model lists and prices from the providers again (nobody types a price). nil = every connected
    /// provider; ifOlder = only those read more than a day ago (the settings view opening).
    public static func pricesRefresh(provider: String? = nil, ifOlder: Bool = false) -> [String] {
        ["router", "prices", "refresh"] + (provider.map { [$0] } ?? []) + (ifOlder ? ["--if-older"] : [])
            + ["--keys-stdin", "--json"]
    }
    /// above the toolkit's own worst case for reading four providers' lists (30 s per request, a few pages each)
    public static let pricesTimeout: TimeInterval = 300
    public static func forget(root: String, provider: String) -> [String] {
        ["router", "forget", root, provider, "--json"]
    }
    public static func show(_ job: String) -> [String] { ["router", "show", job, "--json"] }
    /// The yes to exactly the ask that was shown (its ask_sha).
    public static func agree(_ job: String, askSha: String, remember: Bool = false) -> [String] {
        ["router", "agree", job, "--ask-sha", askSha] + (remember ? ["--remember"] : []) + ["--json"]
    }
    /// send and prices refresh get the key(s) on stdin from the app's own Keychain items (KeyStore.input)
    public static func send(_ job: String) -> [String] { ["router", "send", job, "--keys-stdin", "--json"] }
    /// keys kept by builds before 0.1.8-test.6 (/usr/bin/security items): handed to the app once, then forgotten
    public static let legacyKeys = ["router", "keys", "legacy", "--json"]
    public static let forgetLegacyKeys = ["router", "keys", "legacy", "--forget", "--json"]
    public static func cancel(_ job: String) -> [String] { ["router", "cancel", job, "--json"] }

    /// above the router's own worst case (git per repository + provider wait 630 s + staging), so the app never
    /// stops a send the provider already answered (check 018 round 2)
    public static let sendTimeout: TimeInterval = 1500

    /// "0.5", "3", "0.000001" (never "3e-06": plain digits read the same everywhere).
    public static func number(_ v: Double) -> String {
        if v == v.rounded() && abs(v) < 1e15 { return String(Int64(v)) }
        var s = String(format: "%.6f", v)
        while s.hasSuffix("0") { s.removeLast() }
        if s.hasSuffix(".") { s.removeLast() }
        return s
    }
}

// MARK: - lenient reads (a missing or null key is the empty value, never a failed decode)

private extension KeyedDecodingContainer {
    func rStr(_ k: Key) -> String? { (try? decodeIfPresent(String.self, forKey: k)) ?? nil }
    func rStrs(_ k: Key) -> [String] { ((try? decodeIfPresent([String].self, forKey: k)) ?? nil) ?? [] }
    func rBool(_ k: Key, _ dflt: Bool = false) -> Bool { ((try? decodeIfPresent(Bool.self, forKey: k)) ?? nil) ?? dflt }
    func rNum(_ k: Key) -> Double? { (try? decodeIfPresent(Double.self, forKey: k)) ?? nil }
    func rInt(_ k: Key) -> Int? {
        if let v = (try? decodeIfPresent(Int.self, forKey: k)) ?? nil { return v }
        if let v = (try? decodeIfPresent(Double.self, forKey: k)) ?? nil, v.isFinite { return Int(v) }
        return nil
    }
}

// MARK: - the JSON

public struct RouterCaps: Decodable, Equatable {
    public var jobUsd: Double?
    public var weekUsd: Double?
    enum CodingKeys: String, CodingKey { case jobUsd = "job_usd", weekUsd = "week_usd" }
    public init(jobUsd: Double? = nil, weekUsd: Double? = nil) { self.jobUsd = jobUsd; self.weekUsd = weekUsd }
    public init(from d: Decoder) throws {
        let c = try d.container(keyedBy: CodingKeys.self)
        jobUsd = c.rNum(.jobUsd)
        weekUsd = c.rNum(.weekUsd)
    }
    /// Both caps set (the toolkit sends nothing until they are).
    public var complete: Bool { jobUsd != nil && weekUsd != nil }
}

public struct RouterSpent: Decodable, Equatable {
    public var weekUsd: Double
    public var jobUsd: Double
    public var damaged: Bool
    enum CodingKeys: String, CodingKey { case weekUsd = "week_usd", jobUsd = "job_usd", damaged }
    public init(weekUsd: Double = 0, jobUsd: Double = 0, damaged: Bool = false) {
        self.weekUsd = weekUsd; self.jobUsd = jobUsd; self.damaged = damaged
    }
    public init(from d: Decoder) throws {
        let c = try d.container(keyedBy: CodingKeys.self)
        weekUsd = c.rNum(.weekUsd) ?? 0
        jobUsd = c.rNum(.jobUsd) ?? 0
        damaged = c.rBool(.damaged)
    }
}

public struct RouterProvider: Decodable, Equatable, Identifiable {
    public let id: String
    public let name: String
    public let connected: Bool
    public let since: String?
    enum CodingKeys: String, CodingKey { case id, name, connected, since }
    public init(from d: Decoder) throws {
        let c = try d.container(keyedBy: CodingKeys.self)
        id = try c.decode(String.self, forKey: .id)
        name = c.rStr(.name) ?? id
        connected = c.rBool(.connected)
        since = c.rStr(.since)
    }
}

/// A long-prompt rate: the whole request costs these (USD per million) when the prompt is over `over` tokens.
public struct RouterPriceTier: Decodable, Equatable {
    public let over: Int
    public let inPerM: Double
    public let outPerM: Double
    enum CodingKeys: String, CodingKey { case over, inPerM = "in", outPerM = "out" }
    public init(from d: Decoder) throws {
        let c = try d.container(keyedBy: CodingKeys.self)
        over = c.rInt(.over) ?? 0
        inPerM = c.rNum(.inPerM) ?? 0
        outPerM = c.rNum(.outPerM) ?? 0
    }
}

/// A listed price that changes on a date ("from" is "2027-01-01").
public struct RouterPriceChange: Decodable, Equatable {
    public let from: String
    public let inPerM: Double
    public let outPerM: Double
    enum CodingKeys: String, CodingKey { case from, inPerM = "in", outPerM = "out" }
    public init(from d: Decoder) throws {
        let c = try d.container(keyedBy: CodingKeys.self)
        from = c.rStr(.from) ?? ""
        inPerM = c.rNum(.inPerM) ?? 0
        outPerM = c.rNum(.outPerM) ?? 0
    }
}

/// USD per million, input and output, read from the provider (source "api", checkedAt) or from the price table
/// shipped with the app (source "list", asOf "2026-12-23"). Read-only: nobody types a price.
public struct RouterPrice: Decodable, Equatable {
    public let inPerM: Double
    public let outPerM: Double
    public let long: [RouterPriceTier]
    public let perRequest: Double?
    public let source: String?
    public let checkedAt: String?
    public let asOf: String?
    public let nextChange: RouterPriceChange?
    enum CodingKeys: String, CodingKey {
        case inPerM = "in", outPerM = "out", long, perRequest = "per_request", source, checkedAt = "checked_at",
             asOf = "as_of", nextChange = "next_change"
    }
    public init(from d: Decoder) throws {
        let c = try d.container(keyedBy: CodingKeys.self)
        inPerM = c.rNum(.inPerM) ?? 0
        outPerM = c.rNum(.outPerM) ?? 0
        long = ((try? c.decodeIfPresent([RouterPriceTier].self, forKey: .long)) ?? nil) ?? []
        perRequest = c.rNum(.perRequest)
        source = c.rStr(.source)
        checkedAt = c.rStr(.checkedAt)
        asOf = c.rStr(.asOf)
        nextChange = (try? c.decodeIfPresent(RouterPriceChange.self, forKey: .nextChange)) ?? nil
    }
}

/// Where one connected provider's prices come from (Settings shows one line each).
public struct RouterPriceSource: Decodable, Equatable {
    /// "api" (the provider's own list gives prices) or "list" (the table shipped with the app)
    public let source: String
    public let checkedAt: String?
    public let asOf: String?
    public let models: Int
    public let priced: Int
    /// the last check that did not work, in the toolkit's words (the older list is still used)
    public let error: String?
    enum CodingKeys: String, CodingKey { case source, checkedAt = "checked_at", asOf = "as_of", models, priced, error }
    public init(from d: Decoder) throws {
        let c = try d.container(keyedBy: CodingKeys.self)
        source = c.rStr(.source) ?? ""
        checkedAt = c.rStr(.checkedAt)
        asOf = c.rStr(.asOf)
        models = c.rInt(.models) ?? 0
        priced = c.rInt(.priced) ?? 0
        error = c.rStr(.error)
    }
}

/// A remembered project list ("Remember this list for this project").
public struct RouterStanding: Decodable, Equatable {
    public let askSha: String?
    public let listId: String?
    public let model: String
    public let owns: [String]
    public let files: [String]
    public let at: String?
    enum CodingKeys: String, CodingKey { case askSha = "ask_sha", listId = "list_id", model, owns, files, at }
    public init(from d: Decoder) throws {
        let c = try d.container(keyedBy: CodingKeys.self)
        askSha = c.rStr(.askSha)
        listId = c.rStr(.listId)
        model = c.rStr(.model) ?? ""
        owns = c.rStrs(.owns)
        files = c.rStrs(.files)
        at = c.rStr(.at)
    }
}

/// `router status --json`
public struct RouterStatus: Decodable, Equatable {
    public let providers: [RouterProvider]
    public let notOffered: [String: String]
    public let caps: RouterCaps
    public let spent: RouterSpent
    /// prices of the models in asks and remembered lists ("<provider>/<model>")
    public let prices: [String: RouterPrice]
    /// per connected provider: where its prices come from and when they were read
    public let priceSources: [String: RouterPriceSource]
    public let standing: [String: RouterStanding]
    /// asks not sent yet (the badge)
    public let waiting: Int
    enum CodingKeys: String, CodingKey {
        case providers, notOffered = "not_offered", caps, spent, prices, priceSources = "price_sources", standing,
             waiting
    }
    public init(from d: Decoder) throws {
        let c = try d.container(keyedBy: CodingKeys.self)
        providers = ((try? c.decodeIfPresent([RouterProvider].self, forKey: .providers)) ?? nil) ?? []
        notOffered = ((try? c.decodeIfPresent([String: String].self, forKey: .notOffered)) ?? nil) ?? [:]
        caps = ((try? c.decodeIfPresent(RouterCaps.self, forKey: .caps)) ?? nil) ?? RouterCaps()
        spent = ((try? c.decodeIfPresent(RouterSpent.self, forKey: .spent)) ?? nil) ?? RouterSpent()
        prices = ((try? c.decodeIfPresent([String: RouterPrice].self, forKey: .prices)) ?? nil) ?? [:]
        priceSources = ((try? c.decodeIfPresent([String: RouterPriceSource].self, forKey: .priceSources)) ?? nil) ?? [:]
        standing = ((try? c.decodeIfPresent([String: RouterStanding].self, forKey: .standing)) ?? nil) ?? [:]
        waiting = c.rInt(.waiting) ?? 0
    }

    public static func decode(_ data: Data) throws -> RouterStatus { try JSONDecoder().decode(RouterStatus.self, from: data) }

    public func providerName(_ id: String) -> String { providers.first(where: { $0.id == id })?.name ?? id }
}

public struct RouterEstimate: Decodable, Equatable {
    public let tokensInMax: Int
    public let tokensOutMax: Int
    public let usdMax: Double
    enum CodingKeys: String, CodingKey { case tokensInMax = "tokens_in_max", tokensOutMax = "tokens_out_max", usdMax = "usd_max" }
    public init(from d: Decoder) throws {
        let c = try d.container(keyedBy: CodingKeys.self)
        tokensInMax = c.rInt(.tokensInMax) ?? 0
        tokensOutMax = c.rInt(.tokensOutMax) ?? 0
        usdMax = try c.decode(Double.self, forKey: .usdMax)
    }
}

public struct RouterFile: Decodable, Equatable, Identifiable {
    public let path: String
    public let bytes: Int
    public let sha256: String?
    public var id: String { path }
    enum CodingKeys: String, CodingKey { case path, bytes, sha256 }
    public init(from d: Decoder) throws {
        let c = try d.container(keyedBy: CodingKeys.self)
        path = try c.decode(String.self, forKey: .path)
        bytes = c.rInt(.bytes) ?? 0
        sha256 = c.rStr(.sha256)
    }
}

public struct RouterLeftOut: Decodable, Equatable, Identifiable {
    public let path: String
    public let why: String
    public var id: String { path + "\u{0}" + why }
    enum CodingKeys: String, CodingKey { case path, why }
    public init(from d: Decoder) throws {
        let c = try d.container(keyedBy: CodingKeys.self)
        path = c.rStr(.path) ?? ""
        why = c.rStr(.why) ?? ""
    }
}

/// What a send gave: the files that came back (staged, not yet in the project) or the reason it failed.
public struct RouterResult: Decodable, Equatable {
    public let files: [String]
    public let dropped: [String]
    public let usd: Double?
    public let staged: String?
    public let at: String?
    public let error: String?
    enum CodingKeys: String, CodingKey { case files, dropped, usd, staged, at, error }
    public init(from d: Decoder) throws {
        let c = try d.container(keyedBy: CodingKeys.self)
        files = c.rStrs(.files)
        dropped = c.rStrs(.dropped)
        usd = c.rNum(.usd)
        staged = c.rStr(.staged)
        at = c.rStr(.at)
        error = c.rStr(.error)
    }
}

/// Today's numbers next to a stored ask (router.py _live): use these on screen, not the ask-time copies.
public struct RouterLive: Decodable, Equatable {
    public let caps: RouterCaps
    public let spent: RouterSpent
    public let connected: Bool
    /// the one reason a send would be refused now, or nil
    public let blocked: String?
    /// nil when the model has no price (then it can't be sent)
    public let estimate: RouterEstimate?
    /// the price the estimate used (nil with the estimate)
    public let price: RouterPrice?
    enum CodingKeys: String, CodingKey { case caps, spent, connected, blocked, estimate, price }
    public init(from d: Decoder) throws {
        let c = try d.container(keyedBy: CodingKeys.self)
        caps = ((try? c.decodeIfPresent(RouterCaps.self, forKey: .caps)) ?? nil) ?? RouterCaps()
        spent = ((try? c.decodeIfPresent(RouterSpent.self, forKey: .spent)) ?? nil) ?? RouterSpent()
        connected = c.rBool(.connected)
        blocked = c.rStr(.blocked)
        estimate = (try? c.decodeIfPresent(RouterEstimate.self, forKey: .estimate)) ?? nil
        price = (try? c.decodeIfPresent(RouterPrice.self, forKey: .price)) ?? nil
    }
}

/// One stored ask (`router asks|show|agree --json`).
public struct RouterAsk: Decodable, Equatable, Identifiable {
    public let job: String
    public let provider: String
    public let providerName: String
    public let model: String
    public let files: [RouterFile]
    public let leftOut: [RouterLeftOut]
    public let root: String
    public let listId: String?
    public let brief: String
    public let owns: [String]
    public let estimate: RouterEstimate?
    public let addIgnored: [String]
    public let made: String?
    public let askSha: String
    /// nil | ISO time | "standing" (a remembered project list matched)
    public let agreed: String?
    public let sent: String?
    public let result: RouterResult?
    public let live: RouterLive?
    /// the toolkit could not vouch for this ask, or a part of it did not decode: never sendable
    public let unreadable: Bool
    public var id: String { job }

    enum CodingKeys: String, CodingKey {
        case job, provider, providerName = "provider_name", model, files, leftOut = "left_out", root,
             listId = "list_id", brief, owns, estimate, addIgnored = "add_ignored", made, askSha = "ask_sha", agreed,
             sent, result, live, unreadable
    }
    public init(from d: Decoder) throws {
        let c = try d.container(keyedBy: CodingKeys.self)
        job = try c.decode(String.self, forKey: .job)
        provider = try c.decode(String.self, forKey: .provider)
        providerName = c.rStr(.providerName) ?? provider
        let md = c.rStr(.model)
        model = md ?? ""
        let fl = (try? c.decodeIfPresent([RouterFile].self, forKey: .files)) ?? nil
        let lo = (try? c.decodeIfPresent([RouterLeftOut].self, forKey: .leftOut)) ?? nil
        files = fl ?? []
        leftOut = lo ?? []
        root = c.rStr(.root) ?? ""
        listId = c.rStr(.listId)
        let br = c.rStr(.brief)
        brief = br ?? ""
        let ow = (try? c.decodeIfPresent([String].self, forKey: .owns)) ?? nil
        owns = ow ?? []
        estimate = (try? c.decodeIfPresent(RouterEstimate.self, forKey: .estimate)) ?? nil
        addIgnored = c.rStrs(.addIgnored)
        made = c.rStr(.made)
        askSha = c.rStr(.askSha) ?? ""
        agreed = c.rStr(.agreed)
        sent = c.rStr(.sent)
        result = (try? c.decodeIfPresent(RouterResult.self, forKey: .result)) ?? nil
        live = (try? c.decodeIfPresent(RouterLive.self, forKey: .live)) ?? nil
        // fail closed: what the window would show is not what was stored, so it can't be agreed to
        let flagged = ((try? c.decodeIfPresent(Bool.self, forKey: .unreadable)) ?? nil) ?? false
        unreadable = flagged || fl == nil || lo == nil || br == nil || askSha.isEmpty || md == nil || (ow ?? []).isEmpty
    }

    public static func decode(_ data: Data) throws -> RouterAsk { try JSONDecoder().decode(RouterAsk.self, from: data) }

    public var totalBytes: Int { files.reduce(0) { $0 + $1.bytes } }
    /// A remembered project list matched: the yes was given before, for this exact list.
    public var byRememberedList: Bool { agreed == "standing" }
}

public struct RouterAskList: Decodable, Equatable {
    public let asks: [RouterAsk]
    enum CodingKeys: String, CodingKey { case asks }
    public init(from d: Decoder) throws {
        let c = try d.container(keyedBy: CodingKeys.self)
        // one ask the app can't read must not hide the others
        var out: [RouterAsk] = []
        if var arr = try? c.nestedUnkeyedContainer(forKey: .asks) {
            while !arr.isAtEnd {
                if let a = try? arr.decode(RouterAsk.self) { out.append(a); continue }
                if (try? arr.decodeNil()) == true { continue }
                if (try? arr.decode(RouterSkip.self)) == nil { break }     // never loop on an element that won't move
            }
        }
        asks = out
    }
}

/// Consumes one element of any shape (an unreadable ask in a list).
struct RouterSkip: Decodable { init(from d: Decoder) throws {} }

public struct RouterConnected: Decodable, Equatable { public let connected: String }
/// `router prices refresh` answers {"checked": [{"provider", "checked_at"?, "models"?, "skipped"?, "error"?}]}.
public struct RouterPricesChecked: Decodable, Equatable {
    public let checked: [RouterPriceCheck]
    enum CodingKeys: String, CodingKey { case checked }
    public init(from d: Decoder) throws {
        let c = try d.container(keyedBy: CodingKeys.self)
        checked = ((try? c.decodeIfPresent([RouterPriceCheck].self, forKey: .checked)) ?? nil) ?? []
    }
}
public struct RouterPriceCheck: Decodable, Equatable {
    public let provider: String
    public let error: String?
    enum CodingKeys: String, CodingKey { case provider, error }
    public init(from d: Decoder) throws {
        let c = try d.container(keyedBy: CodingKeys.self)
        provider = c.rStr(.provider) ?? ""
        error = c.rStr(.error)
    }
}
public struct RouterRevoked: Decodable, Equatable {
    public let provider: String
    public let keyDeleted: Bool
    public let stopped: [String]
    enum CodingKeys: String, CodingKey { case provider, keyDeleted = "key_deleted", stopped }
    public init(from d: Decoder) throws {
        let c = try d.container(keyedBy: CodingKeys.self)
        provider = c.rStr(.provider) ?? ""
        keyDeleted = c.rBool(.keyDeleted)
        stopped = c.rStrs(.stopped)
    }
}
public struct RouterForgot: Decodable, Equatable { public let forgot: Bool }
public struct RouterCancelled: Decodable, Equatable { public let cancelled: Bool }

// MARK: - rows the screens list

public struct RouterNotOffered: Equatable, Identifiable {
    public let name: String
    public let why: String
    public var id: String { name }
}

public struct RouterPriceRow: Equatable, Identifiable {
    public let key: String          // "<provider>/<model>"
    public let provider: String
    public let model: String
    public let price: RouterPrice
    public var id: String { key }
}

public struct RouterPriceSourceRow: Equatable, Identifiable {
    public let provider: String
    public let source: RouterPriceSource
    public var id: String { provider }
}

public struct RouterStandingRow: Equatable, Identifiable {
    public let key: String          // "<folder>|<provider>"
    public let root: String
    public let provider: String
    public let entry: RouterStanding
    public var id: String { key }
}

// MARK: - helpers (pure: tested in RouterTests)

public enum Router {
    /// The toolkit's answer, or the one sentence to show. Errors come on stderr as {"error": "<sentence>"} (--json).
    public static func reply<T: Decodable>(_ r: CommandResult, as: T.Type) -> (T?, String?) {
        if r.ok {
            let (v, _) = Toolkit.decodeReply(r, as: T.self)
            return (v, nil)
        }
        return (nil, errorSentence(r))
    }

    /// The sentence for a failed command: the toolkit's own {"error"} sentence, else its last line.
    public static func errorSentence(_ r: CommandResult) -> String {
        if r.timedOut { return "Turtle took too long to answer. Try again in a moment." }
        for text in Toolkit.jsonCandidates(r.err) {
            if let e = try? JSONDecoder().decode(RouterError.self, from: Data(text.utf8)), !e.error.isEmpty {
                return plain(e.error)
            }
        }
        let m = r.message
        return m.isEmpty ? "Turtle didn't answer. Try again in a moment." : plain(m)
    }

    struct RouterError: Decodable { let error: String }

    /// First letter capitalised; the command-line hint some sentences end with ("(organism router price ...)") is
    /// dropped: on the Mac the button is right there.
    public static func plain(_ s: String) -> String {
        var t = s.trimmingCharacters(in: .whitespacesAndNewlines)
        if t.lowercased().hasPrefix("router: ") { t = String(t.dropFirst(8)) }
        if let r = t.range(of: " (organism router", options: .backwards), t.hasSuffix(")") {
            t = String(t[..<r.lowerBound])
        }
        guard let f = t.first else { return t }
        return f.uppercased() + t.dropFirst()
    }

    /// "$0.40"; an amount above zero but under half a cent is "under 1 cent".
    public static func money(_ v: Double) -> String {
        if v > 0 && v < 0.005 { return "under 1 cent" }
        return "$" + String(format: "%.2f", v > 0 ? v : 0)          // never "-0.00"
    }

    /// A worst-case amount, rounded UP to the cent ("Most this can cost: $0.24" for 0.2337).
    public static func moneyUp(_ v: Double) -> String {
        let cents = (v * 100 - 1e-9).rounded(.up)
        return "$" + String(format: "%.2f", cents > 0 ? cents / 100 : 0)
    }

    /// What is left under the per-job cap for this ask's job (nil = no cap set). Never below zero.
    public static func leftThisJob(_ live: RouterLive) -> Double? {
        guard let c = live.caps.jobUsd else { return nil }
        return max(0, c - live.spent.jobUsd)
    }

    /// What is left under the weekly cap (nil = no cap set). Never below zero.
    public static func leftThisWeek(_ live: RouterLive) -> Double? {
        guard let c = live.caps.weekUsd else { return nil }
        return max(0, c - live.spent.weekUsd)
    }

    /// "Left this job: $0.40 · this week: $2.37" (a missing cap reads "no cap set").
    public static func leftLine(_ live: RouterLive) -> String {
        let j = leftThisJob(live).map(money) ?? "no cap set"
        let w = leftThisWeek(live).map(money) ?? "no cap set"
        return "Left this job: \(j) · this week: \(w)"
    }

    /// Send is offered only when the toolkit names no reason to refuse, the ask was not sent, and a price is known.
    /// (The toolkit checks everything again on send; this only keeps a button from promising what it would refuse.)
    public static func canSend(_ a: RouterAsk) -> Bool {
        guard let live = a.live else { return false }
        return live.blocked == nil && a.sent == nil && live.estimate != nil && !a.unreadable
    }

    /// The "reason a send would be refused now" line, or nil.
    public static func blockedLine(_ a: RouterAsk) -> String? {
        guard a.sent == nil else { return nil }
        if a.unreadable { return "Turtle can't read this ask in full, so it can't be sent. Cancel it." }
        if let b = a.live?.blocked, !b.isEmpty { return plain(b) }
        if a.live?.estimate == nil { return "No price is known for this model, so it can't be sent." }
        return nil
    }

    /// A typed amount in USD: "0.4", "$7", " 0,75 " (a lone comma is the decimal mark). nil = not a number >= 0.
    /// The toolkit holds the allowed range and says so if it refuses.
    public static func parseUSD(_ text: String) -> Double? {
        var s = text.trimmingCharacters(in: .whitespacesAndNewlines)
        if s.hasPrefix("$") { s = String(s.dropFirst()).trimmingCharacters(in: .whitespaces) }
        if s.uppercased().hasSuffix("USD") { s = String(s.dropLast("USD".count)).trimmingCharacters(in: .whitespaces) }
        if !s.contains("."), s.filter({ $0 == "," }).count == 1 { s = s.replacingOccurrences(of: ",", with: ".") }
        guard !s.isEmpty, s.allSatisfy({ ($0.isASCII && $0.isNumber) || $0 == "." }),
              s.filter({ $0 == "." }).count <= 1, let v = Double(s), v.isFinite, v >= 0 else { return nil }
        return v
    }

    /// "Spent this week: $0.03 of $2.40" (nil while no weekly cap is set).
    public static func spentLine(_ s: RouterStatus) -> String? {
        guard let w = s.caps.weekUsd else { return nil }
        return "Spent this week: \(money(s.spent.weekUsd)) of \(money(w))"
    }

    /// Prices by provider then model ("openrouter/anthropic/claude-sonnet-4.5": provider = up to the first "/").
    public static func priceRows(_ s: RouterStatus) -> [RouterPriceRow] {
        s.prices.keys.sorted().map { k in
            let parts = k.split(separator: "/", maxSplits: 1, omittingEmptySubsequences: false).map(String.init)
            return RouterPriceRow(key: k, provider: parts[0], model: parts.count > 1 ? parts[1] : "",
                                  price: s.prices[k]!)
        }
    }

    /// Remembered lists ("<folder>|<provider>": the provider is after the last "|").
    public static func standingRows(_ s: RouterStatus) -> [RouterStandingRow] {
        s.standing.keys.sorted().map { k in
            var root = k, provider = ""
            if let bar = k.lastIndex(of: "|") {
                root = String(k[..<bar])
                provider = String(k[k.index(after: bar)...])
            }
            return RouterStandingRow(key: k, root: root, provider: provider, entry: s.standing[k]!)
        }
    }

    /// "Claude subscription" + its reason, sorted.
    public static func notOfferedRows(_ s: RouterStatus) -> [RouterNotOffered] {
        s.notOffered.keys.sorted().map { k in
            RouterNotOffered(name: k.prefix(1).uppercased() + k.dropFirst(), why: plain(s.notOffered[k] ?? ""))
        }
    }

    /// A price as the price page writes it: "$2.75", "$0.075".
    public static func perMillion(_ v: Double) -> String {
        let cents = v * 100
        if abs(cents - cents.rounded()) < 1e-6 { return "$" + String(format: "%.2f", v) }
        return "$" + RouterCommands.number(v)
    }

    /// "Input $A · output $B, per million", then any long-prompt rate ("; prompts over <N>K tokens: input $C ·
    /// output $D") and a per-request charge.
    public static func priceLine(_ p: RouterPrice) -> String {
        var s = "Input \(perMillion(p.inPerM)) · output \(perMillion(p.outPerM)), per million"
        for t in p.long {
            s += "; prompts over \(tokens(t.over)) tokens: input \(perMillion(t.inPerM)) · output \(perMillion(t.outPerM))"
        }
        if let r = p.perRequest, r > 0 { s += "; plus \(perMillion(r)) per request" }
        return s
    }

    /// "272K", "100K", "1M", "1500".
    public static func tokens(_ n: Int) -> String {
        if n >= 1_000_000 && n % 1_000_000 == 0 { return "\(n / 1_000_000)M" }
        if n >= 1000 && n % 1000 == 0 { return "\(n / 1000)K" }
        if n >= 1000 && (n + 1) % 1000 == 0 { return "\((n + 1) / 1000)K" }   // OpenRouter: tier starts at the round number
        return "\(n)"
    }

    /// Where a price comes from: "Price from OpenRouter, checked <day, time>" or "Listed price as of <day>" (nil
    /// when the toolkit did not say).
    public static func priceSourceLine(_ p: RouterPrice, providerName: String, timeZone: TimeZone = .current) -> String? {
        switch p.source ?? "" {
        case "api":
            guard let w = dayTime(p.checkedAt, timeZone: timeZone) else { return "Price from \(providerName)" }
            return "Price from \(providerName), checked \(w)"
        case "list":
            guard let d = day(p.asOf) else { return "Listed price" }
            return "Listed price as of \(d)"
        default:
            return nil
        }
    }

    /// "From 1 Jan 2027: input $1.50 · output $7.50, per million" (nil when no change is listed).
    public static func nextChangeLine(_ p: RouterPrice) -> String? {
        guard let c = p.nextChange, let d = day(c.from) else { return nil }
        return "From \(d): input \(perMillion(c.inPerM)) · output \(perMillion(c.outPerM)), per million"
    }

    /// One provider's line in Settings: "Prices from OpenRouter, checked <day, time> (<n> of <m> models)" or
    /// "Listed prices as of <day> (<n> of the <m> models this key can use)".
    public static func sourceLine(_ s: RouterPriceSource, providerName: String, timeZone: TimeZone = .current) -> String {
        let n = "\(s.priced) of " + (s.source == "api" ? count(s.models, "model", "models")
                                                     : "the " + count(s.models, "model", "models") + " this key can use")
        if s.checkedAt == nil { return "Prices not read yet" }
        if s.source == "api" {
            return "Prices from \(providerName), checked \(dayTime(s.checkedAt, timeZone: timeZone) ?? "-") (\(n))"
        }
        return "Listed prices as of \(day(s.asOf) ?? "-") (\(n))"
    }

    /// Connected providers' price sources, by provider id.
    public static func priceSourceRows(_ s: RouterStatus) -> [RouterPriceSourceRow] {
        s.priceSources.keys.sorted().map { RouterPriceSourceRow(provider: $0, source: s.priceSources[$0]!) }
    }

    /// "2026-12-23" -> "23 Dec 2026" (the date as written, no time zone shift).
    public static func day(_ ymd: String?) -> String? {
        guard let ymd = ymd else { return nil }
        let p = DateFormatter()
        p.locale = Locale(identifier: "en_US_POSIX")
        p.timeZone = TimeZone(identifier: "UTC")
        p.dateFormat = "yyyy-MM-dd"
        guard let d = p.date(from: ymd) else { return nil }
        let f = DateFormatter()
        f.locale = Locale(identifier: "en_US_POSIX")
        f.timeZone = TimeZone(identifier: "UTC")
        f.dateFormat = "d MMM yyyy"
        return f.string(from: d)
    }

    /// "2026-12-23T14:05:00Z" -> "23 Dec 2026, 14:05" in the given time zone.
    public static func dayTime(_ iso: String?, timeZone: TimeZone = .current) -> String? {
        guard let iso = iso, let d = ISO8601DateFormatter().date(from: iso) else { return nil }
        let f = DateFormatter()
        f.locale = Locale(identifier: "en_US_POSIX")
        f.timeZone = timeZone
        f.dateFormat = "d MMM yyyy, HH:mm"
        return f.string(from: d)
    }

    /// "Most this can cost: $0.24" (worst case, rounded up), or why it can't be worked out.
    public static func mostLine(_ live: RouterLive) -> String {
        guard let e = live.estimate else { return "Most this can cost: not known (no price is known for this model)" }
        return "Most this can cost: \(moneyUp(e.usdMax))"
    }

    /// "OpenRouter · anthropic/claude-sonnet-4.5 · 1 file"
    public static func standingLine(_ r: RouterStandingRow, providerName: String) -> String {
        let n = r.entry.files.count
        return "\(providerName) · \(r.entry.model) · " + count(n, "file", "files")
    }

    /// "1 file", "3 files"
    public static func count(_ n: Int, _ one: String, _ many: String) -> String { "\(n) " + (n == 1 ? one : many) }

    /// "9 bytes", "12.3 KB", "1.0 MB".
    public static func size(_ bytes: Int) -> String {
        if bytes < 1024 { return bytes == 1 ? "1 byte" : "\(bytes) bytes" }
        if bytes < 1024 * 1024 { return String(format: "%.1f KB", Double(bytes) / 1024) }
        return String(format: "%.1f MB", Double(bytes) / 1024 / 1024)
    }

    /// "1 file, 9 bytes" for the list header.
    public static func filesLine(_ a: RouterAsk) -> String {
        let n = a.files.count
        return count(n, "file", "files") + ", " + size(a.totalBytes) + " in all"
    }

    /// After a send: what came back (never in the project yet), or why it failed.
    public static func resultLine(_ r: RouterResult) -> String {
        if let e = r.error, !e.isEmpty { return "The send did not work: \(plain(e))" }
        let n = r.files.count
        if n == 0 { return "No files came back that this part may write." }
        return count(n, "file", "files") + " came back; Turtle checks them before they join the project."
    }

    /// "1 file it was not allowed to write was left out." (nil when none).
    public static func droppedLine(_ r: RouterResult) -> String? {
        let n = r.dropped.count
        guard r.error == nil, n > 0 else { return nil }
        return count(n, "file", "files") + " it was not allowed to write " + (n == 1 ? "was" : "were") + " left out."
    }

    /// The history line's outcome: "$0.03" or the error.
    public static func historyOutcome(_ a: RouterAsk) -> String {
        guard let r = a.result else { return a.sent == nil ? "not sent" : "sending or stopped" }
        if let e = r.error, !e.isEmpty { return plain(e) }
        return r.usd.map(money) ?? "-"
    }

    /// The badge's words: "1 send waiting for your yes".
    public static func waitingLine(_ n: Int) -> String {
        count(n, "send", "sends") + " waiting for your yes"
    }

    /// Asks not sent yet, newest first (the toolkit's order), then the sent ones.
    public static func waitingAsks(_ asks: [RouterAsk]) -> [RouterAsk] { asks.filter { $0.sent == nil } }
    public static func sentAsks(_ asks: [RouterAsk]) -> [RouterAsk] { asks.filter { $0.sent != nil } }

    /// The key typed in the connect sheet as the one stdin line `router connect` reads.
    public static func keyInput(_ key: String) -> Data {
        Data((key.trimmingCharacters(in: .whitespacesAndNewlines) + "\n").utf8)
    }
}
