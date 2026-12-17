import Foundation
import Security

// Platform-neutral pieces of Brev Console for iOS: language, Brev REST API, instance model,
// and Keychain storage. Ported from the Mac app's main.swift (kept separate so the Mac build is untouched).

// MARK: - Language

enum AppLanguage: String, CaseIterable, Identifiable {
    case system, zh, en
    var id: String { rawValue }
    var label: String {
        switch self {
        case .system: return tr("跟随系统", "System")
        case .zh: return "中文"
        case .en: return "English"
        }
    }
}

enum L10n {
    static var current: AppLanguage = AppLanguage(rawValue: UserDefaults.standard.string(forKey: "language") ?? "") ?? .system
    static var isEnglish: Bool {
        switch current {
        case .en: return true
        case .zh: return false
        case .system: return !(Locale.preferredLanguages.first?.hasPrefix("zh") ?? false)
        }
    }
}

/// tr("中文", "English"): pick the string for the current language.
func tr(_ zh: String, _ en: String) -> String { L10n.isEnglish ? en : zh }

let isDemoMode = ProcessInfo.processInfo.environment["BREV_CONSOLE_DEMO"] != nil
    || ProcessInfo.processInfo.arguments.contains("-demo")

// MARK: - Config (Keychain)

struct OrgConfig: Codable, Hashable, Identifiable {
    var name: String
    var apiKey: String
    var id: String { name }
}

/// Generic-password Keychain items, readable only on this device after first unlock.
enum Keychain {
    static let service = "brev-console"

    static func read(_ account: String) -> Data? {
        let q: [String: Any] = [kSecClass as String: kSecClassGenericPassword, kSecAttrService as String: service,
                                kSecAttrAccount as String: account, kSecReturnData as String: true,
                                kSecMatchLimit as String: kSecMatchLimitOne]
        var out: AnyObject?
        return SecItemCopyMatching(q as CFDictionary, &out) == errSecSuccess ? out as? Data : nil
    }

    static func write(_ account: String, _ data: Data) {
        let q: [String: Any] = [kSecClass as String: kSecClassGenericPassword, kSecAttrService as String: service,
                                kSecAttrAccount as String: account]
        let attrs: [String: Any] = [kSecValueData as String: data,
                                    kSecAttrAccessible as String: kSecAttrAccessibleAfterFirstUnlockThisDeviceOnly]
        if SecItemUpdate(q as CFDictionary, attrs as CFDictionary) == errSecItemNotFound {
            SecItemAdd(q.merging(attrs) { $1 } as CFDictionary, nil)
        }
    }

    static func delete(_ account: String) {
        let q: [String: Any] = [kSecClass as String: kSecClassGenericPassword, kSecAttrService as String: service,
                                kSecAttrAccount as String: account]
        SecItemDelete(q as CFDictionary)
    }
}

enum OrgStore {
    static func load() -> [OrgConfig] {
        guard !isDemoMode, let d = Keychain.read("orgs") else { return [] }
        return (try? JSONDecoder().decode([OrgConfig].self, from: d)) ?? []
    }
    static func save(_ orgs: [OrgConfig]) {
        guard !isDemoMode, let d = try? JSONEncoder().encode(orgs) else { return }
        Keychain.write("orgs", d)
    }
}

// MARK: - Brev API

enum APIError: LocalizedError {
    case http(Int, String)
    case other(String)
    var errorDescription: String? {
        switch self {
        case .http(let code, let msg):
            if code == 401 || code == 403 {
                return tr("API key 无效或已过期（HTTP \(code)）", "Invalid or expired API key (HTTP \(code))")
            }
            return tr("HTTP \(code)：\(msg)", "HTTP \(code): \(msg)")
        case .other(let msg): return msg
        }
    }
}

struct BrevAPI {
    static let base = "https://brevapi.us-west-2-prod.control-plane.brev.dev/"
    static let session: URLSession = {
        let c = URLSessionConfiguration.ephemeral
        c.timeoutIntervalForRequest = 30
        c.timeoutIntervalForResource = 60
        return URLSession(configuration: c)
    }()

    let key: String

    func call(_ method: String, _ path: String) async throws -> Any {
        guard let url = URL(string: Self.base + path) else { throw APIError.other("bad url") }
        var req = URLRequest(url: url)
        req.httpMethod = method
        req.setValue("Bearer " + key, forHTTPHeaderField: "Authorization")
        req.setValue("application/json", forHTTPHeaderField: "Content-Type")
        let (data, resp) = try await Self.session.data(for: req)
        let code = (resp as? HTTPURLResponse)?.statusCode ?? 0
        guard (200..<300).contains(code) else {
            var msg = String(data: data.prefix(400), encoding: .utf8) ?? ""
            if let obj = try? JSONSerialization.jsonObject(with: data) as? [String: Any],
               let m = (obj["message"] as? String) ?? (obj["error"] as? String)
                    ?? ((obj["errors"] as? [[String: Any]])?.compactMap { $0["message"] as? String }.joined(separator: "; ")) {
                msg = m
            }
            throw APIError.http(code, msg)
        }
        if data.isEmpty { return NSNull() }
        return try JSONSerialization.jsonObject(with: data, options: [.fragmentsAllowed])
    }

    func organizations() async throws -> [[String: Any]] { try await call("GET", "api/organizations") as? [[String: Any]] ?? [] }
    func me() async throws -> [String: Any] { try await call("GET", "api/me") as? [String: Any] ?? [:] }
    func workspaces(orgID: String) async throws -> [[String: Any]] {
        try await call("GET", "api/organizations/\(orgID)/workspaces") as? [[String: Any]] ?? []
    }
    func start(_ id: String) async throws { _ = try await call("PUT", "api/workspaces/\(id)/start") }
    func stop(_ id: String) async throws { _ = try await call("PUT", "api/workspaces/\(id)/stop") }

    /// The user's Brev SSH private key (the same one `brev login` saves as ~/.brev/brev.pem).
    func sshPrivateKey() async throws -> String {
        let d = try await call("GET", "api/me/keys") as? [String: Any]
        guard let k = d?["privateKey"] as? String, k.contains("PRIVATE KEY") else {
            throw APIError.other(tr("Brev 没有返回 SSH 密钥", "Brev didn't return an SSH key"))
        }
        return k
    }
}

// MARK: - Model

enum Access: Int {
    case mine = 0, shared = 1, other = 2
    var label: String {
        switch self {
        case .mine: return tr("我的", "Mine")
        case .shared: return tr("共享", "Shared")
        case .other: return tr("他人", "Others")
        }
    }
}

struct Instance: Identifiable, Hashable {
    var id: String
    var org: String
    var name: String
    var status: String
    var statusMessage: String
    var instanceType: String
    var gpu: String
    var price: Double?
    var access: Access
    var host: String
    var port: Int
    var user: String
    var proxyHost: String
    var keyAuthorized: Bool

    var isRunning: Bool { status == "RUNNING" }
    var isStopped: Bool { status == "STOPPED" }
    var isTransitional: Bool { !["RUNNING", "STOPPED", "FAILURE"].contains(status) }
    /// Instances behind a Cloudflare tunnel need `cloudflared`, which can't run on iOS.
    var needsProxy: Bool { !proxyHost.isEmpty }
    var canSSH: Bool { isRunning && !needsProxy && !host.isEmpty && host != "-" }
    var statusRank: Int {
        switch status {
        case "RUNNING": return 0
        case "STOPPED": return 2
        case "FAILURE": return 3
        default: return 1
        }
    }
}

private func str(_ v: Any?) -> String {
    if let s = v as? String { return s }
    if let n = v as? NSNumber { return n.stringValue }
    return ""
}

/// "ssh-rsa AAAA... comment" -> "AAAA..."
func publicKeyBody(_ s: String) -> String {
    let parts = s.split(separator: " ")
    return parts.count >= 2 ? String(parts[1]) : s
}

func parseInstance(_ w: [String: Any], org: String, me: String, myKey: String) -> Instance {
    let info = w["instanceTypeInfo"] as? [String: Any]
    var gpu = ""
    if let g = (info?["supported_gpus"] as? [[String: Any]])?.first {
        let count = (g["count"] as? NSNumber)?.intValue ?? 1
        let name = str(g["name"])
        gpu = name.isEmpty ? "GPU" : "\(count)× \(name)"
    }
    let price = Double(str((info?["base_price"] as? [String: Any])?["amount"]))

    let env = w["environment"] as? [String: Any]
    let sshAccess = (env?["ssh_access"] as? [[String: Any]] ?? []).map { str($0["user_id"]) }
    let additional = w["additionalUsers"] as? [String] ?? []
    let creator = str(w["createdByUserId"])
    let access: Access = creator == me ? .mine : ((additional.contains(me) || sshAccess.contains(me)) ? .shared : .other)

    var keyAuthorized = false
    if !myKey.isEmpty {
        for u in env?["sys_users"] as? [[String: Any]] ?? [] {
            for kp in u["key_pairs"] as? [[String: Any]] ?? [] where publicKeyBody(str(kp["public_key"])) == myKey {
                keyAuthorized = true
            }
        }
    }

    let portNum = (w["sshPort"] as? NSNumber)?.intValue ?? 0
    let user = str(w["sshUser"])
    return Instance(
        id: str(w["id"]), org: org, name: str(w["name"]),
        status: str(w["status"]).isEmpty ? "UNKNOWN" : str(w["status"]),
        statusMessage: str(w["statusMessage"]),
        instanceType: str(w["instanceType"]), gpu: gpu, price: price, access: access,
        host: str(w["dns"]), port: portNum == 0 ? 22 : portNum, user: user.isEmpty ? "ubuntu" : user,
        proxyHost: str(w["sshProxyHostname"]), keyAuthorized: keyAuthorized)
}

/// Per-org facts fetched once: org id, my user id, my public key body.
struct OrgMeta { var orgID: String; var me: String; var myKey: String }

extension BrevAPI {
    func meta() async throws -> OrgMeta {
        async let orgs = organizations()
        async let me = me()
        let (o, m) = try await (orgs, me)
        guard let orgID = o.first?["id"] as? String else {
            throw APIError.other(tr("这个 API key 没有对应的 org", "This API key has no organization"))
        }
        return OrgMeta(orgID: orgID, me: str(m["id"]), myKey: publicKeyBody(str(m["publicKey"])))
    }

    func instances(org: String, meta: OrgMeta) async throws -> [Instance] {
        try await workspaces(orgID: meta.orgID).map { parseInstance($0, org: org, me: meta.me, myKey: meta.myKey) }
    }
}
