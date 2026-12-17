import Foundation

// Mac command-line check of the iOS app's SSH code against a real, running instance.
// Uses the Mac app's config (~/.config/brev-console/config.json) for the API key and runs only
// read-only commands. Build + run:  ios/scripts/sshtest.sh <org> <instance>

struct MacConfig: Decodable { struct Org: Decodable { var name: String; var api_key: String }; var orgs: [Org] }

let args = CommandLine.arguments
guard args.count == 3 else { print("usage: sshtest <org> <instance>"); exit(2) }
let cfgURL = FileManager.default.homeDirectoryForCurrentUser.appendingPathComponent(".config/brev-console/config.json")
guard let cfg = try? JSONDecoder().decode(MacConfig.self, from: Data(contentsOf: cfgURL)),
      let org = cfg.orgs.first(where: { $0.name == args[1] }) else { print("org not in config"); exit(2) }

final class Collector: @unchecked Sendable {
    var bytes: [UInt8] = []
    var closed = false
    var closeError: Error?
    var text: String { String(decoding: bytes, as: UTF8.self) }
    /// Output without ANSI escape sequences, for matching.
    var plain: String { text.replacingOccurrences(of: "\u{1B}\\[[0-9;?]*[ -/]*[@-~]|\u{1B}\\][^\u{07}]*\u{07}|\r", with: "", options: .regularExpression) }
}

func step(_ s: String) { print("• " + s) }

func waitFor(_ c: Collector, _ needle: String, timeout: Double = 15) async -> Bool {
    let end = Date().addingTimeInterval(timeout)
    while Date() < end {
        if c.plain.contains(needle) { return true }
        if c.closed { return false }
        try? await Task.sleep(for: .milliseconds(50))
    }
    return false
}

var failures = 0
func check(_ ok: Bool, _ what: String) { print(ok ? "  ✓ \(what)" : "  ✗ \(what)"); if !ok { failures += 1 } }

let api = BrevAPI(key: org.api_key)
let meta = try await api.meta()
let list = try await api.instances(org: org.name, meta: meta)
guard let inst = list.first(where: { $0.name == args[2] }) else { print("instance not found"); exit(2) }
step("instance \(inst.name): \(inst.status), \(inst.user)@\(inst.host):\(inst.port), canSSH=\(inst.canSSH)")
guard inst.canSSH else { print("not reachable over SSH right now"); exit(1) }

let key = try await api.sshPrivateKey()
step("got SSH key from api/me/keys (\(key.split(separator: "\n").first ?? ""))")

let c = Collector()
let ssh = SSHSession(host: inst.host, port: inst.port, user: inst.user, privateKey: key)
ssh.onData = { c.bytes += $0 }
ssh.onClose = { c.closed = true; c.closeError = $0 }

let t0 = Date()
try await ssh.start(cols: 100, rows: 30)
step(String(format: "connected + authenticated + shell in %.2fs", Date().timeIntervalSince(t0)))

ssh.send("stty size; echo M1-$(hostname)-$(nproc)cpu-$LANG\n")
check(await waitFor(c, "M1-"), "shell runs commands")
check(c.plain.contains("30 100"), "PTY size is 100×30 at start")

ssh.resize(cols: 132, rows: 40)
try? await Task.sleep(for: .milliseconds(300))
ssh.send("stty size; echo M2\n")
check(await waitFor(c, "M2\n") && c.plain.contains("40 132"), "resize to 132×40 reaches the server")

ssh.send("echo 中文-$((6*7))-M3\n")
check(await waitFor(c, "中文-42-M3"), "UTF-8 round trip")

let t1 = Date()
ssh.send("echo M4\n")
let echoed = await waitFor(c, "M4\n")
check(echoed, String(format: "command round trip %.0f ms", Date().timeIntervalSince(t1) * 1000))

ssh.send("seq 1 20000 | tail -1; echo M5\n")
check(await waitFor(c, "20000\nM5"), "bulk output")

ssh.send("exit\n")
let end = Date().addingTimeInterval(10)
while !c.closed && Date() < end { try? await Task.sleep(for: .milliseconds(50)) }
check(c.closed && c.closeError == nil, "clean close after `exit`")

if let line = c.plain.split(separator: "\n").first(where: { $0.hasPrefix("M1-") }) { step("server says: \(line)") }
print(failures == 0 ? "ALL PASSED" : "\(failures) FAILED")
exit(failures == 0 ? 0 : 1)
