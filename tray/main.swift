// Icona nella barra dei menu per il registratore SentiaVMS.
// L'app gira <=> c'e' l'icona <=> il servizio launchd local.sentiavms.servizio (sorveglianza e bot) gira: l'app lo carica
// all'avvio e lo scarica uscendo (Lifecycle.swift, fase 4 di docs/APP_NATIVA.md).
//
// Modello:
//   - <dati>/local.sentiavms.servizio.plist          = definizione del servizio (installa.sh; in sviluppo quella vecchia in CODE)
//   - servizio in esecuzione                  <=>  caricato in launchd con un pid
//   - ~/Library/LaunchAgents/local.sentiavms.accesso.plist presente  <=>  Generale › «Apri l'app all'accesso al Mac»
import AppKit
import SwiftUI

applyLanguageSetting()      // lingua dell'interfaccia, prima di qualsiasi testo e prova (Language.swift)
let label = "local.sentiavms.servizio"
let uid = getuid()
let domain = "gui/\(uid)"

// Solo per le prove grafiche: --alta <larghezza>x<altezza> apre la finestra unica a quella dimensione anche oltre lo
// schermo (la pagina intera si cattura con screencapture -l, senza scorrere col mouse) e non salva posizione e
// dimensione della finestra, ne' la pagina e il menu a sinistra.
final class TallWindow: NSWindow {
    override func constrainFrameRect(_ r: NSRect, to s: NSScreen?) -> NSRect { r }
}
let testWindowSize: NSSize? = {
    let a = CommandLine.arguments
    guard let i = a.firstIndex(of: "--alta"), i + 1 < a.count else { return nil }
    let p = a[i + 1].split(separator: "x").compactMap { Double($0) }
    return p.count == 2 ? NSSize(width: p[0], height: p[1]) : nil
}()
func makeAppWindow(contentRect: NSRect, styleMask: NSWindow.StyleMask) -> NSWindow {
    testWindowSize != nil ? TallWindow(contentRect: contentRect, styleMask: styleMask, backing: .buffered, defer: false)
                          : NSWindow(contentRect: contentRect, styleMask: styleMask, backing: .buffered, defer: false)
}
/// Nome per ricordare posizione e dimensione (non nelle prove grafiche) e dimensione di prova.
func rememberFrame(_ w: NSWindow, _ name: String) {
    if let t = testWindowSize {
        let top = NSScreen.main?.visibleFrame.maxY ?? 900
        w.setFrame(NSRect(x: 40, y: top - t.height, width: t.width, height: t.height), display: true)
    } else {
        w.setFrameAutosaveName(name)
    }
}
let masterPlist = Paths.data("\(label).plist")

/// launchctl (finto nelle prove: SENTIAVMS_PROVA_LAUNCHD). Un avvio con opzioni di prova senza launchctl finto puo' solo
/// leggere («print»): mai bootstrap, bootout o kickstart dei job veri.
@discardableResult
func launchctl(_ args: [String]) -> (Int32, String) {
    if let dir = Launchd.fakeDir { return Launchd.fake(args, dir) }
    guard Launchd.mayChange || args.first == "print" else {
        return (-1, "copia di prova: «launchctl \(args.joined(separator: " "))» non eseguito")
    }
    let p = Process()
    p.executableURL = URL(fileURLWithPath: "/bin/launchctl")
    p.arguments = args
    let pipe = Pipe()
    p.standardOutput = pipe
    p.standardError = pipe
    do { try p.run() } catch { return (-1, "\(error)") }
    let data = pipe.fileHandleForReading.readDataToEndOfFile()
    p.waitUntilExit()
    return (p.terminationStatus, String(decoding: data, as: UTF8.self))
}

func serviceRunning() -> Bool {
    let (rc, out) = launchctl(["print", "\(domain)/\(label)"])
    return rc == 0 && out.contains("state = running")
}

func serviceLoaded() -> Bool { launchctl(["print", "\(domain)/\(label)"]).0 == 0 }

// ---------------------------------------------------------------- cartella delle registrazioni
// Struttura: <cartella_registrazioni>/<camera>/<AAAA>/<MM>/<GG>/{<camera>_<data>.ts, EVENTS/, VEICOLI/}
// La pulizia sta nella pagina «Spazio su disco» (discoMoveToTrash): mai la cartella CODE.

func recordingsRoot() -> URL {
    let cfg = Paths.data("config.json")
    if let data = try? Data(contentsOf: cfg),
       let obj = try? JSONSerialization.jsonObject(with: data) as? [String: Any],
       let dir = (obj["cartella_registrazioni"] ?? obj["output_dir"]) as? String {
        return URL(fileURLWithPath: (dir as NSString).expandingTildeInPath)
    }
    return Paths.defaultRecordings
}

/// Ritagli e fotogrammi temporanei delle finestre (rifatti a richiesta): via quelli piu' vecchi di un giorno.
/// Solo questa cartella di $TMPDIR, mai registrazioni, archivio o FORENSE. sentiavms-figure e sentiavms-memoria (vecchio
/// flusso, fotogrammi di persone) le sposta nel Cestino il servizio all'avvio (anteprima.trash_old_temp): mai qui.
func cleanTempCaches() {
    let fm = FileManager.default
    let limit = Date().addingTimeInterval(-86400)
    for name in ["sentiavms-elementi"] {
        let dir = fm.temporaryDirectory.appendingPathComponent(name, isDirectory: true)
        let files = (try? fm.contentsOfDirectory(at: dir, includingPropertiesForKeys: [.contentModificationDateKey, .isRegularFileKey])) ?? []
        for f in files {
            guard let v = try? f.resourceValues(forKeys: [.contentModificationDateKey, .isRegularFileKey]), v.isRegularFile == true,
                  let d = v.contentModificationDate, d < limit else { continue }
            try? fm.removeItem(at: f)
        }
    }
}

/// Rimuove le cartelle giorno, mese e anno rimaste vuote (al massimo .DS_Store); mai la cartella della camera.
func pruneEmpty(day: URL) {
    let fm = FileManager.default
    var d = day
    for _ in 0..<3 {
        if fm.fileExists(atPath: d.path) {
            guard let items = try? fm.contentsOfDirectory(atPath: d.path),
                  items.allSatisfy({ $0 == ".DS_Store" }) else { return }
            try? fm.removeItem(at: d)
        }
        d = d.deletingLastPathComponent()
    }
}

/// Telecamere accese che il servizio deve leggere (nomi del config, obiettivi EZVIZ compresi): versione 2 (2/12),
/// ogni telecamera accesa con l'indirizzo locale e' letta (analisi, o almeno lo spezzone di dettaglio).
func expectedStreams(_ root: JNode?) -> [String] {
    (root?.child("telecamere")?.children ?? []).compactMap { c in
        guard let n = c.child("nome")?.text, !n.isEmpty, c.child("attiva")?.flag ?? false else { return nil }
        let url = c.child("url")?.text ?? ""
        guard !url.isEmpty, !url.contains("INSERISCI") else { return nil }
        return n
    }
}

/// Nome con cui il servizio chiama la telecamera (recorder.safe_name): «collegate» di /carico usa questo.
/// Tutto cio' che non e' lettera, cifra, «_», trattino o spazio diventa «_» (es. «Cam d'ingresso» -> «Cam d_ingresso»).
func serviceCameraName(_ n: String) -> String {
    let s = n.replacingOccurrences(of: #"[^\p{L}\p{N}_\- ]+"#, with: "_", options: .regularExpression)
        .trimmingCharacters(in: .whitespacesAndNewlines)
    return s.isEmpty ? "camera" : s
}

/// pid del servizio dall'uscita di «launchctl print» (nil se non si trova: nessun cambio di stato).
func launchdPid(_ out: String) -> Int? {
    for line in out.split(separator: "\n") {
        let t = line.trimmingCharacters(in: .whitespaces)
        if t.hasPrefix("pid = "), let n = Int(t.dropFirst(6).trimmingCharacters(in: .whitespaces)) { return n }
    }
    return nil
}

/// Stato del job dall'uscita di «launchctl print» (riga «\tstate = …» del primo livello, non quelle degli endpoint):
/// "running", "not running", "SIGTERMed" mentre si sta chiudendo dopo bootout o kickstart -k...; nil se manca.
func launchdState(_ out: String) -> String? {
    for line in out.split(separator: "\n") where line.hasPrefix("\tstate = ") {
        return line.dropFirst("\tstate = ".count).trimmingCharacters(in: .whitespaces)
    }
    return nil
}

/// Codice dell'ultima uscita del servizio dall'uscita di «launchctl print» (riga «last exit code = N»): nil se non
/// e' mai uscito («(never exited)») o se la riga manca. Si leggono solo le cifre iniziali (il formato puo' variare).
func launchdLastExit(_ out: String) -> Int? {
    for line in out.split(separator: "\n") {
        let t = line.trimmingCharacters(in: .whitespaces)
        guard t.hasPrefix("last exit code = ") else { continue }
        let v = t.dropFirst("last exit code = ".count)
        let digits = v.prefix { $0.isNumber || $0 == "-" }
        return Int(digits)
    }
    return nil
}

/// «A», «A e B», «A, B e C» (righe di stato del menu).
func namesJoin(_ items: [String]) -> String {
    items.count <= 1 ? items.joined() : L("%@ e %@", items.dropLast().joined(separator: ", "), items.last!)
}

/// «12 GB», «4,5 GB» (riga del disco quasi pieno).
func gbText(_ gb: Double) -> String {
    (gb < 10 ? String(format: "%.1f", gb).replacingOccurrences(of: ".", with: currentInterfaceLanguage == "it" ? "," : ".")
             : String(format: "%.0f", gb)) + " GB"
}

/// Telecamere che il servizio deve analizzare di continuo (nomi del config): accese, indirizzo completo (versione 2:
/// ogni telecamera accesa e' in analisi) e analisi non «solo su evento» (quelle entrano in «camere_in_analisi» solo durante un evento).
/// Esclusi gli obiettivi di dettaglio con un principale (come dettaglio.is_detail: nessuna analisi propria).
func expectedAnalysis(_ root: JNode?) -> [String] {
    let cams = root?.child("telecamere")?.children ?? []
    return cams.compactMap { c in
        guard let n = c.child("nome")?.text, !n.isEmpty, c.child("attiva")?.flag ?? false,
              detailPrincipal(c, in: cams) == nil else { return nil }
        let url = c.child("url")?.text ?? ""
        guard !url.isEmpty, !url.contains("INSERISCI") else { return nil }
        return (c.child("avvio_analisi")?.child("solo_su_evento")?.flag ?? false) ? nil : n
    }
}

final class App: NSObject, NSApplicationDelegate, NSMenuDelegate {
    let item = NSStatusBar.system.statusItem(withLength: NSStatusItem.variableLength)
    let menu = NSMenu()
    let statusLine = NSMenuItem(title: "", action: nil, keyEquivalent: "")
    // sottomenu «Telecamere» (Surveillance.swift, al posto di Avvia/Ferma dal 26/11): si ricostruisce a ogni apertura del menu
    let camerasItem = NSMenuItem(title: L("Telecamere"), action: nil, keyEquivalent: "")
    /// righe di stato lette dal config (analisi UX A6)
    let camsLine = NSMenuItem(title: "", action: nil, keyEquivalent: "")
    /// telecamere accese che non mandano video (da /carico «collegate» del servizio): cadute / mai viste
    let streamLine = NSMenuItem(title: "", action: nil, keyEquivalent: "")
    let neverLine = NSMenuItem(title: "", action: nil, keyEquivalent: "")
    /// telecamere accese il cui riconoscimento delle persone non e' partito (modello non caricato: da /carico «camere_in_analisi»)
    let analysisLine = NSMenuItem(title: "", action: nil, keyEquivalent: "")
    /// spazio libero sotto la riserva (spazio_libero_minimo_gb): la pulizia automatica potrebbe non bastare
    let diskLine = NSMenuItem(title: "", action: nil, keyEquivalent: "")
    let alarmLine = NSMenuItem(title: "", action: nil, keyEquivalent: "")
    /// gli avvisi arriveranno davvero? (alertReadinessSummary, stessa logica del bot)
    let notifyLine = NSMenuItem(title: "", action: nil, keyEquivalent: "")
    let presenceLine = NSMenuItem(title: "", action: nil, keyEquivalent: "")
    /// promemoria: rilevazioni ancora da classificare nell'analisi forense (elementi.py --da-fare)
    let forensicItem = NSMenuItem(title: L("Analisi forense…"), action: #selector(openForensic), keyEquivalent: "")
    /// versione installata; con una versione nuova pubblicata diventa «● Aggiornamento disponibile…» (Updates.swift)
    let versionItem = NSMenuItem(title: "", action: #selector(openUpdates), keyEquivalent: "")
    let updates = UpdateController()
    @objc func openUpdates() { updates.show() }
    var todo = 0
    var lastTodo = Date.distantPast
    func updateTodo(force: Bool = false) {
        guard force || Date().timeIntervalSince(lastTodo) > 280 else { return }
        lastTodo = Date()
        runAppScript("elementi.py", ["--da-fare"]) { [weak self] obj in
            guard let self else { return }
            // script non riuscito: resta il numero di prima (niente «0» che sembri «tutto classificato»)
            guard let n = (obj as? [String: Any])?["da_classificare"] as? Int else { return }
            self.todo = n
            self.updateIcon()
        }
    }

    // stato tenuto in memoria fra un giro del timer e l'altro: niente launchctl ogni 5 s, config riletto solo se cambia
    private var running = false
    private var runningCheckedAt = Date.distantPast
    private var cachedRoot: JNode?
    private var rootStamp: Date?
    private var rootRead = false
    /// telecamere che erano collegate e non mandano piu' video / accese ma mai viste collegate (nomi del config)
    private var notResponding: [String] = []
    private var neverSeen: [String] = []
    private var missingSince: [String: Date] = [:]
    /// telecamere viste collegate da quando il servizio e' acceso, anche prima di un riavvio (per il testo; nomi del servizio)
    private var seenStreams: Set<String> = []
    /// viste collegate dall'ultimo avvio del servizio (per i tempi: le altre si giudicano dopo 5 minuti; nomi del servizio)
    private var seenSinceStart: Set<String> = []
    private var servicePid: Int?
    private var streamsCheckedAt = Date.distantPast
    private var streamsInFlight = false
    /// riconoscimento non partito: telecamere da riconoscere assenti da «camere_in_analisi» (nomi del config)
    private var notAnalyzing: [String] = []
    private var analysisMissingSince: [String: Date] = [:]
    /// da quando questa icona vede il servizio con lo stesso pid (il modello ha fino a ~10 minuti di tentativi)
    private var serviceSince = Date()
    private var diskCheckedAt = Date.distantPast
    /// GB liberi e riserva quando lo spazio e' sotto la riserva (nil = tutto a posto o non misurabile)
    private var diskLow: (free: Double, min: Double)?
    /// nessun avviso puo' partire (prontezza «fermo»): icona con il segno di avviso
    private var alertsBlocked = false
    /// uscita vera, decisa da «Esci da SentiaVMS…» a lavoro finito (gli altri «Esci», ⌘Q e Dock, chiudono la finestra)
    var reallyQuit = false
    /// uscita in corso (finestra e icona gia' nascoste): attesa del lavoro del servizio, poi bootout (Lifecycle.swift)
    var quitPhase: QuitPhase = .none
    var quitGeneration = 0
    /// caricamento del servizio in corso (avvio dell'app o riapertura durante un'uscita)
    var starting = false
    /// caricamento del servizio non riuscito all'avvio (dettagli di launchctl), finche' non parte
    var startFailed: String?
    /// macOS sta chiudendo la sessione (NSWorkspace.willPowerOffNotification): uscita vera anche senza kAEQuitReason
    var sessionEnding = false
    /// servizio caricato ma fermo dopo un'uscita con errore: launchd lo riavvia e si interrompe di nuovo (guasto)
    private var crashing = false
    /// servizio caricato in launchd (anche fermo in attesa di ripartire)
    private var loaded = true

    /// Menu dell'icona (fase 4: senza «Chiudi icona», «Spegni/Accendi il programma» e «Avvio automatico all'accesso»,
    /// che sta in Generale; in fondo «Esci da SentiaVMS…»). Il resto come prima, nello stesso ordine.
    func buildMenu() {
        statusLine.isEnabled = false
        for i in [camerasItem, forensicItem] { i.target = self }
        for i in [camsLine, streamLine, neverLine, analysisLine, diskLine, alarmLine, notifyLine, presenceLine] { i.isEnabled = false; i.target = self }
        for i in [streamLine, neverLine, analysisLine, diskLine, notifyLine] { i.isHidden = true }
        menu.addItem(statusLine)
        menu.addItem(camsLine)
        menu.addItem(streamLine)
        menu.addItem(neverLine)
        menu.addItem(analysisLine)
        menu.addItem(diskLine)
        menu.addItem(alarmLine)
        menu.addItem(notifyLine)
        menu.addItem(presenceLine)
        menu.addItem(.separator())
        menu.addItem(camerasItem)
        menu.addItem(.separator())
        // finestre insieme, in quest'ordine (decisione dell'autore 26/11); la pulizia sta in «Spazio su disco» (DISCO.md)
        menu.addItem(entry(L("Live view…"), #selector(openLive)))
        menu.addItem(entry(L("Eventi e registrazioni…"), #selector(openBrowser)))
        menu.addItem(forensicItem)
        menu.addItem(entry(L("Spazio su disco…"), #selector(openDisk)))
        menu.addItem(entry(L("Impostazioni…"), #selector(openSettings)))
        menu.addItem(.separator())
        let adv = NSMenu()
        adv.addItem(entry(L("Apri la cartella delle registrazioni nel Finder"), #selector(openRecordings)))
        adv.addItem(entry(L("Apri il file delle impostazioni (per esperti)"), #selector(openConfig)))
        adv.addItem(entry(L("Apri il registro del programma"), #selector(openLog)))
        adv.addItem(entry(L("Modelli di riconoscimento…"), #selector(openInstall)))
        adv.addItem(.separator())
        adv.addItem(entry(L("Manuale utente"), #selector(openManual)))
        adv.addItem(entry(L("Segnala un problema…"), #selector(openReport)))
        adv.addItem(entry(L("Avvertenze legali"), #selector(openDisclaimer)))
        let advItem = NSMenuItem(title: L("Avanzate"), action: nil, keyEquivalent: "")
        advItem.submenu = adv
        menu.addItem(advItem)
        menu.addItem(.separator())
        versionItem.target = self
        menu.addItem(versionItem)
        menu.addItem(entry(L("Esci da SentiaVMS…"), #selector(askQuit)))
        menu.delegate = self
        item.menu = menu
    }

    func applicationDidFinishLaunching(_ n: Notification) {
        // un segno rimasto da un'uscita non pulita farebbe aspettare installa.sh per sempre
        setUnsavedMarker(false)
        // macOS ricorda la visibilita' dell'icona: dopo un'uscita (icona nascosta subito) tornerebbe nascosta
        item.isVisible = true
        buildMenu()
        setupMainMenu()
        // la sorveglianza gira finche' gira l'app: si carica ora (gia' caricata = si tiene); l'agente dell'accesso
        // segue la voce salvata in Generale
        // pacchetto pubblico (9/12): senza i modelli indispensabili prima l'assistente di installazione, poi la sorveglianza
        if CommandLine.arguments.contains("--segnalazione") {                     // solo per le prove
            DispatchQueue.main.async { [weak self] in
                self?.openReport()
                if let i = CommandLine.arguments.firstIndex(of: "--segnalazione-testo"), i + 1 < CommandLine.arguments.count {
                    self?.report.model.what = CommandLine.arguments[i + 1]
                    self?.report.model.send()
                }
            }
        }
        if let i = CommandLine.arguments.firstIndex(of: "--installazione") {       // solo per le prove
            let step = CommandLine.arguments.firstIndex(of: "--installazione-passo").flatMap { $0 + 1 < CommandLine.arguments.count ? Int(CommandLine.arguments[$0 + 1]) : nil }
            _ = i
            DispatchQueue.main.async {
                self.install.show(step: step) { }
                if CommandLine.arguments.contains("--installazione-accetta-avvertenze") {     // prove: come «Accetta e continua»
                    DispatchQueue.main.asyncAfter(deadline: .now() + 2) { Disclaimer.accept(); print("avvertenze accettate: \(Disclaimer.accepted), blocco: \(Disclaimer.blocking)") }
                }
                if CommandLine.arguments.contains("--installazione-avvia") {     // prove: accetta e scarica senza clic
                    DispatchQueue.main.asyncAfter(deadline: .now() + 2) { self.install.model.accepted = true; self.install.model.start() }
                }
            }
            ensureService()
        } else if InstallController.packaged {
            guard prepareDownloadedApp() else { NSApp.terminate(nil); return }
            // senza telecamere accese il programma non carica modelli: parte subito (simulazione di presenza, bot,
            // programmazioni restano attivi durante il download); con telecamere accese aspetta i modelli
            try? FileManager.default.createDirectory(at: Paths.data, withIntermediateDirectories: true, attributes: [.posixPermissions: 0o700])
            settings.createFromExampleIfMissing()      // installazione nuova: impostazioni dal modello; un file che c'e' non si tocca
            let cfgObj = (try? Data(contentsOf: Paths.data("config.json"))).flatMap { try? JSONSerialization.jsonObject(with: $0) } as? [String: Any]
            let camsOn = (cfgObj?["telecamere"] as? [[String: Any]] ?? []).contains { $0["attiva"] as? Bool == true }
            InstallController.pending = camsOn
            // senza l'accettazione delle avvertenze legali (versione attuale del testo) la sorveglianza non parte
            let startNow = !camsOn && !Disclaimer.blocking
            if startNow { ensureService() }
            install.model.reload { [weak self] in
                guard let self else { return }
                if self.install.model.requiredReady && InstallController.setupDone {      // tutto pronto: niente assistente
                    InstallController.pending = false
                    if Disclaimer.blocking { self.askDisclaimer(); return }     // avvertenze cambiate da un aggiornamento: solo quelle
                    if !startNow { self.ensureService() }
                    return
                }
                if self.install.model.requiredReady && InstallController.pending {         // mancano solo i passi dei permessi
                    InstallController.pending = false
                    if !Disclaimer.blocking { self.ensureService() }
                }
                self.install.show {
                    self.ensureService()
                    if readConfigRoot().map(gettingStartedIncomplete) ?? true { self.settings.show(section: "iniziare") }
                }
            }
        } else {
            ensureService()
        }
        if let root = readConfigRoot() { applyLoginItem(appSetting(.login, root)) }   // file illeggibile: niente
        refresh()
        // fine della sessione (uscita, riavvio, spegnimento del Mac): l'uscita vera, come prima (applicationShouldTerminate)
        NSWorkspace.shared.notificationCenter.addObserver(forName: NSWorkspace.willPowerOffNotification, object: nil, queue: .main) { [weak self] _ in
            self?.sessionEnding = true
        }
        if CommandLine.arguments.contains("--impostazioni") { DispatchQueue.main.async { self.openSettings() } }
        if CommandLine.arguments.contains("--live") {   // --live-staccata (solo per le prove): pagina e finestra a parte
            DispatchQueue.main.async {
                if CommandLine.arguments.contains("--live-staccata") { self.main.show(.live) } else { self.openLive() }
            }
        }
        if CommandLine.arguments.contains("--eventi") { DispatchQueue.main.async { self.openBrowser() } }
        if CommandLine.arguments.contains("--scegli-telecamere") { DispatchQueue.main.async { self.openCameraChooser() } }   // solo per le prove
        if CommandLine.arguments.contains("--forense") { DispatchQueue.main.async { self.openForensic() } }
        if CommandLine.arguments.contains("--assistente") { DispatchQueue.main.async { self.main.show(.assistant) } }
        // solo per le prove: --prova-colonna <pagina> apre la pagina come farebbe la chat, con la chat in colonna
        if let i = CommandLine.arguments.firstIndex(of: "--prova-colonna"), i + 1 < CommandLine.arguments.count {
            let p = CommandLine.arguments[i + 1]
            DispatchQueue.main.async {
                self.main.show(.assistant); self.main.openFromChat(p, camera: "")
                // --prova-contesto: cambia senza salvare una voce normale, una riservata e un indirizzo, poi stampa
                // cio' che la chat di lato riceverebbe
                if CommandLine.arguments.contains("--prova-contesto"), let m = self.settings.model {
                    m.root.child("spazio_libero_minimo_gb")?.text = "35"
                    m.root.child("notifiche_telegram")?.child("bot_token")?.text = "segreto-di-prova"
                    m.cameras?.children.first?.child("url")?.text = "rtsp://utente:parolachiave@192.0.2.9:554/stream1"
                    print("CONTESTO: " + self.main.chatContext()); fflush(stdout)
                }
            }
        }
        // solo per le prove: --prova-giro live,events,forensic,settings,... passa da una pagina all'altra ogni 5 s
        // (scrive i passi sullo standard output: chi prova conta da fuori gli ffmpeg della Live view). Altri passi:
        // stacca / riporta / chiudi-staccata (Live view a parte), esc (tasto Esc nella finestra unica)
        if let i = CommandLine.arguments.firstIndex(of: "--prova-giro"), i + 1 < CommandLine.arguments.count {
            for (k, step) in CommandLine.arguments[i + 1].split(separator: ",").map(String.init).enumerated() {
                DispatchQueue.main.asyncAfter(deadline: .now() + 1 + 5 * Double(k)) {
                    var what = ""
                    switch step {
                    case "stacca": self.live.detach()
                    case "riporta": self.live.reattach()
                    case "chiudi-staccata": self.live.window?.performClose(nil)
                    case "esci": self.askQuit()                  // «Esci da SentiaVMS…» dell'icona
                    case "cmdq": self.closeUIRequested()         // ⌘Q / «Esci» dal Dock
                    case "chiudi": self.main.window?.performClose(nil)
                    case "riapri": self.showMainWindow()         // riapertura (Dock, Finder, secondo avvio)
                    case "termina": NSApp.terminate(nil)         // «Esci» senza evento Apple (come ⌘Q del sistema)
                    case "esc":
                        if let w = self.main.window, let e = NSEvent.keyEvent(with: .keyDown, location: .zero, modifierFlags: [], timestamp: 0,
                                                                             windowNumber: w.windowNumber, context: nil, characters: "\u{1b}",
                                                                             charactersIgnoringModifiers: "\u{1b}", isARepeat: false, keyCode: 53) {
                            if !w.performKeyEquivalent(with: e) { w.sendEvent(e) }
                        }
                    default:
                        guard let p = AppPage(rawValue: step) else { return }
                        what = self.main.show(p) ? " mostrata" : " rifiutata"
                    }
                    DispatchQueue.main.asyncAfter(deadline: .now() + 0.5) {
                        print("passo \(step)\(what): icona \(self.item.isVisible ? "visibile" : "nascosta"), finestra \(self.main.window == nil ? "chiusa" : "«\(self.main.window?.title ?? "")»"), Live view a parte \(self.live.window == nil ? "chiusa" : "aperta")")
                        fflush(stdout)
                    }
                }
            }
        }
        // aggiornamenti: esito dell'ultimo, primo controllo e poi uno ogni ora (Updates.swift)
        updates.surveillanceOn = { [weak self] in self?.running ?? false }
        updates.begin { [weak self] in self?.updateIcon() }
        let updateNow = CommandLine.arguments.contains("--aggiorna-subito") || ProcessInfo.processInfo.environment["SENTIAVMS_PROVA_AGGIORNA"] == "1"
        if CommandLine.arguments.contains("--aggiornamenti") || updateNow {   // solo per le prove
            DispatchQueue.main.async {
                self.updates.model.check(manual: true) {
                    if CommandLine.arguments.contains("--aggiornamenti") {
                        print("voce: \(self.versionItem.attributedTitle?.string ?? self.versionItem.title) | icona: «\(self.item.button?.attributedTitle.string ?? "")»"); fflush(stdout)
                    }
                    if updateNow { self.updates.model.start() }
                }
                self.updates.show()
            }
        }
        // ogni 5 s solo icona, suggerimento e righe di stato; i sottomenu si ricostruiscono all'apertura del menu
        Timer.scheduledTimer(withTimeInterval: 5, repeats: true) { [weak self] _ in self?.tick() }
        updateTodo(force: true)
        DispatchQueue.global(qos: .utility).async { cleanTempCaches() }
        NotificationCenter.default.addObserver(forName: .openCameraSettings, object: nil, queue: .main) { [weak self] n in
            self?.settings.show(camera: n.object as? String)
        }
        // una sola istanza: una seconda copia avviata chiede a questa di mostrare la finestra, poi esce
        if Bundle.main.bundleIdentifier != nil {
            DistributedNotificationCenter.default().addObserver(forName: showMainWindowNotification, object: nil, queue: .main) { [weak self] _ in
                self?.showMainWindow()
            }
        }
    }

    /// Menu principale (si vede solo con una finestra aperta): da li' arrivano Cmd+C/V/X/A/Z ai campi di testo e Cmd+W.
    /// ⌘Q chiude la finestra come il pulsante rosso (Generale › «Resta attiva in background»): l'uscita completa sta
    /// nell'icona, «Esci da SentiaVMS…».
    func setupMainMenu() {
        let main = NSMenu()
        func sub(_ title: String, _ items: [(String, Selector, String, NSEvent.ModifierFlags, AnyObject?)]) -> NSMenu {
            let m = NSMenu(title: title)
            for (t, sel, key, mods, target) in items {
                let i = NSMenuItem(title: t, action: sel, keyEquivalent: key)
                i.keyEquivalentModifierMask = mods
                i.target = target
                m.addItem(i)
            }
            let holder = NSMenuItem(title: title, action: nil, keyEquivalent: "")
            holder.submenu = m
            main.addItem(holder)
            return m
        }
        let appMenu = sub("SentiaVMS", [(L("Impostazioni…"), #selector(openSettings), ",", .command, self),
                                     (L("Chiudi la finestra (la sorveglianza continua)"), #selector(closeUIRequested), "q", .command, self)])
        appMenu.delegate = self      // titolo di ⌘Q secondo la voce salvata (menuWillOpen)
        quitKeyItem = appMenu.items.last
        updateQuitKeyTitle()
        _ = sub(L("Modifica"), [(L("Annulla", contesto: "menu Modifica"), Selector(("undo:")), "z", .command, nil),
                             (L("Ripeti"), Selector(("redo:")), "z", [.command, .shift], nil),
                             (L("Taglia"), #selector(NSText.cut(_:)), "x", .command, nil),
                             (L("Copia"), #selector(NSText.copy(_:)), "c", .command, nil),
                             (L("Incolla"), #selector(NSText.paste(_:)), "v", .command, nil),
                             (L("Seleziona tutto"), #selector(NSText.selectAll(_:)), "a", .command, nil)])
        _ = sub(L("Aiuto"), [(L("Manuale utente"), #selector(openManual), "?", .command, self),
                          (L("Segnala un problema…"), #selector(openReport), "", [], self),
                          (L("Avvertenze legali"), #selector(openDisclaimer), "", [], self)])
        let win = sub(L("Finestra"), [(L("Chiudi"), #selector(NSWindow.performClose(_:)), "w", .command, nil),
                                   (L("Riduci"), #selector(NSWindow.performMiniaturize(_:)), "m", .command, nil)])
        NSApp.mainMenu = main
        NSApp.windowsMenu = win
    }

    func entry(_ title: String, _ sel: Selector) -> NSMenuItem {
        let i = NSMenuItem(title: title, action: sel, keyEquivalent: "")
        i.target = self
        return i
    }

    /// voce ⌘Q del menu dell'app: il titolo dice cosa fa con la voce «Resta attiva in background» salvata
    var quitKeyItem: NSMenuItem?

    func updateQuitKeyTitle() {
        quitKeyItem?.title = savedAppSetting(.background) ? L("Chiudi la finestra (la sorveglianza continua)") : L("Esci da SentiaVMS…")
    }

    func menuWillOpen(_ menu: NSMenu) {
        if menu !== self.menu { updateQuitKeyTitle(); return }
        refresh(); updateTodo(force: true)
    }

    /// Stato del servizio: launchctl al massimo ogni 15 s, subito con force (apertura del menu, dopo un comando).
    private func checkService(force: Bool) {
        guard force || Date().timeIntervalSince(runningCheckedAt) >= 15 else { return }
        let (rc, out) = launchctl(["print", "\(domain)/\(label)"])
        running = rc == 0 && out.contains("state = running")      // come serviceRunning()
        if running { startFailed = nil }
        loaded = rc == 0
        // caricato, fermo e uscito con errore (non durante l'accensione o mentre si chiude)
        let state = rc == 0 ? (launchdState(out) ?? "") : ""
        crashing = rc == 0 && !running && !starting && !state.contains("SIGTERM")
            && (launchdLastExit(out).map { $0 != 0 } ?? false)
        runningCheckedAt = Date()
        // servizio ripartito (pid nuovo, es. kickstart -k): le telecamere si giudicano di nuovo come appena partite
        // (5 minuti: caricamento dei modelli); il testo «non risponde» per quelle gia' viste resta
        let pid = running ? launchdPid(out) : nil
        if let pid, let old = servicePid, pid != old {
            missingSince = [:]; seenSinceStart = []; notResponding = []; neverSeen = []
        }
        // servizio nuovo (o visto per la prima volta da questa icona): il riconoscimento si giudica da adesso
        if let pid, pid != servicePid { serviceSince = Date(); analysisMissingSince = [:]; notAnalyzing = [] }
        if pid != nil || !running { servicePid = pid }
    }

    /// Config letto di nuovo solo se il file e' cambiato (o se l'ultima lettura non e' riuscita).
    private func currentRoot() -> JNode? {
        let url = Paths.data("config.json")
        let stamp = (try? url.resourceValues(forKeys: [.contentModificationDateKey]))?.contentModificationDate
        if !rootRead || stamp != rootStamp || cachedRoot == nil {
            cachedRoot = readConfigRoot(); rootStamp = stamp; rootRead = true
        }
        return cachedRoot
    }

    /// Tutto: stato del servizio letto subito, icona e menu ricostruiti.
    func refresh() {
        checkService(force: true)
        updateIcon()
        rebuildMenu()
    }

    /// Giro del timer: solo icona, suggerimento e righe di stato.
    func tick() {
        settings.syncUnsavedMarker()     // anche a pagina Impostazioni chiusa (per esempio dopo «Non salvare»)
        checkService(force: false)
        updateIcon()
        updateTodo()
    }

    /// Icona, numero arancione, suggerimento e righe di stato (lavoro leggero, anche a menu chiuso).
    func updateIcon() {
        let root = currentRoot()
        let cams = physicalCameras(root)
        // programmazioni: lo script parte solo se nel config ce n'e' almeno una accesa
        if (root?.child("programmazioni")?.children ?? []).contains(where: { $0.child("attiva")?.flag ?? true }) {
            refreshRunningSchedules { [weak self] in self?.updateIcon(); self?.rebuildMenu() }
        } else if !runningSchedules.isEmpty {
            runningSchedules = []
        }
        checkStreams(root)
        var st = surveillanceStatus(cams, running: running)
        // righe cliccabili: la seconda riga porta dove si sistema (scelta delle telecamere, registro, Impostazioni)
        var camsAction: Selector? = running && cams.contains(where: \.ready) ? #selector(openCameraChooser) : nil
        let configMissing = root == nil && FileManager.default.fileExists(atPath: Paths.data("config.json").path)
        // stati particolari, in ordine: accensione, impostazioni illeggibili, guasto all'avvio, servizio non caricato
        if starting {
            st = (L("◌ Accensione della sorveglianza in corso…"), "   " + L("Attendi: può volerci fino a 30 secondi"))
            camsAction = nil
        } else if configMissing {
            st = (L("⚠️ Impostazioni illeggibili"), "   " + L("Apri Impostazioni… per ripararle"))
            camsAction = #selector(openSettings)
        } else if crashing {
            st = (L("⚠️ Il programma si interrompe da solo all'avvio"), "   " + L("Apri il registro degli errori per vedere perché"))
            camsAction = #selector(openStartupLog)
        } else if !loaded && folderMoveInProgress() {
            st = (L("◌ Spostamento delle cartelle in corso"), "   " + L("La sorveglianza riparte da sola appena finito"))
        } else if !loaded {
            // non dovrebbe succedere (l'app la carica all'avvio): caricamento non riuscito o fermata da fuori
            st = (L("⚠️ La sorveglianza non è in funzione"), startFailed == nil ? "   " + L("Clic qui per farla ripartire")
                                                                                : "   " + L("Non sono riuscito ad avviarla: clic qui per riprovare"))
            camsAction = #selector(retryService)
        }
        statusLine.title = st.0
        camsLine.title = st.1
        camsLine.action = camsAction
        streamLine.isHidden = notResponding.isEmpty
        streamLine.title = notResponding.count == 1 ? "   ⚠️ " + L("%@ non risponde: nessun video da oltre un minuto", notResponding[0])
            : "   ⚠️ " + L("Non rispondono: %@", notResponding.joined(separator: ", "))
        // mai viste collegate: righe informative (2/12): il programma si ricollega da solo entro 30 s
        neverLine.isHidden = neverSeen.isEmpty
        neverLine.title = neverSeen.count == 1
            ? "   ⚠️ " + L("%@ non manda video da quando è accesa: il programma continua a riprovare da solo", neverSeen[0])
            : "   ⚠️ " + L("Non mandano video da quando sono accese: %@ (il programma continua a riprovare da solo)",
                         neverSeen.joined(separator: ", "))
        // riconoscimento delle persone non partito (modello non caricato): niente avvisi da quella telecamera
        analysisLine.isHidden = notAnalyzing.isEmpty || !running
        analysisLine.title = notAnalyzing.count == 1
            ? "   ⚠️ " + L("%@: riconoscimento delle persone non partito, nessun avviso", notAnalyzing[0])
            : "   ⚠️ " + L("Riconoscimento delle persone non partito su %@: nessun avviso", namesJoin(notAnalyzing))
        // disco quasi pieno: la pulizia automatica potrebbe non bastare e le registrazioni fermarsi
        checkDiskSpace()
        diskLine.isHidden = diskLow == nil
        diskLine.action = #selector(openDisk)
        if let d = diskLow {
            diskLine.title = "   ⚠️ " + L("Disco quasi pieno: %@ liberi (riserva %@) · Spazio su disco…", gbText(d.free), gbText(d.min))
        }
        // contano le accese che registrano o riconoscono (come surveillanceStatus)
        let watching = running && (cams.contains { $0.on && $0.ready && $0.works } || !runningSchedules.isEmpty)
        updateNotifyLine(root, watching: watching)
        // quattro icone: attiva / attiva con un problema / ferma / programma spento (anche il bot non risponde)
        let trouble = !notResponding.isEmpty || !neverSeen.isEmpty || !notAnalyzing.isEmpty || alertsBlocked || diskLow != nil
        let sym = configMissing || crashing || (!loaded && !starting) ? "exclamationmark.triangle.fill"
            : !running ? "hourglass" : !watching ? "video.slash" : trouble ? "exclamationmark.triangle.fill" : "video.fill"
        let img = NSImage(systemSymbolName: sym, accessibilityDescription: st.0)
            ?? NSImage(systemSymbolName: watching ? "video.fill" : "video.slash", accessibilityDescription: st.0)
        img?.isTemplate = true
        item.button?.image = img
        item.button?.toolTip = "SentiaVMS: " + (configMissing ? L("impostazioni illeggibili") : crashing ? L("il programma si interrompe all'avvio")
                                             : !loaded && !starting ? L("sorveglianza non in funzione (anche Telegram non risponde)")
                                             : watching ? L("sorveglianza attiva") : running ? L("sorveglianza ferma")
                                             : L("il programma sta ripartendo (per ora anche Telegram non risponde)"))
            + (notResponding.isEmpty ? "" : " · " + (notResponding.count == 1 ? L("%@ non risponde", notResponding[0])
                                                                               : L("%@ non rispondono", notResponding.joined(separator: ", "))))
            + (neverSeen.isEmpty ? "" : " · " + (neverSeen.count == 1 ? L("%@ non manda video", neverSeen[0])
                                                                       : L("%@ non mandano video", neverSeen.joined(separator: ", "))))
            + (notAnalyzing.isEmpty || !running ? "" : " · " + L("riconoscimento non partito su %@", namesJoin(notAnalyzing)))
            + (watching && alertsBlocked ? " · " + L("nessun avviso può partire") : "")
            + (diskLow == nil ? "" : " · " + L("disco quasi pieno"))
            + (todo > 0 ? " · " + L("%lld da classificare nell'analisi forense", todo) : "")
            + (updates.model.available == nil ? "" : " · " + L("aggiornamento disponibile"))
        // promemoria: numero arancione accanto all'icona finche' ci sono rilevazioni da classificare
        // versione in fondo al menu; con un aggiornamento pubblicato: pallino sulla voce e accanto all'icona
        let newVersion = updates.model.available?.version
        let dot = NSAttributedString(string: "●", attributes: [.foregroundColor: NSColor.systemBlue, .font: NSFont.systemFont(ofSize: 9)])
        if let v = newVersion {
            let t = NSMutableAttributedString(attributedString: dot)
            t.append(NSAttributedString(string: " " + L("Aggiornamento disponibile: versione %@…", v), attributes: [.font: NSFont.menuFont(ofSize: 0)]))
            versionItem.attributedTitle = t
        } else {
            versionItem.attributedTitle = nil
            versionItem.title = updates.model.current.isEmpty ? L("Aggiornamenti…") : "SentiaVMS \(updates.model.current)"
        }
        let mark = NSMutableAttributedString()
        if todo > 0 {
            mark.append(NSAttributedString(string: " \(todo)", attributes: [
                .foregroundColor: NSColor.systemOrange, .font: NSFont.monospacedDigitSystemFont(ofSize: 12, weight: .bold)]))
        }
        if newVersion != nil { mark.append(NSAttributedString(string: " ")); mark.append(dot) }
        item.button?.imagePosition = mark.length > 0 ? .imageLeft : .imageOnly
        if todo > 0 {
            forensicItem.attributedTitle = NSAttributedString(string: L("Analisi forense… (%lld da classificare)", todo),
                attributes: [.foregroundColor: NSColor.systemOrange, .font: NSFont.menuFont(ofSize: 0)])
        } else {
            forensicItem.attributedTitle = nil
            forensicItem.title = L("Analisi forense…")
        }
        item.button?.attributedTitle = mark
    }

    /// Riga «Avvisi»: la casa e' avvisata davvero? Stessa frase del bot senza programmazioni (alertReadinessSummary = notifiche.readiness_summary).
    /// Solo con il programma acceso; con la sorveglianza ferma e tutto spento non si ripete «nessun avviso».
    /// Un clic apre il riepilogo degli avvisi nelle Impostazioni.
    private func updateNotifyLine(_ root: JNode?, watching: Bool) {
        alertsBlocked = false
        guard let root, running, !starting else { notifyLine.isHidden = true; return }
        // versione 2 (2/12): una programmazione in corso accende solo le telecamere (programmazioni.overlay); cosa
        // inviano resta quello della loro scheda, quindi la prontezza si calcola con quelle telecamere accese
        var view = root
        if !runningSchedules.isEmpty {
            view = root.copy()
            for c in view.child("telecamere")?.children ?? [] {
                guard let n = c.child("nome")?.text, scheduleKeeping(cameraBaseName(n), root) != nil || scheduleKeeping(n, root) != nil else { continue }
                c.children.removeAll { $0.key == "attiva" }
                c.children.append(JNode(key: "attiva", kind: .bool, flag: true))
            }
        }
        let s = alertReadinessSummary(view)
        switch s.level {
        case "pronto": notifyLine.title = "   🔔 " + s.text
        case "parziale": notifyLine.title = "   ⚠️ " + s.text
        case "fermo":
            notifyLine.title = "   ⚠️ " + s.text
            alertsBlocked = true
        default:
            if s.text == L("Nessuna telecamera accesa ha avvisi scelti") { notifyLine.title = "   " + L("Avvisi: nessuno scelto sulle telecamere accese") }
            else { notifyLine.isHidden = true; return }      // tutte spente o nessuna telecamera: lo dice gia' la prima riga
        }
        notifyLine.isHidden = false
        notifyLine.action = #selector(openAlertsSummary)
    }

    /// Spazio libero del disco delle registrazioni (come recorder.py: shutil.disk_usage) contro la riserva, ogni minuto.
    private func checkDiskSpace() {
        guard Date().timeIntervalSince(diskCheckedAt) >= 60 else { return }
        diskCheckedAt = Date()
        let root = currentRoot()
        let raw = root?.child("spazio_libero_minimo_gb") ?? root?.child("min_free_gb")
        let minGB = raw.flatMap { Double($0.text) }.flatMap { $0 >= 0 ? $0 : nil } ?? 20    // come il servizio
        guard var free = (try? recordingsRoot().resourceValues(forKeys: [.volumeAvailableCapacityKey]))?.volumeAvailableCapacity
        else { diskLow = nil; return }
        // archivio dell'analisi su un altro disco: vale anche quello (sotto la riserva si sospende la raccolta dell'indagine)
        let archive = analysisRoot()
        if volumeID(archive).map({ !$0.isEqual(volumeID(recordingsRoot())) }) == true {
            var u = archive
            while !FileManager.default.fileExists(atPath: u.path) && u.path != "/" { u = u.deletingLastPathComponent() }
            if let f = (try? u.resourceValues(forKeys: [.volumeAvailableCapacityKey]))?.volumeAvailableCapacity { free = min(free, f) }
        }
        let gb = Double(free) / 1_073_741_824
        diskLow = gb < minGB ? (gb, minGB) : nil
    }

    @objc func openAlertsSummary() { settings.show(section: "avvisi") }

    /// Sottomenu e voci che dipendono dal config (all'apertura del menu e dopo un comando).
    func rebuildMenu() {
        let root = currentRoot()
        let cams = physicalCameras(root)
        // senza sottomenu la voce resta grigia
        camerasItem.submenu = cams.isEmpty ? nil : buildCamerasMenu(cams, root: root, running: running)
        camerasItem.isEnabled = !cams.isEmpty
        if let root {
            let a = alarmSummary(root)
            alarmLine.title = "   " + (a.level == 2 ? L("Allarme vero") : a.level == 1 ? L("Allarme in prova") : L("Centrale d'allarme non configurata"))
                // come alarm.py: senza Telegram configurato la conferma da Telegram e' ignorata (conto alla rovescia)
                + (a.level == 2 && (root.child("allarme_tuya")?.child("conferma_da_telegram")?.flag ?? false)
                   && alertChannelConfigured("telegram", root) ? L(": su conferma Telegram") : "")
            let pres = root.child("simulazione_presenza")?.child("attiva")?.flag ?? false
            presenceLine.title = "   " + (pres ? L("Simulazione presenza: attiva") : L("Simulazione presenza: spenta"))
        }
        // un clic porta alla pagina delle Impostazioni; con il file illeggibile le righe sono vecchie: non cliccabili
        alarmLine.action = root == nil ? nil : #selector(openAlarmSettings)
        presenceLine.action = root == nil ? nil : #selector(openPresenceSettings)
    }

    /// Telecamere accese che non mandano video, lette dal servizio (/carico, «collegate») al massimo ogni 15 s: da oltre
    /// un minuto se erano gia' collegate dall'ultimo avvio del servizio, da oltre 5 minuti se no (accesa senza riavvio,
    /// avvio lento dopo un riavvio). Testo diverso per quelle mai viste da quando il servizio e' acceso.
    /// Servizio che non risponde (riavvio): nessun giudizio. «collegate» ha i nomi del servizio (serviceCameraName).
    private func checkStreams(_ root: JNode?) {
        if !running { seenStreams = []; seenSinceStart = [] }
        let expected = running ? expectedStreams(root) : []
        // telecamere tenute da una programmazione: il servizio le legge con impostazioni diverse dal file, non si giudicano
        let analyzed = running ? expectedAnalysis(root).filter { scheduleKeeping(cameraBaseName($0), root) == nil } : []
        missingSince = missingSince.filter { expected.contains($0.key) }
        analysisMissingSince = analysisMissingSince.filter { analyzed.contains($0.key) }
        notAnalyzing = notAnalyzing.filter { analyzed.contains($0) }
        if expected.isEmpty { notResponding = []; neverSeen = []; return }
        notResponding = notResponding.filter { expected.contains($0) }
        neverSeen = neverSeen.filter { expected.contains($0) }
        guard !streamsInFlight, Date().timeIntervalSince(streamsCheckedAt) >= 15,
              let url = URL(string: "http://127.0.0.1:\(detectionPort)/carico") else { return }
        streamsCheckedAt = Date(); streamsInFlight = true
        var r = URLRequest(url: url); r.timeoutInterval = 2
        URLSession.shared.dataTask(with: r) { data, _, _ in
            let load = data.flatMap { try? JSONSerialization.jsonObject(with: $0) } as? [String: Any]
            let alive = load?["collegate"] as? [String]
            let analyzing = load?["camere_in_analisi"] as? [String]
            DispatchQueue.main.async { [weak self] in
                guard let self else { return }
                self.streamsInFlight = false
                guard let alive, self.running else { return }
                let now = Date()
                let on = Set(alive)
                self.seenStreams.formUnion(on)
                self.seenSinceStart.formUnion(on)
                for n in expected {
                    if on.contains(serviceCameraName(n)) { self.missingSince[n] = nil } else if self.missingSince[n] == nil { self.missingSince[n] = now }
                }
                let late = expected.filter { n in
                    self.missingSince[n].map { now.timeIntervalSince($0) >= (self.seenSinceStart.contains(serviceCameraName(n)) ? 60 : 300) } ?? false
                }
                let dropped = late.filter { self.seenStreams.contains(serviceCameraName($0)) }
                let never = late.filter { !self.seenStreams.contains(serviceCameraName($0)) }
                // riconoscimento non partito: il servizio prova a caricare il modello per ~10 minuti, poi rinuncia
                // (events.watch_camera). Si giudica dopo 12 minuti dall'avvio e 3 minuti di assenza continua da
                // «camere_in_analisi» (una riconnessione la toglie per poco), solo se il video arriva (altrimenti
                // lo dicono gia' le righe «non manda video» / «non risponde»).
                var noAnalysis = self.notAnalyzing
                if let analyzing {
                    let inAnalysis = Set(analyzing)
                    for n in analyzed {
                        if inAnalysis.contains(serviceCameraName(n)) { self.analysisMissingSince[n] = nil }
                        else if self.analysisMissingSince[n] == nil { self.analysisMissingSince[n] = now }
                    }
                    noAnalysis = now.timeIntervalSince(self.serviceSince) < 720 ? [] : analyzed.filter { n in
                        !late.contains(n) && (self.analysisMissingSince[n].map { now.timeIntervalSince($0) >= 180 } ?? false)
                    }
                }
                if dropped != self.notResponding || never != self.neverSeen || noAnalysis != self.notAnalyzing {
                    self.notResponding = dropped; self.neverSeen = never; self.notAnalyzing = noAnalysis; self.updateIcon()
                }
            }
        }.resume()
    }

    /// Riga di stato «La sorveglianza non è in funzione»: la si ricarica (stessa via dell'avvio dell'app).
    @objc func retryService() { ensureService() }

    @objc func openRecordings() { NSWorkspace.shared.open(recordingsRoot()) }
    @objc func openConfig() {
        NSWorkspace.shared.open([Paths.data("config.json")],
                                withApplicationAt: URL(fileURLWithPath: "/System/Applications/TextEdit.app"),
                                configuration: NSWorkspace.OpenConfiguration())
    }
    @objc func openLog() {
        NSWorkspace.shared.open([Paths.log("recorder.log")],
                                withApplicationAt: URL(fileURLWithPath: "/System/Applications/Utilities/Console.app"),
                                configuration: NSWorkspace.OpenConfiguration())
    }
    /// Errori dell'avvio (uscita d'errore del servizio, launchd.err.log); se manca, il registro del programma.
    @objc func openStartupLog() {
        let err = Paths.log("launchd.err.log")
        let f = FileManager.default.fileExists(atPath: err.path) ? err : Paths.log("recorder.log")
        NSWorkspace.shared.open([f], withApplicationAt: URL(fileURLWithPath: "/System/Applications/Utilities/Console.app"),
                                configuration: NSWorkspace.OpenConfiguration())
    }
    @objc func openAlarmSettings() { settings.show(section: "sec:allarme_tuya") }
    @objc func openPresenceSettings() { settings.show(section: "sec:simulazione_presenza") }
    /// Chi decide l'uscita vera: «Esci da SentiaVMS…» a lavoro finito (reallyQuit) e la fine della sessione (uscita,
    /// riavvio o spegnimento del Mac: kAEQuitReason), come prima, con la domanda delle modifiche non salvate. ⌘Q, «Esci»
    /// dal Dock o dal selettore delle app (anche senza evento Apple) = chiudere la finestra (closeUIRequested).
    func applicationShouldTerminate(_ sender: NSApplication) -> NSApplication.TerminateReply {
        if reallyQuit { return .terminateNow }
        let ev = NSAppleEventManager.shared().currentAppleEvent
        let sessionEnd = sessionEnding || (ev.map { $0.eventClass == AEEventClass(kCoreEventClass) && $0.eventID == AEEventID(kAEQuitApplication)
                                  && $0.attributeDescriptor(forKeyword: AEKeyword(kAEQuitReason)) != nil } ?? false)
        if !sessionEnd {
            if quitPhase == .none { DispatchQueue.main.async { self.closeUIRequested() } }
            return .terminateCancel
        }
        if settings.model?.dirty == true, main.window != nil {
            main.raise()     // con modifiche non salvate la pagina mostrata e' per forza Impostazioni
            // stessa domanda della chiusura della finestra (runModal: la risposta arriva prima di proseguire)
            if !settings.confirmLeave(closing: true) { return .terminateCancel }
        }
        return .terminateNow
    }

    func applicationWillTerminate(_ n: Notification) { setUnsavedMarker(false); assistant.stopProcess() }

    /// Clic sull'icona nel Dock (o nuovo avvio dell'app): la finestra unica sulla pagina in cui era.
    func applicationShouldHandleReopen(_ sender: NSApplication, hasVisibleWindows flag: Bool) -> Bool {
        showMainWindow()
        return true
    }

    /// Finestra unica sulla pagina ricordata (la Live view staccata nella sua finestra).
    func showMainWindow() {
        cancelQuit()     // riaperta durante un'uscita: si resta (Lifecycle.swift)
        if main.window != nil { main.raise(); return }
        switch main.page {
        case .live: main.show(.live)
        case .events: browser.show()
        case .forensic: forensic.show()
        case .assistant: main.show(.assistant)
        case .settings: settings.show()
        }
    }

    /// Le Impostazioni salvano soltanto (2/12, l'autore): il servizio si accorge da solo del file cambiato e mette in uso
    /// le sole modifiche (recorder.Cameras), senza riavvii chiesti dall'app.
    lazy var settings = SettingsPageController(configPath: Paths.data("config.json"))
    /// finestra unica con il menu a sinistra (MainWindow.swift): le voci che aprivano una finestra aprono la sua pagina
    let main = MainWindowController()
    @objc func openSettings() { settings.show() }
    @objc func openDisk() { settings.show(section: "spazio") }

    let live = LiveController()
    @objc func openLive() { live.show() }
    var chooserWindow: NSWindow?
    let install = InstallController()

    let report = ReportController()
    @objc func openReport() { report.show() }
    /// manuale utente in PDF (Resources/manuale nell'app, manuale/ nei sorgenti), aperto con l'app predefinita
    @objc func openManual() {
        let dir = (Paths.inApp ? Paths.resources : Paths.code).appendingPathComponent("manuale")
        let tradotto = dir.appendingPathComponent("\(currentInterfaceLanguage)/SentiaVMS_Manual.pdf")   // altre lingue
        let pdf = FileManager.default.fileExists(atPath: tradotto.path) ? tradotto : dir.appendingPathComponent("SentiaVMS_Manuale.pdf")
        if FileManager.default.fileExists(atPath: pdf.path) { NSWorkspace.shared.open(pdf) } else { NSSound.beep() }
    }
    @objc func openInstall() { install.show { [weak self] in self?.ensureService() } }
    /// Aiuto › «Avvertenze legali»: il testo da rileggere (Disclaimer.swift).
    let disclaimerWindow = DisclaimerWindowController()
    @objc func openDisclaimer() { disclaimerWindow.show() }
    /// Avvertenze legali non accettate (prima installazione o testo cambiato da un aggiornamento): l'assistente sul passo
    /// delle avvertenze, se non e' gia' aperto; se il resto e' gia' pronto mostra solo quello. Accettate, la sorveglianza parte.
    func askDisclaimer() {
        if install.window?.isVisible == true { return }
        let only = InstallController.setupDone && install.model.requiredReady
        install.show(step: InstallModel.Step.disclaimer.rawValue, onlyDisclaimer: only) { [weak self] in self?.ensureService() }
    }
    /// Dalle Impostazioni: scaricare l'altro modello (l'assistente si apre sulla scelta, gia' fatta).
    func openInstallFor(choice: String) {
        install.show(step: InstallModel.Step.features.rawValue, choice: choice) { [weak self] in self?.ensureService() }
    }
    let browser = BrowserPageController()
    @objc func openBrowser() { browser.show() }
    let forensic = ForensicPageController()
    /// chat con l'assistente (Assistant.swift): agente e modello in un processo a parte, chiuso con l'app
    let assistant = AssistantController()
    @objc func openForensic() { forensic.show() }

    func alert(_ title: String, _ text: String) {
        let a = NSAlert()
        a.messageText = title
        a.informativeText = text
        NSApp.activate(ignoringOtherApps: true)
        a.runModal()
    }
}

// --prontezza [config]: prontezza degli avvisi in JSON, uguale a `notifiche.py --prontezza` (prove/prova_prontezza.py)
if let i = CommandLine.arguments.firstIndex(of: "--prontezza") {
    let a = CommandLine.arguments
    let path = i + 1 < a.count && !a[i + 1].hasPrefix("--") ? a[i + 1]
        : (ProcessInfo.processInfo.environment["SENTIAVMS_CONFIG"] ?? Paths.data("config.json").path)
    exit(printAlertReadiness(configPath: URL(fileURLWithPath: path)))
}
if CommandLine.arguments.contains("--verifica-dipendenze") {
    exit(verifyDependencies(configPath: Paths.data("config.json")))
}
// solo per le prove: --prova-pulizia <cartella in /private/tmp> sposta nel Cestino tutto tranne oggi (senza servizio)
if let i = CommandLine.arguments.firstIndex(of: "--prova-pulizia"), i + 1 < CommandLine.arguments.count {
    let dir = URL(fileURLWithPath: CommandLine.arguments[i + 1]).standardizedFileURL
    guard dir.path.hasPrefix("/private/tmp/") || dir.path.hasPrefix("/tmp/") else { print("solo cartelle in /private/tmp"); exit(1) }
    let s = DiscoScanner.scan(root: dir, program: dir.appendingPathComponent("CODE"), known: [], minFreeGB: 20)
    let sel = DiscoSelection(period: .exceptToday).matches(s)
    print("prima:", s.entries.map { "\($0.cam) \($0.kind.title) \(discoDay($0.day)) \($0.files) file" }.sorted().joined(separator: " | "))
    let r = discoMoveToTrash(today: [], rest: sel, stopService: false, root: dir.path, code: dir.appendingPathComponent("CODE").path,
                             flag: StopFlag()) { _, _ in }
    let after = DiscoScanner.scan(root: dir, program: dir.appendingPathComponent("CODE"), known: [], minFreeGB: 20)
    print("spostati \(r.files) file, \(discoSize(r.bytes)), errori \(r.failed)")
    print("dopo:", after.entries.map { "\($0.cam) \($0.kind.title) \(discoDay($0.day))" }.sorted().joined(separator: " | "))
    exit(0)
}
// solo per le prove: --prova-aggiornamenti <file JSON di una versione> [versione installata] stampa cosa leggerebbe l'app
if let i = CommandLine.arguments.firstIndex(of: "--prova-aggiornamenti"), i + 1 < CommandLine.arguments.count {
    let mine = i + 2 < CommandLine.arguments.count ? CommandLine.arguments[i + 2] : "0"
    let lang = CommandLine.arguments.contains("--inglese") ? "en" : "it"
    if let d = try? Data(contentsOf: URL(fileURLWithPath: CommandLine.arguments[i + 1])), let r = parseRelease(d, language: lang, allowLocal: true) {
        let o: [String: Any] = ["versione": r.version, "nuova": versionNewer(r.version, than: mine), "novita": r.highlights,
                                "pacchetto": r.package.absoluteString, "sha256": r.sha256, "dimensione": r.size]
        print(String(data: try! JSONSerialization.data(withJSONObject: o, options: [.prettyPrinted, .sortedKeys, .withoutEscapingSlashes]), encoding: .utf8)!)
    } else { print("non valida") }
    exit(0)
}
// solo per le prove: --prova-grafico <file> apre una finestra con i blocchi ```grafico della chat (un JSON o un elenco
// di JSON), come li mostra la pagina «Assistente»; non avvia il programma ne' tocca l'app in funzione
if let i = CommandLine.arguments.firstIndex(of: "--prova-grafico"), i + 1 < CommandLine.arguments.count,
   let data = FileManager.default.contents(atPath: CommandLine.arguments[i + 1]),
   let any = try? JSONSerialization.jsonObject(with: data) {
    let list = (any as? [Any] ?? [any]).compactMap { try? JSONSerialization.data(withJSONObject: $0) }
        .compactMap { String(data: $0, encoding: .utf8) }
    let app = NSApplication.shared
    app.setActivationPolicy(.regular)
    if CommandLine.arguments.contains("--chiaro") { app.appearance = NSAppearance(named: .aqua) }
    let w = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 780, height: 860),
                     styleMask: [.titled, .closable, .resizable, .miniaturizable], backing: .buffered, defer: false)
    w.title = "Grafici della chat (prova)"
    w.contentView = NSHostingView(rootView: ScrollView {
        VStack(spacing: 16) { ForEach(list.indices, id: \.self) { ChartBlock(json: list[$0]) } }.padding(20)
    })
    w.center(); w.makeKeyAndOrderFront(nil)
    final class Close: NSObject, NSWindowDelegate { func windowWillClose(_ n: Notification) { exit(0) } }
    let d = Close(); w.delegate = d
    app.activate(ignoringOtherApps: true)
    withExtendedLifetime(d) { app.run() }
    exit(0)
}
if let i = CommandLine.arguments.firstIndex(of: "--esporta-icona"), i + 1 < CommandLine.arguments.count {
    exit(exportIconset(to: URL(fileURLWithPath: CommandLine.arguments[i + 1])))   // usato da installa.sh
}
// solo per le prove: --prova-menu-sorveglianza stampa il sottomenu «Telecamere» costruito dal config (nessun cambio),
// con il programma acceso e spento
if CommandLine.arguments.contains("--prova-menu-sorveglianza") {
    let a = App()
    let root = readConfigRoot()
    let cams = physicalCameras(root)
    let on = serviceRunning()
    print(a.surveillanceStatus(cams, running: on))
    for running in [on, !on] {
        print("== Telecamere (programma " + (running ? "acceso" : "spento") + ")")
        for i in a.buildCamerasMenu(cams, root: root, running: running).items {
            print(i.isSeparatorItem ? "  ---" : "  \(i.state == .on ? "✓" : " ") \(i.title)\(i.isEnabled ? "" : "  (grigia)")")
        }
    }
    exit(0)
}
// solo per le prove: --prova-menu-icona stampa il menu dell'icona intero (voci, sottomenu, grigie), senza cambiare niente
if CommandLine.arguments.contains("--prova-menu-icona") {
    let a = App()
    a.buildMenu()
    a.refresh()
    func dump(_ m: NSMenu, _ indent: String) {
        for i in m.items {
            if i.isSeparatorItem { print(indent + "---"); continue }
            if i.isHidden { continue }
            print(indent + (i.state == .on ? "✓ " : "") + i.title + (i.isEnabled && (i.action != nil || i.submenu != nil) ? "" : "  (non cliccabile)")
                  + (i.submenu != nil ? "  ›" : ""))
            if let sub = i.submenu { dump(sub, indent + "    ") }
        }
    }
    dump(a.menu, "")
    exit(0)
}
// Una sola istanza per identita' dell'app (local.sentiavms.app; un binario di prova senza identita' non cerca mai
// l'altra, e nemmeno una copia avviata con le opzioni di prova): un secondo avvio porta davanti la finestra di quella in
// funzione ed esce.
let showMainWindowNotification = Notification.Name((Bundle.main.bundleIdentifier ?? "local.sentiavms.app") + ".mostra-finestra")
if let id = Bundle.main.bundleIdentifier, !CommandLine.arguments.dropFirst().contains(where: { $0.hasPrefix("--") }),  // prove: mai
   let other = NSRunningApplication.runningApplications(withBundleIdentifier: id).first(where: { $0.processIdentifier != getpid() }) {
    DistributedNotificationCenter.default().postNotificationName(showMainWindowNotification, object: nil, userInfo: nil,
                                                                 deliverImmediately: true)
    other.activate()
    exit(0)
}
let app = NSApplication.shared
app.applicationIconImage = makeAppIcon(512)   // icona nel Dock quando si aprono Impostazioni o Live view
let delegate = App()
app.delegate = delegate
app.setActivationPolicy(.accessory)
app.run()
