import SwiftUI

/// Avvio dell'analisi su evento della camera (telecamere[i].avvio_analisi): sempre, oppure solo quando la camera
/// segnala uno degli eventi scelti. Gli eventi disponibili si leggono dalla camera (camera_events.py --elenco)
/// e restano in CODE/eventi_camere.json.
/// Profilo del modello della camera (camera_events.py --elenco -> eventi_camere.json): decide cosa mostra la scheda.
struct CameraEventInfo {
    var events: [(id: String, name: String)] = []
    var notes: [String] = []
    var humanoidFilter: Bool? = nil
    var read: String = ""
    var model = ""            // prodotto Tuya (es. "Light Bulb Cam", "telecamera interna")
    var channel = ""          // "ONVIF" / "Tuya locale" / ""
    var tracking = false      // il modello ha l'inseguimento
    var detection = false     // il modello ha rilevamento movimento + figura umanoide (Tuya)
    /// lettura con errori (ONVIF in timeout, cloud Tuya non raggiungibile...): un elenco vuoto non vuol dire
    /// «la telecamera non segnala i movimenti» (camera_events.py scrive comunque «letto» ed «eventi»: [])
    var readFailed = false
}

extension Notification.Name {
    static let cameraProfileUpdated = Notification.Name("cameraProfileUpdated")
}

func loadCameraEvents(_ name: String) -> CameraEventInfo? {
    guard let data = try? Data(contentsOf: Paths.data("eventi_camere.json")),
          let obj = try? JSONSerialization.jsonObject(with: data) as? [String: Any],
          let cams = obj["telecamere"] as? [String: Any], let c = cams[name] as? [String: Any] else { return nil }
    var info = CameraEventInfo()
    for e in (c["eventi"] as? [[String: Any]]) ?? [] {
        if let id = e["id"] as? String { info.events.append((id, (e["nome"] as? String) ?? id)) }
    }
    info.notes = ((c["note"] as? [String]) ?? []) + ((c["errore"] as? String).map { [$0] } ?? [])
    info.readFailed = c["errore"] != nil
        || info.notes.contains { $0.hasPrefix("ONVIF:") || $0.hasPrefix("modello Tuya non letto") }
    info.humanoidFilter = c["filtro_umanoide"] as? Bool
    info.read = (c["letto"] as? String) ?? ""
    info.model = (c["modello"] as? String) ?? ""
    info.channel = (c["canale"] as? String) ?? ""
    info.tracking = (c["inseguimento"] as? Bool) ?? false
    info.detection = (c["rilevamento"] as? Bool) ?? false
    return info
}

/// Ultima riga utile dell'uscita di uno script (niente traceback), con le cause comuni in parole semplici.
private func lastUsefulLine(_ text: String) -> String {
    if text.contains("ModuleNotFoundError") || text.contains("No module named") || text.contains(installProblemMarker) {
        return L("il programma non è installato correttamente: esegui di nuovo l'installazione")
    }
    return text.components(separatedBy: "\n").map { $0.trimmingCharacters(in: .whitespaces) }
        .last { !$0.isEmpty && !$0.hasPrefix("File \"") && !$0.hasPrefix("Traceback") } ?? ""
}
/// coda dei messaggi d'errore: cosa controllare (niente rete se il problema e' l'installazione).
/// button: pulsante da premere dopo (nil = «e riprova»)
private func reachHint(_ e: String, button: String? = nil) -> String {
    if e.contains("installazione") || e.contains(L("il programma non è installato correttamente: esegui di nuovo l'installazione")) { return "." }
    return ". " + (button.map { L("Controlla che la telecamera e il cloud Tuya siano raggiungibili, poi premi «%@».", $0) }
                   ?? L("Controlla che la telecamera e il cloud Tuya siano raggiungibili e riprova."))
}
/// segno lasciato da runCameraEvents quando il Python del programma non parte
private let installProblemMarker = "[avvio dello script non riuscito]"

/// Stato delle funzioni di rilevamento Tuya (camera_events.py --rilevamento / --attiva-rilevamento).
struct DetectionStatus {
    var items: [(name: String, needed: Bool, present: Bool, on: Bool?)] = []
    var toEnable: [String] = []      // codici
    var toEnableNames: [String] = []
    var error: String?

    init(json text: String) {
        let line = text.split(separator: "\n").last(where: { $0.hasPrefix("{") }).map(String.init) ?? ""
        guard let d = line.data(using: .utf8), let o = try? JSONSerialization.jsonObject(with: d) as? [String: Any] else {
            let last = lastUsefulLine(text)
            error = last.isEmpty ? L("nessuna risposta") : last.trimmingCharacters(in: CharacterSet(charactersIn: ". "))
            return
        }
        // senza punto finale: i messaggi dell'app ci aggiungono cosa fare
        error = (o["errore"] as? String).map { $0.trimmingCharacters(in: CharacterSet(charactersIn: ". \n")) }
        for f in (o["funzioni"] as? [[String: Any]]) ?? [] {
            items.append(((f["nome"] as? String) ?? "?", (f["necessaria"] as? Bool) ?? false,
                          (f["presente"] as? Bool) ?? false, f["attiva"] as? Bool))
        }
        toEnable = (o["da_attivare"] as? [String]) ?? []
        toEnableNames = ((o["funzioni"] as? [[String: Any]]) ?? []).filter { toEnable.contains(($0["codice"] as? String) ?? "") }
            .compactMap { $0["nome"] as? String }
    }

    var summary: String {
        items.filter { $0.present }.map { "\($0.name): \($0.on == true ? L("sì") : L("no"))" }.joined(separator: " · ")
    }
}

func runCameraEvents(_ args: [String], done: @escaping (String, Int32) -> Void) {
    DispatchQueue.global().async {
        let p = Process()
        p.executableURL = Paths.python
        p.arguments = ["-I", Paths.script("camera_events.py").path] + args
        let out = Pipe()
        p.standardOutput = out; p.standardError = out
        var text = ""
        var status: Int32 = -1
        do {
            try p.run()
            text = String(decoding: out.fileHandleForReading.readDataToEndOfFile(), as: UTF8.self)
            p.waitUntilExit()
            status = p.terminationStatus
        } catch { text = installProblemMarker + " \(error)" }
        DispatchQueue.main.async { done(text, status) }
    }
}

/// Lettura del file salvato (model.originalText) tenuta in memoria finche' il testo non cambia.
private var savedConfigCache: (text: String, root: JNode)?

/// La telecamera com'e' nel file salvato, cercata per nome come fanno gli script (nil = non salvata con questo nome).
private func savedCameraNode(_ model: SettingsModel, named name: String) -> JNode? {
    if savedConfigCache?.text != model.originalText {
        var p = JParser(model.originalText)
        guard let r = try? p.parse() else { return nil }
        savedConfigCache = (model.originalText, r)
    }
    let r = savedConfigCache?.root
    return (r?.child("telecamere") ?? r?.child("cameras"))?.children.first { $0.child("nome")?.text == name }
}

struct AnalysisStartSection: View {
    @ObservedObject var cam: JNode
    @ObservedObject var block: JNode
    @EnvironmentObject var model: SettingsModel
    @State private var info: CameraEventInfo?
    @State private var reading = false
    @State private var output: String?
    @State private var detection: DetectionStatus?
    @State private var checking = false
    @State private var askEnable: DetectionStatus?
    @State private var askDisable = false
    /// «Solo su evento» scelto prima di salvare la camera: al salvataggio si controlla il rilevamento sulla camera
    @State private var checkAfterSave = false

    var name: String { cam.child("nome")?.text ?? "" }
    var onEvent: Bool { block.child("solo_su_evento")?.flag ?? false }
    var chosen: [String] { block.child("eventi")?.children.map { $0.text } ?? [] }
    var isTuya: Bool { cam.child("tuya") != nil }
    /// profilo letto davvero dalla camera (una voce senza «letto», es. scritta con l'indirizzo da compilare, non vale)
    var profile: CameraEventInfo? { info?.read.isEmpty == false ? info : nil }
    /// rilevamento della camera da accendere/spegnere (solo modelli Tuya che lo hanno)
    var hasDetection: Bool { isTuya && (profile?.detection ?? true) }
    var addressMissing: Bool { (cam.child("url")?.text ?? "").contains("INSERISCI") }
    /// gli script cercano la camera per nome nel file salvato: nuova, rinominata o con l'indirizzo cambiato -> prima Salva
    var saved: Bool { model.savedCameraMatches(cam) }
    /// rilevamento Tuya: lo script cerca la camera per nome nel file salvato e usa solo il suo device_id (non l'indirizzo)
    var detectionSaved: Bool {
        guard let s = savedCameraNode(model, named: name) else { return false }
        return s.child("tuya")?.child("device_id")?.text == cam.child("tuya")?.child("device_id")?.text
    }
    /// Nomi con cui la camera puo' stare fra gli spegnimenti rimandati: quello a video e quello del file, se l'hai
    /// rinominata senza salvare (save() riporta il nome vecchio al nuovo prima del comando).
    var pendingNames: [String] {
        [name] + model.cameraRenames().map.filter { $0.value == name && $0.key != name }.map(\.key)
    }
    var pendingOff: Bool { pendingNames.contains { model.pendingDetectionOff.contains($0) } }
    /// «Solo su evento» nel file salvato (voce assente = analisi continua, come il servizio; nil = camera non salvata)
    var savedOnEvent: Bool? {
        savedCameraNode(model, named: name).map { $0.child("avvio_analisi")?.child("solo_su_evento")?.flag ?? false }
    }
    /// voce assente = accesa (come il servizio)
    var cameraOn: Bool { (cam.child("attiva") ?? cam.child("enabled")).map { $0.kind != .bool || $0.flag } ?? true }
    /// telecamera accesa (quindi in analisi, versione 2): solo allora si propone di accendere il rilevamento sulla
    /// telecamera (cloud); a telecamera spenta la sezione si prepara e basta (la domanda arriva accendendola)
    var effective: Bool { cameraOn }
    /// profilo letto e nessun evento utilizzabile: «Solo su evento» non avrebbe effetto
    /// (solo se la lettura e' riuscita: con un errore passeggero la scelta resta possibile)
    var noEvents: Bool { profile.map { $0.events.isEmpty && !$0.readFailed } ?? false }
    /// lettura con errori e nessun evento: non si sa ancora se la telecamera li manda
    var eventsUnread: Bool { profile.map { $0.events.isEmpty && $0.readFailed } ?? false }
    /// come il servizio (events.watch_camera): con «Solo su evento» e almeno un evento scelto l'accecamento non si controlla
    var blindingOff: Bool {
        onEvent && !chosen.isEmpty && camEventOn(cam, "accecamento")
    }

    var body: some View {
        Section {
            HStack {
                if reading {
                    ProgressView().controlSize(.small)
                    Text("Riconoscimento del modello della telecamera…").font(.caption).foregroundStyle(.secondary)
                } else if let info = profile, !addressMissing, saved {
                    // nome leggibile del catalogo (lo stesso dell'intestazione); quello del cloud nel suggerimento
                    Label(modelLine(info), systemImage: "camera.viewfinder").font(.caption).foregroundStyle(.secondary)
                        .help(modelHelp(info))
                } else {
                    // una sola riga finché manca un passo: le altre indicazioni compaiono dopo
                    Text(addressMissing ? L("Compila l'indirizzo della telecamera per riconoscerne il modello.")
                         : !saved ? (onEvent && hasDetection ? L("Salva la telecamera: poi ne riconosco il modello e controllo il rilevamento da solo.")
                                                             : L("Salva la telecamera: poi ne riconosco il modello da solo."))
                                        : L("Modello della telecamera non ancora riconosciuto: premi «Aggiorna»."))
                        .font(.caption).foregroundStyle(.secondary)
                }
                Spacer()
                Button("Aggiorna") { readEvents() }.controlSize(.small).disabled(reading || addressMissing || !saved)
                    .help("Rilegge dalla telecamera e dal cloud Tuya modello, eventi e funzioni")
            }
            LabeledContent {
                Picker("", selection: Binding(get: { onEvent }, set: { v in
                    if v && noEvents && !onEvent { return }   // la telecamera non manda eventi: nessun effetto
                    setField(block, "solo_su_evento", v)
                    if v && chosen.isEmpty, let info { for e in info.events { toggle(e.id, true) } }  // eventi del modello
                    // eventi Tuya (esterne): segnale singolo e camera muta per qualche minuto -> analisi piu' lunga
                    if v, info?.channel == "Tuya locale", let d = block.child("secondi_dopo_evento"), d.text == "20" { d.text = "120" }
                    block.objectWillChange.send()
                    if v { pendingNames.forEach { model.pendingDetectionOff.remove($0) } }   // di nuovo «Solo su evento»: niente spegnimento
                    checkAfterSave = v && hasDetection && !detectionSaved   // camera non salvata: si controlla dopo «Salva»
                    if v && hasDetection && detectionSaved && effective { checkDetection(prompt: true) }
                    if !v && hasDetection && detectionSaved { offerDisable() }
                })) {
                    Text("Sempre (analisi continua)").tag(false)
                    Text("Solo su evento della telecamera").tag(true)
                        .disabled(noEvents && !onEvent)     // gia' scelta e salvata: resta, per poterla togliere
                }
                .labelsHidden().frame(maxWidth: 260)
            } label: { row(L("Quando analizzare"), "solo_su_evento") }
            if onEvent && hasDetection && !detectionSaved {
                // telecamera non salvata: basta la riga «Salva la telecamera…» in testa
                if saved {
                    Label("Salva la telecamera: poi controllo se il rilevamento è acceso sulla telecamera (senza, la telecamera non manda gli eventi e l'analisi non parte).",
                          systemImage: "exclamationmark.triangle").font(.caption).foregroundStyle(warningColor)
                }
            } else if onEvent && hasDetection && !noEvents {
                HStack(alignment: .firstTextBaseline) {
                    if checking {
                        ProgressView().controlSize(.small)
                        Text("Controllo la telecamera…").font(.caption).foregroundStyle(.secondary)
                    } else if let d = detection {
                        if let e = d.error {
                            Label(L("Controllo non riuscito: %@", e) + reachHint(e),
                                  systemImage: "exclamationmark.triangle").font(.caption).foregroundStyle(warningColor)
                        } else {
                            Label(L("Sulla telecamera: %@", d.summary) + (d.toEnable.isEmpty || effective ? "" : ". " + L("Da attivare da qui quando la telecamera è accesa e in analisi.")),
                                  systemImage: d.toEnable.isEmpty ? "checkmark.circle" : "exclamationmark.triangle")
                                .font(.caption).foregroundStyle(d.toEnable.isEmpty ? Color.secondary : warningColor)
                        }
                    }
                    Spacer()
                    // a telecamera spenta o senza riconoscimento si verifica soltanto: niente accensione dal cloud
                    Button(detection?.toEnable.isEmpty == false && effective ? L("Attiva sulla telecamera…") : L("Verifica sulla telecamera")) {
                        if let d = detection, !d.toEnable.isEmpty, effective { askEnable = d } else { checkDetection(prompt: effective) }
                    }
                    .disabled(checking)
                }
            }
            if onEvent {
                if let info, info.events.count == 1, let e = info.events.first {
                    LabeledContent("Evento") { Text(e.name).foregroundStyle(.secondary) }
                        .onAppear { if !chosen.contains(e.id) { toggle(e.id, true) } }
                } else if let info, !info.events.isEmpty {
                    ForEach(info.events, id: \.id) { e in
                        Toggle(isOn: Binding(get: { chosen.contains(e.id) }, set: { on in toggle(e.id, on) })) {
                            Text(e.name)
                        }
                    }
                    let unknown = chosen.filter { id in !info.events.contains { $0.id == id } }
                    ForEach(unknown, id: \.self) { id in
                        Toggle(isOn: Binding(get: { true }, set: { on in toggle(id, on) })) {
                            Text(L("%@ (non più offerto dalla telecamera)", id)).foregroundStyle(.orange)
                        }
                    }
                } else if eventsUnread {
                    Label("Eventi della telecamera non letti: premi «Aggiorna».",
                          systemImage: "exclamationmark.triangle").font(.caption).foregroundStyle(warningColor)
                } else if noEvents {
                    // profilo letto senza eventi: una riga sola (la mancanza del modello la dice gia' la riga in testa)
                    Label("Questa telecamera non segnala i movimenti: si analizza sempre. Scegli «Sempre (analisi continua)».",
                          systemImage: "exclamationmark.triangle").font(.caption).foregroundStyle(warningColor)
                }
                if chosen.isEmpty, let info, !info.events.isEmpty, saved {
                    Label("Nessun evento scelto: l'analisi resta continua.", systemImage: "exclamationmark.triangle")
                        .font(.caption).foregroundStyle(warningColor)
                }
                if blindingOff {
                    Label("Con «Solo su evento» l'evento «Telecamera accecata o oscurata» non scatta: il controllo dell'accecamento lavora solo con l'analisi continua.",
                          systemImage: "exclamationmark.triangle").font(.caption).foregroundStyle(warningColor)
                }
                ForEach(profile?.notes ?? [], id: \.self) { n in
                    Label(n, systemImage: "info.circle").font(.caption).foregroundStyle(.secondary)
                }
                if let h = info?.humanoidFilter, chosen.contains("tuya:115") {
                    Text("Filtro umanoide dell'app Smart Life: \(h ? L("acceso (solo persone)") : L("spento (qualsiasi movimento)")).")
                        .font(.caption).foregroundStyle(.secondary)
                }
                // intervalli come il servizio (events.py: almeno 2 s di memoria e 1 s dopo l'evento)
                numberRow("secondi_buffer", UnitSpec(label: L("L'analisi parte da prima del segnale di"), unit: L("secondi"), range: 2...60))
                numberRow("secondi_dopo_evento", UnitSpec(label: L("e continua dopo la fine del segnale per"), unit: L("secondi"), range: 1...600))
                if info?.channel == "Tuya locale", block.child("secondi_dopo_evento")?.text == "120" {
                    Text("120 secondi: questa telecamera manda un solo segnale e poi resta muta qualche minuto.")
                        .font(.caption).foregroundStyle(.secondary)
                }
            }
            if !onEvent && pendingOff {
                Label("Il rilevamento sulla telecamera si spegne quando salvi le impostazioni (buttando le modifiche resta acceso).",
                      systemImage: "clock").font(.caption).foregroundStyle(.secondary)
            }
            Text(onEvent
                 ? L("Il Mac guarda solo quando la telecamera segnala un movimento, partendo dai secondi già in memoria (nessun file scritto). Se la telecamera non si accorge della persona (lontana, al buio, rilevamento poco affidabile o spento, anche dall'app Smart Life) l'analisi non parte e la persona non viene vista. Se il collegamento con gli eventi si interrompe per più di un minuto e mezzo, si analizza di continuo finché non torna.")
                 : L("Ogni immagine viene controllata: nessun ritardo, ma il Mac lavora di continuo."))
                .font(.caption).foregroundStyle(.secondary)
        } header: {
            Text("Avvio dell'analisi")
        }
        .onAppear {
            info = loadCameraEvents(name)
            // camera mai letta (o letta quando l'indirizzo era da compilare): riconoscimento automatico del modello,
            // solo se e' salvata com'e' a video (lo script la cerca nel file); senza avviso se non riesce
            if profile == nil && !addressMissing && saved && !reading { readEvents(auto: true) }
            if onEvent && hasDetection && detectionSaved && detection == nil { checkDetection(prompt: false) }
        }
        // salvata solo ora (nuova, rinominata, indirizzo cambiato): le letture saltate partono adesso
        .onChange(of: saved) { _, s in
            if s && profile == nil && !addressMissing && !reading { readEvents(auto: true) }
        }
        .onChange(of: detectionSaved) { _, s in
            guard s else { return }
            if effective && onEvent && hasDetection && !checking && (checkAfterSave || detection == nil) {
                checkDetection(prompt: true, quiet: true)
            }
            checkAfterSave = false
        }
        .onChange(of: effective) { _, on in
            // telecamera accesa o riconoscimento acceso ora: se serve, si chiede di accendere il rilevamento
            if on && onEvent && hasDetection && detectionSaved && !noEvents && !checking { checkDetection(prompt: true, quiet: true) }
        }
        .confirmationDialog("Spegnere il rilevamento su \(name)?", isPresented: $askDisable) {
            Button("Spegni sulla telecamera") {
                guard !onEvent else { return }   // nel frattempo di nuovo «Solo su evento»: niente spegnimento
                if savedOnEvent == false {
                    disableDetection()           // «Sempre» e' gia' la scelta salvata
                } else {
                    // «Sempre» non ancora salvato: il comando parte al salvataggio (buttando le modifiche resta acceso)
                    model.pendingDetectionOff.insert(name)
                    block.objectWillChange.send()
                }
            }
            Button("Lascia acceso", role: .cancel) { }
        } message: {
            Text(savedOnEvent == false
                 ? L("Con l'analisi continua non servono il rilevamento del movimento e della figura umanoide della telecamera. Spenti, la telecamera non manda più neanche le notifiche dell'app Smart Life.")
                 : L("Con l'analisi continua non servono il rilevamento del movimento e della figura umanoide della telecamera. Spenti, la telecamera non manda più neanche le notifiche dell'app Smart Life. Si spegne quando salvi le impostazioni."))
        }
        .confirmationDialog("Attivare il rilevamento su \(name)?",
                            isPresented: Binding(get: { askEnable != nil }, set: { if !$0 { askEnable = nil } })) {
            Button("Attiva") { if let d = askEnable { enableDetection(d) }; askEnable = nil }
            Button("Non ora", role: .cancel) { askEnable = nil }
        } message: {
            Text("Sulla telecamera sono spenti: \((askEnable?.toEnableNames ?? []).joined(separator: ", ")). Senza, la telecamera non manda gli eventi e l'analisi non parte. Vengono accesi subito dal cloud Tuya e restano accesi anche se poi non salvi: per spegnerli rimetti «Sempre» e salva. L'app Smart Life manderà anche le sue notifiche (si possono silenziare dall'app).")
        }
        .onChange(of: name) { _, n in info = loadCameraEvents(n) }
        .alert("Eventi della telecamera", isPresented: Binding(get: { output != nil }, set: { if !$0 { output = nil } })) {
            Button("OK", role: .cancel) { output = nil }
        } message: { Text(output ?? "") }
    }

    /// Legge dal cloud se rilevamento con notifica e figura umanoide sono accesi; con prompt chiede di accenderli
    /// (o dice che sono gia' attivi). quiet: chiede solo se c'e' da accendere (esito ed errori restano nella riga).
    func checkDetection(prompt: Bool, quiet: Bool = false) {
        checking = true
        runCameraEvents(["--rilevamento", name]) { text, _ in
            checking = false
            let d = DetectionStatus(json: text)
            detection = d
            guard prompt else { return }
            if quiet && (d.error != nil || d.toEnable.isEmpty) { return }
            if let e = d.error {
                output = L("Non ho potuto verificare il rilevamento sulla telecamera: %@", e) + reachHint(e, button: L("Verifica sulla telecamera"))
            } else if d.toEnable.isEmpty {
                output = L("Su %@ il rilevamento del movimento con notifica e il rilevamento della figura umanoide sono già attivi: non serve attivare nulla.", name)
            } else {
                askEnable = d
            }
        }
    }

    /// Tornando a "Sempre": se sulla camera rilevamento o figura umanoide sono accesi, chiede se spegnerli.
    func offerDisable() {
        checking = true
        runCameraEvents(["--rilevamento", name]) { text, _ in
            checking = false
            let d = DetectionStatus(json: text)
            detection = d
            // rimesso «Solo su evento» durante la lettura: niente domanda
            if !onEvent && d.error == nil && d.items.contains(where: { $0.needed && $0.present && $0.on == true }) { askDisable = true }
        }
    }

    func disableDetection() {
        checking = true
        runCameraEvents(["--disattiva-rilevamento", name]) { text, _ in
            checking = false
            let r = DetectionStatus(json: text)
            detection = r
            if let e = r.error {
                output = L("Spegnimento non riuscito: %@", e) + reachHint(e)
            } else if r.items.contains(where: { $0.needed && $0.present && $0.on == true }) {
                output = L("La telecamera non ha confermato lo spegnimento: controlla che sia in linea e riprova.")
            } else {
                output = L("Su %@ rilevamento del movimento e figura umanoide spenti.", name)
            }
        }
    }

    func enableDetection(_ d: DetectionStatus) {
        checking = true
        runCameraEvents(["--attiva-rilevamento", name]) { text, _ in
            checking = false
            let r = DetectionStatus(json: text)
            detection = r
            if let e = r.error {
                output = L("Attivazione non riuscita: %@", e) + reachHint(e)
            } else if r.toEnable.isEmpty {
                output = L("Attivati su %@: %@.", name, d.toEnableNames.joined(separator: ", "))
            } else {
                output = L("La telecamera non ha confermato: ancora spenti %@. Controlla che sia in linea e riprova.", r.toEnableNames.joined(separator: ", "))
            }
        }
    }

    func toggle(_ id: String, _ on: Bool) {
        guard let list = block.child("eventi") else { return }
        if on, !chosen.contains(id) {
            list.children.append(JNode(kind: .string, text: id))
        } else if !on {
            list.children.removeAll { $0.text == id }
        }
        block.objectWillChange.send()
    }

    /// auto: lettura partita da sola all'apertura della scheda (nessun avviso se non riesce).
    func readEvents(auto: Bool = false) {
        reading = true
        let n = name
        DispatchQueue.global().async {
            let p = Process()
            p.executableURL = Paths.python
            p.arguments = ["-I", Paths.script("camera_events.py").path, "--elenco", n]
            let out = Pipe()
            p.standardOutput = out; p.standardError = out
            var text = ""
            var status: Int32 = -1
            do {
                try p.run()
                text = String(decoding: out.fileHandleForReading.readDataToEndOfFile(), as: UTF8.self)
                p.waitUntilExit()
                status = p.terminationStatus
            } catch { text = installProblemMarker + " \(error)" }
            DispatchQueue.main.async {
                reading = false
                info = loadCameraEvents(n)
                NotificationCenter.default.post(name: .cameraProfileUpdated, object: n)
                if !auto && (status != 0 || info == nil) {
                    // ultima riga utile al posto del testo grezzo dello script (traceback)
                    let last = lastUsefulLine(text)
                    // camera_events.py --elenco (uscita 1) dice cosa fare; «Aggiorna» si aggiunge qui, una volta sola
                    let base = last.isEmpty ? L("Lettura non riuscita.") : L("Lettura non riuscita: %@", last)
                    output = base + (last.contains("«Aggiorna»") || last.contains(L("«Aggiorna»")) ? "" : " " + L("Riprova con «Aggiorna»."))
                }
            }
        }
    }

    func modelLine(_ info: CameraEventInfo) -> String {
        let moves = !info.channel.isEmpty ? L("segnala da sola i movimenti")
            : info.events.isEmpty && info.readFailed ? L("eventi non letti: premi «Aggiorna»")
            : L("non segnala i movimenti: si analizza sempre")
        return L("Modello: %@", recognizeModel(cam).name) + " · " + moves
    }

    func modelHelp(_ info: CameraEventInfo) -> String {
        let cloud = info.model.isEmpty ? "" : L("Prodotto nel cloud: %@.", info.model) + " "
        let channel = info.channel == "Tuya locale" ? L("Tuya locale") : info.channel
        return cloud + (info.channel.isEmpty ? "" : L("Canale degli eventi: %@.", channel))
    }

    func row(_ title: String, _ key: String) -> some View {
        HStack(spacing: 6) {
            Text(title)
            InfoButton(text: helpText("telecamera.avvio_analisi", key))
        }
    }

    func numberRow(_ key: String, _ spec: UnitSpec) -> some View {
        LabeledContent {
            if let n = block.child(key) { UnitNumberField(node: n, spec: spec) }
        } label: { row(spec.label, key) }
    }
}

/// Inseguimento delle camere Tuya (telecamere[i].inseguimento, DP 161 motion_tracking): l'interruttore cambia config
/// e lo applica subito alla camera dal cloud (camera_events.py --inseguimento); il servizio lo riallinea all'avvio.
struct TrackingSection: View {
    @ObservedObject var cam: JNode
    @ObservedObject var node: JNode
    @EnvironmentObject var model: SettingsModel
    @State private var cameraState: Bool?
    @State private var readAt: Date?
    @State private var busy = false
    @State private var note: String?
    /// accensione in attesa di conferma (ci sono aree «dentro»: girando, la telecamera le sposta)
    @State private var askAreas = false
    /// letta dalla telecamera: non ha l'inseguimento (interruttore spento, con il motivo nella riga sotto)
    @State private var noTracking = false

    var name: String { cam.child("nome")?.text ?? "" }
    /// lo script cerca la camera per nome nel file salvato
    var saved: Bool { model.savedCameraMatches(cam) }
    /// valore diverso da quello nel file salvato: al prossimo avvio il programma rimetterebbe quello salvato
    var unsavedValue: Bool {
        savedCameraNode(model, named: name).map { ($0.child("inseguimento")?.flag ?? false) != node.flag } ?? true
    }
    static let unsavedNote = L("Salva la telecamera: poi l'inseguimento si applica alla telecamera al prossimo avvio del programma.")

    var body: some View {
        Section {
            LabeledContent {
                HStack {
                    if busy { ProgressView().controlSize(.small) }
                    Toggle("", isOn: Binding(get: { node.flag }, set: { v in
                        if v && !node.flag && hasInsideArea(cam) { askAreas = true } else { set(v) }
                    })).labelsHidden().toggleStyle(.switch).disabled(busy || (noTracking && !node.flag))
                }
            } label: {
                HStack(spacing: 6) {
                    Text("Segui chi si muove (la telecamera ruota da sola)")
                    InfoButton(text: helpText("telecamera", "inseguimento"))
                }
            }
            HStack(alignment: .firstTextBaseline) {
                Text(statusText).font(.caption).foregroundStyle(mismatch ? Color.orange : Color.secondary)
                Spacer()
                if saved {
                    Button("Rileggi") { read() }.controlSize(.small).disabled(busy)
                        .help("Rilegge dalla telecamera (cloud Tuya) se l'inseguimento è acceso o spento")
                }
            }
        } header: { Text("Inseguimento") }
        .confirmationDialog("Accendere l'inseguimento?", isPresented: $askAreas) {
            Button("Accendi") { set(true) }
            Button("Annulla", role: .cancel) { }
        } message: {
            Text("Con l'inseguimento la telecamera si gira da sola e le aree disegnate non corrispondono più all'immagine: l'avviso «Estraneo nella proprietà» può non scattare per chi entra o scattare per chi resta fuori.")
        }
        .onAppear {
            guard cameraState == nil && !busy && saved else { return }
            // letto da meno di 5 minuti: niente nuova richiesta al cloud a ogni apertura della pagina
            if let c = model.trackingState[name], Date().timeIntervalSince(c.1) < 300 {
                cameraState = c.0; readAt = c.1
                noTracking = c.0 == nil
                if noTracking { note = L("La telecamera non ha l'inseguimento: l'interruttore non ha effetto.") }
            } else {
                read()
            }
        }
    }

    func set(_ v: Bool) {
        node.flag = v; cam.objectWillChange.send()
        if saved { apply(v) } else { note = TrackingSection.unsavedNote }
    }

    var mismatch: Bool { cameraState != nil && cameraState != node.flag }

    var statusText: String {
        if let n = note, !(saved && n == TrackingSection.unsavedNote) { return n }   // salvata: l'avviso non vale piu'
        if !saved && cameraState == nil { return L("Salva la telecamera per leggere lo stato sulla telecamera.") }
        guard let s = cameraState else { return busy ? L("Leggo dalla telecamera…") : L("Stato sulla telecamera non letto.") }
        let when = readAt.map { " " + L("(letto alle %@)", $0.formatted(date: .omitted, time: .shortened)) } ?? ""
        if mismatch {
            return L("Sulla telecamera è %@%@: viene %@ al prossimo avvio del programma, o rimetti l'interruttore.",
                     s ? L("acceso") : L("spento"), when, node.flag ? L("acceso") : L("spento"))
        }
        // cambia subito sulla telecamera; «salva» solo se il valore non e' quello salvato
        return L("Sulla telecamera: %@%@.", s ? L("acceso") : L("spento"), when)
            + (unsavedValue ? " " + L("Salva per tenerlo anche dopo un riavvio del programma.") : "")
    }

    func remember(_ s: Bool?) {
        let now = Date()
        cameraState = s; readAt = now
        model.trackingState[name] = (s, now)
    }

    func read() {
        busy = true
        runCameraEvents(["--rilevamento", name]) { text, _ in
            busy = false
            let d = DetectionStatus(json: text)
            if let e = d.error { note = L("Stato non letto: %@", e) + reachHint(e, button: L("Rileggi")); return }
            note = nil
            remember(d.items.first { $0.name == "Inseguimento" && $0.present }?.on)
            noTracking = cameraState == nil
            if noTracking { note = L("La telecamera non ha l'inseguimento: l'interruttore non ha effetto.") }
        }
    }

    func apply(_ on: Bool) {
        busy = true
        note = nil
        runCameraEvents(["--inseguimento", on ? "si" : "no", name]) { text, _ in
            busy = false
            let d = DetectionStatus(json: text)
            if let e = d.error { note = L("Non applicato alla telecamera: %@", e) + reachHint(e); cameraState = nil; model.trackingState[name] = nil; return }
            remember(d.items.first { $0.name == "Inseguimento" && $0.present }?.on)
        }
    }
}
