import SwiftUI
import UIKit
import SwiftTerm

/// Connection state shown over the terminal and in the toolbar.
@MainActor
final class TerminalModel: ObservableObject {
    enum State: Equatable { case connecting, connected, closed(String?) }
    @Published var state: State = .connecting
    @Published var fontSize: CGFloat = {
        let v = UserDefaults.standard.double(forKey: "terminalFontSize")
        return v >= 8 ? v : 12
    }() {
        didSet { UserDefaults.standard.set(fontSize, forKey: "terminalFontSize"); controller?.applyFont() }
    }
    let org: String
    let instanceID: String
    let store: Store
    weak var controller: TerminalController?

    init(org: String, instanceID: String, store: Store) {
        self.org = org
        self.instanceID = instanceID
        self.store = store
    }

    var instance: Instance? { store.instance(instanceID, org: org) }
    func reconnect() { controller?.connect() }
    func disconnect() { controller?.disconnect() }
}

struct TerminalScreen: View {
    @StateObject private var model: TerminalModel
    let title: String

    init(org: String, instanceID: String, title: String, store: Store) {
        _model = StateObject(wrappedValue: TerminalModel(org: org, instanceID: instanceID, store: store))
        self.title = title
    }

    var body: some View {
        TerminalContainer(model: model)
            // The controller follows the keyboard itself (keyboardLayoutGuide), so SwiftUI shouldn't also shrink it.
            .ignoresSafeArea(.all, edges: .bottom)
            .background(Color.black)
            .overlay(alignment: .top) { banner }
            .navigationTitle(title)
            .navigationBarTitleDisplayMode(.inline)
            .toolbarBackground(.visible, for: .navigationBar)
            .toolbarBackground(Color.black, for: .navigationBar)
            .toolbarColorScheme(.dark, for: .navigationBar)
            .toolbar {
                ToolbarItem(placement: .topBarTrailing) {
                    Menu {
                        Button { model.reconnect() } label: { Label(tr("重新连接", "Reconnect"), systemImage: "arrow.clockwise") }
                        if model.state == .connected {
                            Button(role: .destructive) { model.disconnect() } label: {
                                Label(tr("断开", "Disconnect"), systemImage: "xmark.circle")
                            }
                        }
                        Section(tr("字号", "Font size")) {
                            Button { model.fontSize = min(model.fontSize + 1, 24) } label: {
                                Label(tr("放大", "Larger"), systemImage: "plus.magnifyingglass")
                            }
                            Button { model.fontSize = max(model.fontSize - 1, 8) } label: {
                                Label(tr("缩小", "Smaller"), systemImage: "minus.magnifyingglass")
                            }
                        }
                    } label: {
                        Image(systemName: "ellipsis.circle")
                    }
                }
            }
    }

    @ViewBuilder private var banner: some View {
        switch model.state {
        case .connecting:
            HStack(spacing: 8) {
                ProgressView().tint(.white)
                Text(tr("正在连接…", "Connecting…"))
            }
            .font(.footnote.weight(.medium))
            .foregroundStyle(.white)
            .padding(.horizontal, 14).padding(.vertical, 8)
            .background(.ultraThinMaterial.opacity(0.9), in: Capsule())
            .environment(\.colorScheme, .dark)
            .padding(.top, 8)
        case .closed(let msg):
            VStack(spacing: 6) {
                Text(msg ?? tr("连接已关闭", "Connection closed"))
                    .font(.footnote)
                    .multilineTextAlignment(.center)
                Button { model.reconnect() } label: {
                    Label(tr("重新连接", "Reconnect"), systemImage: "arrow.clockwise")
                }
                .buttonStyle(.borderedProminent)
                .controlSize(.small)
            }
            .foregroundStyle(.white)
            .padding(12)
            .background(.ultraThinMaterial.opacity(0.95), in: RoundedRectangle(cornerRadius: 12))
            .environment(\.colorScheme, .dark)
            .padding(.top, 8).padding(.horizontal, 24)
        case .connected:
            EmptyView()
        }
    }
}

struct TerminalContainer: UIViewControllerRepresentable {
    let model: TerminalModel
    func makeUIViewController(context: Context) -> TerminalController { TerminalController(model: model) }
    func updateUIViewController(_ vc: TerminalController, context: Context) {}
    static func dismantleUIViewController(_ vc: TerminalController, coordinator: ()) { vc.shutdown() }
}

/// Hosts SwiftTerm's TerminalView and bridges it to an SSHSession.
final class TerminalController: UIViewController, TerminalViewDelegate {
    private let model: TerminalModel
    private let terminalView = TerminalView(frame: .zero)
    private var session: SSHSession?
    private var connectAttempt = 0
    private var backgroundTask: UIBackgroundTaskIdentifier = .invalid

    init(model: TerminalModel) {
        self.model = model
        super.init(nibName: nil, bundle: nil)
        model.controller = self
    }

    required init?(coder: NSCoder) { fatalError("not used") }

    override func viewDidLoad() {
        super.viewDidLoad()
        view.backgroundColor = .black
        terminalView.translatesAutoresizingMaskIntoConstraints = false
        terminalView.isOpaque = true
        terminalView.backgroundColor = .black
        terminalView.nativeBackgroundColor = .black
        terminalView.nativeForegroundColor = UIColor(white: 0.9, alpha: 1)
        terminalView.keyboardAppearance = .dark
        terminalView.contentInsetAdjustmentBehavior = .never
        terminalView.terminalDelegate = self
        applyFont()
        view.addSubview(terminalView)
        NSLayoutConstraint.activate([
            terminalView.topAnchor.constraint(equalTo: view.safeAreaLayoutGuide.topAnchor),
            terminalView.leadingAnchor.constraint(equalTo: view.safeAreaLayoutGuide.leadingAnchor),
            terminalView.trailingAnchor.constraint(equalTo: view.safeAreaLayoutGuide.trailingAnchor),
            terminalView.bottomAnchor.constraint(equalTo: view.keyboardLayoutGuide.topAnchor),
        ])

        let nc = NotificationCenter.default
        nc.addObserver(self, selector: #selector(didEnterBackground), name: UIApplication.didEnterBackgroundNotification, object: nil)
        nc.addObserver(self, selector: #selector(willEnterForeground), name: UIApplication.willEnterForegroundNotification, object: nil)

        // Let the first layout pass size the terminal so the PTY starts at the right size.
        DispatchQueue.main.async { [weak self] in self?.connect() }
    }

    override func viewDidAppear(_ animated: Bool) {
        super.viewDidAppear(animated)
        _ = terminalView.becomeFirstResponder()
    }

    func applyFont() {
        terminalView.font = UIFont.monospacedSystemFont(ofSize: model.fontSize, weight: .regular)
    }

    // MARK: Connection

    func connect() {
        session?.onClose = nil
        session?.close()
        session = nil
        connectAttempt += 1
        let attempt = connectAttempt
        model.state = .connecting

        Task { @MainActor in
            guard let inst = model.instance else {
                fail(tr("找不到这个实例了", "This instance no longer exists"), attempt)
                return
            }
            guard inst.canSSH else {
                fail(inst.needsProxy ? tr("这个实例要通过 Cloudflare 隧道连接，iPhone 上不支持", "This instance is only reachable through a Cloudflare tunnel, which iOS can't run")
                                     : tr("实例没在运行（\(inst.status)）", "The instance isn't running (\(inst.status))"), attempt)
                return
            }
            var refetchedKey = false
            while true {
                do {
                    let key = try await model.store.sshKey(for: inst.org, refetch: refetchedKey)
                    let s = SSHSession(host: inst.host, port: inst.port, user: inst.user, privateKey: key)
                    s.onData = { [weak self] bytes in self?.terminalView.feed(byteArray: bytes[...]) }
                    s.onClose = { [weak self, weak s] error in
                        guard let self, let s, self.session === s else { return }
                        self.session = nil
                        self.model.state = .closed(error?.localizedDescription)
                        self.terminalView.feed(text: "\r\n\u{1B}[2m[" + tr("连接已关闭", "Connection closed") + "]\u{1B}[0m\r\n")
                    }
                    let dims = terminalView.terminalDimensions
                    try await s.start(cols: max(dims.cols, 20), rows: max(dims.rows, 5))
                    guard attempt == connectAttempt else { s.close(); return }
                    session = s
                    model.state = .connected
                    // The view may have been resized while connecting.
                    let now = terminalView.terminalDimensions
                    if now.cols != dims.cols || now.rows != dims.rows { s.resize(cols: now.cols, rows: now.rows) }
                    return
                } catch SSHError.auth(_) where !refetchedKey {
                    refetchedKey = true   // the cached key may be stale: fetch it from Brev again once
                } catch {
                    fail(error.localizedDescription, attempt)
                    return
                }
            }
        }
    }

    private func fail(_ message: String, _ attempt: Int) {
        guard attempt == connectAttempt else { return }
        model.state = .closed(message)
    }

    func disconnect() {
        session?.close()
    }

    func shutdown() {
        connectAttempt += 1
        session?.onClose = nil
        session?.close()
        session = nil
        NotificationCenter.default.removeObserver(self)
        Self.closeWhenRendererIdle(terminalView)
    }

    @MainActor private static func closeWhenRendererIdle(_ view: TerminalView) {
        guard !view.updateUiClosed() else { return }
        DispatchQueue.main.asyncAfter(deadline: .now() + 0.1) { closeWhenRendererIdle(view) }
    }

    // Keep the connection alive for the ~30 s iOS allows after switching apps.
    @objc private func didEnterBackground() {
        guard session != nil, backgroundTask == .invalid else { return }
        backgroundTask = UIApplication.shared.beginBackgroundTask(withName: "ssh") { [weak self] in self?.endBackgroundTask() }
    }

    @objc private func willEnterForeground() { endBackgroundTask() }

    private func endBackgroundTask() {
        if backgroundTask != .invalid { UIApplication.shared.endBackgroundTask(backgroundTask); backgroundTask = .invalid }
    }

    // MARK: TerminalViewDelegate

    func send(source: TerminalView, data: ArraySlice<UInt8>) {
        if let session {
            session.send(Array(data))
        } else if case .closed = model.state, data.contains(13) {
            connect()   // Return on a closed terminal reconnects
        }
    }

    func sizeChanged(source: TerminalView, newCols: Int, newRows: Int) {
        session?.resize(cols: newCols, rows: newRows)
    }

    func clipboardCopy(source: TerminalView, content: Data) {
        if let s = String(data: content, encoding: .utf8) { UIPasteboard.general.string = s }
    }

    func setTerminalTitle(source: TerminalView, title: String) {}
    func hostCurrentDirectoryUpdate(source: TerminalView, directory: String?) {}
    func scrolled(source: TerminalView, position: Double) {}
    func rangeChanged(source: TerminalView, startY: Int, endY: Int) {}
}
