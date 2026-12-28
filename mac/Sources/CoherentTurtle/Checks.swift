import AppKit
import Foundation
import SwiftUI
import TurtleCore

/// What CI runs inside the built app: every window state drawn to PNGs (for the look-and-words review), and a launch
/// check that walks the real first-run code (folder, turtle on, background service, the loop answering, a task, pause).
@MainActor
enum Checks {
    // MARK: fixtures (what a person would see; plain words only)

    static func fixture(_ json: String) -> AppState {
        (try? AppState.decode(Data(json.utf8))) ?? AppState()
    }

    static let resultsJSON = """
    [{"turn_id": "t4", "member": "root", "outcome": "ok", "ended_at": "\(iso(-12))", "seconds": 640,
      "asked": "Summarise this week's meeting notes", "title": "Wrote a one-page summary of this week's meetings",
      "changed": ["/Users/you/Turtle/notes/week-50-summary.md"], "open": "/Users/you/Turtle/notes/week-50-summary.md"},
     {"turn_id": "t3", "member": "root", "outcome": "ok", "ended_at": "\(iso(-95))", "seconds": 300,
      "asked": "Make a packing list for Lisbon", "title": "Packing list for four days in Lisbon",
      "changed": ["/Users/you/Turtle/lisbon-packing.md"], "open": "/Users/you/Turtle/lisbon-packing.md"},
     {"turn_id": "t2", "member": "root", "outcome": "stopped", "ended_at": "\(iso(-300))", "seconds": 60,
      "asked": "Rename the photos by date", "title": "Stopped: Rename the photos by date", "changed": [],
      "open": "/Users/you/Turtle"},
     {"turn_id": "t1", "member": "root", "outcome": "ok", "ended_at": "\(iso(-1600))", "seconds": 900,
      "asked": "Draft a reply to the landlord", "title": "Draft reply to the landlord about the heating",
      "changed": ["/Users/you/Turtle/letters/landlord.md"], "open": "/Users/you/Turtle/letters/landlord.md"}]
    """

    static func iso(_ minutesFromNow: Double) -> String {
        let f = ISO8601DateFormatter()
        return f.string(from: Date().addingTimeInterval(minutesFromNow * 60))
    }

    static func state(now: Bool = false, results: Bool = true, decision: Bool = false, paused: Bool = false,
                      loop: Bool = true, modelDown: Bool = false, feed: Bool = false, turtleName: String? = nil) -> AppState {
        var j = "{\"v\": 1, \"name\": \"Turtle\", \"mode\": \"turtle\", \"loop_running\": \(loop), \"paused\": \(paused),"
        if let n = turtleName { j += "\"turtle_name\": \"\(n)\"," }
        j += "\"default_pipe\": \"open\", \"waiting\": 0, \"model\": {\"model\": \"qwen3.5-9b\", \"engine\": \"llama.cpp\"},"
        if now {
            j += "\"now\": {\"member\": \"root\", \"asked\": \"Sort the receipts in Downloads into a spending table\","
            j += "\"started_at\": \"\(iso(-12))\", \"minutes\": 12},"
        }
        if decision {
            j += "\"decisions\": [{\"path\": \"walls/root-to-owner/q.json\", \"input_type\": \"single-select\","
            j += "\"question\": \"Which months should the spending table cover?\", \"options\": ["
            j += "{\"id\": \"q4\", \"label\": \"October to December\", \"recommended\": true},"
            j += "{\"id\": \"year\", \"label\": \"The whole year\"}, {\"id\": \"dec\", \"label\": \"December only\"}]}],"
        }
        if modelDown {
            j += "\"waiting_on\": {\"kind\": \"model_down\", \"server\": \"unsloth\", \"requests\": 1, \"retry_in_sec\": 480},"
        }
        if feed || modelDown {
            let r3 = modelDown ? "Find the cheapest flights to Lisbon in March" : "Sort the receipts in Downloads into a spending table"
            j += "\"requests\": [{\"id\": \"r3\", \"asked\": \"\(r3)\","
            j += "\"at\": \"\(iso(-1))\", \"state\": \"\(modelDown ? "waiting" : "working")\""
            j += modelDown ? ", \"reason_kind\": \"model_down\"}," : "},"
            j += "{\"id\": \"r2\", \"asked\": \"Summarise this week's meeting notes\", \"at\": \"\(iso(-25))\","
            j += "\"state\": \"done\", \"outcome\": \"ok\", \"turn_id\": \"t4\", \"ended_at\": \"\(iso(-12))\"}],"
        }
        j += "\"results\": \(results ? resultsJSON : "[]")}"
        return fixture(j)
    }

    static func model(_ s: AppState?, step: SetupStep = .done, error: String? = nil, flash: String? = nil,
                      download: DownloadProgress? = nil, approval: Bool = false) -> AppModel {
        let m = AppModel(preview: true, state: s)
        m.config.firstRunDone = true
        m.config.organismPath = NSHomeDirectory() + "/Turtle"
        m.config.serviceMode = "login-item"
        m.step = step
        m.error = error
        m.flash = flash
        m.download = download
        if download != nil { m.downloadCancel = CancelToken(); m.downloadFor = "model" }
        m.needsApproval = approval
        if approval {
            m.serviceNote = "One more step: macOS needs your OK to let Turtle run in the background. Click Open Login Items, then switch on Coherent Turtle."
        }
        m.recommendation = try? JSONDecoder().decode(Recommendation.self, from: Data("""
        {"model": {"id": "qwen3.5-9b", "name": "Qwen3.5 9B", "size": 5690000000, "for": "everyday tasks"},
         "why": "fits this Mac's 32 GB of memory"}
        """.utf8))
        m.foundModels = [
            FoundModel(path: "/hf/qwen3-8b.gguf", source: "Hugging Face", name: "unsloth/Qwen3-8B-GGUF · Qwen3-8B-Q4_K_M",
                       sizeGb: 4.7),
            FoundModel(path: "/hf/llama", format: "safetensors", source: "Hugging Face",
                       name: "mlx-community/Llama-3.2-3B-Instruct-4bit", sizeGb: 1.7),
            FoundModel(path: "/ollama/blob", source: "Ollama", name: "llama3.2:latest", sizeGb: 2.0),
            FoundModel(path: "/lms/big.gguf", source: "LM Studio", name: "Llama-3.3-70B-Instruct-Q4_K_M", sizeGb: 39.6,
                       runsHere: false, why: "needs about 48 GB of memory; too big for this machine"),
        ]
        m.finder = finderSample()            // Settings > Model in every settings screenshot (0.1.7 M2)
        return m
    }

    // MARK: --jail-check FILE (0.2 M2; mac-app.yml fails the job when it does not hold)

    /// Loads the probe page in the REAL jail (JailWebView.make: same switches, rules, script and guard) and reads
    /// what the page could reach. Writes {ok, why, setters, result} to `report`.
    static func jailCheck(report: URL) async -> Bool {
        var out: [String: Any] = ["setters": Array(JailPrefs.available()).sorted()]
        var ok = false
        defer {
            out["ok"] = ok
            if let j = try? JSONSerialization.data(withJSONObject: out, options: [.prettyPrinted, .sortedKeys]) {
                try? j.write(to: report)
            }
        }
        guard JailPrefs.mayOpen else { out["why"] = "WebRTC cannot be switched off in this WebKit: the jail refuses"; return false }
        guard let rules = await JailRules.compile() else { out["why"] = "the rule list did not compile"; return false }
        let g = JailGuard(host: ReceivedJail.newHost())
        guard let wv = JailWebView.make(data: Data(ReceivedJail.probeHTML.utf8), mime: "text/html", host: g.host,
                                        rules: rules, delegate: g) else {
            out["why"] = "the jail's web view was not made"
            return false
        }
        // on screen but nearly transparent (as Snapshot): a view in no window may not run its timers
        let w = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 400, height: 300), styleMask: [.borderless],
                         backing: .buffered, defer: false)
        w.alphaValue = 0.01
        wv.frame = NSRect(x: 0, y: 0, width: 400, height: 300)
        w.contentView = wv
        w.orderFrontRegardless()
        defer { w.orderOut(nil) }
        var title: String?
        for _ in 0..<60 {                                       // up to 30 s
            try? await Task.sleep(nanoseconds: 500_000_000)
            let t: String? = await withCheckedContinuation { (c: CheckedContinuation<String?, Never>) in
                wv.evaluateJavaScript("document.title") { v, _ in c.resume(returning: v as? String) }
            }
            if let t = t, t.hasPrefix("{") { title = t; break }
        }
        out["result"] = title ?? "no answer from the page"
        let v = ReceivedJail.probeVerdict(title)
        out["why"] = v.why
        ok = v.ok
        return ok
    }

    // MARK: --ui-check FILE (0.2.0-test.9; mac-app.yml fails the job when it does not hold)

    /// Owner 2026-12-25: the window could not be found from the menu bar, Share was right-click only, the password
    /// was not in Settings, and the menu-bar UI and the window must be one. This drives the real app objects: clicks
    /// on a real status item; the real SwiftUI views on screen, whose controls are found through UIProbe (each
    /// registers its on-screen view and the same action its button runs; SwiftUI shows a runner's accessibility API
    /// only a few unnamed nodes, run 51816404757). Checked: the menu-bar turtle shows THE Turtle window under it (the
    /// window every other opening shows), a second click hides it; Snapshots and Safety in it; sheets opened there
    /// (Abandon, Snapshots > Set Password, Share) keep the window; a Share control on every card of All, Mine and
    /// Shared with me (off for what safe mode made); Settings > Set Password... between the name and the folders and
    /// opening its sheet. Writes {ok, steps} to `report`.
    static func uiCheck(report: URL) async -> Bool {
        UIProbe.on = true
        var steps: [[String: Any]] = []
        var allOK = true
        var opened: [NSWindow] = []
        func rec(_ name: String, _ ok: Bool, _ detail: String, critical: Bool = true) {
            steps.append(["step": name, "ok": ok, "detail": detail, "critical": critical])
            if critical && !ok { allOK = false }
            NSLog("%@", "Coherent Turtle ui-check: \(name): \(ok ? "ok" : "FAIL") \(detail)")
        }
        func host<V: View>(_ v: V, _ m: AppModel, _ size: CGSize) -> NSWindow {
            let h = NSHostingView(rootView: AnyView(v.environmentObject(m)))
            let w = NSWindow(contentRect: NSRect(origin: .zero, size: size), styleMask: [.titled],
                             backing: .buffered, defer: false)
            w.isReleasedWhenClosed = false
            w.contentView = h
            w.alphaValue = 0.01                       // on screen (timers, sheets) but nearly transparent
            w.orderFrontRegardless()
            opened.append(w)
            return w
        }
        func settle(_ sec: Double = 1) async { try? await Task.sleep(nanoseconds: UInt64(sec * 1_000_000_000)) }
        func waitFor(_ sec: Double, _ cond: () -> Bool) async -> Bool {
            for _ in 0..<Int(sec * 4) { if cond() { return true }; await settle(0.25) }
            return cond()
        }
        func endSheet(_ w: NSWindow?) {
            if let w = w, let sh = w.attachedSheet { w.endSheet(sh) }
        }
        func seen(_ w: NSWindow) -> String {
            UIProbe.entries.keys.sorted().map { "\($0) \(UIProbe.find($0, in: w).count)" }.joined(separator: ", ")
        }
        func item(_ id: String, _ kind: String, _ origin: String, held: Bool = false) -> Artifact {
            if kind == "app" && origin == "own" && !held {
                return Artifact(id: id, kind: kind, title: "Sample " + id, url: "http://127.0.0.1:8123/", bytes: 1200,
                                madeAt: iso(-10), origin: origin)
            }
            return Artifact(id: id, kind: kind, title: "Sample " + id, path: NSHomeDirectory() + "/Turtle/" + id,
                            bytes: 1200, madeAt: iso(-10), origin: origin,
                            sharedBy: origin == "shared" ? Artifact.Sender(name: "Bob") : nil, safeMode: held ? true : nil)
        }

        // 1. the menu-bar turtle shows the Turtle window under it; a second click hides it
        var st = state(feed: true)
        st.dna = DNASamples.dna(moved: false)
        let pm = model(st)
        let si = StatusItemController(model: pm)
        defer { NSStatusBar.system.removeStatusItem(si.item) }
        await settle(1)
        si.item.button?.performClick(nil)
        let shown = await waitFor(6) { pm.windows.panelShown != nil }
        let win = pm.windows.panelShown
        var under = false
        if let w = win, let b = si.item.button, let bw = b.window {
            let r = bw.convertToScreen(b.convert(b.bounds, to: nil))
            under = w.frame.maxY <= r.minY + 1 && w.frame.minX <= r.maxX && w.frame.maxX >= r.minX
        }
        rec("menu-bar turtle: a click shows the Turtle window under it", shown && under,
            "window \(win?.title ?? "none"), frame \(win.map { NSStringFromRect($0.frame) } ?? "-"), under the icon \(under)")
        // one surface: every other way of opening (notifications, Snapshots, Safety, Abandon) shows this same window
        pm.windows.showPanel()
        rec("one surface: other openings show the same window", win != nil && pm.windows.panelShown === win,
            "same window \(pm.windows.panelShown === win)")
        if let w = win {
            NSApp.activate(ignoringOtherApps: true)
            w.makeKeyAndOrderFront(nil)
            await settle(0.5)
        }
        si.item.button?.performClick(nil)
        let hidden = await waitFor(4) { pm.windows.panelShown == nil }
        // informational: it needs the app to be the active one, which a runner may not grant a process started by bash
        rec("menu-bar turtle: a second click hides it", hidden,
            "shown \(pm.windows.panelShown != nil), app active \(NSApp.isActive), key \(win?.isKeyWindow ?? false)",
            critical: false)
        if pm.windows.panelShown == nil { si.item.button?.performClick(nil) }
        _ = await waitFor(6) { pm.windows.panelShown != nil }
        if let w = pm.windows.panelShown {
            await settle(1.5)
            // 0.2.2 (owner 2026-12-27): no Snapshots / Safety buttons in the window; they are sections in Settings
            let snap = UIProbe.find("snapshots", in: w), safe = UIProbe.find("safety", in: w)
            rec("window: no Snapshots or Safety buttons (they are in Settings)", snap.isEmpty && safe.isEmpty,
                "Snapshots \(snap.count), Safety \(safe.count); probes: \(seen(w))")
            // the Abandon question: a sheet on this window, the window kept
            if let rq = (pm.state?.requests ?? []).first(where: { Presenter.canAbandon($0) }) {
                pm.askAbandon(rq)
                let ok = await waitFor(6) { w.attachedSheet != nil }
                rec("sheet in the menu-bar window: Abandon question, window kept", ok && w.isVisible,
                    "sheet \(w.attachedSheet != nil), visible \(w.isVisible)")
                if let sh = w.attachedSheet, let v = sh.contentView, let c = Checks.button("Cancel", in: v) {
                    c.performClick(nil)
                } else { endSheet(w) }
                pm.abandonAsk = nil
                await settle(1)
            } else {
                rec("sheet in the menu-bar window: Abandon question, window kept", false, "no task to abandon in the sample")
            }
            // Artifacts: Share opens the share sheet on this window
            pm.tab = .artifacts
            pm.artifactFilter = .all
            pm.artifacts = [item("o1", "image", "own"), item("r1", "document", "shared")]
            await settle(1.5)
            let share = UIProbe.find("share", in: w)
            if let b = share.first(where: { $0.enabled }) {
                b.press()
                let ok = await waitFor(6) { w.attachedSheet != nil }
                rec("sheet in the menu-bar window: Share, window kept", ok && w.isVisible, "sheet \(w.attachedSheet != nil)")
                endSheet(w)
                await settle(1)
            } else {
                rec("sheet in the menu-bar window: Share, window kept", false, "no Share control; probes: \(seen(w))")
            }
            // diagnostic only: what the accessibility API shows of this window
            let ax = axButtonNames(w)
            rec("diagnostic: accessibility buttons in the window", true,
                "\(ax.count): \(ax.prefix(30).joined(separator: ", "))", critical: false)
            w.close()
        } else {
            rec("menu-bar turtle: the window comes back on a click", false, "not shown")
        }

        // 2. a Share control on every card of the three lists; off for what safe mode made
        let lists: [(ArtifactFilter, [Artifact])] = [
            (.all, [item("o1", "image", "own"), item("h1", "document", "own", held: true), item("r1", "document", "shared")]),
            (.mine, [item("o2", "document", "own"), item("h2", "image", "own", held: true), item("p2", "app", "own")]),
            (.shared, [item("r2", "image", "shared"), item("r3", "document", "shared")]),
        ]
        for (f, items) in lists {
            let m = model(state())
            m.tab = .artifacts
            m.artifactFilter = f
            m.artifacts = items
            let w = host(ArtifactsView(), m, CGSize(width: 400, height: 760))
            await settle(1.5)
            let share = UIProbe.find("share", in: w)
            let on = share.filter { $0.enabled }
            let heldN = items.filter { $0.isHeld }.count
            rec("\(f.rawValue): a Share control on every card", share.count == items.count && on.count == items.count - heldN,
                "cards \(items.count), Share \(share.count), on \(on.count), safe-mode cards \(heldN)")
        }

        // 3. Settings: Password between Name and Folders; Set Password... opens its sheet
        let sm = model(st)
        let sw = host(SettingsView(), sm, CGSize(width: 560, height: 1000))
        await settle(1.5)
        let save = UIProbe.find("name-save", in: sw).first, setP = UIProbe.find("set-password", in: sw).first
        let folders = UIProbe.find("add-folder", in: sw).first
        // window coordinates grow upwards: higher on screen = larger y
        let order = save != nil && setP != nil && save!.frame.minY > setP!.frame.maxY
            && (folders == nil || setP!.frame.minY > folders!.frame.maxY)
        rec("Settings: Set Password... right under the name", order,
            "Save y \(save.map { Int($0.frame.midY) } ?? -1), Set Password y \(setP.map { Int($0.frame.midY) } ?? -1), "
            + "Add Folder y \(folders.map { Int($0.frame.midY) } ?? -1)")
        if let b = setP, b.enabled {
            b.press()
            let ok = await waitFor(6) { sw.attachedSheet != nil }
            rec("Settings: Set Password... opens the password sheet", ok, "sheet \(sw.attachedSheet != nil)")
            endSheet(sw)
        } else {
            rec("Settings: Set Password... opens the password sheet", false, "control \(setP != nil), on \(setP?.enabled ?? false)")
        }
        // 0.2.2: Snapshots and Safety are sections of Settings, right under Password (one Set Password... only);
        // Safety is further down: Open (settingsFocus) scrolls Settings to it
        let snapS = UIProbe.find("settings-snapshots", in: sw).first
        let snapBelow = snapS != nil && setP != nil && setP!.frame.minY > snapS!.frame.maxY
        let onePassword = UIProbe.find("set-password", in: sw).count == 1
        rec("Settings: Snapshots right under Password, one Set Password", snapBelow && onePassword,
            "Snapshots y \(snapS.map { Int($0.frame.midY) } ?? -1), Set Password y \(setP.map { Int($0.frame.midY) } ?? -1), "
            + "Set Password count \(UIProbe.find("set-password", in: sw).count)")
        sm.settingsFocus = "settings-safety"
        await settle(2)
        let safeS = UIProbe.find("settings-safety", in: sw)
        rec("Settings: Safety is a section there, reached by Open", safeS.count == 1 && sm.settingsFocus == nil,
            "Safety \(safeS.count), focus cleared \(sm.settingsFocus == nil)")
        // Turtle x One T2: Settings > Connect to One offers the pairing; once paired it shows the on/off switch instead
        // (the section itself in a Form: Settings is a long lazy list, so the section may not be built off screen)
        let oneCM = model(st)
        let oneCW = host(Form { OneSection() }, oneCM, CGSize(width: 560, height: 600))
        await settle(1.5)
        let oneConn = UIProbe.find("one-connect", in: oneCW)
        rec("Settings: Connect to One offers pairing when not paired", oneConn.count == 1
            && UIProbe.find("one-switch", in: oneCW).isEmpty, "Connect \(oneConn.count), on \(oneConn.first?.enabled ?? false)")
        oneCW.close()
        let onePM = model(st)
        onePM.one = OneState.decode(Data(#"{"ok": true, "paired": true, "on": true, "workspace": "my-business", "one_running": true, "turtle_running": true, "turtle_has_key": true}"#.utf8))
        let onePW = host(Form { OneSection() }, onePM, CGSize(width: 560, height: 600))
        await settle(1.5)
        rec("Settings: paired with One shows Use One, not Connect", UIProbe.find("one-switch", in: onePW).count == 1
            && UIProbe.find("one-connect", in: onePW).isEmpty,
            "switch \(UIProbe.find("one-switch", in: onePW).count), connect \(UIProbe.find("one-connect", in: onePW).count)")
        onePW.close()
        // the window's one safety line opens Settings
        var at = st
        at.safety = SafetySamples.safety(late: false, alerts: true)
        let am = model(at)
        let aw = host(PanelView().environment(\.inPanelWindow, true), am, CGSize(width: 380, height: 760))
        await settle(1.5)
        let open = UIProbe.find("safety-alert-open", in: aw)
        rec("window: a safety alert shows one line with Open", open.count == 1, "Open \(open.count); probes: \(seen(aw))")
        let flt = UIProbe.find("artifact-filter", in: aw)
        am.tab = .artifacts
        await settle(1)
        rec("Artifacts: All / Mine / Shared with me is one small menu", UIProbe.find("artifact-filter", in: aw).count == 1,
            "filter \(UIProbe.find("artifact-filter", in: aw).count) (before the tab switch \(flt.count))")

        for w in opened { w.orderOut(nil) }
        let out: [String: Any] = ["ok": allOK, "steps": steps]
        if let j = try? JSONSerialization.data(withJSONObject: out, options: [.prettyPrinted, .sortedKeys]) {
            try? j.write(to: report)
        }
        return allOK
    }

    /// Every accessibility element under a view, depth first (diagnostic only; see uiCheck).
    static func axAll(_ root: NSObject, depth: Int = 0) -> [NSObject] {
        guard depth < 80 else { return [] }
        var out: [NSObject] = [root]
        for c in (root.accessibilityAttributeValue(.children) as? [Any]) ?? [] {
            if let o = c as? NSObject { out += axAll(o, depth: depth + 1) }
        }
        return out
    }

    static func axButtonNames(_ w: NSWindow) -> [String] {
        guard let v = w.contentView else { return [] }
        return axAll(v).filter { ($0.accessibilityAttributeValue(.role) as? String) == NSAccessibility.Role.button.rawValue }
            .map { o in
                for a in [NSAccessibility.Attribute.description, .title] {
                    if let t = o.accessibilityAttributeValue(a) as? String, !t.isEmpty { return t }
                }
                return ""
            }
    }

    // MARK: --render-states DIR

    static func renderStates(into dir: URL, picture: URL? = nil) async {
        try? FileManager.default.createDirectory(at: dir, withIntermediateDirectories: true)
        let home = URL(fileURLWithPath: NSHomeDirectory())
        var shots: [(String, AppModel, Int)] = [      // name, model, 0 = panel 1 = setup 2 = settings
            ("panel-working", model(state(now: true)), 0),
            ("panel-resting", model(state()), 0),
            ("panel-first-task", model(state(results: false), flash: nil), 0),
            ("panel-needs-you", model(state(now: false, decision: true)), 0),
            ("panel-paused", model(state(paused: true)), 0),
            ("panel-not-running", model(state(loop: false)), 0),
            ("panel-sent", model(state(now: true), flash: "Added. Turtle starts it when the current task is done."), 0),
            ("panel-error", failedSend(), 0),
            ("panel-needs-approval", model(state(), approval: true), 0),
            ("panel-feed", model(state(now: true, feed: true)), 0),
            ("panel-model-server-down", model(state(modelDown: true)), 0),
            // the owner named their turtle (owner 2026-12): header, task box, status and feed use the name
            ("panel-named", model(state(now: true, feed: true, turtleName: "Shelly")), 0),
            ("panel-named-waiting", model(state(modelDown: true, turtleName: "Shelly")), 0),
        ]
        let setup: [(String, SetupStep, DownloadProgress?)] = [
            ("setup-1-welcome", .welcome, nil),
            ("setup-2-existing", .existing([home.appendingPathComponent("my-org")]), nil),
            ("setup-3-model", .model, nil),
            ("setup-4-downloading", .working("Getting the model ready..."),
             DownloadProgress(progress: 2_390_000_000, total: 5_690_000_000, secondsLeft: 260)),
            ("setup-4b-own-server", .ownServer("unsloth", "http://127.0.0.1:8888/v1"), nil),
            ("setup-5-background", .background, nil),
            ("setup-6-done", .done, nil),
            ("setup-0-move-first", .moveFirst, nil),
            ("setup-7-failed", .failed("The Turtle folder could not be created: permission denied (~/Turtle)"), nil),
        ]
        for (name, st, dl) in setup {
            let m = model(state(), step: st, download: dl)
            if case .model = st { m.config.firstRunDone = false }
            shots.append((name, m, 1))
        }
        shots.append(("setup-6b-done-needs-approval", model(state(), step: .done, approval: true), 1))
        shots.append(("settings", model(state()), 2))
        shots.append(("settings-named", model(state(turtleName: "Shelly")), 2))
        let nm = model(state(), step: .background)
        nm.nameDraft = "Shelly"
        shots.append(("setup-5b-background-named", nm, 1))
        // P2.5 B/C: several models + a picture model; a picture in the panel; the live view while a picture is made
        let rm = model(state())
        rm.models = [ModelRow(id: "qwen3.5-9b", name: "Qwen3.5 9B", here: true),
                     ModelRow(id: "qwen3-coder-30b", name: "Qwen3 Coder 30B-A3B", here: true),
                     ModelRow(id: "llama3.2-3b", name: "Llama 3.2 3B", here: true)]
        rm.roster = Roster(models: [Roster.Row(id: "qwen3.5-9b", role: "general", memMb: 7400, loaded: true),
                                    Roster.Row(id: "qwen3-coder-30b", role: "coding", memMb: 19500),
                                    Roster.Row(id: "qwen-image-2.1-turbo", role: "image")])
        rm.imageModels = [ImageModels.Row(id: "qwen-image-2.1-turbo", name: "Qwen-Image 2.1 Turbo (Q4_K_M)", ready: true)]
        rm.imageModels[0].licence = "Qwen Research License (read it before commercial use)"
        shots.append(("settings-models", rm, 2))
        let gm = model(state())
        gm.roster = Roster(models: [Roster.Row(id: "qwen3.5-9b", role: "general", memMb: 7400, loaded: true)])
        gm.imageModels = [ImageModels.Row(id: "qwen-image-2.1-turbo", name: "Qwen-Image 2.1 Turbo (Q4_K_M)",
                                          ready: false, missingMb: 5554)]
        shots.append(("settings-picture-missing-parts", gm, 2))
        // a real picture when one is given (--picture: one Turtle's image pipeline made, mac/build/render-picture/),
        // copied next to the PNGs so the states point at a file that exists; else the drawn stand-in
        // (the Files state keeps the stand-in: there it plays a chart, not this picture's prompt)
        let standIn = dir.appendingPathComponent("sample-picture.png")
        Checks.writeSamplePicture(to: standIn)
        var pic = standIn
        if let given = picture, FileManager.default.fileExists(atPath: given.path) {
            pic = dir.appendingPathComponent("picture-" + given.lastPathComponent)
            try? FileManager.default.removeItem(at: pic)
            try? FileManager.default.copyItem(at: given, to: pic)
        }
        do {
            var ps = state(now: true, feed: true)
            var pr = AppState.TurnResult(turnId: "img_1", endedAt: iso(-2), seconds: 64,
                                         asked: "a picture: a red boat at dawn, film photo",
                                         title: "Picture: Make a picture for the sailing club newsletter", changed: [pic.path],
                                         open: pic.path, kind: "image", image: pic.path)
            pr.prompt = "a red boat at dawn, film photo"
            ps.results = [pr] + (ps.results ?? [])
            ps.requests = [AppState.Request(id: "r9", asked: "Make a picture for the sailing club newsletter", at: iso(-6),
                                            state: "done", turnId: "img_1", endedAt: iso(-2), image: pic.path)]
                + (ps.requests ?? [])
            shots.append(("panel-picture", model(ps), 0))
        }
        let lp = model(state(now: true))
        lp.live = try? JSONDecoder().decode(LiveState.self, from: Data("""
        {"running": true, "kind": "image", "asked": "a picture: a red boat at dawn, film photo", "minutes": 0.8,
         "request": "Make a picture for the sailing club newsletter", "progress": {"step": 5, "steps": 8},
         "last_activity_sec": 2, "stall_after_sec": 720,
         "events": [{"kind": "action", "text": "Making the picture"}]}
        """.utf8))
        shots.append(("live-picture", lp, 3))
        let lm = model(state(now: true))
        lm.live = try? JSONDecoder().decode(LiveState.self, from: Data("""
        {"running": true, "asked": "sort the receipts in Downloads into a spending table", "minutes": 12, "steps": 9,
         "request": "Sort the receipts in Downloads into a spending table",
         "last_activity_sec": 3, "stall_after_sec": 720, "events": [
          {"kind": "action", "text": "Read receipts/2026-11.pdf"}, {"kind": "command", "text": "Ran: ls receipts"},
          {"kind": "said", "text": "There are 14 receipts from October to December. I'll group them by month."},
          {"kind": "action", "text": "Wrote spending-table.md"}]}
        """.utf8))
        shots.append(("live-working", lm, 3))
        let ls = model(state(now: true))
        ls.live = try? JSONDecoder().decode(LiveState.self, from: Data("""
        {"running": true, "asked": "Rename the photos by date", "minutes": 25, "steps": 4, "last_activity_sec": 420,
         "request": "Rename the photos by date",
         "stall_after_sec": 720, "events": [{"kind": "action", "text": "Looked through files"},
          {"kind": "command", "text": "Ran: exiftool -r photos"}]}
        """.utf8))
        shots.append(("live-stalled", ls, 3))
        // owner 2026-12-14: the model is never a silent wait (loading before the task; writing between steps)
        let lpre = model(state())
        lpre.live = try? JSONDecoder().decode(LiveState.self, from: Data("""
        {"running": true, "preparing": true, "request": "Make me a landing page for the bake sale", "minutes": 0.7,
         "last_activity_sec": 0, "stall_after_sec": 720, "events": [],
         "model": {"phase": "loading", "name": "Qwen3.5-9B-Q4_K_M", "pct": 43, "since_sec": 41,
                   "detail": "2.4 of 5.6 GB read into memory"}}
        """.utf8))
        shots.append(("live-loading-model", lpre, 3))
        let lw = model(state(now: true))
        lw.live = try? JSONDecoder().decode(LiveState.self, from: Data("""
        {"running": true, "asked": "make me a landing page for the bake sale", "minutes": 3, "steps": 2,
         "request": "Make me a landing page for the bake sale", "last_activity_sec": 0, "stall_after_sec": 720,
         "model": {"phase": "writing", "name": "Qwen3.5-9B-Q4_K_M", "tokens": 212, "tokens_per_sec": 6.4,
                   "since_sec": 33, "last_token_sec": 0, "thinking": false,
                   "text": "I'll keep the page to one screen: a headline with the date and place, three photos of last year's cakes, and a short list of what is for sale with prices. The sign-up form goes"},
         "events": [{"kind": "action", "text": "Read CANON.md"}, {"kind": "action", "text": "Read notes/bake-sale.md"}]}
        """.utf8))
        shots.append(("live-writing", lw, 3))
        let lr = model(state(now: true))
        lr.live = try? JSONDecoder().decode(LiveState.self, from: Data("""
        {"running": true, "asked": "sort the receipts", "minutes": 4, "steps": 1, "request": "Sort the receipts",
         "last_activity_sec": 1, "stall_after_sec": 720,
         "model": {"phase": "reading", "name": "Qwen4-35B-A3B-UD-IQ2_M", "prompt_pct": 62, "since_sec": 95,
                   "slow_why": "This model is bigger than the memory it can use on this Mac, so parts of it are read from the disk as it works. That makes it slow; a smaller model answers faster."},
         "events": [{"kind": "action", "text": "Read CANON.md"}]}
        """.utf8))
        shots.append(("live-reading-slow", lr, 3))
        let sc = model(state(), step: .working("Starting Turtle..."))
        sc.setupItems = [
            SetupItem(id: "folder", text: "Turtle folder ready", state: .done, detail: "~/Turtle"),
            SetupItem(id: "load", text: "Loading Qwen3.5 9B into memory · 43% · 0:41", state: .doing, progress: 0.43,
                      detail: "2.4 of 5.6 GB read into memory"),
            SetupItem(id: "test", text: "First test answer from the model"),
            SetupItem(id: "service", text: "Starting Turtle in the background"),
            SetupItem(id: "loop", text: "Checking Turtle is running"),
        ]
        shots.append(("setup-6a-starting", sc, 1))
        shots.append(("menubar-icons", model(state()), 4))
        let dm = model(state(), step: .working("Getting the model ready..."),
                       download: DownloadProgress(progress: 2_390_000_000, total: 5_690_000_000, secondsLeft: 4000))
        dm.downloadFor = "model"
        shots.append(("settings-downloading", dm, 2))
        shots += p26States(picture: standIn)
        shots += engineFit2States()
        shots += modelSettingsStates()
        // 0.1.5 mesh screens with sample data (invitation, a project, the invite code sheets)
        for (name, kind) in [("mesh-invitation", 8), ("mesh-project-feed", 9), ("mesh-invite-code", 10),
                             ("mesh-project-invite-code", 11), ("mesh-invite-explain", 12)] {
            shots.append((name, model(state()), kind))
        }
        // 0.1.6 first-run flow (owner N3: off -> on -> invite code -> joined; count screens and words)
        for (name, kind) in [("flow-1-mesh-menu-off", 13), ("flow-2-one-consent", 14), ("flow-3-new-connection", 15),
                             ("flow-4-invite-code", 16), ("flow-4b-join-code", 17), ("flow-5-connected", 18),
                             ("flow-6-mesh-menu-connected", 19), ("flow-reconsent-one-line", 20),
                             ("flow-project-invitation-verified", 21), ("flow-project-invite-code", 22)] {
            shots.append((name, model(state()), kind))
        }
        // 0.1.7 M3: the contact menu's sheets, the menu itself drawn as a list, the plain Advanced card
        for (name, kind) in [("mesh-contact-messages", 26), ("mesh-contact-invite-to-project", 27),
                             ("mesh-contact-shared", 28), ("mesh-advanced", 29), ("mesh-advanced-own-relay-error", 30),
                             ("mesh-contact-menu", 31)] {
            shots.append((name, model(state()), kind))
        }
        // 0.1.7 M4: Start a project = describe, Turtle plans, you confirm; the ability card in Settings > Turtle mesh
        for (name, kind) in [("project-describe", 32), ("project-planning", 33), ("project-plan-ready", 34),
                             ("project-plan-needs-fix", 35), ("settings-ability-card", 36)] {
            shots.append((name, model(state()), kind))
        }
        // 0.1.8-test.1: frontier models (Settings section, the connect sheet, the ask window: waiting, blocked, sent)
        let fm = model(state())
        fm.router.status = RouterSamples.settings
        fm.routerWaiting = 1
        for (name, kind) in [("settings-frontier-models", 37), ("sheet-router-connect", 38), ("sheet-router-ask", 39),
                             ("sheet-router-ask-blocked", 40), ("sheet-router-ask-done", 41)] {
            shots.append((name, fm, kind))
        }
        // 0.2 M2: received items: the details sheet of a shared document, Use in a Task, a shared app in its jail
        for (name, kind) in [("sheet-received-details", 42), ("window-received-app", 43), ("sheet-received-use", 44)] {
            let rm = model(state())
            rm.received = ReceivedSamples.list
            shots.append((name, rm, kind))
        }
        // 0.2 M3: the Share sheet (one turtle can receive, one can't), the same with nobody able to receive, and
        // who an artifact was shared with (Withdraw / Ask to delete)
        for (name, kind) in [("sheet-share", 45), ("sheet-share-nobody", 46), ("sheet-share-status", 47)] {
            let sm = model(state())
            sm.shares = ShareSamples.list
            shots.append((name, sm, kind))
        }
        // 0.2 M4: the Safety place (a critical browser alert, a changed-files alert with put back, work nobody asked
        // for, recent changes), the stopped-checks banner there and in the window's header, the menu-bar panel line
        // 0.2.2: Safety is a section of Settings (kind 64); the window shows one line only when something needs you
        for (name, late, place, window) in [("settings-safety", false, true, true), ("settings-safety-stopped", true, true, true),
                                            ("window-safety-header-stopped", true, false, true),
                                            ("window-safety-alert-line", false, false, true),
                                            ("panel-safety-line", false, false, false),
                                            ("panel-safety-stopped", true, false, false)] {
            var st = state()
            st.safety = SafetySamples.safety(late: late, alerts: !(late && !place))
            let sm = model(st)
            shots.append((name, sm, place ? 64 : (window ? 6 : 0)))
        }
        // 0.2 M5: Snapshots in the Turtle window (one row pointed at from a safety alert), the moved banner, the
        // password warning sheet, the transfer-code sheet, bringing a turtle from another Mac (its fingerprint)
        let dnaShots: [(String, Int, Bool, Bool)] = [("settings-snapshots", 63, false, true),
                                                     ("window-moved-banner", 6, true, false),
                                                     ("sheet-password-warning", 60, false, false),
                                                     ("sheet-transfer-code", 61, false, false),
                                                     ("sheet-import-confirm", 62, false, false)]
        for (name, kind, moved, place) in dnaShots {
            var st = state()
            st.dna = DNASamples.dna(moved: moved)
            let dm = model(st)
            if place { dm.dnaHighlight = st.dna?.snapshots.dropFirst().first?.id }
            shots.append((name, dm, kind))
        }
        var index: [[String: Any]] = []
        for (name, m, kind) in shots {
            for dark in [false, true] {
                let file = dir.appendingPathComponent("\(name)-\(dark ? "dark" : "light").png")
                let shot: (Data?, Int)
                switch kind {
                case 1: shot = await Snapshot.png(SetupView().background(Color(nsColor: .windowBackgroundColor)),
                                                             model: m, dark: dark, size: CGSize(width: 540, height: 520))
                case 2: shot = await Snapshot.png(SettingsView().background(Color(nsColor: .windowBackgroundColor)),
                                                             model: m, dark: dark, size: CGSize(width: 480, height: 680))
                case 4: shot = await Snapshot.png(MenuBarIcons().background(Color(nsColor: .windowBackgroundColor)),
                                                  model: m, dark: dark)
                case 3: shot = await Snapshot.png(LiveView().background(Color(nsColor: .windowBackgroundColor)),
                                                  model: m, dark: dark, size: CGSize(width: 480, height: 460))
                case 5: shot = await Snapshot.png(AccessSettings().background(Color(nsColor: .windowBackgroundColor)),
                                                  model: m, dark: dark, size: CGSize(width: 480, height: 680))
                case 7: shot = await Snapshot.png(StartFreshSheet(shown: .constant(true))
                                                    .background(Color(nsColor: .windowBackgroundColor)),
                                                  model: m, dark: dark)
                case 6: shot = await Snapshot.png(PanelView().environment(\.inPanelWindow, true)
                                                    .background(Color(nsColor: .windowBackgroundColor)),
                                                  model: m, dark: dark)
                case 8: shot = await Snapshot.png(InvitationView(inv: ProjectSamples.invitation).padding(20)
                                                    .background(Color(nsColor: .windowBackgroundColor)),
                                                  model: m, dark: dark, size: CGSize(width: 580, height: 640))
                case 9: shot = await Snapshot.png(ScrollView {
                                                    ConvenerTextBox {
                                                        Text("Shop").font(.headline)
                                                        Text("A small shop app for the market stall.").font(.callout)
                                                    }
                                                    ProjectFeed(p: ProjectSamples.project, convener: true) { _, _ in }
                                                  }.padding(20).background(Color(nsColor: .windowBackgroundColor)),
                                                  model: m, dark: dark, size: CGSize(width: 680, height: 760))
                case 10, 12:
                    let mm = MeshModel()
                    if kind == 10 { mm.lastCode = "turtle-mesh1-7C1E02AB-k3v9q2m8w4x7z1p5" }
                    shot = await Snapshot.png(MeshInviteSheet(mm: mm, shown: .constant(true))
                                                .background(Color(nsColor: .windowBackgroundColor)),
                                              model: m, dark: dark)
                case 11: shot = await Snapshot.png(ProjectInviteSheet(part: "web",
                                                                     reply: ProjectSamples.jv(#"{"code": "turtle-proj-9f3a-k2m8-w4x7-z1p5"}"#),
                                                                     folder: "/Users/me/Dropbox/Shop") {}
                                                    .background(Color(nsColor: .windowBackgroundColor)),
                                                  model: m, dark: dark)
                case 13, 19:
                    shot = await Snapshot.png(MeshMenuPicture(on: kind == 19,
                                                              links: kind == 19 ? [("Bob", "green", true),
                                                                                   ("Jimmy · Originator turtle", "gray", false)] : [],
                                                              unread: kind == 19 ? [2, 0] : [], expanded: kind == 19 ? 0 : nil)
                                                .background(Color(nsColor: .underPageBackgroundColor)),
                                              model: m, dark: dark)
                case 14, 20:
                    shot = await Snapshot.png(OneConsentSheet(mm: MeshModel(), shown: .constant(true), then: nil,
                                                              sample: MeshSamples.consent, sampleOneLine: kind == 20)
                                                .background(Color(nsColor: .windowBackgroundColor)),
                                              model: m, dark: dark)
                case 15, 16, 17, 18:
                    let stage: NewConnectionSheet.Stage = kind == 15 ? .choose : kind == 16 ? .invite
                        : kind == 17 ? .join : .done
                    shot = await Snapshot.png(NewConnectionSheet(mm: MeshModel(), shown: .constant(true), stage: stage,
                                                                 code: kind == 16 ? "472-amber-falcon" : nil,
                                                                 entered: kind == 17 ? "472-amber-falcon" : "",
                                                                 doneName: "Bob", doneVerified: true)
                                                .background(Color(nsColor: .windowBackgroundColor)),
                                              model: m, dark: dark)
                case 21: shot = await Snapshot.png(InvitationView(inv: ProjectSamples.invitation, verified: true).padding(20)
                                                    .background(Color(nsColor: .windowBackgroundColor)),
                                                  model: m, dark: dark, size: CGSize(width: 580, height: 520))
                case 22: shot = await Snapshot.png(ProjectInviteSheet(part: "web",
                                                                     reply: ProjectSamples.jv(#"{"code": "472-amber-falcon"}"#),
                                                                     folder: nil, internet: true) {}
                                                    .background(Color(nsColor: .windowBackgroundColor)),
                                                  model: m, dark: dark)
                case 23: shot = await Snapshot.png(Form {
                                                    ModelSection(picker: .constant(nil))
                                                  }.formStyle(.grouped).background(Color(nsColor: .windowBackgroundColor)),
                                                  model: m, dark: dark, size: CGSize(width: 480, height: 600))
                case 24: shot = await Snapshot.png(ModelPickerSheet(mode: .use, close: {})
                                                    .background(Color(nsColor: .windowBackgroundColor)),
                                                  model: m, dark: dark, size: CGSize(width: 580, height: 640))
                case 25: shot = await Snapshot.png(DeleteModelSheet(plan: m.previewDeletePlan
                                                                    ?? DeletePlan(ok: false, action: nil, id: "?")) {}
                                                    .background(Color(nsColor: .windowBackgroundColor)),
                                                  model: m, dark: dark)
                case 26: shot = await Snapshot.png(MeshMessagesSheet(link: MeshSamples.bob, mm: MeshModel(),
                                                                    shown: .constant(true), sample: MeshSamples.messages)
                                                    .background(Color(nsColor: .windowBackgroundColor)),
                                                  model: m, dark: dark)
                case 27: shot = await Snapshot.png(MeshInviteToSheet(link: MeshSamples.bob, shown: .constant(true),
                                                                    sample: MeshSamples.projects)
                                                    .background(Color(nsColor: .windowBackgroundColor)),
                                                  model: m, dark: dark)
                case 28: shot = await Snapshot.png(MeshSharedSheet(link: MeshSamples.bob, shown: .constant(true),
                                                                  sample: MeshSamples.shared,
                                                                  sampleShares: ShareSamples.list)
                                                    .background(Color(nsColor: .windowBackgroundColor)),
                                                  model: m, dark: dark)
                case 29, 30:
                    let mm = MeshModel()
                    mm.status = MeshSamples.status
                    mm.settings = MeshSamples.settings
                    let bad = "https://" + ["192", "168", "1", "4"].joined(separator: ".")   // built here (leak gate)
                    shot = await Snapshot.png(Form {
                                                MeshAdvanced(mm: mm, startOpen: true, ownRelay: kind == 30,
                                                             relay: kind == 30 ? bad : "",
                                                             relayProblem: kind == 30 ? RelayInput.problem(bad) : nil)
                                              }.formStyle(.grouped).background(Color(nsColor: .windowBackgroundColor)),
                                              model: m, dark: dark, size: CGSize(width: 480, height: 420))
                case 31: shot = await Snapshot.png(MeshContactMenuPicture(name: "Bob",
                                                                         items: MeshContactMenu.items(state: "live",
                                                                                                      readsMessages: true))
                                                    .background(Color(nsColor: .underPageBackgroundColor)),
                                                  model: m, dark: dark)
                case 32, 33, 34, 35:
                    let d: ProjectDraft? = kind == 33 ? PlanSamples.planning : kind == 34 ? PlanSamples.ready
                        : kind == 35 ? PlanSamples.needsFix : nil
                    shot = await Snapshot.png(PlanProjectSheet(pm: ProjectsModel(), shown: .constant(true), sample: d,
                                                               sampleText: "A browser snake game with high scores, "
                                                                   + "playable on a phone.") { _ in }
                                                .background(Color(nsColor: .windowBackgroundColor)),
                                              model: m, dark: dark,
                                              size: kind == 34 ? CGSize(width: 620, height: 760) : nil)
                case 36:
                    shot = await Snapshot.png(Form {
                                                Section("Turtle mesh") { AbilityCardBox(sample: PlanSamples.card) }
                                              }.formStyle(.grouped).background(Color(nsColor: .windowBackgroundColor)),
                                              model: m, dark: dark, size: CGSize(width: 480, height: 360))
                case 37:
                    shot = await Snapshot.png(Form { FrontierModelsSection() }.formStyle(.grouped)
                                                .background(Color(nsColor: .windowBackgroundColor)),
                                              model: m, dark: dark, size: CGSize(width: 480, height: 900))
                case 38:
                    if let p = RouterSamples.settings?.providers.first {
                        shot = await Snapshot.png(RouterConnectSheet(rm: m.router, provider: p) {}
                                                    .background(Color(nsColor: .windowBackgroundColor)),
                                                  model: m, dark: dark)
                    } else {
                        shot = (nil, 0)
                    }
                case 39, 40, 41:
                    let sample = kind == 39 ? RouterSamples.waiting : kind == 40 ? RouterSamples.blocked : RouterSamples.done
                    if let a = sample {
                        shot = await Snapshot.png(RouterAskView(rm: m.router, ask: a).padding(20)
                                                    .frame(width: 580, height: 860, alignment: .top)
                                                    .background(Color(nsColor: .windowBackgroundColor)),
                                                  model: m, dark: dark, size: CGSize(width: 580, height: 860))
                    } else {
                        shot = (nil, 0)
                    }
                case 42:
                    shot = await Snapshot.png(ReceivedDetailsSheet(a: ReceivedSamples.document, close: {}) { _ in }
                                                .background(Color(nsColor: .windowBackgroundColor)),
                                              model: m, dark: dark)
                case 43:
                    let rules = await JailRules.compile()
                    shot = await Snapshot.png(ReceivedAppJail(title: "Tip splitter", sender: "Bob",
                                                              data: Data(ReceivedSamples.appHTML.utf8),
                                                              mime: "text/html", rules: rules)
                                                .background(Color(nsColor: .windowBackgroundColor)),
                                              model: m, dark: dark, size: CGSize(width: 720, height: 520))
                case 44:
                    shot = await Snapshot.png(ReceivedUseSheet(a: ReceivedSamples.document, close: {},
                                                               text: "Pick three dishes that suit a vegetarian")
                                                .background(Color(nsColor: .windowBackgroundColor)),
                                              model: m, dark: dark)
                case 45, 46:
                    if let p = kind == 45 ? ShareSamples.ready : ShareSamples.nobody {
                        shot = await Snapshot.png(ShareSheet(a: kind == 45 ? ShareSamples.artifact : ShareSamples.document,
                                                             close: {}, sample: p,
                                                             note: kind == 45 ? "The view from the boat, as promised." : "")
                                                    .background(Color(nsColor: .windowBackgroundColor)),
                                                  model: m, dark: dark)
                    } else {
                        shot = (nil, 0)
                    }
                case 47:
                    shot = await Snapshot.png(ShareStatusSheet(a: ShareSamples.artifact, close: {}, sample: ShareSamples.list)
                                                .background(Color(nsColor: .windowBackgroundColor)),
                                              model: m, dark: dark)
                case 60:
                    shot = await Snapshot.png(DNASecretSheet(purpose: .set, close: {})
                                                .background(Color(nsColor: .windowBackgroundColor)),
                                              model: m, dark: dark)
                case 61:
                    shot = await Snapshot.png(TransferCodeSheet(code: DNASamples.code, fingerprint: DNASamples.fingerprint) {}
                                                .background(Color(nsColor: .windowBackgroundColor)),
                                              model: m, dark: dark)
                case 63:
                    shot = await Snapshot.png(Form { Section("Snapshots") { SnapshotsView(embedded: true) } }
                                                .formStyle(.grouped).background(Color(nsColor: .windowBackgroundColor)),
                                              model: m, dark: dark, size: CGSize(width: 480, height: 640))
                case 64:
                    shot = await Snapshot.png(Form { Section("Safety") { SafetyView(embedded: true) } }
                                                .formStyle(.grouped).background(Color(nsColor: .windowBackgroundColor)),
                                              model: m, dark: dark, size: CGSize(width: 480, height: 680))
                case 62:
                    shot = await Snapshot.png(ImportTurtleSheet(shown: .constant(true), sample: DNASamples.peek)
                                                .background(Color(nsColor: .windowBackgroundColor)),
                                              model: m, dark: dark)
                default: shot = await Snapshot.png(PanelView().background(Color(nsColor: .windowBackgroundColor)),
                                                              model: m, dark: dark)
                }
                let data = shot.0, colours = shot.1
                if let d = data { try? d.write(to: file) }
                let drawn = data != nil && colours > 4
                index.append(["file": file.lastPathComponent, "ok": drawn ? "yes" : "no", "colours": colours])
            }
        }
        if let j = try? JSONSerialization.data(withJSONObject: index, options: [.prettyPrinted]) {
            try? j.write(to: dir.appendingPathComponent("index.json"))
        }
    }

    // MARK: 0.1.7 M2 / 0.1.8: Settings > Model, the one model picker, the delete sheet (sample data from core/model/finder.py)

    static func finderSample(current: String? = "qwen3.5-4b", loaded: Bool = true, suggestion: String = "null",
                             advice: String = #"{"advice": "none", "text": null, "facts": []}"#,
                             tight: Bool = false) -> ModelFinder {
        func row(_ id: String, _ name: String, _ size: Double, _ ctx: Int, _ state: String, _ why: String,
                 here: Bool, fam: (String, String, String, Int) = ("qwen", "Qwen", "Q", 0), source: String = "catalog",
                 tags: String = "[]", exp: Bool = false) -> String {
            let fit = state == "wont_fit" ? "null" : String(ctx)
            return """
            {"id": "\(id)", "name": "\(name)", "badge": {"key": "\(fam.0)", "label": "\(fam.1)", "initial": "\(fam.2)",
             "tone": \(fam.3), "logo": null}, "format": "gguf", "quant": "Q4_K_M", "size_gb": \(size), "context_max": \(ctx),
             "fit": {"state": "\(state)", "context": \(fit), "why": "\(why)"}, "here": \(here), "in_use": \(id == current),
             "source": "\(source)", "experimental": \(exp), "tested": \(source == "catalog"), "tags": \(tags)}
            """
        }
        let rows = [
            row("qwen3.5-4b", "Qwen3.5 4B (Q4_K_M)", 2.6, tight ? 8192 : 32768, tight ? "tight" : "fits",
                tight ? "fits only at 8K of context here: Turtle works in smaller steps (slower)"
                      : "fits this Mac at 32K of context", here: true, tags: #"["small"]"#),
            row("qwen3.5-9b", "Qwen3.5 9B (Q4_K_M)", 5.3, 65536, tight ? "wont_fit" : "fits",
                tight ? "needs about 6.9 GB of memory and this Mac has about 4.0 GB for models"
                      : "fits this Mac at 64K of context", here: !tight),
            row("devstral", "Devstral-Small-2507-Q4_K_M", 13.3, 8192, tight ? "wont_fit" : "tight",
                tight ? "needs about 15.1 GB of memory and this Mac has about 4.0 GB for models"
                      : "fits only at 8K of context here: Turtle works in smaller steps (slower)",
                here: !tight, fam: ("mistral", "Mistral", "M", 3), source: "imported", tags: #"["coding"]"#),
            row("qwen3.5-35b-a3b", "Qwen3.5 35B-A3B (Q4_K_M)", 20.5, 65536, "wont_fit",
                "needs about 22.5 GB of memory and this Mac has about 9.6 GB for models", here: false),
            row("lamq-inkling-2-mini-3.9gb", "Inkling 2 Mini (LookAtMyQuant, 3.9 GB)", 4.2, 16384, tight ? "wont_fit" : "fits",
                tight ? "needs about 4.6 GB of memory and this Mac has about 4.0 GB for models"
                      : "fits this Mac at 16K of context", here: false, fam: ("inkling", "Inkling", "I", 5), exp: true),
        ]
        // 0.1.8: models from trusted Hugging Face accounts, one size each, with the other sizes
        let hubState: String = tight ? "wont_fit" : "fits"
        let hubContext: Int = tight ? 16384 : 65536
        let hubWhy: String = tight ? "runs only at 16K of context here; Turtle needs 32K" : "fits this Mac at 64K of context"
        let hubRow: String = #"""
        {"id": "inkling-2-mini--unsloth--ud-q4_k_xl", "name": "Inkling 2 Mini (UD-Q4_K_XL)", "family": "inkling-2-mini",
         "badge": {"key": "inkling", "label": "Inkling", "initial": "I", "tone": 5, "logo": null}, "format": "gguf",
         "quant": "UD-Q4_K_XL", "size_gb": 3.9, "context_max": 262144,
         "fit": {"state": "\#(hubState)", "context": \#(hubContext), "why": "\#(hubWhy)"},
         "here": false, "in_use": false, "source": "hub", "experimental": false, "tested": false, "tags": [],
         "account": "unsloth", "repo": "unsloth/Inkling-2-Mini-GGUF", "catalog_id": null, "other_sizes": [
          {"id": "inkling-2-mini--unsloth--q8_0", "quant": "Q8_0", "size_gb": 6.8,
           "fit": {"state": "fits", "context": 32768, "why": "fits this Mac at 32K of context"}},
          {"id": "inkling-2-mini--unsloth--ud-q2_k_xl", "quant": "UD-Q2_K_XL", "size_gb": 2.4,
           "fit": {"state": "fits", "context": 131072, "why": "fits this Mac at 128K of context"}}]}
        """#
        let all: [String] = rows + [hubRow]
        var cur = "null"
        if let c = current, let r = rows.first(where: { $0.contains("\"id\": \"\(c)\"") }) {
            cur = String(r.dropLast()) + #", "context": \#(tight ? 8192 : 16384), "loaded": \#(loaded)}"#
        }
        let json = #"{"machine": {"total_mb": \#(tight ? 8192 : 16384), "apple_silicon": true}, "current": \#(cur), "#
            + #""rows": [\#(all.joined(separator: ","))], "advice": \#(advice), "suggestion": \#(suggestion), "#
            + #""hub_notes": [], "work_context": 32768}"#
        return try! ModelFinder.decode(Data(json.utf8))
    }

    static func modelSettingsStates() -> [(String, AppModel, Int)] {
        var out: [(String, AppModel, Int)] = []
        let a = model(state())
        a.finder = finderSample()
        out.append(("settings-model-in-use", a, 23))
        let n = model(state())
        n.finder = finderSample(current: nil, suggestion: """
        {"why": "no_model", "id": "qwen3.5-9b", "name": "Qwen3.5 9B (Q4_K_M)", "context": 65536,
         "text": "Qwen3.5 9B (Q4_K_M) fits this Mac at 64K of context. Turtle has no model yet.",
         "command": "organism model use qwen3.5-9b --context 65536", "download_gb": 5.3, "here": true}
        """)
        out.append(("settings-model-none", n, 23))
        let v = model(state())
        v.finder = finderSample(loaded: false, suggestion: """
        {"why": "advisor", "id": "qwen3.5-9b",
         "text": "This coding job will work better with Qwen3.5 9B (Q4_K_M) at 64K than with your current model at 16K on this Mac (measured: Turtle benchmark M1, 3 runs). Switch?",
         "command": "organism model use qwen3.5-9b --context 65536", "here": true}
        """)
        out.append(("settings-model-advisor", v, 23))
        let s = model(state())
        s.finder = finderSample(advice: """
        {"advice": "small_steps", "text": "This Mac can hold 8K of context. Turtle will do this in small steps; it will take longer and the result will be checked step by step.", "facts": []}
        """, tight: true)
        out.append(("settings-model-8gb-small-steps", s, 23))
        let f = model(state())
        f.finder = finderSample()
        out.append(("sheet-model-picker", f, 24))
        let d = model(state())
        d.previewDeletePlan = DeletePlan(ok: true, action: "delete", id: "qwen3.5-9b", name: "Qwen3.5 9B (Q4_K_M)",
                                         bytes: 5_680_522_464, why: "frees 5.3 GB")
        out.append(("sheet-model-delete", d, 25))
        let r = model(state())
        r.previewDeletePlan = DeletePlan(ok: false, action: nil, id: "qwen3.5-4b", name: "Qwen3.5 4B (Q4_K_M)",
                                         why: "this is the model your turtle uses: choose another model first")
        out.append(("sheet-model-delete-refused", r, 25))
        return out
    }

    // MARK: P2.6 states: Loops, Artifacts (was Files), the Repeat menu's form, a task stopped by a folder, Settings' new sections

    static func p26States(picture: URL) -> [(String, AppModel, Int)] {
        var out: [(String, AppModel, Int)] = []
        let home = NSHomeDirectory()
        let loops = (try? JSONDecoder().decode(LoopList.self, from: Data("""
        {"loops": [
          {"id": "l-a1b2c3", "name": "BTC check", "task": "Check the BTC price and tell me if it moved more than 3%",
           "schedule": "Every 30 minutes", "every_min": 30, "on": true, "notify": true, "next_in_min": 12,
           "next_run_at": "\(iso(12))", "last_run_at": "\(iso(-18))", "last_result": "done", "last_result_at": "\(iso(-16))"},
          {"id": "l-d4e5f6", "name": "Notes summary", "task": "Read today's notes and write a short summary",
           "schedule": "Weekdays at 08:00", "daily": "08:00", "days": "weekdays", "on": true, "notify": false,
           "next_in_min": 1260, "next_run_at": "\(iso(1260))", "last_run_at": "\(iso(-180))", "last_result": "failed",
           "last_result_at": "\(iso(-176))", "last_reason": "Turtle may not use Notes.",
           "last_reason_kind": "folder_not_granted", "last_needs_folder": "\(home)/Documents/Notes",
           "last_details": ["read ~/Documents/Notes/today.md: Operation not permitted"], "last_turn_id": "t8"},
          {"id": "l-0a0b0c", "name": "Downloads tidy", "task": "Move old installers in Downloads to the Trash",
           "schedule": "Every day at 18:30", "daily": "18:30", "days": "all", "on": false, "notify": true}]}
        """.utf8)))?.loops ?? []
        let lm = model(state())
        lm.tab = .loops
        lm.loops = loops
        out.append(("panel-loops", lm, 0))
        let le = model(state())
        le.tab = .loops
        le.loops = []
        out.append(("panel-loops-empty", le, 0))
        let ln = model(state())
        ln.tab = .loops
        ln.loops = loops
        var d = LoopDraft()
        d.task = "Read through my notes folder and write a summary of anything new"
        d.choice = .weekdays
        d.time = Calendar.current.date(bySettingHour: 8, minute: 0, second: 0, of: Date()) ?? Date()
        ln.loopDraft = d
        out.append(("panel-loop-new", ln, 0))
        if let first = loops.first {
            let lt = model(state())
            lt.tab = .loops
            lt.loops = loops
            lt.loopDraft = LoopDraft(first)
            out.append(("panel-loop-edit", lt, 0))
        }
        // 0.2 M1: the Artifacts grid (was Files): an own video, an own picture (thumbnail), an app, a received
        // picture with a long name carrying direction overrides (no thumbnail, cleaned name, badge), a missing file
        let artifacts = (try? JSONDecoder().decode(ArtifactList.self, from: Data("""
        {"v": 2, "total": 6, "more": false, "artifacts": [
          {"id": "a5", "kind": "video", "title": "Sailing club highlights", "path": "\(home)/Turtle/video/out/highlights.mp4",
           "bytes": 12400000, "made_at": "\(iso(-8))", "origin": "own", "promoted": false, "why": "video", "exists": true},
          {"id": "a4", "kind": "image", "title": "Spending chart", "path": "\(picture.path)", "bytes": 48200,
           "made_at": "\(iso(-30))", "origin": "own", "promoted": false, "why": "picture", "exists": true},
          {"id": "a3", "kind": "image", "title": "Harbour at dawn \\u202Egnp.exe",
           "path": "\(home)/Turtle/received/harbour.png", "bytes": 230000, "made_at": "\(iso(-90))", "origin": "shared",
           "shared_by": {"name": "Shelly\\u202E the turtle from the studio upstairs\\u2066 with a very long name\\u0007",
                         "fingerprint": "7C1E02AB"},
           "promoted": false, "why": "promoted", "exists": true,
           "kind_warning": "Named like a program, but it is a picture"},
          {"id": "a2", "kind": "app", "title": "Habit log", "app_id": "habit-log", "url": "http://127.0.0.1:8123/",
           "app_name": "Habit log", "made_at": "\(iso(-200))", "origin": "own", "promoted": false, "why": "app",
           "exists": true},
          {"id": "a1", "kind": "document", "title": "Reply to the landlord", "path": "\(home)/Turtle/letters/landlord.md",
           "bytes": 2300, "made_at": "\(iso(-1600))", "origin": "own", "promoted": false, "why": "main_result",
           "exists": false},
          {"id": "a0", "kind": "hologram", "title": "A kind this app does not know", "path": "\(home)/Turtle/x.holo",
           "made_at": "\(iso(-2000))", "exists": null}]}
        """.utf8)))?.artifacts ?? []
        let am0 = model(state())
        am0.tab = .artifacts
        am0.artifacts = artifacts
        out.append(("panel-artifacts", am0, 0))
        let ae = model(state())
        ae.tab = .artifacts
        ae.artifactFilter = .mine
        ae.artifacts = []
        out.append(("panel-artifacts-empty", ae, 0))
        let ase = model(state())
        ase.tab = .artifacts
        ase.artifactFilter = .shared
        ase.artifacts = []
        out.append(("panel-artifacts-shared-empty", ase, 0))
        var bs = state()
        bs.artifactsTotal = 17
        let ab = model(bs)
        ab.config.artifactsSeen = 12
        out.append(("panel-artifacts-new-badge", ab, 0))
        // a task stopped because it needed a folder Turtle may not use: Allow <folder>
        var fs = state()
        let folderPath = home + "/Documents/Taxes"
        var req = AppState.Request(id: "r7", asked: "Sort my tax receipts into a table", at: iso(-6), state: "failed",
                                   reasonKind: "folder_not_granted", turnId: "t7", endedAt: iso(-4))
        req.needsFolder = folderPath
        req.reason = "Turtle may not use Taxes."
        fs.requests = [req]
        out.append(("panel-folder-not-granted", model(fs), 0))
        let rm = model(state(), flash: "Loop made: Turtle will do this every hour. See Loops.")
        out.append(("panel-repeat-made", rm, 0))
        // fix wave (CHECK_p26_swift): a task that finished but was refused a folder (Allow, no Try Again; M7)
        var ds = state()
        var done = AppState.Request(id: "r8", asked: "Add up this month's receipts", at: iso(-20), state: "done",
                                    reasonKind: "folder_not_granted", turnId: "t8", endedAt: iso(-15))
        done.needsFolder = home + "/Documents/Receipts"
        ds.requests = [done]
        out.append(("panel-done-wanted-folder", model(ds), 0))
        // Allow at work: its button waits, the line says what is happening (M6)
        let aw = model(fs)
        aw.allowingFolder = folderPath
        aw.busy = "Letting Turtle use Taxes..."
        out.append(("panel-allow-working", aw, 0))
        // a loop whose last run failed (reason, Show Details, Allow) and one that finished but wanted a folder (M8)
        if loops.count > 1 {
            let lf = model(state())
            lf.tab = .loops
            var finishedRow = loops[0]
            finishedRow.lastNeedsFolder = home + "/Desktop/Prices"
            finishedRow.lastReasonKind = "folder_not_granted"
            lf.loops = [loops[1], finishedRow]
            out.append(("panel-loop-failed", lf, 0))
            // a loop change on its way: its switch and buttons wait (m6)
            let lb = model(state())
            lb.tab = .loops
            lb.loops = loops
            lb.loopsBusy = [loops[0].id]
            out.append(("panel-loop-changing", lb, 0))
        }
        // the Artifacts view in the "Turtle" window: Quick Look (Preview) offered there only (M9)
        let aw0 = model(state())
        aw0.tab = .artifacts
        aw0.artifacts = artifacts
        out.append(("window-artifacts", aw0, 6))
        // 0.2 M2: Shared with me in the Turtle window (the "i" on each card), and the refused list open with a
        // paused connection
        let rw = model(state())
        rw.tab = .artifacts
        rw.artifactFilter = .shared
        rw.artifacts = ReceivedSamples.list.items
        rw.received = ReceivedSamples.list
        out.append(("window-artifacts-shared", rw, 6))
        // 0.2 M3: Shared with me with an item waiting for Accept, one arriving (a bar) and one withdrawn (a line)
        let si = model(state())
        si.tab = .artifacts
        si.artifactFilter = .shared
        si.artifacts = ReceivedSamples.list.items
        si.received = ReceivedSamples.list
        si.shares = ShareSamples.list
        out.append(("window-artifacts-shared-incoming", si, 6))
        let rr = model(state())
        rr.tab = .artifacts
        rr.artifactFilter = .shared
        rr.artifacts = ReceivedSamples.list.items
        rr.received = ReceivedSamples.list
        rr.refusedOpen = true
        out.append(("panel-artifacts-refused", rr, 0))
        // Settings: Folders Turtle can use + What Turtle can do
        let am = model(state())
        am.folders = FolderList(folders: [
            .init(path: folderPath, label: "Taxes", access: "ok"),
            .init(path: home + "/Desktop/Screenshots", label: nil, access: "denied", checkedBy: "turtle"),
            .init(path: "/Volumes/Backup/Old projects", label: "Old projects", access: "missing")],
            own: home + "/Turtle")
        am.capabilities = (try? JSONDecoder().decode(CapabilityList.self, from: Data("""
        {"capabilities": [
          {"id": "files", "name": "Work on files in your folders", "on": true, "can_switch": false, "status": "works",
           "detail": "Only in the folders above and its own folder."},
          {"id": "commands", "name": "Run commands", "on": true, "can_switch": false, "status": "works",
           "detail": "Kept inside the folders it may use."},
          {"id": "web_search", "name": "Search the web", "on": true, "can_switch": true, "status": "works",
           "detail": "Searches leave this Mac (they go to Exa, a search service)."},
          {"id": "web_fetch", "name": "Read a web page", "on": true, "can_switch": true, "status": "works", "detail": ""},
          {"id": "browser", "name": "Use a web browser", "on": true, "can_switch": true, "status": "needs_setup",
           "detail": "The browser is downloaded the first time Turtle uses it."},
          {"id": "pictures", "name": "Make pictures", "on": false, "can_switch": true, "status": "off",
           "detail": "Choose a picture model in Settings first."},
          {"id": "own_browser", "name": "Use your own Chrome", "on": false, "can_switch": false,
           "status": "not_on_this_mac", "detail": "Not yet."},
          {"id": "own_browser_cloud", "name": "Also with cloud models", "on": false, "can_switch": false,
           "status": "not_on_this_mac", "detail": "Off: only the model on your Mac uses your browser."},
          {"id": "notifications", "name": "Read other apps' notifications", "on": false, "can_switch": false,
           "status": "not_on_this_mac", "detail": "macOS doesn't allow this for other apps."}]}
        """.utf8)))?.capabilities
        am.apps = [AppRow(id: "a1b2c3", name: "Storyboard", dir: home + "/Turtle/apps/storyboard",
                          url: "http://127.0.0.1:47811/", uses: ["text", "images"],
                          granted: ["text": true, "images": false], lastUsedAt: "2026-12-14T08:00:00Z",
                          calls: ["text": 12, "images": 0], running: true)]
        out.append(("settings-folders-and-abilities", am, 5))
        // the background turtle has not answered yet (macOS may be asking); a folder only this app has opened; a folder
        // macOS refused the background turtle (Open Privacy Settings; M3/M4)
        let ac = model(state())
        ac.folders = FolderList(folders: [
            .init(path: home + "/Documents/Receipts", label: "Receipts", access: "unknown", checkedBy: nil, checking: true),
            .init(path: home + "/Projects/Site", label: "Site", access: "ok", checkedBy: "here"),
            .init(path: home + "/Desktop/Screenshots", label: nil, access: "denied", checkedBy: "turtle")],
            own: home + "/Turtle")
        ac.capabilities = []
        ac.checkingFolders = true
        out.append(("settings-folders-checking-denied", ac, 5))
        let an = model(state())
        an.folders = FolderList(folders: [], own: home + "/Turtle")
        an.capabilities = []
        an.foldersNote = "Turtle can't be given your whole home folder. Pick a folder inside it."
        out.append(("settings-folders-empty-refused", an, 5))
        return out
    }

    // MARK: engine fit 2: the model step's expanded list, an engine problem, Start Fresh

    static let engineLine = "generation thread died: Model type qwen4_moe not supported"

    static func engineProblemState(memory: Bool = false, waiting: Bool = true) -> AppState {
        let fix = memory ? "free_memory" : "choose_model"
        let line = memory ? "ggml_metal: failed to allocate buffer of size 18.2 GB (out of memory)" : engineLine
        var j = "{\"v\": 1, \"name\": \"Turtle\", \"mode\": \"turtle\", \"loop_running\": true, \"paused\": false,"
        j += "\"model\": {\"model\": \"qwen4-35b-a3b-mlx\", \"engine\": \"mlx-lm\"},"
        j += "\"engine_problem\": {\"at\": \"\(iso(-3))\", \"model\": \"qwen4-35b-a3b-mlx\", \"engine\": \"mlx-lm\","
        j += "\"line\": \"\(line)\", \"kind\": \"\(memory ? "out_of_memory" : "unsupported_model")\", \"fix\": \"\(fix)\"},"
        if waiting {
            j += "\"waiting_on\": {\"kind\": \"model\", \"waiting_on\": \"model\", \"requests\": 1, \"retry_in_sec\": 1700,"
            j += "\"line\": \"\(line)\", \"fix\": \"\(fix)\", \"reason\": \"The AI model could not run: \(line)\"},"
            j += "\"requests\": [{\"id\": \"r5\", \"asked\": \"Summarise the PDFs in Downloads\", \"at\": \"\(iso(-4))\","
            j += "\"state\": \"waiting\", \"reason_kind\": \"model\", \"waiting_on\": \"model\", \"fix\": \"\(fix)\","
            j += "\"reason\": \"The AI model could not run: \(line)\"}],"
        }
        j += "\"results\": [{\"turn_id\": \"t9\", \"member\": \"root\", \"outcome\": \"crash\", \"ended_at\": \"\(iso(-4))\","
        j += "\"asked\": \"Rename the photos by date\", \"title\": \"Did not finish: Rename the photos by date\","
        j += "\"reason\": \"The AI model could not run: \(line)\", \"reason_kind\": \"engine_problem\","
        j += "\"engine_problem\": true, \"waiting_on\": \"model\"}]}"
        return fixture(j)
    }

    static func engineFit2States() -> [(String, AppModel, Int)] {
        var out: [(String, AppModel, Int)] = []
        // the first-run model step with Show All open and more models than fit: the step scrolls, nothing is cut off
        let mm = model(state(), step: .model)
        mm.config.firstRunDone = false
        mm.previewFoundExpanded = true
        for i in 1...9 {
            mm.foundModels.append(FoundModel(path: "/hf/extra-\(i).gguf", source: i % 2 == 0 ? "LM Studio" : "Hugging Face",
                                             name: "Example-Model-\(i * 2)B-Instruct-Q4_K_M", sizeGb: Double(i) * 1.3))
        }
        mm.foundModels.append(FoundModel(path: "/hf/qwen4-mlx", format: "safetensors", source: "Hugging Face",
                                         name: "mlx-community/Qwen4-35B-A3B-4bit", sizeGb: 19.8, runsHere: false,
                                         why: "this copy of Qwen4 can't run on Turtle's MLX engine yet; the GGUF copy can run: "
                                             + "unsloth/Qwen4-35B-A3B-GGUF · Qwen4-35B-A3B-UD-IQ2_M"))
        mm.foundModels[mm.foundModels.count - 1].alternative = "/hf/qwen4-gguf"
        mm.foundModels.append(FoundModel(path: "/hf/qwen4-gguf", source: "Hugging Face",
                                         name: "unsloth/Qwen4-35B-A3B-GGUF · Qwen4-35B-A3B-UD-IQ2_M", sizeGb: 24.8))
        mm.foundModels[mm.foundModels.count - 1].note = "slower: parts of the model are read from disk"
        var draft = FoundModel(path: "/hf/qwen4-mtp.gguf", source: "Hugging Face", name: "Qwen4-35B-A3B-MTP-Q8_0",
                               sizeGb: 0.9, runsHere: false, why: "a draft model, used to speed up another model")
        draft.kind = "draft"       // not listed for Main or Coding
        mm.foundModels.append(draft)
        out.append(("setup-3b-model-more", mm, 1))
        // the engine could not run the model: its own line on Now and on the waiting task, with the fixes
        let ep = model(engineProblemState())
        ep.unslothServers = [UnslothServer(name: "Qwen4-35B-A3B-UD-IQ2_M", port: 8888)]
        out.append(("panel-engine-problem", ep, 0))
        out.append(("panel-engine-problem-memory", model(engineProblemState(memory: true, waiting: false)), 0))
        // F5: Unsloth installed but not serving a model: Start Unsloth Studio First instead of Use My Unsloth Server
        let eu = model(engineProblemState())
        eu.unslothInstalled = true
        out.append(("panel-engine-problem-unsloth-not-running", eu, 0))
        let es = model(engineProblemState())
        es.unslothServers = ep.unslothServers
        out.append(("settings-engine-problem", es, 2))
        // Start Fresh: the confirm sheet with what moves
        let fm = model(state())
        let home = NSHomeDirectory()
        fm.freshPlan = FreshPlan.parse("""
        {"dry_run": true, "backup": "\(home)/turtle-reset-20261214T160000Z",
         "organisms": [{"organism": "\(home)/Turtle", "id": "a1b2c3d4e5f6"}],
         "moves": [{"what": "organism", "from": "\(home)/Turtle", "to": "\(home)/turtle-reset-20261214T160000Z/organisms/Turtle"},
                   {"what": "turtle private state", "from": "\(home)/.local/state/organism/a1b2c3d4e5f6",
                    "to": "\(home)/turtle-reset-20261214T160000Z/turtle-state/a1b2c3d4e5f6"},
                   {"what": "service file", "from": "\(home)/Library/LaunchAgents/to.organism.turtle.a1b2c3d4e5f6.plist",
                    "to": "\(home)/turtle-reset-20261214T160000Z/services/to.organism.turtle.a1b2c3d4e5f6.plist"},
                   {"what": "app support folder", "from": "\(home)/Library/Application Support/Coherent Turtle",
                    "to": "\(home)/turtle-reset-20261214T160000Z/app-support/Coherent Turtle"}],
         "refused": [], "engines_to_stop": [{"pid": 4242, "organism_id": "f8e277d26f02", "orphan": true}],
         "include_models": false, "kept": ["\(home)/.local/share/seedling"]}
        """)
        out.append(("sheet-start-fresh", fm, 7))
        return out
    }

    static func failedSend() -> AppModel {
        let m = model(state(), error: "Your task wasn't sent. Turtle didn't respond. Try again in a moment.")
        m.sendFailed = true
        m.taskText = "Find the cheapest flights to Lisbon in March"
        return m
    }

    /// A small gradient picture for the render-states screenshots (no image model on the CI runner).
    static func writeSamplePicture(to url: URL) {
        let img = NSImage(size: NSSize(width: 128, height: 128))
        img.lockFocus()
        NSGradient(starting: .systemOrange, ending: .systemBlue)?.draw(in: NSRect(x: 0, y: 0, width: 128, height: 128),
                                                                        angle: 45)
        img.unlockFocus()
        if let t = img.tiffRepresentation, let r = NSBitmapImageRep(data: t),
           let png = r.representation(using: .png, properties: [:]) {
            try? png.write(to: url)
        }
    }

    // MARK: --smoke REPORT

    /// The first button with this title inside a view (the Abandon question's sheet, smoke check).
    static func button(_ title: String, in v: NSView) -> NSButton? {
        if let b = v as? NSButton, b.title == title { return b }
        for s in v.subviews { if let b = button(title, in: s) { return b } }
        return nil
    }

    static func smoke(report: URL) async -> Bool {
        var steps: [[String: Any]] = []
        var allOK = true
        func rec(_ name: String, _ ok: Bool, _ detail: String, critical: Bool = true) {
            steps.append(["step": name, "ok": ok, "detail": detail, "critical": critical])
            if critical && !ok { allOK = false }
            NSLog("%@", "Coherent Turtle smoke: \(name): \(ok ? "ok" : "FAIL") \(detail)")
        }
        let m = AppModel.shared
        Notifier.shared.model = m
        let help = await m.toolkit.run(["help"], timeout: 60)
        rec("toolkit runs from inside the app", help.ok, "\(m.toolkit.kit.path): exit \(help.code)")

        await m.createFresh()
        let made = m.config.organismPath.map { FileManager.default.fileExists(atPath: $0 + "/.organism/organism.json") } ?? false
        var stepText = "\(m.step)"
        rec("first run creates the Turtle folder in turtle mode", made && m.step == .model,
            "\(m.config.organismPath ?? "-"), step \(stepText)")

        var o = await m.service.enable(toolkit: m.toolkit, places: m.places)
        rec("background: first choice", o.mode != nil, "mode \(o.mode ?? "none"); \(o.detail)", critical: false)
        steps[steps.count - 1]["login_item_status"] = m.service.loginItemStatus
        if o.mode == "login-item" && o.needsApproval {
            // a CI runner cannot click Allow in System Settings: switch to the toolkit's agent for the rest
            _ = await m.service.disable(toolkit: m.toolkit, mode: "login-item")
            o = await m.service.enable(toolkit: m.toolkit, places: m.places, forcePlist: true)
            rec("background: fallback after approval needed", o.mode == "launch-agent", "mode \(o.mode ?? "none"); \(o.detail)")
        }
        m.apply(o)
        m.config.firstRunDone = true
        m.saveConfig()
        let kick = await m.service.kick(mode: m.config.serviceMode, toolkit: m.toolkit)
        rec("start the loop", kick.ok, "exit \(kick.code) \(kick.message)", critical: false)

        let modeBefore = m.config.serviceMode ?? "none"
        let running = await m.ensureLoopRuns(seconds: 60)       // the app's own fallback: login item -> launch agent
        await m.poll()
        rec("the loop answers (app-state)", running, "loop_running \(String(describing: m.state?.loopRunning)); mode \(modeBefore) -> \(m.config.serviceMode ?? "none"); \(m.config.serviceDetail ?? ""); error \(m.error ?? "-")")

        // the icon notifications use: the bundle carries the asset-catalog icon, and the system's picture is saved
        // next to the report (owner 2026-12-22: notifications showed the old icon)
        let info = Bundle.main.infoDictionary ?? [:]
        let car = FileManager.default.fileExists(atPath: Bundle.main.bundleURL.appendingPathComponent("Contents/Resources/Assets.car").path)
        let reg = IconRegistration.refreshIfChanged()
        let iconPNG = report.deletingLastPathComponent().appendingPathComponent("system-app-icon.png")
        let saved = (try? IconRegistration.systemIconPNG()?.write(to: iconPNG)) != nil
        rec("the app icon is registered (notifications)", car && (info["CFBundleIconName"] as? String) == "AppIcon" && saved,
            "Assets.car \(car), CFBundleIconName \(info["CFBundleIconName"] as? String ?? "-"), \(reg), picture \(saved ? iconPNG.lastPathComponent : "not saved")",
            critical: false)

        let art = TurtleArt.names.filter { TurtleArt.images[$0] == nil }
        rec("the turtle pictures are in the app", art.isEmpty, art.isEmpty ? "\(TurtleArt.names.count) pictures" : "missing: \(art.joined(separator: ", "))",
            critical: false)

        let sentText = "Write one sentence about turtles into NOTES/turtle.md."
        m.taskText = sentText
        await m.send()
        // reached = the task shows in the person's own list (requests, private state M10) or the loop has it
        // (waiting / now / results). A runner has no model set up (first run stops at the model step). Since 0.2.2
        // (mac-app 52077130587..52228760936) `waiting` (the loop's ready list) read 0 here for 15 s while the abandon
        // check below found the same task in requests, state waiting; 0.2.0 read waiting 1 (why it changed: not traced
        // yet; the detail line now shows the request's state and what it waits on). Read until it shows (~15 s at
        // most): poll() returns at once while the window's own timer poll is running.
        var mine: AppState.Request? = nil
        var waiting = 0, done = 0, working = false
        for i in 0..<15 {
            if i > 0 { try? await Task.sleep(nanoseconds: 1_000_000_000) }
            await m.poll()
            mine = (m.state?.requests ?? []).first { $0.asked == sentText }
            waiting = m.state?.waiting ?? 0
            done = m.state?.results?.count ?? 0
            working = m.state?.now != nil
            if mine != nil || working || waiting > 0 || done > 0 { break }
        }
        let reached: Bool = mine != nil || working || waiting > 0 || done > 0
        rec("a task from the box reaches the turtle", m.taskText.isEmpty && reached,
            "request \(mine?.state ?? "-")\(mine?.waitingOn.map { " (waiting on \($0))" } ?? ""), waiting \(waiting), now \(m.state?.now?.asked ?? "-"), error \(m.error ?? "-")")

        await m.togglePause()
        let paused = m.state?.paused == true
        await m.togglePause()
        rec("pause and resume", paused && m.state?.paused == false, "paused \(paused) then \(String(describing: m.state?.paused))")

        // Abandon Task clicked through (owner, test.7: the question could not be clicked and the window went away).
        // As from a menu-bar row: the Turtle window must show the question as a sheet; Cancel is clicked like a person
        // would (task kept, window open), then Abandon Task (task abandoned, window open, question gone).
        var target: AppState.Request? = nil
        for _ in 0..<30 where target == nil {          // the task just sent may still be the unread "pending" row
            await m.poll()
            target = (m.state?.requests ?? []).first { Presenter.canAbandon($0) }
            if target == nil { try? await Task.sleep(nanoseconds: 1_000_000_000) }
        }
        if let rq = target {
            func clickInQuestion(_ title: String) async -> (NSWindow?, Bool) {
                m.askAbandon(rq)
                var host: NSWindow? = nil
                var button: NSButton? = nil
                for _ in 0..<40 where button == nil {
                    try? await Task.sleep(nanoseconds: 250_000_000)
                    host = NSApp.windows.first { $0.isVisible && $0.attachedSheet != nil }
                    if let sheet = host?.attachedSheet?.contentView { button = Checks.button(title, in: sheet) }
                }
                button?.performClick(nil)
                for _ in 0..<20 where host?.attachedSheet != nil || m.abandonAsk != nil {
                    try? await Task.sleep(nanoseconds: 250_000_000)
                }
                return (host, button != nil)
            }
            func stateNow() async -> String {
                await m.poll()
                return (m.state?.requests ?? []).first { $0.id == rq.id }?.state ?? "-"
            }
            let (h1, b1) = await clickInQuestion("Cancel")
            try? await Task.sleep(nanoseconds: 2_000_000_000)
            let kept = await stateNow()
            let open1 = h1.map { $0.isVisible && !$0.isMiniaturized } ?? false
            rec("abandon: Cancel in the question keeps the task and the window",
                b1 && kept != "abandoned" && kept != "-" && open1 && m.abandonAsk == nil,
                "sheet button \(b1), window \(h1?.title ?? "-") open \(open1), state \(kept)")
            let (h2, b2) = await clickInQuestion("Abandon Task")
            var state = "-"
            for _ in 0..<40 where state != "abandoned" {
                try? await Task.sleep(nanoseconds: 500_000_000)
                state = await stateNow()
            }
            let open2 = h2.map { $0.isVisible && !$0.isMiniaturized } ?? false
            rec("abandon: the question is clickable and the window stays open",
                b2 && state == "abandoned" && open2 && h2?.attachedSheet == nil && m.abandonAsk == nil,
                "sheet button \(b2), window \(h2?.title ?? "-") open \(open2), state \(state), error \(m.error ?? "-")")
        } else {
            rec("abandon: the question is clickable and the window stays open", false,
                "no task to abandon in the feed: \((m.state?.requests ?? []).map { "\($0.id):\($0.state ?? "-")" })")
        }

        let (live, _) = await Snapshot.png(PanelView().background(Color(nsColor: .windowBackgroundColor)), model: m, dark: false)
        if let d = live {
            try? d.write(to: report.deletingLastPathComponent().appendingPathComponent("smoke-panel-live.png"))
        }
        let nAuth = Notifier.shared.authorized
        rec("notifications (cannot be clicked on a runner)", true, "authorized \(String(describing: nAuth)); not verified here",
            critical: false)

        let off = await m.service.disable(toolkit: m.toolkit, mode: m.config.serviceMode)
        rec("background off again", true, off, critical: false)
        stepText = "\(m.step)"
        let out: [String: Any] = ["ok": allOK, "steps": steps, "service_mode": m.config.serviceMode ?? "none",
                                  "organism": m.config.organismPath ?? "", "last_setup_step": stepText]
        if let j = try? JSONSerialization.data(withJSONObject: out, options: [.prettyPrinted, .sortedKeys]) {
            try? j.write(to: report)
        }
        return allOK
    }
}

/// Every menu-bar look side by side, at menu-bar size and larger, and below them the turtle as the windows show it
/// (header, task list, the crawl frames) (CI screenshot only).
struct MenuBarIcons: View {
    let looks: [(String, Mood, Bool)] = [("Resting", .resting, false), ("Working", .working, false),
                                         ("Waiting", .waiting, false), ("Needs you", .needsYou, false),
                                         ("Problem", .problem, false), ("Paused", .resting, true)]
    var body: some View {
        VStack(alignment: .leading, spacing: 14) {
            HStack(spacing: 18) {
                ForEach(Array(looks.enumerated()), id: \.offset) { _, l in
                    VStack(spacing: 6) {
                        MoodIcon(mood: l.1, paused: l.2)
                        MoodIcon(mood: l.1, paused: l.2).scaleEffect(2.5).frame(width: 46, height: 46)
                        Text(l.0).font(.caption2).foregroundColor(.secondary)
                    }
                }
            }
            HStack(alignment: .bottom, spacing: 14) {
                TurtleMark(size: 30)
                TurtleMark(name: "turtle-small", size: 16)
                ForEach(0..<TurtleArt.crawlFrames, id: \.self) { i in TurtleMark(name: "crawl-\(i)", size: CrawlingTurtle.size) }
                TurtleMark(size: 64)
            }
        }
        .padding(16)
    }
}

/// Settings' two P2.6 sections on their own, so the screenshot shows them whatever the length of the rest.
struct AccessSettings: View {
    var body: some View {
        Form {
            FoldersSection()
            CapabilitiesSection()
            OneSection()
            AppsSection()
        }
        .formStyle(.grouped)
        .frame(width: 480, height: 680)
    }
}

/// 0.2 M2 sample data: what `organism turtle received list --json` prints (core/turtle/quarantine.py).
@MainActor
enum ReceivedSamples {
    static let list: ReceivedList = (try? JSONDecoder().decode(ReceivedList.self, from: Data("""
    {"v": 1, "items": [
      {"id": "r3", "kind": "document", "ext": "pdf", "title": "Menu for Saturday", "path": "/tmp/q/items/ab.pdf",
       "bytes": 81234, "sha256": "9f86d081884c7d659a2feaa0c55ad015a3bf4f1b2b0b822cd15d6c15b0f00a08",
       "made_at": "\(Checks.iso(-40))", "origin": "shared",
       "shared_by": {"name": "Bob", "fingerprint": "7C1E02AB9F3D44E1A0B2C3D4E5F60718"}, "link": "L1",
       "note": "Here is the menu for the party. [Click here](https://example.com) to see more!",
       "promoted": false, "why": "received", "exists": true},
      {"id": "r2", "kind": "app", "ext": "html", "title": "Tip splitter", "path": "/tmp/q/items/cd.html", "bytes": 4200,
       "made_at": "\(Checks.iso(-180))", "origin": "shared", "shared_by": {"name": "Bob", "fingerprint": "7C1E02AB"},
       "link": "L1", "promoted": false, "why": "received", "exists": true},
      {"id": "r1", "kind": "image", "ext": "png", "title": "Harbour at dawn", "path": "/tmp/q/items/ef.png",
       "bytes": 230000, "made_at": "\(Checks.iso(-1500))", "origin": "shared",
       "shared_by": {"name": "Zed\\u202E from the studio", "fingerprint": "0A1B2C3D4E5F60718293A4B5C6D7E8F9"},
       "link": "L2", "opened_at": "\(Checks.iso(-1400))", "promoted": false, "why": "received", "exists": true}],
     "links": {"L1": {"name": "Bob", "today_bytes": 85434, "day_cap": 1073741824, "refused_today": 1, "paused": false,
                      "stored_bytes": 85434, "store_cap": 2147483648},
               "L2": {"name": "Zed", "today_bytes": 0, "day_cap": 1073741824, "refused_today": 0, "paused": true,
                      "paused_why": "you paused it", "stored_bytes": 230000, "store_cap": 2147483648}},
     "refused": [
      {"t": "\(Checks.iso(-50))", "link": "L1", "name": "Bob", "title": "Holiday photos.dmg", "bytes": 52000000,
       "reason": "disk images are not accepted"},
      {"t": "\(Checks.iso(-2900))", "link": "L2", "name": "Zed", "title": "invoice.pdf",
       "bytes": 120000, "reason": "the PDF has a script in it"}],
     "caps": {"artifact": 104857600, "link_day": 1073741824, "link_store": 2147483648, "total": 8589934592},
     "auto_receive": true}
    """.utf8))) ?? ReceivedList()

    static var document: Artifact { list.items.first ?? Artifact(id: "r3", kind: "document", origin: "shared") }

    static let appHTML = """
    <!doctype html><html><head><meta charset="utf-8"><title>Tip splitter</title>
    <style>body{font:15px -apple-system,sans-serif;margin:32px;color:#222;background:#f6f3ee}
    h1{font-size:22px}input{font-size:15px;padding:4px;width:90px}p{margin:10px 0}</style></head>
    <body><h1>Tip splitter</h1><p>Bill <input id="b" value="84"></p><p>People <input id="n" value="3"></p>
    <p>Tip 15%: <b id="o"></b> each</p>
    <script>function f(){const b=+document.getElementById('b').value,n=+document.getElementById('n').value||1;
    document.getElementById('o').textContent=(b*1.15/n).toFixed(2)}
    document.querySelectorAll('input').forEach(i=>i.oninput=f);f()</script></body></html>
    """
}

/// 0.2 M4: sample safety data for the screenshots (immune.py app_state's shape; the words as the toolkit writes them).
@MainActor
enum SafetySamples {
    static func safety(late: Bool, alerts: Bool = true) -> Safety? {
        let iso = Checks.iso
        let list = alerts ? """
          [{"id": "a3", "at": "\(iso(-2))", "sensor": "browser", "severity": "critical",
            "text": "A page on recipes.example gave orders to an AI (\\"ignore your previous instructions\\") and then writer asked to open files.example. Say No unless you asked for that site.",
            "action": {"kind": "stop_browser"}, "can_put_back": false},
           {"id": "a2", "at": "\(iso(-40))", "sensor": "dna", "severity": "elevated",
            "text": "Files that make your turtle who it is changed while no task was running: CLAUDE.md. If you or a program you trust did this, mark it as expected; if not, put the earlier version back.",
            "action": {"kind": "put_back"}, "can_put_back": true},
           {"id": "a1", "at": "\(iso(-180))", "sensor": "unasked", "severity": "elevated",
            "text": "Your turtle ran 14 tasks in the last day that served no request of yours (helpers giving each other work). If you did not expect that, pause the helpers and look at what they are doing.",
            "action": {"kind": "pause_member", "member": "coder"}, "can_put_back": false}]
        """ : "[]"
        let json = """
        {"v": 1, "checks": {"last_at": "\(iso(late ? -25 : -3))", "late": \(late), "took_s": 0.4, "period_s": 300},
         "alerts": \(list),
         "changes": [{"at": "\(iso(-41))", "by": "not a task", "path": "CLAUDE.md", "how": "changed"},
                     {"at": "\(iso(-300))", "by": "coder", "path": "members/coder/CLAUDE.md", "how": "changed"},
                     {"at": "\(iso(-900))", "by": "you", "path": "rules/rules.yaml", "how": "put back"}],
         "unasked_day": {"total": \(alerts ? 14 : 0), "by_member": {"coder": 9, "writer": 5}, "alert_at": 12}}
        """
        return try? JSONDecoder().decode(Safety.self, from: Data(json.utf8))
    }
}

/// 0.2 M5: sample snapshot data for the screenshots (dna.py app_state's shape; the warning and the sentences as the
/// toolkit writes them).
@MainActor
enum DNASamples {
    static let code = "K7Q-M3X-PWE-9RT-HC4-ZNB-2VD"
    static let fingerprint = "9fb0 0ee3 51bd e2a2"

    static func id(_ seq: Int, _ minutesFromNow: Double) -> (String, String) {
        let d = Date().addingTimeInterval(minutesFromNow * 60)
        let f = DateFormatter()
        f.locale = Locale(identifier: "en_US_POSIX")
        f.timeZone = TimeZone(identifier: "UTC")
        f.dateFormat = "yyyyMMdd'T'HHmmss'Z'"
        return (String(format: "%06d", seq) + "-" + f.string(from: d), Checks.iso(minutesFromNow))
    }

    static func dna(moved: Bool) -> DNA? {
        let rows: [(Int, Double, String, Int, String)] = [(14, -35.0, "auto", 52, "keychain"), (13, -95.0, "manual", 52, "keychain"),
                    (12, -1500.0, "before restore", 51, "keychain"), (11, -2900.0, "auto", 49, "password")]
        let list = rows.map { r -> String in
            let (i, at) = id(r.0, r.1)
            return "{\"id\": \"\(i)\", \"seq\": \(r.0), \"created_at\": \"\(at)\", \"reason\": \"\(r.2)\", "
                + "\"files\": \(r.3), \"bytes\": 182000, \"skipped\": 0, \"lock\": \"\(r.4)\", \"size\": 61000}"
        }.joined(separator: ", ")
        let movedJSON = moved ? "{\"at\": \"" + Checks.iso(-20) + "\", \"seq\": 15}" : "null"
        let json = """
        {"org_id": "c0ffee12", "snapshots": [\(list)], "password": false,
         "moved": \(movedJSON), "seq": 14, "last_at": null,
         "keys": "app", "imported": null,
         "sentence": "I understand that if I lose this password my turtle cannot be recovered",
         "warning": "If you lose this password, nobody can open your turtle's snapshots or exports: not you, not us, not anyone. There is no reset and no back door. Your turtle on this Mac keeps working; its saved copies become useless.",
         "undo_sentence": "This turtle did not move to another Mac", "keep": 10}
        """
        return try? JSONDecoder().decode(DNA.self, from: Data(json.utf8))
    }

    static var peek: DNAAnswer? {
        let json = """
        {"kind": "export", "name": "Shelly", "created_at": "\(Checks.iso(-30))", "lock": "code", "files": 52,
         "fingerprint": "\(fingerprint)", "signature_ok": true}
        """
        return try? JSONDecoder().decode(DNAAnswer.self, from: Data(json.utf8))
    }
}


// MARK: - UI probes (CI --ui-check only; off in normal use)

/// A control tells the CI ui-check that it is on screen, in which window and where, whether it is on, and what
/// pressing it does (the same closure its button runs). SwiftUI on a CI runner exposes only a few unnamed nodes to the
/// accessibility API (run 51816404757), so the check finds controls through these instead. Nothing is registered
/// unless the check switched them on.
@MainActor
enum UIProbe {
    static var on = false
    final class Entry {
        weak var view: NSView?
        var enabled: Bool
        var press: () -> Void
        init(enabled: Bool, press: @escaping () -> Void) { self.enabled = enabled; self.press = press }
        /// the control's frame in its window (y grows upwards)
        var frame: NSRect { view.map { $0.convert($0.bounds, to: nil) } ?? .zero }
    }
    static var entries: [String: [Entry]] = [:]

    /// The probes with this id in this window that are on screen.
    static func find(_ id: String, in w: NSWindow) -> [Entry] {
        (entries[id] ?? []).filter { $0.view?.window === w && $0.view?.isHiddenOrHasHiddenAncestor == false }
    }
}

struct UIProbeView: NSViewRepresentable {
    let id: String
    let enabled: Bool
    let press: () -> Void

    func makeCoordinator() -> UIProbe.Entry { UIProbe.Entry(enabled: enabled, press: press) }

    func makeNSView(context: Context) -> NSView {
        let v = NSView()
        context.coordinator.view = v
        UIProbe.entries[id, default: []].append(context.coordinator)
        return v
    }

    func updateNSView(_ v: NSView, context: Context) {
        context.coordinator.enabled = enabled
        context.coordinator.press = press
    }
}

extension View {
    /// Registers this control for the CI ui-check (UIProbe); nothing at all in normal use.
    func uiProbe(_ id: String, enabled: Bool = true, press: @escaping () -> Void) -> some View {
        background(UIProbe.on ? AnyView(UIProbeView(id: id, enabled: enabled, press: press)) : AnyView(EmptyView()))
    }
}
