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
        return m
    }

    // MARK: --render-states DIR

    static func renderStates(into dir: URL) async {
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
        let pic = dir.appendingPathComponent("sample-picture.png")
        Checks.writeSamplePicture(to: pic)
        do {
            var ps = state(now: true, feed: true)
            var pr = AppState.TurnResult(turnId: "img_1", endedAt: iso(-2), seconds: 64,
                                         asked: "a picture: a red boat at dawn, film photo",
                                         title: "Picture: Make a poster picture for the bake sale", changed: [pic.path],
                                         open: pic.path, kind: "image", image: pic.path)
            pr.prompt = "a red boat at dawn, film photo"
            ps.results = [pr] + (ps.results ?? [])
            ps.requests = [AppState.Request(id: "r9", asked: "Make a poster picture for the bake sale", at: iso(-6),
                                            state: "done", turnId: "img_1", endedAt: iso(-2), image: pic.path)]
                + (ps.requests ?? [])
            shots.append(("panel-picture", model(ps), 0))
        }
        let lp = model(state(now: true))
        lp.live = try? JSONDecoder().decode(LiveState.self, from: Data("""
        {"running": true, "kind": "image", "asked": "a picture: a red boat at dawn, film photo", "minutes": 0.8,
         "request": "Make a poster picture for the bake sale", "progress": {"step": 5, "steps": 8},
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
        shots.append(("menubar-icons", model(state()), 4))
        let dm = model(state(), step: .working("Getting the model ready..."),
                       download: DownloadProgress(progress: 2_390_000_000, total: 5_690_000_000, secondsLeft: 4000))
        dm.downloadFor = "model"
        shots.append(("settings-downloading", dm, 2))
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

        let art = TurtleArt.names.filter { TurtleArt.images[$0] == nil }
        rec("the turtle pictures are in the app", art.isEmpty, art.isEmpty ? "\(TurtleArt.names.count) pictures" : "missing: \(art.joined(separator: ", "))",
            critical: false)

        m.taskText = "Write one sentence about turtles into NOTES/turtle.md."
        await m.send()
        let reqs = (try? FileManager.default.contentsOfDirectory(atPath: (m.config.organismPath ?? "") + "/.organism/turtle/requests")) ?? []
        let waiting = m.state?.waiting ?? 0
        let done = m.state?.results?.count ?? 0
        let working = m.state?.now != nil
        let reached: Bool = working || !reqs.isEmpty || waiting > 0 || done > 0
        rec("a task from the box reaches the turtle", m.taskText.isEmpty && reached,
            "requests \(reqs.count), now \(m.state?.now?.asked ?? "-"), error \(m.error ?? "-")")

        await m.togglePause()
        let paused = m.state?.paused == true
        await m.togglePause()
        rec("pause and resume", paused && m.state?.paused == false, "paused \(paused) then \(String(describing: m.state?.paused))")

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
