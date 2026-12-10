// Assistente di installazione (9/12, pacchetto pubblico): parte da solo al primo avvio e ogni volta che non e' tutto
// pronto (modelli indispensabili mancanti, o passi dell'assistente mai completati su questo Mac: InstallController
// .setupDone); un aggiornamento che non chiede niente di nuovo non lo mostra. Spiega i permessi di macOS e guida
// l'utente a scaricare i modelli dalle fonti ufficiali (scarica_modelli.py: elenco modelli.json, ripresa, verifica dei file).
// Finche' non ha finito la sorveglianza non parte. Con l'installazione dai sorgenti (modelli dentro l'app) non compare.
// Avvertenze legali (10/12, Disclaimer.swift): secondo passo, con due spunte; senza l'accettazione della versione attuale
// del testo la sorveglianza non parte. A chi aggiorna e ha gia' tutto il resto si mostra SOLO quel passo (onlyDisclaimer).
// Prova: SentiaVMS --installazione [--installazione-passo N] su una copia, con SENTIAVMS_MODELLI su una cartella di prova.
// Passi (N): 0 benvenuto, 1 avvertenze, 2 permessi, 3 funzioni, 4 licenze dei modelli, 5 download, 6 fine.
import AppKit
import SwiftUI
import WebKit

struct InstallGroup: Identifiable {
    struct Item: Identifiable { let id = UUID(); let name, author, license, page: String }
    let id, title, text, warning: String
    var required: Bool
    let installed, replaces: Bool
    var choice = ""              // gruppi «a scelta» (il modello grande o quello piccolo): ne serve uno solo
    let bytes, toDownload: Int64
    let items: [Item]
}

/// Una misura del modello della seconda verifica e dell'assistente (modelli.json, gruppi con «scelta»).
struct InstallChoice: Identifiable {
    let id, group, title, text: String
    let memoryMin, memoryMac: Int
    let memoryOK, installed: Bool
    let bytes: Int64

    static func list(_ d: [String: Any]) -> [InstallChoice] {
        (d["scelte"] as? [[String: Any]] ?? []).map { c in
            InstallChoice(id: c["id"] as? String ?? "", group: c["gruppo"] as? String ?? "", title: c["titolo"] as? String ?? "",
                          text: c["descrizione"] as? String ?? "", memoryMin: c["memoria_minima_gb"] as? Int ?? 0,
                          memoryMac: c["memoria_mac_gb"] as? Int ?? 0,
                          memoryOK: c["memoria_ok"] as? Bool ?? true, installed: c["installato"] as? Bool ?? false,
                          bytes: (c["byte"] as? NSNumber)?.int64Value ?? 0)
        }
    }
}

/// Le risorse di questo Mac e il modello consigliato (scarica_modelli.py --stato: «mac», «consiglio»).
struct MacAdvice {
    var line = ""            // «Apple M3 · 24 GB di memoria · 8 core · grafica 10 core»
    var text = ""            // il consiglio a parole
    var choice = ""          // la scelta consigliata («» = nessuna va bene)

    init() {}
    init(_ d: [String: Any]) {
        let m = d["mac"] as? [String: Any] ?? [:]
        var parts: [String] = []
        if let p = m["processore"] as? String, !p.isEmpty { parts.append(p) }
        parts.append(L("%lld GB di memoria", d["memoria_gb"] as? Int ?? 0))
        if let c = m["core"] as? Int, c > 0 { parts.append(L("processore a %lld core", c)) }
        if let g = m["core_grafica"] as? Int, g > 0 { parts.append(L("grafica a %lld core", g)) }
        line = parts.joined(separator: " · ")
        let c = d["consiglio"] as? [String: Any] ?? [:]
        text = c["testo"] as? String ?? ""
        choice = c["scelta"] as? String ?? ""
    }
}

/// Riquadro «Il tuo Mac» con il consiglio: uguale nell'assistente di installazione e nelle Impostazioni.
struct MacAdviceBox: View {
    let advice: MacAdvice
    var body: some View {
        HStack(alignment: .top, spacing: 10) {
            Image(systemName: advice.choice.isEmpty ? "exclamationmark.triangle.fill" : "desktopcomputer")
                .font(.title3).foregroundStyle(advice.choice.isEmpty ? warningColor : Color.accentColor)
            VStack(alignment: .leading, spacing: 2) {
                Text(verbatim: L("Il tuo Mac: %@", advice.line)).font(.callout).foregroundStyle(.secondary)
                Text(verbatim: advice.text).fixedSize(horizontal: false, vertical: true)
            }
        }
    }
}

func installSize(_ b: Int64) -> String {
    let f = ByteCountFormatter(); f.countStyle = .file; f.allowedUnits = b >= 1_000_000_000 ? [.useGB] : [.useMB]
    return f.string(fromByteCount: max(b, 0))
}

final class InstallModel: ObservableObject {
    enum Step: Int { case welcome, disclaimer, permissions, features, licenses, download, done }
    enum NetState { case unknown, asking, ok, denied, offline }
    @Published var step: Step = .welcome
    @Published var loading = true
    @Published var allGroups: [InstallGroup] = []
    @Published var choices: [InstallChoice] = []
    @Published var choice = ""           // modello scelto in questa finestra
    @Published var savedChoice = ""      // modello scritto nelle impostazioni
    @Published var advice = MacAdvice()
    @Published var freed: String?        // esito di «Libera spazio» nell'ultima pagina
    /// Un modello a scelta installato ma non piu' usato (dopo un cambio): si puo' togliere per liberare spazio.
    var unused: InstallChoice? { choices.first { $0.id != savedChoice && $0.installed } }
    func freeUnused() {
        guard let u = unused else { return }
        runAppScript("scarica_modelli.py", ["--elimina", u.id], timeout: 300) { [weak self] obj in
            let d = obj as? [String: Any]
            self?.freed = (d?["errore"] as? String) ?? L("Spazio liberato: %@.", installSize((d?["byte"] as? NSNumber)?.int64Value ?? 0))
            self?.reload()
        }
    }
    /// I gruppi da mostrare: quelli comuni e, fra i modelli a scelta, solo quello scelto (che serve sempre).
    var groups: [InstallGroup] {
        allGroups.filter { $0.choice.isEmpty || $0.choice == choice }.map { g in
            var g = g; if !g.choice.isEmpty { g.required = true }; return g
        }
    }
    @Published var chosen: Set<String> = []
    @Published var accepted = false
    // avvertenze legali: due spunte distinte (in Italia le limitazioni di responsabilita' vanno approvate a parte)
    @Published var noticeRead = false
    @Published var noticeLiability = false
    /// Si mostra solo il passo delle avvertenze (aggiornamento che ha cambiato il testo, il resto e' gia' pronto).
    @Published var onlyDisclaimer = false
    var noticeOK: Bool { noticeRead && noticeLiability }
    @Published var token = ""
    @Published var memoryGB = 0
    @Published var memoryMinGB = 0
    @Published var memoryOK = true
    @Published var appleSilicon = true
    @Published var freeBytes: Int64 = 0
    @Published var marginBytes: Int64 = 0
    @Published var folder = ""
    // download
    @Published var running = false
    @Published var done: Int64 = 0
    @Published var total: Int64 = 0
    @Published var speed: Int64 = 0
    @Published var currentFile = ""
    @Published var failure: String?
    @Published var manual: (page: String, path: String, name: String)?   // file che il sito non lascia scaricare da solo
    @Published var importError: String?
    @Published var net: NetState = .unknown
    private var netTries = 0
    private var process: Process?
    var finished: () -> Void = {}

    var toDownload: Int64 { groups.filter { chosen.contains($0.id) }.map(\.toDownload).reduce(0, +) }
    var enoughDisk: Bool { freeBytes >= toDownload + marginBytes }
    var canRun: Bool { appleSilicon && memoryOK }
    var requiredReady: Bool { !groups.isEmpty && groups.filter(\.required).allSatisfy(\.installed) }

    func reload(then: (() -> Void)? = nil) {
        runAppScript("scarica_modelli.py", ["--stato"], timeout: 60) { [weak self] obj in
            guard let self else { return }
            self.loading = false
            guard let d = obj as? [String: Any] else { self.failure = scriptErrorText("scarica_modelli.py") ?? L("Non riesco a leggere l'elenco dei modelli."); return }
            self.memoryGB = d["memoria_gb"] as? Int ?? 0
            self.memoryMinGB = d["memoria_minima_gb"] as? Int ?? 0
            self.memoryOK = d["memoria_ok"] as? Bool ?? true
            self.appleSilicon = d["apple_silicon"] as? Bool ?? true
            self.freeBytes = (d["spazio_libero"] as? NSNumber)?.int64Value ?? 0
            self.marginBytes = (d["margine_disco"] as? NSNumber)?.int64Value ?? 0
            self.folder = d["cartella"] as? String ?? ""
            let first = self.allGroups.isEmpty
            self.savedChoice = d["scelta"] as? String ?? ""
            self.choices = InstallChoice.list(d)
            self.advice = MacAdvice(d)
            if first {
                // di serie il modello delle impostazioni, se c'e' gia'; altrimenti quello consigliato per questo Mac
                let wanted = ProcessInfo.processInfo.environment["SENTIAVMS_PROVA_SCELTA"]
                    ?? (self.choices.first { $0.id == self.savedChoice }?.installed == true || self.advice.choice.isEmpty
                        ? self.savedChoice : self.advice.choice)
                self.choice = self.choices.first { $0.id == wanted && $0.memoryOK }?.id
                    ?? self.choices.first(where: \.memoryOK)?.id ?? wanted
            }
            self.allGroups = (d["gruppi"] as? [[String: Any]] ?? []).map { g in
                InstallGroup(id: g["id"] as? String ?? "", title: g["titolo"] as? String ?? "", text: g["descrizione"] as? String ?? "",
                             warning: g["avviso"] as? String ?? "", required: g["obbligatorio"] as? Bool ?? false,
                             installed: g["installato"] as? Bool ?? false,
                             replaces: g["sostituisce"] as? Bool ?? false, choice: g["scelta"] as? String ?? "",
                             bytes: (g["byte"] as? NSNumber)?.int64Value ?? 0, toDownload: (g["da_scaricare"] as? NSNumber)?.int64Value ?? 0,
                             items: (g["elementi"] as? [[String: Any]] ?? []).map {
                                 .init(name: $0["nome"] as? String ?? "", author: $0["autore"] as? String ?? "",
                                       license: $0["licenza"] as? String ?? "", page: $0["pagina"] as? String ?? "")
                             })
            }
            if first { self.chosen = Set(self.allGroups.map(\.id)) }     // di serie tutte le funzioni
            then?()
        }
    }

    func pick(_ c: InstallChoice) {
        guard c.memoryOK, !running else { return }
        choice = c.id
        chosen.insert(c.group)
    }

    /// Il modello scelto, una volta installato, va scritto nelle impostazioni: il programma lo mette in uso da solo.
    func commitChoice(then: @escaping () -> Void) {
        guard !choice.isEmpty, choice != savedChoice, choices.first(where: { $0.id == choice })?.installed == true else { then(); return }
        runAppScript("scarica_modelli.py", ["--scegli", choice], timeout: 60) { [weak self] obj in
            guard let self else { return }
            if let e = (obj as? [String: Any])?["errore"] as? String { self.failure = e; return }
            if (obj as? [String: Any])?["scelta"] as? String == nil {
                self.failure = scriptErrorText("scarica_modelli.py") ?? L("Non riesco a salvare la scelta del modello."); return
            }
            self.savedChoice = self.choice
            then()
        }
    }

    func toggle(_ g: InstallGroup) {
        guard !g.required else { return }
        if chosen.contains(g.id) { chosen.remove(g.id) } else { chosen.insert(g.id) }
    }

    // MARK: permesso «Rete locale»
    /// macOS chiede il permesso la prima volta che un programma si collega a un apparecchio della rete di casa. Lo
    /// chiede due volte: per l'app (Live view, ricerca delle telecamere) e per il programma di sorveglianza che gira
    /// in sottofondo. Qui si provocano entrambe le richieste ADESSO, mentre l'assistente spiega cosa premere, e si
    /// verifica l'esito collegandosi al router (poi si riprova da soli per un minuto, finche' l'utente risponde).
    func askNetwork() {
        net = .asking; netTries = 0
        probeNetwork()
    }

    private func probeNetwork() {
        netTries += 1
        DispatchQueue.global().async {
            let own = localNetworkProbe()
            var service = "ok"                                   // programma spento o senza risposta: non decide
            if let u = URL(string: "http://127.0.0.1:47811/rete"), let d = try? Data(contentsOf: u),
               let j = try? JSONSerialization.jsonObject(with: d) as? [String: Any], let e = j["esito"] as? String { service = e }
            DispatchQueue.main.async {
                guard self.net == .asking else { return }
                if own == "senza_rete" { self.net = .offline; return }
                if own == "ok" && service != "negato" { self.net = .ok; return }
                if self.netTries >= 30 { self.net = .denied; return }
                DispatchQueue.main.asyncAfter(deadline: .now() + 2) { if self.net == .asking { self.probeNetwork() } }
            }
        }
    }

    // MARK: download
    func start() {
        guard !running else { return }
        failure = nil; manual = nil; importError = nil
        running = true; step = .download
        let p = Process()
        p.executableURL = Paths.python
        p.arguments = ["-I", Paths.script("scarica_modelli.py").path, "--scarica", groups.map(\.id).filter(chosen.contains).joined(separator: ",")]
        var env = ProcessInfo.processInfo.environment
        let t = token.trimmingCharacters(in: .whitespacesAndNewlines)
        if !t.isEmpty { env["HF_TOKEN"] = t }      // solo in memoria, mai salvato
        p.environment = env
        let out = Pipe()
        p.standardOutput = out; p.standardError = FileHandle.nullDevice
        var buffer = Data()
        out.fileHandleForReading.readabilityHandler = { [weak self] h in
            let d = h.availableData
            if d.isEmpty { h.readabilityHandler = nil; return }
            buffer.append(d)
            while let nl = buffer.firstIndex(of: 10) {
                let line = buffer.subdata(in: buffer.startIndex..<nl)
                buffer.removeSubrange(buffer.startIndex...nl)
                if let e = try? JSONSerialization.jsonObject(with: line) as? [String: Any] {
                    DispatchQueue.main.async { self?.event(e) }
                }
            }
        }
        p.terminationHandler = { [weak self] _ in
            DispatchQueue.main.async {
                guard let self else { return }
                self.process = nil
                self.running = false
                self.reload { if self.failure == nil && self.manual == nil && self.chosenReady { self.commitChoice { self.step = .done } } }
            }
        }
        do { try p.run(); process = p } catch { running = false; failure = L("Non riesco ad avviare il download.") }
    }

    var chosenReady: Bool { groups.filter { chosen.contains($0.id) }.allSatisfy(\.installed) }

    func pause() { process?.terminate() }

    private func event(_ e: [String: Any]) {
        switch e["evento"] as? String {
        case "inizio": total = (e["totale"] as? NSNumber)?.int64Value ?? 0; done = 0
        case "avanzamento", "file":
            done = (e["fatti"] as? NSNumber)?.int64Value ?? done
            if let s = (e["velocita"] as? NSNumber)?.int64Value, s > 0 { speed = s }
            currentFile = groups.first { $0.id == e["gruppo"] as? String }?.title ?? ""
        case "errore":
            let code = e["codice"] as? String ?? ""
            if (code == "pagina" || code == "accesso"), let page = e["pagina"] as? String, let path = e["percorso"] as? String {
                if manual == nil { manual = (page, path, e["file"] as? String ?? "") }
            } else if code == "spazio" {
                failure = L("Sul disco non c'è abbastanza spazio libero per i modelli scelti.")
            } else if code == "rete" {
                failure = L("Il collegamento a Internet si è interrotto. Quello che è già stato scaricato resta: premi «Riprendi».")
            } else {
                failure = e["testo"] as? String ?? L("Download non riuscito.")
            }
        default: break
        }
    }

    /// Il file scaricato a mano (dalla pagina aperta nell'assistente o scelto dall'utente): verificato e messo al suo posto.
    func importFile(_ url: URL) {
        guard let m = manual else { return }
        importError = nil
        runAppScript("scarica_modelli.py", ["--importa", m.path, url.path], timeout: 600) { [weak self] obj in
            guard let self else { return }
            if url.deletingLastPathComponent().lastPathComponent.hasPrefix("sentiavms-installazione-") {
                try? FileManager.default.removeItem(at: url.deletingLastPathComponent())     // copia temporanea della pagina
            }
            if (obj as? [String: Any])?["ok"] as? Bool == true {
                self.manual = nil
                self.start()          // riprende con quello che manca
            } else {
                self.importError = (obj as? [String: Any])?["testo"] as? String ?? L("Non riesco a usare questo file.")
            }
        }
    }
}

// MARK: - rete locale
/// L'app raggiunge la rete locale? Stessa prova del programma (anteprima.local_network): collegarsi al router.
/// "ok" (collegato o porta chiusa: la rete si raggiunge), "negato" (nessuna strada: permesso non dato), "senza_rete".
func localNetworkProbe() -> String {
    let p = Process(); let out = Pipe()
    p.executableURL = URL(fileURLWithPath: "/sbin/route"); p.arguments = ["-n", "get", "default"]
    p.standardOutput = out; p.standardError = FileHandle.nullDevice
    guard (try? p.run()) != nil else { return "senza_rete" }
    let text = String(decoding: out.fileHandleForReading.readDataToEndOfFile(), as: UTF8.self); p.waitUntilExit()
    guard let gw = text.split(separator: "\n").map({ $0.trimmingCharacters(in: .whitespaces) }).first(where: { $0.hasPrefix("gateway:") })?
        .dropFirst("gateway:".count).trimmingCharacters(in: .whitespaces), !gw.isEmpty, !gw.contains(":") else { return "senza_rete" }
    var verdict = "incerto"
    for port in [80, 443, 53] {
        let fd = socket(AF_INET, SOCK_STREAM, 0)
        guard fd >= 0 else { continue }
        var tv = timeval(tv_sec: 1, tv_usec: 500_000)
        setsockopt(fd, SOL_SOCKET, SO_SNDTIMEO, &tv, socklen_t(MemoryLayout<timeval>.size))
        var addr = sockaddr_in(); addr.sin_family = sa_family_t(AF_INET); addr.sin_port = in_port_t(port).bigEndian
        inet_pton(AF_INET, gw, &addr.sin_addr)
        let r = withUnsafePointer(to: &addr) { $0.withMemoryRebound(to: sockaddr.self, capacity: 1) { connect(fd, $0, socklen_t(MemoryLayout<sockaddr_in>.size)) } }
        let e = errno
        close(fd)
        if r == 0 || e == ECONNREFUSED { verdict = "ok" }
        else if e == EHOSTUNREACH || e == ENETUNREACH || e == EPERM || e == EACCES { verdict = "negato" }
        if verdict != "incerto" { break }
    }
    return verdict == "incerto" ? "ok" : verdict            // router muto su tutte le porte: non e' un divieto
}

// MARK: - primo avvio di un'app scaricata
/// L'app non ha la firma a pagamento di Apple: la prima volta macOS la blocca e l'utente la abilita da Impostazioni di
/// Sistema › Privacy e sicurezza › «Apri comunque». Da li' in poi pensa a tutto l'app: toglie da se' il segno «scaricato
/// da Internet» che macOS mette su ogni file del pacchetto (Python, ffmpeg, librerie), altrimenti il programma di
/// sorveglianza, avviato in sottofondo, potrebbe essere bloccato a sua volta. Falso = l'app non puo' partire da qui.
func prepareDownloadedApp() -> Bool {
    let bundle = Bundle.main.bundlePath
    if bundle.contains("/AppTranslocation/") {
        // aperta dalla cartella dei download o dall'immagine disco: macOS la esegue da una copia temporanea in sola lettura
        let a = NSAlert()
        a.messageText = L("Sposta SentiaVMS nella cartella Applicazioni")
        a.informativeText = L("SentiaVMS è stata aperta dal punto in cui l'hai scaricata. Trascinala nella cartella Applicazioni e aprila da lì: così può funzionare e ricevere gli aggiornamenti.")
        a.addButton(withTitle: L("Ho capito"))
        NSApp.activate(ignoringOtherApps: true)
        a.runModal()
        return false
    }
    guard getxattr(bundle, "com.apple.quarantine", nil, 0, 0, 0) >= 0 else { return true }     // gia' fatto
    let p = Process()
    p.executableURL = URL(fileURLWithPath: "/usr/bin/xattr")
    p.arguments = ["-dr", "com.apple.quarantine", bundle]
    p.standardOutput = FileHandle.nullDevice; p.standardError = FileHandle.nullDevice
    do { try p.run(); p.waitUntilExit() } catch { lifeLog("primo avvio: segno di download non tolto: \(error.localizedDescription)") }
    lifeLog("primo avvio: tolto il segno di download dai file dell'app (uscita \(p.terminationStatus))")
    return true
}

// MARK: - finestra
final class InstallController: NSObject, NSWindowDelegate {
    static var pending = false           // modelli indispensabili mancanti: la sorveglianza non parte
    /// Versione dei passi che l'assistente fa fare (permessi di macOS compresi). Se una versione nuova dell'app ha
    /// bisogno di un permesso o di una configurazione in piu', questo numero sale e l'assistente torna una volta;
    /// un aggiornamento che non chiede niente di nuovo non lo mostra.
    static let setupVersion = 1
    private static var marker: URL { Paths.data(".installazione.json") }
    /// L'assistente e' gia' stato completato su questo Mac per questa versione dei passi?
    static var setupDone: Bool {
        guard let d = try? Data(contentsOf: marker), let j = try? JSONSerialization.jsonObject(with: d) as? [String: Any] else { return false }
        return (j["passi"] as? Int ?? 0) >= setupVersion
    }
    static func markSetupDone() {
        let j: [String: Any] = ["passi": setupVersion, "completata": ISO8601DateFormatter().string(from: Date())]
        if let d = try? JSONSerialization.data(withJSONObject: j) { try? d.write(to: marker, options: .atomic) }
    }
    var window: NSWindow?
    let model = InstallModel()

    /// All'avvio: col pacchetto pubblico (nessun modello dentro l'app) controlla se serve l'assistente.
    static var packaged: Bool {
        Paths.inApp && !FileManager.default.fileExists(atPath: Paths.resources.appendingPathComponent("modelli").path)
    }

    func show(step: Int? = nil, choice: String? = nil, onlyDisclaimer: Bool = false, done: @escaping () -> Void) {
        model.onlyDisclaimer = onlyDisclaimer
        if Disclaimer.accepted { model.noticeRead = true; model.noticeLiability = true }
        if onlyDisclaimer { model.step = .disclaimer }
        model.finished = { [weak self] in
            InstallController.pending = false
            if self?.model.requiredReady == true { InstallController.markSetupDone() }
            self?.window?.close()
            done()
        }
        if window == nil {
            let w = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 720, height: 620), styleMask: [.titled, .closable, .miniaturizable],
                             backing: .buffered, defer: false)
            w.title = L("Installazione di SentiaVMS")
            w.isReleasedWhenClosed = false
            w.delegate = self
            w.contentViewController = NSHostingController(rootView: InstallView(model: model))
            w.setContentSize(NSSize(width: 720, height: 620))
            w.center()
            window = w
        }
        model.reload { [weak self] in
            if let s = step, let st = InstallModel.Step(rawValue: s) { self?.model.step = st }
            if let c = self?.model.choices.first(where: { $0.id == choice }) { self?.model.pick(c) }
        }
        NSApp.setActivationPolicy(.regular)
        window?.makeKeyAndOrderFront(nil)
        NSApp.activate(ignoringOtherApps: true)
    }

    func windowShouldClose(_ sender: NSWindow) -> Bool {
        guard model.running else { return true }
        let a = NSAlert()
        a.messageText = L("Il download è in corso")
        a.informativeText = L("Se chiudi adesso si ferma. Quello che è già stato scaricato resta: alla prossima apertura riprende da lì.")
        a.addButton(withTitle: L("Continua il download"))
        a.addButton(withTitle: L("Ferma e chiudi"))
        if a.runModal() == .alertSecondButtonReturn { model.pause(); return true }
        return false
    }
}

struct InstallView: View {
    @ObservedObject var model: InstallModel

    var body: some View {
        VStack(spacing: 0) {
            HStack(spacing: 6) {
                ForEach(0..<7) { i in
                    Capsule().fill(i <= model.step.rawValue ? Color.accentColor : Color.secondary.opacity(0.25)).frame(height: 4)
                }
            }
            .padding(.horizontal, 28).padding(.top, 18)
            Group {
                if model.loading { ProgressView().frame(maxWidth: .infinity, maxHeight: .infinity) } else {
                    switch model.step {
                    case .welcome: welcome
                    case .disclaimer: disclaimer
                    case .permissions: permissions
                    case .features: features
                    case .licenses: licenses
                    case .download: download
                    case .done: finish
                    }
                }
            }
            .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .topLeading)
        }
        .frame(width: 720, height: 620)
        .sheet(isPresented: Binding(get: { model.manual != nil }, set: { if !$0 { model.manual = nil } })) {
            if let m = model.manual { ManualDownloadSheet(model: model, page: m.page, name: m.name) }
        }
    }

    private func page<C: View>(_ title: String, _ subtitle: String, @ViewBuilder _ content: () -> C, @ViewBuilder buttons: () -> some View) -> some View {
        VStack(alignment: .leading, spacing: 0) {
            VStack(alignment: .leading, spacing: 6) {
                Text(title).font(.system(size: 24, weight: .semibold))
                Text(subtitle).foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true)
            }
            .padding(.horizontal, 28).padding(.top, 22).padding(.bottom, 14)
            ScrollView { VStack(alignment: .leading, spacing: 12) { content() }.padding(.horizontal, 28).padding(.bottom, 12).frame(maxWidth: .infinity, alignment: .leading) }
            Divider()
            HStack { buttons() }.padding(.horizontal, 28).padding(.vertical, 14)
        }
    }

    private func check(_ ok: Bool, _ title: String, _ detail: String) -> some View {
        HStack(alignment: .top, spacing: 10) {
            Image(systemName: ok ? "checkmark.circle.fill" : "xmark.octagon.fill").foregroundStyle(ok ? Color.green : Color.red).font(.title3)
            VStack(alignment: .leading, spacing: 2) {
                Text(title).fontWeight(.medium)
                Text(detail).font(.callout).foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true)
            }
        }
    }

    // 1
    private var welcome: some View {
        page(L("Benvenuto in SentiaVMS"),
             L("SentiaVMS sorveglia le tue telecamere e riconosce persone e veicoli usando solo questo Mac: il riconoscimento avviene qui e nulla viene inviato al progetto. Per farlo servono alcuni modelli di riconoscimento, che ora scarichiamo insieme dai loro distributori ufficiali.")) {
            check(true, L("SentiaVMS è abilitata su questo Mac"), L("Hai già dato il via libera a macOS: non te lo chiederà più."))
            check(model.appleSilicon, L("Mac con processore Apple"), model.appleSilicon ? L("Questo Mac va bene.") : L("SentiaVMS funziona solo sui Mac con processore Apple (M1 o successivi)."))
            check(model.memoryOK, L("Memoria: %lld GB", model.memoryGB),
                  !model.memoryOK ? L("SentiaVMS ha bisogno di un Mac con almeno %lld GB di memoria. Su questo Mac non può funzionare.", model.choices.map(\.memoryMac).min() ?? model.memoryMinGB)
                  : model.choices.contains { !$0.memoryOK } ? L("Questo Mac può usare il modello leggero. Per quello completo servono almeno %lld GB.", model.choices.map(\.memoryMac).max() ?? 96)
                  : L("Questo Mac ha abbastanza memoria."))
            check(model.enoughDisk, L("Spazio libero: %@", installSize(model.freeBytes)),
                  model.toDownload == 0 ? L("I modelli sono già su questo Mac: non serve scaricare niente.")
                  : model.enoughDisk ? L("Per i modelli che mancano servono %@.", installSize(model.toDownload))
                                   : L("Per tutti i modelli servono %@ più un po' di margine. Puoi liberare spazio, oppure al prossimo passo scegliere meno funzioni.", installSize(model.toDownload)))
        } buttons: {
            Spacer()
            if !model.canRun { Text("Su questo Mac l'installazione non può continuare.").foregroundStyle(.secondary) }
            Button("Continua") { model.step = .disclaimer }.keyboardShortcut(.defaultAction).disabled(!model.canRun)
        }
    }

    // 2: avvertenze legali, con due spunte distinte in fondo al testo
    private var disclaimer: some View {
        page(L("Avvertenze legali"),
             L("Prima di usare SentiaVMS leggi le avvertenze legali e uso responsabile: sei tu il solo responsabile di usarlo nel rispetto della legge.")) {
            DisclaimerTextView(text: Disclaimer.text)
                .padding(14).frame(maxWidth: .infinity, alignment: .leading)
                .background(RoundedRectangle(cornerRadius: 10).fill(Color.secondary.opacity(0.08)))
            VStack(alignment: .leading, spacing: 10) {
                Toggle(isOn: $model.noticeRead) {
                    Text("Ho letto e accetto le avvertenze legali e uso responsabile.").fixedSize(horizontal: false, vertical: true)
                }
                Toggle(isOn: $model.noticeLiability) {
                    Text("Approvo in modo specifico le parti «Nessuna garanzia e limitazione di responsabilità»: SentiaVMS è fornito senza garanzie, il progetto non risponde dei danni, e mi impegno a tenerlo indenne dalle pretese di altre persone dovute al mio uso del programma (manleva).")
                        .fixedSize(horizontal: false, vertical: true)
                }
            }
            .toggleStyle(.checkbox).padding(.top, 4)
        } buttons: {
            if !model.onlyDisclaimer { Button("Indietro") { model.step = .welcome } }
            Spacer()
            if !model.noticeOK { Text("Per continuare metti le due spunte in fondo al testo.").foregroundStyle(.secondary) }
            Button("Accetta e continua") {
                Disclaimer.accept()
                if model.onlyDisclaimer { model.finished() } else { model.step = .permissions }
            }.keyboardShortcut(.defaultAction).disabled(!model.noticeOK)
        }
    }

    /// Cosa aspettarsi per la cartella delle registrazioni: quella predefinita (Filmati) non chiede niente; Scrivania,
    /// Documenti, Download e i dischi esterni fanno comparire una richiesta di macOS.
    private var recordingsNote: String {
        let dir = recordingsRoot().standardizedFileURL.path
        let home = FileManager.default.homeDirectoryForCurrentUser.path
        let shown = dir.hasPrefix(home) ? L("la tua cartella %@", String(dir.dropFirst(home.count + 1))) : dir
        let asks = ["Desktop", "Documents", "Downloads"].contains { dir.hasPrefix(home + "/" + $0) } || dir.hasPrefix("/Volumes/")
        if asks {
            return L("Registrazioni e analisi vanno in %@. Per quella cartella macOS mostra una richiesta in più («SentiaVMS vorrebbe accedere ai file…»), anche due volte: premi «Consenti».", shown)
        }
        return L("Registrazioni e analisi vanno in %@: per scriverci macOS non chiede niente. Se più avanti scegli un'altra cartella (per esempio sulla Scrivania o su un disco esterno), macOS ti chiederà il permesso per quella: premi «Consenti».", shown)
    }

    // 2: permessi di macOS, uno alla volta, con cosa premere
    private var permissions: some View {
        page(L("Permessi di macOS"), L("macOS chiede il tuo permesso prima di lasciar fare certe cose a un'app. A SentiaVMS ne serve uno solo, e lo chiediamo adesso insieme: così sai cosa compare e cosa premere.")) {
            VStack(alignment: .leading, spacing: 10) {
                Label("Vedere le telecamere sulla rete di casa", systemImage: "network").font(.headline)
                Text("Le telecamere sono collegate alla rete di casa (Wi-Fi o cavo). SentiaVMS deve poterle raggiungere: senza questo permesso non vede nessuna telecamera.")
                    .font(.callout).foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true)
                Text("Quando premi il pulsante qui sotto, macOS mostra una finestra come questa. Può comparire due volte (una per l'app e una per la sorveglianza in sottofondo): premi «Consenti» tutte e due le volte.")
                    .font(.callout).fixedSize(horizontal: false, vertical: true)
                HStack { Spacer(); SystemPromptMock(); Spacer() }
                switch model.net {
                case .unknown:
                    Button("Chiedi il permesso adesso") { model.askNetwork() }.controlSize(.large)
                case .asking:
                    HStack(spacing: 8) { ProgressView().controlSize(.small); Text("Aspetto la tua risposta: premi «Consenti» nella finestra di macOS…") }
                case .ok:
                    Label("Permesso dato: SentiaVMS raggiunge la rete di casa.", systemImage: "checkmark.circle.fill").foregroundStyle(.green)
                case .offline:
                    VStack(alignment: .leading, spacing: 6) {
                        Label("Questo Mac ora non è collegato a nessuna rete.", systemImage: "wifi.slash").foregroundStyle(warningColor)
                        Text("Collega il Mac alla rete di casa (Wi-Fi o cavo) e riprova. Puoi anche continuare: macOS chiederà il permesso più avanti, quando aggiungi la prima telecamera.")
                            .font(.callout).foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true)
                        Button("Riprova") { model.askNetwork() }
                    }
                case .denied:
                    VStack(alignment: .leading, spacing: 6) {
                        Label("Il permesso non risulta dato.", systemImage: "exclamationmark.triangle.fill").foregroundStyle(warningColor)
                        Text("Forse hai premuto «Non consentire», o la finestra non è comparsa. Si sistema così: apri le Impostazioni di Sistema con il pulsante qui sotto, cerca «SentiaVMS» nell'elenco (e, se c'è, «python») e accendi l'interruttore accanto. Poi torna qui e premi «Verifica».")
                            .font(.callout).foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true)
                        HStack {
                            Button("Apri Impostazioni › Rete locale") {
                                if let u = URL(string: "x-apple.systempreferences:com.apple.preference.security?Privacy_LocalNetwork") { NSWorkspace.shared.open(u) }
                            }
                            Button("Verifica") { model.askNetwork() }
                        }
                    }
                }
            }
            .padding(14).frame(maxWidth: .infinity, alignment: .leading)
            .background(RoundedRectangle(cornerRadius: 10).fill(Color.secondary.opacity(0.08)))
            VStack(alignment: .leading, spacing: 6) {
                Label("Nient'altro da approvare", systemImage: "hand.thumbsup").font(.headline)
                Text(recordingsNote).font(.callout).foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true)
                Text("Se compare l'avviso «SentiaVMS ha aggiunto un elemento che può essere eseguito in background», è la sorveglianza che resta attiva quando chiudi la finestra: non devi fare niente.")
                    .font(.callout).foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true)
            }
            .padding(14).frame(maxWidth: .infinity, alignment: .leading)
            .background(RoundedRectangle(cornerRadius: 10).fill(Color.secondary.opacity(0.08)))
        } buttons: {
            Button("Indietro") { model.step = .disclaimer }
            Spacer()
            if model.net != .ok { Text(model.net == .unknown ? L("Puoi anche farlo più tardi.") : L("Puoi continuare e sistemarlo dopo.")).foregroundStyle(.secondary) }
            Button("Continua") { model.step = .features }.keyboardShortcut(.defaultAction).disabled(model.net == .asking)
        }
    }

    // 2
    private var features: some View {
        page(L("Cosa vuoi installare"), L("Scegli il modello adatto al tuo Mac; riconoscimento e modello servono sempre. Le altre parti aggiungono funzioni: puoi toglierle ora e aggiungerle più avanti.")) {
            if model.choices.count > 1 {
                Text("Quale modello usare").font(.headline)
                MacAdviceBox(advice: model.advice)
                    .padding(12).frame(maxWidth: .infinity, alignment: .leading)
                    .background(RoundedRectangle(cornerRadius: 10).strokeBorder(Color.accentColor.opacity(0.4)))
                ForEach(model.choices) { c in
                    Button { model.pick(c) } label: {
                        HStack(alignment: .top, spacing: 12) {
                            Image(systemName: model.choice == c.id ? "largecircle.fill.circle" : "circle")
                                .font(.title3).foregroundStyle(c.memoryOK ? Color.accentColor : Color.secondary)
                            VStack(alignment: .leading, spacing: 3) {
                                HStack {
                                    Text(c.title).fontWeight(.medium)
                                    if model.advice.choice == c.id { Text("consigliato per questo Mac").font(.caption).padding(.horizontal, 6).padding(.vertical, 1).background(Capsule().fill(Color.accentColor.opacity(0.25))) }
                                    Spacer()
                                    Text(c.installed ? L("già installato") : installSize(c.bytes)).foregroundStyle(.secondary).monospacedDigit()
                                }
                                Text(c.text).font(.callout).foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true)
                                Text(c.memoryOK ? L("Per Mac con almeno %lld GB di memoria.", c.memoryMac)
                                                : L("Serve un Mac con almeno %lld GB di memoria: questo ne ha %lld.", c.memoryMac, model.memoryGB))
                                    .font(.callout).foregroundStyle(c.memoryOK ? Color.secondary : warningColor)
                            }
                        }
                        .padding(12).frame(maxWidth: .infinity, alignment: .leading)
                        .background(RoundedRectangle(cornerRadius: 10).fill(model.choice == c.id ? Color.accentColor.opacity(0.14) : Color.secondary.opacity(0.08)))
                        .contentShape(Rectangle())
                    }
                    .buttonStyle(.plain).disabled(!c.memoryOK || model.running)
                }
                Text("Puoi cambiare modello anche dopo, da Impostazioni › Generale.").font(.callout).foregroundStyle(.secondary)
                Text("Funzioni").font(.headline).padding(.top, 6)
            }
            ForEach(model.groups.filter { $0.choice.isEmpty }) { g in
                Button { model.toggle(g) } label: {
                    HStack(alignment: .top, spacing: 12) {
                        Image(systemName: model.chosen.contains(g.id) ? "checkmark.square.fill" : "square")
                            .font(.title3).foregroundStyle(g.required ? Color.secondary : Color.accentColor)
                        VStack(alignment: .leading, spacing: 3) {
                            HStack {
                                Text(g.title).fontWeight(.medium)
                                if g.required { Text("serve sempre").font(.caption).padding(.horizontal, 6).padding(.vertical, 1).background(Capsule().fill(Color.secondary.opacity(0.18))) }
                                Spacer()
                                if g.replaces { Text("aggiornamento").font(.caption).padding(.horizontal, 6).padding(.vertical, 1).background(Capsule().fill(Color.accentColor.opacity(0.25))) }
                                Text(g.installed ? L("già installato") : installSize(g.toDownload)).foregroundStyle(.secondary).monospacedDigit()
                            }
                            Text(g.text).font(.callout).foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true)
                        }
                    }
                    .padding(12).frame(maxWidth: .infinity, alignment: .leading)
                    .background(RoundedRectangle(cornerRadius: 10).fill(Color.secondary.opacity(0.08)))
                    .contentShape(Rectangle())
                }
                .buttonStyle(.plain).disabled(g.required)
            }
        } buttons: {
            Button("Indietro") { model.step = .permissions }
            Spacer()
            if model.chosenReady {
                Text("È già tutto su questo Mac: niente da scaricare.").foregroundStyle(.secondary)
            } else if !model.enoughDisk {
                Label("Spazio insufficiente: servono \(installSize(model.toDownload)), liberi \(installSize(model.freeBytes))", systemImage: "exclamationmark.triangle.fill").foregroundStyle(warningColor)
            } else {
                Text("Da scaricare: \(installSize(model.toDownload))").foregroundStyle(.secondary)
            }
            // modelli scelti gia' tutti su questo Mac: niente licenze, niente download
            if let f = model.failure, model.chosenReady { Text(f).foregroundStyle(warningColor).lineLimit(2) }
            Button("Continua") {
                if model.chosenReady { model.failure = nil; model.commitChoice { model.step = .done } } else { model.step = .licenses }
            }.keyboardShortcut(.defaultAction).disabled(!model.enoughDisk)
        }
    }

    // 3
    private var licenses: some View {
        page(L("Da dove arrivano i modelli"), L("I modelli non sono di SentiaVMS: ognuno ha i suoi autori e le sue condizioni d'uso. Li scarichi tu, da questo Mac, direttamente dai loro distributori.")) {
            ForEach(model.groups.filter { model.chosen.contains($0.id) && !$0.installed }) { g in
                VStack(alignment: .leading, spacing: 6) {
                    Text(g.title).fontWeight(.medium)
                    ForEach(g.items) { it in
                        HStack(alignment: .firstTextBaseline) {
                            VStack(alignment: .leading, spacing: 1) {
                                Text("\(it.name) · \(it.author)").font(.callout)
                                Text(it.license).font(.caption).foregroundStyle(.secondary)
                            }
                            Spacer()
                            if let u = URL(string: it.page) { Link("Pagina del modello", destination: u).font(.caption) }
                        }
                    }
                    if !g.warning.isEmpty {
                        Label(g.warning, systemImage: "exclamationmark.triangle.fill").font(.callout).foregroundStyle(warningColor).fixedSize(horizontal: false, vertical: true)
                    }
                }
                .padding(12).frame(maxWidth: .infinity, alignment: .leading)
                .background(RoundedRectangle(cornerRadius: 10).fill(Color.secondary.opacity(0.08)))
            }
            if model.groups.contains(where: { model.chosen.contains($0.id) && $0.replaces }) {
                Label("Alcuni modelli sono stati aggiornati: quelli che hai ora vengono sostituiti dai nuovi alla fine del download.", systemImage: "arrow.triangle.2.circlepath")
                    .font(.callout).foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true)
            }
            DisclosureGroup("Hai un account Hugging Face? (facoltativo)") {
                VStack(alignment: .leading, spacing: 6) {
                    Text("Non serve nessun account. Se ne hai uno, con il tuo codice di accesso il download può essere più veloce. Il codice si usa solo per questo download e non viene salvato.")
                        .font(.callout).foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true)
                    SecureField("Codice di accesso (inizia con hf_)", text: $model.token).textFieldStyle(.roundedBorder)
                }.padding(.top, 6)
            }
            Toggle("Ho letto le condizioni d'uso dei modelli e le accetto", isOn: $model.accepted).padding(.top, 4)
        } buttons: {
            Button("Indietro") { model.step = .features }
            Spacer()
            if !model.accepted { Text("Per continuare accetta le condizioni qui sopra.").foregroundStyle(.secondary) }
            Button("Scarica \(installSize(model.toDownload))") { model.start() }.keyboardShortcut(.defaultAction).disabled(!model.accepted)
        }
    }

    // 4
    private var download: some View {
        let fraction = model.total > 0 ? Double(model.done) / Double(model.total) : 0
        let left = model.speed > 0 ? Double(model.total - model.done) / Double(model.speed) : 0
        return page(L("Scarico i modelli"), L("Puoi continuare a usare il Mac. Se chiudi o si interrompe il collegamento, la prossima volta riprende da dove era arrivato.")) {
            ProgressView(value: min(max(fraction, 0), 1)).padding(.top, 8)
            HStack {
                Text("\(installSize(model.done)) di \(installSize(model.total))").monospacedDigit()
                Spacer()
                if model.running && left > 0 { Text(remaining(left)).foregroundStyle(.secondary) }
            }
            if model.running && !model.currentFile.isEmpty { Text(model.currentFile).font(.callout).foregroundStyle(.secondary) }
            if let f = model.failure {
                Label(f, systemImage: "exclamationmark.triangle.fill").foregroundStyle(warningColor).fixedSize(horizontal: false, vertical: true).padding(.top, 6)
            }
            if !model.running && model.failure == nil && model.manual == nil && !model.chosenReady {
                Text("Download in pausa.").foregroundStyle(.secondary)
            }
        } buttons: {
            if !model.running { Button("Indietro") { model.step = .features } }
            Spacer()
            if model.running { Button("Metti in pausa") { model.pause() } } else {
                Button("Riprendi") { model.start() }.keyboardShortcut(.defaultAction)
            }
        }
    }

    private func remaining(_ s: Double) -> String {
        if s < 90 { return L("Meno di due minuti") }
        if s < 3600 { return L("Circa %lld minuti", Int((s / 60).rounded())) }
        let h = s / 3600
        return h < 1.5 ? L("Circa un'ora") : L("Circa %lld ore", Int(h.rounded()))
    }

    // 5
    private var finish: some View {
        page(L("Tutto pronto"), L("I modelli sono installati. Ora SentiaVMS si apre sulla pagina «Per iniziare», dove aggiungi la prima telecamera e scegli come ricevere gli avvisi.")) {
            ForEach(model.groups.filter(\.installed)) { g in
                Label(g.title, systemImage: "checkmark.circle.fill").foregroundStyle(.primary)
            }
            let skipped = model.groups.filter { !$0.installed }
            if !skipped.isEmpty {
                Text(L("Non installati: %@. Puoi aggiungerli più avanti dall'icona di SentiaVMS › Avanzate › «Modelli di riconoscimento…».", skipped.map(\.title).joined(separator: ", ")))
                    .font(.callout).foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true).padding(.top, 6)
            }
            if let u = model.unused {
                VStack(alignment: .leading, spacing: 6) {
                    Text(L("«%@» è ancora su questo Mac ma non è più in uso: occupa %@. Puoi liberare lo spazio (se un giorno lo rivorrai andrà scaricato di nuovo) oppure tenerlo, per tornare a usarlo senza scaricare niente.", u.title, installSize(u.bytes)))
                        .fixedSize(horizontal: false, vertical: true)
                    Button("Libera spazio") { model.freeUnused() }
                }
                .padding(12).frame(maxWidth: .infinity, alignment: .leading)
                .background(RoundedRectangle(cornerRadius: 10).fill(Color.secondary.opacity(0.08))).padding(.top, 8)
            }
            if let f = model.freed { Text(verbatim: f).font(.callout).foregroundStyle(.secondary) }
        } buttons: {
            Spacer()
            Button("Apri SentiaVMS") { model.finished() }.keyboardShortcut(.defaultAction)
        }
    }
}

/// Disegno della finestra con cui macOS chiede il permesso «Rete locale», con il pulsante da premere in evidenza.
struct SystemPromptMock: View {
    var body: some View {
        VStack(spacing: 8) {
            Image(nsImage: makeAppIcon(96)).resizable().frame(width: 44, height: 44)
            Text("“SentiaVMS” vorrebbe trovare dispositivi sulle reti locali.").font(.system(size: 12, weight: .semibold)).multilineTextAlignment(.center)
            HStack(spacing: 8) {
                Text("Non consentire").font(.system(size: 11)).frame(maxWidth: .infinity).padding(.vertical, 5)
                    .background(RoundedRectangle(cornerRadius: 6).fill(Color.secondary.opacity(0.25)))
                Text("Consenti").font(.system(size: 11, weight: .semibold)).foregroundStyle(.white).frame(maxWidth: .infinity).padding(.vertical, 5)
                    .background(RoundedRectangle(cornerRadius: 6).fill(Color.accentColor))
                    .overlay(RoundedRectangle(cornerRadius: 8).stroke(Color.green, lineWidth: 2).padding(-4))
            }
            Label("premi questo", systemImage: "arrow.up").font(.caption2).foregroundStyle(.green).frame(maxWidth: .infinity, alignment: .trailing).padding(.trailing, 14)
        }
        .padding(14).frame(width: 250)
        .background(RoundedRectangle(cornerRadius: 14).fill(Color(nsColor: .windowBackgroundColor)).shadow(radius: 6, y: 2))
        .overlay(RoundedRectangle(cornerRadius: 14).stroke(Color.secondary.opacity(0.25)))
        .accessibilityHidden(true)
    }
}

// MARK: - file che il sito non lascia scaricare da solo: la sua pagina dentro l'assistente
struct ManualDownloadSheet: View {
    @ObservedObject var model: InstallModel
    let page: String
    let name: String

    var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            Text("Serve un clic in più").font(.title3).fontWeight(.semibold)
            Text("Il sito che distribuisce «\(name)» chiede una conferma. Premi il pulsante di download nella pagina qui sotto: al resto pensa SentiaVMS.")
                .foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true)
            if let u = URL(string: page) {
                DownloadPage(url: u) { file in model.importFile(file) }
                    .frame(minHeight: 340).clipShape(RoundedRectangle(cornerRadius: 8))
                    .overlay(RoundedRectangle(cornerRadius: 8).stroke(Color.secondary.opacity(0.3)))
            }
            if let e = model.importError { Label(e, systemImage: "exclamationmark.triangle.fill").foregroundStyle(warningColor) }
            HStack {
                Button("Ho già il file…") {
                    let p = NSOpenPanel(); p.canChooseDirectories = false; p.allowsMultipleSelection = false
                    if p.runModal() == .OK, let u = p.url { model.importFile(u) }
                }
                Spacer()
                Button("Salta questa funzione") { model.manual = nil }
            }
        }
        .padding(20).frame(width: 680, height: 540)
    }
}

/// Pagina web del distributore: il file che l'utente scarica da li' finisce in una cartella temporanea e viene consegnato.
struct DownloadPage: NSViewRepresentable {
    let url: URL
    let got: (URL) -> Void

    func makeCoordinator() -> Coordinator { Coordinator(got: got) }

    func makeNSView(context: Context) -> WKWebView {
        let cfg = WKWebViewConfiguration()
        cfg.websiteDataStore = .nonPersistent()       // nessun dato del sito resta sul Mac
        let v = WKWebView(frame: .zero, configuration: cfg)
        v.navigationDelegate = context.coordinator
        v.load(URLRequest(url: url))
        return v
    }

    func updateNSView(_ v: WKWebView, context: Context) {}

    final class Coordinator: NSObject, WKNavigationDelegate, WKDownloadDelegate {
        let got: (URL) -> Void
        var file: URL?
        init(got: @escaping (URL) -> Void) { self.got = got }

        func webView(_ w: WKWebView, decidePolicyFor r: WKNavigationResponse, decisionHandler: @escaping (WKNavigationResponsePolicy) -> Void) {
            let attachment = ((r.response as? HTTPURLResponse)?.value(forHTTPHeaderField: "Content-Disposition") ?? "").lowercased().hasPrefix("attachment")
            decisionHandler(r.canShowMIMEType && !attachment ? .allow : .download)
        }

        func webView(_ w: WKWebView, decidePolicyFor a: WKNavigationAction, decisionHandler: @escaping (WKNavigationActionPolicy) -> Void) {
            decisionHandler(a.shouldPerformDownload ? .download : .allow)
        }

        func webView(_ w: WKWebView, navigationResponse: WKNavigationResponse, didBecome d: WKDownload) { d.delegate = self }
        func webView(_ w: WKWebView, navigationAction: WKNavigationAction, didBecome d: WKDownload) { d.delegate = self }

        func download(_ d: WKDownload, decideDestinationUsing r: URLResponse, suggestedFilename: String, completionHandler: @escaping (URL?) -> Void) {
            let dir = FileManager.default.temporaryDirectory.appendingPathComponent("sentiavms-installazione-\(UUID().uuidString)")
            try? FileManager.default.createDirectory(at: dir, withIntermediateDirectories: true)
            file = dir.appendingPathComponent("scaricato")       // mai il nome proposto dal sito
            completionHandler(file)
        }

        func downloadDidFinish(_ d: WKDownload) {
            if let f = file { DispatchQueue.main.async { self.got(f) } }
        }
    }
}
