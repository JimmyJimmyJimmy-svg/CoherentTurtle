import XCTest
@testable import TurtleCore

/// Engine fit 2 (DESIGN_ENGINE_FIT_2, unit S): the engine problem (C1/C3) as app-state carries it, the fixes offered,
/// chat-only model lists with why and a runnable alternative (C4), Unsloth's server (C5), Start Fresh (C6).
final class EngineFit2Tests: XCTestCase {
    static let line = "generation thread died: Model type qwen4_moe not supported"

    static let stateJSON = """
    {"v": 1, "name": "Turtle", "mode": "turtle", "loop_running": true, "paused": false,
     "model": {"model": "qwen4-35b-a3b-mlx", "engine": "mlx-lm"},
     "engine_problem": {"at": "2026-12-14T15:20:00Z", "model": "qwen4-35b-a3b-mlx", "engine": "mlx-lm",
                        "line": "\(EngineFit2Tests.line)", "kind": "unsupported_model", "fix": "choose_model"},
     "waiting_on": {"kind": "model", "why": "", "requests": 1, "retry_in_sec": 1700, "server": null,
                    "waiting_on": "model", "line": "\(EngineFit2Tests.line)", "fix": "choose_model",
                    "reason": "The AI model could not run: \(EngineFit2Tests.line)"},
     "requests": [{"id": "r5", "asked": "Summarise the PDFs", "at": "2026-12-14T15:19:00Z", "state": "waiting",
                   "reason_kind": "model", "waiting_on": "model", "reason": "The AI model could not run: \(EngineFit2Tests.line)",
                   "fix": "choose_model"}],
     "results": [{"turn_id": "t9", "member": "root", "outcome": "crash", "reason": "The AI model could not run: \(EngineFit2Tests.line)",
                  "reason_kind": "engine_problem", "engine_problem": true, "waiting_on": "model"}]}
    """

    func testDecodesTheEngineProblemEverywhereAppStateCarriesIt() throws {
        let s = try AppState.decode(Data(Self.stateJSON.utf8))
        XCTAssertEqual(s.engineProblem?.line, Self.line)
        XCTAssertEqual(s.engineProblem?.kind, "unsupported_model")
        XCTAssertEqual(s.engineProblem?.fix, "choose_model")
        XCTAssertEqual(s.waitingOn?.waitingOn, "model")
        XCTAssertEqual(s.waitingOn?.line, Self.line)
        XCTAssertEqual(s.requests?.first?.waitingOn, "model")
        XCTAssertEqual(s.requests?.first?.fix, "choose_model")
        XCTAssertEqual(s.results?.first?.engineProblem, true)
        XCTAssertEqual(s.results?.first?.reasonKind, "engine_problem")
        XCTAssertEqual(s.results?.first?.failed, true)
        // null engine_problem (the engine is fine) and an older toolkit without the fields both decode
        let ok = try AppState.decode(Data(#"{"v": 1, "engine_problem": null, "waiting_on": null}"#.utf8))
        XCTAssertNil(ok.engineProblem)
        XCTAssertNil(Presenter.engineIssue(ok))
        XCTAssertNil(Presenter.engineIssue(try AppState.decode(Data(#"{"v": 1}"#.utf8))))
    }

    func testTheEnginesOwnLineIsSaidPlainly() throws {
        let s = try AppState.decode(Data(Self.stateJSON.utf8))
        let i = try XCTUnwrap(Presenter.engineIssue(s))
        XCTAssertEqual(i.line, Self.line)
        XCTAssertEqual(i.fix, "choose_model")
        XCTAssertEqual(i.kind, "unsupported_model")
        let w = try XCTUnwrap(s.waitingOn)
        XCTAssertTrue(Presenter.waitsOnEngine(w))
        XCTAssertTrue(Presenter.needsModel(w))
        let text = Presenter.waitingText(w, name: "Shelly")
        XCTAssertTrue(text.hasPrefix("Your task is waiting because Shelly's AI model could not run."), text)
        XCTAssertTrue(text.contains(Self.line), text)
        XCTAssertFalse(text.contains("The session ended with an error"))
        XCTAssertEqual(Presenter.headline(s, error: nil), text.replacingOccurrences(of: "Shelly", with: "Turtle"))
        XCTAssertEqual(Presenter.mood(s, error: nil), .waiting)
        let r = try XCTUnwrap(s.requests?.first)
        XCTAssertTrue(Presenter.requestMeta(r, waitingOn: w).hasPrefix("Waiting: the AI model could not run"))
        // a waiting row marked by T without the app-level wait (tried again soon) still says so
        var bare = AppState.Request(id: "x", asked: "a", state: "waiting")
        bare.waitingOn = "model"
        XCTAssertTrue(Presenter.requestMeta(bare, waitingOn: nil).hasPrefix("Waiting: the AI model could not run"))
        // the reason prefix comes off for the line; a reason without it is kept whole
        XCTAssertEqual(Presenter.engineLine(fromReason: "The AI model could not run: \(Self.line)"), Self.line)
        XCTAssertEqual(Presenter.engineLine(fromReason: "  out of memory "), "out of memory")
        XCTAssertNil(Presenter.engineLine(fromReason: " "))
        // only the reason, no line: the line is taken from the reason
        var w2 = AppState.WaitingOn(kind: "model")
        w2.reason = "The AI model could not run: boom"
        XCTAssertTrue(Presenter.waitingText(w2).hasSuffix("The model engine said: boom"))
        // two tasks waiting
        var w3 = w
        w3.requests = 2
        XCTAssertTrue(Presenter.waitingText(w3).hasPrefix("Your 2 tasks are waiting because"))
        // other waits are unchanged
        XCTAssertFalse(Presenter.waitsOnEngine(AppState.WaitingOn(kind: "model_down")))
        XCTAssertTrue(Presenter.waitingText(AppState.WaitingOn(kind: "model_down")).contains("isn't answering"))
    }

    func testAnEngineProblemWithNothingWaitingIsTheHeadline() throws {
        let j = #"{"v": 1, "mode": "turtle", "loop_running": true, "engine_problem": {"line": "ggml_metal: out of memory", "kind": "out_of_memory", "fix": "free_memory"}}"#
        let s = try AppState.decode(Data(j.utf8))
        let i = try XCTUnwrap(Presenter.engineIssue(s))
        XCTAssertEqual(i.fix, "free_memory")
        XCTAssertEqual(Presenter.headline(s, error: nil),
                       "Turtle's AI model could not run. The model engine said: ggml_metal: out of memory")
        // an empty line in C1 is no issue to show
        let e = try AppState.decode(Data(#"{"v": 1, "engine_problem": {"line": "  "}}"#.utf8))
        XCTAssertNil(Presenter.engineIssue(e))
    }

    func testFixesOfferedForAnEngineProblem() {
        XCTAssertEqual(Presenter.engineFixes(fix: "choose_model", unslothAvailable: false), [.chooseModel])
        XCTAssertEqual(Presenter.engineFixes(fix: "choose_model", unslothAvailable: true), [.chooseModel, .useUnsloth])
        // the fix the engine named goes first
        XCTAssertEqual(Presenter.engineFixes(fix: "use_unsloth", unslothAvailable: true), [.useUnsloth, .chooseModel])
        // Unsloth's server is offered only when it answers, and not when Turtle already uses it
        XCTAssertEqual(Presenter.engineFixes(fix: "use_unsloth", unslothAvailable: false), [.chooseModel])
        XCTAssertEqual(Presenter.engineFixes(fix: "choose_model", unslothAvailable: true, usingUnsloth: true), [.chooseModel])
        // F5: Unsloth installed but its server not running: the button says to start it first (named fix first)
        XCTAssertEqual(Presenter.engineFixes(fix: "choose_model", unslothAvailable: false, unslothInstalled: true),
                       [.chooseModel, .startUnsloth])
        XCTAssertEqual(Presenter.engineFixes(fix: "use_unsloth", unslothAvailable: false, unslothInstalled: true),
                       [.startUnsloth, .chooseModel])
        XCTAssertEqual(Presenter.engineFixes(fix: "use_unsloth", unslothAvailable: true, unslothInstalled: true),
                       [.useUnsloth, .chooseModel])
        XCTAssertEqual(Presenter.engineFixes(fix: "choose_model", unslothAvailable: false, usingUnsloth: true,
                                             unslothInstalled: true), [.chooseModel])
        XCTAssertEqual(Presenter.engineFixLabel(.startUnsloth), "Start Unsloth Studio First")
        XCTAssertEqual(Presenter.engineFixes(fix: "free_memory", unslothAvailable: false), [.freeMemory, .chooseModel])
        XCTAssertEqual(Presenter.engineFixes(fix: nil, kind: "out_of_memory", unslothAvailable: false), [.chooseModel, .freeMemory])
        XCTAssertEqual(Presenter.engineFixes(fix: "something_new", unslothAvailable: false), [.chooseModel])
        XCTAssertEqual(Presenter.engineFixLabel(.chooseModel), "Choose Another Model...")
        XCTAssertEqual(Presenter.engineFixLabel(.useUnsloth), "Use My Unsloth Server")
        XCTAssertTrue(Presenter.freeMemoryHint().contains("Try Again Now"))
    }

    func testUnslothServersParse() {
        let out = """
        [
         {
          "id": "unsloth", "engine": "unsloth", "name": "Qwen4-35B-A3B-UD-IQ2_M", "base_url": "http://127.0.0.1:8888/v1",
          "port": 8888, "model_path": "/Users/x/.cache/q.gguf", "context": null, "kind": "chat", "runs_here": true, "why": ""
         }
        ]
        """
        let rows = UnslothServer.parse(out)
        XCTAssertEqual(rows.count, 1)
        XCTAssertEqual(rows.first?.id, "unsloth")
        XCTAssertEqual(rows.first?.port, 8888)
        XCTAssertEqual(rows.first?.baseUrl, "http://127.0.0.1:8888/v1")
        XCTAssertEqual(UnslothServer.parse("[]\n").count, 0)
        XCTAssertEqual(UnslothServer.parse("").count, 0)
        XCTAssertEqual(UnslothServer.parse("model: Unsloth Studio's model server is not running here\n").count, 0)
    }

    func testFoundModelsChatOnlyWithWhyAndAlternative() throws {
        let j = """
        [{"path": "unsloth:8888", "format": "server", "source": "Unsloth Studio (running)", "name": "Qwen4-35B-A3B-UD-IQ2_M",
          "engine": "unsloth", "kind": "chat", "size_bytes": 0, "size_gb": 0, "runs_here": true, "why": "", "use_id": "unsloth"},
         {"path": "/hf/qwen4-mlx", "format": "safetensors", "source": "Hugging Face", "name": "mlx-community/Qwen4-35B-A3B-4bit",
          "kind": "chat", "size_gb": 19.8, "runs_here": false, "model_type": "qwen4_moe",
          "why": "this copy can't run on Turtle's MLX engine yet; the GGUF copy can run: Qwen4-35B-A3B-UD-IQ2_M",
          "alternative": "/hf/qwen4.gguf"},
         {"path": "/hf/qwen4.gguf", "format": "gguf", "source": "Hugging Face", "name": "Qwen4-35B-A3B-UD-IQ2_M",
          "kind": "chat", "size_gb": 24.8, "runs_here": true, "why": "", "fit": "moe",
          "note": "slower: parts of the model are read from disk", "engine": ""},
         {"path": "/hf/qwen4-mtp.gguf", "format": "gguf", "source": "Hugging Face", "name": "Qwen4-MTP", "kind": "draft",
          "size_gb": 0.9, "runs_here": false, "why": "a draft model"},
         {"path": "/hf/embed.gguf", "format": "gguf", "source": "Hugging Face", "name": "nomic-embed", "kind": "embedding",
          "size_gb": 0.3, "runs_here": false, "why": "an embedding model"},
         {"path": "/old.gguf", "source": "Ollama", "name": "llama3.2", "size_gb": 2.0}]
        """
        let all = try JSONDecoder().decode([FoundModel].self, from: Data(j.utf8))
        let chat = FoundModel.chatOnly(all)
        XCTAssertEqual(chat.map { $0.path }, ["unsloth:8888", "/hf/qwen4-mlx", "/hf/qwen4.gguf", "/old.gguf"])
        // the server row: used by id, not imported; its line says where it runs, not "0.0 GB"
        XCTAssertTrue(chat[0].isServer)
        XCTAssertEqual(chat[0].useId, "unsloth")
        XCTAssertEqual(chat[0].detail, "running now in Unsloth Studio")
        // a copy that cannot run: why (naming the copy that can), and that copy
        XCTAssertEqual(chat[1].detail, chat[1].why)
        XCTAssertEqual(chat[1].runnableAlternative(in: chat)?.path, "/hf/qwen4.gguf")
        XCTAssertNil(chat[2].runnableAlternative(in: chat))
        // the alternative must itself run and be listed
        var gone = chat[1]
        gone.alternative = "/not/listed"
        XCTAssertNil(gone.runnableAlternative(in: chat))
        // a fit with a cost says so
        XCTAssertTrue(chat[2].detail.contains("slower: parts of the model are read from disk"), chat[2].detail)
        XCTAssertEqual(chat[2].fit, "moe")
        // older rows without kind are chat
        XCTAssertTrue(chat[3].isChat)
        XCTAssertFalse(chat[3].isServer)
    }

    func testLMStudioServerRows() throws {
        let j = """
        [{"path": "lmstudio:qwen4-35b-a3b-mlx", "format": "server", "source": "LM Studio (running)", "name": "qwen4-35b-a3b-mlx",
          "engine": "lmstudio", "kind": "chat", "size_gb": 0, "runs_here": true, "why": "", "note": "", "use_id": "lmstudio:qwen4-35b-a3b-mlx"},
         {"path": "lmstudio:gemma", "format": "server", "source": "LM Studio (running)", "name": "gemma", "engine": "lmstudio",
          "kind": "chat", "runs_here": true, "why": "", "note": "loaded with only 4096 tokens of context", "use_id": "lmstudio:gemma"},
         {"path": "/m/x.gguf", "source": "Ollama", "name": "x"}]
        """
        let rows = try JSONDecoder().decode([FoundModel].self, from: Data(j.utf8))
        XCTAssertEqual(rows[0].detail, "running now in LM Studio")
        XCTAssertEqual(rows[1].detail, "running now in LM Studio · loaded with only 4096 tokens of context")
        // only the chosen one of several loaded models is in use; nothing is while no model is chosen
        XCTAssertEqual(rows.map { $0.inUse("lmstudio:gemma") }, [false, true, false])
        XCTAssertEqual(rows.map { $0.inUse(nil) }, [false, false, false])
    }

    func testTypedModelPath() {
        let p = { (s: String) in FoundModel.typedPath(s, home: "/Users/x")?.path }
        XCTAssertEqual(p("  /m/Qwen 3/q.gguf\n"), "/m/Qwen 3/q.gguf")
        XCTAssertEqual(p("~/models/q.gguf"), "/Users/x/models/q.gguf")
        XCTAssertEqual(p("~"), "/Users/x")
        XCTAssertEqual(p("'/m/Qwen 3/q.gguf'"), "/m/Qwen 3/q.gguf")
        XCTAssertEqual(p("\"~/a b\""), "/Users/x/a b")
        XCTAssertEqual(p("/m/Qwen\\ 3/q\\(1\\).gguf"), "/m/Qwen 3/q(1).gguf")
        XCTAssertEqual(p("file:///m/Qwen%203/q.gguf"), "/m/Qwen 3/q.gguf")
        for bad in ["", "   ", "q.gguf", "models/q.gguf", "~other/q.gguf"] { XCTAssertNil(p(bad), bad) }
    }

    func testModelListRowsOfferOnlyChatModelsThatRun() throws {
        let j = """
        [{"id": "qwen3.5-9b", "name": "Qwen3.5 9B", "here": true, "kind": "chat"},
         {"id": "qwen4-mlx", "name": "Qwen4 MLX", "here": true, "kind": "chat", "runs_here": false, "why": "qwen4_moe"},
         {"id": "mtp", "name": "MTP", "here": true, "kind": "draft"},
         {"id": "old", "name": "Old", "here": true},
         {"id": "rec", "name": "Recommended", "here": false}]
        """
        let rows = try JSONDecoder().decode([ModelRow].self, from: Data(j.utf8))
        XCTAssertEqual(rows.filter { $0.offerable }.map { $0.id }, ["qwen3.5-9b", "old"])
        XCTAssertEqual(rows[1].why, "qwen4_moe")
        XCTAssertFalse(rows[2].isChat)
    }

    // MARK: Start Fresh

    static let dryRun = """
    {
     "dry_run": true,
     "backup": "/Users/you/turtle-reset-20261214T160000Z",
     "organisms": [
      {
       "organism": "/Users/you/Turtle",
       "id": "a1b2c3d4e5f6"
      }
     ],
     "moves": [
      {"what": "organism", "from": "/Users/you/Turtle", "to": "/Users/you/turtle-reset-20261214T160000Z/organisms/Turtle"},
      {"what": "turtle private state", "from": "/Users/you/.local/state/organism/a1b2c3d4e5f6",
       "to": "/Users/you/turtle-reset-20261214T160000Z/turtle-state/a1b2c3d4e5f6"},
      {"what": "service file", "from": "/Users/you/Library/LaunchAgents/to.organism.turtle.a1b2c3d4e5f6.plist",
       "to": "/Users/you/turtle-reset-20261214T160000Z/services/to.organism.turtle.a1b2c3d4e5f6.plist"},
      {"what": "app support folder", "from": "/Users/you/Library/Application Support/Coherent Turtle",
       "to": "/Users/you/turtle-reset-20261214T160000Z/app-support/Coherent Turtle"}
     ],
     "refused": [{"organism": "/Users/you", "why": "not moved: it is your home folder or above it"}],
     "engines_to_stop": [{"pid": 4242, "organism_id": "f8e277d26f02", "organism": null, "orphan": true, "program": "llama-server"}],
     "include_models": false,
     "kept": ["/Users/you/.local/share/seedling"],
     "app_login_item": "the app unregisters its own login item before --go"
    }
    """

    func testStartFreshPlanReadsAndSaysWhatMoves() throws {
        let home = URL(fileURLWithPath: "/Users/you")
        let p = try XCTUnwrap(FreshPlan.parse(Self.dryRun))
        XCTAssertEqual(p.organisms?.first?.id, "a1b2c3d4e5f6")
        XCTAssertEqual(p.lines(home: home), [
            "Turtle folder: ~/Turtle",
            "Turtle's records (requests, results, history): ~/.local/state/organism/a1b2c3d4e5f6",
            "Background start-up file: ~/Library/LaunchAgents/to.organism.turtle.a1b2c3d4e5f6.plist",
            "This app's settings: ~/Library/Application Support/Coherent Turtle",
        ])
        XCTAssertEqual(p.engineCount, 1)
        XCTAssertEqual(p.enginesLine, "• Model engines still running are stopped (1)")
        let q = FreshPlan.parse("""
        {"backup": "/x", "engines_to_stop": [{"pid": 1, "orphan": false}, {"pid": 2, "orphan": false, "other": true}]}
        """)
        XCTAssertEqual(q?.otherEngineCount, 1)
        XCTAssertEqual(q?.enginesLine, "• Model engines still running are stopped (2, including 1 for a folder that is not "
                       + "moved; it starts again when needed)")
        XCTAssertEqual(p.keptModels(home: home), "~/.local/share/seedling")
        XCTAssertEqual(p.refusedLines(home: home), ["Stays where it is: ~ (not moved: it is your home folder or above it)"])
        XCTAssertNil(p.ok)          // a dry run is not a result
        XCTAssertNil(p.moved)
        XCTAssertEqual(FreshPlan.whatWords("downloaded models and engines"), "Downloaded models and engines")
        XCTAssertEqual(FreshPlan.whatWords("something new"), "Something new")
        XCTAssertTrue(FreshPlan.modelsLine(moved: false, kept: "~/.local/share/seedling").hasPrefix("Kept in ~/.local/share/seedling, so"))
        XCTAssertTrue(FreshPlan.modelsLine(moved: true, kept: nil).hasPrefix("They are downloaded again"))
        // with models moved, nothing is said to be kept
        var withModels = p
        withModels.includeModels = true
        XCTAssertNil(withModels.keptModels(home: home))
    }

    func testStartFreshArgumentsAndPermissionsReset() {
        XCTAssertEqual(FreshPlan.arguments(go: false, includeModels: false), ["turtle", "start-fresh", "--dry-run"])
        XCTAssertEqual(FreshPlan.arguments(go: true, includeModels: true),
                       ["turtle", "start-fresh", "--go", "--include-models"])
        XCTAssertEqual(FreshPlan.permissionsResetArguments(bundleId: "to.organism.turtle.app"),
                       ["reset", "All", "to.organism.turtle.app"])
    }

    func testStartFreshResultEvenWhenAMoveFailed() throws {
        let home = URL(fileURLWithPath: "/Users/you")
        let ok = """
        {
         "ok": true,
         "backup": "/Users/you/turtle-reset-20261214T160000Z",
         "moved": [{"what": "organism", "from": "/Users/you/Turtle", "to": "/Users/you/turtle-reset-20261214T160000Z/organisms/Turtle"}],
         "failed": [],
         "stopped": ["launchd agent to.organism.turtle.a1b2c3d4e5f6 stopped", "stopped model engines [4242]"],
         "pins_forgotten": ["/Users/you/Turtle"], "refused": [], "kept": [],
         "undo": "move each 'to' back to its 'from' (manifest.json)"
        }
        """
        let r = try XCTUnwrap(FreshPlan.parse(ok))
        XCTAssertEqual(r.ok, true)
        XCTAssertEqual(r.moved?.count, 1)
        XCTAssertEqual(r.outcome(home: home),
                       "Everything was moved to ~/turtle-reset-20261214T160000Z. Move it back from there if you need it.")
        // exit 1: the JSON is still the answer (printed after a warning line)
        let bad = "warning: something\n" + ok.replacingOccurrences(of: "\"failed\": []", with: """
        "failed": [{"what": "organism", "from": "/Users/you/my-org", "to": "/x", "error": "PermissionError: denied"}]
        """).replacingOccurrences(of: "\"ok\": true", with: "\"ok\": false")
        let b = try XCTUnwrap(FreshPlan.parse(bad))
        XCTAssertEqual(b.ok, false)
        XCTAssertEqual(b.failed?.first?.error, "PermissionError: denied")
        XCTAssertTrue(b.outcome(home: home).contains("except ~/my-org (PermissionError: denied)"), b.outcome(home: home))
        XCTAssertTrue(b.outcome(home: home).hasSuffix("Nothing was deleted."))
        // nothing readable
        XCTAssertNil(FreshPlan.parse("Traceback (most recent call last):\n"))
    }

    // the app's record after Start Fresh is a new one: no saved organism, so first-run setup shows (T: createFresh
    // carried on with app.json's saved folder)
    func testAFreshAppRecordHasNoOrganism() throws {
        let dir = FileManager.default.temporaryDirectory.appendingPathComponent("ef2-\(UUID().uuidString)")
        defer { try? FileManager.default.removeItem(at: dir) }
        var c = AppConfig()
        c.organismPath = "/Users/you/Turtle"
        c.createdByApp = true
        c.firstRunDone = true
        let f = dir.appendingPathComponent("app.json")
        try c.save(to: f)
        XCTAssertEqual(AppConfig.load(from: f).organismPath, "/Users/you/Turtle")
        try AppConfig().save(to: f)
        let fresh = AppConfig.load(from: f)
        XCTAssertNil(fresh.organismPath)
        XCTAssertFalse(fresh.createdByApp)
        XCTAssertFalse(fresh.firstRunDone)
    }
}
