// PII Masker for macOS: menu bar app + installer window.
// The app ships the PII Masker source in Contents/Resources/app and runs the repo's own scripts
// (install.sh --step, start.sh, stop.sh, plugin.sh, uninstall.sh) in the folder the user picks.
// Build: macos/build_dmg.sh

import AppKit
import ServiceManagement

let showMenuNote = Notification.Name("io.github.thamilselvan-v-1041.pii-masker.show-menu")

// MARK: - Shell helpers

let extraPath = ["\(NSHomeDirectory())/.local/bin", "\(NSHomeDirectory())/.claude/local", "/opt/homebrew/bin", "/usr/local/bin"]

func shellEnvironment() -> [String: String] {
    var env = ProcessInfo.processInfo.environment
    env["PATH"] = ((env["PATH"] ?? "/usr/bin:/bin:/usr/sbin:/sbin").split(separator: ":").map(String.init) + extraPath).joined(separator: ":")
    return env
}

/// Runs a bash script in `dir`, streaming its output (colour codes removed); returns the exit code.
@discardableResult
func run(_ script: String, _ args: [String] = [], in dir: URL?, output: ((String) -> Void)? = nil) -> Int32 {
    let p = Process()
    p.executableURL = URL(fileURLWithPath: "/bin/bash")
    p.arguments = [script] + args
    if let dir { p.currentDirectoryURL = dir }
    p.environment = shellEnvironment()
    let pipe = Pipe()
    p.standardOutput = pipe
    p.standardError = pipe
    pipe.fileHandleForReading.readabilityHandler = { h in
        let d = h.availableData
        if !d.isEmpty, let s = String(data: d, encoding: .utf8) {
            output?(s.replacingOccurrences(of: "\u{1B}\\[[0-9;]*m", with: "", options: .regularExpression))
        }
    }
    do { try p.run() } catch { output?("Could not run \(script): \(error)\n"); return 127 }
    p.waitUntilExit()
    pipe.fileHandleForReading.readabilityHandler = nil
    return p.terminationStatus
}

func isRunning() -> Bool {
    guard let url = URL(string: Install.url) else { return false }
    var req = URLRequest(url: url); req.timeoutInterval = 0.6
    let sem = DispatchSemaphore(value: 0)
    var ok = false
    URLSession.shared.dataTask(with: req) { _, resp, _ in
        ok = (resp as? HTTPURLResponse) != nil; sem.signal()
    }.resume()
    _ = sem.wait(timeout: .now() + 1)
    return ok
}

// MARK: - Install folder

enum Install {
    static let key = "installDir"
    static var dir: URL? {
        get {
            guard let p = UserDefaults.standard.string(forKey: key) else { return nil }
            let u = URL(fileURLWithPath: p)
            return FileManager.default.fileExists(atPath: u.appendingPathComponent("install.sh").path) ? u : nil
        }
        set { UserDefaults.standard.set(newValue?.path, forKey: key) }
    }
    static var isInstalled: Bool {
        guard let d = dir else { return false }
        return FileManager.default.isExecutableFile(atPath: d.appendingPathComponent(".venv/bin/python").path)
    }
    /// Port the server uses: written to data/.port at start (the next free one when 8765 is busy).
    static var port: Int {
        guard let d = dir, let s = try? String(contentsOf: d.appendingPathComponent("data/.port"), encoding: .utf8),
              let p = Int(s.trimmingCharacters(in: .whitespacesAndNewlines)) else { return 8765 }
        return p
    }
    static var url: String { "http://127.0.0.1:\(port)/" }
    static var bundledSource: URL { Bundle.main.resourceURL!.appendingPathComponent("app") }
    /// Build stamp (.build-id) the DMG writes into the bundled files; the installer copies it into the install folder.
    static func buildID(_ dir: URL) -> String? {
        (try? String(contentsOf: dir.appendingPathComponent(".build-id"), encoding: .utf8))?
            .trimmingCharacters(in: .whitespacesAndNewlines)
    }
    /// True when this app carries newer PII Masker files than the install folder (the app was replaced, Update not run yet).
    static var needsUpdate: Bool {
        guard isInstalled, let d = dir, let bundled = buildID(bundledSource) else { return false }
        return buildID(d) != bundled
    }
    /// Claude masking switch (~/.pii-masker/plugin.json), so an update's restart can put it back as it was.
    static var maskingOn: Bool {
        let f = URL(fileURLWithPath: NSHomeDirectory()).appendingPathComponent(".pii-masker/plugin.json")
        guard let data = try? Data(contentsOf: f),
              let obj = try? JSONSerialization.jsonObject(with: data) as? [String: Any] else { return false }
        return obj["enabled"] as? Bool ?? false
    }
    /// A git working copy (a developer's clone) is never used as the install folder: uninstall would delete it.
    static func isGitCheckout(_ u: URL) -> Bool {
        FileManager.default.fileExists(atPath: u.appendingPathComponent(".git").path)
    }
}

/// Starts the server in the background (output in app.log in the install folder).
func startApp(openBrowser: Bool) {
    guard let d = Install.dir else { return }
    let p = Process()
    p.executableURL = URL(fileURLWithPath: "/bin/bash")
    p.arguments = ["./start.sh", "--no-browser"]
    p.currentDirectoryURL = d
    p.environment = shellEnvironment()
    let log = d.appendingPathComponent("app.log")
    FileManager.default.createFile(atPath: log.path, contents: nil)
    if let h = try? FileHandle(forWritingTo: log) { p.standardOutput = h; p.standardError = h }
    try? p.run()
    if openBrowser {
        DispatchQueue.global().async {
            for _ in 0..<40 where !isRunning() { Thread.sleep(forTimeInterval: 0.5) }
            if isRunning() { DispatchQueue.main.async { NSWorkspace.shared.open(URL(string: Install.url)!) } }
        }
    }
}

// MARK: - Installer window

/// Install only: choose a folder, then one progress bar with one status line.
/// The full script output goes to install.log (menu bar: Logs → Install log).
final class InstallerWindow: NSWindowController {
    var parent: URL = URL(fileURLWithPath: NSHomeDirectory())
    let status = NSTextField(wrappingLabelWithString: "")
    let progress = NSProgressIndicator()
    let folderLabel = NSTextField(labelWithString: "")
    let changeButton = NSButton(title: "Change…", target: nil, action: nil)
    let installButton = NSButton(title: "Install", target: nil, action: nil)
    let closeButton = NSButton(title: "Cancel", target: nil, action: nil)
    let logButton = NSButton(title: "", target: nil, action: nil)    // disclosure arrow next to an error
    let logView = NSTextView()
    let logScroll = NSScrollView()
    var statusRow = NSStackView()
    var folderRow = NSStackView()
    var output = ""             // everything the scripts printed in this run
    var notes: [String] = []    // non-fatal problems to mention at the end
    var onDone: ((Bool) -> Void)?   // true = installed successfully
    let total = 6.0

    convenience init() {
        let w = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 480, height: 220),
                         styleMask: [.titled, .closable], backing: .buffered, defer: false)
        w.title = Install.isInstalled ? "Update PII Masker" : "Install PII Masker"
        self.init(window: w)
        if let d = Install.dir { parent = d.deletingLastPathComponent() }
        build()
    }

    var target: URL { Install.dir ?? parent.appendingPathComponent("pii-masker") }
    var shortTarget: String { target.path.replacingOccurrences(of: NSHomeDirectory(), with: "~") }

    func build() {
        let title = NSTextField(labelWithString: "PII Masker")
        title.font = .systemFont(ofSize: 20, weight: .semibold)
        status.stringValue = "Masks personal data on this Mac before Claude sees it. Everything installs and runs only on this computer."
        status.textColor = .secondaryLabelColor

        folderLabel.lineBreakMode = .byTruncatingMiddle
        changeButton.target = self; changeButton.action = #selector(changeFolder)
        changeButton.isHidden = Install.dir != nil
        folderRow = NSStackView(views: [NSTextField(labelWithString: "Install in:"), folderLabel, changeButton])
        folderRow.spacing = 6
        folderLabel.stringValue = shortTarget

        progress.isIndeterminate = false; progress.minValue = 0; progress.maxValue = total
        progress.isHidden = true

        installButton.target = self; installButton.action = #selector(install); installButton.keyEquivalent = "\r"
        installButton.title = Install.isInstalled ? "Update" : "Install"
        closeButton.target = self; closeButton.action = #selector(closeWindow)

        // Error details: a right-pointing arrow beside the message expands the full install.log below it.
        logButton.bezelStyle = .disclosure; logButton.setButtonType(.pushOnPushOff); logButton.state = .off
        logButton.target = self; logButton.action = #selector(toggleDetails)
        logButton.toolTip = "Show the full install log"
        logButton.isHidden = true
        statusRow = NSStackView(views: [status, logButton]); statusRow.alignment = .top; statusRow.spacing = 6
        logView.isEditable = false
        logView.font = .monospacedSystemFont(ofSize: 10, weight: .regular)
        logView.autoresizingMask = [.width]
        logScroll.documentView = logView; logScroll.hasVerticalScroller = true; logScroll.borderType = .bezelBorder
        logScroll.heightAnchor.constraint(equalToConstant: 220).isActive = true
        logScroll.isHidden = true
        let buttons = NSStackView(views: [NSView(), closeButton, installButton])

        let root = NSStackView(views: [title, statusRow, logScroll, folderRow, progress, buttons])
        root.orientation = .vertical; root.alignment = .leading; root.spacing = 14
        root.edgeInsets = NSEdgeInsets(top: 20, left: 24, bottom: 20, right: 24)
        [statusRow, logScroll, folderRow, progress, buttons].forEach { $0.widthAnchor.constraint(equalTo: root.widthAnchor, constant: -48).isActive = true }
        window?.contentView = root
        fit()
        window?.center()
    }

    func fit() {
        guard let root = window?.contentView else { return }
        root.layoutSubtreeIfNeeded()
        window?.setContentSize(NSSize(width: 480, height: root.fittingSize.height))
    }

    /// Shows "Step n of 6: text" and moves the bar (call from any thread).
    func showProgress(_ n: Int, _ fraction: Double, _ text: String) {
        DispatchQueue.main.async {
            self.progress.doubleValue = Double(n - 1) + fraction
            self.status.textColor = .labelColor
            self.status.stringValue = "Step \(n) of \(Int(self.total)): \(text)"
        }
    }

    func show(_ n: Int, _ text: String) {
        DispatchQueue.main.async {
            self.progress.doubleValue = Double(n - 1)
            self.status.textColor = .labelColor
            self.status.stringValue = "Step \(n) of \(Int(self.total)): \(text)"
        }
    }

    @objc func changeFolder() {
        let panel = NSOpenPanel()
        panel.canChooseDirectories = true; panel.canChooseFiles = false; panel.canCreateDirectories = true
        panel.message = "Choose where to install. A folder named pii-masker is created there."
        panel.directoryURL = parent
        if panel.runModal() == .OK, let u = panel.url { parent = u; folderLabel.stringValue = shortTarget }
    }

    @objc func closeWindow() { window?.close() }

    /// Expands or collapses the full install.log, opened scrolled to its latest line.
    @objc func toggleDetails() {
        let open = logButton.state == .on
        if open {
            let text = (try? String(contentsOf: target.appendingPathComponent("install.log"), encoding: .utf8)) ?? output
            logView.string = text.isEmpty ? "No log was written." : text
        }
        logScroll.isHidden = !open
        logButton.toolTip = open ? "Hide the install log" : "Show the full install log"
        fit()
        // After the window has resized, jump to the newest line.
        if open { DispatchQueue.main.async { self.logView.scrollRangeToVisible(NSRange(location: self.logView.string.utf16.count, length: 0)) } }
    }

    @objc func install() {
        installButton.isEnabled = false; closeButton.isEnabled = false
        folderRow.isHidden = true; logButton.isHidden = true; logButton.state = .off; logScroll.isHidden = true
        progress.isHidden = false; progress.doubleValue = 0
        output = ""; notes = []
        fit()
        let dir = target
        DispatchQueue.global(qos: .userInitiated).async { self.runSteps(dir) }
    }

    /// Asks on the main thread; returns true for the first button.
    func ask(_ text: String, _ info: String, _ yes: String, _ no: String) -> Bool {
        var answer = false
        DispatchQueue.main.sync {
            let a = NSAlert(); a.messageText = text; a.informativeText = info
            a.addButton(withTitle: yes); a.addButton(withTitle: no)
            answer = a.runModal() == .alertFirstButtonReturn
        }
        return answer
    }

    /// Runs one install.sh step; returns its exit code and the script's own error line, if any.
    /// "@progress FRACTION TEXT" lines from the script move the bar within step `n` and replace its text.
    func script(_ name: String, in dir: URL, step n: Int? = nil) -> (Int32, String?) {
        var text = "", pending = ""
        let rc = run("./install.sh", ["--step", name], in: dir) { chunk in
            pending += chunk
            while let nl = pending.firstIndex(of: "\n") {
                let line = String(pending[..<nl]); pending = String(pending[pending.index(after: nl)...])
                if line.hasPrefix("@progress "), let n {
                    let parts = line.split(separator: " ", maxSplits: 2).map(String.init)
                    if parts.count == 3, let f = Double(parts[1]) { self.showProgress(n, min(max(f, 0), 1), parts[2]) }
                } else {
                    text += line + "\n"
                }
            }
        }
        text += pending
        output += "\n== \(name)\n" + text
        let err = text.split(separator: "\n").last { $0.hasPrefix("Error:") }
            .map { $0.replacingOccurrences(of: "Error: ", with: "") }
        return (rc, err)
    }

    func runSteps(_ dir: URL) {
        // 1. Copy the bundled app files (keeps data/, .venv and settings of an earlier install).
        show(1, "Copying PII Masker to \(shortTarget)…")
        if Install.isGitCheckout(dir) {
            return finish("\(shortTarget) is a git working copy. Choose another folder so uninstalling never deletes it.")
        }
        do {
            try FileManager.default.createDirectory(at: dir, withIntermediateDirectories: true)
            let copy = Process()
            copy.executableURL = URL(fileURLWithPath: "/usr/bin/rsync")
            copy.arguments = ["-a", Install.bundledSource.path + "/", dir.path + "/"]
            try copy.run(); copy.waitUntilExit()
            if copy.terminationStatus != 0 { throw NSError(domain: "copy", code: Int(copy.terminationStatus)) }
        } catch {
            return finish("Could not copy PII Masker into \(shortTarget). Choose a folder you can write to, then try again.\n(\(error.localizedDescription))")
        }
        Install.dir = dir

        // 2–4. Python, packages, name model.
        let steps: [(String, String, String)] = [
            ("python", "Checking Python…",
             "Python 3.10 or newer is needed and could not be set up. Install it from python.org, then try again."),
            ("packages", "Downloading packages and the name model (the first time only)…",
             "Could not install the Python packages PII Masker needs. Check your internet connection, then try again."),
            ("model", "Checking the name-detection model…",
             "Could not download the name-detection model. Check your internet connection, then try again."),
        ]
        for (i, (name, text, help)) in steps.enumerated() {
            show(i + 2, text)
            let (rc, err) = script(name, in: dir, step: i + 2)
            if rc != 0 { return finish(help + (err.map { "\n(\($0))" } ?? "")) }
        }

        // 5. Claude Code: offer to install it when missing.
        show(5, "Checking Claude Code…")
        var haveClaude = run("./plugin.sh", ["status"], in: dir) != 3
        if !haveClaude {
            if ask("Claude Code is not installed",
                   "PII Masker masks files for Claude Code through its plugin. Install Claude Code now? It is downloaded from claude.ai. You can also skip this and add it later from the menu bar icon.",
                   "Install Claude Code", "Skip") {
                show(5, "Installing Claude Code…")
                let (rc, err) = script("claude", in: dir)
                haveClaude = rc == 0
                if !haveClaude { notes.append("Claude Code could not be installed\(err.map { " (\($0))" } ?? ""). Install it from claude.com/claude-code.") }
            } else {
                notes.append("Claude Code was skipped. Install it from claude.com/claude-code, then use Add Claude plugin in the menu bar.")
            }
        }

        // 6. Plugin.
        if haveClaude {
            show(6, "Adding the PII Masker plugin to Claude Code…")
            if script("plugin", in: dir).0 != 0 { notes.append("The Claude plugin was not added. Use Add Claude plugin in the menu bar to try again.") }
        }
        finish(nil)
    }

    /// Shows the result: success (with any notes) or the error message.
    func finish(_ error: String?) {
        let log = "PII Masker install, \(Date())\n" + output + (error.map { "\nError: \($0)\n" } ?? "\nInstalled.\n")
        try? log.write(to: target.appendingPathComponent("install.log"), atomically: true, encoding: .utf8)
        DispatchQueue.main.async {
            self.closeButton.title = "Close"; self.closeButton.isEnabled = true
            self.logButton.isHidden = error == nil
            if let error {
                self.status.textColor = .systemRed
                self.status.stringValue = "Install stopped: " + error
                self.installButton.title = "Try again"; self.installButton.isEnabled = true
                self.folderRow.isHidden = Install.dir != nil && !Install.isGitCheckout(self.target)
                self.changeButton.isHidden = false
            } else {
                self.progress.doubleValue = self.total
                self.status.textColor = .labelColor
                self.status.stringValue = "PII Masker is installed. Starting the server… Afterwards, start and stop it from the mask icon in the menu bar."
                    + (self.notes.isEmpty ? "" : "\n\n" + self.notes.joined(separator: "\n"))
                self.installButton.title = "Done"; self.installButton.isEnabled = true
                self.installButton.action = #selector(self.closeWindow)
                self.closeButton.isHidden = true
            }
            self.fit()
            self.onDone?(error == nil)
        }
    }
}

// MARK: - Log window

final class LogWindow: NSWindowController {
    let file: URL
    let text = NSTextView()
    var timer: Timer?
    var lastSize: UInt64 = .max

    init(title: String, file: URL) {
        self.file = file
        let w = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 720, height: 460),
                         styleMask: [.titled, .closable, .resizable, .miniaturizable], backing: .buffered, defer: false)
        w.title = title
        super.init(window: w)
        text.isEditable = false
        text.font = .monospacedSystemFont(ofSize: 11, weight: .regular)
        text.autoresizingMask = [.width]
        let scroll = NSScrollView(); scroll.documentView = text; scroll.hasVerticalScroller = true
        let path = NSTextField(labelWithString: file.path.replacingOccurrences(of: NSHomeDirectory(), with: "~"))
        path.textColor = .secondaryLabelColor; path.lineBreakMode = .byTruncatingMiddle
        let finder = NSButton(title: "Show in Finder", target: self, action: #selector(reveal))
        let clear = NSButton(title: "Clear", target: self, action: #selector(clearLog))
        let bar = NSStackView(views: [path, NSView(), finder, clear])
        let root = NSStackView(views: [scroll, bar]); root.orientation = .vertical; root.spacing = 8
        root.edgeInsets = NSEdgeInsets(top: 10, left: 10, bottom: 10, right: 10)
        bar.widthAnchor.constraint(equalTo: root.widthAnchor, constant: -20).isActive = true
        w.contentView = root
        w.center()
        reload()
        // Follow the file while the window is open.
        timer = Timer.scheduledTimer(withTimeInterval: 2, repeats: true) { [weak self] _ in self?.reload() }
    }
    required init?(coder: NSCoder) { nil }

    func reload() {
        let size = (try? FileManager.default.attributesOfItem(atPath: file.path)[.size] as? UInt64) ?? nil
        guard size != lastSize else { return }
        lastSize = size ?? 0
        guard let h = try? FileHandle(forReadingFrom: file) else {
            text.string = "No log yet. It is written when PII Masker runs."; return
        }
        defer { try? h.close() }
        let keep: UInt64 = 200_000   // show the last 200 KB
        if let s = size, s > keep { try? h.seek(toOffset: s - keep) }
        let data = (try? h.readToEnd()) ?? Data()
        let atEnd = text.visibleRect.maxY >= text.bounds.maxY - 20
        text.string = String(decoding: data, as: UTF8.self)
        if atEnd { text.scrollToEndOfDocument(nil) }
    }

    @objc func reveal() { NSWorkspace.shared.activateFileViewerSelecting([file]) }
    @objc func clearLog() { try? Data().write(to: file); lastSize = .max; reload() }
    override func close() { timer?.invalidate(); super.close() }
}

// MARK: - Menu bar

final class AppDelegate: NSObject, NSApplicationDelegate, NSMenuDelegate {
    let item = NSStatusBar.system.statusItem(withLength: NSStatusItem.variableLength)   // the mask symbol is wider than square
    let menu = NSMenu()
    var installer: InstallerWindow?
    var logWindows: [String: LogWindow] = [:]
    var pluginInstalled: Bool?   // nil = not checked yet / Claude Code missing

    func applicationDidFinishLaunching(_ n: Notification) {
        // An updated copy keeps the Dock as the previous copy had it; then keep noting it, for the next update.
        DispatchQueue.global(qos: .utility).async { DockPin.restoreAfterUpdate() }
        Timer.scheduledTimer(withTimeInterval: 120, repeats: true) { _ in DispatchQueue.global(qos: .utility).async { DockPin.remember() } }
        item.autosaveName = "PIIMaskerStatusItem"
        setIcon(running: false)
        // Keep the icon in step with the server: filled mask = running, outline = stopped.
        Timer.scheduledTimer(withTimeInterval: 5, repeats: true) { [weak self] _ in self?.refreshIcon() }
        refreshIcon()
        menu.delegate = self
        item.menu = menu
        // A second launch asks this copy to show its menu (see main below).
        DistributedNotificationCenter.default().addObserver(forName: showMenuNote, object: nil, queue: .main) { [weak self] _ in
            self?.reopen()
        }
        // Installed: menu bar icon only (start the server from its menu). Not installed: the installer, which starts the server once when done.
        // Replaced with a newer app: update the install folder straight away, so the new code is what runs.
        if Install.needsUpdate { autoUpdate() }
        else if Install.isInstalled { refreshPlugin(); if autoServer { resumeServer(force: true) } } else { showInstaller() }
        if autoServer { setLoginItem(true) }
        watchSession()
        applyDockSetting()
        // macOS hides menu bar icons that do not fit (Macs with a notch, full menu bar). Then show PII Masker in the Dock.
        Timer.scheduledTimer(withTimeInterval: 3, repeats: true) { [weak self] _ in self?.checkIconHidden() }
        DispatchQueue.main.asyncAfter(deadline: .now() + 2) { [weak self] in self?.checkIconHidden() }
    }

    /// Runs Update without asking, then restarts a running server on the new code and puts the masking switch back.
    func autoUpdate() {
        showInstaller()
        let wasRunning = isRunning(), wasOn = Install.maskingOn
        installer?.onDone = { [weak self] ok in
            self?.refreshPlugin()
            guard ok, let d = Install.dir else { return }
            DispatchQueue.global().async {
                if wasRunning { run("./stop.sh", in: d) }
                if wasRunning || !isRunning() {
                    DispatchQueue.main.sync { startApp(openBrowser: !wasRunning) }
                    for _ in 0..<60 where !isRunning() { Thread.sleep(forTimeInterval: 0.5) }
                }
                if wasOn { run(".venv/bin/python", ["-m", "pii_masker", "plugin", "on"], in: d) }
                self?.refreshIcon()
                DispatchQueue.main.async { self?.notify("PII Masker updated", "The new version is running.") }
            }
        }
        installer?.install()
    }

    // MARK: Server follows the session (sign in, sleep, lock, shut down)

    static let autoKey = "autoServer", resumeMaskingKey = "resumeMasking"
    var autoServer: Bool { UserDefaults.standard.object(forKey: AppDelegate.autoKey) as? Bool ?? true }
    var pausedByApp = false, screenLocked = false

    /// Opens at sign-in (Login Items) so the server can start then. Needs macOS 13; on 12 add it in System Settings yourself.
    func setLoginItem(_ on: Bool) {
        guard #available(macOS 13.0, *) else { return }
        let svc = SMAppService.mainApp
        if on, svc.status != .enabled { try? svc.register() }
        if !on, svc.status == .enabled { try? svc.unregister() }
    }

    func watchSession() {
        let ws = NSWorkspace.shared.notificationCenter, dn = DistributedNotificationCenter.default()
        // Going away: sleep, screen lock, another user switched in, log out / restart / shut down.
        for n in [NSWorkspace.willSleepNotification, NSWorkspace.sessionDidResignActiveNotification, NSWorkspace.willPowerOffNotification] {
            ws.addObserver(forName: n, object: nil, queue: .main) { [weak self] _ in self?.pauseServer() }
        }
        dn.addObserver(forName: .init("com.apple.screenIsLocked"), object: nil, queue: .main) { [weak self] _ in
            self?.screenLocked = true; self?.pauseServer()
        }
        // Back: signed in again (unlock or switched back), or woke without a lock screen.
        dn.addObserver(forName: .init("com.apple.screenIsUnlocked"), object: nil, queue: .main) { [weak self] _ in
            self?.screenLocked = false; self?.resumeServer()
        }
        ws.addObserver(forName: NSWorkspace.sessionDidBecomeActiveNotification, object: nil, queue: .main) { [weak self] _ in self?.resumeServer() }
        ws.addObserver(forName: NSWorkspace.didWakeNotification, object: nil, queue: .main) { [weak self] _ in
            guard let self = self else { return }
            DispatchQueue.main.asyncAfter(deadline: .now() + 3) { if !self.screenLocked { self.resumeServer() } }
        }
    }

    /// Stops the server while nobody is signed in, remembering whether Claude masking was on (stopping turns it off).
    func pauseServer() {
        guard autoServer, !pausedByApp, Install.isInstalled, let d = Install.dir else { return }
        pausedByApp = true   // set now, so a second "going away" event does not stop twice
        let maskingOn = Install.maskingOn
        DispatchQueue.global().async {
            // Only a server that is running is stopped and later started again; one you stopped stays stopped.
            guard isRunning() else { DispatchQueue.main.async { self.pausedByApp = false }; return }
            UserDefaults.standard.set(maskingOn, forKey: AppDelegate.resumeMaskingKey)
            run("./stop.sh", in: d)
            self.refreshIcon()
        }
    }

    /// Starts the server again and puts the masking switch back as it was. force: at sign-in (app launch).
    func resumeServer(force: Bool = false) {
        guard autoServer, pausedByApp || force, Install.isInstalled, let d = Install.dir else { return }
        pausedByApp = false
        let maskingWasOn = UserDefaults.standard.bool(forKey: AppDelegate.resumeMaskingKey)
        DispatchQueue.global().async {
            if !isRunning() {
                DispatchQueue.main.sync { startApp(openBrowser: false) }
                for _ in 0..<60 where !isRunning() { Thread.sleep(forTimeInterval: 0.5) }
            }
            if maskingWasOn, isRunning() { run(".venv/bin/python", ["-m", "pii_masker", "plugin", "on"], in: d) }
            self.refreshIcon()
        }
    }

    /// After a successful uninstall: no Dock icon now, no Dock pin, no opening at login, no saved app settings.
    func leaveDockAndLogin() {
        setLoginItem(false)
        DockPin.skipRemember = true
        if let id = Bundle.main.bundleIdentifier { UserDefaults.standard.removePersistentDomain(forName: id) }
        NSApp.setActivationPolicy(.accessory)
        DockPin.remove()   // quick; done before the app can quit
    }

    @objc func toggleAutoServer() {
        let on = !autoServer
        UserDefaults.standard.set(on, forKey: AppDelegate.autoKey)
        setLoginItem(on)
    }

    // MARK: Dock icon (when the menu bar icon is hidden)

    static let dockKey = "showInDock"
    var showInDock: Bool { UserDefaults.standard.bool(forKey: AppDelegate.dockKey) }

    func applyDockSetting() {
        let want: NSApplication.ActivationPolicy = showInDock ? .regular : .accessory
        if NSApp.activationPolicy() != want { NSApp.setActivationPolicy(want) }
    }

    /// The icon is hidden when its window is off screen or covered (no room in the menu bar). The first time,
    /// turn the Dock icon on and keep it: the Dock icon's menu is the same menu. "Show in Dock" in the menu turns it off.
    func checkIconHidden() {
        guard !showInDock, let w = item.button?.window else { return }
        let onScreen = NSScreen.screens.contains { $0.frame.intersects(w.frame) }
        guard !onScreen || !w.occlusionState.contains(.visible) else { return }
        UserDefaults.standard.set(true, forKey: AppDelegate.dockKey)
        applyDockSetting()
        notify("PII Masker is in the Dock", "The menu bar is full, so macOS hid the mask icon. Click PII Masker in the Dock for its menu.")
    }

    @objc func toggleDock() {
        UserDefaults.standard.set(!showInDock, forKey: AppDelegate.dockKey)
        applyDockSetting()
    }

    /// Right-click (or hold) on the Dock icon: the same menu as the menu bar icon.
    func applicationDockMenu(_ sender: NSApplication) -> NSMenu? {
        let m = NSMenu(); m.autoenablesItems = false
        menuNeedsUpdate(menu)
        for i in menu.items { m.addItem(i.copy() as! NSMenuItem) }
        return m
    }

    func applicationWillTerminate(_ n: Notification) { DockPin.remember() }

    /// Opening the app again (Finder, Spotlight, Launchpad): installer if not installed, else the menu at the pointer.
    func applicationShouldHandleReopen(_ sender: NSApplication, hasVisibleWindows: Bool) -> Bool {
        reopen()
        return true
    }

    func reopen() {
        if Install.isInstalled { showMenuAtPointer() } else { showInstaller() }
    }

    /// The same menu as the icon, shown where the mouse is; works even when macOS hides the icon.
    func showMenuAtPointer() {
        NSApp.activate(ignoringOtherApps: true)
        menuNeedsUpdate(menu)
        menu.popUp(positioning: nil, at: NSEvent.mouseLocation, in: nil)
    }

    func setIcon(running: Bool) {
        guard let b = item.button else { return }
        // The PII Masker mask (macos/MaskShape.swift): filled = server running, outline = stopped.
        // 16 pt high, so it sits inside the 22-24 pt menu bar like the other icons, with nothing cut off.
        b.image = MaskShape.menuBarImage(filled: running)
        b.image?.accessibilityDescription = running ? "PII Masker server running" : "PII Masker server stopped"
        b.imagePosition = .imageOnly
        b.toolTip = running ? "PII Masker server is running" : "PII Masker server is stopped"
    }

    func refreshIcon() {
        DispatchQueue.global().async {
            let running = isRunning()
            DispatchQueue.main.async { self.setIcon(running: running) }
        }
    }

    /// Re-checks the server a few times after Start/Stop so the icon updates promptly.
    func watchServer() {
        DispatchQueue.global().async {
            for _ in 0..<30 {
                Thread.sleep(forTimeInterval: 0.5)
                let running = isRunning()
                DispatchQueue.main.async { self.setIcon(running: running) }
            }
        }
    }

    func refreshPlugin() {
        guard let d = Install.dir else { return }
        DispatchQueue.global().async {
            let rc = run("./plugin.sh", ["status"], in: d)
            DispatchQueue.main.async { self.pluginInstalled = rc == 0 ? true : (rc == 1 ? false : nil) }
        }
    }

    func add(_ title: String, _ action: Selector?, to target: NSMenu? = nil) {
        let m = NSMenuItem(title: title, action: action, keyEquivalent: "")
        m.target = self; m.isEnabled = action != nil
        (target ?? menu).addItem(m)
    }

    func menuNeedsUpdate(_ menu: NSMenu) {
        menu.removeAllItems()
        menu.autoenablesItems = false
        guard Install.isInstalled else {
            add("PII Masker is not installed", nil)
            add("Install…", #selector(showInstaller))
            menu.addItem(.separator()); add("Quit", #selector(quit))
            return
        }
        let running = isRunning()
        setIcon(running: running)
        add(running ? "Server: running at 127.0.0.1:\(Install.port)" : "Server: stopped", nil)
        add("Start PII Masker server", running ? nil : #selector(start))
        add("Stop PII Masker server", running ? #selector(stop) : nil)
        add("Open PII Masker", running ? #selector(openUI) : nil)
        menu.addItem(.separator())
        switch pluginInstalled {
        case .some(true): add("Claude plugin: added", nil); add("Remove Claude plugin", #selector(removePlugin))
        case .some(false): add("Claude plugin: not added", nil); add("Add Claude plugin", #selector(addPlugin))
        case .none: add("Claude Code not found", nil); add("Install Claude Code…", #selector(showInstaller))
        }
        menu.addItem(.separator())
        let logs = NSMenuItem(title: "Logs", action: nil, keyEquivalent: "")
        let sub = NSMenu()
        add("Server log", #selector(showServerLog), to: sub)
        add("Install log", #selector(showInstallLog), to: sub)
        logs.submenu = sub
        menu.addItem(logs)
        add("Update…", #selector(showInstaller))
        let auto = NSMenuItem(title: "Run server only while signed in", action: #selector(toggleAutoServer), keyEquivalent: "")
        auto.target = self; auto.state = autoServer ? .on : .off
        menu.addItem(auto)
        let dock = NSMenuItem(title: "Show in Dock", action: #selector(toggleDock), keyEquivalent: "")
        dock.target = self; dock.state = showInDock ? .on : .off
        menu.addItem(dock)
        add("Show install folder", #selector(showFolder))
        add("Uninstall…", #selector(uninstall))
        menu.addItem(.separator())
        add("Quit menu bar icon", #selector(quit))
        refreshPlugin()
    }

    @objc func showInstaller() {
        if installer == nil || installer?.window?.isVisible == false { installer = InstallerWindow() }
        // After a successful install, start the server once (it opens the web page); later starts are from the menu.
        installer?.onDone = { [weak self] ok in
            self?.refreshPlugin()
            if ok { DispatchQueue.global().async { if !isRunning() { DispatchQueue.main.async { self?.start() } } } }
        }
        NSApp.activate(ignoringOtherApps: true)
        installer?.showWindow(nil)
        installer?.window?.makeKeyAndOrderFront(nil)
    }

    @objc func openUI() { NSWorkspace.shared.open(URL(string: Install.url)!) }
    @objc func start() { startApp(openBrowser: true); watchServer() }
    @objc func stop() {
        guard let d = Install.dir else { return }
        DispatchQueue.global().async { run("./stop.sh", in: d); self.refreshIcon() }
    }
    @objc func showFolder() { if let d = Install.dir { NSWorkspace.shared.activateFileViewerSelecting([d]) } }
    @objc func quit() { NSApp.terminate(nil) }
    @objc func showServerLog() { showLog("PII Masker server log", "app.log") }
    @objc func showInstallLog() { showLog("PII Masker install log", "install.log") }

    func showLog(_ title: String, _ name: String) {
        guard let d = Install.dir else { return }
        if logWindows[name]?.window?.isVisible != true { logWindows[name] = LogWindow(title: title, file: d.appendingPathComponent(name)) }
        NSApp.activate(ignoringOtherApps: true)
        logWindows[name]?.showWindow(nil)
        logWindows[name]?.window?.makeKeyAndOrderFront(nil)
    }

    func notify(_ title: String, _ text: String) {
        DispatchQueue.main.async {
            let a = NSAlert(); a.messageText = title; a.informativeText = text
            NSApp.activate(ignoringOtherApps: true); a.runModal()
        }
    }

    func pluginAction(_ verb: String) {
        guard let d = Install.dir else { return }
        DispatchQueue.global().async {
            var out = ""
            let rc = run("./plugin.sh", [verb], in: d) { out += $0 }
            self.refreshPlugin()
            self.notify(rc == 0 ? "Done" : "Could not change the plugin", out.trimmingCharacters(in: .whitespacesAndNewlines))
        }
    }
    @objc func addPlugin() { pluginAction("add") }
    @objc func removePlugin() { pluginAction("remove") }

    @objc func uninstall() {
        guard let d = Install.dir else { return }
        let short = d.path.replacingOccurrences(of: NSHomeDirectory(), with: "~")
        if Install.isGitCheckout(d) {
            return notify("Uninstall refused", "\(short) is a git working copy, so it is not deleted. Remove the plugin from this menu and delete the folder yourself if you really want to.")
        }
        let a = NSAlert()
        a.messageText = "Uninstall PII Masker?"
        a.informativeText = "This stops the app, removes the Claude Code plugin and this install's keys, and deletes \(short) with your vault and masked files. Results masked with it can never be unmasked afterwards."
        a.alertStyle = .critical
        a.addButton(withTitle: "Uninstall"); a.addButton(withTitle: "Cancel")
        NSApp.activate(ignoringOtherApps: true)
        guard a.runModal() == .alertFirstButtonReturn else { return }
        DispatchQueue.global().async {
            var out = ""
            let rc = run("./uninstall.sh", ["--yes"], in: d) { out += $0 }
            DispatchQueue.main.async {
                if rc != 0 { return self.notify("Uninstall did not finish", out) }
                Install.dir = nil
                self.leaveDockAndLogin()
                let b = NSAlert()
                b.messageText = "PII Masker is uninstalled"
                b.informativeText = "Move this menu bar app to the Trash as well?"
                b.addButton(withTitle: "Move to Trash"); b.addButton(withTitle: "Keep")
                if b.runModal() == .alertFirstButtonReturn {
                    NSWorkspace.shared.recycle([Bundle.main.bundleURL]) { _, _ in NSApp.terminate(nil) }
                } else { NSApp.terminate(nil) }
            }
        }
    }
}

// MARK: - Dock pin ("Keep in Dock")

/// PII Masker's entry in the Dock's kept apps: kept as it was across updates, removed on uninstall.
enum DockPin {
    static var id: String { Bundle.main.bundleIdentifier ?? "io.github.thamilselvan-v-1041.pii-masker" }
    static let pinnedKey = "dockPinned", indexKey = "dockIndex", buildKey = "lastAppBuild"
    static var skipRemember = false   // set by uninstall, which clears the app's settings
    static var domain = "com.apple.dock"   // tests point this at a copy

    static func read() -> [String: Any]? {
        let p = Process(), pipe = Pipe()
        p.executableURL = URL(fileURLWithPath: "/usr/bin/defaults")
        p.arguments = ["export", domain, "-"]
        p.standardOutput = pipe
        guard (try? p.run()) != nil else { return nil }
        let data = pipe.fileHandleForReading.readDataToEndOfFile()
        p.waitUntilExit()
        guard p.terminationStatus == 0 else { return nil }
        return (try? PropertyListSerialization.propertyList(from: data, format: nil)) as? [String: Any]
    }

    /// Saves the Dock list and restarts the Dock so it shows the change at once.
    @discardableResult static func write(_ dock: [String: Any]) -> Bool {
        guard let out = try? PropertyListSerialization.data(fromPropertyList: dock, format: .xml, options: 0) else { return false }
        let p = Process(), pipe = Pipe()
        p.executableURL = URL(fileURLWithPath: "/usr/bin/defaults")
        p.arguments = ["import", domain, "-"]
        p.standardInput = pipe
        guard (try? p.run()) != nil else { return false }
        pipe.fileHandleForWriting.write(out); try? pipe.fileHandleForWriting.close()
        p.waitUntilExit()
        guard p.terminationStatus == 0 else { return false }
        guard domain == "com.apple.dock" else { return true }
        let k = Process()
        k.executableURL = URL(fileURLWithPath: "/usr/bin/killall")
        k.arguments = ["Dock"]
        try? k.run(); k.waitUntilExit()
        return true
    }

    static func apps(_ dock: [String: Any]) -> [[String: Any]] { dock["persistent-apps"] as? [[String: Any]] ?? [] }
    static func index(in apps: [[String: Any]]) -> Int? {
        apps.firstIndex { (($0["tile-data"] as? [String: Any])?["bundle-identifier"] as? String) == id }
    }

    /// A kept-app tile for this copy of the app.
    static func tile() -> [String: Any] {
        ["tile-type": "file-tile",
         "tile-data": ["bundle-identifier": id, "file-label": "PII Masker",
                       "file-data": ["_CFURLString": Bundle.main.bundleURL.absoluteString, "_CFURLStringType": 15]]]
    }

    /// Notes whether PII Masker is kept in the Dock, and where, so an updated copy can put it back the same way.
    static func remember() {
        guard !skipRemember, let dock = read() else { return }
        let i = index(in: apps(dock))
        UserDefaults.standard.set(i != nil, forKey: pinnedKey)
        UserDefaults.standard.set(i ?? -1, forKey: indexKey)
    }

    /// After an update (a new copy of the app opens for the first time): the Dock as the previous copy had it.
    /// Kept before: kept again, at the same place, pointing at this copy. Not kept before: left alone.
    static func restoreAfterUpdate() {
        let d = UserDefaults.standard
        let build = Install.buildID(Install.bundledSource) ?? Bundle.main.bundlePath
        defer { d.set(build, forKey: buildKey); remember() }
        guard let last = d.string(forKey: buildKey), last != build,          // same copy as last time: nothing to do
              d.object(forKey: pinnedKey) != nil, d.bool(forKey: pinnedKey),  // the previous copy was kept in the Dock
              var dock = read() else { return }
        var list = apps(dock)
        let here = Bundle.main.bundleURL.absoluteString
        if let i = index(in: list) {
            let td = list[i]["tile-data"] as? [String: Any]
            if ((td?["file-data"] as? [String: Any])?["_CFURLString"] as? String) == here { return }  // already right
            list[i] = tile()                       // kept, but pointing at the old copy: point it here
        } else {
            let at = d.integer(forKey: indexKey)
            list.insert(tile(), at: max(0, min(at < 0 ? list.count : at, list.count)))
        }
        dock["persistent-apps"] = list
        write(dock)
    }

    /// Uninstall: out of the kept apps (only if it is there).
    static func remove() {
        guard var dock = read() else { return }
        let list = apps(dock)
        let kept = list.filter { (($0["tile-data"] as? [String: Any])?["bundle-identifier"] as? String) != id }
        guard kept.count != list.count else { return }
        dock["persistent-apps"] = kept
        write(dock)
    }
}

// MARK: - Start

// Only one copy runs: a second launch (for example from the DMG while the installed app runs)
// asks the running copy to show its menu, then quits.
let others = NSRunningApplication.runningApplications(withBundleIdentifier: Bundle.main.bundleIdentifier ?? "")
    .filter { $0.processIdentifier != ProcessInfo.processInfo.processIdentifier }
if !others.isEmpty {
    DistributedNotificationCenter.default().postNotificationName(showMenuNote, object: nil, userInfo: nil, deliverImmediately: true)
    exit(0)
}

let app = NSApplication.shared
let delegate = AppDelegate()
app.delegate = delegate
app.setActivationPolicy(.accessory)
app.run()
