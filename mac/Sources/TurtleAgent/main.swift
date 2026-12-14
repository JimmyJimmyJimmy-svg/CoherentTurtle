// turtle-agent: what the app's login item starts (Contents/Library/LaunchAgents/*.plist, BundleProgram). It replaces
// itself with the toolkit's `organism turtle run|ensure` for the organism the app set up; nothing else.
import Foundation
import TurtleCore
#if canImport(Darwin)
import Darwin
#else
import Glibc
#endif

let mode = CommandLine.arguments.count > 1 ? CommandLine.arguments[1] : "run"
let env = ProcessInfo.processInfo.environment
let here = (Bundle.main.executableURL ?? URL(fileURLWithPath: CommandLine.arguments[0])).resolvingSymlinksInPath()
let kit = env["COHERENT_TURTLE_KIT"]
    ?? here.deletingLastPathComponent().deletingLastPathComponent().appendingPathComponent("Resources/toolkit").path
let home = env["HOME"] ?? NSHomeDirectory()
let appName = Bundle.main.object(forInfoDictionaryKey: "CFBundleName") as? String ?? "Coherent Turtle"
let pathFile = env["COHERENT_TURTLE_SUPPORT"].map { $0 + "/organism-path" }
    ?? home + "/Library/Application Support/\(appName)/organism-path"
let content = try? String(contentsOfFile: pathFile, encoding: .utf8)

switch AgentPlan.make(mode: mode, kit: kit, home: home, organismPathFile: content, inherited: env,
                      fileExists: { FileManager.default.fileExists(atPath: $0) }) {
case .failure(.badMode(let m)):
    FileHandle.standardError.write(Data("turtle-agent: unknown mode \(m) (run | ensure)\n".utf8))
    exit(2)
case .failure(.noOrganism(let why)):
    // launchd starts the loop agent again after it exits: wait a minute so that is not a restart storm
    FileHandle.standardError.write(Data("turtle-agent: \(why); waiting\n".utf8))
    if mode == "run" { sleep(60) }
    exit(0)
case .success(let plan):
    try? FileManager.default.createDirectory(atPath: (plan.log as NSString).deletingLastPathComponent,
                                             withIntermediateDirectories: true)
    let fd = open(plan.log, O_WRONLY | O_APPEND | O_CREAT, 0o644)
    if fd >= 0 { dup2(fd, 1); dup2(fd, 2); close(fd) }
    _ = chdir(plan.directory)
    let cArgs = plan.arguments.map { strdup($0) } + [nil]
    let cEnv = plan.environment.map { strdup("\($0.key)=\($0.value)") } + [nil]
    execve(plan.program, cArgs, cEnv)
    FileHandle.standardError.write(Data("turtle-agent: could not start \(plan.program): \(String(cString: strerror(errno)))\n".utf8))
    exit(1)
}
