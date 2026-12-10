//  Updates.swift — aggiornamenti dell'app.
//
//  - All'avvio e poi ogni ora l'app chiede a GitHub l'ultima versione pubblicata (repository pubblico, nessun dato
//    dell'utente nella richiesta). Si spegne in Generale › «Cerca gli aggiornamenti da sola».
//  - Menu dell'icona: in fondo la voce con la versione installata; se ce n'e' una nuova la voce diventa
//    «● Aggiornamento disponibile…» e accanto all'icona compare un pallino.
//  - La finestra dice versione installata e nuova, le novita' in breve (dalle note della versione, nella lingua
//    dell'app) e ha il pulsante «Aggiorna ora». L'app scarica il pacchetto mentre la sorveglianza continua, ne
//    controlla l'impronta con quella pubblicata, poi passa il lavoro a uno script che vive fuori dall'app
//    (<dati>/aggiornamento/aggiorna.sh): aspetta la fine degli eventi in corso, chiude app e sorveglianza,
//    sostituisce l'app, la riapre. Impostazioni, registrazioni, archivi e modelli stanno fuori dall'app: non si toccano.
//    Se qualcosa non va torna la versione di prima.
//  - Alla riapertura un messaggio breve che sparisce da solo dice com'e' andata (<dati>/.aggiornamento.json).
//  - Prove: SENTIAVMS_PROVA_AGGIORNAMENTI=<indirizzo o file del JSON di una versione> (accetta pacchetti da file://),
//    `--aggiornamenti` apre la finestra, `--aggiorna-subito` avvia anche l'aggiornamento (launchd non si tocca),
//    SENTIAVMS_PROVA_AGGIORNA=1 senza opzioni = aggiornamento vero appena trovata una versione nuova,
//    `--prova-aggiornamenti <file JSON> [versione installata]` stampa cosa leggerebbe ed esce.

import AppKit
import SwiftUI
import CryptoKit

let updatesRepository = "SentiaVMS/SentiaVMS"
let updaterFolder = "aggiornamento"

// ---------------------------------------------------------------- versioni e note

/// "v2.1.1" -> [2, 1, 1]; cio' che non e' un numero vale 0.
func versionParts(_ s: String) -> [Int] {
    s.trimmingCharacters(in: CharacterSet(charactersIn: "vV ")).split(separator: ".").map { p in
        Int(p.prefix { $0.isNumber }) ?? 0
    }
}

func versionNewer(_ a: String, than b: String) -> Bool {
    let x = versionParts(a), y = versionParts(b)
    for i in 0..<max(x.count, y.count) {
        let p = i < x.count ? x[i] : 0, q = i < y.count ? y[i] : 0
        if p != q { return p > q }
    }
    return false
}

/// Testo semplice da una riga Markdown: via grassetti, codice e indirizzi dei collegamenti.
private func plainLine(_ s: String) -> String {
    var t = s
    while let a = t.range(of: "]("), let open = t[..<a.lowerBound].lastIndex(of: "["),
          let close = t[a.upperBound...].firstIndex(of: ")") {
        t = String(t[..<open]) + String(t[t.index(after: open)..<a.lowerBound]) + String(t[t.index(after: close)...])
    }
    t = t.replacingOccurrences(of: "**", with: "").replacingOccurrences(of: "`", with: "")
    return t.trimmingCharacters(in: .whitespaces)
}

/// Novita' in breve dalle note di una versione. Le note pubbliche hanno un elenco per lingua sotto un titolo in
/// grassetto («Novità di questa versione» / «Cosa cambia», «New in this version» / «What changed»): si prende
/// l'elenco della lingua dell'app, altrimenti il primo elenco, altrimenti le prime righe.
func releaseHighlights(_ body: String, language: String) -> [String] {
    var sections: [(title: String, items: [String])] = [("", [])]
    var plain: [String] = []
    for raw in body.components(separatedBy: .newlines) {
        let l = raw.trimmingCharacters(in: .whitespaces)
        if l.isEmpty { continue }
        if l.hasPrefix("- ") || l.hasPrefix("* ") || l.hasPrefix("• ") {
            sections[sections.count - 1].items.append(plainLine(String(l.dropFirst(2))))
        } else if l.hasPrefix("#") || (l.hasPrefix("**") && l.hasSuffix("**")) {
            sections.append((plainLine(l.trimmingCharacters(in: CharacterSet(charactersIn: "# "))).lowercased(), []))
        } else if !l.lowercased().contains("sha-256") {
            plain.append(plainLine(l))
        }
    }
    let filled = sections.filter { !$0.items.isEmpty }
    let words = language == "it" ? ["novit", "cosa cambia", "cosa c'è", "correzion"] : ["new", "what changed", "what's", "changes", "fixed"]
    let pick = filled.first { s in words.contains { s.title.contains($0) } } ?? filled.first
    let lines = pick?.items ?? Array(plain.prefix(3))
    return lines.prefix(6).map { $0.count > 220 ? String($0.prefix(217)) + "…" : $0 }
}

struct ReleaseInfo: Equatable {
    var version: String
    var highlights: [String]
    var package: URL
    var size: Int
    var sha256: String
    var page: URL?
}

/// Versione pubblicata, dalla risposta di GitHub (releases/latest). nil se manca il pacchetto o la sua impronta.
func parseRelease(_ data: Data, language: String, allowLocal: Bool) -> ReleaseInfo? {
    guard let o = try? JSONSerialization.jsonObject(with: data) as? [String: Any],
          let tag = o["tag_name"] as? String, !(o["draft"] as? Bool ?? false), !(o["prerelease"] as? Bool ?? false) else { return nil }
    let assets = o["assets"] as? [[String: Any]] ?? []
    guard let a = assets.first(where: { ($0["name"] as? String) == "SentiaVMS.dmg" }),
          let s = a["browser_download_url"] as? String, let url = URL(string: s) else { return nil }
    let host = url.host?.lowercased() ?? ""
    let github = url.scheme == "https" && (host == "github.com" || host.hasSuffix(".github.com"))
    guard github || (allowLocal && url.isFileURL) else { return nil }
    let digest = (a["digest"] as? String ?? "").lowercased()
    guard digest.hasPrefix("sha256:"), digest.count == 71 else { return nil }
    let version = tag.trimmingCharacters(in: CharacterSet(charactersIn: "vV "))
    guard !versionParts(version).isEmpty, version.allSatisfy({ $0.isNumber || $0 == "." }) else { return nil }
    return ReleaseInfo(version: version, highlights: releaseHighlights(o["body"] as? String ?? "", language: language),
                       package: url, size: a["size"] as? Int ?? 0, sha256: String(digest.dropFirst(7)),
                       page: (o["html_url"] as? String).flatMap(URL.init(string:)))
}

func fileSHA256(_ url: URL) -> String? {
    guard let h = try? FileHandle(forReadingFrom: url) else { return nil }
    defer { try? h.close() }
    var sha = SHA256()
    while true {
        let d = h.readData(ofLength: 4 << 20)
        if d.isEmpty { break }
        sha.update(data: d)
    }
    return sha.finalize().map { String(format: "%02x", $0) }.joined()
}

// ---------------------------------------------------------------- stato lasciato dallo script

/// <dati>/.aggiornamento.json: scritto dallo script (fase, esito), letto dall'app in attesa e alla riapertura.
struct UpdateState {
    var stato = "", da = "", a = "", messaggio = ""
    static var url: URL { Paths.data(".aggiornamento.json") }
    static func read() -> UpdateState? {
        guard let o = (try? Data(contentsOf: url)).flatMap({ try? JSONSerialization.jsonObject(with: $0) }) as? [String: Any] else { return nil }
        return UpdateState(stato: o["stato"] as? String ?? "", da: o["da"] as? String ?? "", a: o["a"] as? String ?? "",
                           messaggio: o["messaggio"] as? String ?? "")
    }
}

// ---------------------------------------------------------------- modello

final class UpdateModel: NSObject, ObservableObject, URLSessionDownloadDelegate {
    enum Phase: Equatable { case idle, checking, downloading(Double), verifying, waiting(String), failed(String) }

    @Published var available: ReleaseInfo?
    @Published var phase: Phase = .idle
    @Published var checkedAt: Date?
    @Published var checkFailed = false
    var onChange: (() -> Void)?

    let current: String = Bundle.main.infoDictionary?["CFBundleShortVersionString"] as? String ?? ""
    private let testFeed = ProcessInfo.processInfo.environment["SENTIAVMS_PROVA_AGGIORNAMENTI"].flatMap { $0.isEmpty ? nil : $0 }
    private var task: URLSessionDownloadTask?
    private var session: URLSession?
    private var stateTimer: Timer?

    /// Le prove (copie avviate con opzioni) non chiamano GitHub, salvo indirizzo di prova.
    var canCheck: Bool {
        if testFeed != nil { return true }
        return Paths.inApp && !current.isEmpty && !CommandLine.arguments.dropFirst().contains { $0.hasPrefix("--") }
    }
    var busy: Bool { if case .idle = phase { return false }; if case .failed = phase { return false }; return true }
    var installing: Bool { if case .waiting = phase { return true }; return false }

    private var feedURL: URL? {
        if let t = testFeed { return t.contains("://") ? URL(string: t) : URL(fileURLWithPath: t) }
        return URL(string: "https://api.github.com/repos/\(updatesRepository)/releases/latest")
    }

    func check(manual: Bool = false, then: (() -> Void)? = nil) {
        guard canCheck, !busy, let url = feedURL else { then?(); return }
        if manual { phase = .checking }
        var r = URLRequest(url: url); r.timeoutInterval = 20
        r.cachePolicy = .reloadIgnoringLocalCacheData
        r.setValue("application/vnd.github+json", forHTTPHeaderField: "Accept")
        r.setValue("SentiaVMS", forHTTPHeaderField: "User-Agent")
        let lang = currentInterfaceLanguage, local = testFeed != nil
        URLSession(configuration: .ephemeral).dataTask(with: r) { [weak self] data, resp, _ in
            let ok = url.isFileURL || (resp as? HTTPURLResponse)?.statusCode == 200
            let rel = ok ? data.flatMap { parseRelease($0, language: lang, allowLocal: local) } : nil
            DispatchQueue.main.async {
                guard let self else { return }
                if case .checking = self.phase { self.phase = .idle }
                self.checkedAt = Date()
                self.checkFailed = !(ok && data != nil)
                if let rel { self.available = versionNewer(rel.version, than: self.current) ? rel : nil }
                self.onChange?()
                then?()
            }
        }.resume()
    }

    // ---- download

    private var folder: URL { Paths.data(updaterFolder) }
    private var packageFile: URL { folder.appendingPathComponent("SentiaVMS.dmg") }

    /// Motivo per cui qui l'aggiornamento automatico non si puo' fare (nil = si puo').
    var blocked: String? {
        let app = Bundle.main.bundleURL
        if !Paths.inApp { return L("Questa è una copia di sviluppo: si aggiorna dal codice.") }
        if app.path.contains("/AppTranslocation/") {
            return L("SentiaVMS è aperta fuori dalla cartella Applicazioni: spostala in Applicazioni, riaprila e riprova.")
        }
        if !FileManager.default.isWritableFile(atPath: app.deletingLastPathComponent().path) {
            return L("Questo utente del Mac non può modificare la cartella in cui si trova SentiaVMS: scarica la nuova versione dalla pagina del progetto.")
        }
        if folderMoveInProgress() { return L("È in corso lo spostamento delle cartelle: aggiorna quando è finito.") }
        if FileManager.default.fileExists(atPath: Paths.data(".modifiche_non_salvate").path) {
            return L("Nelle Impostazioni ci sono modifiche non salvate: salvale o annullale, poi aggiorna.")
        }
        return nil
    }

    func start() {
        guard let rel = available, !busy, blocked == nil else { return }
        let fm = FileManager.default
        try? fm.removeItem(at: folder)
        do { try fm.createDirectory(at: folder, withIntermediateDirectories: true, attributes: [.posixPermissions: 0o700]) }
        catch { phase = .failed(error.localizedDescription); return }
        try? fm.removeItem(at: UpdateState.url)
        if let free = (try? folder.resourceValues(forKeys: [.volumeAvailableCapacityForImportantUsageKey]))?.volumeAvailableCapacityForImportantUsage,
           free < Int64(rel.size) * 6 {
            phase = .failed(L("Non c'è abbastanza spazio libero sul disco per scaricare e installare l'aggiornamento.")); return
        }
        phase = .downloading(0)
        if rel.package.isFileURL {                                   // solo prove
            DispatchQueue.global(qos: .utility).async {
                let err: String? = { do { try fm.copyItem(at: rel.package, to: self.packageFile); return nil } catch { return error.localizedDescription } }()
                DispatchQueue.main.async { if let err { self.phase = .failed(err) } else { self.verify(rel) } }
            }
            return
        }
        let s = URLSession(configuration: .ephemeral, delegate: self, delegateQueue: .main)
        session = s
        var r = URLRequest(url: rel.package); r.setValue("SentiaVMS", forHTTPHeaderField: "User-Agent")
        task = s.downloadTask(with: r)
        task?.resume()
    }

    func cancel() {
        guard case .downloading = phase else { return }
        task?.cancel(); task = nil
        session?.invalidateAndCancel(); session = nil
        try? FileManager.default.removeItem(at: folder)
        phase = .idle
    }

    func urlSession(_ s: URLSession, downloadTask: URLSessionDownloadTask, didWriteData n: Int64, totalBytesWritten done: Int64,
                    totalBytesExpectedToWrite total: Int64) {
        guard case .downloading = phase else { return }
        let all = total > 0 ? total : Int64(available?.size ?? 0)
        phase = .downloading(all > 0 ? min(1, Double(done) / Double(all)) : 0)
    }

    func urlSession(_ s: URLSession, downloadTask: URLSessionDownloadTask, didFinishDownloadingTo location: URL) {
        guard case .downloading = phase, let rel = available else { return }
        let code = (downloadTask.response as? HTTPURLResponse)?.statusCode ?? 0
        do {
            guard code == 200 else { throw NSError(domain: "aggiornamento", code: code, userInfo: [NSLocalizedDescriptionKey: "HTTP \(code)"]) }
            try? FileManager.default.removeItem(at: packageFile)
            try FileManager.default.moveItem(at: location, to: packageFile)
            verify(rel)
        } catch { phase = .failed(L("Download non riuscito: %@", error.localizedDescription)) }
    }

    func urlSession(_ s: URLSession, task t: URLSessionTask, didCompleteWithError error: Error?) {
        s.finishTasksAndInvalidate()
        guard let error, case .downloading = phase, (error as NSError).code != NSURLErrorCancelled else { return }
        phase = .failed(L("Download non riuscito: %@", error.localizedDescription))
    }

    private func verify(_ rel: ReleaseInfo) {
        phase = .verifying
        let file = packageFile
        DispatchQueue.global(qos: .utility).async {
            let sum = fileSHA256(file)
            DispatchQueue.main.async {
                guard sum == rel.sha256 else {
                    try? FileManager.default.removeItem(at: self.folder)
                    self.phase = .failed(L("Il pacchetto scaricato non corrisponde a quello pubblicato: non lo installo. Riprova più tardi."))
                    return
                }
                self.hand(rel)
            }
        }
    }

    // ---- passaggio allo script

    /// Scrive lo script fuori dall'app e lo avvia in una sessione sua (sopravvive alla chiusura dell'app).
    private func hand(_ rel: ReleaseInfo) {
        let script = folder.appendingPathComponent("aggiorna.sh")
        let logFile = folder.appendingPathComponent("aggiorna.log")
        do {
            try updaterScript.write(to: script, atomically: true, encoding: .utf8)
            try FileManager.default.setAttributes([.posixPermissions: 0o700], ofItemAtPath: script.path)
        } catch { phase = .failed(error.localizedDescription); return }
        var env = ["PATH": "/usr/bin:/bin:/usr/sbin:/sbin", "HOME": NSHomeDirectory(),
                   "AGG_APP": Bundle.main.bundleURL.path, "AGG_DATI": Paths.data.path, "AGG_DMG": packageFile.path,
                   "AGG_DA": current, "AGG_A": rel.version, "AGG_PID": "\(getpid())", "AGG_PORTA": "\(detectionPort)",
                   "AGG_SERVIZIO": label, "AGG_ACCESSO": trayLabel, "AGG_AGENTE": Launchd.loginAgent.path,
                   "AGG_STATO": UpdateState.url.path, "AGG_IDENTITA": Bundle.main.bundleIdentifier ?? "local.sentiavms.app"]
        for k in ["SENTIAVMS_PROVA_AVVIO", "TMPDIR"] {
            if let v = ProcessInfo.processInfo.environment[k] { env[k] = v }
        }
        if !Launchd.mayChange || Launchd.fakeDir != nil { env["AGG_SENZA_LAUNCHD"] = "1" }
        var attr: posix_spawnattr_t?
        posix_spawnattr_init(&attr)
        posix_spawnattr_setflags(&attr, Int16(POSIX_SPAWN_SETSID))
        var fa: posix_spawn_file_actions_t?
        posix_spawn_file_actions_init(&fa)
        posix_spawn_file_actions_addopen(&fa, 0, "/dev/null", O_RDONLY, 0)
        posix_spawn_file_actions_addopen(&fa, 1, logFile.path, O_WRONLY | O_CREAT | O_APPEND, 0o600)
        posix_spawn_file_actions_adddup2(&fa, 1, 2)
        let argv: [UnsafeMutablePointer<CChar>?] = [strdup("/bin/bash"), strdup(script.path), nil]
        let envp: [UnsafeMutablePointer<CChar>?] = env.map { strdup("\($0.key)=\($0.value)") } + [nil]
        var pid: pid_t = 0
        let rc = posix_spawn(&pid, "/bin/bash", &fa, &attr, argv, envp)
        posix_spawn_file_actions_destroy(&fa); posix_spawnattr_destroy(&attr)
        for p in argv + envp { free(p) }
        guard rc == 0 else { phase = .failed(String(cString: strerror(rc))); return }
        phase = .waiting("")
        stateTimer?.invalidate()
        stateTimer = Timer.scheduledTimer(withTimeInterval: 1, repeats: true) { [weak self] _ in self?.readState() }
    }

    private func readState() {
        guard case .waiting = phase, let s = UpdateState.read() else { return }
        if s.stato == "fallito" {
            stateTimer?.invalidate(); stateTimer = nil
            try? FileManager.default.removeItem(at: UpdateState.url)
            try? FileManager.default.removeItem(at: folder)
            phase = .failed(updateFailureText(s.messaggio))
        } else if s.stato == "attesa" {
            phase = .waiting(s.messaggio)
        }
    }
}

/// Motivo dell'errore scritto dallo script (una parola) in parole per l'utente.
func updateFailureText(_ code: String) -> String {
    switch code {
    case "pacchetto": return L("Il pacchetto scaricato non è valido: non l'ho installato.")
    case "copia": return L("Non sono riuscito a sostituire l'app: è rimasta la versione di prima.")
    case "permesso": return L("macOS non ha permesso di sostituire l'app: è rimasta la versione di prima. Scarica la nuova versione dalla pagina del progetto.")
    default: return L("Aggiornamento non riuscito: è rimasta la versione di prima.")
    }
}

// ---------------------------------------------------------------- finestra

struct UpdateView: View {
    @ObservedObject var model: UpdateModel
    let surveillanceOn: () -> Bool
    let close: () -> Void
    @State private var confirm = false

    private var status: String {
        switch model.phase {
        case .checking: return L("Controllo in corso…")
        case .downloading(let p): return L("Scarico l'aggiornamento… %lld%%", Int(p * 100))
        case .verifying: return L("Controllo il pacchetto scaricato…")
        case .waiting(let what):
            return what.isEmpty ? L("Installo l'aggiornamento: SentiaVMS si chiude e si riapre da sola fra poco.")
                                : L("Aspetto che finisca il lavoro in corso (%@), poi SentiaVMS si chiude e si riapre da sola.", what)
        default: return ""
        }
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 14) {
            HStack(spacing: 12) {
                Image(nsImage: makeAppIcon(64)).resizable().frame(width: 52, height: 52)
                VStack(alignment: .leading, spacing: 3) {
                    if let r = model.available {
                        Text("È disponibile SentiaVMS \(r.version)").font(.title3.weight(.semibold))
                        Text("Sul tuo Mac c'è la versione \(model.current).").foregroundStyle(.secondary)
                    } else {
                        Text("SentiaVMS \(model.current)").font(.title3.weight(.semibold))
                        Text(model.checkFailed ? L("Non riesco a controllare se ci sono aggiornamenti: riprova più tardi.")
                             : model.checkedAt == nil ? L("Non ho ancora controllato se ci sono aggiornamenti.")
                             : L("È la versione più recente.")).foregroundStyle(.secondary)
                    }
                }
            }
            if let r = model.available {
                if !r.highlights.isEmpty {
                    VStack(alignment: .leading, spacing: 6) {
                        Text("Cosa c'è di nuovo").font(.headline)
                        ForEach(Array(r.highlights.enumerated()), id: \.offset) { _, line in
                            HStack(alignment: .firstTextBaseline, spacing: 6) {
                                Text(verbatim: "•").foregroundStyle(.secondary)
                                Text(verbatim: line).fixedSize(horizontal: false, vertical: true)
                            }
                        }
                    }
                }
                Text("Impostazioni, registrazioni, archivi e modelli restano come sono. L'aggiornamento dura circa un minuto: in quel tempo la sorveglianza si ferma, poi riparte tutto com'era.")
                    .font(.callout).foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true)
            }
            if case .failed(let why) = model.phase {
                Label(why, systemImage: "exclamationmark.triangle.fill").foregroundStyle(.orange).fixedSize(horizontal: false, vertical: true)
            } else if let b = model.blocked, model.available != nil, !model.busy {
                Label(b, systemImage: "info.circle").foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true)
            }
            if model.busy {
                HStack(spacing: 10) {
                    if case .downloading(let p) = model.phase { ProgressView(value: p).frame(width: 160) } else { ProgressView().controlSize(.small) }
                    Text(status).fixedSize(horizontal: false, vertical: true)
                }
            }
            HStack {
                if let page = model.available?.page {
                    Button("Note complete…") { NSWorkspace.shared.open(page) }.disabled(model.installing)
                }
                Spacer()
                if case .downloading = model.phase {
                    Button("Annulla") { model.cancel() }
                } else if model.available != nil {
                    Button("Più tardi") { close() }.disabled(model.busy)
                    Button("Aggiorna ora") { confirm = true }
                        .keyboardShortcut(.defaultAction).disabled(model.busy || model.blocked != nil)
                } else {
                    Button("Controlla ora") { model.check(manual: true) }.disabled(model.busy || !model.canCheck)
                    Button("Chiudi") { close() }.keyboardShortcut(.defaultAction)
                }
            }
        }
        .padding(20)
        .frame(width: 500)
        .alert(surveillanceOn() ? L("Aggiornare adesso? La sorveglianza si ferma per circa un minuto")
                                : L("Aggiornare adesso?"), isPresented: $confirm) {
            Button("Aggiorna ora") { model.start() }
            Button("Annulla", role: .cancel) { }
        } message: {
            Text(surveillanceOn()
                 ? L("Durante l'aggiornamento le telecamere non vengono analizzate e non partono avvisi. Se c'è un evento in corso aspetto che finisca; poi SentiaVMS si chiude, si aggiorna e si riapre da sola, con accese le stesse cose di adesso.")
                 : L("SentiaVMS si chiude, si aggiorna e si riapre da sola, con accese le stesse cose di adesso."))
        }
    }
}

final class UpdateController: NSObject, NSWindowDelegate {
    let model = UpdateModel()
    var window: NSWindow?
    var surveillanceOn: () -> Bool = { false }
    private var timer: Timer?

    /// Avvio dell'app: esito dell'ultimo aggiornamento, primo controllo e poi uno ogni ora.
    func begin(onChange: @escaping () -> Void) {
        model.onChange = onChange
        showOutcome()
        DispatchQueue.main.asyncAfter(deadline: .now() + 8) { [weak self] in self?.periodic() }
        timer = Timer.scheduledTimer(withTimeInterval: 3600, repeats: true) { [weak self] _ in self?.periodic() }
    }

    private func periodic() {
        guard appSetting(.updates, readConfigRoot()) else { return }
        model.check()
    }

    func show() {
        if window == nil {
            let w = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 500, height: 300), styleMask: [.titled, .closable],
                             backing: .buffered, defer: false)
            w.title = L("Aggiornamenti")
            w.isReleasedWhenClosed = false
            w.delegate = self
            w.contentViewController = NSHostingController(rootView: UpdateView(model: model, surveillanceOn: { [weak self] in self?.surveillanceOn() ?? false }) { [weak self] in self?.window?.close() })
            w.center()
            window = w
        }
        NSApp.setActivationPolicy(.regular)
        window?.makeKeyAndOrderFront(nil)
        NSApp.activate(ignoringOtherApps: true)
        if model.available == nil, model.checkedAt.map({ Date().timeIntervalSince($0) > 60 }) ?? true { model.check(manual: true) }
    }

    func windowShouldClose(_ sender: NSWindow) -> Bool { !model.installing }
    func windowWillClose(_ n: Notification) { updateActivationPolicy(closing: n.object as? NSWindow) }

    /// Alla riapertura dopo un aggiornamento: messaggio breve che sparisce da solo.
    private func showOutcome() {
        guard let s = UpdateState.read() else {
            try? FileManager.default.removeItem(at: Paths.data(updaterFolder))      // niente in corso: nessun resto sul disco
            return
        }
        if s.stato == "installato" && s.a == model.current {
            showToast(L("SentiaVMS aggiornata alla versione %@", s.a), symbol: "checkmark.circle.fill", color: .systemGreen, seconds: 5)
        } else if s.stato == "fallito" {
            showToast(updateFailureText(s.messaggio), symbol: "exclamationmark.triangle.fill", color: .systemOrange, seconds: 10)
        } else {
            // script ancora al lavoro: non si tocca; rimasto da un aggiornamento interrotto (oltre 20 minuti): si pulisce
            let age = (try? UpdateState.url.resourceValues(forKeys: [.contentModificationDateKey]))?.contentModificationDate
                .map { Date().timeIntervalSince($0) } ?? .infinity
            if age < 1200 { return }
        }
        try? FileManager.default.removeItem(at: UpdateState.url)
        try? FileManager.default.removeItem(at: Paths.data(updaterFolder))
    }
}

// ---------------------------------------------------------------- messaggio che sparisce da solo

private var toastPanel: NSPanel?

/// Riquadro in alto a destra sotto la barra dei menu: compare, resta qualche secondo e sparisce. Non prende il fuoco.
func showToast(_ text: String, symbol: String, color: NSColor, seconds: Double) {
    toastPanel?.close()
    // dimensioni calcolate dal testo (una finestra senza bordo non si adatta da sola al contenuto)
    let font = NSFont.systemFont(ofSize: NSFont.systemFontSize, weight: .medium)
    let box = (text as NSString).boundingRect(with: NSSize(width: 320, height: 400), options: [.usesLineFragmentOrigin, .usesFontLeading],
                                              attributes: [.font: font])
    let size = NSSize(width: ceil(box.width) + 74, height: max(26, ceil(box.height)) + 26)
    let view = NSHostingView(rootView:
        HStack(spacing: 10) {
            Image(systemName: symbol).font(.title2).foregroundStyle(Color(nsColor: color)).frame(width: 28)
            Text(verbatim: text).font(Font(font)).frame(width: ceil(box.width) + 2, alignment: .leading)
        }
        .frame(width: size.width, height: size.height)
        .background(.regularMaterial, in: RoundedRectangle(cornerRadius: 14))
        .overlay(RoundedRectangle(cornerRadius: 14).strokeBorder(.separator)))
    view.frame = NSRect(origin: .zero, size: size)
    let p = NSPanel(contentRect: NSRect(origin: .zero, size: size), styleMask: [.borderless, .nonactivatingPanel], backing: .buffered, defer: false)
    p.isOpaque = false; p.backgroundColor = .clear; p.hasShadow = true
    p.level = .statusBar; p.ignoresMouseEvents = true; p.isReleasedWhenClosed = false
    p.collectionBehavior = [.canJoinAllSpaces, .transient]
    p.contentView = view
    p.setContentSize(size)
    if let f = (NSScreen.main ?? NSScreen.screens.first)?.visibleFrame {
        p.setFrameOrigin(NSPoint(x: f.maxX - size.width - 16, y: f.maxY - size.height - 12))
    }
    p.alphaValue = 0
    p.orderFrontRegardless()
    toastPanel = p
    NSAnimationContext.runAnimationGroup { $0.duration = 0.25; p.animator().alphaValue = 1 }
    DispatchQueue.main.asyncAfter(deadline: .now() + seconds) {
        guard toastPanel === p else { return }
        NSAnimationContext.runAnimationGroup({ $0.duration = 0.6; p.animator().alphaValue = 0 }) {
            p.close(); if toastPanel === p { toastPanel = nil }
        }
    }
}

// ---------------------------------------------------------------- script che sostituisce l'app

/// Gira fuori dall'app (bash di macOS, niente Python: quello dell'app viene sostituito). Scrive la fase in
/// <dati>/.aggiornamento.json: attesa (con cio' che e' in corso) -> installazione -> installato | fallito (motivo).
let updaterScript = #"""
#!/bin/bash
# Scritto da SentiaVMS (tray/Updates.swift): sostituisce l'app con la versione scaricata e la riapre.
set -u
APP="$AGG_APP"; DATI="$AGG_DATI"; DMG="$AGG_DMG"; UIDN=$(id -u)
QUI="$(cd "$(dirname "$0")" && pwd)"; PREC="$QUI/precedente/$(basename "$APP")"; DISCO="$QUI/disco"
lc() { if [ -n "${AGG_SENZA_LAUNCHD:-}" ]; then return 1; fi; /bin/launchctl "$@"; }   # prove: launchd non si tocca
dice() { printf '%s %s\n' "$(date '+%H:%M:%S')" "$*"; }
stato() {   # stato, messaggio
    /usr/bin/osascript -l JavaScript -e 'function run(a){return JSON.stringify({stato:a[0],messaggio:a[1],da:a[2],a:a[3]})}' \
        "$1" "${2:-}" "$AGG_DA" "$AGG_A" > "$AGG_STATO.tmp" 2>/dev/null && chmod 600 "$AGG_STATO.tmp" && mv -f "$AGG_STATO.tmp" "$AGG_STATO"
}
smonta() { /usr/bin/hdiutil detach -quiet "$DISCO" 2>/dev/null || /usr/bin/hdiutil detach -quiet -force "$DISCO" 2>/dev/null; rmdir "$DISCO" 2>/dev/null; }
fallito() { dice "FALLITO: $1"; smonta; stato fallito "$1"; rm -f "$DMG"; exit 1; }
ferma_lavoro() { lc bootout "gui/$UIDN/$1" 2>/dev/null; for _ in $(seq 1 70); do lc print "gui/$UIDN/$1" >/dev/null 2>&1 || return 0; sleep 0.5; done; }
avvia() {
    if [ -n "${SENTIAVMS_PROVA_AVVIO:-}" ]; then /bin/bash -c "$SENTIAVMS_PROVA_AVVIO"; return; fi
    if [ -f "$AGG_AGENTE" ] && lc bootstrap "gui/$UIDN" "$AGG_AGENTE" 2>/dev/null; then dice "riaperta dall'avvio all'accesso"; else /usr/bin/open -g "$APP"; dice "riaperta"; fi
}

dice "aggiornamento $AGG_DA -> $AGG_A"
mkdir -p "$DISCO"
/usr/bin/hdiutil attach -quiet -nobrowse -noautoopen -readonly -mountpoint "$DISCO" "$DMG" || fallito pacchetto
NUOVA="$DISCO/$(basename "$APP")"
/usr/bin/codesign --verify --deep --strict "$NUOVA" 2>/dev/null || fallito pacchetto
[ "$(/usr/libexec/PlistBuddy -c 'Print :CFBundleIdentifier' "$NUOVA/Contents/Info.plist" 2>/dev/null)" = "$AGG_IDENTITA" ] || fallito pacchetto
[ "$(/usr/libexec/PlistBuddy -c 'Print :CFBundleShortVersionString' "$NUOVA/Contents/Info.plist" 2>/dev/null)" = "$AGG_A" ] || fallito pacchetto

# il lavoro in corso finisce prima (al massimo 10 minuti): eventi aperti e cio' che il programma dice «occupato»
fine=$(( $(date +%s) + 600 )); calma=0; muto=0
while [ $calma -lt 3 ] && [ "$(date +%s)" -lt $fine ]; do
    r=$(/usr/bin/curl -s -m 3 "http://127.0.0.1:$AGG_PORTA/carico" 2>/dev/null)
    if [ -z "$r" ]; then muto=$((muto + 1)); [ $muto -ge 3 ] && break; sleep 1; continue; fi
    muto=0
    b=$(/usr/bin/osascript -l JavaScript -e 'function run(a){var d=JSON.parse(a[0]),i=d.interventi||[];return (d.eventi_aperti||[]).concat((d.occupato||[]).filter(function(x){return i.indexOf(x)<0})).join(", ")}' "$r" 2>/dev/null)
    [ -e "$DATI/.spostamento_in_corso" ] && b="${b:+$b, }spostamento delle cartelle"
    if [ -n "$b" ]; then calma=0; stato attesa "$b"; sleep 3; else calma=$((calma + 1)); sleep 1; fi
done
stato installazione ""

dice "chiudo app e sorveglianza"
ferma_lavoro "$AGG_ACCESSO"
kill -TERM "$AGG_PID" 2>/dev/null
for _ in $(seq 1 40); do kill -0 "$AGG_PID" 2>/dev/null || break; sleep 0.25; done
kill -KILL "$AGG_PID" 2>/dev/null
ferma_lavoro "$AGG_SERVIZIO"

rm -rf "$QUI/precedente"; mkdir -p "$QUI/precedente"
if ! mv "$APP" "$PREC" 2>/dev/null; then dice "non posso spostare l'app"; smonta; stato fallito permesso; rm -f "$DMG"; avvia; exit 1; fi
if /usr/bin/ditto "$NUOVA" "$APP" 2>/dev/null && /usr/bin/codesign --verify --deep --strict "$APP" 2>/dev/null; then
    /usr/bin/xattr -dr com.apple.quarantine "$APP" 2>/dev/null
    touch "$APP"
    [ -n "${AGG_SENZA_LAUNCHD:-}" ] || /System/Library/Frameworks/CoreServices.framework/Frameworks/LaunchServices.framework/Support/lsregister -f "$APP" >/dev/null 2>&1
    smonta; stato installato ""; dice "installata"
    avvia
    # la versione di prima si cancella solo quando la nuova e' davvero partita (un minuto di tempo)
    su=""; [ -n "${SENTIAVMS_PROVA_AVVIO:-}" ] && su=1
    for _ in $(seq 1 60); do [ -n "$su" ] && break; /usr/bin/pgrep -f "$APP/Contents/MacOS/" >/dev/null 2>&1 && su=1 || sleep 1; done
    if [ -z "$su" ]; then
        dice "la nuova versione non parte: rimetto quella di prima"
        lc bootout "gui/$UIDN/$AGG_ACCESSO" 2>/dev/null
        rm -rf "$APP"; mv "$PREC" "$APP"; stato fallito avvio; rm -f "$DMG"
        avvia
        exit 1
    fi
    rm -rf "$QUI/precedente" "$DMG"; dice "pulizia fatta"
else
    dice "copia non riuscita: rimetto la versione di prima"
    rm -rf "$APP"; mv "$PREC" "$APP"
    smonta; stato fallito copia; rm -f "$DMG"
    avvia
    exit 1
fi
"""#
