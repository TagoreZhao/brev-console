import SwiftUI
import UIKit

@main
struct BrevConsoleApp: App {
    @StateObject private var store = Store()
    var body: some Scene {
        WindowGroup {
            RootView()
                .environmentObject(store)
                .id(store.language)   // re-render every string when the language changes
        }
    }
}

enum Route: Hashable {
    case org(String)
    case instance(org: String, id: String)
    case terminal(org: String, id: String, name: String)
}

func statusColor(_ s: String) -> Color {
    switch s {
    case "RUNNING": return .green
    case "STOPPED": return .secondary
    case "FAILURE": return .red
    default: return .orange
    }
}

func priceText(_ p: Double?) -> String { p.map { String(format: "$%.2f/hr", $0) } ?? "" }

struct RootView: View {
    @EnvironmentObject var store: Store
    @Environment(\.scenePhase) private var phase
    @State private var path: [Route] = []
    @AppStorage("lastOrg") private var lastOrg = ""

    var body: some View {
        NavigationStack(path: $path) {
            OrgsView(path: $path)
                .navigationDestination(for: Route.self) { route in
                    switch route {
                    case .org(let name): InstancesView(org: name, path: $path)
                    case .instance(let org, let id): InstanceDetailView(org: org, id: id, path: $path)
                    case .terminal(let org, let id, let name): TerminalScreen(org: org, instanceID: id, title: name, store: store)
                    }
                }
        }
        .onAppear {
            if path.isEmpty, store.orgs.contains(where: { $0.name == lastOrg }) { path = [.org(lastOrg)] }
        }
        .onChange(of: path) { _, p in
            if case .org(let name)? = p.first { lastOrg = name } else if p.isEmpty { lastOrg = "" }
        }
        .onChange(of: phase, initial: true) { _, ph in
            if ph == .active { store.startPolling() } else if ph == .background { store.stopPolling() }
        }
        .overlay(alignment: .bottom) { ToastView() }
    }
}

struct ToastView: View {
    @EnvironmentObject var store: Store
    var body: some View {
        if let t = store.toast {
            Text(t)
                .font(.footnote.weight(.medium))
                .padding(.horizontal, 16).padding(.vertical, 10)
                .background(.regularMaterial, in: Capsule())
                .padding(.bottom, 24)
                .transition(.move(edge: .bottom).combined(with: .opacity))
                .task(id: t) {
                    try? await Task.sleep(for: .seconds(3))
                    withAnimation { store.toast = nil }
                }
                .onTapGesture { withAnimation { store.toast = nil } }
        }
    }
}

// MARK: - Orgs

struct OrgsView: View {
    @EnvironmentObject var store: Store
    @Binding var path: [Route]
    @State private var showAdd = false
    @State private var showSettings = false

    var body: some View {
        List {
            ForEach(store.orgs) { org in
                NavigationLink(value: Route.org(org.name)) {
                    HStack {
                        Label(org.name, systemImage: "building.2")
                        Spacer()
                        if store.loading.contains(org.name) && store.instancesByOrg[org.name] == nil {
                            ProgressView()
                        } else if store.errorByOrg[org.name] != nil {
                            Image(systemName: "exclamationmark.triangle.fill").foregroundStyle(.orange)
                        } else if store.runningMine(org.name) > 0 {
                            Text("\(store.runningMine(org.name))")
                                .font(.caption.weight(.semibold).monospacedDigit())
                                .padding(.horizontal, 7).padding(.vertical, 2)
                                .background(Color.green.opacity(0.2), in: Capsule())
                                .foregroundStyle(.green)
                                .accessibilityLabel(tr("\(store.runningMine(org.name)) 台我的实例在运行", "\(store.runningMine(org.name)) of mine running"))
                        }
                    }
                }
            }
            .onDelete { idx in for name in idx.map({ store.orgs[$0].name }) { store.removeOrg(name) } }
        }
        .overlay {
            if store.orgs.isEmpty {
                ContentUnavailableView {
                    Label(tr("还没有 org", "No organizations yet"), systemImage: "key")
                } description: {
                    Text(tr("粘贴某个 org 的 Brev API key（bak-…）就能看到它的实例。", "Paste an org's Brev API key (bak-…) to see its instances."))
                } actions: {
                    Button(tr("添加 API key", "Add API Key")) { showAdd = true }.buttonStyle(.borderedProminent)
                }
            }
        }
        .navigationTitle("Brev Console")
        .refreshable { await store.refreshAll() }
        .toolbar {
            ToolbarItem(placement: .topBarLeading) {
                Button { showSettings = true } label: { Image(systemName: "gearshape") }
                    .accessibilityLabel(tr("设置", "Settings"))
            }
            ToolbarItem(placement: .topBarTrailing) {
                Button { showAdd = true } label: { Image(systemName: "plus") }
                    .accessibilityLabel(tr("添加 org", "Add Org"))
            }
        }
        .sheet(isPresented: $showAdd) { AddOrgSheet { name in path = [.org(name)] } }
        .sheet(isPresented: $showSettings) { SettingsView() }
    }
}

struct AddOrgSheet: View {
    @EnvironmentObject var store: Store
    @Environment(\.dismiss) private var dismiss
    var onAdded: (String) -> Void
    @State private var key = ""
    @State private var busy = false
    @State private var error: String?

    var body: some View {
        NavigationStack {
            Form {
                Section {
                    SecureField("bak-…", text: $key)
                        .textInputAutocapitalization(.never)
                        .autocorrectionDisabled()
                        .font(.body.monospaced())
                    PasteButton(payloadType: String.self) { items in
                        if let s = items.first { key = s.trimmingCharacters(in: .whitespacesAndNewlines) }
                    }
                } header: {
                    Text("API key")
                } footer: {
                    Text(tr("每个 org 一个 key。在 Mac 上复制，然后在这里点「粘贴」（通用剪贴板）。key 只存在本机钥匙串里。",
                            "One key per org. Copy it on your Mac, then tap Paste here (Universal Clipboard). Keys are stored only in this device's Keychain."))
                }
                if let error {
                    Section { Text(error).foregroundStyle(.red) }
                }
            }
            .navigationTitle(tr("添加 org", "Add Org"))
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) { Button(tr("取消", "Cancel")) { dismiss() } }
                ToolbarItem(placement: .confirmationAction) {
                    if busy { ProgressView() } else {
                        Button(tr("添加", "Add")) {
                            busy = true; error = nil
                            Task {
                                do {
                                    let name = try await store.addOrg(apiKey: key)
                                    dismiss()
                                    onAdded(name)
                                } catch {
                                    self.error = error.localizedDescription
                                }
                                busy = false
                            }
                        }
                        .disabled(key.trimmingCharacters(in: .whitespaces).isEmpty)
                    }
                }
            }
        }
    }
}

struct SettingsView: View {
    @EnvironmentObject var store: Store
    @Environment(\.dismiss) private var dismiss
    @State private var keyForgotten = false

    var body: some View {
        NavigationStack {
            Form {
                Picker(tr("语言", "Language"), selection: $store.language) {
                    ForEach(AppLanguage.allCases) { Text($0.label).tag($0) }
                }
                Section {
                    Button(tr("忘掉已保存的 SSH 密钥", "Forget Saved SSH Key")) {
                        Keychain.delete("ssh-key"); keyForgotten = true
                    }
                    .disabled(keyForgotten)
                } footer: {
                    Text(tr("SSH 密钥是第一次连接时用 API key 从 Brev 取来的（和 brev login 存到 ~/.brev/brev.pem 的是同一把），保存在钥匙串里。忘掉后下次连接会重新获取。",
                            "Your SSH key is fetched from Brev with your API key on first connect (the same key `brev login` saves as ~/.brev/brev.pem) and kept in the Keychain. If you forget it, it's fetched again next time."))
                }
                Section {
                    LabeledContent(tr("版本", "Version"),
                                   value: Bundle.main.object(forInfoDictionaryKey: "CFBundleShortVersionString") as? String ?? "–")
                }
            }
            .navigationTitle(tr("设置", "Settings"))
            .navigationBarTitleDisplayMode(.inline)
            .toolbar { ToolbarItem(placement: .confirmationAction) { Button(tr("完成", "Done")) { dismiss() } } }
        }
    }
}

// MARK: - Instances

struct InstanceRow: View {
    @EnvironmentObject var store: Store
    let inst: Instance

    var body: some View {
        HStack(spacing: 12) {
            Circle().fill(statusColor(inst.status)).frame(width: 9, height: 9)
            VStack(alignment: .leading, spacing: 3) {
                HStack(spacing: 6) {
                    Text(inst.name).font(.body.weight(.medium)).lineLimit(1)
                    if inst.access != .mine {
                        Text(inst.access.label)
                            .font(.caption2.weight(.medium))
                            .padding(.horizontal, 5).padding(.vertical, 1)
                            .background(Color.secondary.opacity(0.15), in: Capsule())
                            .foregroundStyle(.secondary)
                    }
                }
                Text([inst.gpu.isEmpty ? "CPU" : inst.gpu, inst.instanceType, priceText(inst.price)]
                        .filter { !$0.isEmpty }.joined(separator: " · "))
                    .font(.caption).foregroundStyle(.secondary).lineLimit(1)
            }
            Spacer(minLength: 4)
            if store.pending[inst.id] != nil || inst.isTransitional {
                ProgressView().controlSize(.small)
            }
            Text(inst.status.capitalized)
                .font(.caption.weight(.medium))
                .foregroundStyle(statusColor(inst.status))
        }
        .padding(.vertical, 2)
        .accessibilityElement(children: .combine)
    }
}

/// Start/stop with a confirmation, used by rows and the detail screen.
struct PowerConfirm: Identifiable {
    let inst: Instance
    let start: Bool
    var id: String { inst.id + (start ? "+" : "-") }
}

extension View {
    func powerConfirmation(_ request: Binding<PowerConfirm?>, store: Store) -> some View {
        confirmationDialog(request.wrappedValue.map { $0.start ? tr("启动 \($0.inst.name)？", "Start \($0.inst.name)?")
                                                                : tr("停止 \($0.inst.name)？", "Stop \($0.inst.name)?") } ?? "",
                           isPresented: Binding(get: { request.wrappedValue != nil }, set: { if !$0 { request.wrappedValue = nil } }),
                           titleVisibility: .visible, presenting: request.wrappedValue) { r in
            Button(r.start ? tr("启动", "Start") : tr("停止", "Stop"), role: r.start ? nil : .destructive) {
                Task { if r.start { await store.start(r.inst) } else { await store.stop(r.inst) } }
            }
        } message: { r in
            Text(r.start ? tr("开始按 \(priceText(r.inst.price)) 计费。", "Billing starts at \(priceText(r.inst.price)).")
                         : tr("正在运行的程序会被终止，磁盘上的数据会保留。", "Running programs will be killed; data on disk is kept."))
        }
    }
}

struct InstancesView: View {
    @EnvironmentObject var store: Store
    let org: String
    @Binding var path: [Route]
    @State private var confirm: PowerConfirm?

    var body: some View {
        let rows = store.visible(org)
        List {
            Section {
                Picker("", selection: $store.showAll) {
                    Text(tr("我的", "Mine")).tag(false)
                    Text(tr("全部", "All")).tag(true)
                }
                .pickerStyle(.segmented)
                .listRowBackground(Color.clear)
                .listRowInsets(EdgeInsets())
            }
            Section {
                ForEach(rows) { inst in
                    NavigationLink(value: Route.instance(org: org, id: inst.id)) { InstanceRow(inst: inst) }
                        .swipeActions(edge: .trailing) {
                            if inst.canSSH {
                                Button { path.append(.terminal(org: org, id: inst.id, name: inst.name)) } label: {
                                    Label(tr("终端", "Terminal"), systemImage: "terminal")
                                }.tint(.blue)
                            }
                            if inst.isRunning {
                                Button { confirm = PowerConfirm(inst: inst, start: false) } label: {
                                    Label(tr("停止", "Stop"), systemImage: "stop.fill")
                                }.tint(.orange)
                            } else if inst.isStopped {
                                Button { confirm = PowerConfirm(inst: inst, start: true) } label: {
                                    Label(tr("启动", "Start"), systemImage: "play.fill")
                                }.tint(.green)
                            }
                        }
                        .contextMenu {
                            if inst.canSSH {
                                Button { path.append(.terminal(org: org, id: inst.id, name: inst.name)) } label: {
                                    Label(tr("打开终端", "Open Terminal"), systemImage: "terminal")
                                }
                            }
                            if inst.isRunning {
                                Button { confirm = PowerConfirm(inst: inst, start: false) } label: { Label(tr("停止…", "Stop…"), systemImage: "stop") }
                            } else if inst.isStopped {
                                Button { confirm = PowerConfirm(inst: inst, start: true) } label: { Label(tr("启动…", "Start…"), systemImage: "play") }
                            }
                            Button { UIPasteboard.general.string = inst.id } label: { Label(tr("复制实例 ID", "Copy Instance ID"), systemImage: "doc.on.doc") }
                        }
                }
            } footer: {
                VStack(alignment: .leading, spacing: 4) {
                    if let err = store.errorByOrg[org] { Text(err).foregroundStyle(.red) }
                    if let t = store.updatedAt[org] {
                        Text(tr("\(rows.count) 个实例 · 更新于 ", "\(rows.count) instances · updated ") + t.formatted(date: .omitted, time: .standard))
                    }
                }
            }
        }
        .overlay {
            if rows.isEmpty, store.instancesByOrg[org] != nil {
                ContentUnavailableView(store.showAll ? tr("这个 org 没有实例", "No instances in this org")
                                                     : tr("没有你的实例", "None of yours"),
                                       systemImage: "server.rack",
                                       description: Text(store.showAll ? "" : tr("切到「全部」看别人的实例。", "Switch to All to see everyone's.")))
            } else if store.instancesByOrg[org] == nil && store.errorByOrg[org] == nil {
                ProgressView()
            }
        }
        .navigationTitle(org)
        .refreshable { await store.refresh(org) }
        .powerConfirmation($confirm, store: store)
    }
}

struct InstanceDetailView: View {
    @EnvironmentObject var store: Store
    let org: String
    let id: String
    @Binding var path: [Route]
    @State private var confirm: PowerConfirm?

    var body: some View {
        if let inst = store.instance(id, org: org) {
            Form {
                Section {
                    HStack {
                        Circle().fill(statusColor(inst.status)).frame(width: 10, height: 10)
                        Text(inst.status.capitalized).font(.headline)
                        if store.pending[inst.id] != nil || inst.isTransitional { ProgressView().padding(.leading, 4) }
                    }
                    if !inst.statusMessage.isEmpty { Text(inst.statusMessage).font(.footnote).foregroundStyle(.secondary) }
                }
                Section {
                    Button {
                        path.append(.terminal(org: org, id: inst.id, name: inst.name))
                    } label: {
                        Label(tr("打开终端", "Open Terminal"), systemImage: "terminal")
                    }
                    .disabled(!inst.canSSH)
                    if inst.isRunning {
                        Button(role: .destructive) { confirm = PowerConfirm(inst: inst, start: false) } label: {
                            Label(tr("停止实例", "Stop Instance"), systemImage: "stop.fill")
                        }
                    } else if inst.isStopped {
                        Button { confirm = PowerConfirm(inst: inst, start: true) } label: {
                            Label(tr("启动实例", "Start Instance"), systemImage: "play.fill")
                        }
                    }
                } footer: {
                    if inst.needsProxy {
                        Text(tr("这个实例要通过 Cloudflare 隧道（cloudflared）连接，iPhone 上不支持。", "This instance is only reachable through a Cloudflare tunnel (cloudflared), which can't run on iOS."))
                    } else if inst.isRunning && !inst.keyAuthorized {
                        Text(tr("你的 SSH 公钥不在这台实例上，连接可能会被拒绝。", "Your SSH key isn't listed on this instance, so the connection may be refused."))
                    } else if !inst.isRunning {
                        Text(tr("实例运行后才能打开终端。", "Start the instance to open a terminal."))
                    }
                }
                Section {
                    LabeledContent(tr("机型", "Type"), value: inst.instanceType)
                    LabeledContent("GPU", value: inst.gpu.isEmpty ? "CPU" : inst.gpu)
                    if let p = inst.price { LabeledContent(tr("价格", "Price"), value: priceText(p)) }
                    LabeledContent(tr("归属", "Owner"), value: inst.access.label)
                    if inst.canSSH {
                        LabeledContent("SSH", value: "\(inst.user)@\(inst.host):\(inst.port)")
                            .contextMenu {
                                Button(tr("复制 ssh 命令", "Copy ssh Command")) {
                                    UIPasteboard.general.string = "ssh -p \(inst.port) \(inst.user)@\(inst.host)"
                                }
                            }
                    }
                    LabeledContent("ID", value: inst.id)
                        .contextMenu { Button(tr("复制", "Copy")) { UIPasteboard.general.string = inst.id } }
                }
            }
            .navigationTitle(inst.name)
            .navigationBarTitleDisplayMode(.inline)
            .refreshable { await store.refresh(org) }
            .powerConfirmation($confirm, store: store)
        } else {
            ContentUnavailableView(tr("找不到这个实例", "Instance not found"), systemImage: "questionmark.circle")
        }
    }
}
