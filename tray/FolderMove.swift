import AppKit
import SwiftUI

// Cartella delle registrazioni e cartella dell'analisi (2/12, docs/APP_NATIVA.md «Cambio di cartella: i dati si
// spostano»). Il cambio di una delle due non e' un valore da salvare come gli altri: al «Salva» l'app controlla la
// cartella nuova (sposta_cartelle.py --controlla) e poi lancia lo spostamento in sottofondo; e' lo script a scrivere la
// cartella nuova nel config, quando i dati sono arrivati e verificati. Nessuna domanda (l'autore: trasparente).
//
// La cartella scelta e non ancora salvata sta in SettingsModel.pendingFolders, mai nell'albero del config: cosi' dopo il
// «Salva» non resta una modifica in sospeso e la finestra si rilegge da sola quando lo script cambia il file.

// ---------------------------------------------------------------- percorsi (stesse regole di percorsi.py)

/// Archivio dell'analisi (FORENSE): «cartella_analisi» se scelta a parte, altrimenti <registrazioni>/FORENSE
/// (come percorsi.analisi). Letto dal file a ogni chiamata.
func analysisRoot() -> URL {
    if let data = try? Data(contentsOf: Paths.data("config.json")),
       let obj = try? JSONSerialization.jsonObject(with: data) as? [String: Any],
       let dir = obj["cartella_analisi"] as? String, !dir.isEmpty {
        return URL(fileURLWithPath: (dir as NSString).expandingTildeInPath)
    }
    return recordingsRoot().appendingPathComponent("FORENSE")
}

/// Percorso completo e normalizzato (~ espansa, senza «/» finale): per confrontare le cartelle.
func folderPath(_ s: String) -> String {
    URL(fileURLWithPath: (s as NSString).expandingTildeInPath).standardizedFileURL.path
}

/// Disco (volume) di una cartella, anche se non esiste ancora: si guarda la cartella sopra piu' vicina che c'e'.
func volumeID(_ u: URL) -> NSObject? {
    var p = u.standardizedFileURL
    while !FileManager.default.fileExists(atPath: p.path) && p.path != "/" { p = p.deletingLastPathComponent() }
    return (try? p.resourceValues(forKeys: [.volumeIdentifierKey]))?.volumeIdentifier as? NSObject
}

/// Cartelle scritte nell'albero delle impostazioni: registrazioni (sempre) e analisi (nil = dentro le registrazioni).
func configuredFolders(_ root: JNode) -> (recordings: String, analysis: String?) {
    let r = [root.child("cartella_registrazioni")?.text, root.child("output_dir")?.text]
        .compactMap { $0 }.first { !$0.isEmpty } ?? Paths.defaultRecordings.path
    let a = root.child("cartella_analisi")?.text
    return (folderPath(r), (a?.isEmpty ?? true) ? nil : folderPath(a!))
}

// ---------------------------------------------------------------- spostamento in corso (uno alla volta)

/// Unico per l'app: lo spostamento continua anche chiudendo le Impostazioni (e la riga si ritrova riaprendole).
/// L'uscita dello script va in un file dei dati e si legge ogni secondo: se l'app si chiude a meta', lo script non
/// perde l'uscita e finisce il lavoro.
final class FolderMover: ObservableObject {
    static let shared = FolderMover()
    static let script = "sposta_cartelle.py"

    /// cartella in lavorazione: "registrazioni" / "analisi" (nil = nessuna)
    @Published private(set) var kind: String?
    @Published private(set) var destination = ""
    @Published private(set) var text = ""
    /// in attesa dopo quella in corso (si e' cambiata anche l'altra cartella)
    @Published private(set) var queued: [(kind: String, path: String)] = []
    /// ultimo errore, per cartella: si mostra una volta sotto la voce finche' non lo si chiude
    @Published var errors: [String: String] = [:]
    /// fine dell'ultimo spostamento riuscito (la finestra lo dice rileggendo le impostazioni)
    private(set) var finishedAt: Date?

    private var process: Process?
    private var timer: Timer?
    private var adopted = false            // spostamento partito da un'altra istanza dell'app (prima di un riavvio)
    private var log: URL { Paths.data(".spostamento.log") }
    private var mark: URL { Paths.data(".spostamento_in_corso") }

    var busy: Bool { kind != nil }

    private init() { adoptRunning() }

    /// Spostamenti da fare dopo un «Salva» (analisi prima: poi le registrazioni non devono portarsi dietro l'archivio).
    func request(_ moves: [(kind: String, path: String)]) {
        for m in moves.sorted(by: { $0.kind == "analisi" && $1.kind != "analisi" }) {
            errors[m.kind] = nil
            queued.removeAll { $0.kind == m.kind }
            if kind == m.kind && destination == m.path { continue }
            queued.append(m)
        }
        next()
    }

    func dismissError(_ k: String) { errors[k] = nil }

    private func next() {
        guard kind == nil, !queued.isEmpty else { return }
        let m = queued.removeFirst()
        kind = m.kind; destination = m.path; text = L("Controllo la cartella nuova…")
        // 1. controllo (spazio, scrittura, cartelle annidate): niente si tocca se non va
        runAppScript(Self.script, ["--" + m.kind, m.path, "--controlla"]) { [weak self] obj in
            guard let self else { return }
            let o = obj as? [String: Any]
            if o?["ok"] as? Bool == true {
                self.start(m.kind, m.path)
            } else {
                let why = (o?["errore"] as? String).map { L("Spostamento non fatto: %@. La cartella resta quella di prima.", $0) }
                    ?? (scriptErrorText(Self.script) ?? L("Spostamento non fatto: il controllo della cartella nuova non è riuscito."))
                    + " " + L("La cartella resta quella di prima.")
                self.finish(error: why)
            }
        }
    }

    /// 2. spostamento vero: lo script scrive la cartella nuova nel config da solo, a dati arrivati e verificati.
    private func start(_ k: String, _ path: String) {
        let fm = FileManager.default
        try? fm.removeItem(at: log)
        fm.createFile(atPath: log.path, contents: Data(), attributes: [.posixPermissions: 0o600])
        guard let h = try? FileHandle(forWritingTo: log) else {
            finish(error: L("Spostamento non avviato: non riesco a scrivere nella cartella dei dati dell'app."))
            return
        }
        let p = Process()
        p.executableURL = Paths.python
        p.arguments = ["-I", Paths.script(Self.script).path, "--" + k, path]
        p.standardOutput = h; p.standardError = h
        p.standardInput = FileHandle.nullDevice
        p.terminationHandler = { [weak self] _ in
            try? h.close()
            DispatchQueue.main.async { self?.ended() }
        }
        do { try p.run() } catch {
            try? h.close()
            finish(error: L("Spostamento non avviato: il programma non è installato del tutto (va reinstallato). Dettagli: %@", error.localizedDescription))
            return
        }
        process = p
        text = L("Inizio…")
        startTimer()
    }

    private func startTimer() {
        timer?.invalidate()
        timer = Timer.scheduledTimer(withTimeInterval: 1, repeats: true) { [weak self] _ in self?.poll() }
    }

    /// Ultima fase scritta dallo script; uno spostamento ripreso dopo un riavvio dell'app finisce quando sparisce il segno.
    private func poll() {
        let lines = logLines()
        if let t = lines.compactMap({ $0["testo"] as? String }).last { text = t.prefix(1).uppercased() + t.dropFirst() }
        if adopted && !FileManager.default.fileExists(atPath: mark.path) { ended() }
    }

    private func logLines() -> [[String: Any]] {
        guard let s = try? String(contentsOf: log, encoding: .utf8) else { return [] }
        return s.split(separator: "\n").compactMap { l in
            guard l.hasPrefix("{") else { return nil }
            return (try? JSONSerialization.jsonObject(with: Data(l.utf8))) as? [String: Any]
        }
    }

    private func ended() {
        guard kind != nil else { return }
        timer?.invalidate(); timer = nil
        process = nil; adopted = false
        let lines = logLines()
        if let r = lines.last(where: { $0["ok"] != nil }), r["ok"] as? Bool == true {
            finishedAt = Date()
            finish(error: nil)
        } else {
            let r = lines.last(where: { $0["ok"] != nil })
            var why = (r?["errore"] as? String) ?? lastErrorLine() ?? L("lo spostamento si è interrotto")
            if why.hasSuffix(".") { why.removeLast() }
            let same = r?["cartella_invariata"] as? Bool ?? true
            finish(error: L("Spostamento non riuscito: %@.", why) + " " + (same ? L("La cartella resta quella di prima, con tutti i dati.")
                : L("La cartella nuova è già in uso: controlla la cartella di prima prima di cancellarla.")))
        }
    }

    /// Ultima riga non JSON del file (errore di Python), senza percorsi lunghi.
    private func lastErrorLine() -> String? {
        guard let s = try? String(contentsOf: log, encoding: .utf8) else { return nil }
        return s.split(separator: "\n").map(String.init).last { !$0.hasPrefix("{") && !$0.trimmingCharacters(in: .whitespaces).isEmpty }
    }

    private func finish(error: String?) {
        if let k = kind, let error { errors[k] = error }
        kind = nil; destination = ""; text = ""
        next()
    }

    /// App riaperta durante uno spostamento: si riprende la riga dal segno dello script e dal suo file.
    private func adoptRunning() {
        guard let d = try? Data(contentsOf: mark),
              let o = try? JSONSerialization.jsonObject(with: d) as? [String: Any],
              let k = o["tipo"] as? String, let to = o["verso"] as? String else { return }
        let pg = Process()
        pg.executableURL = URL(fileURLWithPath: "/usr/bin/pgrep")
        pg.arguments = ["-f", Self.script + " --" + k]
        pg.standardOutput = FileHandle.nullDevice; pg.standardError = FileHandle.nullDevice
        guard (try? pg.run()) != nil else { return }
        pg.waitUntilExit()
        guard pg.terminationStatus == 0 else { return }          // segno rimasto da uno script fermato a forza
        kind = k; destination = to; text = L("Spostamento in corso"); adopted = true
        startTimer()
    }
}

// ---------------------------------------------------------------- voce della cartella (Generale)

/// «Cartella delle registrazioni» / «Cartella dell'analisi»: Scegli…, Finder, spazio libero e, durante uno
/// spostamento, la riga discreta «Spostamento in corso…».
struct FolderField: View {
    let kind: String                      // "registrazioni" / "analisi"
    @EnvironmentObject var model: SettingsModel
    @ObservedObject var mover = FolderMover.shared

    var title: String { kind == "analisi" ? L("Cartella dell'analisi") : L("Cartella delle registrazioni") }
    var helpKey: String { kind == "analisi" ? "cartella_analisi" : "cartella_registrazioni" }
    var saved: (recordings: String, analysis: String?) { configuredFolders(model.root) }
    var pending: String? { model.pendingFolders[kind] }
    /// cartella da mostrare: quella scelta e non salvata, se c'e', altrimenti quella in uso
    var shown: String {
        if let pending { return pending }
        return kind == "analisi" ? (saved.analysis ?? saved.recordings + "/FORENSE") : saved.recordings
    }
    /// archivio dentro le registrazioni (nessuna cartella scelta a parte)
    var inside: Bool { kind == "analisi" && pending == nil && saved.analysis == nil }
    var url: URL { URL(fileURLWithPath: shown) }

    var free: String {
        // come «Spazio su disco» e il servizio (statfs): senza lo spazio che macOS potrebbe liberare
        var u = url
        while !FileManager.default.fileExists(atPath: u.path) && u.path != "/" { u = u.deletingLastPathComponent() }
        guard let v = try? u.resourceValues(forKeys: [.volumeAvailableCapacityKey, .volumeLocalizedNameKey]),
              let b = v.volumeAvailableCapacity else { return "" }
        var t = L("%@ liberi su questo disco", ByteCountFormatter.string(fromByteCount: Int64(b), countStyle: .file))
        if kind == "analisi", volumeID(url) != volumeID(URL(fileURLWithPath: model.pendingFolders["registrazioni"] ?? saved.recordings)),
           let n = v.volumeLocalizedName { t += " " + L("(«%@», diverso da quello delle registrazioni)", n) }
        return t + "."
    }
    var crumbs: String {
        let home = FileManager.default.homeDirectoryForCurrentUser.path
        var p = shown
        if p.hasPrefix(home) { p = String(p.dropFirst(home.count)) }
        return p.split(separator: "/").map { $0 == "Desktop" ? L("Scrivania") : String($0) }.joined(separator: " › ")
    }
    /// perche' la cartella ora non si puo' cambiare (nil = si puo')
    var lockReason: String? {
        guard mover.busy || !mover.queued.isEmpty else { return nil }
        return mover.kind == kind ? nil : L("Si può cambiare quando è finito lo spostamento dell'altra cartella.")
    }
    var moving: Bool { mover.kind == kind }
    var waiting: Bool { mover.queued.contains { $0.kind == kind } }

    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            HStack(spacing: 6) { Text(title); InfoButton(text: helpText("", helpKey), title: title) }
            HStack {
                Label(inside ? L("Dentro la cartella delle registrazioni") : (crumbs.isEmpty ? shown : crumbs), systemImage: "folder")
                    .lineLimit(1).truncationMode(.middle)
                    .help(shown)
                Spacer()
                Button("Scegli…") { choose() }.disabled(mover.busy || !mover.queued.isEmpty)
                Button("Mostra nel Finder") { reveal() }
            }
            if kind == "analisi" {
                Text("L'archivio permanente dell'analisi: persone, veicoli, comportamenti e prove tenute. Va bene anche un disco esterno sempre collegato; una cartella di rete no.")
                    .font(.caption).foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true)
            }
            if !free.isEmpty && !moving { Text(free).font(.caption).foregroundStyle(.secondary) }
            if moving {
                HStack(spacing: 6) {
                    ProgressView().controlSize(.small)
                    Text(L("Spostamento in corso verso «%@»… %@", URL(fileURLWithPath: mover.destination).lastPathComponent, mover.text)).font(.caption).foregroundStyle(.secondary)
                        .lineLimit(2).truncationMode(.middle)
                }
                .help(L("Verso %@. La sorveglianza continua; si ferma solo per un momento alla fine.", mover.destination))
            } else if waiting {
                Label("Si sposta appena finisce l'altra cartella.", systemImage: "clock").font(.caption).foregroundStyle(.secondary)
            } else if let r = lockReason {
                Label(r, systemImage: "lock").font(.caption).foregroundStyle(.secondary)
            } else if pending != nil {
                HStack(alignment: .firstTextBaseline) {
                    Label("Quando salvi, i dati si spostano nella cartella nuova. La sorveglianza continua; si ferma solo per un momento alla fine.",
                          systemImage: "arrow.right.circle")
                        .font(.caption).foregroundStyle(warningColor).fixedSize(horizontal: false, vertical: true)
                    Spacer()
                    Button("Annulla la scelta") { model.pendingFolders[kind] = nil }.controlSize(.small)
                }
            }
            if let e = mover.errors[kind] {
                HStack(alignment: .firstTextBaseline) {
                    Label(e, systemImage: "exclamationmark.triangle.fill")
                        .font(.caption).foregroundStyle(warningColor).fixedSize(horizontal: false, vertical: true)
                    Spacer()
                    Button("OK") { mover.dismissError(kind) }.controlSize(.small)
                }
            }
        }
    }

    func reveal() {
        var u = url
        while !FileManager.default.fileExists(atPath: u.path) && u.path != "/" { u = u.deletingLastPathComponent() }
        NSWorkspace.shared.open(u)
    }

    func choose() {
        let p = NSOpenPanel()
        p.canChooseDirectories = true; p.canChooseFiles = false; p.canCreateDirectories = true
        var start = url
        while !FileManager.default.fileExists(atPath: start.path) && start.path != "/" { start = start.deletingLastPathComponent() }
        p.directoryURL = start; p.prompt = L("Scegli")
        p.message = kind == "analisi" ? L("Scegli la cartella per l'archivio dell'analisi") : L("Scegli la cartella per le registrazioni")
        if p.runModal() == .OK, let u = p.url { model.chooseFolder(kind, u.path) }
    }
}


/// Spostamento delle cartelle in corso (segno di sposta_cartelle.py E processo vivo): in quei momenti la sorveglianza
/// la ferma e la riavvia lo script; l'app non deve riavviarla per conto suo (avvio, «Clic qui», cambi dal menu).
func folderMoveInProgress() -> Bool {
    guard FileManager.default.fileExists(atPath: Paths.data(".spostamento_in_corso").path) else { return false }
    let p = Process()
    p.executableURL = URL(fileURLWithPath: "/usr/bin/pgrep")
    p.arguments = ["-f", "sposta_cartelle.py"]
    p.standardOutput = FileHandle.nullDevice
    p.standardError = FileHandle.nullDevice
    do { try p.run() } catch { return false }
    p.waitUntilExit()
    return p.terminationStatus == 0
}
