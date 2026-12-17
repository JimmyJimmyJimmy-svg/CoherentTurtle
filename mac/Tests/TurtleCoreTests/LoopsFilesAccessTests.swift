import XCTest
@testable import TurtleCore

/// P2.6: folders, capabilities, loops and files, against the frozen command/JSON contract (DESIGN_P2_6.md).
final class LoopsFilesAccessTests: XCTestCase {
    static let utc: Calendar = {
        var c = Calendar(identifier: .gregorian)
        c.timeZone = TimeZone(identifier: "UTC")!
        c.locale = Locale(identifier: "en_GB")      // 24-hour times (the 12-hour form: testTwelveHourTimes)
        return c
    }()

    func testTwelveHourTimes() {
        var us = Self.utc
        us.locale = Locale(identifier: "en_US")
        XCTAssertTrue(Presenter.twelveHour(us))
        XCTAssertFalse(Presenter.twelveHour(Self.utc))
        XCTAssertEqual(Presenter.shownClock(hour: 8, minute: 5, calendar: us), "8:05 AM")
        XCTAssertEqual(Presenter.shownClock(hour: 0, minute: 0, calendar: us), "12:00 AM")
        XCTAssertEqual(Presenter.shownClock(hour: 12, minute: 30, calendar: us), "12:30 PM")
        XCTAssertEqual(Presenter.shownClock(hour: 18, minute: 30, calendar: us), "6:30 PM")
        XCTAssertEqual(Presenter.shownClock(hour: 18, minute: 30, calendar: Self.utc), "18:30")
        XCTAssertEqual(Presenter.shownSchedule("Every day at 18:30", calendar: us), "Every day at 6:30 PM")
        XCTAssertEqual(Presenter.shownSchedule("Weekdays at 08:00", calendar: Self.utc), "Weekdays at 08:00")
        XCTAssertEqual(Presenter.shownSchedule("Every 30 minutes", calendar: us), "Every 30 minutes")
        XCTAssertEqual(Presenter.clock(hour: 18, minute: 30), "18:30")       // the toolkit's form never changes
    }
    // Monday 2026-12-14 10:00 UTC
    static let now = Presenter.date("2026-12-14T10:00:00Z")!

    static func ok(_ out: String) -> CommandResult { CommandResult(code: 0, out: out, err: "", timedOut: false) }

    // MARK: folders

    static let foldersJSON = """
    {"folders": [{"path": "/Users/you/Documents/Taxes", "label": "Taxes", "added_at": "2026-12-14T09:00:00Z", "access": "ok"},
                 {"path": "/Users/you/Desktop/Shots/", "label": null, "added_at": "2026-12-14T09:05:00Z", "access": "denied"},
                 {"path": "/Volumes/Gone/Old", "label": "Old", "added_at": "2026-12-01T09:00:00Z", "access": "missing"},
                 {"path": "/Users/you/Projects", "label": "Projects", "added_at": "2026-12-14T09:06:00Z", "access": "unknown",
                  "future": 1}],
     "own": "/Users/you/Turtle"}
    """

    func testDecodesFolders() throws {
        let f = try JSONDecoder().decode(FolderList.self, from: Data(Self.foldersJSON.utf8))
        XCTAssertEqual(f.folders.count, 4)
        XCTAssertEqual(f.own, "/Users/you/Turtle")
        XCTAssertEqual(f.folders[0].addedAt, "2026-12-14T09:00:00Z")
        XCTAssertEqual(f.folders[0].name, "Taxes")
        XCTAssertEqual(f.folders[1].name, "Shots")                     // no label: the folder's own name
        XCTAssertNil(Presenter.folderAccess(f.folders[0]).text)
        XCTAssertTrue(Presenter.folderAccess(f.folders[1], name: "Shelly").warn)
        XCTAssertTrue(Presenter.folderAccess(f.folders[1], name: "Shelly").text!.contains("Shelly"))
        XCTAssertEqual(Presenter.folderAccess(f.folders[2]).text, "This folder is no longer there. Remove it, or put it back.")
        XCTAssertEqual(Presenter.folderAccess(f.folders[3]).text, "Not checked yet.")
        XCTAssertFalse(Presenter.folderAccess(f.folders[3]).warn)
        // an answer without the list (older toolkit) is an empty list, not a failure
        XCTAssertEqual(try JSONDecoder().decode(FolderList.self, from: Data("{}".utf8)).folders, [])
    }

    func testFolderArgumentsAndRefusal() {
        XCTAssertEqual(Toolkit.foldersArguments(), ["turtle", "folders", "--json"])
        XCTAssertEqual(Toolkit.foldersArguments("add", path: "/Users/you/Documents/Taxes"),
                       ["turtle", "folders", "add", "/Users/you/Documents/Taxes"])
        XCTAssertEqual(Toolkit.foldersArguments("remove", path: "/x y"), ["turtle", "folders", "remove", "/x y"])
        XCTAssertEqual(Toolkit.foldersArguments("check"), ["turtle", "folders", "check", "--json"])
        // exit 2: the toolkit's one sentence, shown as it is
        let refused = CommandResult(code: 2, out: "", err: "Turtle can't be given your whole home folder. Pick a folder inside it.\n",
                                    timedOut: false)
        let (v, msg) = Toolkit.decodeReply(refused, as: FolderList.self)
        XCTAssertNil(v)
        XCTAssertEqual(msg, "Turtle can't be given your whole home folder. Pick a folder inside it.")
        // a warning line before the JSON is not the answer
        let (w, e) = Toolkit.decodeReply(Self.ok("note: checked\n" + Self.foldersJSON.replacingOccurrences(of: "\n", with: " ") + "\n"),
                                         as: FolderList.self)
        XCTAssertNil(e)
        XCTAssertEqual(w?.folders.count, 4)
        // pretty-printed JSON over several lines still reads
        XCTAssertEqual(Toolkit.decodeReply(Self.ok(Self.foldersJSON), as: FolderList.self).0?.folders.count, 4)
        // worked but printed nothing readable: ok, the caller lists again
        let (n, ne) = Toolkit.decodeReply(Self.ok("Added.\n"), as: FolderList.self)
        XCTAssertNil(n); XCTAssertNil(ne)
        let slow = CommandResult(code: 15, out: "", err: "", timedOut: true)
        XCTAssertEqual(Toolkit.decodeReply(slow, as: FolderList.self).1, "Turtle took too long to answer. Try again in a moment.")
    }

    func testFolderWords() {
        XCTAssertEqual(Presenter.folderName("/Users/you/Documents/Taxes"), "Taxes")
        XCTAssertEqual(Presenter.folderName("/Users/you/Documents/Taxes/"), "Taxes")
        XCTAssertEqual(Presenter.allowLabel("/Users/you/Documents/Taxes"), "Allow Taxes")
        XCTAssertEqual(Presenter.folderRefused("/Users/you/Documents/Taxes", name: "Shelly"),
                       "Shelly wanted to use Taxes, which it may not use.")
        XCTAssertEqual(Presenter.tilde("/Users/you/Documents/Taxes", home: "/Users/you"), "~/Documents/Taxes")
        XCTAssertEqual(Presenter.tilde("/Users/yourself/x", home: "/Users/you"), "/Users/yourself/x")
        XCTAssertEqual(Presenter.neededFolder(reasonKind: "folder_not_granted", needsFolder: "/a/B"), "/a/B")
        XCTAssertNil(Presenter.neededFolder(reasonKind: "model_down", needsFolder: "/a/B"))
        XCTAssertNil(Presenter.neededFolder(reasonKind: "folder_not_granted", needsFolder: ""))
    }

    func testResultsCarryTheFolderTheTaskWanted() throws {
        let j = """
        {"v": 1, "loops_on": 2, "files_total": 17,
         "requests": [{"id": "r1", "asked": "Sort my tax receipts", "state": "failed", "reason_kind": "folder_not_granted",
                       "needs_folder": "/Users/you/Documents/Taxes", "reason": "Turtle may not use Taxes."}],
         "results": [{"turn_id": "t1", "outcome": "crash", "reason": "Turtle may not use Taxes.",
                      "reason_kind": "folder_not_granted", "needs_folder": "/Users/you/Documents/Taxes"}]}
        """
        let s = try AppState.decode(Data(j.utf8))
        XCTAssertEqual(s.loopsOn, 2)
        XCTAssertEqual(s.filesTotal, 17)
        XCTAssertEqual(s.requests?.first?.needsFolder, "/Users/you/Documents/Taxes")
        XCTAssertEqual(s.results?.first?.reasonKind, "folder_not_granted")
        XCTAssertEqual(s.results?.first?.needsFolder, "/Users/you/Documents/Taxes")
        XCTAssertTrue(s.results?.first?.failed == true)
    }

    // MARK: capabilities

    static let capabilitiesJSON = """
    {"capabilities": [
      {"id": "files", "name": "Work on files in your folders", "on": true, "can_switch": false, "status": "works", "detail": ""},
      {"id": "web_search", "name": "Search the web", "on": true, "can_switch": true, "status": "works",
       "detail": "Searches go to Exa, a search service."},
      {"id": "browser", "name": "Use a web browser", "on": true, "can_switch": true, "status": "needs_setup",
       "detail": "The browser is downloaded the first time it is used."},
      {"id": "web_fetch", "name": "Read a web page", "on": false, "can_switch": true, "status": "off", "detail": null},
      {"id": "own_browser", "name": "Use your own Chrome", "on": false, "can_switch": false, "status": "not_on_this_mac",
       "detail": "Not yet."},
      {"id": "x", "name": "Something new", "on": true, "can_switch": true, "status": "needs_key"}]}
    """

    func testDecodesCapabilities() throws {
        let c = try JSONDecoder().decode(CapabilityList.self, from: Data(Self.capabilitiesJSON.utf8)).capabilities
        XCTAssertEqual(c.count, 6)
        XCTAssertEqual(c[0].canSwitch, false)
        XCTAssertEqual(c[1].detail, "Searches go to Exa, a search service.")
        XCTAssertEqual(c.map { Presenter.capabilityStatus($0).text },
                       ["Works", "Works", "Needs setup", "Off", "Not on this Mac", "Needs a key"])
        XCTAssertEqual(Presenter.capabilityStatus(c[2]).tone, .attention)
        XCTAssertEqual(Presenter.capabilityStatus(c[4]).tone, .unavailable)
        XCTAssertEqual(Toolkit.capabilitiesArguments(), ["turtle", "capabilities", "--json"])
        XCTAssertEqual(Toolkit.capabilitiesArguments("browser", on: false), ["turtle", "capabilities", "off", "browser"])
        XCTAssertEqual(Toolkit.capabilitiesArguments("browser", on: true), ["turtle", "capabilities", "on", "browser"])
    }

    // MARK: loops

    static let loopsJSON = """
    {"loops": [
      {"id": "l-a1b2c3", "name": "BTC check", "task": "Check BTC price movements and tell me if it moved more than 3%",
       "schedule": "Every 30 minutes", "every_min": 30, "daily": null, "days": null, "on": true, "notify": true,
       "next_run_at": "2026-12-14T10:12:00Z", "next_in_min": 12, "last_run_at": "2026-12-14T09:42:00Z",
       "last_result": "done", "last_result_at": "2026-12-14T09:44:00Z"},
      {"id": "l-d4e5f6", "name": "Morning summary", "task": "Read my notes and write a summary", "schedule": "Weekdays at 08:00",
       "every_min": null, "daily": "08:00", "days": "weekdays", "on": true, "notify": false,
       "next_run_at": "2026-12-15T08:00:00Z", "next_in_min": 1320, "last_run_at": "2026-12-11T08:00:00Z",
       "last_result": "failed", "last_result_at": "2026-12-11T08:03:00Z"},
      {"id": "l-000001", "name": "", "task": "Tidy the Downloads folder", "schedule": null, "every_min": null,
       "daily": "18:30", "days": "all", "on": false, "notify": true, "next_run_at": null, "next_in_min": null,
       "last_run_at": null, "last_result": null, "last_result_at": null}]}
    """

    func testDecodesLoops() throws {
        let l = try JSONDecoder().decode(LoopList.self, from: Data(Self.loopsJSON.utf8)).loops
        XCTAssertEqual(l.count, 3)
        XCTAssertEqual(l[0].everyMin, 30)
        XCTAssertEqual(l[0].nextInMin, 12)
        XCTAssertEqual(l[1].days, "weekdays")
        XCTAssertEqual(l[1].notify, false)
        XCTAssertEqual(l[2].title, "Tidy the Downloads folder")       // no name: the task
        XCTAssertEqual(l[2].scheduleWords, "Every day at 18:30")       // no words from the toolkit: said here
        XCTAssertFalse(l[2].isOn)
        let add = try JSONDecoder().decode(LoopReply.self, from: Data("{\"loop\": {\"id\": \"l-1\", \"name\": \"x\", \"task\": \"t\", \"every_min\": 60, \"on\": true}}".utf8))
        XCTAssertEqual(add.loop?.id, "l-1")
        XCTAssertEqual(add.loop.flatMap(LoopSchedule.init)?.words, "Every hour")
        let rm = try JSONDecoder().decode(LoopReply.self, from: Data("{\"removed\": \"l-1\"}".utf8))
        XCTAssertEqual(rm.removed, "l-1")
        XCTAssertNil(rm.loop)
    }

    func testLoopRowWords() throws {
        let l = try JSONDecoder().decode(LoopList.self, from: Data(Self.loopsJSON.utf8)).loops
        let n = Self.now, c = Self.utc
        XCTAssertEqual(Presenter.loopNext(l[0], now: n, calendar: c), "Next run in 12 min")
        XCTAssertEqual(Presenter.loopLast(l[0], now: n, calendar: c), "Last: done 09:44")
        XCTAssertEqual(Presenter.loopNext(l[1], now: n, calendar: c), "Next run tomorrow at 08:00")
        XCTAssertEqual(Presenter.loopLast(l[1], now: n, calendar: c), "Last: did not finish Fri 08:03")
        XCTAssertTrue(Presenter.loopLastBad(l[1]))
        XCTAssertEqual(Presenter.loopNext(l[2], now: n, calendar: c), "Off")
        XCTAssertEqual(Presenter.loopLast(l[2], now: n, calendar: c), "Not run yet")
        var x = l[0]
        x.nextInMin = 125
        XCTAssertEqual(Presenter.loopNext(x, now: n, calendar: c), "Next run in 2 h 5 min")
        x.nextInMin = 60
        XCTAssertEqual(Presenter.loopNext(x, now: n, calendar: c), "Next run in 1 h")
        x.nextInMin = 0
        XCTAssertEqual(Presenter.loopNext(x, now: n, calendar: c), "Next run any moment")
        x.nextInMin = nil                                                // from next_run_at
        x.nextRunAt = "2026-12-14T10:30:00Z"
        XCTAssertEqual(Presenter.loopNext(x, now: n, calendar: c), "Next run in 30 min")
        x.nextRunAt = "2026-12-19T08:00:00Z"
        XCTAssertEqual(Presenter.loopNext(x, now: n, calendar: c), "Next run Saturday at 08:00")
        x.nextRunAt = nil
        XCTAssertEqual(Presenter.loopNext(x, now: n, calendar: c), "Not scheduled yet")
        x.lastResult = "working"
        XCTAssertEqual(Presenter.loopNext(x, now: n, calendar: c), "Running now")
        XCTAssertEqual(Presenter.loopLast(x, now: n, calendar: c), "Working on it now")
        x.lastResult = "queued"
        XCTAssertEqual(Presenter.loopLast(x, now: n, calendar: c), "Waiting to start")
        x.lastResult = "skipped_busy"; x.lastResultAt = "2026-12-13T22:15:00Z"
        XCTAssertEqual(Presenter.loopLast(x, now: n, calendar: c), "Last: skipped, the last run was still going yesterday 22:15")
        x.lastResult = "stopped"; x.lastResultAt = "2026-11-30T10:00:00Z"
        XCTAssertEqual(Presenter.loopLast(x, now: n, calendar: c), "Last: stopped 30 Nov")
    }

    func testScheduleChoicesAndEveryWords() {
        XCTAssertEqual(LoopSchedule.Choice.allCases.map { $0.title },
                       ["Every 15 minutes", "Every 30 minutes", "Every hour", "Every day at...", "Weekdays at..."])
        XCTAssertEqual(LoopSchedule.Choice.allCases.map { $0.schedule(time: "08:00").every },
                       ["15m", "30m", "hourly", "daily@08:00", "weekdays@08:00"])
        XCTAssertEqual(LoopSchedule.Choice.allCases.map { $0.schedule(time: "08:00").words },
                       ["Every 15 minutes", "Every 30 minutes", "Every hour", "Every day at 08:00", "Weekdays at 08:00"])
        XCTAssertEqual(LoopSchedule.minutes(120).every, "2h")
        XCTAssertEqual(LoopSchedule.minutes(120).words, "Every 2 hours")
        XCTAssertEqual(LoopSchedule.minutes(45).every, "45m")
        XCTAssertNil(LoopSchedule.minutes(45).choice)                  // kept as it is when edited
        XCTAssertEqual(LoopSchedule.weekdays("07:30").choice, .weekdays)
        XCTAssertEqual(LoopSchedule.daily("07:30").time, "07:30")
        XCTAssertTrue(LoopSchedule.Choice.daily.needsTime)
        XCTAssertFalse(LoopSchedule.Choice.hourly.needsTime)
        XCTAssertEqual(Presenter.clock(hour: 8, minute: 5), "08:05")
        XCTAssertEqual(Presenter.parseClock("08:05")?.minute, 5)
        XCTAssertNil(Presenter.parseClock("25:00"))
        XCTAssertNil(Presenter.parseClock("8"))
        XCTAssertEqual(Presenter.loopMade("Every hour", name: "Shelly"), "Loop made: Shelly will do this every hour. See Loops.")
        XCTAssertEqual(Presenter.loopMade("Weekdays at 08:00"), "Loop made: Turtle will do this weekdays at 08:00. See Loops.")
    }

    func testLoopArguments() {
        XCTAssertEqual(Toolkit.loopAddArguments(every: "30m", name: "BTC check", task: "Check the BTC price"),
                       ["turtle", "loops", "add", "--every=30m", "--name=BTC check", "--", "Check the BTC price"])
        // no name: the toolkit names it; a task that looks like an option stays the task (after --)
        XCTAssertEqual(Toolkit.loopAddArguments(every: "daily@08:00", name: "  ", task: "--help me"),
                       ["turtle", "loops", "add", "--every=daily@08:00", "--", "--help me"])
        // notify off in the same call (no follow-up edit); a name that looks like a flag stays a name
        XCTAssertEqual(Toolkit.loopAddArguments(every: "hourly", name: "--on", task: "T", notify: false),
                       ["turtle", "loops", "add", "--every=hourly", "--name=--on", "--notify=off", "--", "T"])
        XCTAssertEqual(Toolkit.loopEditArguments(id: "l-1", on: false), ["turtle", "loops", "edit", "l-1", "--off"])
        XCTAssertEqual(Toolkit.loopEditArguments(id: "l-1", name: "N", every: "hourly", notify: true, task: "T"),
                       ["turtle", "loops", "edit", "l-1", "--name=N", "--every=hourly", "--notify=on", "--", "T"])
        // the name cleared: --name= (the toolkit names it after the task again)
        XCTAssertEqual(Toolkit.loopEditArguments(id: "l-1", name: "  "), ["turtle", "loops", "edit", "l-1", "--name="])
    }

    // MARK: files

    static let artifactsJSON = """
    {"groups": [
      {"title": "Older task", "turn_id": "t1", "request": "r1.json", "t": "2026-12-13T09:00:00Z",
       "files": [{"path": "/Users/you/Turtle/old.md", "name": "old.md", "action": "created", "kind": "text", "bytes": 812,
                  "exists": false, "t": "2026-12-13T09:00:00Z"}]},
      {"title": "Sort my tax receipts", "turn_id": "t2", "request": "r2.json", "t": "2026-12-14T09:30:00Z",
       "files": [{"path": "/Users/you/Documents/Taxes/2026.csv", "name": "2026.csv", "action": "created", "kind": "text",
                  "bytes": 2400, "exists": true, "t": "2026-12-14T09:30:00Z"},
                 {"path": "/Users/you/Documents/Taxes/summary.pdf", "name": "summary.pdf", "action": "edited", "kind": "pdf",
                  "bytes": 1100000, "exists": true, "t": "2026-12-14T09:29:00Z"},
                 {"path": "/Users/you/Turtle/chart.png", "name": "", "action": "created", "kind": "image", "bytes": null,
                  "exists": true, "t": "2026-12-14T09:28:00Z"}]},
      {"title": null, "turn_id": null, "request": null, "t": null, "files": []}]}
    """

    func testDecodesArtifacts() throws {
        let a = try JSONDecoder().decode(ArtifactList.self, from: Data(Self.artifactsJSON.utf8))
        XCTAssertEqual(a.groups.count, 3)
        XCTAssertEqual(a.fileCount, 4)
        XCTAssertEqual(a.newestFirst.map { $0.turnId }, ["t2", "t1", nil])
        let f = a.groups[1].files
        XCTAssertEqual(f[0].bytes, 2400)
        XCTAssertEqual(f[2].displayName, "chart.png")
        XCTAssertEqual(Presenter.fileMeta(f[0]), "Created · 2.4 KB")
        XCTAssertEqual(Presenter.fileMeta(f[1]), "Edited · 1.1 MB")
        XCTAssertEqual(Presenter.fileMeta(f[2]), "Created")
        XCTAssertEqual(Presenter.fileMeta(a.groups[0].files[0]), "No longer there")
        XCTAssertFalse(a.groups[0].files[0].isThere)
        XCTAssertEqual(f.map { Presenter.fileIcon($0.kind) }, ["doc.text", "doc.richtext", "photo"])
        XCTAssertEqual(Presenter.fileIcon("other"), "doc")
        XCTAssertEqual(Presenter.groupTitle(a.groups[2]), "A task")
        XCTAssertNotEqual(a.groups[0].id, a.groups[1].id)
    }

    func testFileWordsAndNewCount() {
        XCTAssertEqual(Presenter.size(1), "1 byte")
        XCTAssertEqual(Presenter.size(999), "999 bytes")
        XCTAssertEqual(Presenter.size(1000), "1.0 KB")
        XCTAssertEqual(Presenter.size(999_999), "1.0 MB")
        XCTAssertEqual(Presenter.size(3_000_000_000), "3.0 GB")
        XCTAssertEqual(Presenter.filesNew(total: 17, seen: 12), 5)
        XCTAssertNil(Presenter.filesNew(total: 17, seen: 17))
        XCTAssertNil(Presenter.filesNew(total: 17, seen: nil))        // never opened: nothing called new
        XCTAssertNil(Presenter.filesNew(total: nil, seen: 3))
        XCTAssertNil(Presenter.filesNew(total: 2, seen: 5))           // records pruned: not negative
    }

    func testConfigWithoutFilesSeenStillLoads() throws {
        // an app.json written before filesSeen existed (the key absent) still loads with everything else kept
        var before = AppConfig()
        before.firstRunDone = true
        var obj = try JSONSerialization.jsonObject(with: JSONEncoder().encode(before)) as! [String: Any]
        obj.removeValue(forKey: "filesSeen")
        let c = try JSONDecoder().decode(AppConfig.self, from: JSONSerialization.data(withJSONObject: obj))
        XCTAssertNil(c.filesSeen)
        XCTAssertTrue(c.firstRunDone)
        var after = AppConfig()
        after.filesSeen = 9
        let back = try JSONDecoder().decode(AppConfig.self, from: JSONEncoder().encode(after))
        XCTAssertEqual(back.filesSeen, 9)
    }

    /// Files tab paging (owner 2026-12-17): 20 at a time, a group cut where the page ends, "more" only if there is more.
    func testFilesPage() {
        func g(_ k: String, _ n: Int) -> ArtifactList.Group {
            ArtifactList.Group(title: k, request: k, files: (0..<n).map { ArtifactList.File(path: "/o/\(k)/\($0).png") })
        }
        let groups = [g("a", 14), g("empty", 0), g("b", 9), g("c", 3)]
        let p = ArtifactList.page(groups, 20)
        XCTAssertEqual(p.groups.map { $0.title }, ["a", "b"])
        XCTAssertEqual(p.groups.first?.files.count, 14)          // the first group whole
        XCTAssertEqual(p.groups.last?.files.count, 20 - 14)     // the second cut where the page ends
        XCTAssertTrue(p.more)
        let all = ArtifactList.page(groups, 26)
        XCTAssertEqual(all.groups.reduce(0) { $0 + $1.files.count }, 26)
        XCTAssertFalse(all.more)
        let edge = ArtifactList.page(groups, 23)                 // ends exactly after b: c is more
        XCTAssertEqual(edge.groups.map { $0.title }, ["a", "b"])
        XCTAssertTrue(edge.more)
        XCTAssertFalse(ArtifactList.page([], 20).more)
    }
}
