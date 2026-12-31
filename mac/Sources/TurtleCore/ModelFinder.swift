import Foundation

/// `organism model finder --json` (0.1.7 M2, core/model/finder.py): every model Turtle can get or has, with our own
/// neutral family badge and whether it fits this Mac; the model in use; the advisor's words (A3); and a suggestion
/// only when it makes the result better (no model, the model in use does not fit, or a measured gain).
public struct ModelFinder: Decodable, Equatable {
    public var machine: Machine?
    public var current: Row?
    public var rows: [Row]
    public var advice: Advice?
    public var suggestion: Suggestion?
    /// 0.1.8-test.4: what the Hugging Face lookup said (e.g. it could not be reached and the kept list is shown)
    public var hubNotes: [String]?
    /// the context Turtle wants for work (32768): a model that runs only below it is listed with why
    public var workContext: Int?
    enum CodingKeys: String, CodingKey {
        case machine, current, rows, advice, suggestion
        case hubNotes = "hub_notes", workContext = "work_context"
    }

    public struct Machine: Decodable, Equatable {
        public var totalMb: Int?
        public var budgetMb: Int?
        public var appleSilicon: Bool?
        enum CodingKeys: String, CodingKey { case totalMb = "total_mb", budgetMb = "budget_mb", appleSilicon = "apple_silicon" }
    }

    /// A coloured tile with the family's initial plus its text name; `logo` names a bundled picture only once the
    /// brand has allowed it (none yet). tone -1 = the neutral badge.
    public struct Badge: Decodable, Equatable {
        public var key: String
        public var label: String
        public var initial: String
        public var tone: Int
        public var logo: String?
        public init(key: String, label: String, initial: String, tone: Int, logo: String? = nil) {
            self.key = key; self.label = label; self.initial = initial; self.tone = tone; self.logo = logo
        }
        public static let neutral = Badge(key: "other", label: "Model", initial: "·", tone: -1)
    }

    public struct Fit: Decodable, Equatable {
        /// fits | tight | wont_fit | unknown
        public var state: String
        public var context: Int?
        public var why: String?
        public init(state: String, context: Int? = nil, why: String? = nil) {
            self.state = state; self.context = context; self.why = why
        }
        public var label: String {
            switch state {
            case "fits": return "Fits this Mac"
            case "tight": return "Tight fit"
            case "wont_fit": return "Won't fit"
            default: return "Fit unknown"
            }
        }
        public var runs: Bool { state != "wont_fit" }
    }

    public struct Row: Decodable, Equatable, Identifiable {
        public var id: String
        public var name: String
        public var badge: Badge
        public var format: String?
        public var quant: String?
        public var sizeGb: Double?
        public var contextMax: Int?
        public var fit: Fit
        public var here: Bool
        public var inUse: Bool
        /// catalog | imported | server
        public var source: String?
        public var experimental: Bool?
        /// false for models Turtle has not tested (imported, found elsewhere): shown as "not tested by Turtle"
        public var tested: Bool?
        public var licence: String?
        public var forWhat: String?
        public var tags: [String]?
        /// the model in use only: the context it runs at, and whether its engine is loaded now
        public var context: Int?
        public var loaded: Bool?
        /// the model in use only: the memory guard's smaller context for now (other apps needed the memory)
        public var contextGuard: ContextGuard?
        /// source "hub" only (a trusted Hugging Face account): the model family, who made the quant, its repo, the
        /// catalog model it matches, and the other sizes of the same model with their fit on this Mac
        public var family: String?
        public var account: String?
        public var repo: String?
        public var catalogId: String?
        public var otherSizes: [OtherSize]?
        enum CodingKeys: String, CodingKey {
            case id, name, badge, format, quant, fit, here, source, experimental, tested, licence, tags, context, loaded
            case family, account, repo
            case sizeGb = "size_gb", contextMax = "context_max", inUse = "in_use", forWhat = "for"
            case catalogId = "catalog_id", otherSizes = "other_sizes", contextGuard = "context_guard"
        }
        public init(id: String, name: String, badge: Badge, format: String? = "gguf", quant: String? = nil,
                    sizeGb: Double? = nil, contextMax: Int? = nil, fit: Fit, here: Bool = false, inUse: Bool = false,
                    source: String? = "catalog", experimental: Bool? = false, tested: Bool? = true,
                    tags: [String]? = [], context: Int? = nil, loaded: Bool? = nil) {
            self.id = id; self.name = name; self.badge = badge; self.format = format; self.quant = quant
            self.sizeGb = sizeGb; self.contextMax = contextMax; self.fit = fit; self.here = here; self.inUse = inUse
            self.source = source; self.experimental = experimental; self.tested = tested; self.tags = tags
            self.context = context; self.loaded = loaded
        }

        /// "2.6 GB · Q4_K_M · 16K": size, compression, and the context it runs at here (or its own maximum).
        public var detail: String {
            var p: [String] = []
            if let s = sizeGb, s > 0 { p.append(String(format: "%.1f GB", s)) }
            if let q = quant, !q.isEmpty { p.append(q) }
            if let c = context ?? fit.context ?? contextMax, c > 0 { p.append("\(c / 1024)K") }
            return p.joined(separator: " · ")
        }
        public var isTested: Bool { tested != false }
        /// Downloaded (or imported) and usable from this Mac: the picker's "On this Mac".
        public var isHere: Bool { here && source != "server" }
        /// "from unsloth · 16.4 GB download": who made it and what it costs to get (models not here yet).
        public var sourceLine: String? {
            var p: [String] = []
            if let pub = account, !pub.isEmpty { p.append("from \(pub)") }
            if !here, let s = sizeGb, s > 0 { p.append(String(format: "%.1f GB download", s)) }
            return p.isEmpty ? nil : p.joined(separator: " · ")
        }
        public var deletable: Bool { here && !inUse && source != "server" }
        /// What the action button says (nil = no button).
        public var actionLabel: String? {
            if inUse { return nil }
            if here { return "Use" }
            return "Download and Use"
        }
    }

    /// Another size of a hub model ("other_sizes"): its own id for `organism model use`, and its fit here.
    public struct OtherSize: Decodable, Equatable, Identifiable {
        public var id: String
        public var quant: String?
        public var sizeGb: Double?
        public var fit: Fit?
        enum CodingKeys: String, CodingKey { case id, quant, fit; case sizeGb = "size_gb" }
        public init(id: String, quant: String? = nil, sizeGb: Double? = nil, fit: Fit? = nil) {
            self.id = id; self.quant = quant; self.sizeGb = sizeGb; self.fit = fit
        }
        public var runs: Bool { fit?.runs ?? false }
        /// "UD-Q8_K_XL · 21.3 GB · 128K", or the reason it can't run here.
        public var label: String {
            var p: [String] = [quant ?? id]
            if let s = sizeGb, s > 0 { p.append(String(format: "%.1f GB", s)) }
            if runs, let c = fit?.context, c > 0 { p.append("\(c / 1024)K") }
            let line = p.joined(separator: " · ")
            if !runs, let why = fit?.why, !why.isEmpty { return line + ": " + why }
            return line
        }
    }

    /// "Runs at 256K context": the context a model will run at on this Mac, shown before it is loaded.
    /// `organism model finder --json` current.context_guard: the memory guard lowered the context for now.
    public struct ContextGuard: Decodable, Equatable {
        public var context: Int
        public var normal: Int?
        public init(context: Int, normal: Int? = nil) { self.context = context; self.normal = normal }
    }

    /// Settings > Model, under the model in use, when the memory guard lowered its context (owner 2026-12-31).
    public static func guardLine(_ g: ContextGuard) -> String {
        let normal = g.normal.map { " (normal on this Mac: \($0 / 1024)K)" } ?? ""
        return "Running at \(g.context / 1024)K context for now\(normal): other apps were using most of the memory. "
            + "It goes back up by itself once memory is free for a while."
    }

    public static func contextLine(_ fit: Fit, inUse: Int? = nil) -> String? {
        if let c = inUse, c > 0 { return "Runs at \(c / 1024)K context" }
        guard let c = fit.context, c > 0 else { return nil }
        return fit.runs ? "Runs at \(c / 1024)K context" : "Would run at only \(c / 1024)K context"
    }

    public struct Advice: Decodable, Equatable {
        /// switch | small_steps | none
        public var advice: String
        public var text: String?
        public var facts: [String]?
        public var command: String?
    }

    public struct Suggestion: Decodable, Equatable {
        /// advisor | no_model | does_not_fit
        public var why: String
        public var id: String?
        public var name: String?
        public var context: Int?
        public var text: String?
        public var command: String?
        public var downloadGb: Double?
        public var here: Bool?
        enum CodingKeys: String, CodingKey {
            case why, id, name, context, text, command, here
            case downloadGb = "download_gb"
        }
        public init(why: String, id: String?, name: String? = nil, context: Int? = nil, text: String? = nil,
                    command: String? = nil, downloadGb: Double? = nil, here: Bool? = nil) {
            self.why = why; self.id = id; self.name = name; self.context = context; self.text = text
            self.command = command; self.downloadGb = downloadGb; self.here = here
        }
        /// The context to start with: the suggestion's own, else the one in its command ("... --context 16384").
        public var startContext: Int? {
            if let c = context { return c }
            guard let cmd = command else { return nil }
            let w = cmd.split(separator: " ").map(String.init)
            if let i = w.firstIndex(of: "--context"), i + 1 < w.count { return Int(w[i + 1]) }
            return nil
        }
        public var buttonLabel: String { here == true ? "Use It" : "Download and Use" }
    }

    public init(machine: Machine? = nil, current: Row? = nil, rows: [Row], advice: Advice? = nil,
                suggestion: Suggestion? = nil, hubNotes: [String]? = nil, workContext: Int? = nil) {
        self.machine = machine; self.current = current; self.rows = rows; self.advice = advice
        self.suggestion = suggestion; self.hubNotes = hubNotes; self.workContext = workContext
    }

    public static func decode(_ data: Data) throws -> ModelFinder { try JSONDecoder().decode(ModelFinder.self, from: data) }

    /// Models on this Mac (Settings > Downloaded models), the one in use first.
    public var downloaded: [Row] { rows.filter { $0.isHere } }

    /// The picker's "Recommended for this Mac": models Turtle can download (catalog and trusted Hugging Face
    /// accounts), split into those that run here and those that don't (shown only on request, with why).
    public static func toGet(_ rows: [Row]) -> (runs: [Row], wontRun: [Row]) {
        let get = rows.filter { !$0.here && $0.source != "server" && $0.source != "imported" }
        return (get.filter { $0.fit.runs }, get.filter { !$0.fit.runs })
    }

    /// The finder's list after the search box and the filters (done here, so typing needs no toolkit call).
    public static func filter(_ rows: [Row], search: String, fitsOnly: Bool, tag: String?) -> [Row] {
        let q = search.trimmingCharacters(in: .whitespacesAndNewlines).lowercased()
        return rows.filter { r in
            if !q.isEmpty {
                let hay = [r.name, r.id, r.badge.label, r.quant ?? "", r.forWhat ?? "", r.account ?? ""].joined(separator: " ").lowercased()
                if !hay.contains(q) { return false }
            }
            if fitsOnly && !(r.fit.state == "fits" || r.fit.state == "tight") { return false }
            if let t = tag, !(r.tags ?? []).contains(t) { return false }
            return true
        }
    }

    public struct Group: Identifiable, Equatable {
        public var label: String
        public var rows: [Row]
        public var id: String { label }
    }

    /// Rows grouped by family, in the order they came (the toolkit sorts: in use, here, then by family).
    public static func groups(_ rows: [Row]) -> [Group] {
        var order: [String] = []
        var by: [String: [Row]] = [:]
        for r in rows {
            if by[r.badge.label] == nil { order.append(r.badge.label) }
            by[r.badge.label, default: []].append(r)
        }
        return order.map { Group(label: $0, rows: by[$0] ?? []) }
    }
}

/// `organism model delete <id> [--yes] --json`: what deleting would free (or why not), and what it did.
public struct DeletePlan: Decodable, Equatable {
    public var ok: Bool
    /// delete | forget | nil (refused)
    public var action: String?
    public var id: String
    public var name: String?
    public var path: String?
    public var bytes: Int64?
    public var why: String?
    public var done: Bool?
    public var freedBytes: Int64?
    /// e.g. another Turtle setup on this Mac chose this model (it would download it again)
    public var warning: String?
    enum CodingKeys: String, CodingKey { case ok, action, id, name, path, bytes, why, done, warning; case freedBytes = "freed_bytes" }
    public init(ok: Bool, action: String?, id: String, name: String? = nil, bytes: Int64? = 0, why: String? = nil) {
        self.ok = ok; self.action = action; self.id = id; self.name = name; self.bytes = bytes; self.why = why
    }
    /// The confirm sheet's sentence.
    public var sentence: String {
        let n = name ?? id
        if !ok { return "\(n) can't be deleted: \(why ?? "Turtle refused")." }
        if action == "forget" { return "Turtle forgets \(n). Your file stays where it is." }
        let s = String(format: "Delete %@ from this Mac? This frees %.1f GB. You can download it again later.", n,
                       Double(bytes ?? 0) / 1_073_741_824)
        if let w = warning, !w.isEmpty { return s + " Note: " + w + "." }
        return s
    }
    public var confirmLabel: String { action == "forget" ? "Forget" : "Delete" }
}

/// `organism model unload --json`.
public struct UnloadReply: Decodable, Equatable {
    public var ok: Bool
    public var stopped: [Int]?
    public var freedMb: Int?
    public var why: String?
    enum CodingKeys: String, CodingKey { case ok, stopped, why; case freedMb = "freed_mb" }
    public var sentence: String {
        if !(stopped ?? []).isEmpty {
            return "Unloaded. \(freedMb ?? 0) MB went back to your apps; the next task loads the model again."
        }
        return ok ? "No model is loaded right now." : "Not unloaded: \(why ?? "the model did not stop")."
    }
}

/// `organism model context reset --json` (Settings > Model > Reset to normal).
public struct ContextResetReply: Decodable, Equatable {
    public var ok: Bool
    public var changed: Bool?
    public var normal: Int?
    public var why: String?
    public var sentence: String {
        if ok && changed == true {
            return "Reset. The model goes back to \((normal ?? 0) / 1024)K context when it next starts (before the next task)."
        }
        if ok { return "The context is already normal." }
        return "Not reset: \(why ?? "the context could not be reset")."
    }
}

/// Which toolkit verb each Settings > Model control runs (tested: one control, one verb).
public enum ModelCommands {
    public static let finder = ["model", "finder", "--json"]
    public static let unload = ["model", "unload", "--json"]
    public static let contextReset = ["model", "context", "reset", "--json"]
    public static func deletePlan(_ id: String) -> [String] { ["model", "delete", id, "--json"] }
    public static func delete(_ id: String) -> [String] { ["model", "delete", id, "--yes", "--json"] }
    /// Use (downloading first when needed). A context is passed only when the advisor or the fit rule named one.
    public static func use(_ id: String, context: Int? = nil) -> [String] {
        ["model", "use", id] + (context.map { ["--context", String($0)] } ?? [])
    }
}
