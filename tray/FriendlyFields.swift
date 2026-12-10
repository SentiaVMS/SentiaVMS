import SwiftUI

/// Controlli adatti al posto dei campi tecnici (progetto UX di Fable, sezione 3). Il config non cambia: ogni
/// controllo legge e scrive JNode.text / flag come i campi generici.

/// Titolo mostrato di una voce: quello del controllo adatto se c'e' (cursore, menu, numero con unita').
func shownTitle(_ context: String, _ key: String) -> String {
    let k = (context.split(separator: ".").last.map(String.init) ?? context) + "." + key
    return sliderSpecs[k]?.label ?? choiceSpecs[k]?.label ?? unitSpecs[key]?.label ?? fieldTitle(context, key)
}

// ---------------------------------------------------------------- cursori con parole (3.3)

struct SliderSpec {
    let label: String
    let range: ClosedRange<Double>
    let step: Double
    let left: String
    let right: String
    let decimals: Int
    let recommended: Double
    var reversed = false     // a destra il numero scende
}

let sliderSpecs: [String: SliderSpec] = [
    "persone_note.probabilita_minima": SliderSpec(label: L("Quanto dev'essere sicuro il riconoscimento"), range: 0.80...0.99, step: 0.01,
                                                  left: L("Silenzia di più"), right: L("Più prudente"), decimals: 2, recommended: 0.90),
    "veicoli.soglia": SliderSpec(label: L("Sensibilità per i veicoli"), range: 0.30...0.80, step: 0.05,
                                  left: L("Meno falsi"), right: L("Più sensibile"), decimals: 2, recommended: 0.50, reversed: true),
    "veicoli.confidenza_minima_targa": SliderSpec(label: L("Quanto dev'essere sicura la lettura della targa"), range: 0.80...0.99, step: 0.01,
                                                  left: L("Legge di più"), right: L("Più prudente"), decimals: 2, recommended: 0.90),
    "eventi.soglia_confidenza": SliderSpec(label: L("Sensibilità del riconoscimento"), range: 0.30...0.80, step: 0.05,
                                            left: L("Meno falsi allarmi"), right: L("Più sensibile"), decimals: 2, recommended: 0.50, reversed: true),
    "oggetto_fisso.punteggio_massimo": SliderSpec(label: L("Quanto dev'essere incerta la figura per scartarla"), range: 0.50...0.80, step: 0.05,
                                                  left: L("Scarta poco"), right: L("Scarta di più"), decimals: 2, recommended: 0.65),
    "oggetto_fisso.sovrapposizione_minima": SliderSpec(label: L("Quanto deve restare ferma"), range: 0.30...0.90, step: 0.05,
                                                       left: L("Anche se si sposta un po'"), right: L("Solo se è immobile"), decimals: 2, recommended: 0.60),
    "filtro_sfocati.nitidezza_minima": SliderSpec(label: L("Quanto dev'essere sfocata per scartarla"), range: 50...250, step: 10,
                                                  left: L("Solo molto sfocata"), right: L("Anche poco sfocata"), decimals: 0, recommended: 130),
    "filtro_sfocati.altezza_minima_px": SliderSpec(label: L("Dimensione minima della macchia"), range: 100...600, step: 25,
                                                   left: L("Anche piccole"), right: L("Solo grandi"), decimals: 0, recommended: 225),
    "eventi.altezza_minima_persona_px": SliderSpec(label: L("Ignora le figure troppo piccole"), range: 30...200, step: 10,
                                                   left: L("Vede anche lontano"), right: L("Solo figure vicine"), decimals: 0, recommended: 60),
    "filtro_nebbia.sensibilita": SliderSpec(label: L("Forza del filtro nebbia"), range: 0.0...1.0, step: 0.25,
                                            left: L("Scarta poco"), right: L("Scarta di più"), decimals: 2, recommended: 0.50),
    "onvif.velocita": SliderSpec(label: L("Velocità di movimento"), range: 0.1...1.0, step: 0.1,
                                 left: L("Lenta"), right: L("Veloce"), decimals: 1, recommended: 0.5),
    // protezione dell'inquadratura (26/11): telecamera.protezione.accecamento.sensibilita / .hlc.intensita
    "accecamento.sensibilita": SliderSpec(label: L("Sensibilità"), range: 0.0...1.0, step: 0.1,
                                          left: L("Poco sensibile"), right: L("Molto sensibile"), decimals: 1, recommended: 0.5),
    "hlc.intensita": SliderSpec(label: L("Intensità"), range: 0.0...1.0, step: 0.1,
                                left: L("Leggera"), right: L("Forte"), decimals: 1, recommended: 0.5),
]

struct LevelSlider: View {
    @ObservedObject var node: JNode
    let spec: SliderSpec
    var context = ""
    /// senza effetto (grigio)
    var off = false
    /// non modificabile; nil = come off (chiamate di prima)
    var locked: Bool? = nil
    @State private var editing = false

    // la virgola scritta a mano (0,6) vale come il punto; nel file resta il punto (fmt)
    var value: Double { Double(node.text.replacingOccurrences(of: ",", with: ".").trimmingCharacters(in: .whitespaces)) ?? spec.recommended }
    func fmt(_ v: Double) -> String { String(format: "%.\(spec.decimals)f", v) }
    /// valore mostrato all'italiana e senza zeri finali, uguale per tutti i cursori: 0,5 / 0,25 / 130
    func shown(_ v: Double) -> String {
        var t = fmt(v)
        if t.contains(".") { while t.hasSuffix("0") { t.removeLast() }; if t.hasSuffix(".") { t.removeLast() } }
        return t.replacingOccurrences(of: ".", with: ",")
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 4) {
            HStack(spacing: 6) {
                Text(spec.label).foregroundStyle(off ? .secondary : .primary)
                InfoButton(text: helpText(context, node.key), title: spec.label)
                Spacer()
                if abs(value - spec.recommended) > spec.step / 2 {
                    Button("Consigliato") { node.text = fmt(spec.recommended) }.buttonStyle(.borderless).font(.caption)
                }
                if editing {
                    TextField("", text: $node.text, onCommit: {
                        node.text = node.text.replacingOccurrences(of: ",", with: ".").trimmingCharacters(in: .whitespaces)
                        editing = false
                    })
                        .textFieldStyle(.roundedBorder).frame(width: 60).multilineTextAlignment(.trailing).font(.caption.monospacedDigit())
                } else {
                    Button(shown(value)) { editing = true }.buttonStyle(.borderless).font(.caption.monospacedDigit()).foregroundStyle(.secondary)
                        .help("Valore esatto: clic per scriverlo")
                }
            }
            HStack(spacing: 8) {
                Text(spec.left).font(.caption).foregroundStyle(.secondary)
                Slider(value: Binding(get: { spec.reversed ? spec.range.upperBound + spec.range.lowerBound - value : value },
                                      set: { v in
                                          let raw = spec.reversed ? spec.range.upperBound + spec.range.lowerBound - v : v
                                          node.text = fmt((raw / spec.step).rounded() * spec.step)
                                      }),
                       in: spec.range, step: spec.step)
                    .tint(off ? Color.gray : nil)
                Text(spec.right).font(.caption).foregroundStyle(.secondary)
            }
        }
        .disabled(locked ?? off)
        .accessibilityLabel(spec.label)
    }
}

// ---------------------------------------------------------------- numeri con unita' (3.4)

struct UnitSpec { let label: String; let unit: String; let range: ClosedRange<Double>; var factor: Double = 1 }

/// chiave -> etichetta, unita' (factor: valore nel file = valore mostrato x factor, es. minuti scritti in secondi)
let unitSpecs: [String: UnitSpec] = [
    "secondi_osservazione": UnitSpec(label: L("Prima di decidere, osserva la persona fino a"), unit: L("secondi"), range: 0...15),
    "passaggi_simili_minimi": UnitSpec(label: L("Già vista e classificata da te almeno"), unit: L("volte"), range: 1...10),
    "secondi_prima_rilevamento": UnitSpec(label: L("Lo spezzone inizia prima della persona di"), unit: L("secondi"), range: 0...30),
    "secondi_dopo_fine_rilevamento": UnitSpec(label: L("e finisce dopo l'ultima volta che la vede di"), unit: L("secondi"), range: 2...120),
    "durata_massima_secondi": UnitSpec(label: L("Durata massima di uno spezzone"), unit: L("minuti"), range: 1...60, factor: 60),
    "intervallo_minimo_foto_secondi": UnitSpec(label: L("Al massimo una foto ogni"), unit: L("secondi"), range: 0...600),
    "eredita_conferma_secondi": UnitSpec(label: L("È la stessa persona se ricompare entro"), unit: L("secondi"), range: 0...300),
    "ritardo_secondi": UnitSpec(label: L("Tempo per annullare prima della sirena"), unit: L("secondi"), range: 0...300),
    "intervallo_minimo_minuti": UnitSpec(label: L("Non suonare di nuovo prima di"), unit: L("minuti"), range: 1...120),
    "pausa_dopo_annulla_minuti": UnitSpec(label: L("Dopo un annullamento resta fermo per"), unit: L("minuti"), range: 0...120),
    "giorni_conservazione": UnitSpec(label: L("Conserva le registrazioni per"), unit: L("giorni"), range: 0...365),
    "giorni_conservazione_predefiniti": UnitSpec(label: L("Conserva le registrazioni per (nuove telecamere)"), unit: L("giorni"), range: 0...365),
    "spazio_libero_minimo_gb": UnitSpec(label: L("Tieni sempre liberi sul disco"), unit: "GB", range: 5...500),
    // nel file in ore (log.ore_conservazione), mostrato in giorni: 720 = 30 giorni (le frecce non tagliano piu' a 168 ore)
    "ore_conservazione": UnitSpec(label: L("Conserva il registro per"), unit: L("giorni"), range: 1...90, factor: 24),
    "minuti_dopo_tramonto": UnitSpec(label: L("Minuti dopo il tramonto"), unit: L("minuti"), range: -120...240),
    "variazione_casuale_minuti": UnitSpec(label: L("Variazione casuale"), unit: L("± minuti"), range: 0...120),
    "minuti_luci_intrusione": UnitSpec(label: L("Luci accese per"), unit: L("minuti"), range: 1...60),
    "massimo_accese_insieme": UnitSpec(label: L("Stanze accese insieme al massimo"), unit: L("stanze"), range: 1...10),
    "intervallo_secondi": UnitSpec(label: L("Distanza fra le immagini"), unit: L("secondi"), range: 0.2...5),
    "secondi_a_schermo": UnitSpec(label: L("Tieni la foto a schermo per"), unit: L("secondi"), range: 5...600),
    "intervallo_minimo_secondi": UnitSpec(label: L("Al massimo un annuncio ogni"), unit: L("secondi"), range: 0...600),
    "minuti_link": UnitSpec(label: L("Il link alla foto scade dopo"), unit: L("minuti"), range: 2...120),
    "minuti_conservazione_foto": UnitSpec(label: L("Cancella le foto dallo spazio R2 dopo"), unit: L("minuti"), range: 10...1440),
    "secondi_prima": UnitSpec(label: L("Lo spezzone inizia prima del movimento di"), unit: L("secondi"), range: 0...30),
    "secondi_quiete": UnitSpec(label: L("Chiudi l'evento quando nessun veicolo si muove da"), unit: L("secondi"), range: 3...60),
    // stesse parole di «Avvio dell'analisi» (AnalysisStart.swift), ma leggibili da sole (titoli negli avvisi)
    "secondi_buffer": UnitSpec(label: L("Analisi da prima del segnale della telecamera"), unit: L("secondi"), range: 2...60),
    "secondi_dopo_evento": UnitSpec(label: L("Analisi dopo la fine del segnale della telecamera"), unit: L("secondi"), range: 1...600),
]

struct UnitNumberField: View {
    @ObservedObject var node: JNode
    let spec: UnitSpec
    var off = false
    var shown: Binding<String> {
        Binding(get: {
            guard let v = Double(node.text) else { return node.text }
            let s = v / spec.factor
            return s == s.rounded() ? String(Int(s)) : String(format: "%.1f", s)
        }, set: { t in
            if let v = Double(t.replacingOccurrences(of: ",", with: ".")) {
                let x = v * spec.factor
                node.text = x == x.rounded() ? String(Int(x)) : String(x)
            } else { node.text = t }
        })
    }
    var body: some View {
        HStack(spacing: 6) {
            TextField(spec.label, text: shown).labelsHidden().textFieldStyle(.roundedBorder)
                .frame(width: 64).multilineTextAlignment(.trailing).monospacedDigit()
                .foregroundStyle(Double(node.text) != nil ? Color.primary : Color.red)
            Stepper("", value: Binding(get: { (Double(node.text) ?? 0) / spec.factor }, set: { v in
                let c = min(max(v, spec.range.lowerBound), spec.range.upperBound) * spec.factor
                node.text = c == c.rounded() ? String(Int(c)) : String(format: "%.1f", c)
            }), step: spec.range.upperBound <= 5 ? 0.1 : 1).labelsHidden()
            Text(spec.unit).foregroundStyle(.secondary).frame(minWidth: 52, alignment: .leading)
        }
        .disabled(off)
    }
}

// ---------------------------------------------------------------- menu a scelta (3.9)

struct ChoiceSpec { let label: String; let options: [(String, String)] }   // (valore nel file, testo)

let choiceSpecs: [String: ChoiceSpec] = [
    "indagine.sensibilita": ChoiceSpec(label: L("Sensibilità (Meno avvisi vuol dire che vede meno)"),
        options: [("meno", L("Meno avvisi")), ("consigliata", L("Consigliata")), ("piu", L("Più avvisi"))]),
    "eventi.fotogrammi_al_secondo_analisi": ChoiceSpec(label: L("Immagini controllate al secondo"),
        options: [("2", "2"), ("3", "3"), ("5", L("5 (consigliato)")), ("8", "8"), ("10", "10")]),
    "riconoscimento.tasselli_ogni_fotogrammi": ChoiceSpec(label: L("Cerca le persone lontane"),
        options: [("1", L("In ogni immagine")), ("2", L("In un'immagine sì e una no (consigliato)")), ("3", L("In un'immagine su tre"))]),
]

struct ChoiceMenu: View {
    @ObservedObject var node: JNode
    let spec: ChoiceSpec
    var context = ""
    var body: some View {
        LabeledContent {
            Picker(spec.label, selection: $node.text) {
                ForEach(spec.options, id: \.0) { Text($0.1).tag($0.0) }
                if !spec.options.contains(where: { $0.0 == node.text }) { Text(node.text).tag(node.text) }
            }
            .labelsHidden().fixedSize()
        } label: { HStack(spacing: 6) { Text(spec.label); InfoButton(text: helpText(context, node.key), title: spec.label) } }
    }
}

/// "Persone lontane": tasselli [1,1] / [2,2] / [3,3].
struct TilesMenu: View {
    @ObservedObject var node: JNode
    var value: String { node.children.map(\.text).joined(separator: "x") }
    var body: some View {
        LabeledContent {
            Picker("Persone lontane", selection: Binding(get: { value }, set: { v in
                let p = v.split(separator: "x").map(String.init)
                node.children = p.map { JNode(kind: .number, text: $0) }; node.objectWillChange.send()
            })) {
                Text("Non cercarle (più leggero)").tag("1x1")
                Text("Cercale (consigliato)").tag("2x2")
                Text("Cercale con più cura (più pesante)").tag("3x3")
                if !["1x1", "2x2", "3x3"].contains(value) { Text("Personalizzato (\(value))").tag(value) }
            }
            .labelsHidden().fixedSize()
        } label: { HStack(spacing: 6) { Text("Persone lontane"); InfoButton(text: helpText("riconoscimento", "tasselli"), title: L("Persone lontane")) } }
    }
}

/// Nome leggibile del modello (sola lettura; modificabile solo nelle Avanzate con avviso).
let modelNames: [String: String] = [
    "ustc-community/dfine-xlarge-obj2coco": L("Modello preciso per le persone (D-FINE X, sul Mac)"),
    "mlx-community/Qwen3-VL-8B-Instruct-8bit": L("Modello della seconda verifica (Qwen3-VL 8B, sul Mac)"),
    "mlx-community/Qwen4-35B-A3B-8bit": L("Modello della seconda verifica e dell'assistente (Qwen4, sul Mac)"),
]

struct ModelNameRow: View {
    @ObservedObject var node: JNode
    @State private var editing = false
    var body: some View {
        LabeledContent {
            if editing {
                TextField("", text: $node.text).labelsHidden().textFieldStyle(.roundedBorder).font(.callout.monospaced()).frame(minWidth: 260)
            } else {
                HStack {
                    Text(modelNames[node.text] ?? node.text).foregroundStyle(.secondary)
                    Button("Cambia…") { editing = true }.buttonStyle(.borderless).font(.caption)
                }
            }
        } label: {
            VStack(alignment: .leading, spacing: 2) {
                Text("Modello")
                if editing { Label("Cambiare modello scarica diversi GB e va provato.", systemImage: "exclamationmark.triangle.fill").font(.caption).foregroundStyle(warningColor) }
            }
        }
    }
}

// ---------------------------------------------------------------- frasi che uniscono due numeri

/// "Apri un evento dopo [3] rilevamenti in [2] secondi" (eventi) e "Guarda fino a [6] immagini..." (seconda verifica).
struct SentenceRow: View {
    let parts: [Any]        // String o JNode alternati
    /// spiegazione («i») come le altre voci: il testo delle voci della frase
    var info: String? = nil
    var body: some View {
        HStack(spacing: 6) {
            ForEach(Array(parts.enumerated()), id: \.offset) { _, p in
                if let s = p as? String { Text(s) }
                if let n = p as? JNode { InlineNumber(node: n) }
            }
            if let info, !info.isEmpty { InfoButton(text: info) }
            Spacer()
        }
    }
}

struct InlineNumber: View {
    @ObservedObject var node: JNode
    var body: some View {
        TextField("", text: $node.text).labelsHidden().textFieldStyle(.roundedBorder).frame(width: 46)
            .multilineTextAlignment(.trailing).monospacedDigit()
            .foregroundStyle(Double(node.text) != nil ? Color.primary : Color.red)
    }
}

// ---------------------------------------------------------------- orari

/// Orario come lo legge il servizio (HH:MM, es. 09:30).
let hhmmPattern = #"^([01]?\d|2[0-3]):[0-5]\d$"#

/// Due orari «dalle [00:30] alle [05:30]» (indagine.notte_fonda) al posto di un elenco con Aggiungi/Rimuovi:
/// il servizio vuole esattamente due orari.
struct TimeRangeField: View {
    @ObservedObject var node: JNode
    var context = ""
    func part(_ i: Int) -> Binding<String> {
        Binding(get: { node.children[safe: i]?.text ?? "" }, set: { v in
            if node.children.count > 2 { node.children = Array(node.children.prefix(2)) }
            while node.children.count < 2 { node.children.append(JNode(kind: .string)) }
            if node.children[i].kind == .string { node.children[i].text = v } else { node.children[i] = JNode(kind: .string, text: v) }
            node.objectWillChange.send()
        })
    }
    func ok(_ i: Int) -> Bool {
        guard let n = node.children[safe: i], n.kind == .string else { return false }
        return n.text.trimmingCharacters(in: .whitespaces).range(of: hhmmPattern, options: .regularExpression) != nil
    }
    var body: some View {
        LabeledContent {
            HStack(spacing: 6) {
                Text("dalle").foregroundStyle(.secondary)
                TextField("00:30", text: part(0)).labelsHidden().textFieldStyle(.roundedBorder).frame(width: 64)
                    .multilineTextAlignment(.trailing).monospacedDigit().foregroundStyle(ok(0) ? Color.primary : Color.red)
                Text("alle").foregroundStyle(.secondary)
                TextField("05:30", text: part(1)).labelsHidden().textFieldStyle(.roundedBorder).frame(width: 64)
                    .multilineTextAlignment(.trailing).monospacedDigit().foregroundStyle(ok(1) ? Color.primary : Color.red)
            }
        } label: {
            VStack(alignment: .leading, spacing: 2) {
                HStack(spacing: 6) { Text(fieldTitle(context, node.key)); InfoButton(text: helpText(context, node.key), title: fieldTitle(context, node.key)) }
                if !(ok(0) && ok(1)) || node.children.count != 2 {
                    Text("Scrivi due orari come 00:30.").font(.caption).foregroundStyle(.red)
                }
            }
        }
    }
}

// cartella delle registrazioni e dell'analisi (3.5): FolderField in FolderMove.swift

// ---------------------------------------------------------------- destinatari Telegram (3.6)

struct TelegramUsersField: View {
    @ObservedObject var node: JNode
    /// regole che rendono l'elenco senza effetto (Telegram spento): lucchetto nell'intestazione, l'elenco resta modificabile
    var blocked: [DepRule] = []
    @EnvironmentObject var model: SettingsModel
    @State private var newName = ""
    @State private var newRole = "vicino"
    /// utente con i permessi aperti, per nome (una voce di solo testo diventa un oggetto nuovo alla prima modifica)
    @State private var editing: String?
    var linked: [String: Any] {
        guard let d = try? Data(contentsOf: Paths.data("telegram_chat.json")),
              let o = try? JSONSerialization.jsonObject(with: d) as? [String: Any] else { return [:] }
        return o
    }
    static func clean(_ s: String) -> String {
        var t = s.trimmingCharacters(in: .whitespaces)
        if let r = t.range(of: "t.me/") { t = String(t[r.upperBound...]) }
        return t.trimmingCharacters(in: CharacterSet(charactersIn: "@/ "))
    }
    var newError: String? {
        let n = TelegramUsersField.clean(newName)
        if n.isEmpty { return nil }
        return n.range(of: #"^[A-Za-z][A-Za-z0-9_]{4,31}$"#, options: .regularExpression) == nil
            ? L("Il nome utente Telegram ha almeno 5 caratteri: lettere, numeri e _.") : nil
    }
    /// nome utente di una voce: testo (vecchio formato, tutti i permessi) o oggetto con «utente»
    static func userName(_ u: JNode) -> String { u.kind == .string ? u.text : (u.child("utente")?.text ?? "") }
    static func roleText(_ u: JNode) -> String {
        // voce di solo testo: tutto tranne il promemoria (arriva solo con la spunta), detto con le stesse parole delle altre
        if u.kind == .string { return L("Famiglia: allarme, automazioni, comandi · tutte le telecamere") }
        var p: [String] = []
        if u.child("allarme")?.flag == true { p.append(L("allarme")) }
        if u.child("automazioni")?.flag == true { p.append(L("automazioni")) }
        if u.child("comandi")?.flag == true { p.append(L("comandi")) }
        if u.child("sessione")?.flag == true { p.append(L("promemoria")) }
        let t = u.child("telecamere")
        let cams = t?.kind == .string ? L("tutte le telecamere")
            : (t == nil ? (u.child("comandi")?.flag == true ? L("tutte le telecamere") : L("nessuna telecamera"))
               : (t!.children.isEmpty ? L("nessuna telecamera") : L("%lld telecamere", t!.children.count)))
        return (p.isEmpty ? L("solo notifiche") : p.joined(separator: ", ")) + " · " + cams
    }
    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            HStack(spacing: 6) {
                Text("Chi riceve le notifiche").foregroundStyle(blocked.isEmpty ? .primary : .secondary)
                InfoButton(text: helpText("notifiche_telegram", "utenti"), title: L("Chi riceve le notifiche"))
                BlockedBadge(rules: blocked)
            }
            ForEach(node.children) { u in
                let name = TelegramUsersField.userName(u)
                let key = TelegramUsersField.clean(name).lowercased()
                let ok = linked[key] != nil || name.allSatisfy { $0.isNumber || $0 == "-" }
                VStack(alignment: .leading, spacing: 4) {
                    HStack {
                        Text(name.hasPrefix("@") || name.first?.isNumber == true ? name : "@" + name)
                        Text(TelegramUsersField.roleText(u)).font(.caption).foregroundStyle(.secondary)
                        Spacer()
                        Label(ok ? L("collegato") : L("deve aprire il bot e premere Avvia"), systemImage: ok ? "checkmark.circle.fill" : "exclamationmark.circle")
                            .font(.caption).foregroundStyle(ok ? Color.green : warningColor)
                        Button(editing == key ? L("Chiudi") : L("Permessi…")) { editing = editing == key ? nil : key }
                        Button { node.children.removeAll { $0.id == u.id } } label: { Image(systemName: "minus.circle") }
                            .buttonStyle(.borderless).help("Togli")
                    }
                    if editing == key {
                        TelegramUserPermissions(list: node, user: u, cams: physicalCameras(model.root).map(\.name))
                            .padding(.leading, 14)
                    }
                }
            }
            HStack {
                TextField("", text: $newName, prompt: Text("Aggiungi una persona: nome utente Telegram")).labelsHidden().textFieldStyle(.roundedBorder)
                Picker("", selection: $newRole) {
                    Text("Vicino: solo le foto delle telecamere scelte").tag("vicino")
                    Text("Famiglia: allarme, automazioni e comandi").tag("famiglia")
                }.labelsHidden().fixedSize()
                Button("Aggiungi") {
                    let n = "@" + TelegramUsersField.clean(newName)
                    if newRole == "famiglia" {
                        node.children.append(JNode(kind: .string, text: n))
                    } else {
                        // vicino: solo le telecamere esterne, in un elenco esplicito (mai «tutte», mai le interne)
                        node.children.append(TelegramUserPermissions.object(name: n, allarme: false, automazioni: false,
                            comandi: false, cams: physicalCameras(model.root).filter { $0.place == "esterna" }.map(\.name)))
                    }
                    newName = ""
                }
                .disabled(TelegramUsersField.clean(newName).isEmpty || newError != nil)
            }
            if let e = newError { Text(e).font(.caption).foregroundStyle(.red) }
            Text("I vicini ricevono solo le foto delle telecamere scelte: niente allarme, automazioni o comandi della casa. Si classifica solo nell'app (Analisi forense). Se aggiungi persone esterne alla famiglia, invia loro solo immagini della tua proprietà, e solo se la legge del tuo paese lo consente.")
                .font(.caption).foregroundStyle(.secondary)
        }
    }
}

/// Permessi di un utente Telegram: allarme, automazioni, comandi, promemoria, telecamere visibili.
/// Un utente di solo testo (vecchio formato, tutti i permessi) diventa un oggetto alla prima modifica.
/// (Le chiavi «classifica» e «persona» del voto da Telegram, tolto il 25/11, restano nel file se ci sono e non servono.)
struct TelegramUserPermissions: View {
    @ObservedObject var list: JNode
    @ObservedObject var user: JNode
    let cams: [String]

    static func object(name: String, allarme: Bool, automazioni: Bool, comandi: Bool, cams: [String]?) -> JNode {
        JNode(kind: .object, children: [
            JNode(key: "utente", kind: .string, text: name),
            JNode(key: "allarme", kind: .bool, flag: allarme),
            JNode(key: "automazioni", kind: .bool, flag: automazioni),
            JNode(key: "comandi", kind: .bool, flag: comandi),
            cams.map { JNode(key: "telecamere", kind: .array, children: $0.map { JNode(kind: .string, text: $0) }) }
                ?? JNode(key: "telecamere", kind: .string, text: "tutte"),
        ])
    }

    /// voce su cui scrivere (se era di solo testo, la si sostituisce con un oggetto con tutti i permessi)
    func target() -> JNode {
        if user.kind == .object { return user }
        let o = TelegramUserPermissions.object(name: user.text, allarme: true, automazioni: true, comandi: true, cams: nil)
        if let i = list.children.firstIndex(where: { $0.id == user.id }) { list.children[i] = o }
        return o
    }
    func flag(_ k: String, def: Bool) -> Binding<Bool> {
        // voce di solo testo: tutti i permessi tranne il promemoria (chiave «sessione», compito assegnato a parte)
        Binding(get: { user.kind == .string ? k != "sessione" : (user.child(k)?.flag ?? def) },
                set: { v in
                    let t = target()
                    if let n = t.child(k) { n.flag = v } else { t.children.append(JNode(key: k, kind: .bool, flag: v)) }
                    list.objectWillChange.send()
                })
    }
    var allCams: Bool {
        user.kind == .string || user.child("telecamere")?.kind == .string
            || (user.child("telecamere") == nil && user.child("comandi")?.flag == true)
    }
    func camOn(_ c: String) -> Binding<Bool> {
        Binding(get: { allCams || (user.child("telecamere")?.children.contains { $0.text == c } ?? false) },
                set: { v in
                    let t = target()
                    var names = (t.child("telecamere")?.kind == .array ? t.child("telecamere")!.children.map(\.text) : cams)
                    if v { if !names.contains(c) { names.append(c) } } else { names.removeAll { $0 == c } }
                    t.children.removeAll { $0.key == "telecamere" }
                    // «tutte» (anche le future) solo per chi ha i comandi; per un vicino sempre l'elenco esplicito
                    let admin = t.child("comandi")?.flag == true
                    t.children.append(names.count == cams.count && admin
                        ? JNode(key: "telecamere", kind: .string, text: "tutte")
                        : JNode(key: "telecamere", kind: .array, children: names.map { JNode(kind: .string, text: $0) }))
                    list.objectWillChange.send()
                })
    }
    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            Toggle("Domanda dell'allarme («Suona allarme» / «Ignora») ed esiti dell'SOS", isOn: flag("allarme", def: false))
            Toggle("Automazioni: avvisi e pulsanti", isOn: flag("automazioni", def: false))
            Toggle("Comandi del bot (telecamere, presenza, programmazioni) e messaggi di servizio", isOn: flag("comandi", def: false))
            Toggle("Promemoria degli elementi da classificare (finestra «Analisi forense»)", isOn: flag("sessione", def: false))
            Text("Un messaggio al giorno alle 9:30 (mai prima di alba + 30 min), solo se restano elementi da classificare sul Mac.")
                .font(.caption).foregroundStyle(.secondary).padding(.leading, 20)
            Text("Telecamere che vede").font(.caption.weight(.semibold)).padding(.top, 4)
            ForEach(cams, id: \.self) { c in Toggle(c, isOn: camOn(c)) }
        }
    }
}

// ---------------------------------------------------------------- regione Tuya (3.8)

let tuyaRegions: [(String, String)] = [
    ("https://openapi.tuyaeu.com", L("Europa centrale")), ("https://openapi-weu.tuyaeu.com", L("Europa occidentale")),
    ("https://openapi.tuyaus.com", L("America occidentale")), ("https://openapi-ueaz.tuyaus.com", L("America orientale")),
    ("https://openapi.tuyacn.com", L("Cina")), ("https://openapi.tuyain.com", L("India")),
]

struct RegionMenu: View {
    @ObservedObject var node: JNode
    var body: some View {
        LabeledContent {
            Picker("Regione dell'account", selection: $node.text) {
                ForEach(tuyaRegions, id: \.0) { Text($0.1).tag($0.0) }
                if !tuyaRegions.contains(where: { $0.0 == node.text }) { Text("Altro (\(node.text))").tag(node.text) }
            }
            .labelsHidden().fixedSize()
        } label: { HStack(spacing: 6) { Text("Regione dell'account"); InfoButton(text: helpText("tuya", "endpoint"), title: L("Regione dell'account")) } }
    }
}

// ---------------------------------------------------------------- centrale dall'account (3.7)

struct CentralePicker: View {
    @ObservedObject var section: JNode     // allarme_tuya
    @State private var list: [[String: Any]] = []
    @State private var state = ""
    @State private var open = false
    var name: String { section.child("nome_app")?.text.isEmpty == false ? section.child("nome_app")!.text : "" }
    /// senza nome letto dall'account non si dice «collegata»: c'e' solo l'indirizzo, o niente
    var currentText: String {
        if !name.isEmpty { return L("Centrale: %@", name) }
        let ip = section.child("ip")?.text.trimmingCharacters(in: .whitespaces) ?? ""
        if !ip.isEmpty && !ip.contains("INSERISCI") { return L("Centrale: %@ (nome non letto)", ip) }
        return L("Nessuna centrale scelta")
    }
    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            HStack {
                Text(currentText).foregroundStyle(.secondary)
                Spacer()
                Button("Scegli la centrale dal tuo account Tuya…") { open = true; load() }
            }
            if open {
                if state == "carico" {
                    HStack { ProgressView().controlSize(.small); Text("Leggo le centrali dal tuo account… (circa 20 secondi)").font(.caption) }
                } else if !state.isEmpty {
                    Label(state == "chiavi" ? L("Servono le chiavi di Tuya Cloud (Collegamenti › Tuya Cloud).") : L("Non riesco a leggere l'account Tuya."),
                          systemImage: "exclamationmark.triangle.fill")
                        .font(.caption).foregroundStyle(warningColor)
                } else {
                    ForEach(Array(list.enumerated()), id: \.offset) { _, d in
                        HStack {
                            Text(d["nome"] as? String ?? "?")
                            Text((d["ip"] as? String).flatMap { $0.isEmpty ? nil : $0 } ?? L("non trovata in rete")).font(.caption).foregroundStyle(.secondary)
                            Spacer()
                            Button("Usa questa") { use(d) }
                        }
                    }
                }
            }
        }
    }
    func load() {
        state = "carico"
        runAppScript("tuya_dispositivi.py", ["--centrali"]) { obj in
            let d = obj as? [String: Any]
            if (d?["ok"] as? Bool) == true { list = d?["dispositivi"] as? [[String: Any]] ?? []; state = "" }
            else { state = (d?["errore"] as? String) == "chiavi" ? "chiavi" : "errore" }
        }
    }
    func use(_ d: [String: Any]) {
        for (k, src) in [("device_id", "device_id"), ("ip", "ip"), ("local_key", "local_key"), ("versione_protocollo", "versione_protocollo"), ("nome_app", "nome")] {
            let v = (d[src] as? String) ?? ""
            if k == "ip" && v.isEmpty { continue }
            if k == "versione_protocollo" && v.isEmpty { continue }
            setField(section, k, v)
        }
        section.objectWillChange.send()
        open = false
    }
}

// ---------------------------------------------------------------- movimento della telecamera (3.2)

/// Collegamento Tuya (per muoverla e leggere gli eventi) e velocita' ONVIF, al posto dei blocchi tecnici.
struct CameraMotionSection: View {
    @ObservedObject var cam: JNode
    @State private var list: [TuyaAccountCamera] = []
    @State private var state = ""
    @State private var picking = false
    var body: some View {
        let model = recognizeModel(cam)
        if model.isTuya || cam.child("tuya") != nil || cam.child("onvif") != nil {
            Section {
                if let t = cam.child("tuya") {
                    HStack {
                        Label("Collegata al tuo account Tuya come «\(t.child("nome_app")?.text.isEmpty == false ? t.child("nome_app")!.text : cam.child("nome")?.text ?? "")»",
                              systemImage: "checkmark.circle.fill").foregroundStyle(.green).font(.callout)
                        Spacer()
                        Button("Ricollega…") { picking = true; load() }
                    }
                } else if model.isTuya {
                    HStack {
                        Label("Non collegata a Tuya: non si può muovere né leggere gli eventi.", systemImage: "exclamationmark.triangle.fill")
                            .font(.callout).foregroundStyle(warningColor)
                        Spacer()
                        Button("Collega…") { picking = true; load() }
                    }
                }
                if picking { picker }
                if let o = cam.child("onvif") {
                    if let v = o.child("velocita") { LevelSlider(node: v, spec: sliderSpecs["onvif.velocita"]!, context: "telecamera.onvif") }
                    Text("Movimento via ONVIF: porta e profilo letti dalla telecamera.").font(.caption).foregroundStyle(.secondary)
                    DisclosureGroup("Avanzate") {
                        if let p = o.child("porta") { LabeledContent("Porta ONVIF") { InlineNumber(node: p) } }
                        if let p = o.child("profilo") {
                            LabeledContent("Profilo ONVIF (vuoto = automatico)") {
                                TextField("", text: Binding(get: { p.text }, set: { p.text = $0 })).labelsHidden().textFieldStyle(.roundedBorder).frame(width: 160)
                            }
                        }
                    }
                }
            } header: { Text(cam.child("onvif") != nil ? L("Movimento della telecamera") : L("Account Tuya")) }
        }
    }

    @ViewBuilder var picker: some View {
        if state == "carico" {
            HStack { ProgressView().controlSize(.small); Text("Leggo le telecamere dal tuo account… (circa 20 secondi)").font(.caption) }
        } else if !state.isEmpty {
            Label(state == "chiavi" ? L("Servono le chiavi di Tuya Cloud (Collegamenti › Tuya Cloud).") : L("Non riesco a leggere l'account Tuya."),
                  systemImage: "exclamationmark.triangle.fill")
                .font(.caption).foregroundStyle(warningColor)
        } else {
            ForEach(list) { c in
                HStack {
                    Text(c.name)
                    Text(c.ip.isEmpty ? L("non trovata in rete") : c.ip).font(.caption).foregroundStyle(.secondary)
                    Spacer()
                    Button("Usa questa") { use(c) }
                }
            }
        }
    }
    func load() {
        state = "carico"
        runAppScript("tuya_dispositivi.py", ["--camere"]) { obj in
            let d = obj as? [String: Any]
            guard (d?["ok"] as? Bool) == true else { state = (d?["errore"] as? String) == "chiavi" ? "chiavi" : "errore"; return }
            list = ((d?["dispositivi"] as? [[String: Any]]) ?? []).map {
                TuyaAccountCamera(id: $0["device_id"] as? String ?? "", name: $0["nome"] as? String ?? "", localKey: $0["local_key"] as? String ?? "",
                                  product: $0["prodotto"] as? String ?? "", ip: $0["ip"] as? String ?? "",
                                  version: $0["versione_protocollo"] as? String ?? "", online: $0["in_linea"] as? Bool ?? true)
            }
            state = ""
        }
    }
    func use(_ c: TuyaAccountCamera) {
        let t: JNode
        if let x = cam.child("tuya") { t = x } else { t = JNode(key: "tuya", kind: .object); cam.children.append(t) }
        setField(t, "device_id", c.id); setField(t, "local_key", c.localKey)
        setField(t, "versione_protocollo", c.version.isEmpty ? (recognizeModel(cam).tuyaVersion ?? "3.3") : c.version)
        setField(t, "nome_app", c.name)
        // la camera ha cambiato IP (non riservato nel router): si aggiorna l'indirizzo
        if !c.ip.isEmpty, let n = cam.child("url"), var a = CameraAddress(url: n.text), a.host != c.ip { a.host = c.ip; n.text = a.url }
        cam.objectWillChange.send()
        picking = false
    }
}
