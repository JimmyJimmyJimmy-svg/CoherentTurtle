import AppKit
import SwiftUI
import TurtleCore

// 0.1.8-test.1 (owner 2026-12-21): "People can use their existing subscriptions/keys for the hardest tasks if they want
// to, while free users get as much power and value as possible." Local stays the default. Settings > Frontier models
// connects a provider with the person's own API key (kept in the Keychain by this app, KeyStore; 0.1.8-test.6) and
// sets the spend caps; prices are read from the providers by the toolkit and shown read-only (owner 2026-12-23: nobody types a price); the
// ask window shows exactly what one send would take out of this Mac and sends it only on their yes (one
// yes = one send). Every button runs one toolkit command (`organism router ... --json`, core/router/router.py;
// RouterCommands in TurtleCore); every rule and refusal is the toolkit's, shown in its own words.

/// The frontier-model settings and the asks, read from the toolkit. Views built from other files: nothing private.
@MainActor
final class RouterModel: ObservableObject {
    @Published var status: RouterStatus?
    @Published var asks: [RouterAsk]?
    /// Settings: the last refusal, in the toolkit's words
    @Published var note: String?
    /// the ask window: the last refusal (an ask that changed, a send refused before it left)
    @Published var askNote: String?
    @Published var busy = false
    /// the job being sent now (a send can take minutes)
    @Published var sending: String?
    /// the ask the window shows (nil = the newest one waiting); kept after a send so its result shows
    @Published var shownJob: String?
    var preview = false
    private var reading = false
    /// keys kept by builds before 0.1.8-test.6 were looked at in this run of the app (adoptLegacyKeys)
    private var legacyDone = false
    private var legacyRunning = false
    static let allProviders = ["openrouter", "openai", "anthropic", "google"]

    static func call<T: Decodable>(_ t: Toolkit, _ args: [String], as: T.Type, timeout: TimeInterval = 60,
                                   input: Data? = nil) async -> (T?, String?) {
        let r = await t.run(args, timeout: timeout, input: input)
        return Router.reply(r, as: T.self)
    }

    /// `router status`. quiet (the app's poll): a failed read changes nothing on screen, and a read already on its way
    /// is not doubled.
    @discardableResult
    func load(_ t: Toolkit, quiet: Bool = false) async -> RouterStatus? {
        guard !preview else { return status }
        if quiet && reading { return status }
        reading = true
        defer { reading = false }
        await adoptLegacyKeys(t)
        let (s, e) = await RouterModel.call(t, RouterCommands.status, as: RouterStatus.self)
        if let s = s {
            if s != status { status = s }
        } else if !quiet, let e = e {
            note = "Frontier model settings couldn't be read: \(e)"
        }
        return status
    }

    func loadAsks(_ t: Toolkit) async {
        guard !preview else { return }
        let (l, e) = await RouterModel.call(t, RouterCommands.asks, as: RouterAskList.self)
        if let l = l {
            if l.asks != asks { asks = l.asks }
        } else if let e = e {
            askNote = e
        }
    }

    /// One change: nil when it worked, else the toolkit's sentence (also kept in `note`).
    private func change<T: Decodable>(_ t: Toolkit, _ args: [String], as: T.Type, input: Data? = nil,
                                      timeout: TimeInterval = 60) async -> String? {
        guard !preview else { return nil }
        busy = true
        defer { busy = false }
        let (_, e) = await RouterModel.call(t, args, as: T.self, timeout: timeout, input: input)
        note = e
        await load(t)
        await loadAsks(t)          // an open ask window shows the new caps, price or connection at once
        return e
    }

    /// The key goes to the toolkit on stdin only (never in the arguments, never logged). The toolkit checks it by
    /// reading the provider's model list (and prices) before keeping it, so this can take a while.
    /// 0.1.8-test.6: the key is kept by this app (KeyStore: its own Keychain item) only after the toolkit says the
    /// provider accepted it; if the Keychain does not keep it, the connection is undone at once.
    func connect(_ t: Toolkit, provider: String, key: String) async -> String? {
        guard !preview else { return nil }
        await adoptLegacyKeys(t)
        if let e = await change(t, RouterCommands.connect(provider), as: RouterConnected.self,
                                input: Router.keyInput(key), timeout: RouterCommands.pricesTimeout) {
            return e
        }
        guard KeyStore.put(provider, key) else {
            _ = await change(t, RouterCommands.revoke(provider), as: RouterRevoked.self)
            let e = "The key works, but your Mac's Keychain did not keep it, so nothing was connected. Try again."
            note = e
            return e
        }
        return nil
    }

    /// The kill switch: this app's key item goes first (a send already running keeps only what it was given), then the
    /// toolkit refuses new sends and stops one in progress.
    func revoke(_ t: Toolkit, provider: String) async {
        guard !preview else { return }
        KeyStore.delete(provider)
        _ = await change(t, RouterCommands.revoke(provider), as: RouterRevoked.self)
        await loadAsks(t)
    }

    /// Keys connected with builds before 0.1.8-test.6 were /usr/bin/security items (readable by any program of the
    /// user's without asking). Once per run of the app: the toolkit hands them over, this app keeps each as its own
    /// item, and only when every one is kept are the old items deleted. A failure leaves the old items in place and is
    /// tried again on the next run.
    func adoptLegacyKeys(_ t: Toolkit) async {
        guard !preview, !legacyDone, !legacyRunning else { return }
        legacyRunning = true
        defer { legacyRunning = false }
        legacyDone = true          // one try per run of the app (never a Keychain read on every poll)
        let (k, e) = await RouterModel.call(t, RouterCommands.legacyKeys, as: RouterLegacyKeys.self)
        guard e == nil, let keys = k?.keys, !keys.isEmpty else { return }
        var kept = true
        for (p, v) in keys {
            switch KeyStore.has(p) {
            case .some(true): continue                 // a key this app already keeps is newer: it stays
            case .some(false): if !KeyStore.put(p, v) { kept = false }
            case .none: kept = false                   // macOS did not answer: keep the old item, try next run
            }
        }
        if kept {
            _ = await RouterModel.call(t, RouterCommands.forgetLegacyKeys, as: RouterLegacyForgotten.self)
        }
    }

    /// The stdin line with the keys for these providers (this app's items).
    private func keys(_ providers: [String]) -> Data { KeyStore.input(providers) }

    func setCaps(_ t: Toolkit, job: Double?, week: Double?) async -> String? {
        await change(t, RouterCommands.cap(job: job, week: week), as: RouterCaps.self)
    }

    /// Read prices again from the providers. ifOlder (the settings view opening): only lists over a day old, quietly
    /// (no busy state; a provider that could not be read shows its own line). Otherwise: Check Prices Now.
    func checkPrices(_ t: Toolkit, ifOlder: Bool = false) async {
        guard !preview else { return }
        await adoptLegacyKeys(t)
        // only the connected providers' items are read (each read of an item may show a macOS prompt)
        let connected = status?.providers.filter { $0.connected }.map { $0.id } ?? RouterModel.allProviders
        let input = keys(connected)
        if ifOlder {
            let (_, e) = await RouterModel.call(t, RouterCommands.pricesRefresh(ifOlder: true),
                                                as: RouterPricesChecked.self, timeout: RouterCommands.pricesTimeout,
                                                input: input)
            if let e = e { note = e }
            await load(t, quiet: true)
            return
        }
        busy = true
        defer { busy = false }
        let (_, e) = await RouterModel.call(t, RouterCommands.pricesRefresh(), as: RouterPricesChecked.self,
                                            timeout: RouterCommands.pricesTimeout, input: input)
        note = e
        await load(t)
        await loadAsks(t)
    }

    func forget(_ t: Toolkit, root: String, provider: String) async {
        _ = await change(t, RouterCommands.forget(root: root, provider: provider), as: RouterForgot.self)
    }

    /// Send: the yes to exactly the ask that was shown (its ask_sha), then the one send. If anything changed since it
    /// was shown, the toolkit refuses the yes and the window shows the ask again as it is now.
    func send(_ t: Toolkit, _ a: RouterAsk, remember: Bool) async {
        guard !preview, sending == nil else { return }
        askNote = nil
        shownJob = a.job
        sending = a.job
        defer { sending = nil }
        let (_, e) = await RouterModel.call(t, RouterCommands.agree(a.job, askSha: a.askSha, remember: remember),
                                            as: RouterAsk.self)
        if let e = e {
            askNote = e
            await loadAsks(t)
            await load(t, quiet: true)
            return
        }
        await adoptLegacyKeys(t)
        let (_, se) = await RouterModel.call(t, RouterCommands.send(a.job), as: RouterResult.self,
                                             timeout: RouterCommands.sendTimeout, input: keys([a.provider]))
        await loadAsks(t)
        await load(t, quiet: true)
        // the outcome is kept on the ask (result.files or result.error); a send refused before it left has none
        if let se = se, asks?.first(where: { $0.job == a.job })?.result == nil { askNote = se }
    }

    func cancelAsk(_ t: Toolkit, _ job: String) async {
        guard !preview else { return }
        busy = true
        defer { busy = false }
        let (_, e) = await RouterModel.call(t, RouterCommands.cancel(job), as: RouterCancelled.self)
        askNote = e
        if shownJob == job { shownJob = nil }
        await loadAsks(t)
        await load(t, quiet: true)
    }
}

// MARK: - Settings > Frontier models

struct FrontierModelsSection: View {
    @EnvironmentObject var m: AppModel
    var body: some View { FrontierModelsBody(rm: m.router) }
}

struct FrontierModelsBody: View {
    @EnvironmentObject var m: AppModel
    @ObservedObject var rm: RouterModel
    @State var jobText = ""
    @State var weekText = ""
    @State var capsFilled = false
    @State var capsSaved: String?
    @State var connecting: RouterProvider?
    @State var revoking: RouterProvider?

    static let intro = "Optional. Turtle works locally. Connect a provider only if you want to send a hard part of a "
        + "job to a bigger model, paid from your own account. Nothing is sent without your yes for each send."

    var body: some View {
        Section("Frontier models") {
            Text(FrontierModelsBody.intro).font(.callout).fixedSize(horizontal: false, vertical: true)
            waiting
            providers
            notOffered
            caps
            prices
            remembered
            if let n = rm.note {
                Text(n).font(.caption).foregroundColor(.red).fixedSize(horizontal: false, vertical: true)
            }
        }
        .task {
            await rm.load(m.toolkit)
            fillCaps()
            await rm.checkPrices(m.toolkit, ifOlder: true)       // prices over a day old are read again
        }
        .onChangeOf(rm.status) { _ in fillCaps() }
        .sheet(item: $connecting) { p in
            RouterConnectSheet(rm: rm, provider: p) { connecting = nil }.environmentObject(m)
        }
        .confirmationDialog(revokeTitle,
                            isPresented: Binding(get: { revoking != nil }, set: { if !$0 { revoking = nil } }),
                            presenting: revoking) { p in
            Button("Revoke", role: .destructive) {
                Task { await rm.revoke(m.toolkit, provider: p.id) }
            }
        } message: { _ in
            Text("Deletes the key from your Keychain and stops a send in progress.")
        }
    }

    var revokeTitle: String { "Revoke " + (revoking?.name ?? "this provider") + "?" }

    /// The caps typed so far are never overwritten by the poll: filled once, from the first status read.
    func fillCaps() {
        guard !capsFilled, let c = rm.status?.caps else { return }
        capsFilled = true
        if jobText.isEmpty, let j = c.jobUsd { jobText = RouterCommands.number(j) }
        if weekText.isEmpty, let w = c.weekUsd { weekText = RouterCommands.number(w) }
    }

    @ViewBuilder var waiting: some View {
        if let n = rm.status?.waiting, n > 0 {
            HStack {
                Label(Router.waitingLine(n), systemImage: "paperplane.fill").font(.callout)
                Spacer()
                Button("Look...") { m.windows.showAsks() }.controlSize(.small)
            }
        }
    }

    @ViewBuilder var providers: some View {
        if let s = rm.status {
            ForEach(s.providers) { p in providerRow(p) }
        } else if rm.note == nil {
            HStack(spacing: 6) {
                ProgressView().controlSize(.small)
                Text("Reading...").font(.callout).foregroundColor(.secondary)
            }
        }
    }

    static func connectedLine(_ p: RouterProvider) -> String {
        guard p.connected else { return "Not connected" }
        guard let when = Mesh.when(p.since) else { return "Connected" }
        return "Connected since " + when
    }

    func providerRow(_ p: RouterProvider) -> some View {
        HStack(alignment: .center) {
            VStack(alignment: .leading, spacing: 1) {
                Text(verbatim: p.name).font(.callout)
                Text(FrontierModelsBody.connectedLine(p)).font(.caption)
                    .foregroundColor(p.connected ? .green : .secondary)
            }
            Spacer()
            if p.connected {
                Button("Revoke...") { revoking = p }.controlSize(.small).disabled(rm.busy)
            } else {
                Button("Connect...") { connecting = p }.controlSize(.small).disabled(rm.busy)
            }
        }
    }

    @ViewBuilder var notOffered: some View {
        let rows = rm.status.map(Router.notOfferedRows) ?? []
        if !rows.isEmpty {
            VStack(alignment: .leading, spacing: 2) {
                Text("Not offered").font(.caption.weight(.semibold)).foregroundColor(.secondary)
                ForEach(rows) { r in
                    Text(verbatim: r.name + ": " + r.why).font(.caption).foregroundColor(.secondary)
                        .fixedSize(horizontal: false, vertical: true)
                }
            }
        }
    }

    var capsProblem: String? {
        let j = jobText.trimmingCharacters(in: .whitespaces), w = weekText.trimmingCharacters(in: .whitespaces)
        if (!j.isEmpty && Router.parseUSD(j) == nil) || (!w.isEmpty && Router.parseUSD(w) == nil) {
            return "Type an amount in US dollars, like 0.50."
        }
        return nil
    }

    @ViewBuilder var caps: some View {
        TextField("Most per job (USD)", text: $jobText)
        TextField("Most per week (USD)", text: $weekText)
        HStack {
            capsLines
            Spacer()
            Button("Save") { Task { await saveCaps() } }
                .controlSize(.small)
                .disabled(rm.busy || capsProblem != nil
                          || (jobText.trimmingCharacters(in: .whitespaces).isEmpty
                              && weekText.trimmingCharacters(in: .whitespaces).isEmpty))
        }
    }

    @ViewBuilder var capsLines: some View {
        VStack(alignment: .leading, spacing: 2) {
            if let p = capsProblem {
                Text(p).font(.caption).foregroundColor(.red)
            } else if let s = capsSaved {
                Text(s).font(.caption).foregroundColor(.secondary)
            }
            if let s = rm.status {
                if !s.caps.complete {
                    Text("Set both caps before anything can be sent.").font(.caption).foregroundColor(.orange)
                }
                if let l = Router.spentLine(s) {
                    Text(l).font(.caption).foregroundColor(.secondary)
                }
                if s.spent.damaged {
                    Label("The spending record has a line Turtle can't read: nothing is sent until it is fixed.",
                          systemImage: "exclamationmark.triangle.fill")
                        .font(.caption).foregroundColor(.red).fixedSize(horizontal: false, vertical: true)
                }
            }
        }
    }

    func saveCaps() async {
        let j = jobText.trimmingCharacters(in: .whitespaces), w = weekText.trimmingCharacters(in: .whitespaces)
        let job = j.isEmpty ? nil : Router.parseUSD(j)
        let week = w.isEmpty ? nil : Router.parseUSD(w)
        if job == nil && week == nil { return }
        capsSaved = nil
        if await rm.setCaps(m.toolkit, job: job, week: week) == nil { capsSaved = "Caps saved." }
    }

    @ViewBuilder var prices: some View {
        let sources = rm.status.map(Router.priceSourceRows) ?? []
        let rows = rm.status.map(Router.priceRows) ?? []
        VStack(alignment: .leading, spacing: 4) {
            Text("Prices").font(.caption.weight(.semibold)).foregroundColor(.secondary)
            Text("Turtle reads each model's price when you connect a provider and checks again every day. Where a "
                 + "provider does not give prices to apps, Turtle uses the prices listed with this version of the app.")
                .font(.caption).foregroundColor(.secondary).fixedSize(horizontal: false, vertical: true)
            ForEach(sources) { r in sourceRow(r) }
            ForEach(rows) { r in priceRow(r) }
            HStack {
                Spacer()
                Button("Check Prices Now") { Task { await rm.checkPrices(m.toolkit) } }
                    .controlSize(.small).disabled(rm.busy || sources.isEmpty)
            }
        }
    }

    func sourceRow(_ r: RouterPriceSourceRow) -> some View {
        let name = rm.status?.providerName(r.provider) ?? r.provider
        return VStack(alignment: .leading, spacing: 1) {
            Text(verbatim: name).font(.callout)
            Text(verbatim: Router.sourceLine(r.source, providerName: name)).font(.caption).foregroundColor(.secondary)
                .fixedSize(horizontal: false, vertical: true)
            if let e = r.source.error, !e.isEmpty {
                Text(verbatim: "The last check did not work: " + Router.plain(e)).font(.caption).foregroundColor(.orange)
                    .fixedSize(horizontal: false, vertical: true)
            }
        }
    }

    /// A model in an ask or a remembered list: its price, read-only, and where it comes from.
    func priceRow(_ r: RouterPriceRow) -> some View {
        let name = rm.status?.providerName(r.provider) ?? r.provider
        return VStack(alignment: .leading, spacing: 1) {
            Text(verbatim: name + " · " + r.model).font(.callout).lineLimit(1).truncationMode(.middle)
            Text(verbatim: Router.priceLine(r.price)).font(.caption).foregroundColor(.secondary)
                .fixedSize(horizontal: false, vertical: true)
            if let src = Router.priceSourceLine(r.price, providerName: name) {
                Text(verbatim: src).font(.caption).foregroundColor(.secondary)
            }
            if let next = Router.nextChangeLine(r.price) {
                Text(verbatim: next).font(.caption).foregroundColor(.secondary)
            }
        }
    }

    @ViewBuilder var remembered: some View {
        let rows = rm.status.map(Router.standingRows) ?? []
        if !rows.isEmpty {
            VStack(alignment: .leading, spacing: 4) {
                Text("Remembered lists").font(.caption.weight(.semibold)).foregroundColor(.secondary)
                Text("The same files, brief and model to the same place count as agreed. Forget a list to be asked again.")
                    .font(.caption).foregroundColor(.secondary).fixedSize(horizontal: false, vertical: true)
                ForEach(rows) { r in
                    HStack(alignment: .center) {
                        VStack(alignment: .leading, spacing: 1) {
                            Text(verbatim: Migration.tilde(URL(fileURLWithPath: r.root))).font(.callout)
                                .lineLimit(1).truncationMode(.middle).help(r.root)
                            Text(verbatim: Router.standingLine(r, providerName: rm.status?.providerName(r.provider)
                                                                   ?? r.provider))
                                .font(.caption).foregroundColor(.secondary)
                        }
                        Spacer()
                        Button("Forget") { Task { await rm.forget(m.toolkit, root: r.root, provider: r.provider) } }
                            .controlSize(.small).disabled(rm.busy)
                    }
                }
            }
        }
    }
}

// MARK: - Connect... (the key goes to the toolkit on stdin, then is cleared here)

struct RouterConnectSheet: View {
    @EnvironmentObject var m: AppModel
    @ObservedObject var rm: RouterModel
    let provider: RouterProvider
    let close: () -> Void
    @State var key = ""
    @State var problem: String?
    @State var working = false

    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            Text("Connect \(provider.name)").font(.headline)
            SecureField("API key", text: $key).textFieldStyle(.roundedBorder)
            Text("Stored in your Mac's Keychain. Billed to your own account with \(provider.name).")
                .font(.caption).foregroundColor(.secondary).fixedSize(horizontal: false, vertical: true)
            Text("Nothing is sent until you set both spend caps and say yes to a send.")
                .font(.caption).foregroundColor(.secondary).fixedSize(horizontal: false, vertical: true)
            if let p = problem {
                Text(p).font(.caption).foregroundColor(.red).fixedSize(horizontal: false, vertical: true)
            }
            HStack {
                if working { ProgressView().controlSize(.small) }
                Spacer()
                Button("Cancel") {
                    key = ""
                    close()
                }
                .keyboardShortcut(.cancelAction)
                Button("Connect") { connect() }
                    .keyboardShortcut(.defaultAction)
                    .disabled(working || key.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty)
            }
        }
        .padding(20).frame(width: 420)
        .onDisappear { key = "" }
    }

    func connect() {
        let typed = key
        key = ""                       // not kept on screen while the toolkit stores it
        problem = nil
        working = true
        Task {
            let e = await rm.connect(m.toolkit, provider: provider.id, key: typed)
            working = false
            if let e = e { problem = e + (e.hasSuffix(".") ? "" : ".") + " Type the key again." } else { close() }
        }
    }
}

// MARK: - the ask window: "Send to <provider>?"

struct RouterAsksWindow: View {
    @EnvironmentObject var m: AppModel
    var body: some View {
        RouterAsksList(rm: m.router) {
            m.router.shownJob = nil
            m.windows.closeAsks()
        }
    }
}

struct RouterAsksList: View {
    @EnvironmentObject var m: AppModel
    @ObservedObject var rm: RouterModel
    let close: () -> Void

    var all: [RouterAsk] { rm.asks ?? [] }

    var current: RouterAsk? {
        if let j = rm.shownJob, let a = all.first(where: { $0.job == j }) { return a }
        return Router.waitingAsks(all).first
    }

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 18) {
                if let a = current {
                    RouterAskView(rm: rm, ask: a, close: close).id(a.job + a.askSha)
                } else if rm.asks == nil {
                    HStack(spacing: 6) {
                        ProgressView().controlSize(.small)
                        Text("Reading...").font(.callout).foregroundColor(.secondary)
                    }
                } else {
                    Text("Nothing is waiting for your yes.").font(.callout).foregroundColor(.secondary)
                    if let n = rm.askNote {
                        Text(n).font(.caption).foregroundColor(.red).fixedSize(horizontal: false, vertical: true)
                    }
                }
                others
                history
            }
            .padding(20)
            .frame(maxWidth: .infinity, alignment: .leading)
        }
        .frame(width: 580, height: 700)
        .task { await rm.loadAsks(m.toolkit) }
        .onChangeOf(m.routerWaiting) { _ in Task { await rm.loadAsks(m.toolkit) } }
    }

    @ViewBuilder var others: some View {
        let rest = Router.waitingAsks(all).filter { $0.job != current?.job }
        if !rest.isEmpty {
            VStack(alignment: .leading, spacing: 6) {
                Divider()
                Text("Also waiting").font(.caption.weight(.semibold)).foregroundColor(.secondary)
                ForEach(rest) { a in
                    HStack {
                        Text(verbatim: a.providerName + " · " + a.model + " · " + Migration.tilde(URL(fileURLWithPath: a.root)))
                            .font(.caption).lineLimit(1).truncationMode(.middle)
                        Spacer()
                        Button("Look") { rm.askNote = nil; rm.shownJob = a.job }.controlSize(.small)
                            .disabled(rm.sending != nil)
                    }
                }
            }
        }
    }

    @ViewBuilder var history: some View {
        let sent = Router.sentAsks(all).filter { $0.job != current?.job }
        if !sent.isEmpty {
            VStack(alignment: .leading, spacing: 6) {
                Divider()
                Text("Sent before").font(.caption.weight(.semibold)).foregroundColor(.secondary)
                ForEach(sent) { a in
                    HStack {
                        Text(verbatim: RouterAsksList.historyLine(a)).font(.caption).foregroundColor(.secondary)
                            .lineLimit(2)
                        Spacer()
                        Button("Look") { rm.askNote = nil; rm.shownJob = a.job }.controlSize(.small)
                            .disabled(rm.sending != nil)
                    }
                }
            }
        }
    }

    static func historyLine(_ a: RouterAsk) -> String {
        let when = Mesh.when(a.sent) ?? "-"
        return a.providerName + " · " + a.model + " · " + when + " · " + Router.historyOutcome(a)
    }
}

/// One ask, everything visible at once (privacy rule R1: no disclosure triangles): where it goes, the folder, the
/// brief, the exact files, what is left out and why, what may come back, the most it can cost against what is left
/// under the caps, and the reason a send would be refused now.
struct RouterAskView: View {
    @EnvironmentObject var m: AppModel
    @ObservedObject var rm: RouterModel
    let ask: RouterAsk
    var close: () -> Void = {}
    @State var remember = false

    var sendingThis: Bool { rm.sending == ask.job }

    var body: some View {
        VStack(alignment: .leading, spacing: 14) {
            Text("Send to \(ask.providerName)?").font(.title2).bold()
            facts
            brief
            files
            leftOut
            owns
            if ask.sent == nil {
                cost
                decide
            } else {
                outcome
            }
            if let n = rm.askNote {
                Text(n).font(.callout).foregroundColor(.red).fixedSize(horizontal: false, vertical: true)
            }
        }
    }

    func fact(_ label: String, _ value: String) -> some View {
        HStack(alignment: .firstTextBaseline, spacing: 8) {
            Text(label).font(.callout.weight(.semibold)).frame(width: 64, alignment: .leading)
            Text(verbatim: value).font(.callout).textSelection(.enabled).fixedSize(horizontal: false, vertical: true)
        }
    }

    var facts: some View {
        VStack(alignment: .leading, spacing: 4) {
            fact("Where", ask.providerName + " · " + ask.model)
            fact("Folder", Migration.tilde(URL(fileURLWithPath: ask.root)))
            if ask.byRememberedList && ask.sent == nil {
                Text("You agreed to this exact list before (remembered for this project). Press Send to send it.")
                    .font(.caption).foregroundColor(.secondary).fixedSize(horizontal: false, vertical: true)
            }
        }
    }

    var brief: some View {
        VStack(alignment: .leading, spacing: 4) {
            Text("What it is asked to do").font(.callout.weight(.semibold))
            ScrollView {
                Text(verbatim: ask.brief).font(.system(.callout, design: .monospaced)).textSelection(.enabled)
                    .frame(maxWidth: .infinity, alignment: .leading).padding(8)
            }
            .frame(minHeight: 60, maxHeight: 160)
            .background(RoundedRectangle(cornerRadius: 6).fill(Color.primary.opacity(0.05)))
        }
    }

    var files: some View {
        VStack(alignment: .leading, spacing: 3) {
            Text("Files that leave this Mac: " + Router.filesLine(ask)).font(.callout.weight(.semibold))
            if ask.files.isEmpty {
                Text("No files, only the text above.").font(.caption).foregroundColor(.secondary)
            }
            ForEach(ask.files) { f in
                HStack {
                    Text(verbatim: f.path).font(.system(.caption, design: .monospaced)).textSelection(.enabled)
                    Spacer()
                    Text(Router.size(f.bytes)).font(.caption).foregroundColor(.secondary)
                }
            }
        }
    }

    @ViewBuilder var leftOut: some View {
        if !ask.leftOut.isEmpty {
            VStack(alignment: .leading, spacing: 3) {
                Text("Left out (not sent)").font(.callout.weight(.semibold))
                ForEach(ask.leftOut) { l in
                    HStack(alignment: .firstTextBaseline) {
                        Text(verbatim: l.path).font(.system(.caption, design: .monospaced))
                        Text(verbatim: Router.plain(l.why)).font(.caption).foregroundColor(.secondary)
                            .fixedSize(horizontal: false, vertical: true)
                    }
                }
            }
        }
    }

    var owns: some View {
        VStack(alignment: .leading, spacing: 3) {
            Text("What may come back").font(.callout.weight(.semibold))
            ForEach(ask.owns, id: \.self) { o in
                Text(verbatim: o).font(.system(.caption, design: .monospaced))
            }
            Text("Only these files are taken from the answer, and Turtle checks them before they join the project.")
                .font(.caption).foregroundColor(.secondary).fixedSize(horizontal: false, vertical: true)
        }
    }

    @ViewBuilder var cost: some View {
        if let live = ask.live {
            VStack(alignment: .leading, spacing: 2) {
                Text(Router.mostLine(live)).font(.callout.weight(.semibold))
                Text(Router.leftLine(live)).font(.callout).foregroundColor(.secondary)
                if let p = live.price {
                    Text(verbatim: Router.priceLine(p)).font(.caption).foregroundColor(.secondary)
                        .fixedSize(horizontal: false, vertical: true)
                    if let src = Router.priceSourceLine(p, providerName: ask.providerName) {
                        Text(verbatim: src).font(.caption).foregroundColor(.secondary)
                    }
                }
            }
        }
        if let b = Router.blockedLine(ask) {
            Label(b, systemImage: "exclamationmark.octagon.fill")
                .font(.callout).foregroundColor(.red).fixedSize(horizontal: false, vertical: true)
        }
    }

    var decide: some View {
        VStack(alignment: .leading, spacing: 10) {
            Toggle("Remember this list for this project", isOn: $remember)
                .toggleStyle(.checkbox).disabled(sendingThis)
            if sendingThis {
                HStack(spacing: 6) {
                    ProgressView().controlSize(.small)
                    Text("Sending... (you can revoke in Settings)").font(.callout).foregroundColor(.secondary)
                }
            }
            HStack {
                Button("Cancel Ask", role: .destructive) { Task { await rm.cancelAsk(m.toolkit, ask.job) } }
                    .disabled(sendingThis || rm.busy)
                    .help("Drop this ask. Nothing is sent.")
                Spacer()
                Button("Not Now") { close() }.keyboardShortcut(.cancelAction)
                Button("Send") { Task { await rm.send(m.toolkit, ask, remember: remember) } }
                    .disabled(!Router.canSend(ask) || rm.sending != nil)
            }
        }
    }

    @ViewBuilder var outcome: some View {
        if let r = ask.result {
            VStack(alignment: .leading, spacing: 6) {
                Label(Router.resultLine(r), systemImage: r.error == nil ? "checkmark.circle.fill" : "xmark.octagon.fill")
                    .font(.callout).foregroundColor(r.error == nil ? .green : .red)
                    .fixedSize(horizontal: false, vertical: true)
                if let d = Router.droppedLine(r) {
                    Text(d).font(.caption).foregroundColor(.secondary)
                }
                if r.error == nil, let u = r.usd {
                    Text("Cost: " + Router.money(u)).font(.caption).foregroundColor(.secondary)
                }
                HStack {
                    if r.error == nil, let st = r.staged, !st.isEmpty {
                        Button("Show in Finder") { m.reveal(path: st) }
                    }
                    Spacer()
                    Button("Close") { close() }.keyboardShortcut(.defaultAction)
                }
            }
        } else if sendingThis {
            HStack(spacing: 6) {
                ProgressView().controlSize(.small)
                Text("Sending... (you can revoke in Settings)").font(.callout).foregroundColor(.secondary)
            }
        } else {
            Text("This was sent, but no answer was kept (the send may have been stopped).")
                .font(.callout).foregroundColor(.secondary).fixedSize(horizontal: false, vertical: true)
        }
    }
}

// MARK: - the main window's line when something waits for a yes

struct RouterWaitingButton: View {
    @EnvironmentObject var m: AppModel
    var body: some View {
        Button { m.windows.showAsks() } label: {
            Label(Router.waitingLine(m.routerWaiting), systemImage: "paperplane.fill").font(.callout)
        }
        .buttonStyle(.borderless)
        .help("A part of a job could go to a bigger model you connected. See exactly what would leave, then say yes "
              + "or not now.")
    }
}

// MARK: - sample data for the CI screenshots (Checks.swift); never shown to a person

enum RouterSamples {
    static func status(_ s: String) -> RouterStatus? { try? RouterStatus.decode(Data(s.utf8)) }
    static func ask(_ s: String) -> RouterAsk? { try? RouterAsk.decode(Data(s.utf8)) }

    static let settings = status(#"""
    {"providers":[{"id":"openrouter","name":"OpenRouter","connected":true,"since":"2026-12-21T18:40:00Z"},
                  {"id":"openai","name":"OpenAI (API key)","connected":false,"since":null},
                  {"id":"anthropic","name":"Anthropic (API key)","connected":false,"since":null},
                  {"id":"google","name":"Google AI Studio (API key)","connected":false,"since":null}],
     "not_offered":{"claude subscription":"Anthropic does not allow other apps to use Claude plan sign-ins",
                    "gemini subscription":"Google does not allow other apps to use Gemini app sign-ins"},
     "caps":{"job_usd":0.4,"week_usd":2.4},"spent":{"week_usd":0.0312,"job_usd":0.0,"damaged":false},
     "prices":{"openrouter/anthropic/claude-sonnet-4.5":{"in":2.75,"out":13.75,"long":[],"source":"api",
                                                         "checked_at":"2026-12-23T09:12:00Z"}},
     "price_sources":{"openrouter":{"source":"api","checked_at":"2026-12-23T09:12:00Z","models":488,"priced":479,
                                    "error":null}},
     "standing":{"/Users/you/Projects/snake|openrouter":{"ask_sha":"0a8e2eaefc187ec5a8fc1a0e","list_id":"34fef7905fe4cdad",
                 "model":"anthropic/claude-sonnet-4.5","owns":["src/test_a.py"],"files":["src/a.py"],
                 "at":"2026-12-21T19:02:00Z"}},
     "waiting":1}
    """#)

    static let base = #"""
    "job":"part-ui-1","provider":"openrouter","provider_name":"OpenRouter","model":"anthropic/claude-sonnet-4.5",
    "files":[{"path":"src/a.py","bytes":9,"sha256":"cc42155088fca5730758db72b2a5bca33112a941dfaa2d43098ec422ce4ea213"},
             {"path":"src/board.py","bytes":2310,"sha256":"5d0b6f2f2b4e2a8f1c9e7d3b6a0f4e1d2c3b4a5968778695a4b3c2d1e0f1a2b3"}],
    "left_out":[{"path":".env","why":"key, password or settings file: never sent"},
                {"path":"notes/private.md","why":"ignored by git: not sent (it can be added by name when the ask is made)"}],
    "root":"/Users/you/Projects/snake","list_id":"34fef7905fe4cdad",
    "brief":"Write the tests for the snake board: moving, growing, and hitting a wall or itself.\nUse pytest. Keep each test short.\n",
    "brief_sha":"f2acc8078896c3ec","owns":["src/test_a.py","src/test_board.py"],
    "estimate":{"tokens_in_max":5360,"tokens_out_max":16384,"usd_max":0.24},
    "caps":{"job_usd":0.4,"week_usd":2.4},"spent":{"week_usd":0.0,"job_usd":0.0,"damaged":false},"add_ignored":[],
    "made":"2026-12-22T00:00:11Z","ask_sha":"0a8e2eaefc187ec5a8fc1a0e"
    """#

    static let waiting = ask("{" + base + #"""
    ,"agreed":null,
    "live":{"caps":{"job_usd":0.4,"week_usd":2.4},"spent":{"week_usd":0.0312,"job_usd":0.0,"damaged":false},
            "connected":true,"blocked":null,"estimate":{"tokens_in_max":5360,"tokens_out_max":16384,"usd_max":0.24}}}
    """#)

    static let blocked = ask("{" + base + #"""
    ,"agreed":null,
    "live":{"caps":{"job_usd":0.4,"week_usd":2.4},"spent":{"week_usd":2.3,"job_usd":0.0,"damaged":false},
            "connected":true,"blocked":"this would pass the weekly cap",
            "estimate":{"tokens_in_max":5360,"tokens_out_max":16384,"usd_max":0.24}}}
    """#)

    static let done = ask("{" + base + #"""
    ,"agreed":"2026-12-22T00:02:48Z","sent":"2026-12-22T00:02:48Z",
    "result":{"files":["src/test_a.py","src/test_board.py"],"dropped":["HANDOFF.md"],"usd":0.0312,
              "staged":"/Users/you/Turtle/.organism/router/staged/part-ui-1","at":"2026-12-22T00:03:30Z"},
    "live":{"caps":{"job_usd":0.4,"week_usd":2.4},"spent":{"week_usd":0.0312,"job_usd":0.0312,"damaged":false},
            "connected":true,"blocked":null,"estimate":{"tokens_in_max":5360,"tokens_out_max":16384,"usd_max":0.24}}}
    """#)
}
