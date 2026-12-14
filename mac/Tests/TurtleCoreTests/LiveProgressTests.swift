import XCTest
@testable import TurtleCore

/// The local model is never a silent wait (owner 2026-12-14): the live view's model block and setup's load row.
final class LiveProgressTests: XCTestCase {
    func decode(_ s: String) -> LiveState {
        try! JSONDecoder().decode(LiveState.self, from: Data(s.utf8))
    }

    func testPreparingDecodesAndSaysSo() {
        let l = decode("""
        {"running": true, "preparing": true, "request": "make me a landing page", "minutes": 0,
         "last_activity_sec": 0, "stall_after_sec": 720, "events": [],
         "model": {"phase": "loading", "name": "Qwen3.5-9B-Q4_K_M", "pct": 43, "detail": "2.4 of 5.6 GB read into memory",
                   "since_sec": 41}}
        """)
        XCTAssertEqual(l.preparing, true)
        XCTAssertEqual(l.model?.pct, 43)
        let line = Presenter.modelLine(l.model!)
        XCTAssertEqual(line?.progress, 0.43)
        XCTAssertTrue(line!.text.hasPrefix("Loading "))
        XCTAssertTrue(line!.text.contains("43% · 0:41"), line!.text)
        XCTAssertFalse(Presenter.activity(l).stalled)
        XCTAssertEqual(Presenter.liveTitle(l), "Make me a landing page")
    }

    func testReadingWritingThinkingLines() {
        var a = LiveState.ModelActivity(phase: "reading")
        a.promptPct = 51
        a.sinceSec = 20
        XCTAssertEqual(Presenter.modelLine(a)?.text, "Reading your request and its files · 51% · 0:20")
        XCTAssertEqual(Presenter.modelLine(a)?.progress, 0.51)
        a.promptPct = nil
        a.sinceSec = 80
        XCTAssertEqual(Presenter.modelLine(a)?.text, "Waiting for the model to read your request · 1:20")
        var w = LiveState.ModelActivity(phase: "writing")
        w.tokensPerSec = 4.96
        w.sinceSec = 10
        XCTAssertEqual(Presenter.modelLine(w)?.text, "Writing · 5.0 tokens a second · 0:10")
        w.phase = "thinking"
        w.tokensPerSec = 23
        XCTAssertEqual(Presenter.modelLine(w)?.text, "Thinking · 23 tokens a second · 0:10")
        XCTAssertNil(Presenter.modelLine(LiveState.ModelActivity(phase: "idle")))
    }

    func testModelBlockKeysDecode() {
        let l = decode("""
        {"running": true, "model": {"phase": "writing", "tokens": 50, "tokens_per_sec": 5.0, "text": "Here is",
          "thinking": false, "slow_why": "parts of it are read from the disk", "last_token_sec": 0, "prompt_pct": null}}
        """)
        XCTAssertEqual(l.model?.tokens, 50)
        XCTAssertEqual(l.model?.tokensPerSec, 5.0)
        XCTAssertEqual(l.model?.text, "Here is")
        XCTAssertEqual(l.model?.slowWhy, "parts of it are read from the disk")
        XCTAssertEqual(l.model?.lastTokenSec, 0)
    }

    func testContinuingRequestMeta() {
        let r = try! JSONDecoder().decode(AppState.Request.self, from: Data("""
        {"id": "r1", "asked": "build me a Snake web game", "at": "2026-12-14T20:00:00Z", "state": "waiting",
         "waiting_on": "continue", "reason": "The model's answer reached its length limit (about 16384 tokens)"}
        """.utf8))
        let m = Presenter.requestMeta(r, waitingOn: nil, now: Date(timeIntervalSince1970: 1_797_278_000))
        XCTAssertTrue(m.hasPrefix("Continuing: the answer reached the model's length limit"), m)
    }

    func testSetupLoadLine() {
        let s = LoadingState.parse("""
        {"load": {"model": "Qwen3.5 9B", "engine": "llama.cpp", "phase": "loading", "pct": 12,
                  "pct_from": "memory", "since_sec": 7, "detail": "0.7 of 5.6 GB read into memory"}}
        """)
        XCTAssertNotNil(s?.load)
        let l = Presenter.setupLoadLine(s!.load!, seconds: 7)
        XCTAssertTrue(l.text.contains("into memory · 12% · 0:07"), l.text)
        XCTAssertEqual(l.progress, 0.12)
        var r = s!.load!
        r.phase = "ready"
        XCTAssertTrue(Presenter.setupLoadLine(r, seconds: 65).text.hasSuffix("loaded · 1:05"))
        r.phase = "stopped"
        XCTAssertTrue(Presenter.setupLoadLine(r, seconds: 3).text.hasPrefix("Starting "))
        XCTAssertNil(LoadingState.parse("{\"load\": null}")?.load)
        XCTAssertEqual(Presenter.clock(3725), "1:02:05")
    }
}
