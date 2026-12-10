// Editor delle automazioni (sezione azioni_tuya.azioni di config.json, nome storico): dispositivo, funzione e stati
// scelti dagli elenchi tuya_dispositivi.json (tuya_dispositivi.py, cloud Tuya) e shelly_dispositivi.json (shelly.py).
import AppKit
import SwiftUI

struct TuyaValue: Hashable {
    let tag: String          // "b:true" / "s:on"
    let name: String
    let json: Any?
    static func == (a: TuyaValue, b: TuyaValue) -> Bool { a.tag == b.tag }
    func hash(into h: inout Hasher) { h.combine(tag) }
}

struct TuyaFunction: Hashable {
    let dp: Int
    let name: String
    let values: [TuyaValue]
    static func == (a: TuyaFunction, b: TuyaFunction) -> Bool { a.dp == b.dp }
    func hash(into h: inout Hasher) { h.combine(dp) }
}

struct TuyaDevice: Identifiable {
    let id: String           // device_id (Tuya) o "shelly:<id>:<canale>" (Shelly)
    let name, ip, version, localKey: String
    let timerDP: Int?
    let forbidden: Bool
    let functions: [TuyaFunction]
    var source = "tuya"      // "tuya" / "shelly"
    var realId = ""          // Shelly: device_id
    var channel = 0          // Shelly: uscita
    var kind = ""            // Shelly: "luce" / "presa"
    var room = ""
}

/// Chiave dell'azione nell'elenco (Tuya: device_id; Shelly: shelly:<id>:<canale>).
func actionKey(_ a: JNode) -> String {
    let id = a.child("device_id")?.text ?? ""
    return a.child("fonte")?.text == "shelly" ? "shelly:\(id):\(a.child("canale")?.text ?? "0")" : id
}


func loadShellyActionDevices() -> [TuyaDevice] {
    guard let data = try? Data(contentsOf: shellyCatalogPath),
          let obj = try? JSONSerialization.jsonObject(with: data) as? [String: Any],
          let list = obj["dispositivi"] as? [[String: Any]] else { return [] }
    let onOff = TuyaFunction(dp: 0, name: "Accensione", values: [TuyaValue(tag: "b:true", name: L("acceso"), json: true),
                                                                 TuyaValue(tag: "b:false", name: L("spento"), json: false)])
    return list.map { d in
        let id = d["device_id"] as? String ?? "", ch = d["canale"] as? Int ?? 0
        let name = d["nome"] as? String ?? id
        return TuyaDevice(id: "shelly:\(id):\(ch)", name: name, ip: "cloud", version: "", localKey: "", timerDP: nil,
                          forbidden: name.lowercased().contains("sparo"), functions: [onOff], source: "shelly",
                          realId: id, channel: ch, kind: d["tipo"] as? String ?? "presa", room: d["stanza"] as? String ?? "")
    }
}

let catalogPath = Paths.data("tuya_dispositivi.json")

func isJSONBool(_ v: Any) -> Bool { (v as? NSNumber).map { CFGetTypeID($0) == CFBooleanGetTypeID() } ?? false }

func valueTag(_ v: Any?) -> String {
    guard let v = v else { return "" }
    if isJSONBool(v) { return "b:" + ((v as! NSNumber).boolValue ? "true" : "false") }
    return "s:\(v)"
}

func nodeTag(_ n: JNode?) -> String {
    guard let n = n else { return "" }
    switch n.kind {
    case .bool: return "b:" + (n.flag ? "true" : "false")
    case .string: return "s:" + n.text
    case .number: return "s:" + n.text
    default: return ""
    }
}

func loadCatalog() -> [TuyaDevice] {
    // senza l'elenco Tuya restano comunque i dispositivi Shelly (prima l'elenco risultava vuoto)
    let list = (try? Data(contentsOf: catalogPath)).flatMap { try? JSONSerialization.jsonObject(with: $0) as? [[String: Any]] } ?? []
    return list.map { d -> TuyaDevice in
        let funcs = (d["funzioni"] as? [[String: Any]] ?? []).map { f in
            TuyaFunction(dp: f["dp"] as? Int ?? 0, name: f["nome"] as? String ?? "",
                         values: (f["valori"] as? [[String: Any]] ?? []).map {
                             TuyaValue(tag: valueTag($0["valore"]), name: $0["nome"] as? String ?? "", json: $0["valore"]) })
        }
        return TuyaDevice(id: d["device_id"] as? String ?? "", name: d["nome"] as? String ?? "",
                          ip: d["ip"] as? String ?? "", version: d["versione_protocollo"] as? String ?? "3.3",
                          localKey: d["local_key"] as? String ?? "", timerDP: d["dp_timer"] as? Int,
                          forbidden: d["vietato"] as? Bool ?? false, functions: funcs)
    } + loadShellyActionDevices()
}

/// Imposta (o crea) una voce dell'azione col tipo giusto; JNode.kind non si puo' cambiare, quindi si sostituisce.
func setField(_ obj: JNode, _ key: String, _ value: Any?) {
    let n: JNode
    if let v = value {
        if let b = v as? Bool, isJSONBool(v) || type(of: v) == Bool.self {
            n = JNode(key: key, kind: .bool, flag: b)
        } else if let i = v as? Int {
            n = JNode(key: key, kind: .number, text: String(i))
        } else if let d = v as? Double {
            n = JNode(key: key, kind: .number, text: String(d))
        } else {
            n = JNode(key: key, kind: .string, text: "\(v)")
        }
    } else {
        n = JNode(key: key, kind: .null)
    }
    if let i = obj.children.firstIndex(where: { $0.key == key }) { obj.children[i] = n } else { obj.children.append(n) }
}

struct ActionsEditor: View {
    @ObservedObject var list: JNode
    @EnvironmentObject var model: SettingsModel
    @State private var catalog = loadCatalog()
    @State private var updating = false
    @State private var message: String?

    /// C'e' il pulsante "Annulla e ripristina" su Telegram: vale la durata con Telegram.
    var telegramMode: Bool {
        let r = model.root
        return alertChannelConfigured("telegram", r)
            && (r.child("azioni_tuya")?.child("annulla_da_telegram")?.flag ?? true)
    }

    var blocked: [DepRule] {
        guard let loc = locate(list, in: model.root) else { return [] }
        return evaluateDependencies(model.root).blocked[loc.ref] ?? []
    }

    var body: some View {
        let _ = migrate()
        // nessuna azione pronta: le azioni restano modificabili (si preparano), con il motivo in cima
        if !blocked.isEmpty || !alertChannelConfigured("automazioni", model.root) {
            Section {
                HStack(alignment: .firstTextBaseline) {
                    Label("Nessuna automazione è ancora pronta: completa almeno un'azione qui sotto (dispositivo, funzione e stati). Partono solo dalle telecamere che le scelgono nella sezione «Notifiche» della loro scheda.",
                          systemImage: "exclamationmark.triangle.fill")
                        .font(.callout).foregroundStyle(warningColor).fixedSize(horizontal: false, vertical: true)
                    Spacer()
                    BlockedBadge(rules: blocked)
                }
            }
        }
        ForEach(Array(list.children.enumerated()), id: \.element.id) { i, a in
            ActionRow(action: a, index: i + 1, catalog: catalog, telegram: telegramMode,
                      telegramOn: alertChannelConfigured("telegram", model.root)) {
                list.children.removeAll { $0.id == a.id }
            }
        }
        Section {
            HStack {
                Button { addAction() } label: { Label("Aggiungi azione", systemImage: "plus.circle") }
                Spacer()
                Button { refresh() } label: { Label("Aggiorna l'elenco dei dispositivi", systemImage: "arrow.clockwise") }
                    .disabled(updating)
                if updating { ProgressView().controlSize(.small) }
            }
            .buttonStyle(.borderless)
        } footer: {
            Text(catalog.isEmpty ? L("Elenco dei dispositivi vuoto: premi \"Aggiorna l'elenco dei dispositivi\".")
                 : L("Dispositivi Tuya (comandati in rete locale) e Shelly (comandati dal cloud Shelly). I dispositivi esclusi per sicurezza (con «sparo» nel nome) non sono selezionabili."))
                .font(.caption).foregroundStyle(.secondary)
        }
        .alert("Automazioni", isPresented: Binding(get: { message != nil }, set: { if !$0 { message = nil } })) {
            Button("OK", role: .cancel) { message = nil }
        } message: { Text(message ?? "") }
    }

    /// Azioni salvate prima dell'avviso: aggiunge le voci nuove (una volta sola, senza cambiare le altre).
    func migrate() {
        for a in list.children where a.child("avviso_dopo_secondi") == nil || a.child("durata_con_telegram_secondi") == nil
                                      || a.child("resta_attiva_con_allarme") == nil {
            DispatchQueue.main.async {
                if a.child("resta_attiva_con_allarme") == nil { setField(a, "resta_attiva_con_allarme", false) }
                if a.child("durata_con_telegram_secondi") == nil { setField(a, "durata_con_telegram_secondi", 0) }
                if a.child("avviso_dopo_secondi") == nil { setField(a, "avviso_dopo_secondi", 0) }
                if a.child("testo_avviso") == nil { setField(a, "testo_avviso", "") }
            }
        }
    }

    func addAction() {
        let a = JNode(kind: .object)
        setField(a, "attiva", true)
        for k in ["dispositivo", "funzione"] { setField(a, k, "") }
        setField(a, "stato", nil); setField(a, "stato_finale", nil)
        setField(a, "ritardo_secondi", 0); setField(a, "durata_secondi", 60); setField(a, "durata_con_telegram_secondi", 0)
        setField(a, "avviso_dopo_secondi", 0); setField(a, "testo_avviso", "")
        setField(a, "resta_attiva_con_allarme", false)
        for k in ["device_id", "ip", "local_key", "versione_protocollo"] { setField(a, k, "") }
        setField(a, "dp", nil); setField(a, "dp_timer", nil)
        // nessun dispositivo scelto in automatico: l'azione parte vuota e il servizio la ignora finche' non si
        // sceglie il dispositivo (prima prendeva il primo dell'elenco, es. un dispositivo da non comandare)
        setField(a, "fonte", "tuya")
        list.children.append(a)
    }

    func refresh() {
        updating = true
        DispatchQueue.global().async {
            let p = Process()
            p.executableURL = Paths.python
            p.arguments = ["-I", Paths.script("tuya_dispositivi.py").path]
            let out = Pipe()
            p.standardOutput = out; p.standardError = out
            var text = ""
            do {
                try p.run()
                text = String(decoding: out.fileHandleForReading.readDataToEndOfFile(), as: UTF8.self)
                p.waitUntilExit()
            } catch { text = "\(error)" }
            // anche Shelly, se collegato
            let shellyOn = !(model.root.child("shelly")?.child("auth_key")?.text ?? "").contains("INSERISCI")
                && !(model.root.child("shelly")?.child("auth_key")?.text ?? "").isEmpty
            if shellyOn {
                let q = Process()
                q.executableURL = Paths.python
                q.arguments = ["-I", Paths.script("shelly.py").path]
                let o2 = Pipe(); q.standardOutput = o2; q.standardError = o2
                if (try? q.run()) != nil {
                    text += "\n" + String(decoding: o2.fileHandleForReading.readDataToEndOfFile(), as: UTF8.self)
                    q.waitUntilExit()
                }
            }
            DispatchQueue.main.async {
                updating = false
                let fresh = loadCatalog()
                catalog = fresh
                var msg = text.trimmingCharacters(in: .whitespacesAndNewlines).components(separatedBy: "\n").suffix(12).joined(separator: "\n")
                // azioni con indirizzo o chiave vecchi: il servizio usa i dati copiati nell'azione, non l'elenco
                let stale = list.children.filter { a in fresh.first { $0.id == actionKey(a) }.map { ActionRow.stale(a, $0) } ?? false }.count
                if stale > 0 {
                    msg += "\n\n" + (stale == 1
                        ? L("1 automazione usa ancora l'indirizzo o la chiave vecchi del dispositivo: premi «Aggiorna questa azione» sull'azione segnata in arancione, poi salva.")
                        : L("%lld automazioni usano ancora l'indirizzo o la chiave vecchi dei dispositivi: premi «Aggiorna questa azione» su ognuna di quelle segnate in arancione, poi salva.", stale))
                }
                message = msg
            }
        }
    }
}

struct ActionRow: View {
    @ObservedObject var action: JNode
    let index: Int
    let catalog: [TuyaDevice]
    var telegram = true
    var telegramOn = true   // notifiche Telegram attive (serve per confermare l'allarme)
    let onDelete: () -> Void

    var device: TuyaDevice? { catalog.first { $0.id == actionKey(action) } }
    var function: TuyaFunction? {
        if device?.source == "shelly" { return device?.functions.first }
        let dp = Int(action.child("dp")?.text ?? "")
        return device?.functions.first { $0.dp == dp }
    }

    var tgDuration: Double { Double(action.child("durata_con_telegram_secondi")?.text ?? "0") ?? 0 }
    /// durata che vale con le impostazioni attuali (0 = nessun rientro automatico)
    var effectiveDuration: Double {
        telegram ? tgDuration : (Double(action.child("durata_secondi")?.text ?? "0") ?? 0)
    }

    static func choose(device d: TuyaDevice, in a: JNode) {
        if d.source == "shelly" {
            // Shelly: solo acceso/spento dal cloud; via le voci Tuya
            a.children.removeAll { ["ip", "local_key", "versione_protocollo", "dp", "dp_timer"].contains($0.key) }
            setField(a, "fonte", "shelly")
            setField(a, "dispositivo", d.room.isEmpty ? d.name : "\(d.name) (\(d.room))")
            setField(a, "device_id", d.realId); setField(a, "canale", d.channel); setField(a, "tipo", d.kind)
            setField(a, "funzione", "Accensione")
            setField(a, "stato", true); setField(a, "stato_finale", false)
            return
        }
        a.children.removeAll { ["canale", "tipo"].contains($0.key) }
        setField(a, "fonte", "tuya")
        setField(a, "dispositivo", d.name)
        setField(a, "device_id", d.id); setField(a, "ip", d.ip)
        setField(a, "local_key", d.localKey); setField(a, "versione_protocollo", d.version)
        setField(a, "dp_timer", d.timerDP)
        if let f = d.functions.first { choose(function: f, in: a) }
    }

    /// L'elenco (aggiornato) ha indirizzo, chiave o protocollo diversi da quelli copiati nell'azione.
    /// Valori vuoti nell'elenco (dispositivo non trovato in rete, chiave non letta) non contano.
    static func stale(_ a: JNode, _ d: TuyaDevice) -> Bool {
        guard d.source == "tuya" else { return false }
        let ip = a.child("ip")?.text ?? "", key = a.child("local_key")?.text ?? "", ver = a.child("versione_protocollo")?.text ?? ""
        return (!d.ip.isEmpty && d.ip != ip) || (!d.localKey.isEmpty && d.localKey != key)
            || (!d.ip.isEmpty && !d.version.isEmpty && d.version != ver)
    }

    /// Solo il collegamento (ip, local_key, protocollo, timer interno) dall'elenco; dispositivo, funzione e stati restano.
    static func refreshConnection(device d: TuyaDevice, in a: JNode) {
        if !d.ip.isEmpty { setField(a, "ip", d.ip) }
        if !d.localKey.isEmpty { setField(a, "local_key", d.localKey) }
        if !d.ip.isEmpty && !d.version.isEmpty { setField(a, "versione_protocollo", d.version) }
        setField(a, "dp_timer", d.timerDP)
    }

    static func choose(function f: TuyaFunction, in a: JNode) {
        setField(a, "funzione", f.name)
        setField(a, "dp", f.dp)
        setField(a, "stato", f.values.first?.json)
        setField(a, "stato_finale", f.values.count > 1 ? f.values[1].json : f.values.first?.json)
    }

    @State private var details = false

    /// "1 min 30 s", "45 s", "10 min"
    static func fmt(_ s: Double) -> String {
        let t = Int(s.rounded())
        if t < 60 { return "\(t) s" }
        return "\(t / 60) min" + (t % 60 > 0 ? " \(t % 60) s" : "")
    }
    func stateName(_ key: String) -> String {
        guard let n = action.child(key) else { return "?" }
        switch n.kind {
        case .bool: return n.flag ? L("acceso") : L("spento")
        case .null: return "?"
        default: return n.text
        }
    }
    /// Riga-frase sempre visibile (M5): cosa fa l'azione, quando e quando rientra.
    var summary: String {
        if (action.child("device_id")?.text ?? "").isEmpty { return L("Nuova azione: scegli il dispositivo nei dettagli qui sotto.") }
        let name = action.child("dispositivo")?.text.isEmpty == false ? action.child("dispositivo")!.text : L("Dispositivo da scegliere")
        let delay = Double(action.child("ritardo_secondi")?.text ?? "0") ?? 0
        var s = delay > 0 ? L("%@: %@ dopo %@", name, stateName("stato"), ActionRow.fmt(delay)) : L("%@: %@ subito", name, stateName("stato"))
        if telegram {
            s += tgDuration == 0 ? L(", %@ solo con «Annulla e ripristina»", stateName("stato_finale"))
                                 : L(", %@ %@ dopo l'ultimo rilevamento", stateName("stato_finale"), ActionRow.fmt(tgDuration))
        } else {
            s += L(", %@ %@ dopo l'ultimo rilevamento", stateName("stato_finale"), ActionRow.fmt(Double(action.child("durata_secondi")?.text ?? "60") ?? 60))
        }
        let warn = Double(action.child("avviso_dopo_secondi")?.text ?? "0") ?? 0
        if warn > 0 { s += L("; avviso dopo %@", ActionRow.fmt(warn)) }
        if action.child("resta_attiva_con_allarme")?.flag == true { s += L("; resta se confermi l'allarme") }
        return s + "."
    }

    var body: some View {
        Section {
            LabeledContent {
                Toggle("Attiva", isOn: flag("attiva")).labelsHidden().toggleStyle(.switch)
            } label: {
                Text(summary).fixedSize(horizontal: false, vertical: true)
                    .foregroundStyle((action.child("attiva")?.flag ?? true) ? .primary : .secondary)
            }
            staleRow   // fuori dai dettagli (chiusi per le azioni gia' compilate): deve vedersi subito
            DisclosureGroup(isExpanded: Binding(get: { details || (action.child("device_id")?.text ?? "").isEmpty },
                                                set: { details = $0 })) { detailRows } label: {
                Text("Dettagli").font(.callout).foregroundStyle(.secondary)
            }
        } header: {
            HStack {
                Text("Azione \(index)")
                Spacer()
                Button(role: .destructive) { onDelete() } label: { Image(systemName: "trash") }
                    .buttonStyle(.borderless).help("Elimina azione")
            }
        }
    }

    @ViewBuilder var detailRows: some View {
            LabeledContent {
                Picker("", selection: Binding(get: { actionKey(action) }, set: { id in
                    if let d = catalog.first(where: { $0.id == id }) { ActionRow.choose(device: d, in: action); action.objectWillChange.send() }
                })) {
                    if device == nil { Text(action.child("dispositivo")?.text.isEmpty == false ? L("%@ (non in elenco)", action.child("dispositivo")!.text) : L("Scegli…")).tag(actionKey(action)) }
                    let tuya = catalog.filter { !$0.forbidden && $0.source == "tuya" }
                    let sh = catalog.filter { !$0.forbidden && $0.source == "shelly" }
                    if !tuya.isEmpty {
                        Section("Tuya") { ForEach(tuya) { d in Text(d.ip.isEmpty ? L("%@ (non trovato in rete)", d.name) : d.name).tag(d.id) } }
                    }
                    if !sh.isEmpty {
                        Section("Shelly") { ForEach(sh) { d in Text(d.room.isEmpty ? d.name : "\(d.name) · \(d.room)").tag(d.id) } }
                    }
                }
                .labelsHidden().fixedSize()
            } label: { row(L("Dispositivo"), "dispositivo") }
            if let d = device {
                LabeledContent {
                    Picker("", selection: Binding(get: { function?.dp ?? -1 }, set: { dp in
                        if let f = d.functions.first(where: { $0.dp == dp }) { ActionRow.choose(function: f, in: action); action.objectWillChange.send() }
                    })) {
                        ForEach(d.functions, id: \.dp) { f in Text(f.name).tag(f.dp) }
                    }
                    .labelsHidden().fixedSize()
                } label: { row(L("Funzione"), "funzione") }
                if let f = function {
                    valuePicker(L("Stato da impostare"), "stato", f)
                    valuePicker(L("Stato finale (al rientro)"), "stato_finale", f)
                }
            }
            numberField(L("Ritardo prima del comando (s)"), "ritardo_secondi")
            numberField(L("Durata senza Telegram (s)"), "durata_secondi")
            numberField(L("Durata con Telegram (s, 0 = finché non annulli)"), "durata_con_telegram_secondi")
                .disabled(!telegram).opacity(telegram ? 1 : 0.5)
            Text(telegram
                 ? (tgDuration == 0 ? L("Con Telegram: nessun rientro automatico, resta così finché non premi \"Annulla e ripristina\".")
                                    : L("Con Telegram: rientra %lld s dopo l'ultimo rilevamento, o prima con \"Annulla e ripristina\".", Int(tgDuration)))
                 : L("Telegram non configurato o \"Annulla da Telegram\" spento: vale la durata senza Telegram."))
                .font(.caption).foregroundStyle(.secondary)
            LabeledContent {
                Toggle("", isOn: flag("resta_attiva_con_allarme")).labelsHidden().toggleStyle(.switch)
                    .disabled(!telegramOn)
            } label: { row(L("Resta attiva se confermi l'allarme"), "resta_attiva_con_allarme") }
                .opacity(telegramOn ? 1 : 0.5)
            if action.child("resta_attiva_con_allarme")?.flag == true {
                Text(telegramOn
                     ? L("Se premi \"Suona allarme\" (o \"Suona subito\") su Telegram, resta così ignorando la durata, finché non premi \"Annulla e ripristina\".")
                     : L("Telegram non è configurato: senza Telegram non c'è conferma dell'allarme, vale la durata."))
                    .font(.caption).foregroundStyle(.secondary)
            }
            LabeledContent {
                HStack {
                    if let n = action.child("avviso_dopo_secondi"), (Double(n.text) ?? 0) > 0 {
                        UnitNumberField(node: n, spec: UnitSpec(label: L("Avviso dopo"), unit: L("minuti"), range: 1...120, factor: 60))
                    }
                    Toggle("", isOn: Binding(get: { (Double(action.child("avviso_dopo_secondi")?.text ?? "0") ?? 0) > 0 },
                                             set: { v in setField(action, "avviso_dopo_secondi", v ? 480 : 0); action.objectWillChange.send() }))
                        .labelsHidden().toggleStyle(.switch)
                }
            } label: { row(L("Avvisami su Telegram quando è acceso da"), "avviso_dopo_secondi") }
            if Double(action.child("avviso_dopo_secondi")?.text ?? "0") ?? 0 > 0 {
                LabeledContent {
                    if let n = action.child("testo_avviso") { TextLine(node: n) }
                } label: { row(L("Testo dell'avviso"), "testo_avviso") }
                if effectiveDuration > 0 && effectiveDuration < (Double(action.child("avviso_dopo_secondi")?.text ?? "0") ?? 0) {
                    Label("Con questa durata il dispositivo può rientrare prima dell'avviso: l'avviso arriva solo se qualcuno resta in vista abbastanza a lungo.", systemImage: "exclamationmark.triangle")
                        .font(.caption).foregroundStyle(.orange)
                }
            }
            if let d = device, d.source == "shelly" {
                Text("Shelly, comandato dal cloud Shelly · spegnimento di sicurezza anche a Mac fermo: sì")
                    .font(.caption).foregroundStyle(.secondary)
            } else if let d = device {
                // il servizio usa ip / local_key / protocollo copiati nell'azione alla scelta, non l'elenco
                let ip = action.child("ip")?.text ?? ""
                let usa = L("Usa l'IP %@ · protocollo %@", ip.isEmpty ? L("nessuno") : ip, action.child("versione_protocollo")?.text ?? d.version)
                Text(L("%@ · spegnimento di sicurezza anche a Mac fermo: %@",
                       d.ip.isEmpty ? L("Non trovato in rete") : d.ip == ip ? L("Trovato in rete") : L("Trovato in rete a un altro indirizzo"),
                       d.timerDP != nil ? L("sì") : L("no")))
                    .font(.caption).foregroundStyle(.secondary)
                    .help(d.ip.isEmpty || d.ip == ip ? usa : L("%@ · nell'elenco: %@", usa, d.ip))
            }
    }

    /// Avviso sempre visibile: l'elenco aggiornato ha indirizzo, chiave o protocollo diversi da quelli dell'azione.
    @ViewBuilder var staleRow: some View {
        if let d = device, ActionRow.stale(action, d) {
            let ip = action.child("ip")?.text ?? ""
            HStack(alignment: .firstTextBaseline) {
                Label(L("Indirizzo o chiave del dispositivo cambiati: l'automazione usa ancora %@ e potrebbe non funzionare.", ip.isEmpty ? L("un indirizzo vuoto") : ip),
                      systemImage: "exclamationmark.triangle")
                    .font(.caption).foregroundStyle(.orange)
                Spacer()
                Button("Aggiorna questa azione") { ActionRow.refreshConnection(device: d, in: action); action.objectWillChange.send() }
                    .controlSize(.small)
                    .help("Copia nell'azione indirizzo, chiave e protocollo dell'elenco (dispositivo, funzione e stati non cambiano). Poi salva.")
            }
        }
    }

    func row(_ title: String, _ key: String) -> some View {
        HStack(spacing: 6) {
            Text(title)
            InfoButton(text: helpText("azioni_tuya.azione", key))
        }
    }

    func flag(_ key: String) -> Binding<Bool> {
        Binding(get: { action.child(key)?.flag ?? false }, set: { setField(action, key, $0); action.objectWillChange.send() })
    }

    func valuePicker(_ title: String, _ key: String, _ f: TuyaFunction) -> some View {
        LabeledContent {
            Picker("", selection: Binding(get: { nodeTag(action.child(key)) }, set: { tag in
                if let v = f.values.first(where: { $0.tag == tag }) { setField(action, key, v.json); action.objectWillChange.send() }
            })) {
                if !f.values.contains(where: { $0.tag == nodeTag(action.child(key)) }) { Text("Scegli…").tag(nodeTag(action.child(key))) }
                ForEach(f.values, id: \.tag) { v in Text(v.name).tag(v.tag) }
            }
            .labelsHidden().fixedSize()
        } label: { row(title, key) }
    }

    func numberField(_ title: String, _ key: String) -> some View {
        LabeledContent {
            if let n = action.child(key) {
                NumberText(node: n)
            }
        } label: { row(title, key) }
    }
}

struct TextLine: View {
    @ObservedObject var node: JNode
    var body: some View { TextField("", text: $node.text, axis: .vertical).lineLimit(1...3).frame(minWidth: 260) }
}

struct NumberText: View {
    @ObservedObject var node: JNode
    var body: some View {
        HStack(spacing: 6) {
            // durate lunghe anche in minuti (es. 600 s = 10 min)
            if let v = Double(node.text), v >= 120 { Text("= " + ActionRow.fmt(v)).font(.caption).foregroundStyle(.secondary) }
            TextField("", text: $node.text)
                .textFieldStyle(.roundedBorder)
                .multilineTextAlignment(.trailing).frame(width: 90).monospacedDigit()
                .foregroundStyle(normalizeNumber(node.text, wasInteger: true) != nil ? Color.primary : Color.red)
        }
    }
}
