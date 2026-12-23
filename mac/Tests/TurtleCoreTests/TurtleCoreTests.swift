import XCTest
@testable import TurtleCore

final class TurtleCoreTests: XCTestCase {
    // the shape `organism turtle app-state` prints (taken from a real turn on the bundled engine)
    static let sample = """
    {"v": 1, "at": "2026-12-14T01:59:36Z", "organism": "/tmp/org", "name": "org", "mode": "turtle",
     "loop_running": true, "paused": false, "parked_reason": null,
     "now": {"member": "root", "asked": "Write a summary", "started_at": "2026-12-14T01:50:00Z", "minutes": 9.6},
     "waiting": 0, "default_pipe": "open", "spend": {"spent_usd": 0, "cap_usd": null, "period": "month"},
     "results": [{"turn_id": "t2", "member": "root", "outcome": "ok", "ended_at": "2026-12-14T01:40:00Z",
                  "seconds": 410.3, "cost_usd": 0.0, "asked": "Write hello", "summary": "Done.",
                  "title": "Done: Write hello", "changed": ["/tmp/org/NOTES/hello.md"], "open": "/tmp/org/NOTES/hello.md"},
                 {"turn_id": "t1", "member": "root", "outcome": "crash", "ended_at": "2026-12-14T01:00:00Z",
                  "seconds": 30, "asked": "Earlier", "title": "Stopped: Earlier", "changed": [], "open": "/tmp/org"}],
     "decisions": [{"path": "walls/root-to-owner/q.json", "urgency": "routine", "input_type": "single-select",
                    "from": "root", "question": "Which name?", "options": [{"id": "a", "label": "Alpha", "recommended": true},
                    {"id": "b", "label": "Beta", "recommended": false}]}],
     "notices": [{"ts": "2026-12-14T01:00:00Z", "kind": "info", "text": "hello"}],
     "model": {"model": "qwen3.5-9b", "engine": "llama.cpp", "port": 8481, "context": 32768, "path": "/m.gguf"},
     "future_field": {"anything": [1, 2]}}
    """

    func testDecodesAppStateAndIgnoresUnknownFields() throws {
        let s = try AppState.decode(Data(Self.sample.utf8))
        XCTAssertEqual(s.mode, "turtle")
        XCTAssertEqual(s.loopRunning, true)
        XCTAssertEqual(s.now?.asked, "Write a summary")
        XCTAssertEqual(s.results?.count, 2)
        XCTAssertEqual(s.results?.first?.open, "/tmp/org/NOTES/hello.md")
        XCTAssertEqual(s.decisions?.first?.options?.count, 2)
        XCTAssertNil(s.spend?.capUsd)
        XCTAssertEqual(s.model?.model, "qwen3.5-9b")
    }

    func testDecodesNearlyEmptyState() throws {
        let s = try AppState.decode(Data("{\"v\": 1}".utf8))
        XCTAssertNil(s.results)
        XCTAssertEqual(Presenter.mood(s, error: nil), .resting)
        XCTAssertEqual(Presenter.headline(s, error: nil), "Resting. Tell Turtle what to do.")
    }

    func testMood() throws {
        var s = try AppState.decode(Data(Self.sample.utf8))
        XCTAssertEqual(Presenter.mood(s, error: nil), .needsYou)          // a decision waits
        s.decisions = []
        XCTAssertEqual(Presenter.mood(s, error: nil), .working)
        s.now = nil
        XCTAssertEqual(Presenter.mood(s, error: nil), .resting)
        s.loopRunning = false
        XCTAssertEqual(Presenter.mood(s, error: nil), .problem)            // turtle mode but no loop
        s.paused = true
        XCTAssertEqual(Presenter.mood(s, error: nil), .resting)
        XCTAssertEqual(Presenter.mood(s, error: "x"), .resting)            // a failed send is said under the box
        XCTAssertEqual(Presenter.mood(nil, error: "x"), .problem)
        XCTAssertEqual(Presenter.mood(nil, error: nil), .resting)
        s.decisions = [AppState.Decision(path: nil, question: nil)]          // an error row is not a decision
        s.decisions![0].error = "boom"
        s.paused = false; s.loopRunning = true
        XCTAssertEqual(Presenter.mood(s, error: nil), .resting)
    }

    func testHeadlines() throws {
        var s = try AppState.decode(Data(Self.sample.utf8))
        XCTAssertEqual(Presenter.headline(s, error: nil), "Working on: Write a summary")
        s.now = nil; s.paused = true
        XCTAssertTrue(Presenter.headline(s, error: nil).hasPrefix("Paused"))
        s.paused = false; s.loopRunning = false
        XCTAssertTrue(Presenter.headline(s, error: nil).contains("isn't running"))
        XCTAssertEqual(Presenter.headline(nil, error: "oops"), "oops")
        s.loopRunning = true
        // 0.1.8-test.5 (owner test.4 feedback, plain-language activity): an open question is said in the headline too
        XCTAssertEqual(Presenter.headline(s, error: nil), "Waiting for your answer: Which name?")
        s.decisions![0].error = "boom"                                     // an error row is not a question
        XCTAssertFalse(Presenter.headline(s, error: nil).contains("Waiting for your answer"))
        var w = AppState()
        w.mode = "turtle"; w.loopRunning = true
        w.waitingOn = .init(kind: "model_down", why: "the local model server for 'unsloth' is not answering", retryInSec: 540)
        XCTAssertEqual(Presenter.mood(w, error: nil), .waiting)            // waiting is not a problem (UX round 3 M6)
        XCTAssertEqual(Presenter.pill(.waiting, paused: false), "Waiting")
        XCTAssertTrue(Presenter.headline(w, error: nil).contains("isn't answering"))
        var w2 = w; w2.waitingOn?.server = "unsloth"
        XCTAssertEqual(Presenter.headline(w2, error: nil), "Your task is waiting for Unsloth, which Turtle uses to think. "
                       + "Open Unsloth, or switch Turtle to a model on this Mac. Turtle checks again in 9 min.")
        XCTAssertTrue(Presenter.headline(w, error: nil).hasSuffix("checks again in 9 min."))
        XCTAssertFalse(Presenter.headline(w, error: nil).contains("unsloth'"))
        XCTAssertTrue(Presenter.needsModel(w.waitingOn))
        let rq = AppState.Request(id: "r1", asked: "Summarise", state: "waiting", reasonKind: "model_down")
        XCTAssertTrue(Presenter.requestMeta(rq, waitingOn: nil).hasPrefix("Waiting: the AI model isn't answering"))
        let rd = AppState.Request(id: "r2", asked: "x", state: "done", outcome: "ok")
        XCTAssertEqual(Presenter.requestMeta(rd, waitingOn: nil), "Done")
        let fj = #"{"requests": [{"id": "a", "asked": "Hi", "state": "working", "reason_kind": null}]}"#
        XCTAssertEqual(try AppState.decode(Data(fj.utf8)).requests?.first?.state, "working")
        let fjs = #"[{"path": "/a.gguf", "format": "gguf", "source": "Ollama", "name": "llama3.2:latest", "size_gb": 2.0, "runs_here": true, "imported_as": null},{"path": "/b", "source": "Hugging Face", "name": "x", "runs_here": false, "why": "too big"},{"path": "/c.gguf", "source": "Ollama", "name": "c", "imported_as": "c"}]"#
        let fm = try JSONDecoder().decode([FoundModel].self, from: Data(fjs.utf8))
        XCTAssertEqual(FoundModel.grouped(fm).map { $0.source }, ["Ollama", "Hugging Face"])
        XCTAssertEqual(FoundModel.grouped(fm)[0].models.count, 2)
        XCTAssertEqual(fm[0].detail, "2.0 GB · from Ollama")
        XCTAssertEqual(fm[1].detail, "too big")
        XCTAssertTrue(fm[2].inUse("c"))
        var lv = try JSONDecoder().decode(LiveState.self, from: Data(#"{"running": true, "last_activity_sec": 4, "stall_after_sec": 720, "events": [{"kind": "action", "text": "Read a.md", "at": null}]}"#.utf8))
        XCTAssertEqual(Presenter.activity(lv).text, "Last activity 4 s ago")
        XCTAssertFalse(Presenter.activity(lv).stalled)
        lv.lastActivitySec = 400
        XCTAssertTrue(Presenter.activity(lv).stalled)
        XCTAssertEqual(lv.events?.first?.text, "Read a.md")
        XCTAssertEqual(Presenter.pill(.resting, paused: true), "Paused")
        XCTAssertEqual(Presenter.pill(.resting, paused: false), "Resting")
        XCTAssertTrue(Presenter.setupProblem("mkdir: permission denied (~/Turtle)").hasPrefix("macOS didn't let"))
        XCTAssertFalse(Presenter.setupProblem("exit 3").contains("exit"))
        XCTAssertEqual(Presenter.modelLine(AppState.Model(model: "my-model.gguf")), "my-model")
    }

    func testDurationsAndAgo() {
        XCTAssertEqual(Presenter.duration(seconds: 20), "under a minute")
        XCTAssertEqual(Presenter.duration(seconds: 410), "7 min")
        XCTAssertEqual(Presenter.duration(seconds: 3600), "1 h")
        XCTAssertEqual(Presenter.duration(seconds: 3900), "1 h 5 min")
        XCTAssertEqual(Presenter.since(9.6), "for 10 min")
        let now = Presenter.date("2026-12-14T02:00:00Z")!
        XCTAssertEqual(Presenter.ago("2026-12-14T01:59:30Z", now: now), "just now")
        XCTAssertEqual(Presenter.ago("2026-12-14T01:40:00Z", now: now), "20 min ago")
        XCTAssertEqual(Presenter.ago("2026-12-13T20:00:00Z", now: now), "6 h ago")
        XCTAssertEqual(Presenter.ago("2026-12-13T01:00:00Z", now: now), "yesterday")
        XCTAssertEqual(Presenter.ago("2026-12-10T01:00:00Z", now: now), "4 days ago")
        XCTAssertEqual(Presenter.ago(nil, now: now), "")
    }

    func testChoicesAndDecideArguments() {
        let d = AppState.Decision(path: "walls/x.json", question: "?", inputType: "single-select",
                                  options: [.init(id: "a", label: "Alpha", recommended: true), .init(id: "b", label: nil)])
        XCTAssertEqual(Presenter.choices(d).map { $0.label }, ["Alpha", "b"])
        XCTAssertEqual(Presenter.choices(d).map { $0.suggested }, [true, false])
        XCTAssertEqual(Toolkit.decideArguments(path: "w", inputType: "single-select", optionId: "a"),
                       ["decide", "w", "--option", "a"])
        XCTAssertEqual(Toolkit.decideArguments(path: "w", inputType: "yes-no", optionId: "no"), ["decide", "w", "--no"])
        XCTAssertNil(Toolkit.decideArguments(path: "w", inputType: "yes-no", optionId: "maybe"))
        XCTAssertNil(Toolkit.decideArguments(path: "w", inputType: "free-text", optionId: "a"))
        XCTAssertEqual(Toolkit.decideArguments(path: "w", inputType: "approve-with-notes", optionId: "approve"),
                       ["decide", "w", "--approve"])
        var ft = d; ft.inputType = "free-text"
        XCTAssertTrue(Presenter.choices(ft).isEmpty)
    }

    func testNotificationPlannerPrimesThenPostsOnce() throws {
        var s = try AppState.decode(Data(Self.sample.utf8))
        var seen = Seen()
        XCTAssertEqual(NotificationPlanner.plan(s, seen: &seen), [])       // first read: nothing old is announced
        XCTAssertTrue(seen.primed)
        XCTAssertEqual(NotificationPlanner.plan(s, seen: &seen), [])
        let r3 = AppState.TurnResult(turnId: "t3", title: "Wrote the summary")
        let r4 = AppState.TurnResult(turnId: "t4", outcome: "stopped", title: "Stopped: x")
        s.results = [r4, r3] + (s.results ?? [])                             // newest first, as the toolkit sends
        let posts = NotificationPlanner.plan(s, seen: &seen)
        XCTAssertEqual(posts, [.finished(r3), .finished(r4)])                // announced oldest first
        XCTAssertEqual(NotificationPlanner.plan(s, seen: &seen), [])
        let d2 = AppState.Decision(path: "walls/root-to-owner/q2.json", question: "Pick")
        s.decisions = (s.decisions ?? []) + [d2]
        XCTAssertEqual(NotificationPlanner.plan(s, seen: &seen), [.decision(d2)])
        XCTAssertEqual(NotificationPlanner.words(.finished(r3)).title, "Turtle finished")
        XCTAssertEqual(NotificationPlanner.words(.finished(r4)).title, "Turtle: Stopped")
    }

    func testProblemsOncePerCausePerHour() throws {
        var s = try AppState.decode(Data(Self.sample.utf8))
        var seen = Seen()
        _ = NotificationPlanner.plan(s, seen: &seen)
        let t0 = Date(timeIntervalSince1970: 1_000_000)
        s.notices = (s.notices ?? []) + [AppState.Notice(ts: "a", kind: "held", text: "root is held: its last 3 sessions crashed")]
        let p1 = NotificationPlanner.plan(s, seen: &seen, now: t0)
        XCTAssertEqual(p1.count, 1)
        s.notices! += [AppState.Notice(ts: "b", kind: "held", text: "root is held: its last 4 sessions crashed")]
        XCTAssertEqual(NotificationPlanner.plan(s, seen: &seen, now: t0.addingTimeInterval(600)), [])   // same cause
        s.notices! += [AppState.Notice(ts: "c", kind: "info", text: "nothing wrong")]
        XCTAssertEqual(NotificationPlanner.plan(s, seen: &seen, now: t0.addingTimeInterval(700)), [])
        s.notices! += [AppState.Notice(ts: "d", kind: "held", text: "root is held: its last 5 sessions crashed")]
        XCTAssertEqual(NotificationPlanner.plan(s, seen: &seen, now: t0.addingTimeInterval(3700)).count, 1)
        let app = NotificationPlanner.plan(s, seen: &seen, appProblems: [("disk", "Your disk is almost full")],
                                           now: t0.addingTimeInterval(3800))
        XCTAssertEqual(app, [.problem(cause: "disk", text: "Your disk is almost full")])
    }

    func testSeenListsStayBounded() throws {
        var s = AppState()
        var seen = Seen()
        _ = NotificationPlanner.plan(s, seen: &seen)
        s.results = (0..<400).map { AppState.TurnResult(turnId: "t\($0)") }
        _ = NotificationPlanner.plan(s, seen: &seen)
        XCTAssertEqual(seen.turns.count, 300)
    }

    func testConfigRoundTripAndFreshOrganism() throws {
        let tmp = URL(fileURLWithPath: NSTemporaryDirectory()).appendingPathComponent("ct-\(UUID().uuidString)")
        defer { try? FileManager.default.removeItem(at: tmp) }
        let places = Places(home: tmp)
        var c = AppConfig()
        c.organismPath = "/x/y"; c.serviceMode = "login-item"; c.seen.turns = ["a"]
        try c.save(to: places.config)
        XCTAssertEqual(AppConfig.load(from: places.config), c)
        try c.save(to: places.config)                                         // overwriting works
        XCTAssertEqual(AppConfig.load(from: tmp.appendingPathComponent("missing.json")), AppConfig())
        XCTAssertEqual(places.freshOrganism().lastPathComponent, "Turtle")
        try FileManager.default.createDirectory(at: tmp.appendingPathComponent("Turtle/x"), withIntermediateDirectories: true)
        XCTAssertEqual(places.freshOrganism().lastPathComponent, "Turtle-2")
        XCTAssertFalse(places.freshOrganism().path.contains(" "))
    }

    func testMigrationHelpers() throws {
        let tmp = URL(fileURLWithPath: NSTemporaryDirectory()).appendingPathComponent("ct-\(UUID().uuidString)")
        defer { try? FileManager.default.removeItem(at: tmp) }
        let org = tmp.appendingPathComponent("my-org")
        try FileManager.default.createDirectory(at: org.appendingPathComponent(".organism"), withIntermediateDirectories: true)
        try Data("{}".utf8).write(to: org.appendingPathComponent(".organism/organism.json"))
        let found = Migration.parseKnown("\(org.path)\n\(org.path)\n\(tmp.path)/gone\nnoise\n")
        XCTAssertEqual(found.map { $0.path }, [org.path])
        XCTAssertEqual(Migration.tilde(org, home: tmp), "~/my-org")
        XCTAssertNil(Migration.ownServer(organism: org))
        let eps = """
        {"default": "unsloth", "endpoints": {"unsloth": {"base_url": "http://127.0.0.1:8888/v1"}, "engine": {}}}
        """
        try Data(eps.utf8).write(to: org.appendingPathComponent(".organism/open_endpoints.json"))
        XCTAssertEqual(Migration.ownServer(organism: org)?.url, "http://127.0.0.1:8888/v1")
        try Data("{\"default\": \"engine\", \"endpoints\": {\"engine\": {\"base_url\": \"x\"}}}".utf8)
            .write(to: org.appendingPathComponent(".organism/open_endpoints.json"))
        XCTAssertNil(Migration.ownServer(organism: org))
    }

    func testDownloadProgressLines() {
        let p = DownloadProgress.parse(line: "{\"progress\": 5242880, \"total\": 10485760, \"file\": \"m.gguf\"}")
        XCTAssertEqual(p?.fraction, 0.5)
        XCTAssertNil(DownloadProgress.parse(line: "model: downloading ..."))
        XCTAssertNil(DownloadProgress.parse(line: "{\"progress\": 1, \"total\": null}")?.fraction)
    }

    func testToolkitRunsCommandsWithCleanEnvironment() async throws {
        let tmp = URL(fileURLWithPath: NSTemporaryDirectory()).appendingPathComponent("ct-\(UUID().uuidString)")
        defer { try? FileManager.default.removeItem(at: tmp) }
        try FileManager.default.createDirectory(at: tmp.appendingPathComponent("bin"), withIntermediateDirectories: true)
        let script = """
        #!/bin/sh
        case "$1" in
          env) echo "ROOT=$ORGANISM_ROOT PYB=$PYTHONDONTWRITEBYTECODE SECRET=${CT_TEST_SECRET:-none}"; echo "PATH=$PATH" ;;
          lines) echo '{"progress": 1, "total": 2}'; echo 'middle'; printf 'last-no-newline' ;;
          fail) echo "model: no such model" >&2; exit 3 ;;
          slow) sleep 5 ;;
        esac
        """
        let cmd = tmp.appendingPathComponent("bin/organism")
        try Data(script.utf8).write(to: cmd)
        try FileManager.default.setAttributes([.posixPermissions: 0o755], ofItemAtPath: cmd.path)
        setenv("CT_TEST_SECRET", "leak", 1)
        let tk = Toolkit(kit: tmp, organism: tmp)
        let r = await tk.run(["env"])
        XCTAssertTrue(r.ok)
        XCTAssertTrue(r.out.contains("ROOT=\(tmp.path)"))
        XCTAssertTrue(r.out.contains("PYB=1"))
        XCTAssertTrue(r.out.contains("SECRET=none"), r.out)                 // the app's environment does not leak in
        XCTAssertTrue(r.out.contains("PATH=\(tmp.path)/.tools/bin:\(tmp.path)/bin:"))
        var lines: [String] = []
        let lock = NSLock()
        let r2 = await tk.run(["lines"], onLine: { l in lock.lock(); lines.append(l); lock.unlock() })
        XCTAssertTrue(r2.ok)
        XCTAssertEqual(lines, ["{\"progress\": 1, \"total\": 2}", "middle", "last-no-newline"])
        let r3 = await tk.run(["fail"])
        XCTAssertEqual(r3.code, 3)
        XCTAssertEqual(r3.message, "Model: no such model")            // first letter capitalised (P2.6 fix M1)
        let t0 = Date()
        let r4 = await tk.run(["slow"], timeout: 0.5)
        #if os(macOS)
        XCTAssertLessThan(Date().timeIntervalSince(t0), 4)                  // not held by the sleeping child
        #endif                                                              // (Linux Foundation waits for the pipe)
        XCTAssertTrue(r4.timedOut)
        XCTAssertFalse(r4.ok)
        let missing = Toolkit(kit: tmp.appendingPathComponent("nope"))
        let r5 = await missing.run(["x"])
        XCTAssertEqual(r5.code, 127)
    }
}

final class AgentPlanTests: XCTestCase {
    func testPlans() {
        let kit = "/Applications/Coherent Turtle.app/Contents/Resources/toolkit"
        let exists: (String) -> Bool = { $0 == "/Users/a/Turtle/.organism/organism.json" }
        let inh = ["USER": "a", "SECRET_TOKEN": "x", "XPC_SERVICE_NAME": "to.organism.turtle.app.loop"]
        guard case .success(let p) = AgentPlan.make(mode: "run", kit: kit, home: "/Users/a",
                                                    organismPathFile: "/Users/a/Turtle\n", inherited: inh,
                                                    fileExists: exists) else { return XCTFail("no plan") }
        XCTAssertEqual(p.program, kit + "/bin/organism")
        XCTAssertEqual(p.arguments, ["organism", "turtle", "run"])
        XCTAssertEqual(p.directory, "/Users/a/Turtle")
        XCTAssertEqual(p.log, "/Users/a/Turtle/logs/turtle.log")
        XCTAssertEqual(p.environment["ORGANISM_ROOT"], "/Users/a/Turtle")
        XCTAssertEqual(p.environment["ORGANISM_TURTLE_APP_LABEL"], "to.organism.turtle.app.loop")
        XCTAssertEqual(p.environment["PYTHONDONTWRITEBYTECODE"], "1")
        XCTAssertTrue(p.environment["PATH"]!.hasPrefix(kit + "/.tools/bin:" + kit + "/bin:"))
        XCTAssertNil(p.environment["SECRET_TOKEN"])
        XCTAssertEqual(p.environment["XPC_SERVICE_NAME"], "to.organism.turtle.app.loop")
        if case .success(let e) = AgentPlan.make(mode: "ensure", kit: kit, home: "/Users/a", organismPathFile: "/Users/a/Turtle",
                                                 inherited: [:], fileExists: exists) {
            XCTAssertEqual(e.arguments.last, "ensure")
        } else { XCTFail("ensure") }
        XCTAssertEqual(AgentPlan.make(mode: "rm", kit: kit, home: "/h", organismPathFile: "/Users/a/Turtle",
                                      inherited: [:], fileExists: exists), .failure(.badMode("rm")))
        XCTAssertEqual(AgentPlan.make(mode: "run", kit: kit, home: "/h", organismPathFile: nil, inherited: [:],
                                      fileExists: exists), .failure(.noOrganism("no Turtle folder chosen yet")))
        XCTAssertEqual(AgentPlan.make(mode: "run", kit: kit, home: "/h", organismPathFile: "relative/x", inherited: [:],
                                      fileExists: { _ in true }), .failure(.noOrganism("relative/x is not a Turtle folder")))
    }

    func testAgentBinaryExecsTheToolkit() throws {
        // the built turtle-agent, run for real against a stand-in toolkit
        let tmp = URL(fileURLWithPath: NSTemporaryDirectory()).appendingPathComponent("ct-agent-\(UUID().uuidString)")
        defer { try? FileManager.default.removeItem(at: tmp) }
        let kit = tmp.appendingPathComponent("kit with space"), org = tmp.appendingPathComponent("Turtle")
        let sup = tmp.appendingPathComponent("support")
        for d in [kit.appendingPathComponent("bin"), org.appendingPathComponent(".organism"), sup] {
            try FileManager.default.createDirectory(at: d, withIntermediateDirectories: true)
        }
        try Data("{}".utf8).write(to: org.appendingPathComponent(".organism/organism.json"))
        try Data((org.path + "\n").utf8).write(to: sup.appendingPathComponent("organism-path"))
        let cmd = kit.appendingPathComponent("bin/organism")
        try Data("#!/bin/sh\necho \"args=$* root=$ORGANISM_ROOT pwd=$(pwd) label=$ORGANISM_TURTLE_APP_LABEL\"\n".utf8).write(to: cmd)
        try FileManager.default.setAttributes([.posixPermissions: 0o755], ofItemAtPath: cmd.path)
        // next to the test bundle (macOS: .build/debug) or the test runner (Linux: Products/Debug-linux-*)
        let cands = [Bundle(for: Self.self).bundleURL.deletingLastPathComponent(),
                     URL(fileURLWithPath: CommandLine.arguments[0]).deletingLastPathComponent()]
            .map { $0.appendingPathComponent("turtle-agent") }
        guard let bin = cands.first(where: { FileManager.default.isExecutableFile(atPath: $0.path) }) else {
            throw XCTSkip("turtle-agent not built at \(cands.map { $0.path })")
        }
        let p = Process()
        p.executableURL = bin
        p.arguments = ["ensure"]
        p.environment = ["HOME": tmp.path, "COHERENT_TURTLE_KIT": kit.path, "COHERENT_TURTLE_SUPPORT": sup.path]
        try p.run()
        p.waitUntilExit()
        XCTAssertEqual(p.terminationStatus, 0)
        let log = try String(contentsOf: org.appendingPathComponent("logs/turtle.log"), encoding: .utf8)
        // (macOS temp folders sit behind /var -> /private/var: sh's pwd prints the physical path)
        XCTAssertTrue(log.contains("args=turtle ensure root=\(org.path) pwd="), log)
        XCTAssertTrue(log.contains("/Turtle label=to.organism.turtle.app.loop"), log)
    }

    func testTemporaryAppLocation() {
        XCTAssertTrue(AppLocation.isTemporary("/Volumes/Coherent Turtle/Coherent Turtle.app", readOnlyVolume: true))
        XCTAssertFalse(AppLocation.isTemporary("/Volumes/External/Applications/Coherent Turtle.app", readOnlyVolume: false))
        XCTAssertTrue(AppLocation.isTemporary(
            "/private/var/folders/h1/x/T/AppTranslocation/0A1B/d/Coherent Turtle.app", readOnlyVolume: true))
        XCTAssertFalse(AppLocation.isTemporary("/Applications/Coherent Turtle.app", readOnlyVolume: false))
        XCTAssertEqual(Migration.appName("unsloth"), "Unsloth")
        XCTAssertEqual(Migration.keepLabel("custom"), "Keep It This Way")
        XCTAssertEqual(Migration.keepLabel("lm-studio"), "Keep Using LM Studio")
    }

    func testRosterAndPictures() throws {
        // shapes printed by organism turtle app-state / model roster --json / image models --json
        let st = try AppState.decode(Data("""
        {"v":1,"roster":[{"id":"gen","role":"general","loaded":true},{"id":"qwen-image-2.1-turbo","role":"image",
         "loaded":false}],"images_waiting":1,
         "now":{"member":"root","asked":"a picture","kind":"image","minutes":0.5},
         "results":[{"turn_id":"img_1","kind":"image","image":"/tmp/x.png","open":"/tmp/x.png","outcome":"ok",
          "title":"Picture: a red boat"}],
         "requests":[{"id":"r1","asked":"make me a boat","state":"working","detail":"making the picture"},
                     {"id":"r2","asked":"another","state":"done","image":"/tmp/y.png"}]}
        """.utf8))
        XCTAssertEqual(st.roster?.count, 2)
        XCTAssertEqual(st.imagesWaiting, 1)
        XCTAssertEqual(st.now?.kind, "image")
        XCTAssertEqual(st.results?.first?.image, "/tmp/x.png")
        XCTAssertEqual(Presenter.requestMeta(st.requests![0], waitingOn: nil).hasPrefix("Making the picture"), true)
        XCTAssertEqual(Presenter.requestMeta(st.requests![1], waitingOn: nil).hasPrefix("Picture ready"), true)
        XCTAssertEqual(NotificationPlanner.words(.finished(st.results![0])).title, "Turtle made a picture")
        let ro = try JSONDecoder().decode(Roster.self, from: Data("""
        {"models":[{"id":"gen","role":"general","present":true,"path":"/m/a.gguf","mem_mb":6200,"loaded":true},
         {"id":"coder","role":"coding","present":true,"mem_mb":9000,"loaded":false,"members":["dev"]},
         {"id":"qwen-image-2.1-turbo","role":"image","present":true,"mem_mb":null,"loaded":false}],
         "max_loaded":1,"loaded":"gen","memory":{"total_mb":32768,"available_mb":20000},"swaps":{"n":3,"median_sec":21.5}}
        """.utf8))
        XCTAssertEqual(ro.textModels.map { $0.id }, ["gen", "coder"])
        XCTAssertTrue(ro.has("qwen-image-2.1-turbo"))
        XCTAssertEqual(ro.swaps?.medianSec, 21.5)
        XCTAssertEqual(Presenter.memory(ro.models[0].memMb), "~6.1 GB")
        XCTAssertEqual(Presenter.roleName("coding"), "Coding")
        let im = try JSONDecoder().decode(ImageModels.self, from: Data("""
        {"models":[{"id":"qwen-image-2.1-turbo","name":"Qwen-Image 2.1 Turbo (Q4_K_M)","licence":"Qwen Research",
         "for":"x","mem_mb":12000,"parts":{"diffusion":{"path":"/a","source":"Hugging Face","size":1},"llm":null,
         "vae":null},"missing":["llm","vae"],"missing_mb":5554,"ready":false,"engine_installed":false,
         "cannot_run":null,"params":{"steps":8}}]}
        """.utf8))
        XCTAssertEqual(im.models.first?.missing ?? [], ["llm", "vae"])
        XCTAssertEqual(im.models.first?.ready, false)
    }

    /// Regression (owner's Mac, 2026-12): Pictures must list the owner's own Qwen-Image files, told apart by quant,
    /// size and place, with the shared parts found on the Mac or said missing; a download only when none is found.
    func testImageModelsOwnersFiles() throws {
        let im = try JSONDecoder().decode(ImageModels.self, from: Data("""
        {"models":[
         {"id":"here-qwen-image-2.1-turbo-q4-k-m-fe74af","local":true,"family":"Qwen-Image","generation":"2.1",
          "name":"Qwen Image 2.1 Turbo","quant":"Q4_K_M","turbo":true,"format":"gguf","path":"/h/q4.gguf",
          "source":"Hugging Face","where":"Hugging Face (unsloth/Qwen-Image-2.1-Turbo-GGUF)","size_gb":3.9,
          "licence":"Qwen Research","mem_mb":12000,
          "parts":{"diffusion":{"path":"/h/q4.gguf","source":"Hugging Face","where":"Hugging Face (u/r)","size":1,
                   "size_gb":3.9,"quant":"Q4_K_M","file":"q4.gguf"},
                   "llm":{"path":"/h/enc/Qwen3-VL-8B-Q6_K.gguf","source":"Hugging Face","where":"Hugging Face (s/e)",
                   "size":1,"size_gb":6.0,"quant":"Q6_K","file":"Qwen3-VL-8B-Q6_K.gguf"},"vae":null},
          "missing":["vae"],"missing_words":{"vae":"VAE (Qwen-Image 2.1 VAE)"},"can_get":["vae"],"missing_mb":644,
          "ready":false,"blocked":null,"params":{"steps":8},"extra_args":[],"catalog":"qwen-image-2.1-turbo",
          "label":"Qwen Image 2.1 Turbo · Q4_K_M · 3.9 GB","cannot_run":null},
         {"id":"here-qwen-image-2.1-q8-0-0a1b2c","local":true,"name":"qwen image 2.1","quant":"Q8_0","size_gb":7.0,
          "where":"Models folder (~/models)","parts":{"diffusion":{"path":"/m/q8.gguf"},"llm":null,"vae":null},
          "missing":["llm","vae"],"missing_words":{"llm":"text encoder (Qwen2.5-VL 7B, GGUF)","vae":"VAE"},
          "can_get":[],"missing_mb":0,"ready":false,"blocked":null,"label":"qwen image 2.1 · Q8_0 · 7.0 GB"}],
         "cannot_run":"the image engine needs macOS 26 or later (this Mac runs 15.5)"}
        """.utf8))
        XCTAssertEqual(im.local.count, 2)
        XCTAssertTrue(im.downloads.isEmpty)
        XCTAssertEqual(im.cannotRun, "the image engine needs macOS 26 or later (this Mac runs 15.5)")
        let a = im.models[0], b = im.models[1]
        XCTAssertNotEqual(a.title, b.title)
        XCTAssertEqual(a.title, "Qwen Image 2.1 Turbo · Q4_K_M · 3.9 GB")
        XCTAssertEqual(a.partLines, ["Text encoder: Qwen3-VL-8B-Q6_K.gguf, Hugging Face (s/e)",
                                     "VAE: missing — needs VAE (Qwen-Image 2.1 VAE)"])
        XCTAssertTrue(a.gettable)
        XCTAssertFalse(b.gettable)                  // nothing compatible pinned: no download offered
        XCTAssertEqual(b.partLines.first, "Text encoder: missing — needs text encoder (Qwen2.5-VL 7B, GGUF)")
    }

    /// Regression (owner's Mac, 2026-12): a task that did not finish says why and is not called "Stopped" unless
    /// the owner stopped it.
    func testFailedTaskSaysWhy() throws {
        let st = try JSONDecoder().decode(AppState.self, from: Data("""
        {"requests":[{"id":"r1","asked":"make a page","state":"failed","outcome":"crash","turn_id":"t1",
          "reason":"The AI model engine stopped: the model is built on 'qwen4zz'"},
          {"id":"r2","asked":"notes","state":"stopped","outcome":"stopped","turn_id":"t2"}],
         "results":[{"turn_id":"t1","outcome":"crash","title":"Did not finish: make a page",
          "reason":"The AI model engine stopped: the model is built on 'qwen4zz'","stopped_by_you":false,
          "details":["llama_model_load: error loading model"],"log":"/o/logs/root-1.jsonl"},
          {"turn_id":"t2","outcome":"stopped","title":"Stopped: notes","reason":"You stopped it.","stopped_by_you":true}]}
        """.utf8))
        XCTAssertTrue(Presenter.requestMeta(st.requests![0], waitingOn: nil).hasPrefix("Did not finish"))
        XCTAssertTrue(Presenter.requestMeta(st.requests![1], waitingOn: nil).hasPrefix("Stopped"))
        XCTAssertTrue(st.results![0].failed)
        XCTAssertFalse(st.results![1].failed)
        XCTAssertEqual(st.results![0].details?.count, 1)
    }

    func testDownloadTimeLeftAndCancel() {
        var c = DownloadClock()
        let t0 = Date(timeIntervalSince1970: 1000)
        let p0 = DownloadProgress(progress: 1_000, total: 101_000)
        XCTAssertNil(c.secondsLeft(p0, now: t0))                         // first line: no guess
        XCTAssertNil(c.secondsLeft(DownloadProgress(progress: 2_000, total: 101_000), now: t0 + 1))   // < 3 s
        let left = c.secondsLeft(DownloadProgress(progress: 11_000, total: 101_000), now: t0 + 10) ?? -1
        XCTAssertEqual(left, 90, accuracy: 0.01)                          // 1000 B/s, 90000 B to go
        XCTAssertNil(c.secondsLeft(DownloadProgress(progress: 50, total: 100), now: t0 + 20))   // went back: restart
        XCTAssertEqual(Presenter.timeLeft(30), "Less than a minute left")
        XCTAssertEqual(Presenter.timeLeft(61), "About 2 minutes left")
        XCTAssertEqual(Presenter.timeLeft(60), "About a minute left")
        XCTAssertEqual(Presenter.timeLeft(3600), "About 1 hour left")
        XCTAssertEqual(Presenter.timeLeft(2 * 3600 + 600), "About 2 hours 10 min left")
        XCTAssertEqual(Presenter.downloadText(DownloadProgress(progress: 1_073_741_824, total: 2_147_483_648,
                                                               secondsLeft: 200)),
                       "1.0 of 2.0 GB · About 4 minutes left")
        XCTAssertEqual(Presenter.downloadText(DownloadProgress(progress: 1_073_741_824, total: nil)), "1.0 GB")
        let p = DownloadProgress.parse(line: #"{"progress": 5, "total": 10, "secondsLeft": 3}"#)
        XCTAssertEqual(p?.secondsLeft, nil)                               // never read from the command's output
        // Cancel stops a running command (a download keeps its partial file; the toolkit resumes it)
        let tok = CancelToken()
        DispatchQueue.global().asyncAfter(deadline: .now() + 0.5) { tok.cancel() }
        let started = Date()
        let r = Toolkit.execBlocking(URL(fileURLWithPath: "/bin/sleep"), ["30"], env: [:],
                                     cwd: URL(fileURLWithPath: "/"), timeout: 60, cancel: tok)
        XCTAssertTrue(tok.isCancelled)
        XCTAssertFalse(r.ok)
        XCTAssertLessThan(Date().timeIntervalSince(started), 10)
    }

    func testFriendlyNamesAndLive() {
        XCTAssertEqual(Presenter.friendlyName("unsloth/Qwen3-8B-GGUF · Qwen3-8B-Q4_K_M"), "Qwen3 8B")
        XCTAssertEqual(Presenter.friendlyName("mlx-community/Llama-3.2-3B-Instruct-4bit"), "Llama 3.2 3B")
        XCTAssertEqual(Presenter.friendlyName("llama3.2:latest"), "Llama3.2")
        XCTAssertEqual(Presenter.friendlyName("Qwen-Image 2.1 Turbo (Q4_K_M)"), "Qwen-Image 2.1 Turbo")
        XCTAssertEqual(Presenter.friendlyName("Qwen3-Coder-30B-A3B-Instruct-UD-Q4_K_XL.gguf"), "Qwen3 Coder 30B A3B")
        XCTAssertEqual(Presenter.friendlyName("gemma-3-4b-it-Q8_0.gguf"), "Gemma 3 4B")
        XCTAssertEqual(Presenter.friendlyName("Qwen3.5 9B"), "Qwen3.5 9B")
        XCTAssertEqual(Presenter.friendlyName("GGUF"), "GGUF")                       // nothing left: the raw name
        let f = FoundModel(path: "/x/Qwen3-8B-Q4_K_M.gguf", source: "Hugging Face", name: "unsloth/Qwen3-8B-GGUF", sizeGb: 4.7)
        XCTAssertEqual(f.displayName, "Qwen3 8B")
        XCTAssertEqual(f.detail, "4.7 GB · from Hugging Face")
        var l = LiveState()
        l.asked = "a picture: a red boat"; l.request = "make a poster for the bake sale"
        l.minutes = 12; l.steps = 9; l.lastActivitySec = 3; l.stallAfterSec = 600
        XCTAssertEqual(Presenter.liveTitle(l), "Make a poster for the bake sale")
        XCTAssertEqual(Presenter.liveMeta(l), "Working for 12 min · 9 steps so far · active 3 s ago")
        l.lastActivitySec = 400
        XCTAssertEqual(Presenter.liveMeta(l), "Working for 12 min · 9 steps so far")      // the stall line says it
        XCTAssertTrue(Presenter.activity(l).stalled)
        let lj = try? JSONDecoder().decode(LiveState.self, from: Data(#"{"running":true,"kind":"image","request":"x","progress":{"step":5,"steps":8},"events":[{"kind":"command","text":"Ran: ls"}]}"#.utf8))
        XCTAssertEqual(lj?.progress?.step, 5)
        XCTAssertEqual(lj?.events?.first?.kind, "command")
        XCTAssertEqual(Presenter.setupProblem("Permission denied", folder: "~/Turtle"),
                       "macOS didn't let Turtle write to its folder (~/Turtle). Check that your home folder isn't locked, "
                       + "then click Try Again.")
    }

    /// The owner names their turtle (owner 2026-12): every sentence that says Turtle to the person uses the name;
    /// unset, empty or unshowable names read as "Turtle".
    func testTurtleNameInSentences() throws {
        var s = try AppState.decode(Data(TurtleCoreTests.sample.utf8))
        XCTAssertNil(s.turtleName)
        XCTAssertEqual(Presenter.turtleName(s), "Turtle")                       // an older toolkit: no field
        XCTAssertEqual(Presenter.turtleName(nil), "Turtle")
        let named = TurtleCoreTests.sample.replacingOccurrences(of: #""mode": "turtle","#, with: #""mode": "turtle", "turtle_name": "Shelly","#)
        s = try AppState.decode(Data(named.utf8))
        XCTAssertEqual(s.turtleName, "Shelly")
        XCTAssertEqual(s.name, "org")                                           // the folder's name is separate
        XCTAssertEqual(Presenter.turtleName(s), "Shelly")
        XCTAssertEqual(Presenter.taskPrompt(Presenter.turtleName(s)), "What should Shelly do?")
        s.now = nil; s.paused = true
        XCTAssertEqual(Presenter.headline(s, error: nil), "Paused. Shelly starts nothing new until you resume.")
        s.paused = false; s.loopRunning = false
        XCTAssertEqual(Presenter.headline(s, error: nil), "Shelly isn't running, so new tasks will wait.")
        s.loopRunning = true; s.decisions = []; s.waiting = 0
        XCTAssertEqual(Presenter.headline(s, error: nil), "Resting. Tell Shelly what to do.")
        s.waitingOn = .init(kind: "parked")
        XCTAssertEqual(Presenter.headline(s, error: nil),
                       "Your task is waiting: Shelly paused itself after repeated problems. Open Advanced to see why, then resume.")
        s.waitingOn = .init(kind: "held", retryInSec: 60)
        XCTAssertEqual(Presenter.headline(s, error: nil), "Your task is waiting: Shelly can't start it yet. Shelly checks again in 1 min.")
        XCTAssertEqual(Presenter.waitingText(.init(kind: "held")), "Your task is waiting: Turtle can't start it yet.")
        let rq = AppState.Request(id: "r1", asked: "x", state: "waiting", reasonKind: "held")
        XCTAssertEqual(Presenter.requestMeta(rq, waitingOn: nil, name: "Shelly"), "Waiting: Shelly can't start it yet")
        XCTAssertEqual(Presenter.requestMeta(rq, waitingOn: nil), "Waiting: Turtle can't start it yet")
        var l = LiveState()
        l.lastActivitySec = 400; l.stallAfterSec = 600
        XCTAssertTrue(Presenter.activity(l, name: "Shelly").text.contains("Shelly may be stuck"))
        let r = AppState.TurnResult(turnId: "t9", title: "Wrote it")
        XCTAssertEqual(NotificationPlanner.words(.finished(r), name: "Shelly").title, "Shelly finished")
        XCTAssertEqual(NotificationPlanner.words(.decision(AppState.Decision(path: "p", question: "q")), name: "Shelly").title,
                       "Shelly needs your decision")
        XCTAssertEqual(NotificationPlanner.words(.problem(cause: "c", text: "t"), name: "Shelly").title, "Shelly has a problem")
        XCTAssertEqual(NotificationPlanner.words(.finished(r)).title, "Turtle finished")
        // names the app is handed are cleaned the way the toolkit cleans them; unshowable ones fall back to Turtle
        XCTAssertEqual(Presenter.cleanName("  Shelly   the  Brave "), "Shelly the Brave")
        XCTAssertNil(Presenter.cleanName("   "))
        XCTAssertNil(Presenter.cleanName(String(repeating: "x", count: 25)))
        XCTAssertEqual(Presenter.cleanName(String(repeating: "x", count: 24))?.count, 24)
        XCTAssertNil(Presenter.cleanName("Shel\nly"))
        XCTAssertNil(Presenter.cleanName("Shel\u{202E}ly"))
        XCTAssertEqual(Presenter.cleanName("Zoe\u{301} \u{1F422}"), "Zoe\u{301} \u{1F422}")
        s.turtleName = "bad\nname"
        XCTAssertEqual(Presenter.turtleName(s), "Turtle")
        s.turtleName = ""
        XCTAssertEqual(Presenter.turtleName(s), "Turtle")
    }
}
