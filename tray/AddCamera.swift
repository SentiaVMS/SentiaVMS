import SwiftUI

/// "Aggiungi telecamera…": un solo pulsante, foglio a 4 passi (progetto UX di Fable, sezione 2).
/// 1 Marca · 2 Modello · 3 Collegamento (solo i campi del modello, con prova) · 4 Riepilogo.
/// Chiudere il foglio non modifica nulla; "Aggiungi" inserisce le voci (da salvare con "Salva").

struct TuyaAccountCamera: Identifiable {
    let id: String          // device_id
    let name: String
    let localKey: String
    let product: String
    let ip: String
    let version: String
    let online: Bool
}

/// Telecamera trovata in rete da cerca_telecamere.py (Tuya: annunci UDP + account; EZVIZ: SADP/ONVIF; altre: ONVIF).
struct FoundCamera: Identifiable {
    let ip: String
    let brand: String          // tuya / ezviz / altra
    let modelID: String        // modello del catalogo (CameraCatalog.swift)
    let name: String           // Tuya: nome dell'app (dall'account); EZVIZ: modello del produttore (CS-...)
    let product: String
    let rtsp: Bool             // porta RTSP aperta
    let rtspPort: Int
    let deviceID: String
    let localKey: String
    let version: String
    let online: Bool
    let inNetwork: Bool        // si annuncia in rete (con l'elenco del cloud puo' mancare: IP da scrivere)
    var id: String { ip.isEmpty ? deviceID : ip }
    /// dati dell'account Tuya (nome, chiave locale): con questi la camera si muove dalla Live view
    var tuyaAccount: TuyaAccountCamera? {
        brand == "tuya" && !localKey.isEmpty
            ? TuyaAccountCamera(id: deviceID, name: name, localKey: localKey, product: product, ip: ip, version: version, online: online)
            : nil
    }

    init(_ d: [String: Any]) {
        ip = d["ip"] as? String ?? ""; brand = d["marca"] as? String ?? "altra"; modelID = d["modello_app"] as? String ?? "altra.rtsp"
        name = d["nome"] as? String ?? ""; product = d["prodotto"] as? String ?? ""; rtsp = d["rtsp"] as? Bool ?? false
        rtspPort = d["porta_rtsp"] as? Int ?? 554; deviceID = d["device_id"] as? String ?? ""; localKey = d["local_key"] as? String ?? ""
        version = d["versione_protocollo"] as? String ?? ""; online = d["in_linea"] as? Bool ?? true
        inNetwork = d["in_rete"] as? Bool ?? !ip.isEmpty
    }
}

/// Ultimo errore di ogni script dell'app (coda dello stderr, chiave = nome dello script): si mostra al posto di un
/// risultato vuoto. Usato solo sul thread principale; aggiornato prima di chiamare `done`, tolto quando lo script riesce.
var lastScriptErrors: [String: String] = [:]

/// Errore dell'ultima esecuzione in una riga, o nil se e' riuscita. Le cause comuni (programma installato male,
/// archivio occupato, tempo scaduto, rete) diventano una frase che dice cosa fare, con la riga tecnica fra parentesi;
/// le altre restano «Operazione non riuscita: …».
func scriptErrorText(_ script: String) -> String? {
    guard let e = lastScriptErrors[script], !e.isEmpty else { return nil }
    if let f = friendlyScriptError(e) { return L("%@ (dettagli: %@)", f, e) }
    return L("Operazione non riuscita: %@", e)
}

/// Solo la riga tecnica dell'ultimo errore (per mostrarla piccola sotto una frase semplice), o nil se e' riuscita.
func scriptErrorDetail(_ script: String) -> String? {
    guard let e = lastScriptErrors[script], !e.isEmpty else { return nil }
    return e
}

/// Frase semplice per le cause d'errore riconosciute, nil per le altre.
func friendlyScriptError(_ e: String) -> String? {
    let l = e.lowercased()
    if l.contains("modulenotfounderror") || l.contains("no module named") || l.contains("importerror")
        || (l.contains("python") && (l.contains("doesn’t exist") || l.contains("doesn't exist") || l.contains("no such file"))) {
        return L("Il programma non è installato correttamente: esegui di nuovo l'installazione.")
    }
    if l.contains("database is locked") { return L("L'archivio è occupato da un'altra operazione: riprova fra qualche secondo.") }
    if l.hasPrefix("tempo scaduto") { return L("L'operazione ci ha messo troppo ed è stata fermata: riprova.") }
    if l.contains("urlerror") || l.contains("connectionerror") || l.contains("connection refused") || l.contains("timed out")
        || l.contains("name or service not known") || l.contains("nodename nor servname") || l.contains("network is unreachable") {
        return L("Nessuna connessione: controlla Internet o la rete di casa, poi riprova.")
    }
    return nil
}

/// stderr raccolto a pezzi mentre lo script gira (letto in parallelo allo stdout: nessun blocco se si riempie).
private final class ScriptStderr {
    let lock = NSLock()
    var data = Data()
    let eof = DispatchSemaphore(value: 0)
    var timedOut = false
}

/// Esegue lo script (stdin facoltativo) e restituisce stdout, coda dello stderr e codice d'uscita.
/// Lo stderr si aspetta al massimo 1 s dopo l'uscita: un processo figlio rimasto aperto non blocca la risposta.
private func runScriptProcess(_ script: String, _ args: [String], input: Data?, timeout: TimeInterval?) -> (out: String, err: String, status: Int32, timedOut: Bool) {
    let p = Process()
    p.executableURL = Paths.python
    p.arguments = ["-I", Paths.script(script).path] + args
    let out = Pipe(), err = Pipe()
    let inp = input == nil ? nil : Pipe()
    p.standardOutput = out; p.standardError = err
    if let inp { p.standardInput = inp }
    let box = ScriptStderr()
    err.fileHandleForReading.readabilityHandler = { h in
        let d = h.availableData
        box.lock.lock()
        if d.isEmpty {
            h.readabilityHandler = nil
            box.eof.signal()
        } else {
            box.data.append(d)
            if box.data.count > 16_384 { box.data = Data(box.data.suffix(8_192)) }
        }
        box.lock.unlock()
    }
    var text = ""
    do {
        try p.run()
        if let t = timeout {
            DispatchQueue.global().asyncAfter(deadline: .now() + t) {
                if p.isRunning { box.lock.lock(); box.timedOut = true; box.lock.unlock(); p.terminate() }
            }
        }
        if let inp, let input {
            // script gia' uscito senza leggere: errore di scrittura, non SIGPIPE che chiuderebbe l'app
            _ = fcntl(inp.fileHandleForWriting.fileDescriptor, F_SETNOSIGPIPE, 1)
            try? inp.fileHandleForWriting.write(contentsOf: input)
            try? inp.fileHandleForWriting.close()
        }
        text = String(decoding: out.fileHandleForReading.readDataToEndOfFile(), as: UTF8.self)
        p.waitUntilExit()
        _ = box.eof.wait(timeout: .now() + 1)
    } catch {
        err.fileHandleForReading.readabilityHandler = nil
        return ("", "\(error)", -1, false)
    }
    err.fileHandleForReading.readabilityHandler = nil
    box.lock.lock()
    let e = String(decoding: box.data, as: UTF8.self), to = box.timedOut
    box.lock.unlock()
    return (text, e, p.terminationStatus, to)
}

/// Ultima riga utile dello stderr (di un traceback: «Errore: messaggio»), senza password negli indirizzi.
private func stderrSummary(_ err: String, status: Int32, timedOut: Bool) -> String {
    if timedOut { return "tempo scaduto, operazione fermata" }
    var line = err.split(separator: "\n").map { $0.trimmingCharacters(in: .whitespaces) }
        .last(where: { !$0.isEmpty && !$0.hasPrefix("File \"") && !$0.hasPrefix("^") }) ?? ""
    line = line.replacingOccurrences(of: "://[^/@\\s]+@", with: "://•••@", options: .regularExpression)
    if line.count > 300 { line = String(line.prefix(300)) + "…" }
    if !line.isEmpty { return line }
    return status == 0 ? L("nessuna risposta") : L("uscito con il codice %d", status)
}

/// Aggiorna lastScriptErrors (sul thread principale) dopo un'esecuzione.
private func noteScriptResult(_ script: String, ok: Bool, _ r: (out: String, err: String, status: Int32, timedOut: Bool)) {
    if ok { lastScriptErrors[script] = nil } else { lastScriptErrors[script] = stderrSummary(r.err, status: r.status, timedOut: r.timedOut) }
}

/// Script Python dell'app in sola lettura: stdout (ultima riga JSON). `timeout` (facoltativo, secondi) ferma lo
/// script se dura troppo: solo per le letture, non per i comandi lunghi. Se fallisce, scriptErrorText(script) dice perche'.
func runAppScript(_ script: String, _ args: [String], timeout: TimeInterval? = nil, done: @escaping (Any?) -> Void) {
    DispatchQueue.global().async {
        let r = runScriptProcess(script, args, input: nil, timeout: timeout)
        let line = r.out.split(separator: "\n").last(where: { $0.hasPrefix("{") || $0.hasPrefix("[") }).map(String.init) ?? ""
        let obj = try? JSONSerialization.jsonObject(with: Data(line.utf8))
        DispatchQueue.main.async {
            noteScriptResult(script, ok: obj != nil && r.status == 0 && !r.timedOut, r)
            done(obj)
        }
    }
}

/// Lancia uno script con un JSON sull'ingresso standard (i dati segreti non passano dalla riga di comando).
func runAppScriptInput(_ script: String, _ args: [String], input: [String: Any], timeout: TimeInterval? = nil,
                       done: @escaping ([String: Any]?) -> Void) {
    DispatchQueue.global().async {
        let data = (try? JSONSerialization.data(withJSONObject: input)) ?? Data("{}".utf8)
        let r = runScriptProcess(script, args, input: data, timeout: timeout)
        let line = r.out.split(separator: "\n").last(where: { $0.hasPrefix("{") }).map(String.init) ?? ""
        let obj = try? JSONSerialization.jsonObject(with: Data(line.utf8)) as? [String: Any]
        DispatchQueue.main.async {
            noteScriptResult(script, ok: obj != nil && r.status == 0 && !r.timedOut, r)
            done(obj)
        }
    }
}

final class AddCameraFlow: ObservableObject {
    @Published var step = 1
    @Published var brand: CameraBrand?
    @Published var model: CameraModel?
    @Published var name = ""
    @Published var place = ""             // "interna" / "esterna": proposta dal modello, scelta nel riepilogo
    @Published var ip = ""
    @Published var user = ""
    @Published var password = ""
    @Published var rawURL = ""            // "Altra marca": indirizzo incollato
    // Tuya
    @Published var tuyaList: [TuyaAccountCamera] = []
    @Published var tuyaState = ""         // "" / "carico" / "chiavi" / "errore"
    @Published var tuyaChosen: TuyaAccountCamera?
    @Published var tuyaManual = false
    // ricerca in rete
    @Published var found: [FoundCamera] = []
    @Published var foundBrand = ""        // marca dell'ultima ricerca ("tutte" dal passo 1)
    @Published var accountTuya: String?   // "ok" / "chiavi" / "errore" / nil (dall'ultima ricerca)
    @Published var sourceTuya: String?    // "cloud" (elenco dell'account) / "rete" (ricerca locale)
    @Published var foundRTSP = false      // camera scelta dalla ricerca con il video in rete gia' acceso
    @Published var searching = false
    @Published var searched = false
    // prova
    @Published var testing = false
    @Published var testImage: NSImage?
    @Published var testError: String?
    @Published var resolution = ""
    // riepilogo
    @Published var activeNow = true
    @Published var movable = false        // marche del catalogo: telecamera motorizzata (comandi nella Live view via ONVIF)
    @Published var lensPlan = ""          // telecamere a piu' obiettivi: "" = indipendenti, "principale" = primo principale

    var address: CameraAddress? {
        guard let m = model else { return nil }
        if m.rawAddress {
            guard var a = CameraAddress(url: rawURL.trimmingCharacters(in: .whitespaces)) else { return nil }
            if !user.isEmpty { a.user = user }
            if !password.isEmpty { a.password = password }
            return a
        }
        var a = CameraAddress(host: ip.trimmingCharacters(in: .whitespaces), port: m.port, path: m.lenses[0].path)
        switch m.auth {
        case .none: break
        case .optionalPassword(let u): if !password.isEmpty { a.user = u; a.password = password }
        case .password(let u, _, _, _): a.user = u; a.password = password
        case .userAndPassword: a.user = user; a.password = password
        }
        return a
    }

    func resetTest() { testImage = nil; testError = nil; resolution = "" }
}

struct AddCameraSheet: View {
    @ObservedObject var settings: SettingsModel
    @StateObject private var flow = AddCameraFlow()
    @Environment(\.dismiss) private var dismiss
    @State private var reveal = false
    @State private var brandQuery = ""
    @State private var blockedBrand: CameraBrand?

    var existingNames: Set<String> { Set(settings.cameras?.children.compactMap { $0.child("nome")?.text } ?? []) }
    /// nomi delle telecamere a piu' obiettivi senza l'obiettivo («EZVIZ 1»): occupati anche per una camera nuova,
    /// se no la scheda la lega agli obiettivi con lo stesso nome (IP e codice cambiati insieme)
    var existingBaseNames: Set<String> {
        Set(settings.cameras?.children.compactMap { c in cameraLens(c) != nil ? cameraBaseName(c.child("nome")?.text ?? "") : nil } ?? [])
    }
    var existingTuya: Set<String> { Set(settings.cameras?.children.compactMap { $0.child("tuya")?.child("device_id")?.text } ?? []) }
    var existingIPs: [String: String] {
        var d: [String: String] = [:]
        for c in settings.cameras?.children ?? [] {
            // telecamere a piu' obiettivi: il nome della camera, non quello dell'obiettivo
            if let a = CameraAddress(url: c.child("url")?.text ?? "") { d[a.host] = cameraLens(c) != nil ? cameraBaseName(c.child("nome")?.text ?? "") : c.child("nome")?.text ?? "" }
        }
        return d
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            header
            Divider()
            ScrollView {
                VStack(alignment: .leading, spacing: 14) {
                    switch flow.step {
                    case 1: brandStep
                    case 2: if searchesNetwork { searchStep } else { modelStep }
                    case 3: connectionStep
                    default: summaryStep
                    }
                }
                .padding(20).frame(maxWidth: .infinity, alignment: .leading)
            }
            Divider()
            footer
        }
        .frame(width: 620, height: 560)
        .onAppear {
            // solo per le prove: --aggiungi <marca> [modello] [indice camera Tuya] apre il foglio a quel punto
            let args = CommandLine.arguments
            guard let i = args.firstIndex(of: "--aggiungi"), let b = cameraBrands.first(where: { $0.id == args[safe: i + 1] }) else { return }
            chooseBrand(b)
            if let m = cameraModel(args[safe: i + 2]) {
                flow.model = m; flow.name = defaultName(m); flow.step = 3
            }
            if args.contains("--riepilogo") { DispatchQueue.main.asyncAfter(deadline: .now() + 2) { flow.step = 4 } }
        }
    }

    // ------------------------------------------------------------ intestazione e piede

    var header: some View {
        VStack(alignment: .leading, spacing: 6) {
            Text("Aggiungi telecamera").font(.title2.weight(.semibold))
            HStack(spacing: 6) {
                ForEach(Array([L("Marca"), L("Telecamera"), L("Collegamento"), L("Riepilogo")].enumerated()), id: \.offset) { i, t in
                    Text("\(i + 1) \(t)").font(.callout.weight(flow.step == i + 1 ? .bold : .regular))
                        .foregroundStyle(flow.step == i + 1 ? .primary : .secondary)
                    if i < 3 { Text("·").foregroundStyle(.secondary) }
                }
            }
        }
        .padding(20)
    }

    var footer: some View {
        HStack {
            Button("Annulla") { dismiss() }.keyboardShortcut(.cancelAction)
            Spacer()
            if flow.step > 1 { Button("Indietro") { back() } }
            switch flow.step {
            case 3:
                if flow.testError != nil && flow.testImage == nil {
                    Button("Aggiungi lo stesso, la sistemo dopo") { flow.activeNow = false; flow.step = 4 }.disabled(!fieldsOK)
                }
                Button("Avanti") { flow.step = 4 }.keyboardShortcut(.defaultAction).disabled(!fieldsOK || flow.testImage == nil)
                    .help(fieldsOK ? L("Prova il collegamento per andare avanti") : L("Completa i campi del collegamento"))
            case 4:
                Button("Aggiungi") { add() }.keyboardShortcut(.defaultAction).buttonStyle(.borderedProminent)
                    .disabled(flow.place.isEmpty)     // la posizione serve per accendere/spegnere a gruppi
                    .help(flow.place.isEmpty ? L("Scegli se è in casa o all'esterno per poterla aggiungere.") : L("Aggiunge la telecamera alle impostazioni"))
            default:
                EmptyView()
            }
        }
        .padding(16)
    }

    func back() {
        // la prova si azzera solo lasciando il passo del collegamento: tornando dal riepilogo resta valida
        if flow.step == 3 { flow.resetTest() }
        if flow.step == 3, let b = flow.brand, !searchesNetwork, b.models.count == 1 { flow.step = 1; return }
        flow.step -= 1
    }

    // ------------------------------------------------------------ passo 1: marca

    var brandStep: some View {
        let q = brandQuery.trimmingCharacters(in: .whitespaces).lowercased()
        let match = { (b: CameraBrand) in q.isEmpty || b.searchText.contains(q) || b.name.lowercased().contains(q) }
        let ok = cameraBrands.filter { $0.compatible && match($0) }
        let popular = q.isEmpty ? ok.filter(\.popular) : []
        let rest = q.isEmpty ? ok.filter { !$0.popular } : ok
        let no = cameraBrands.filter { !$0.compatible && match($0) }
        return VStack(alignment: .leading, spacing: 12) {
            Text("Di che marca è la telecamera?").font(.title3.weight(.semibold))
            TextField("Cerca la marca", text: $brandQuery, prompt: Text("Cerca la marca (es. Hikvision, Reolink, Tapo…)"))
                .textFieldStyle(.roundedBorder)
            if !popular.isEmpty {
                Text("Le più diffuse").font(.headline).padding(.top, 2)
                brandGrid(popular)
            }
            if !rest.isEmpty {
                Text(q.isEmpty ? L("Tutte le marche") : L("Marche trovate")).font(.headline).padding(.top, 2)
                brandGrid(rest)
            }
            if !no.isEmpty {
                Text("Non compatibili").font(.headline).padding(.top, 2)
                Text("Queste telecamere mandano il video solo al cloud del produttore: SentiaVMS non lo può ricevere.")
                    .font(.caption).foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true)
                brandGrid(no)
            }
            if ok.isEmpty && no.isEmpty {
                Text("Nessuna marca con questo nome. Scegli «Altra marca»: basta l'indirizzo del video (rtsp://…) che trovi nel manuale o nell'app della telecamera.")
                    .font(.callout).foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true)
                Button("Altra marca") { if let b = cameraBrands.first(where: { $0.id == "altra" }) { chooseBrand(b) } }
            }
            if let b = blockedBrand {
                Label("\(b.name): " + (b.reason.isEmpty ? L("il video si vede solo dal cloud del produttore, non in rete locale.") : b.reason),
                      systemImage: "exclamationmark.triangle.fill")
                    .font(.callout).foregroundStyle(warningColor).fixedSize(horizontal: false, vertical: true)
            }
            GroupBox {
                VStack(alignment: .leading, spacing: 8) {
                    HStack {
                        Text("Non sai quale scegliere?").font(.headline)
                        Spacer()
                        Button(flow.searching ? L("Ricerca in corso… (circa 25 secondi)") : L("Cerca le telecamere in rete")) { search("tutte") }.disabled(flow.searching)
                    }
                    let fresh = flow.found.filter { existingIPs[$0.ip] == nil }
                    ForEach(fresh) { f in
                        HStack {
                            Text("\(f.ip) · \(f.name.isEmpty ? (cameraModel(f.modelID)?.name ?? "") : f.name)"
                                 + (f.brand == "altra" ? (catalogBrand(forManufacturer: f.name + " " + f.product).map { " · " + $0.name } ?? "") : ""))
                            Spacer()
                            Button("Usa questa") { useFound(f) }
                        }
                    }
                    if flow.searched && !flow.searching && fresh.isEmpty {
                        Text(flow.found.isEmpty
                             ? L("Nessuna telecamera ha risposto. Molte telecamere rispondono solo dopo aver acceso RTSP o ONVIF nella loro app: scegli la marca qui sopra per vedere come si fa.")
                             : L("Ho trovato solo telecamere già aggiunte."))
                            .font(.callout).foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true)
                    }
                }
            }
        }
    }

    func brandGrid(_ list: [CameraBrand]) -> some View {
        LazyVGrid(columns: [GridItem(.flexible(), spacing: 8), GridItem(.flexible(), spacing: 8), GridItem(.flexible(), spacing: 8)], spacing: 8) {
            ForEach(list) { b in
                Button { if b.compatible { blockedBrand = nil; chooseBrand(b) } else { blockedBrand = b } } label: {
                    HStack(spacing: 8) {
                        Image(systemName: b.icon).frame(width: 18).foregroundStyle(b.compatible ? Color.accentColor : Color.secondary)
                        Text(b.name).lineLimit(1).foregroundStyle(b.compatible ? Color.primary : Color.secondary)
                        Spacer(minLength: 0)
                    }
                    .padding(.horizontal, 10).padding(.vertical, 9).frame(maxWidth: .infinity)
                    .background(Color.secondary.opacity(0.10), in: RoundedRectangle(cornerRadius: 8))
                    .contentShape(Rectangle())
                }
                .buttonStyle(.plain)
                .help(b.compatible ? b.subtitle : (b.reason.isEmpty ? L("Non compatibile: solo cloud") : b.reason))
            }
        }
    }

    /// Tuya ed EZVIZ: dopo la marca si cercano le telecamere in rete (26/11, richiesta dell'autore)
    var searchesNetwork: Bool { ["tuya", "ezviz"].contains(flow.brand?.id ?? "") }

    func chooseBrand(_ b: CameraBrand) {
        flow.brand = b; flow.model = nil; flow.resetTest(); flow.tuyaChosen = nil; flow.foundRTSP = false
        flow.step = 2
        if !["tuya", "ezviz", "altra"].contains(b.id), b.models.count == 1 { chooseManual(b.models[0]); return }
        // una ricerca «tutte» (in corso o con risultati) vale anche per la marca: niente seconda attesa
        if ["tuya", "ezviz"].contains(b.id), !(flow.foundBrand == "tutte" && (flow.searching || !flow.found.isEmpty)),
           flow.foundBrand != b.id || flow.found.isEmpty { search(b.id) }
    }

    func search(_ brand: String) {
        guard !flow.searching else { return }      // mai due ricerche insieme
        flow.searching = true; flow.found = []; flow.foundBrand = brand; flow.accountTuya = nil; flow.sourceTuya = nil
        runAppScript("cerca_telecamere.py", ["--marca", brand], timeout: 120) { obj in
            flow.searching = false; flow.searched = true
            let d = obj as? [String: Any]
            flow.found = ((d?["telecamere"] as? [[String: Any]]) ?? []).map(FoundCamera.init)
                .filter { !$0.ip.isEmpty || !$0.deviceID.isEmpty }
            flow.accountTuya = d?["account_tuya"] as? String
            flow.sourceTuya = d?["fonte_tuya"] as? String
            // marca cambiata mentre si cercava l'altra: si cerca quella giusta
            if flow.step == 2, let b = flow.brand?.id, ["tuya", "ezviz"].contains(b), brand != "tutte", brand != b { search(b); return }
            // solo per le prove: --aggiungi <marca> <indice> sceglie la camera trovata
            let args = CommandLine.arguments
            if let i = args.firstIndex(of: "--aggiungi"), let k = Int(args[safe: i + 2] ?? ""), let f = flow.found[safe: k] { useFound(f) }
        }
    }

    func useFound(_ f: FoundCamera) {
        var m = cameraModel(f.modelID) ?? cameraModel("altra.rtsp")!
        if m.id == "altra.rtsp", let b = catalogBrand(forManufacturer: f.name + " " + f.product), let first = b.models.first { m = first }
        flow.brand = cameraBrands.first { $0.id == m.brand }
        flow.model = m
        flow.ip = f.ip
        flow.resetTest()
        flow.foundRTSP = f.rtsp
        if m.rawAddress { flow.rawURL = "rtsp://\(f.ip):\(f.rtspPort)/" }
        if case .userAndPassword = m.auth { flow.user = m.defaultUser }
        flow.movable = false
        if let acc = f.tuyaAccount {
            // camera dell'account Tuya: nome dell'app e chiave locale (movimento dalla Live view)
            flow.tuyaList = flow.found.compactMap(\.tuyaAccount); flow.tuyaState = ""; flow.tuyaManual = false
            chooseTuya(acc)
        } else {
            flow.tuyaChosen = nil
            flow.tuyaManual = m.isTuya       // Tuya senza account: si aggiunge a mano (senza movimento)
            if flow.name.isEmpty || existingNames.contains(flow.name) { flow.name = defaultName(m) }
        }
        flow.step = 3
    }

    func chooseManual(_ m: CameraModel) {
        flow.model = m; flow.resetTest(); flow.tuyaChosen = nil; flow.ip = ""; flow.foundRTSP = false
        if m.isTuya { flow.tuyaManual = true }
        if case .userAndPassword = m.auth { flow.user = m.defaultUser }
        flow.movable = false
        if flow.name.isEmpty || existingNames.contains(flow.name) { flow.name = defaultName(m) }
        flow.step = 3
    }

    // ------------------------------------------------------------ passo 2 (Tuya, EZVIZ): ricerca in rete

    var searchStep: some View {
        let brand = flow.brand?.id ?? ""
        let mine = flow.found.filter { $0.brand == brand }
        return VStack(alignment: .leading, spacing: 12) {
            HStack {
                Text(brand == "tuya" && flow.sourceTuya == "cloud" ? L("Telecamere del tuo account %@", flow.brand?.name ?? "")
                     : L("Telecamere %@ nella rete del Mac", flow.brand?.name ?? "")).font(.title3.weight(.semibold))
                Spacer()
                if !flow.searching { Button("Cerca di nuovo") { search(brand) } }
            }
            if brand == "tuya", !flow.searching, let src = flow.sourceTuya {
                Label(src == "cloud"
                      ? L("Elenco dal tuo account Tuya (Tuya Cloud collegato): nome dell'app e movimento dalla Live view compresi.")
                      : flow.accountTuya == "errore"
                      ? L("Tuya Cloud è configurato ma non risponde: ho cercato nella rete locale. Le telecamere si aggiungono lo stesso, ma senza il nome dell'app e senza il movimento dalla Live view.")
                      : L("Tuya Cloud non è collegato: ho cercato nella rete locale. Le telecamere si aggiungono lo stesso, ma senza il nome dell'app e senza il movimento dalla Live view (Collegamenti › Tuya Cloud)."),
                      systemImage: src == "cloud" ? "cloud" : "wifi")
                    .font(.caption).foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true)
            }
            if flow.searching {
                HStack(spacing: 8) {
                    ProgressView().controlSize(.small)
                    Text(brand == "tuya" ? L("Controllo il collegamento a Tuya Cloud e cerco le telecamere in rete… (circa 25 secondi)")
                                         : L("Cerco le telecamere EZVIZ in rete… (circa 5 secondi)")).font(.callout)
                }
            } else if let e = scriptErrorDetail("cerca_telecamere.py") {
                // frase che dice cosa fare; la riga tecnica piccola sotto (per chi deve capire il guasto)
                VStack(alignment: .leading, spacing: 4) {
                    Label(L("%@ Premi «Cerca di nuovo» oppure scegli il modello qui sotto e scrivi l'indirizzo a mano.",
                            friendlyScriptError(e) ?? L("La ricerca non è riuscita.")),
                          systemImage: "exclamationmark.triangle.fill")
                        .font(.callout).foregroundStyle(warningColor).fixedSize(horizontal: false, vertical: true)
                    Text(L("Dettagli: %@", e)).font(.caption2).foregroundStyle(.secondary).textSelection(.enabled)
                        .fixedSize(horizontal: false, vertical: true)
                }
            } else if mine.isEmpty {
                Text(brand == "tuya"
                     ? L("Nessuna telecamera Tuya ha risposto. Controlla che la telecamera sia accesa e collegata allo stesso Wi-Fi del Mac (nell'app Smart Life deve risultare in linea), poi «Cerca di nuovo».")
                     : L("Nessuna telecamera EZVIZ ha risposto. Controlla che sia accesa e collegata alla stessa rete del Mac, poi «Cerca di nuovo»."))
                    .font(.callout).foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true)
            } else {
                VStack(spacing: 6) { ForEach(mine) { foundRow($0) } }
            }
            Divider().padding(.vertical, 4)
            Text("Non è nell'elenco? Scegli il modello e scrivi l'indirizzo a mano").font(.headline)
            ForEach(flow.brand?.models ?? []) { m in
                Button { chooseManual(m) } label: {
                    HStack {
                        VStack(alignment: .leading, spacing: 2) {
                            Text(m.name)
                            Text(m.subtitle).font(.caption).foregroundStyle(.secondary)
                        }
                        Spacer()
                        Image(systemName: "chevron.right").foregroundStyle(.secondary)
                    }
                    .padding(10).frame(maxWidth: .infinity)
                    .background(Color.secondary.opacity(0.08), in: RoundedRectangle(cornerRadius: 8))
                    .contentShape(Rectangle())
                }
                .buttonStyle(.plain)
            }
        }
    }

    func foundRow(_ f: FoundCamera) -> some View {
        let added = existingIPs[f.ip] ?? (!f.deviceID.isEmpty && existingTuya.contains(f.deviceID)
            ? (settings.cameras?.children.first { $0.child("tuya")?.child("device_id")?.text == f.deviceID }?.child("nome")?.text ?? "") : nil)
        let m = cameraModel(f.modelID)
        let off = f.rtsp ? nil : !f.inNetwork
            ? (f.online ? L("Non trovata nella rete del Mac: dopo «Usa questa» scrivi l'indirizzo IP (lo trovi nell'elenco dei dispositivi del router).")
                        : L("Non in linea nell'app Smart Life: accendila e collegala al Wi-Fi, poi «Cerca di nuovo»."))
            : (f.brand == "ezviz"
            ? L("Servizio locale spento: nell'app EZVIZ › Impostazioni › Visualizzazione LAN › telecamera › ingranaggio › Impostazioni servizio locale, accendi RTSP.")
            : f.modelID == "tuya.interna"
            ? L("ONVIF spento: nell'app Smart Life apri la telecamera › ingranaggio › ONVIF e accendilo.")
            : L("Il video in rete locale non risponde: controlla la telecamera nell'app."))
        return HStack(alignment: .top, spacing: 10) {
            Image(systemName: added != nil ? "checkmark.circle" : f.rtsp ? "video" : "video.slash")
                .foregroundStyle(added != nil ? Color.secondary : f.rtsp ? Color.green : warningColor).frame(width: 22)
            VStack(alignment: .leading, spacing: 2) {
                Text(f.brand == "tuya" && !f.name.isEmpty ? f.name : (m?.name ?? f.name)).font(.headline)
                Text([f.ip.isEmpty ? L("IP non trovato") : f.ip, f.brand == "tuya" ? (m?.name ?? "") : f.product].filter { !$0.isEmpty }.joined(separator: " · "))
                    .font(.caption).foregroundStyle(.secondary)
                if let a = added {
                    Text("Già aggiunta: «\(a)»").font(.caption).foregroundStyle(.secondary)
                } else if let o = off {
                    Label(o, systemImage: "exclamationmark.triangle.fill").font(.caption).foregroundStyle(warningColor)
                        .fixedSize(horizontal: false, vertical: true)
                }
            }
            Spacer()
            if added == nil { Button("Usa questa") { useFound(f) } }
        }
        .padding(10).frame(maxWidth: .infinity, alignment: .leading)
        .background(Color.secondary.opacity(0.08), in: RoundedRectangle(cornerRadius: 8))
    }

    // ------------------------------------------------------------ passo 2: modello

    var modelStep: some View {
        VStack(alignment: .leading, spacing: 10) {
            Text("Che modello è?").font(.title3.weight(.semibold))
            ForEach(flow.brand?.models ?? []) { m in
                Button {
                    flow.model = m; flow.resetTest()
                    if case .userAndPassword = m.auth { flow.user = m.defaultUser }
                    flow.movable = false
                    if flow.name.isEmpty || existingNames.contains(flow.name) { flow.name = defaultName(m) }
                    flow.step = 3
                } label: {
                    HStack {
                        VStack(alignment: .leading, spacing: 2) {
                            Text(m.name).font(.headline)
                            Text(m.subtitle).font(.callout).foregroundStyle(.secondary)
                        }
                        Spacer()
                        Image(systemName: "chevron.right").foregroundStyle(.secondary)
                    }
                    .padding(12).frame(maxWidth: .infinity)
                    .background(Color.secondary.opacity(0.10), in: RoundedRectangle(cornerRadius: 10))
                    .contentShape(Rectangle())
                }
                .buttonStyle(.plain)
            }
        }
    }

    func defaultName(_ m: CameraModel) -> String {
        let base = m.isEzviz ? "EZVIZ" : L("Nuova telecamera")
        var n = 1
        while existingNames.contains(n == 1 && !m.isEzviz ? base : "\(base) \(n)") || existingNames.contains("\(base) \(n)" + (m.lenses.first?.suffix ?? ""))
                || existingBaseNames.contains(n == 1 && !m.isEzviz ? base : "\(base) \(n)") { n += 1 }
        return n == 1 && !m.isEzviz ? base : "\(base) \(n)"
    }

    // ------------------------------------------------------------ passo 3: collegamento

    var nameError: String? {
        let n = flow.name.trimmingCharacters(in: .whitespaces)
        if n.isEmpty { return L("Dai un nome alla telecamera.") }
        if n.contains("/") || n.contains(":") { return L("Il nome non può contenere / o : (diventa il nome della cartella delle registrazioni).") }
        let names = (flow.model?.lenses ?? [CameraLens(suffix: "", path: "")]).map { n + $0.suffix }
        if names.contains(where: { existingNames.contains($0) }) { return L("C'è già una telecamera con questo nome.") }
        // nome di una telecamera a piu' obiettivi, o (per una a piu' obiettivi) di una camera esistente
        if existingBaseNames.contains(n) || ((flow.model?.lenses.count ?? 1) > 1 && existingNames.contains(n)) {
            return L("C'è già una telecamera con questo nome.")
        }
        return nil
    }
    var ipError: String? {
        guard !(flow.model?.rawAddress ?? false) else { return nil }
        let ip = flow.ip.trimmingCharacters(in: .whitespaces)
        return ip.isEmpty ? L("Scrivi l'indirizzo IP della telecamera.") : (validIP(ip) ? nil : L("Scrivi un indirizzo come 192.168.1.50."))
    }
    var fieldsOK: Bool {
        guard flow.model != nil, nameError == nil, ipError == nil, flow.address != nil else { return false }
        if case .password = flow.model!.auth, flow.password.isEmpty { return false }
        return true
    }

    @ViewBuilder var connectionStep: some View {
        // scelta gia' fatta dall'elenco del passo 2: solo la telecamera scelta, niente secondo elenco
        if flow.brand?.id == "tuya" && !flow.tuyaManual, let c = flow.tuyaChosen {
            tuyaChosenRow(c)
        } else if flow.brand?.id == "tuya" && !flow.tuyaManual {
            tuyaPicker
        }
        if let m = flow.model {
            Text(m.isTuya && flow.tuyaChosen == nil ? L("Telecamera scelta: %@", m.name) : m.name).font(.title3.weight(.semibold))
            if !m.setupSteps.isEmpty && !flow.foundRTSP {      // la ricerca l'ha gia' visto acceso: niente istruzioni
                GroupBox {
                    VStack(alignment: .leading, spacing: 4) {
                        Text("Prima di continuare").font(.headline)
                        ForEach(Array(m.setupSteps.enumerated()), id: \.offset) { i, t in Text("\(i + 1). \(t)").font(.callout) }
                        if !["tuya", "ezviz", "altra"].contains(m.brand), !m.note.isEmpty {
                            Label(m.note, systemImage: "info.circle").font(.caption).foregroundStyle(.secondary)
                                .fixedSize(horizontal: false, vertical: true).padding(.top, 4)
                        }
                    }
                    .frame(maxWidth: .infinity, alignment: .leading)
                }
            }
            Form {
                TextField("Nome", text: $flow.name)
                if let e = nameError, !flow.name.isEmpty { Text(e).font(.caption).foregroundStyle(.red) }
                if m.rawAddress {
                    TextField("Indirizzo della telecamera", text: $flow.rawURL,
                              prompt: Text(m.example.isEmpty ? L("Incolla l'indirizzo che inizia con rtsp://") : L("es. %@", m.example)))
                        .font(.callout.monospaced())
                    if !flow.rawURL.isEmpty {
                        if let a = CameraAddress(url: flow.rawURL.trimmingCharacters(in: .whitespaces)) {
                            Text(L("Indirizzo IP %@", a.host) + (a.user.isEmpty ? "" : L(" · Utente %@", a.user)) + (a.password.isEmpty ? "" : " · Password ••••"))
                                .font(.caption).foregroundStyle(.secondary)
                        } else {
                            Text("L'indirizzo deve iniziare con rtsp:// (es. rtsp://192.168.1.60:554/stream).").font(.caption).foregroundStyle(.red)
                        }
                    }
                    TextField("Utente (se non è nell'indirizzo)", text: $flow.user)
                    secret(L("Password (se non è nell'indirizzo)"))
                } else {
                    TextField("Indirizzo IP", text: $flow.ip, prompt: Text("es. 192.168.1.50"))
                        .disabled(flow.tuyaChosen != nil && !(flow.tuyaChosen?.ip.isEmpty ?? true))
                    if let e = ipError, !flow.ip.isEmpty { Text(e).font(.caption).foregroundStyle(.red) }
                    if let other = existingIPs[flow.ip], !flow.ip.isEmpty {
                        Label("Questo indirizzo è già usato da «\(other)».", systemImage: "exclamationmark.triangle.fill")
                            .font(.caption).foregroundStyle(warningColor)
                    }
                    switch m.auth {
                    case .none: EmptyView()
                    case .optionalPassword:
                        secret(L("Password ONVIF"))
                        Text("Lasciala vuota se non l'hai mai impostata.").font(.caption).foregroundStyle(.secondary)
                    case .password(_, let label, let help, _):
                        secret(label, prompt: L("dall'etichetta della telecamera"))
                        Text(help).font(.caption).foregroundStyle(.secondary)
                        if m.isEzviz, !flow.password.isEmpty, flow.password.count != 6 {
                            Label("Di solito il codice ha 6 lettere maiuscole: controlla l'etichetta.", systemImage: "exclamationmark.triangle.fill")
                                .font(.caption).foregroundStyle(warningColor)
                        }
                    case .userAndPassword:
                        TextField("Utente", text: $flow.user)
                        secret(L("Password"))
                    }
                }
            }
            .formStyle(.grouped).scrollContentBackground(.hidden).scrollDisabled(true).frame(minHeight: 200)
            testRow
        }
    }

    func secret(_ title: String, prompt: String? = nil) -> some View {
        HStack {
            if reveal { TextField(title, text: $flow.password, prompt: prompt.map { Text($0) }) }
            else { SecureField(title, text: $flow.password, prompt: prompt.map { Text($0) }) }
            Button { reveal.toggle() } label: { Image(systemName: reveal ? "eye.slash" : "eye") }.buttonStyle(.borderless)
                .help(reveal ? L("Nascondi la password") : L("Mostra la password"))
                .accessibilityLabel(reveal ? L("Nascondi la password") : L("Mostra la password"))
        }
    }

    /// Cosa manca per provare il collegamento (o che la prova serve per andare avanti): i pulsanti grigi si spiegano.
    var testHint: String {
        if let e = nameError { return flow.name.isEmpty ? e : L("Correggi il nome per continuare.") }
        if let e = ipError { return flow.ip.trimmingCharacters(in: .whitespaces).isEmpty ? L("Scrivi l'indirizzo IP per provare il collegamento.") : e }
        if flow.address == nil { return L("Incolla l'indirizzo che inizia con rtsp:// per provare il collegamento.") }
        if case .password(_, let label, _, _) = flow.model?.auth, flow.password.isEmpty {
            return L("Scrivi il %@ per provare il collegamento.", label.lowercased())
        }
        return L("Premi «Prova collegamento»: serve per andare avanti.")
    }

    var testRow: some View {
        VStack(alignment: .leading, spacing: 8) {
            HStack {
                Button { runTest() } label: { Label("Prova collegamento", systemImage: "play.rectangle") }
                    .disabled(!fieldsOK || flow.testing)
                if flow.testing { ProgressView().controlSize(.small); Text("Collegamento alla telecamera…").font(.caption).foregroundStyle(.secondary) }
            }
            if !flow.testing && flow.testImage == nil && flow.testError == nil {
                Text(testHint).font(.caption).foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true)
            }
            if let img = flow.testImage {
                Image(nsImage: img).resizable().aspectRatio(contentMode: .fit).frame(maxWidth: 300).clipShape(RoundedRectangle(cornerRadius: 6))
                Label(L("Collegamento riuscito") + (flow.resolution.isEmpty ? "" : " · \(flow.resolution)"), systemImage: "checkmark.circle.fill")
                    .foregroundStyle(.green).font(.callout)
            }
            if let e = flow.testError {
                Label(e, systemImage: "exclamationmark.triangle.fill").foregroundStyle(warningColor).font(.callout)
                    .fixedSize(horizontal: false, vertical: true)
            }
        }
    }

    func runTest() {
        guard let a = flow.address else { return }
        flow.testing = true; flow.resetTest()
        testCameraURL(a.url, model: flow.model) { img, err, res in
            flow.testing = false; flow.testImage = img; flow.testError = err; flow.resolution = res
        }
    }

    // Tuya: telecamere dell'account

    @ViewBuilder var tuyaPicker: some View {
        Text("Scegli la telecamera").font(.title3.weight(.semibold))
        switch flow.tuyaState {
        case "carico":
            HStack { ProgressView().controlSize(.small); Text("Leggo le telecamere dal tuo account Tuya e le cerco in rete… (circa 20 secondi)").font(.callout) }
        case "chiavi", "errore":
            GroupBox {
                VStack(alignment: .leading, spacing: 8) {
                    Text(flow.tuyaState == "chiavi"
                         ? L("Per trovare da sola le telecamere Tuya e poterle muovere servono le chiavi di Tuya Cloud.")
                         : L("Non riesco a leggere l'account Tuya.")).font(.callout)
                    HStack {
                        Button("Apri Collegamenti › Tuya Cloud") { settings.selection = "sec:tuya"; dismiss() }
                        Button("Continua senza") { flow.tuyaManual = true; flow.step = 2 }
                    }
                }
                .frame(maxWidth: .infinity, alignment: .leading)
            }
        default:
            ForEach(flow.tuyaList) { c in tuyaRow(c) }
            HStack {
                Button("Aggiorna") { loadTuya() }
                Button("Non è nell'elenco") { flow.tuyaManual = true; flow.step = 2 }
            }
            .font(.callout)
            if flow.tuyaChosen != nil && flow.ip.isEmpty {
                Label("Non l'ho trovata in rete: scrivi l'indirizzo IP (lo trovi nell'elenco dei dispositivi del router).",
                      systemImage: "exclamationmark.triangle.fill")
                    .font(.caption).foregroundStyle(warningColor)
            }
        }
    }

    /// Telecamera dell'account scelta al passo 2: nome dell'app e IP, «Scegline un'altra» torna all'elenco.
    func tuyaChosenRow(_ c: TuyaAccountCamera) -> some View {
        VStack(alignment: .leading, spacing: 6) {
            HStack(alignment: .firstTextBaseline) {
                VStack(alignment: .leading, spacing: 2) {
                    Text("Telecamera scelta: «\(c.name)»").font(.title3.weight(.semibold))
                    Text(flow.ip.isEmpty ? L("Indirizzo IP da scrivere qui sotto") : L("Indirizzo IP %@", flow.ip))
                        .font(.callout).foregroundStyle(.secondary)
                }
                Spacer()
                Button("Scegline un'altra") { back() }      // come «Indietro»: la prova si azzera
            }
            if flow.ip.isEmpty {
                Label("Non l'ho trovata in rete: scrivi l'indirizzo IP (lo trovi nell'elenco dei dispositivi del router).",
                      systemImage: "exclamationmark.triangle.fill")
                    .font(.caption).foregroundStyle(warningColor).fixedSize(horizontal: false, vertical: true)
            }
        }
    }

    func tuyaStatus(_ c: TuyaAccountCamera) -> (String, Color) {
        if existingTuya.contains(c.id) { return (L("già aggiunta"), .secondary) }
        if !c.online { return (L("non in linea"), warningColor) }
        if c.ip.isEmpty { return (L("non trovata in rete"), warningColor) }
        return (c.ip, .secondary)
    }

    func tuyaRow(_ c: TuyaAccountCamera) -> some View {
        let done = existingTuya.contains(c.id)
        let st = tuyaStatus(c)
        let chosen = flow.tuyaChosen?.id == c.id
        return Button { chooseTuya(c) } label: {
            HStack {
                Image(systemName: chosen ? "largecircle.fill.circle" : "circle")
                VStack(alignment: .leading, spacing: 1) {
                    Text(c.name).font(.headline)
                    Text(tuyaModel(c)?.name ?? c.product).font(.caption).foregroundStyle(.secondary)
                }
                Spacer()
                Text(st.0).font(.caption).foregroundStyle(st.1)
            }
            .padding(8).contentShape(Rectangle())
        }
        .buttonStyle(.plain).disabled(done).opacity(done ? 0.5 : 1)
    }

    func tuyaModel(_ c: TuyaAccountCamera) -> CameraModel? {
        let p = c.product.lowercased()
        return cameraModels.first { m in m.tuyaProductNames.contains { p.contains($0) } }
    }

    func chooseTuya(_ c: TuyaAccountCamera) {
        flow.tuyaChosen = c
        flow.model = tuyaModel(c) ?? cameraModel("tuya.lampadina")
        flow.name = c.name
        flow.ip = c.ip
        flow.resetTest()
    }

    func loadTuya() {
        flow.tuyaState = "carico"; flow.tuyaList = []
        runAppScript("tuya_dispositivi.py", ["--camere"]) { obj in
            let d = obj as? [String: Any]
            guard (d?["ok"] as? Bool) == true else {
                flow.tuyaState = (d?["errore"] as? String) == "chiavi" ? "chiavi" : "errore"; return
            }
            flow.tuyaList = ((d?["dispositivi"] as? [[String: Any]]) ?? []).map {
                TuyaAccountCamera(id: $0["device_id"] as? String ?? "", name: $0["nome"] as? String ?? "",
                                  localKey: $0["local_key"] as? String ?? "", product: $0["prodotto"] as? String ?? "",
                                  ip: $0["ip"] as? String ?? "", version: $0["versione_protocollo"] as? String ?? "",
                                  online: $0["in_linea"] as? Bool ?? true)
            }
            flow.tuyaState = ""
            // arrivati da «Cerca in rete»: la camera dell'account con lo stesso IP si sceglie da sola (PTZ, inseguimento)
            if flow.tuyaChosen == nil, !flow.ip.isEmpty,
               let c = flow.tuyaList.first(where: { $0.ip == flow.ip && !existingTuya.contains($0.id) }) {
                // la lettura dura ~20 s: un nome scritto a mano e una prova gia' fatta (stesso modello) restano
                let typed = flow.model.map { flow.name != defaultName($0) } ?? false ? flow.name : ""
                let test = (flow.testImage, flow.testError, flow.resolution, flow.model?.id)
                chooseTuya(c)
                if !typed.isEmpty { flow.name = typed }
                if flow.model?.id == test.3 { flow.testImage = test.0; flow.testError = test.1; flow.resolution = test.2 }
            }
        }
    }

    // ------------------------------------------------------------ passo 4: riepilogo

    var summaryStep: some View {
        let m = flow.model!
        let names = m.lenses.map { flow.name + $0.suffix }
        return VStack(alignment: .leading, spacing: 12) {
            Text("Pronta da aggiungere").font(.title3.weight(.semibold))
            HStack(alignment: .top, spacing: 14) {
                if let img = flow.testImage {
                    Image(nsImage: img).resizable().aspectRatio(contentMode: .fit).frame(width: 220).clipShape(RoundedRectangle(cornerRadius: 6))
                }
                VStack(alignment: .leading, spacing: 6) {
                    // obiettivi a parole: «superiore (grandangolare, fisso) e inferiore (…)»
                    let lensList = m.lenses.map { $0.word + " (" + $0.detail + ")" }
                    let lensText = lensList.dropFirst().reduce(lensList.first ?? "") { L("%@ e %@", $0, $1) }
                    let added = names.count == 1 ? L("Verrà aggiunta **1 telecamera**: %@", names[0])
                        : L("Verrà aggiunta **%@** con %lld obiettivi: %@", flow.name.trimmingCharacters(in: .whitespaces), m.lenses.count, lensText)
                    Text((try? AttributedString(markdown: added)) ?? AttributedString(added))      // già tradotto: niente seconda ricerca
                    Text(L("Modello: %@", m.name) + (flow.resolution.isEmpty ? "" : " · \(flow.resolution)")).foregroundStyle(.secondary)
                    Text(L("Movimento della telecamera: %@", m.isTuya ? (flow.tuyaChosen != nil ? L("sì, dalla Live view")
                                                                       : flow.tuyaList.isEmpty ? L("non disponibile finché non colleghi Tuya Cloud")
                                                                       // «Non è nell'elenco»: l'elenco non si vede piu' al passo precedente
                                                                       : flow.tuyaManual ? L("no: aggiunta a mano, senza i dati dell'account Tuya (se è nell'elenco del tuo account, ricomincia dalla marca e sceglila da lì)")
                                                                       : L("no: torna alla ricerca e scegli la telecamera dall'elenco del tuo account Tuya"))
                                                          : m.fromCatalog ? (flow.movable ? L("sì, dalla Live view") : L("no"))
                                                          : { if case .onvif = m.ptz { return L("sì, dalla Live view") } else { return L("no") } }()))
                        .foregroundStyle(.secondary)
                    if m.fromCatalog, case .onvif = m.ptz {
                        Toggle("La telecamera è motorizzata (si gira e si inclina)", isOn: $flow.movable)
                            .padding(.top, 4)
                        Text("Se la accendi, nella Live view compaiono i comandi per muoverla. Lasciala spenta per le telecamere fisse.")
                            .font(.caption).foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true)
                    }
                }
            }
            // nel modulo (altezza fissa, senza scorrimento) solo le righe sempre presenti: ogni nota facoltativa sta
            // sotto, fuori dal modulo, cosi' non viene mai tagliata
            Form {
                // nessuna voce «Scegli…»: con la posizione da scegliere nessun segmento resta acceso
                Picker("Dove si trova?", selection: $flow.place) {
                    Text("In casa").tag("interna")
                    Text("All'esterno").tag("esterna")
                }
                .pickerStyle(.segmented)
                if multiLens {
                    Picker("Compito degli obiettivi", selection: $flow.lensPlan) {
                        Text("Ognuno analizza da solo").tag("")
                        Text("\(lensWord(m, 0)) principale, \(lensWord(m, 1).lowercased()) di dettaglio").tag("principale")
                    }
                }
                Toggle("Attiva subito", isOn: $flow.activeNow)
            }
            .formStyle(.grouped).scrollContentBackground(.hidden).scrollDisabled(true).frame(height: multiLens ? 150 : 112)
            VStack(alignment: .leading, spacing: 6) {
                if flow.place.isEmpty {
                    Label("Scegli se è in casa o all'esterno per poterla aggiungere.", systemImage: "exclamationmark.triangle.fill")
                        .foregroundStyle(warningColor)
                }
                if multiLens {
                    Text(flow.lensPlan.isEmpty
                         ? L("I due obiettivi lavorano come due telecamere separate: ognuno analizza e avvisa per conto suo.")
                         : L("L'obiettivo di dettaglio non analizza: a ogni evento del principale registra anche lui uno spezzone."))
                        .foregroundStyle(.secondary)
                }
                Text(flow.activeNow ? L("Accesa: analizza persone e veicoli appena salvi. Gli avvisi partono solo dopo che li attivi nella sua scheda.")
                                    : L("Spenta: non analizza finché non la accendi (dalla sua scheda o dal menu «Telecamere»)."))
                    .foregroundStyle(.secondary)
            }
            .font(.callout).fixedSize(horizontal: false, vertical: true)
            nextSteps
        }
        .onAppear {
            if flow.place.isEmpty { flow.place = defaultPlace(m) }
        }
    }

    var multiLens: Bool { (flow.model?.lenses.count ?? 1) > 1 }

    /// «Superiore» dall'obiettivo «Obiettivo superiore» del catalogo (parola breve `word`, tradotta).
    func lensWord(_ m: CameraModel, _ i: Int) -> String {
        let n = m.lenses[safe: i]?.word ?? ""
        return n.isEmpty ? L("Obiettivo %lld", i + 1) : n.prefix(1).uppercased() + n.dropFirst()
    }

    /// Cosa resta da fare dopo «Aggiungi»: la telecamera e' solo nelle impostazioni aperte, e la telecamera nuova
    /// nasce con i due eventi che avvisano spenti (versione 2: tutto si sceglie nella sua scheda).
    var nextSteps: some View {
        let steps = [flow.activeNow ? L("Premi «Salva» in basso: solo allora la telecamera parte.")
                                    : L("Premi «Salva» in basso per salvarla."),
                     L("Nella scheda della telecamera disegna l'area «dentro» la proprietà: senza, «Estraneo nella proprietà» non scatta."),
                     L("Nella sezione «Notifiche» della scheda attiva gli eventi che vuoi e scegli dove inviarli.")]
        return VStack(alignment: .leading, spacing: 3) {
            Text("Dopo «Aggiungi»").font(.callout.weight(.semibold))
            ForEach(Array(steps.enumerated()), id: \.offset) { i, s in Text("\(i + 1). \(s)") }
            Text("Eventi, invii, allarme e automazioni restano spenti finché non li accendi tu.").foregroundStyle(.secondary)
        }
        .font(.callout).fixedSize(horizontal: false, vertical: true)
    }

    func add() {
        guard var m = flow.model, let base = flow.address, let cams = settings.cameras else { return }
        if m.fromCatalog && !flow.movable { m.ptz = .none }
        let days = settings.root.child("giorni_conservazione_predefiniti")?.text ?? "1"
        let tuya: [String: String]? = flow.tuyaChosen.map {
            ["device_id": $0.id, "local_key": $0.localKey, "versione_protocollo": $0.version.isEmpty ? (m.tuyaVersion ?? "3.3") : $0.version, "nome": $0.name]
        }
        var nodes: [JNode] = []
        for (i, lens) in m.lenses.enumerated() {
            var a = base
            if !m.hasPath { a.path = lens.path }
            nodes.append(newCameraNode(model: m, lens: i + 1, name: flow.name.trimmingCharacters(in: .whitespaces) + lens.suffix,
                                       address: a, active: flow.activeNow,
                                       days: days, tuya: tuya, place: flow.place))
        }
        // compito degli obiettivi scelto nel riepilogo (vuoto = indipendenti, come prima)
        if flow.lensPlan == "principale", nodes.count > 1 {
            setLensRole(nodes[0], "principale")
            for n in nodes.dropFirst() { setLensRole(n, "dettaglio") }
        }
        cams.children += nodes
        settings.selection = "cam:" + nodes[0].id.uuidString
        settings.objectWillChange.send()
        dismiss()
    }
}
