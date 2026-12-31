import AppKit
import SwiftUI
import TurtleCore

// Turtle x One (T2): Settings > Connect to One. Turtle shows a code, the person types it in One (AI team > Turtle on
// this Mac), Turtle pairs with that code (one try). One's keys become this app's own Keychain items and reach the
// toolkit only on stdin; the teammate key is handed to the running Turtle (it keeps it in memory only).

extension AppModel {
    func readOne() async {
        guard !preview else { return }
        let r = await toolkit.run(OneLink.stateArgs, timeout: 30)
        let s = r.ok ? OneState.decode(Data(r.out.utf8)) : nil
        if s != one { one = s }
        // Turtle (re)started without the key: hand it over from the Keychain (once; a refusal is said, not retried)
        if OneLink.needsKey(s) && !oneKeyRefused {
            if let agent = KeyStore.get(OneLink.agentAccount, service: KeyStore.oneService) {
                let app = KeyStore.get(OneLink.appAccount, service: KeyStore.oneService)
                _ = await toolkit.run(OneLink.keysArgs, timeout: 30, input: OneLink.keysInput(agent: agent, app: app))
            } else {
                oneKeyRefused = true
                oneNote = "The Keychain did not give \(turtleName) One's key (locked, or not allowed). Unlock it and reopen this window, or unpair and pair again."
            }
        }
    }

    func startOnePairing() async {
        guard !preview else { return }
        onePairTask?.cancel()
        oneNote = nil
        let r = await toolkit.run(OneLink.newCodeArgs, timeout: 30)
        guard r.ok, let c = try? JSONDecoder().decode(OneCode.self, from: Data(r.out.utf8)) else {
            oneNote = "\(turtleName) could not make a pairing code: \(r.message)"
            return
        }
        onePairing = c
        onePairTask = Task { [weak self] in await self?.pollPairing(c) }
    }

    func cancelOnePairing() {
        onePairTask?.cancel()
        onePairTask = nil
        onePairing = nil
    }

    private func pollPairing(_ c: OneCode) async {
        let until = Date().addingTimeInterval(OneLink.pairSeconds)
        while !Task.isCancelled && Date() < until {
            let r = await toolkit.run(OneLink.pairArgs, timeout: 40, input: OneLink.pairInput(code: c.code))
            let a = OnePairAnswer.decode(Data(r.out.utf8))
            if a?.paired == true, let k = a?.keys {
                let kept = KeyStore.put(OneLink.agentAccount, k.oneAgent, service: KeyStore.oneService)
                    && KeyStore.put(OneLink.appAccount, k.oneApp, service: KeyStore.oneService)
                onePairing = nil
                oneKeyRefused = false
                oneNote = kept ? nil : "Paired, but the Keychain did not keep One's keys. In One, open AI team > Turtle on this Mac and press Unpair, then pair again here."
                await readOne()
                return
            }
            if let p = OneLink.pairProblem(a) {
                onePairing = nil
                oneNote = p
                return
            }
            try? await Task.sleep(nanoseconds: UInt64(OneLink.pollSeconds * 1_000_000_000))
        }
        if !Task.isCancelled {
            onePairing = nil
            oneNote = "The code was not typed in One in time. Get a new code to try again."
        }
    }

    func setOne(on: Bool) async {
        guard !preview else { return }
        let r = await toolkit.run(OneLink.switchArgs(on: on), timeout: 30)
        oneNote = r.ok ? nil : r.message
        await readOne()
    }

    func unpairOne() async {
        guard !preview else { return }
        let app = KeyStore.get(OneLink.appAccount, service: KeyStore.oneService)
        let r = await toolkit.run(OneLink.unpairArgs, timeout: 40, input: OneLink.unpairInput(app: app))
        if r.ok {
            KeyStore.delete(OneLink.agentAccount, service: KeyStore.oneService)
            KeyStore.delete(OneLink.appAccount, service: KeyStore.oneService)
            oneNote = r.out.contains("\"one_told\": false") ? "One was not reached: remove Turtle in One (AI team) too." : nil
        } else {
            oneNote = r.message
        }
        await readOne()
    }
}

/// Settings > Connect to One.
struct OneSection: View {
    @EnvironmentObject var m: AppModel
    @State private var confirmUnpair = false
    @State private var showActivity = false

    var body: some View {
        Section("Connect to One") {
            let s = m.one
            Text(OneLink.status(s, turtle: m.turtleName)).font(.callout)
                .fixedSize(horizontal: false, vertical: true)
            if let c = m.onePairing {
                VStack(alignment: .leading, spacing: 6) {
                    Text("In One, open AI team > Turtle on this Mac and type this code:").font(.callout)
                    Text(c.show).font(.system(.title, design: .monospaced).weight(.semibold)).textSelection(.enabled)
                        .accessibilityLabel("Pairing code \(c.show)")
                    HStack(spacing: 6) {
                        ProgressView().controlSize(.small)
                        Text("Waiting for One (5 minutes)...").font(.caption).foregroundColor(.secondary)
                        Spacer()
                        Button("Cancel") { m.cancelOnePairing() }
                    }
                }
            } else if s?.paired == true {
                Toggle("Use One", isOn: Binding(get: { s?.on == true }, set: { v in Task { await m.setOne(on: v) } }))
                    .uiProbe("one-switch") {}
                Text("\(m.turtleName) reads in One at once. Changes wait for your yes: one card for a whole job, or a yes for one change. While connected, tasks on this Mac's model work without internet, so what they read in One stays on this Mac.")
                    .font(.caption).foregroundColor(.secondary).fixedSize(horizontal: false, vertical: true)
                ForEach(OneLink.historyLines(s), id: \.self) { l in Text(l).font(.caption) }
                DisclosureGroup("Recent One activity", isExpanded: $showActivity) {
                    let rows = s?.activity ?? []
                    if rows.isEmpty {
                        Text("Nothing yet.").font(.caption).foregroundColor(.secondary)
                    } else {
                        ForEach(Array(rows.prefix(30).enumerated()), id: \.offset) { _, r in
                            Text("\(r.ts ?? "")  \(r.tool ?? "")  \(r.kind ?? "")  \(r.result ?? "")")
                                .font(.system(.caption, design: .monospaced)).foregroundColor(.secondary)
                                .lineLimit(1).truncationMode(.tail)
                        }
                    }
                }
                Button("Unpair", role: .destructive) { confirmUnpair = true }
                    .confirmationDialog("Unpair \(m.turtleName) from One?", isPresented: $confirmUnpair) {
                        Button("Unpair", role: .destructive) { Task { await m.unpairOne() } }
                    } message: {
                        Text("One removes \(m.turtleName)'s access and ends its approvals. You can pair again any time.")
                    }
            } else {
                Text("Let \(m.turtleName) add people to your CRM from your browser and run work in One as your teammate. Needs One for Mac on this Mac.")
                    .font(.caption).foregroundColor(.secondary).fixedSize(horizontal: false, vertical: true)
                Button("Connect to One") { Task { await m.startOnePairing() } }
                    .uiProbe("one-connect", enabled: !m.preview) { Task { await m.startOnePairing() } }
                    .disabled(m.preview)
            }
            if let n = m.oneNote {
                Text(n).font(.caption).foregroundColor(.red).fixedSize(horizontal: false, vertical: true)
            }
        }
    }
}
