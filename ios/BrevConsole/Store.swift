import Foundation
import SwiftUI

/// Start/stop the user asked for and is waiting on; cleared once the instance reaches `target`.
struct PendingAction {
    var target: String   // RUNNING or STOPPED
    var since = Date()
}

@MainActor
final class Store: ObservableObject {
    @Published var orgs: [OrgConfig]
    @Published var instancesByOrg: [String: [Instance]] = [:]
    @Published var errorByOrg: [String: String] = [:]
    @Published var loading: Set<String> = []
    @Published var updatedAt: [String: Date] = [:]
    @Published var pending: [String: PendingAction] = [:]
    @Published var toast: String?
    @Published var showAll: Bool = UserDefaults.standard.bool(forKey: "showAll") {
        didSet { UserDefaults.standard.set(showAll, forKey: "showAll") }
    }
    @Published var language: AppLanguage = L10n.current {
        didSet { L10n.current = language; UserDefaults.standard.set(language.rawValue, forKey: "language") }
    }

    private var meta: [String: OrgMeta] = [:]
    private var cachedKey: String?
    private var pollTask: Task<Void, Never>?

    init() {
        orgs = isDemoMode ? Demo.orgs : OrgStore.load()
        if isDemoMode { instancesByOrg = Demo.instances; for o in orgs { updatedAt[o.name] = Date() } }
    }

    // MARK: Lists

    func visible(_ org: String) -> [Instance] {
        (instancesByOrg[org] ?? [])
            .filter { showAll || $0.access != .other }
            .sorted { ($0.statusRank, $0.access.rawValue, $0.name) < ($1.statusRank, $1.access.rawValue, $1.name) }
    }

    func runningMine(_ org: String) -> Int {
        (instancesByOrg[org] ?? []).filter { $0.isRunning && $0.access == .mine }.count
    }

    func instance(_ id: String, org: String) -> Instance? { instancesByOrg[org]?.first { $0.id == id } }

    // MARK: Refresh

    func refreshAll() async {
        await withTaskGroup(of: Void.self) { g in
            for o in orgs { g.addTask { await self.refresh(o.name) } }
        }
    }

    func refresh(_ orgName: String) async {
        guard !isDemoMode, let org = orgs.first(where: { $0.name == orgName }), !loading.contains(orgName) else { return }
        loading.insert(orgName)
        defer { loading.remove(orgName) }
        do {
            let api = BrevAPI(key: org.apiKey)
            let m: OrgMeta
            if let cached = meta[orgName] { m = cached } else { m = try await api.meta(); meta[orgName] = m }
            let list = try await api.instances(org: orgName, meta: m)
            if instancesByOrg[orgName] != list { instancesByOrg[orgName] = list }
            if errorByOrg[orgName] != nil { errorByOrg[orgName] = nil }
            updatedAt[orgName] = Date()
            for inst in list {
                if let p = pending[inst.id], inst.status == p.target || inst.status == "FAILURE"
                    || Date().timeIntervalSince(p.since) > 1800 {
                    pending[inst.id] = nil
                }
            }
        } catch {
            if (error as? URLError)?.code == .cancelled { return }
            errorByOrg[orgName] = error.localizedDescription
        }
    }

    /// Refreshes every 20 s while the app is in the foreground, every 5 s while a start/stop is in flight.
    func startPolling() {
        pollTask?.cancel()
        pollTask = Task { [weak self] in
            while !Task.isCancelled {
                guard let self else { return }
                await self.refreshAll()
                let fast = !self.pending.isEmpty
                    || self.instancesByOrg.values.joined().contains { $0.isTransitional && $0.access != .other }
                try? await Task.sleep(for: .seconds(fast ? 5 : 20))
            }
        }
    }

    func stopPolling() { pollTask?.cancel(); pollTask = nil }

    // MARK: Start / stop

    func start(_ inst: Instance) async { await act(inst, target: "RUNNING") { try await $0.start(inst.id) } }
    func stop(_ inst: Instance) async { await act(inst, target: "STOPPED") { try await $0.stop(inst.id) } }

    private func act(_ inst: Instance, target: String, _ call: (BrevAPI) async throws -> Void) async {
        guard let org = orgs.first(where: { $0.name == inst.org }) else { return }
        if isDemoMode {
            instancesByOrg[inst.org] = instancesByOrg[inst.org]?.map { var i = $0; if i.id == inst.id { i.status = target }; return i }
            return
        }
        pending[inst.id] = PendingAction(target: target)
        do {
            try await call(BrevAPI(key: org.apiKey))
            toast = target == "RUNNING" ? tr("正在启动 \(inst.name)…", "Starting \(inst.name)…")
                                        : tr("正在停止 \(inst.name)…", "Stopping \(inst.name)…")
            await refresh(inst.org)
            startPolling()
        } catch {
            pending[inst.id] = nil
            toast = error.localizedDescription
        }
    }

    // MARK: Orgs

    /// Adds an org from its API key; the org's name comes from Brev.
    func addOrg(apiKey raw: String) async throws -> String {
        let key = raw.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !key.isEmpty else { throw APIError.other(tr("请粘贴 API key", "Paste an API key")) }
        let api = BrevAPI(key: key)
        let list = try await api.organizations()
        guard let name = list.first?["name"] as? String, !name.isEmpty else {
            throw APIError.other(tr("这个 API key 没有对应的 org", "This API key has no organization"))
        }
        orgs.removeAll { $0.name == name }
        orgs.append(OrgConfig(name: name, apiKey: key))
        OrgStore.save(orgs)
        meta[name] = nil
        await refresh(name)
        return name
    }

    func removeOrg(_ name: String) {
        orgs.removeAll { $0.name == name }
        instancesByOrg[name] = nil
        errorByOrg[name] = nil
        meta[name] = nil
        OrgStore.save(orgs)
        if orgs.isEmpty { cachedKey = nil; Keychain.delete("ssh-key") }
    }

    func moveOrgs(from: IndexSet, to: Int) {
        orgs.move(fromOffsets: from, toOffset: to)
        OrgStore.save(orgs)
    }

    // MARK: SSH key

    /// The user's Brev SSH key: from the Keychain, else fetched once from Brev with the org's API key.
    func sshKey(for orgName: String, refetch: Bool = false) async throws -> String {
        if !refetch, let k = cachedKey { return k }
        if !refetch, let d = Keychain.read("ssh-key"), let k = String(data: d, encoding: .utf8) { cachedKey = k; return k }
        guard let org = orgs.first(where: { $0.name == orgName }) ?? orgs.first else {
            throw APIError.other(tr("先添加一个 org", "Add an org first"))
        }
        let k = try await BrevAPI(key: org.apiKey).sshPrivateKey()
        Keychain.write("ssh-key", Data(k.utf8))
        cachedKey = k
        return k
    }
}

// MARK: - Demo data (screenshots; no network, nothing saved)

enum Demo {
    static let orgs = [OrgConfig(name: "acme-research", apiKey: ""), OrgConfig(name: "vision-lab", apiKey: ""),
                       OrgConfig(name: "llm-infra", apiKey: "")]
    static func inst(_ org: String, _ name: String, _ status: String, _ type: String, _ gpu: String, _ price: Double,
                     _ access: Access) -> Instance {
        Instance(id: "demo-\(org)-\(name)", org: org, name: name, status: status, statusMessage: "", instanceType: type,
                 gpu: gpu, price: price, access: access, host: "demo.example.com", port: 22, user: "ubuntu",
                 proxyHost: "", keyAuthorized: true)
    }
    static let instances: [String: [Instance]] = [
        "acme-research": [
            inst("acme-research", "train-llama-8b", "RUNNING", "a3-highgpu-8g", "8× H100", 98.32, .mine),
            inst("acme-research", "eval-harness", "RUNNING", "g2-standard-8", "1× L4", 0.85, .mine),
            inst("acme-research", "notebook-cpu", "STOPPED", "n2d-standard-4", "", 0.17, .mine),
            inst("acme-research", "rl-sweep", "STARTING", "a2-highgpu-1g", "1× A100", 3.67, .shared),
            inst("acme-research", "data-prep", "RUNNING", "n2d-highmem-16", "", 0.72, .other),
        ],
        "vision-lab": [inst("vision-lab", "sam-finetune", "STOPPED", "g2-standard-24", "2× L4", 2.00, .mine)],
        "llm-infra": [],
    ]
}
