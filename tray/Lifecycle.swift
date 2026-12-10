// Avvio e chiusura dell'app (fase 4 di docs/APP_NATIVA.md, logica decisa dall'autore il 2/12).
//
//  - L'app gira <=> c'e' l'icona <=> la sorveglianza (servizio local.sentiavms.servizio e bot Telegram) gira; la finestra e'
//    solo l'interfaccia.
//  - All'avvio: servizio non caricato -> launchctl bootstrap dal plist nella cartella dei dati (sviluppo: quello vecchio
//    in CODE); gia' caricato (per esempio dopo un crash dell'interfaccia) -> si tiene, mai kickstart; mentre si sta
//    chiudendo (dopo un bootout) -> si aspetta che esca, poi bootstrap.
//  - «Esci da SentiaVMS…» (icona) e la chiusura della finestra con «Resta attiva in background» spento: conferma, poi
//    finestra e icona spariscono subito; l'app resta invisibile finche' il servizio non ha finito il lavoro in corso
//    (eventi aperti, chiusure, allarme: /carico, al massimo 10 minuti; le automazioni NON si aspettano: tornano allo
//    stato finale all'arresto del servizio), poi bootout (ExitTimeOut 30: l'evento aperto si chiude bene) e uscita con
//    codice 0 (il LaunchAgent dell'accesso, KeepAlive SuccessfulExit falso, non la rilancia).
//  - Riaperta durante quell'attesa (Dock, Finder, Spotlight, LaunchAgent): la stessa istanza annulla l'uscita e si
//    rimostra; la sorveglianza resta quella in funzione (se il bootout era gia' partito, si riaccende appena e' uscita).
//    Un solo processo decide il bootout: nessuna seconda istanza puo' trovarsi a meta'.
//  - Generale › «Apri l'app all'accesso al Mac»: ~/Library/LaunchAgents/local.sentiavms.accesso.plist presente o no. Solo il
//    file: mai bootstrap/bootout di quell'agente dall'app (bootout ucciderebbe l'app stessa, bootstrap con RunAtLoad ne
//    lancerebbe una seconda). Vale dal prossimo accesso.
//
// Prove senza toccare launchd vero (mai sui job reali):
//  SENTIAVMS_PROVA_LAUNCHD=<cartella>  launchctl finto: ogni comando scritto in <cartella>/launchctl.log, stato del
//                                   servizio = file <cartella>/caricato; LaunchAgents = <cartella>/LaunchAgents;
//                                   passi dell'avvio e della chiusura sullo standard output
//  SENTIAVMS_PROVA_CARICO=<file>       /carico letto da questo file JSON (assente = il servizio non risponde)
//  SENTIAVMS_PROVA_CONFERMA=si|no      risposta automatica alle conferme di uscita (solo con launchctl finto)
//  SENTIAVMS_PROVA_USCITA_LENTA=<s>    il servizio finto resta «SIGTERMed» per <s> secondi dopo il bootout
// Senza launchctl finto, un avvio con opzioni («--…», per esempio --cartella-dati) o con SENTIAVMS_DATI non cambia niente
// in launchd ne' in LaunchAgents: solo letture.
import AppKit
import SwiftUI

let trayLabel = "local.sentiavms.accesso"

enum Launchd {
    static let fakeDir: URL? = ProcessInfo.processInfo.environment["SENTIAVMS_PROVA_LAUNCHD"].flatMap {
        $0.isEmpty ? nil : URL(fileURLWithPath: $0, isDirectory: true)
    }
    /// Comandi che cambiano launchd e il file dell'agente: veri solo nell'uso normale (nessuna opzione, nessuna
    /// cartella dei dati di prova in SENTIAVMS_DATI), finti nelle prove.
    static let mayChange: Bool = fakeDir != nil
        || (!CommandLine.arguments.dropFirst().contains { $0.hasPrefix("--") }
            && (ProcessInfo.processInfo.environment["SENTIAVMS_DATI"] ?? "").isEmpty)
    /// Cartella degli agenti dell'accesso.
    static var agentsDir: URL {
        fakeDir?.appendingPathComponent("LaunchAgents", isDirectory: true)
            ?? FileManager.default.homeDirectoryForCurrentUser.appendingPathComponent("Library/LaunchAgents", isDirectory: true)
    }
    static var loginAgent: URL { agentsDir.appendingPathComponent("\(trayLabel).plist") }

    private static let lock = NSLock()

    /// launchctl finto: registra il comando e risponde dallo stato nella cartella di prova.
    static func fake(_ args: [String], _ dir: URL) -> (Int32, String) {
        lock.lock(); defer { lock.unlock() }
        let fm = FileManager.default
        try? fm.createDirectory(at: dir, withIntermediateDirectories: true)
        let log = dir.appendingPathComponent("launchctl.log")
        let f = DateFormatter(); f.dateFormat = "HH:mm:ss.SSS"
        let line = f.string(from: Date()) + " launchctl " + args.joined(separator: " ") + "\n"
        if let h = try? FileHandle(forWritingTo: log) { h.seekToEndOfFile(); h.write(Data(line.utf8)); try? h.close() }
        else { try? line.write(to: log, atomically: false, encoding: .utf8) }
        let state = dir.appendingPathComponent("caricato")
        // SENTIAVMS_PROVA_USCITA_LENTA=<s>: dopo il bootout il servizio resta «SIGTERMed» per <s> secondi (ExitTimeOut)
        let closing = dir.appendingPathComponent("in_chiusura")
        if let t = (try? String(contentsOf: closing, encoding: .utf8)).flatMap({ Double($0) }), Date().timeIntervalSince1970 >= t {
            try? fm.removeItem(at: closing); try? fm.removeItem(at: state)
        }
        let loaded = fm.fileExists(atPath: state.path)
        switch args.first ?? "" {
        case "print":
            if loaded && fm.fileExists(atPath: closing.path) { return (0, "\tstate = SIGTERMed\n\tpid = 4242\n") }
            return loaded ? (0, "\tstate = running\n\tpid = 4242\n\tlast exit code = (never exited)\n") : (113, "Could not find service")
        case "bootstrap":
            if loaded { return (5, "Bootstrap failed: 5: Input/output error") }
            guard args.count > 2, fm.fileExists(atPath: args[2]) else { return (5, "Bootstrap failed: 5: Input/output error (plist mancante)") }
            fm.createFile(atPath: state.path, contents: nil)
            return (0, "")
        case "bootout":
            if !loaded { return (3, "Boot-out failed: 3: No such process") }
            if let s = ProcessInfo.processInfo.environment["SENTIAVMS_PROVA_USCITA_LENTA"].flatMap(Double.init) {
                try? String(Date().timeIntervalSince1970 + s).write(to: closing, atomically: true, encoding: .utf8)
            } else { try? fm.removeItem(at: state) }
            return (0, "")
        default:
            return (0, "")
        }
    }
}

/// Passi dell'avvio e della chiusura (solo nelle prove con launchctl finto).
func lifeLog(_ s: String) {
    guard Launchd.fakeDir != nil else { return }
    let f = DateFormatter(); f.dateFormat = "HH:mm:ss.SSS"
    print("[\(f.string(from: Date()))] \(s)")
    fflush(stdout)
}

// ---------------------------------------------------------------- voci di Generale (config: generale › app)

/// Le voci dell'app (Generale): predefinite «si'» se mancano nel file.
enum AppSetting: String {
    case background = "resta_in_background"
    case login = "apri_all_accesso"
    case updates = "cerca_aggiornamenti"
}

/// Valore della voce nel config (salvato o a video); senza blocco o voce: si'.
func appSetting(_ s: AppSetting, _ root: JNode?) -> Bool {
    root?.child("generale")?.child("app")?.child(s.rawValue)?.flag ?? true
}

/// Valore salvato nel file (le voci valgono da «Salva»).
func savedAppSetting(_ s: AppSetting) -> Bool { appSetting(s, readConfigRoot()) }

/// Contenuto del LaunchAgent dell'accesso: questa app, finestra chiusa (lo decide l'app), riaperta solo dopo un errore.
func loginAgentPlist() -> String {
    let exe = Bundle.main.executableURL?.path ?? CommandLine.arguments[0]
    let esc = exe.replacingOccurrences(of: "&", with: "&amp;").replacingOccurrences(of: "<", with: "&lt;")
    return """
    <?xml version="1.0" encoding="UTF-8"?>
    <!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
    <plist version="1.0"><dict>
      <key>Label</key><string>\(trayLabel)</string>
      <key>ProgramArguments</key><array><string>\(esc)</string></array>
      <key>RunAtLoad</key><true/>
      <key>KeepAlive</key><dict><key>SuccessfulExit</key><false/></dict>
      <key>LimitLoadToSessionType</key><string>Aqua</string>
    </dict></plist>

    """
}

/// Crea o toglie il LaunchAgent dell'accesso secondo la voce salvata. Solo il file (vale dal prossimo accesso).
/// Restituisce un errore leggibile, o nil.
@discardableResult
func applyLoginItem(_ on: Bool) -> String? {
    guard Launchd.mayChange else { lifeLog("accesso: copia di prova, LaunchAgents non toccato"); return nil }
    let fm = FileManager.default
    let url = Launchd.loginAgent
    do {
        if on {
            let want = loginAgentPlist()
            if (try? String(contentsOf: url, encoding: .utf8)) != want {
                try fm.createDirectory(at: url.deletingLastPathComponent(), withIntermediateDirectories: true)
                try want.write(to: url, atomically: true, encoding: .utf8)
                lifeLog("accesso: scritto \(url.path)")
            }
        } else if fm.fileExists(atPath: url.path) {
            try fm.removeItem(at: url)
            lifeLog("accesso: tolto \(url.path)")
        }
        return nil
    } catch {
        return error.localizedDescription
    }
}

// ---------------------------------------------------------------- modifiche non salvate (installa.sh aspetta)

private var unsavedMarkerOn: Bool?
/// File vuoto <dati>/.modifiche_non_salvate finche' le Impostazioni hanno modifiche non salvate.
func setUnsavedMarker(_ on: Bool) {
    guard unsavedMarkerOn != on else { return }
    unsavedMarkerOn = on
    let url = Paths.data(".modifiche_non_salvate")
    if on { FileManager.default.createFile(atPath: url.path, contents: Data(), attributes: [.posixPermissions: 0o600]) }
    else { try? FileManager.default.removeItem(at: url) }
}

// ---------------------------------------------------------------- lavoro in corso nel servizio (/carico)

/// Cosa il servizio sta ancora facendo e va lasciato finire prima del bootout: eventi aperti e «occupato» tranne le
/// automazioni («interventi»: tornano allo stato finale all'arresto, non si aspettano). nil = il servizio non risponde.
func serviceWorkInProgress() -> [String]? {
    var load: [String: Any]?
    if let f = ProcessInfo.processInfo.environment["SENTIAVMS_PROVA_CARICO"], !f.isEmpty {
        load = (try? Data(contentsOf: URL(fileURLWithPath: f))).flatMap { try? JSONSerialization.jsonObject(with: $0) } as? [String: Any]
    } else if let url = URL(string: "http://127.0.0.1:\(detectionPort)/carico") {
        var r = URLRequest(url: url); r.timeoutInterval = 3
        let sem = DispatchSemaphore(value: 0)
        URLSession.shared.dataTask(with: r) { data, _, _ in
            load = data.flatMap { try? JSONSerialization.jsonObject(with: $0) } as? [String: Any]
            sem.signal()
        }.resume()
        _ = sem.wait(timeout: .now() + 4)
    }
    guard let load else { return nil }
    let automations = Set(load["interventi"] as? [String] ?? [])
    var out = (load["eventi_aperti"] as? [String] ?? []).map { "evento su \($0)" }
    for b in load["occupato"] as? [String] ?? [] where !automations.contains(b) && !out.contains(b) { out.append(b) }
    return out
}

// ---------------------------------------------------------------- avvio e uscita

enum QuitPhase { case none, waiting, stopping }

/// Pacchetto pubblico (9/12): la definizione della sorveglianza la scrive l'app (prima la scriveva installa.sh), cosi'
/// basta sostituire l'app per aggiornare: impostazioni, dati e registrazioni stanno fuori e restano come sono.
/// Riscritta solo se manca o e' diversa (percorsi cambiati); 600, scrittura atomica.
func writeServiceDefinition() {
    guard Paths.inApp else { return }
    let bin = Paths.resources.appendingPathComponent("ambiente/python/bin")
    let py = ["python3.12", "python3"].map { bin.appendingPathComponent($0).path }.first { FileManager.default.isExecutableFile(atPath: $0) }
    guard let py else { lifeLog("avvio: Python dell'app non trovato, definizione non scritta"); return }
    func x(_ s: String) -> String { s.replacingOccurrences(of: "&", with: "&amp;").replacingOccurrences(of: "<", with: "&lt;") }
    let text = """
    <?xml version="1.0" encoding="UTF-8"?>
    <!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
    <plist version="1.0"><dict>
      <key>Label</key><string>\(label)</string>
      <key>ProgramArguments</key><array>
        <string>/usr/bin/caffeinate</string><string>-i</string>
        <string>\(x(py))</string><string>-I</string><string>\(x(Paths.script("recorder.py").path))</string>
      </array>
      <key>EnvironmentVariables</key><dict><key>PATH</key><string>/usr/bin:/bin</string></dict>
      <key>KeepAlive</key><true/>
      <key>ThrottleInterval</key><integer>30</integer>
      <key>ExitTimeOut</key><integer>30</integer>
      <key>StandardOutPath</key><string>\(x(Paths.log("launchd.out.log").path))</string>
      <key>StandardErrorPath</key><string>\(x(Paths.log("launchd.err.log").path))</string>
    </dict></plist>

    """
    if (try? String(contentsOf: masterPlist, encoding: .utf8)) == text { return }
    let fm = FileManager.default
    try? fm.createDirectory(at: Paths.data, withIntermediateDirectories: true, attributes: [.posixPermissions: 0o700])
    try? fm.createDirectory(at: Paths.logs, withIntermediateDirectories: true)
    let tmp = masterPlist.deletingLastPathComponent().appendingPathComponent("." + masterPlist.lastPathComponent + ".tmp")
    do {
        try text.write(to: tmp, atomically: false, encoding: .utf8)
        try fm.setAttributes([.posixPermissions: 0o600], ofItemAtPath: tmp.path)
        _ = try fm.replaceItemAt(masterPlist, withItemAt: tmp)
        lifeLog("avvio: definizione della sorveglianza scritta")
    } catch { lifeLog("avvio: definizione della sorveglianza non scritta: \(error.localizedDescription)") }
}

extension App {
    /// Avvio dell'app (e annullamento di un'uscita): il servizio deve girare. Non caricato -> bootstrap; in funzione o
    /// caricato e fermo (KeepAlive lo riavvia da se') -> si tiene, mai kickstart; mentre esce dopo un bootout (stato
    /// «SIGTERMed», o afterBootout) -> si aspetta l'uscita (al massimo 40 s), poi bootstrap.
    func ensureService(afterBootout: Bool = false) {
        guard Launchd.mayChange else { lifeLog("avvio: copia di prova senza launchctl finto, servizio non toccato"); return }
        guard !InstallController.pending else { lifeLog("avvio: mancano i modelli e ci sono telecamere accese, prima l'assistente di installazione"); return }
        guard !Disclaimer.blocking else {        // avvertenze legali non accettate (o cambiate): prima l'assistente
            lifeLog("avvio: avvertenze legali non ancora accettate, prima l'assistente di installazione")
            DispatchQueue.main.async { [weak self] in self?.askDisclaimer() }
            return
        }
        writeServiceDefinition()
        guard !starting else { return }
        if folderMoveInProgress() {      // la ferma e la riavvia sposta_cartelle.py: niente avvio a meta' spostamento
            lifeLog("avvio: spostamento delle cartelle in corso, la sorveglianza la riavvia lo spostamento")
            return
        }
        starting = true
        updateIcon(); rebuildMenu()
        let plist = masterPlist
        DispatchQueue.global(qos: .userInitiated).async {
            var rc: Int32 = 0, out = "", action = "tenuto"
            for i in 0..<200 {
                let (prc, pout) = launchctl(["print", "\(domain)/\(label)"])
                if prc != 0 {
                    (rc, out) = launchctl(["bootstrap", domain, plist.path])
                    action = "caricato"
                    break
                }
                let st = launchdState(pout) ?? ""
                if st.contains("SIGTERM") || (afterBootout && i < 199) {
                    Thread.sleep(forTimeInterval: 0.2)      // si sta chiudendo: si aspetta che esca
                    continue
                }
                break                                         // in funzione, o fermo in attesa di KeepAlive
            }
            lifeLog("avvio: servizio \(action)" + (rc == 0 ? "" : " NON riuscito: \(out.trimmingCharacters(in: .whitespacesAndNewlines))"))
            DispatchQueue.main.async {
                self.starting = false
                self.startFailed = rc != 0 ? out.trimmingCharacters(in: .whitespacesAndNewlines) : nil
                self.refresh()
                DispatchQueue.main.asyncAfter(deadline: .now() + 2) { self.refresh() }
            }
        }
    }

    /// «Resta attiva in background» spento o «Esci da SentiaVMS…»: la conferma di sempre (l'autore, 2/12: sempre chiesta).
    func confirmQuit(fromWindow: Bool) -> Bool {
        if Launchd.fakeDir != nil, let auto = ProcessInfo.processInfo.environment["SENTIAVMS_PROVA_CONFERMA"] {
            lifeLog("conferma d'uscita: \(auto)")
            return auto == "si"
        }
        let a = NSAlert()
        a.messageText = fromWindow ? L("Chiudere SentiaVMS e fermare la sorveglianza?") : L("Uscire da SentiaVMS?")
        a.informativeText = (fromWindow ? L("In Impostazioni › Generale «Resta attiva in background quando chiudi la finestra» è spento: chiudendo la finestra si chiude tutto il programma.") + "\n\n" : "")
            + L("Si fermano l'analisi delle telecamere, il bot Telegram e la simulazione di presenza; le automazioni accese tornano subito allo stato finale. Da Telegram non si potrà riaccendere: serve il Mac (apri SentiaVMS).")
            + "\n\n" + L("Se c'è un evento in registrazione, il programma lo finisce prima di chiudersi.")
        a.addButton(withTitle: fromWindow ? L("Chiudi tutto") : L("Esci", contesto: "uscita dall'app"))
        a.addButton(withTitle: L("Annulla"))
        NSApp.activate(ignoringOtherApps: true)
        return a.runModal() == .alertFirstButtonReturn
    }

    /// Voce dell'icona «Esci da SentiaVMS…»: conferma, poi le modifiche non salvate (Annulla = si resta), poi l'uscita.
    @objc func askQuit() {
        guard quitPhase == .none, confirmQuit(fromWindow: false) else { return }
        if settings.model?.dirty == true, main.window != nil {
            main.raise()
            guard settings.confirmLeave(closing: true) else { return }
        }
        beginQuit()
    }

    /// ⌘Q, «Esci» dal Dock o dal selettore delle app: come chiudere la finestra. Background acceso: si chiudono le
    /// finestre (con le domande delle Impostazioni). Spento: la chiusura della finestra chiede conferma ed esce; senza
    /// finestre aperte la stessa conferma qui.
    @objc func closeUIRequested() {
        guard quitPhase == .none else { return }
        let windows = NSApp.windows.filter { $0.isVisible && $0.styleMask.contains(.titled) }
        if savedAppSetting(.background) {
            for w in windows { w.performClose(nil) }
        } else if let w = main.window ?? live.window ?? windows.first {
            w.performClose(nil)          // windowShouldClose: domande delle Impostazioni e conferma d'uscita
        } else if confirmQuit(fromWindow: true) {
            beginQuit()
        }
    }

    /// Chiusura di una finestra dell'interfaccia con background spento: conferma ed esce (true = la finestra si chiude).
    /// Con background acceso o durante un'uscita: si chiude e basta.
    func windowClosingQuits() -> Bool {
        guard quitPhase == .none, !savedAppSetting(.background) else { return true }
        guard confirmQuit(fromWindow: true) else { return false }
        DispatchQueue.main.async { self.beginQuit() }   // dopo la chiusura di questa finestra
        return true
    }

    /// Uscita confermata: finestre e icona spariscono subito, il servizio finisce il lavoro in corso, poi bootout ed
    /// uscita con codice 0.
    func beginQuit() {
        guard quitPhase == .none else { return }
        quitPhase = .waiting
        quitGeneration += 1
        let gen = quitGeneration
        lifeLog("uscita: finestra e icona nascoste, attendo il lavoro in corso")
        for w in NSApp.windows where w.isVisible && w.styleMask.contains(.titled) { w.close() }
        item.isVisible = false
        NSApp.setActivationPolicy(.accessory)
        setUnsavedMarker(false)
        DispatchQueue.global(qos: .utility).async { self.finishQuit(gen) }
    }

    /// In sottofondo: attesa del lavoro in corso (al massimo 10 minuti), bootout, attesa dell'uscita, fine.
    private func finishQuit(_ gen: Int) {
        func current() -> Bool { DispatchQueue.main.sync { self.quitGeneration == gen && self.quitPhase != .none } }
        let deadline = Date().addingTimeInterval(600)
        var calm = 0, silent = 0
        var lastSaid = ""
        while current() {
            if !serviceLoaded() { lifeLog("uscita: servizio non caricato, niente da aspettare"); break }
            if let busy = serviceWorkInProgress() {
                silent = 0
                if busy.isEmpty { calm += 1; if calm >= 2 { break } }
                else {
                    calm = 0
                    let s = busy.joined(separator: "; ")
                    if s != lastSaid { lifeLog("uscita: in corso \(s)"); lastSaid = s }
                }
            } else {
                silent += 1
                if silent >= 3 { lifeLog("uscita: il servizio non risponde, niente da aspettare"); break }
            }
            if Date() > deadline { lifeLog("uscita: 10 minuti passati, chiudo comunque"); break }
            Thread.sleep(forTimeInterval: 1)
        }
        let go: Bool = DispatchQueue.main.sync {
            guard self.quitGeneration == gen && self.quitPhase == .waiting else { return false }
            self.quitPhase = .stopping
            return true
        }
        guard go else { lifeLog("uscita annullata durante l'attesa: servizio tenuto"); return }
        if Launchd.mayChange {
            let (rc, out) = launchctl(["bootout", "\(domain)/\(label)"])
            lifeLog("uscita: bootout -> \(rc)" + (rc == 0 ? "" : " \(out.trimmingCharacters(in: .whitespacesAndNewlines))"))
            var n = 0
            while serviceLoaded() && n < 200 { Thread.sleep(forTimeInterval: 0.2); n += 1 }   // ExitTimeOut 30 s
        } else {
            lifeLog("uscita: copia di prova senza launchctl finto, servizio non toccato")
        }
        DispatchQueue.main.async {
            guard self.quitGeneration == gen && self.quitPhase == .stopping else { return }   // riaperta: ci pensa cancelQuit
            lifeLog("uscita: fine (codice 0)")
            self.reallyQuit = true
            NSApp.terminate(nil)
        }
    }

    /// Riapertura durante l'uscita: icona di nuovo, uscita annullata; se il bootout era gia' partito la sorveglianza si
    /// riaccende appena il servizio e' uscito (ensureService aspetta).
    func cancelQuit() {
        guard quitPhase != .none else { return }
        let wasStopping = quitPhase == .stopping
        quitPhase = .none
        quitGeneration += 1
        item.isVisible = true
        lifeLog("uscita annullata (riapertura)" + (wasStopping ? ": bootout gia' partito, riaccendo la sorveglianza" : ": servizio tenuto"))
        if wasStopping { ensureService(afterBootout: true) }
        refresh()
    }
}

// ---------------------------------------------------------------- Generale: le due voci dell'app

/// Sezione «App» della pagina Generale: le due voci (config generale › app), salvate con «Salva» e valide subito.
/// Il blocco si crea solo quando si cambia una voce (aprendo la pagina il file non risulta modificato).
struct AppLifecycleSection: View {
    @EnvironmentObject var model: SettingsModel

    private func binding(_ s: AppSetting) -> Binding<Bool> {
        Binding(get: { appSetting(s, model.root) }, set: { v in
            let root = model.root
            let gen: JNode = root.child("generale") ?? {
                let n = JNode(key: "generale", kind: .object); root.children.append(n); return n
            }()
            let app: JNode = gen.child("app") ?? {
                let n = JNode(key: "app", kind: .object); gen.children.append(n); return n
            }()
            setField(app, s.rawValue, v)
            app.objectWillChange.send(); gen.objectWillChange.send(); root.objectWillChange.send()
            model.objectWillChange.send()
        })
    }

    private func row(_ s: AppSetting, _ title: String, _ line: String) -> some View {
        Toggle(isOn: binding(s)) {
            VStack(alignment: .leading, spacing: 2) {
                HStack(spacing: 6) { Text(title); InfoButton(text: helpTexts[s.rawValue], title: title) }
                Text(line).font(.caption).foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true)
            }
        }
    }

    /// Generale › «Lingua» (config generale › lingua): vale dalla prossima apertura dell'app.
    private var language: Binding<String> {
        Binding(get: { languageSetting(model.root) }, set: { v in
            let root = model.root
            let gen: JNode = root.child("generale") ?? {
                let n = JNode(key: "generale", kind: .object); root.children.append(n); return n
            }()
            setField(gen, "lingua", v)
            gen.objectWillChange.send(); root.objectWillChange.send()
            model.objectWillChange.send()
        })
    }

    var body: some View {
        Section("App") {
            Picker(selection: language) {
                Text("Come il Mac").tag("sistema")
                ForEach(interfaceLanguages, id: \.code) { l in Text(verbatim: l.name).tag(l.code) }
            } label: {
                VStack(alignment: .leading, spacing: 2) {
                    Text("Lingua")
                    Text(languageSetting(model.root) == "sistema"
                         ? L("La lingua del Mac, se è disponibile; altrimenti l'inglese. La nuova lingua si vede dalla prossima apertura dell'app; i messaggi di Telegram e Alexa la usano subito.")
                         : L("La nuova lingua si vede dalla prossima apertura dell'app; i messaggi di Telegram e Alexa la usano subito."))
                        .font(.caption).foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true)
                }
            }
            row(.background, L("Resta attiva in background quando chiudi la finestra"),
                appSetting(.background, model.root)
                    ? L("Chiudendo la finestra restano l'icona nella barra dei menu e la sorveglianza. Per chiudere tutto: icona › «Esci da SentiaVMS…».")
                    : L("Chiudendo la finestra si chiude tutto il programma, sorveglianza compresa (prima chiede conferma)."))
            row(.login, L("Apri l'app all'accesso al Mac"),
                appSetting(.login, model.root)
                    ? L("All'accesso parte l'app con la sola icona e la sorveglianza: analizzano le telecamere accese qui.")
                    : L("All'accesso non parte niente: la sorveglianza c'è solo dopo aver aperto SentiaVMS."))
            row(.updates, L("Cerca gli aggiornamenti da sola"),
                appSetting(.updates, model.root)
                    ? L("All'avvio e poi ogni ora l'app controlla se è uscita una versione nuova e te lo segnala con un pallino sull'icona. Installarla lo decidi tu.")
                    : L("L'app non controlla da sola: lo fai tu dalla voce con la versione in fondo al menu dell'icona."))
        }
    }
}
