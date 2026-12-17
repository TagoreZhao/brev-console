import Foundation
import CSSH
#if canImport(Darwin)
import Darwin
#endif

/// Errors shown to the user when an SSH connection fails.
enum SSHError: LocalizedError {
    case resolve(String)
    case connect(String)
    case handshake(String)
    case auth(String)
    case channel(String)
    case disconnected(String)

    var errorDescription: String? {
        switch self {
        case .resolve(let m): return tr("找不到主机：\(m)", "Can't resolve host: \(m)")
        case .connect(let m): return tr("连接失败：\(m)", "Connection failed: \(m)")
        case .handshake(let m): return tr("SSH 握手失败：\(m)", "SSH handshake failed: \(m)")
        case .auth(let m): return tr("密钥认证失败：\(m)", "Key authentication failed: \(m)")
        case .channel(let m): return tr("打开终端失败：\(m)", "Couldn't open a shell: \(m)")
        case .disconnected(let m): return tr("连接已断开：\(m)", "Disconnected: \(m)")
        }
    }
}

/// One interactive shell (with a PTY) over libssh2.
///
/// Every libssh2 call happens on the session's own thread: setup runs in blocking mode, then the
/// thread switches libssh2 to non-blocking and loops on poll() over the socket and a wake-up pipe.
/// The UI talks to it only through `send`, `resize` and `close`, which queue work and wake the thread.
/// `onData` and `onClose` are called on the main queue.
final class SSHSession: @unchecked Sendable {
    let host: String
    let port: Int
    let user: String
    private let privateKey: String

    var onData: (([UInt8]) -> Void)?
    var onClose: ((Error?) -> Void)?

    // Owned by the session thread.
    private var session: OpaquePointer?
    private var channel: OpaquePointer?
    private var sock: Int32 = -1
    private var wakeRead: Int32 = -1
    private var wakeWrite: Int32 = -1

    // Shared with the UI; guarded by `lock`.
    private let lock = NSLock()
    private var outbox: [UInt8] = []
    private var pendingSize: (cols: Int, rows: Int)?
    private var closeRequested = false

    private static let libraryInit: Void = { _ = libssh2_init(0) }()

    // libssh2 header macros that Swift can't import.
    private static let EAGAIN = Int(LIBSSH2_ERROR_EAGAIN)
    private static let windowDefault: UInt32 = 2 * 1024 * 1024
    private static let packetDefault: UInt32 = 32768
    private static let keepaliveSeconds: UInt32 = 30

    init(host: String, port: Int, user: String, privateKey: String) {
        self.host = host
        self.port = port
        self.user = user
        self.privateKey = privateKey
    }

    // MARK: UI-facing API

    /// Connects, authenticates and starts a login shell. Returns once the shell is running;
    /// after that, output arrives through `onData` until `onClose` fires.
    func start(cols: Int, rows: Int, term: String = "xterm-256color") async throws {
        try await withCheckedThrowingContinuation { (cont: CheckedContinuation<Void, Error>) in
            let thread = Thread { [self] in
                do {
                    try setup(cols: cols, rows: rows, term: term)
                } catch {
                    teardown()
                    cont.resume(throwing: error)
                    return
                }
                cont.resume()
                run()
            }
            thread.name = "ssh \(host):\(port)"
            thread.qualityOfService = .userInitiated
            thread.stackSize = 1 << 20
            thread.start()
        }
    }

    func send(_ bytes: [UInt8]) {
        guard !bytes.isEmpty else { return }
        lock.lock(); outbox.append(contentsOf: bytes); lock.unlock()
        wake()
    }

    func send(_ text: String) { send(Array(text.utf8)) }

    func resize(cols: Int, rows: Int) {
        guard cols > 0, rows > 0 else { return }
        lock.lock(); pendingSize = (cols, rows); lock.unlock()
        wake()
    }

    func close() {
        lock.lock(); closeRequested = true; lock.unlock()
        wake()
    }

    private func wake() {
        var b: UInt8 = 1
        lock.lock(); let fd = wakeWrite; lock.unlock()
        if fd >= 0 { _ = Darwin.write(fd, &b, 1) }
    }

    // MARK: Session thread

    private func lastError() -> String {
        guard let session else { return "unknown error" }
        var msg: UnsafeMutablePointer<CChar>?
        var len: Int32 = 0
        libssh2_session_last_error(session, &msg, &len, 0)
        return msg.map { String(cString: $0) } ?? "unknown error"
    }

    private func setup(cols: Int, rows: Int, term: String) throws {
        _ = Self.libraryInit
        sock = try Self.tcpConnect(host: host, port: port, timeout: 15)
        var one: Int32 = 1
        setsockopt(sock, Int32(IPPROTO_TCP), TCP_NODELAY, &one, socklen_t(MemoryLayout<Int32>.size))
        setsockopt(sock, SOL_SOCKET, SO_NOSIGPIPE, &one, socklen_t(MemoryLayout<Int32>.size))

        guard let s = libssh2_session_init_ex(nil, nil, nil, nil) else { throw SSHError.handshake("libssh2_session_init failed") }
        session = s
        libssh2_session_set_blocking(s, 1)
        libssh2_session_set_timeout(s, 20_000)
        guard libssh2_session_handshake(s, sock) == 0 else { throw SSHError.handshake(lastError()) }

        let rc = user.withCString { u in
            privateKey.withCString { k in
                libssh2_userauth_publickey_frommemory(s, u, strlen(u), nil, 0, k, strlen(k), nil)
            }
        }
        guard rc == 0 else { throw SSHError.auth(lastError()) }

        guard let ch = libssh2_channel_open_ex(s, "session", 7, Self.windowDefault, Self.packetDefault, nil, 0) else {
            throw SSHError.channel(lastError())
        }
        channel = ch
        // Servers usually accept LANG; if this one doesn't, the shell just keeps its default locale.
        _ = libssh2_channel_setenv_ex(ch, "LANG", 4, "en_US.UTF-8", 11)
        let pty = term.withCString { t in
            libssh2_channel_request_pty_ex(ch, t, UInt32(strlen(t)), nil, 0, Int32(cols), Int32(rows), 0, 0)
        }
        guard pty == 0 else { throw SSHError.channel(lastError()) }
        guard libssh2_channel_process_startup(ch, "shell", 5, nil, 0) == 0 else { throw SSHError.channel(lastError()) }

        libssh2_keepalive_config(s, 1, Self.keepaliveSeconds)
        var fds: [Int32] = [-1, -1]
        guard pipe(&fds) == 0 else { throw SSHError.channel("pipe() failed") }
        for fd in fds { _ = fcntl(fd, F_SETFL, fcntl(fd, F_GETFL) | O_NONBLOCK) }
        lock.lock(); wakeRead = fds[0]; wakeWrite = fds[1]; lock.unlock()
        libssh2_session_set_blocking(s, 0)
    }

    private func run() {
        guard let session, let channel else { return }
        var buf = [UInt8](repeating: 0, count: 32 * 1024)
        var failure: Error?
        var nextKeepalive: Int32 = Int32(Self.keepaliveSeconds)

        loop: while true {
            // 1. Drain everything readable on stdout and stderr.
            var gotData = true
            while gotData {
                gotData = false
                for stream: Int32 in [0, 1] {
                    let n = buf.withUnsafeMutableBytes {
                        libssh2_channel_read_ex(channel, stream, $0.baseAddress!.assumingMemoryBound(to: CChar.self), $0.count)
                    }
                    if n > 0 {
                        let chunk = Array(buf[0..<n])
                        DispatchQueue.main.async { [weak self] in self?.onData?(chunk) }
                        gotData = true
                    } else if n < 0 && n != Self.EAGAIN {
                        failure = SSHError.disconnected(lastError())
                        break loop
                    }
                }
            }
            if libssh2_channel_eof(channel) != 0 { break }

            // 2. Requests from the UI.
            lock.lock()
            let wantClose = closeRequested
            let size = pendingSize
            pendingSize = nil
            var pending = outbox
            outbox.removeAll()
            lock.unlock()
            if wantClose { break }

            if let size {
                let rc = libssh2_channel_request_pty_size_ex(channel, Int32(size.cols), Int32(size.rows), 0, 0)
                if Int(rc) == Self.EAGAIN {
                    lock.lock(); if pendingSize == nil { pendingSize = size }; lock.unlock()
                }
            }

            // 3. Keystrokes.
            var written = 0
            while written < pending.count {
                let n = pending.withUnsafeBytes {
                    libssh2_channel_write_ex(channel, 0, $0.baseAddress!.advanced(by: written).assumingMemoryBound(to: CChar.self),
                                             $0.count - written)
                }
                if n > 0 { written += n; continue }
                if n == Self.EAGAIN || n == 0 { break }
                failure = SSHError.disconnected(lastError())
                break loop
            }
            if written < pending.count {
                pending.removeFirst(written)
                lock.lock(); outbox.insert(contentsOf: pending, at: 0); lock.unlock()
            }

            // 4. Keepalive (also how we notice a dead connection).
            if libssh2_keepalive_send(session, &nextKeepalive) < 0, Int(libssh2_session_last_errno(session)) != Self.EAGAIN {
                failure = SSHError.disconnected(lastError())
                break
            }

            // Data libssh2 already buffered while writing: go around again without waiting.
            if libssh2_poll_channel_read(channel, 0) != 0 || libssh2_poll_channel_read(channel, 1) != 0 { continue }

            // 5. Wait for the socket or the UI.
            let dirs = libssh2_session_block_directions(session)
            var socketEvents = Int16(POLLIN)
            if dirs & LIBSSH2_SESSION_BLOCK_OUTBOUND != 0 { socketEvents |= Int16(POLLOUT) }
            var fds = [pollfd(fd: sock, events: socketEvents, revents: 0),
                       pollfd(fd: wakeRead, events: Int16(POLLIN), revents: 0)]
            let timeout = Int32(max(1, min(Int(nextKeepalive), 30))) * 1000
            if poll(&fds, 2, timeout) < 0 && errno != EINTR {
                failure = SSHError.disconnected(String(cString: strerror(errno)))
                break
            }
            if fds[1].revents & Int16(POLLIN) != 0 {
                var junk = [UInt8](repeating: 0, count: 64)
                while Darwin.read(wakeRead, &junk, junk.count) > 0 {}
            }
        }

        teardown()
        DispatchQueue.main.async { [weak self] in self?.onClose?(failure) }
    }

    private func teardown() {
        if let session {
            libssh2_session_set_blocking(session, 1)
            libssh2_session_set_timeout(session, 2_000)
            if let channel {
                libssh2_channel_close(channel)
                libssh2_channel_free(channel)
            }
            libssh2_session_disconnect_ex(session, SSH_DISCONNECT_BY_APPLICATION, "bye", "")
            libssh2_session_free(session)
        }
        channel = nil
        session = nil
        if sock >= 0 { Darwin.close(sock); sock = -1 }
        lock.lock()
        let fds = [wakeRead, wakeWrite]
        wakeRead = -1; wakeWrite = -1
        lock.unlock()
        for fd in fds where fd >= 0 { Darwin.close(fd) }
    }

    /// TCP connect with a timeout, trying every address the name resolves to.
    private static func tcpConnect(host: String, port: Int, timeout: Int32) throws -> Int32 {
        var hints = addrinfo()
        hints.ai_family = AF_UNSPEC
        hints.ai_socktype = SOCK_STREAM
        var res: UnsafeMutablePointer<addrinfo>?
        let gai = getaddrinfo(host, String(port), &hints, &res)
        guard gai == 0, let first = res else { throw SSHError.resolve("\(host) (\(String(cString: gai_strerror(gai))))") }
        defer { freeaddrinfo(first) }

        var lastErr = "no addresses"
        var ai: UnsafeMutablePointer<addrinfo>? = first
        while let a = ai {
            ai = a.pointee.ai_next
            let fd = socket(a.pointee.ai_family, a.pointee.ai_socktype, a.pointee.ai_protocol)
            if fd < 0 { lastErr = String(cString: strerror(errno)); continue }
            let flags = fcntl(fd, F_GETFL)
            _ = fcntl(fd, F_SETFL, flags | O_NONBLOCK)
            var ok = Darwin.connect(fd, a.pointee.ai_addr, a.pointee.ai_addrlen) == 0
            if !ok && errno == EINPROGRESS {
                var p = pollfd(fd: fd, events: Int16(POLLOUT), revents: 0)
                if poll(&p, 1, timeout * 1000) == 1 {
                    var err: Int32 = 0
                    var len = socklen_t(MemoryLayout<Int32>.size)
                    getsockopt(fd, SOL_SOCKET, SO_ERROR, &err, &len)
                    ok = err == 0
                    if !ok { lastErr = String(cString: strerror(err)) }
                } else {
                    lastErr = tr("超时", "timed out")
                }
            } else if !ok {
                lastErr = String(cString: strerror(errno))
            }
            if ok {
                _ = fcntl(fd, F_SETFL, flags)
                return fd
            }
            Darwin.close(fd)
        }
        throw SSHError.connect("\(host):\(port) – \(lastErr)")
    }
}
