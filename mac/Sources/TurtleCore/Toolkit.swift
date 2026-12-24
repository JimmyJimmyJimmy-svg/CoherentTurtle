import Foundation

public struct CommandResult: Equatable {
    public var code: Int32
    public var out: String
    public var err: String
    public var timedOut: Bool
    public init(code: Int32, out: String, err: String, timedOut: Bool) {
        self.code = code; self.out = out; self.err = err; self.timedOut = timedOut
    }
    public var ok: Bool { code == 0 && !timedOut }
    /// The last line a person can act on (the toolkit's messages end with what to do), without the toolkit's own
    /// "[organism] error: " prefix (lib/organism_common.py die), first letter capitalised.
    public var message: String {
        let pick = err.isEmpty ? out : err
        let last = pick.split(separator: "\n").last.map { String($0).trimmingCharacters(in: .whitespaces) } ?? ""
        return CommandResult.plain(last)
    }

    /// "a loop name is 1-60 characters" from "[organism] error: a loop name is 1-60 characters".
    public static func plain(_ line: String) -> String {
        var s = line
        for p in ["[organism] error: ", "[organism] error:", "[organism] "] where s.hasPrefix(p) {
            s = String(s.dropFirst(p.count)).trimmingCharacters(in: .whitespaces)
            break
        }
        guard let f = s.first else { return s }
        return f.uppercased() + s.dropFirst()
    }
}

/// Stops a running command from another thread (the Cancel button of a download). The command gets SIGTERM; a
/// download keeps its partial file and continues from there next time.
public final class CancelToken {
    private let lock = NSLock()
    private var on = false
    public init() {}
    public func cancel() { lock.lock(); on = true; lock.unlock() }
    public var isCancelled: Bool { lock.lock(); defer { lock.unlock() }; return on }
}

/// Runs the toolkit's own command (bin/organism) with a clean environment: the app never reimplements the turtle.
public final class Toolkit {
    public let kit: URL
    public var organism: URL?
    public var extraEnvironment: [String: String] = [:]

    public init(kit: URL, organism: URL? = nil) {
        self.kit = kit
        self.organism = organism
    }

    public var organismCommand: URL { kit.appendingPathComponent("bin/organism") }

    /// The variables a command gets: only what it needs, so nothing from the app's own launch leaks in (a GUI app's
    /// environment is not a terminal's). Bytecode is never written: the toolkit sits inside the signed app.
    public func environment(_ extra: [String: String] = [:]) -> [String: String] {
        let pi = ProcessInfo.processInfo.environment
        var env: [String: String] = [:]
        for k in ["HOME", "USER", "LOGNAME", "TMPDIR", "SHELL", "LANG", "LC_ALL", "LC_CTYPE"] {
            if let v = pi[k], !v.isEmpty { env[k] = v }
        }
        if env["HOME"] == nil { env["HOME"] = NSHomeDirectory() }
        if env["LANG"] == nil { env["LANG"] = "en_US.UTF-8" }
        env["PATH"] = [kit.appendingPathComponent(".tools/bin").path, kit.appendingPathComponent("bin").path,
                       "/usr/bin", "/bin", "/usr/sbin", "/sbin"].joined(separator: ":")
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        // the frontier keys are this app's own Keychain items, handed to a command on stdin; the toolkit never reads
        // the Keychain itself when the app runs it (core/router/router.py app_keys; 0.1.8-test.6)
        env["TURTLE_KEYS"] = "app"
        if let o = organism { env["ORGANISM_ROOT"] = o.path }
        for (k, v) in extraEnvironment { env[k] = v }
        for (k, v) in extra { env[k] = v }
        return env
    }

    /// Run `organism <args>`; onLine gets each stdout line as it arrives (download progress). Never throws: a
    /// program that cannot start is code 127 with the reason in err.
    /// input: bytes for the command's stdin (a secret such as an API key goes here, never in args or env; small,
    /// at most `inputMax`). nil = stdin is empty, as before.
    public func run(_ args: [String], timeout: TimeInterval = 120, env extra: [String: String] = [:],
                    cwd: URL? = nil, cancel: CancelToken? = nil, input: Data? = nil,
                    onLine: ((String) -> Void)? = nil) async -> CommandResult {
        await Toolkit.exec(organismCommand, args, env: environment(extra),
                           cwd: cwd ?? organism ?? URL(fileURLWithPath: NSHomeDirectory()),
                           timeout: timeout, cancel: cancel, input: input, onLine: onLine)
    }

    public static func exec(_ program: URL, _ args: [String], env: [String: String], cwd: URL,
                            timeout: TimeInterval, cancel: CancelToken? = nil, input: Data? = nil,
                            onLine: ((String) -> Void)? = nil) async -> CommandResult {
        await withCheckedContinuation { (cont: CheckedContinuation<CommandResult, Never>) in
            DispatchQueue.global(qos: .userInitiated).async {
                cont.resume(returning: execBlocking(program, args, env: env, cwd: cwd, timeout: timeout,
                                                    cancel: cancel, input: input, onLine: onLine))
            }
        }
    }

    /// The most stdin bytes `input:` takes: it is written into the pipe before the command starts, so it must fit
    /// the pipe's buffer (16 KB at least on macOS) and the write can never block or hit a closed pipe.
    public static let inputMax = 8192

    public static func execBlocking(_ program: URL, _ args: [String], env: [String: String], cwd: URL,
                                    timeout: TimeInterval, cancel: CancelToken? = nil, input: Data? = nil,
                                    onLine: ((String) -> Void)? = nil) -> CommandResult {
        let p = Process()
        p.executableURL = program
        p.arguments = args
        p.environment = env
        p.currentDirectoryURL = cwd
        let outPipe = Pipe(), errPipe = Pipe()
        p.standardOutput = outPipe
        p.standardError = errPipe
        var inputEnd: FileHandle?
        if let data = input {
            guard data.count <= inputMax else {
                return CommandResult(code: 2, out: "", err: "the input is too long", timedOut: false)
            }
            // a pipe of our own: the bytes wait in it and its write end is closed before the command starts, so the
            // command reads them and then end-of-file (nothing can block, and nothing writes to a closed pipe)
            var fds: [Int32] = [-1, -1]
            guard pipe(&fds) == 0 else {
                return CommandResult(code: 127, out: "", err: "the input could not be passed", timedOut: false)
            }
            // close-on-exec on both ends: no other command started meanwhile inherits them (this command gets its
            // own copy as stdin, which exec keeps)
            _ = fcntl(fds[0], F_SETFD, FD_CLOEXEC)
            _ = fcntl(fds[1], F_SETFD, FD_CLOEXEC)
            let wrote = data.withUnsafeBytes { (buf: UnsafeRawBufferPointer) -> Int in
                guard let base = buf.baseAddress, buf.count > 0 else { return 0 }
                return write(fds[1], base, buf.count)
            }
            close(fds[1])
            guard wrote == data.count else {
                close(fds[0])
                return CommandResult(code: 127, out: "", err: "the input could not be passed", timedOut: false)
            }
            let h = FileHandle(fileDescriptor: fds[0], closeOnDealloc: true)
            inputEnd = h
            p.standardInput = h
        } else {
            p.standardInput = FileHandle.nullDevice
        }
        do {
            try p.run()
        } catch {
            return CommandResult(code: 127, out: "", err: "\(program.lastPathComponent) could not start: \(error)",
                                 timedOut: false)
        }
        try? inputEnd?.close()                // the command has its own copy now
        let timedOut = Flag()
        let timer = DispatchWorkItem {
            if p.isRunning {
                timedOut.set()
                p.terminate()
            }
        }
        DispatchQueue.global().asyncAfter(deadline: .now() + timeout, execute: timer)
        let outData = Buffer(), errData = Buffer()
        let group = DispatchGroup()
        group.enter()
        DispatchQueue.global().async {
            var pending = Data()
            let fh = outPipe.fileHandleForReading
            while true {
                let chunk = fh.availableData
                if chunk.isEmpty { break }
                outData.add(chunk)
                if let cb = onLine {
                    pending.append(chunk)
                    while let nl = pending.firstIndex(of: 0x0A) {
                        let line = String(decoding: pending[pending.startIndex..<nl], as: UTF8.self)
                        pending.removeSubrange(pending.startIndex...nl)
                        cb(line)
                    }
                }
            }
            if let cb = onLine, !pending.isEmpty { cb(String(decoding: pending, as: UTF8.self)) }
            group.leave()
        }
        group.enter()
        DispatchQueue.global().async {
            errData.add(errPipe.fileHandleForReading.readDataToEndOfFile())
            group.leave()
        }
        // a child the command started may keep the pipes open after the command ends (or is stopped): wait for the
        // readers until the command's own deadline, then a little more, never for the child's whole life
        var stopped = false
        while group.wait(timeout: .now() + 0.2) == .timedOut {
            if let c = cancel, c.isCancelled, !stopped, p.isRunning {
                stopped = true
                p.terminate()
            }
            if timedOut.value || !p.isRunning {
                _ = group.wait(timeout: .now() + 2)
                break
            }
        }
        p.waitUntilExit()
        timer.cancel()
        return CommandResult(code: p.terminationStatus, out: String(decoding: outData.data, as: UTF8.self),
                             err: String(decoding: errData.data, as: UTF8.self), timedOut: timedOut.value)
    }

    /// Start a long-running command (the console gateway) and leave it running; nil when it cannot start.
    public func spawn(_ args: [String], log: URL?) -> Process? {
        let p = Process()
        p.executableURL = organismCommand
        p.arguments = args
        p.environment = environment()
        p.currentDirectoryURL = organism ?? URL(fileURLWithPath: NSHomeDirectory())
        p.standardInput = FileHandle.nullDevice
        if let log = log {
            _ = FileManager.default.createFile(atPath: log.path, contents: nil)
            if let fh = try? FileHandle(forWritingTo: log) {
                fh.seekToEndOfFile()
                p.standardOutput = fh
                p.standardError = fh
            }
        }
        do { try p.run() } catch { return nil }
        return p
    }

    // MARK: the commands the app uses (each one is an existing toolkit command)

    public func appState() async -> (AppState?, String?) {
        let r = await run(["turtle", "app-state"], timeout: 30)
        guard r.ok else { return (nil, "Turtle didn't respond. It will try again in a moment.") }
        do { return (try AppState.decode(Data(r.out.utf8)), nil) } catch {
            return (nil, "Turtle's status couldn't be read. It will try again in a moment.")
        }
    }

    /// The task box: owner input to the organism's root, run next.
    public func ask(_ text: String) async -> CommandResult {
        await run(["turtle", "urgent", text], timeout: 30)
    }

    public func live() async -> LiveState? {
        let r = await run(["turtle", "live"], timeout: 30)
        guard r.ok else { return nil }
        return try? JSONDecoder().decode(LiveState.self, from: Data(r.out.utf8))
    }

    public func pause() async -> CommandResult { await run(["turtle", "pause"], timeout: 30) }
    public func resume() async -> CommandResult { await run(["turtle", "resume"], timeout: 30) }
    public func stopTurn() async -> CommandResult { await run(["turtle", "stop-turn"], timeout: 30) }

    /// Abandon Task (0.1.8-test.7): a task stops for good; nothing of it is resumed until `resumeTask`.
    public static func abandonArguments(id: String, reason: String?) -> [String] {
        var a = ["turtle", "abandon", id]
        if let r = reason?.trimmingCharacters(in: .whitespacesAndNewlines), !r.isEmpty { a.append("--reason=" + r) }
        return a
    }
    public func abandon(_ id: String, reason: String? = nil) async -> CommandResult {
        await run(Toolkit.abandonArguments(id: id, reason: reason), timeout: 60)
    }
    public func resumeTask(_ id: String) async -> CommandResult { await run(["turtle", "resume-task", id], timeout: 60) }

    /// Is a message typed in the task box "stop working on X" for one clear task X? (the app asks before abandoning)
    public struct AbandonMatch: Decodable, Equatable {
        public var phrase: Bool
        public var match: AppState.Request?
    }
    public func matchAbandon(_ text: String) async -> AbandonMatch? {
        let r = await run(["turtle", "match-abandon", text], timeout: 30)
        guard r.ok else { return nil }
        return try? JSONDecoder().decode(AbandonMatch.self, from: Data(r.out.utf8))
    }

    /// Answer a decision. Returns nil when the decision's type needs more than a button (answer it in the console).
    public static func decideArguments(path: String, inputType: String?, optionId: String) -> [String]? {
        switch inputType ?? "single-select" {
        case "single-select": return ["decide", path, "--option", optionId]
        case "yes-no": return optionId == "yes" ? ["decide", path, "--yes"] : optionId == "no" ? ["decide", path, "--no"] : nil
        case "approve-with-notes":
            return optionId == "approve" ? ["decide", path, "--approve"] :
                optionId == "reject" ? ["decide", path, "--reject"] : nil
        default: return nil
        }
    }

    public func decide(path: String, inputType: String?, optionId: String) async -> CommandResult {
        guard let a = Toolkit.decideArguments(path: path, inputType: inputType, optionId: optionId) else {
            return CommandResult(code: 2, out: "", err: "this question needs a written answer: open Advanced",
                                 timedOut: false)
        }
        return await run(a, timeout: 30)
    }

    // MARK: folders, capabilities, loops, files (DESIGN_P2_6 frozen contract; exit 2 = refused, one sentence on stderr)

    /// A command that prints one JSON object: the decoded answer, or the sentence to show (the toolkit's own refusal
    /// as it is). A change that worked but printed nothing readable is still ok: (nil, nil), and the caller lists again.
    public func json<T: Decodable>(_ args: [String], as: T.Type, timeout: TimeInterval = 30) async -> (T?, String?) {
        let r = await run(args, timeout: timeout)
        return Toolkit.decodeReply(r, as: T.self)
    }

    public static func decodeReply<T: Decodable>(_ r: CommandResult, as: T.Type) -> (T?, String?) {
        guard r.ok else {
            if r.timedOut { return (nil, "Turtle took too long to answer. Try again in a moment.") }
            let m = r.message
            return (nil, m.isEmpty ? "Turtle didn't respond. Try again in a moment." : m)
        }
        // the JSON object starts at a line that begins with "{" (not indented: the toolkit prints indent=1, so the
        // nested objects are indented) and runs to the end; a warning line before it is not the answer
        for text in jsonCandidates(r.out) {
            if let v = try? JSONDecoder().decode(T.self, from: Data(text.utf8)) { return (v, nil) }
        }
        return (nil, nil)
    }

    /// Where the answer may be in stdout, most likely first: from each line starting with "{" to the end (also cut
    /// at the last "}", for a line printed after it), then the whole of stdout.
    public static func jsonCandidates(_ out: String) -> [String] {
        var c: [String] = []
        var start = out.startIndex
        while start < out.endIndex {
            let lineEnd = out[start...].firstIndex(of: "\n") ?? out.endIndex
            if out[start] == "{" {
                let rest = String(out[start...])
                c.append(rest)
                if let close = rest.lastIndex(of: "}") { c.append(String(rest[...close])) }
            }
            start = lineEnd < out.endIndex ? out.index(after: lineEnd) : out.endIndex
        }
        c.append(out)
        return c
    }

    public static func foldersArguments(_ verb: String? = nil, path: String? = nil) -> [String] {
        switch verb {
        case nil: return ["turtle", "folders", "--json"]
        case "check": return ["turtle", "folders", "check", "--json"]
        default: return ["turtle", "folders", verb!] + (path.map { [$0] } ?? [])
        }
    }

    public func folders() async -> (FolderList?, String?) {
        await json(Toolkit.foldersArguments(), as: FolderList.self)
    }
    /// Adds the folder, then asks the background turtle to open it (up to ~20 s; a macOS prompt may be waiting for
    /// the person): rows come back `checking` until it has. 60 s so a slow answer is not cut off (CONTRACT ADDENDUM).
    public func addFolder(_ path: String) async -> (FolderList?, String?) {
        await json(Toolkit.foldersArguments("add", path: path), as: FolderList.self, timeout: Toolkit.folderCheckTimeout)
    }
    public static let folderCheckTimeout: TimeInterval = 60
    public func removeFolder(_ path: String) async -> (FolderList?, String?) {
        await json(Toolkit.foldersArguments("remove", path: path), as: FolderList.self)
    }
    /// Asks the background turtle (the process that runs tasks) to open each granted folder; rows stay `checking`
    /// while it has not answered (macOS may be asking the person).
    public func checkFolders() async -> (FolderList?, String?) {
        await json(Toolkit.foldersArguments("check"), as: FolderList.self, timeout: Toolkit.folderCheckTimeout)
    }

    public static func capabilitiesArguments(_ id: String? = nil, on: Bool = true) -> [String] {
        guard let id = id else { return ["turtle", "capabilities", "--json"] }
        return ["turtle", "capabilities", on ? "on" : "off", id]
    }

    public func capabilities() async -> (CapabilityList?, String?) {
        await json(Toolkit.capabilitiesArguments(), as: CapabilityList.self, timeout: 60)
    }
    public func setCapability(_ id: String, on: Bool) async -> (CapabilityList?, String?) {
        await json(Toolkit.capabilitiesArguments(id, on: on), as: CapabilityList.self, timeout: 60)
    }

    /// `loops add --every=<S> [--name=<N>] [--notify=off] -- <task>`: one call; every value in the `--flag=value` form
    /// so a name such as "--on" stays a name.
    public static func loopAddArguments(every: String, name: String?, task: String, notify: Bool = true) -> [String] {
        var a = ["turtle", "loops", "add", "--every=" + every]
        if let n = name?.trimmingCharacters(in: .whitespacesAndNewlines), !n.isEmpty { a.append("--name=" + n) }
        if !notify { a.append("--notify=off") }
        return a + ["--", task]
    }

    /// `loops edit <id> [--name=N] [--every=S] [--on|--off] [--notify=on|off] [-- <task>]`: only what changed. An
    /// empty name (`--name=`) gives the loop the start of its task as its name again.
    public static func loopEditArguments(id: String, name: String? = nil, every: String? = nil, on: Bool? = nil,
                                         notify: Bool? = nil, task: String? = nil) -> [String] {
        var a = ["turtle", "loops", "edit", id]
        if let n = name { a.append("--name=" + n.trimmingCharacters(in: .whitespacesAndNewlines)) }
        if let e = every { a.append("--every=" + e) }
        if let o = on { a.append(o ? "--on" : "--off") }
        if let n = notify { a.append("--notify=" + (n ? "on" : "off")) }
        if let t = task { a += ["--", t] }
        return a
    }

    public func loops() async -> (LoopList?, String?) {
        await json(["turtle", "loops", "--json"], as: LoopList.self)
    }
    public func addLoop(every: String, name: String?, task: String, notify: Bool = true) async -> (LoopReply?, String?) {
        await json(Toolkit.loopAddArguments(every: every, name: name, task: task, notify: notify), as: LoopReply.self)
    }
    public func editLoop(id: String, name: String? = nil, every: String? = nil, on: Bool? = nil, notify: Bool? = nil,
                         task: String? = nil) async -> (LoopReply?, String?) {
        await json(Toolkit.loopEditArguments(id: id, name: name, every: every, on: on, notify: notify, task: task),
                   as: LoopReply.self)
    }
    public func removeLoop(_ id: String) async -> (LoopReply?, String?) {
        await json(["turtle", "loops", "remove", id], as: LoopReply.self)
    }
    public func runLoopNow(_ id: String) async -> (LoopReply?, String?) {
        await json(["turtle", "loops", "run-now", id], as: LoopReply.self)
    }

    /// files: at most that many files in all (one page of the Files tab; the toolkit stats only those)
    public func artifacts(limit: Int? = nil, files: Int? = nil) async -> (ArtifactList?, String?) {
        var a = ["turtle", "artifacts", "--json"]
        if let n = limit { a += ["--limit", String(n)] }
        if let n = files { a += ["--files", String(n)] }
        return await json(a, as: ArtifactList.self, timeout: 60)
    }
}

/// Bytes collected by a reader thread and read once it is done.
final class Buffer {
    private let lock = NSLock()
    private var bytes = Data()
    func add(_ d: Data) { lock.lock(); bytes.append(d); lock.unlock() }
    var data: Data { lock.lock(); defer { lock.unlock() }; return bytes }
}

/// A yes/no set once by the timeout timer and read by the waiting thread.
final class Flag {
    private let lock = NSLock()
    private var on = false
    func set() { lock.lock(); on = true; lock.unlock() }
    var value: Bool { lock.lock(); defer { lock.unlock() }; return on }
}
