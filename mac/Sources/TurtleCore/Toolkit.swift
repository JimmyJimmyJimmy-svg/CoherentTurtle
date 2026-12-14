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
    /// The last line a person can act on (the toolkit's messages end with what to do).
    public var message: String {
        let pick = err.isEmpty ? out : err
        return pick.split(separator: "\n").last.map { String($0).trimmingCharacters(in: .whitespaces) } ?? ""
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
        if let o = organism { env["ORGANISM_ROOT"] = o.path }
        for (k, v) in extraEnvironment { env[k] = v }
        for (k, v) in extra { env[k] = v }
        return env
    }

    /// Run `organism <args>`; onLine gets each stdout line as it arrives (download progress). Never throws: a
    /// program that cannot start is code 127 with the reason in err.
    public func run(_ args: [String], timeout: TimeInterval = 120, env extra: [String: String] = [:],
                    cwd: URL? = nil, cancel: CancelToken? = nil,
                    onLine: ((String) -> Void)? = nil) async -> CommandResult {
        await Toolkit.exec(organismCommand, args, env: environment(extra),
                           cwd: cwd ?? organism ?? URL(fileURLWithPath: NSHomeDirectory()),
                           timeout: timeout, cancel: cancel, onLine: onLine)
    }

    public static func exec(_ program: URL, _ args: [String], env: [String: String], cwd: URL,
                            timeout: TimeInterval, cancel: CancelToken? = nil,
                            onLine: ((String) -> Void)? = nil) async -> CommandResult {
        await withCheckedContinuation { (cont: CheckedContinuation<CommandResult, Never>) in
            DispatchQueue.global(qos: .userInitiated).async {
                cont.resume(returning: execBlocking(program, args, env: env, cwd: cwd, timeout: timeout,
                                                    cancel: cancel, onLine: onLine))
            }
        }
    }

    public static func execBlocking(_ program: URL, _ args: [String], env: [String: String], cwd: URL,
                                    timeout: TimeInterval, cancel: CancelToken? = nil,
                                    onLine: ((String) -> Void)? = nil) -> CommandResult {
        let p = Process()
        p.executableURL = program
        p.arguments = args
        p.environment = env
        p.currentDirectoryURL = cwd
        let outPipe = Pipe(), errPipe = Pipe()
        p.standardOutput = outPipe
        p.standardError = errPipe
        p.standardInput = FileHandle.nullDevice
        do {
            try p.run()
        } catch {
            return CommandResult(code: 127, out: "", err: "\(program.lastPathComponent) could not start: \(error)",
                                 timedOut: false)
        }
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
