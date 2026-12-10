import SwiftUI

/// Programmazioni dell'analisi video (programmazioni.py): pagina delle Impostazioni con l'elenco e l'editor.
/// config: programmazioni[] = {id, nome, attiva, quando{modo, giorni, date, periodi, fascia, dalle, alle},
/// telecamere[]}. Versione 2 (2/12, l'autore): una programmazione decide solo QUANDO le telecamere sono in analisi;
/// cosa inviano lo decide sempre la loro scheda (niente piu' «servizi»).

/// endless: in corso senza fine (programmazioni.py --stato "senza_fine": "fine" e' null).
struct ScheduleStatus { var running = false; var end: String?; var interrupted = false; var next: String?; var endless = false }

/// «Ogni giorno, tutto il giorno» (anche tutti e 7 i giorni scelti a mano): la programmazione non finisce mai e
/// «Interrompi» vale solo fino a mezzanotte, poi riparte da sola. Stessa regola di programmazioni.stop_until_midnight
/// (inizio dell'occorrenza che cambia ogni giorno); --stato e --interrompi non lo dicono, quindi si ricava dal «quando».
func scheduleStopsAtMidnight(_ p: JNode?) -> Bool {
    let q = p?.child("quando")
    guard (q?.child("fascia")?.text ?? "sempre") == "sempre" else { return false }
    switch q?.child("modo")?.text ?? "ogni_giorno" {
    case "giorni":
        let chosen = Set((q?.child("giorni")?.children ?? []).map { String($0.text.lowercased().prefix(3)) })
        return Set(PresenceSchedule.days).isSubset(of: chosen)
    case "date", "periodi": return false
    default: return true
    }
}

private let isoMinute: DateFormatter = { let f = DateFormatter(); f.dateFormat = "yyyy-MM-dd'T'HH:mm"; f.locale = Locale(identifier: "en_US_POSIX"); return f }()
private func friendly(_ iso: String?) -> String {
    guard let iso, let d = isoMinute.date(from: iso) else { return "" }
    let cal = Calendar.current
    let t = d.formatted(date: .omitted, time: .shortened)
    if cal.isDateInToday(d) { return L("oggi alle %@", t) }
    if cal.isDateInTomorrow(d) { return L("domani alle %@", t) }
    let f = DateFormatter(); f.locale = itLocale; f.dateFormat = "EEEE d MMMM"
    return L("%@ alle %@", f.string(from: d), t)
}

/// Frase del "quando": "Ogni notte", "Lun, mar, mer · dalle 22:00 alle 06:00", "Dal 20/12 al 6/1 · tutto il giorno".
func scheduleWhen(_ q: JNode?) -> String {
    let mode = q?.child("modo")?.text ?? "ogni_giorno"
    let band = q?.child("fascia")?.text ?? "sempre"
    let f = DateFormatter(); f.locale = Locale(identifier: "it_IT"); f.dateFormat = "d/M"
    func d(_ s: String) -> String { PresenceSchedule.iso.date(from: s).map { f.string(from: $0) } ?? s }
    var days: String
    var everyDay = false           // «Ogni giorno» (prima confrontato col testo, che ora si traduce)
    switch mode {
    case "giorni":
        let g = q?.child("giorni")?.children.map(\.text) ?? []
        everyDay = g.count == 7
        // nomi brevi mostrati (= valore salvato con la maiuscola in italiano)
        days = g.count == 7 ? L("Ogni giorno") : g.isEmpty ? L("Nessun giorno")
            : PresenceSchedule.days.enumerated().filter { g.contains($0.element) }.map { PresenceSchedule.dayNames[$0.offset] }.joined(separator: ", ")
    case "date":
        let l = q?.child("date")?.children.map { d($0.text) } ?? []
        days = l.isEmpty ? L("Nessuna data") : L("Il %@", l.joined(separator: ", "))
    case "periodi":
        let l = q?.child("periodi")?.children.map { L("dal %@ al %@", d($0.child("dal")?.text ?? ""), d($0.child("al")?.text ?? "")) } ?? []
        days = l.isEmpty ? L("Nessun periodo") : l.joined(separator: ", ").capitalizedFirst
    default: days = L("Ogni giorno"); everyDay = true
    }
    switch band {
    case "notte": return everyDay ? L("Ogni notte (dal tramonto all'alba)") : L("%@ · di notte", days)
    case "giorno": return L("%@ · di giorno", days)
    case "orari": return L("%@ · dalle %@ alle %@", days, q?.child("dalle")?.text ?? "22:00", q?.child("alle")?.text ?? "06:00")
    default: return L("%@ · tutto il giorno", days)
    }
}

/// Telecamere scelte che, accese dalla programmazione, non hanno nessun avviso attivo nella loro scheda (solo
/// analisi e spezzoni): la prontezza (alertReadiness) sulla telecamera COME LA RENDE programmazioni.overlay (accesa).
/// Solo testo: non blocca il salvataggio.
func scheduleSilentCameras(_ root: JNode, cameras: [String]) -> [String] {
    var out: [String] = []
    for c in root.child("telecamere")?.children ?? [] {
        guard let n = c.child("nome")?.text, !n.isEmpty else { continue }
        let key = n.range(of: lensSuffixPattern, options: .regularExpression) != nil ? cameraBaseName(n) : n
        guard cameras.contains(key) || cameras.contains(n) else { continue }
        let cam = c.copy()
        cam.children.removeAll { $0.key == "attiva" }
        cam.children.append(JNode(key: "attiva", kind: .bool, flag: true))
        let r = alertReadiness(root: root, cam: cam)
        if r.isDetail { continue }
        if r.level == .nonScelto && !out.contains(key) { out.append(key) }
    }
    return out
}

// ---------------------------------------------------------------- pagina

struct SchedulesPage: View {
    @EnvironmentObject var model: SettingsModel
    @State private var editing: JNode?          // bozza in modifica (copia)
    @State private var editingIndex: Int?       // nil = nuova
    @State private var deleting: JNode?
    @State private var status: [String: ScheduleStatus] = [:]
    @State private var message: String?

    var list: JNode {
        if let l = model.root.child("programmazioni") { return l }
        let l = JNode(key: "programmazioni", kind: .array)
        DispatchQueue.main.async { if model.root.child("programmazioni") == nil { model.root.children.append(l); model.objectWillChange.send() } }
        return l
    }

    var body: some View {
        Form {
            Section {
                Text("Una programmazione decide solo quando alcune telecamere sono in analisi: in certi giorni e orari le accende anche se nella loro scheda sono spente. Cosa inviano e cosa fanno partire lo decide sempre la loro scheda, sezione «Notifiche». Quando finisce, o la interrompi, tornano come erano. Le luci della simulazione di presenza hanno i loro giorni, nella loro pagina.")
                    .font(.callout).foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true)
            }
            if list.children.isEmpty {
                Section {
                    VStack(spacing: 12) {
                        Image(systemName: "calendar.badge.clock").font(.system(size: 38)).foregroundStyle(.secondary)
                        Text("Nessuna programmazione. Per esempio: «tutte le notti le esterne», oppure «le interne durante le vacanze».")
                            .multilineTextAlignment(.center).foregroundStyle(.secondary)
                        Button("Nuova programmazione…") { newSchedule() }.buttonStyle(.borderedProminent).controlSize(.large)
                    }
                    .frame(maxWidth: .infinity).padding(.vertical, 20)
                }
            } else {
                ForEach(Array(list.children.enumerated()), id: \.element.id) { i, p in
                    ScheduleCard(p: p, status: status[p.child("id")?.text ?? ""],
                                 onEdit: { editingIndex = i; editing = p.copy() },
                                 onDelete: { deleting = p },
                                 onStop: { interrupt(p) })
                }
                Section {
                    Button { newSchedule() } label: { Label("Nuova programmazione…", systemImage: "plus.circle") }.buttonStyle(.borderless)
                }
            }
        }
        .formStyle(.grouped)
        .onAppear {
            if CommandLine.arguments.contains("--prova-programmazione") { newSchedule() }   // solo per le prove
        }
        // stato riletto a ogni salvataggio o rilettura del file, e ogni 30 s a pagina aperta (inizio e fine da soli)
        .task(id: model.originalText) { loadStatus() }
        .task {
            while !Task.isCancelled {
                try? await Task.sleep(for: .seconds(30))
                if !Task.isCancelled { loadStatus() }
            }
        }
        .sheet(item: $editing) { draft in
            ScheduleEditor(draft: draft, isNew: editingIndex == nil) { saved in
                if let saved {
                    if let i = editingIndex, i < list.children.count { list.children[i] = saved } else { list.children.append(saved) }
                    list.objectWillChange.send(); model.objectWillChange.send()
                }
                editing = nil
            }
            .environmentObject(model)
        }
        .confirmationDialog("Eliminare la programmazione «\(deleting?.child("nome")?.text ?? "")»?",
                            isPresented: Binding(get: { deleting != nil }, set: { if !$0 { deleting = nil } })) {
            Button("Elimina", role: .destructive) {
                if let d = deleting { list.children.removeAll { $0.id == d.id }; list.objectWillChange.send(); model.objectWillChange.send() }
                deleting = nil
            }
        } message: { Text("Le telecamere tornano alle loro impostazioni anche in quei giorni e orari. Vale quando salvi.") }
        .alert("Programmazione", isPresented: Binding(get: { message != nil }, set: { if !$0 { message = nil } })) {
            Button("OK", role: .cancel) { message = nil }
        } message: { Text(message ?? "") }
    }


    func newSchedule() {
        editingIndex = nil
        let p = JNode(kind: .object, children: [
            JNode(key: "id", kind: .string, text: String(UUID().uuidString.prefix(8)).lowercased()),
            JNode(key: "nome", kind: .string, text: L("Notte")),
            JNode(key: "attiva", kind: .bool, flag: true),
            JNode(key: "quando", kind: .object, children: [
                JNode(key: "modo", kind: .string, text: "ogni_giorno"),
                JNode(key: "giorni", kind: .array, children: PresenceSchedule.days.map { JNode(kind: .string, text: $0) }),
                JNode(key: "date", kind: .array), JNode(key: "periodi", kind: .array),
                JNode(key: "fascia", kind: .string, text: "notte"),
                JNode(key: "dalle", kind: .string, text: "22:00"), JNode(key: "alle", kind: .string, text: "06:00")]),
            JNode(key: "telecamere", kind: .array, children: physicalCameras(model.root).filter { $0.ready && $0.place == "esterna" }
                .map { JNode(kind: .string, text: $0.name) }),
        ])
        editing = p
    }

    func loadStatus() {
        runAppScript("programmazioni.py", ["--stato"]) { obj in
            var out: [String: ScheduleStatus] = [:]
            for d in ((obj as? [String: Any])?["programmazioni"] as? [[String: Any]]) ?? [] {
                out[d["id"] as? String ?? ""] = ScheduleStatus(running: d["in_corso"] as? Bool ?? false, end: d["fine"] as? String,
                                                               interrupted: d["interrotta"] as? Bool ?? false, next: d["prossimo_inizio"] as? String,
                                                               endless: d["senza_fine"] as? Bool ?? false)
            }
            status = out
        }
    }

    func interrupt(_ p: JNode) {
        runAppScript("programmazioni.py", ["--interrompi", p.child("id")?.text ?? ""]) { obj in
            let d = obj as? [String: Any]
            // senza fine e «ogni giorno, tutto il giorno»: l'interruzione decade a mezzanotte
            let midnight = (d?["senza_fine"] as? Bool ?? false) && scheduleStopsAtMidnight(p)
            message = (d?["ok"] as? Bool) == true
                ? (midnight ? L("Interrotta. Le sue telecamere tornano alle loro impostazioni normali, ognuna appena finisce l'evento in corso; la programmazione non ha una fine, quindi l'interruzione vale fino a mezzanotte: poi riparte da sola.")
                            : L("Interrotta. Le sue telecamere tornano alle loro impostazioni normali, ognuna appena finisce l'evento in corso; la programmazione ripartirà la prossima volta."))
                : L("Non interrotta: %@.", (d?["errore"] as? String) ?? scriptErrorText("programmazioni.py") ?? L("errore sconosciuto"))
            loadStatus()
        }
    }
}

struct ScheduleCard: View {
    @ObservedObject var p: JNode
    @EnvironmentObject var model: SettingsModel
    let status: ScheduleStatus?
    /// calcolato qui: la scheda si aggiorna da sola quando cambia la programmazione (es. l'interruttore)
    var saved: Bool { scheduleIsSaved(p, model.originalText) }
    let onEdit: () -> Void
    let onDelete: () -> Void
    let onStop: () -> Void

    var stateLine: (String, Color) {
        if !saved { return (L("Da salvare: vale dopo «Salva»"), .orange) }
        if !(p.child("attiva")?.flag ?? true) { return (L("Sospesa"), .secondary) }
        guard let s = status else { return (L("Stato non ancora letto"), .secondary) }
        if s.running {
            if s.endless { return (L("In corso (senza fine)"), .green) }
            let e = friendly(s.end)
            return (e.isEmpty ? L("In corso") : L("In corso fino a %@", e), .green)
        }
        if s.interrupted {
            if scheduleStopsAtMidnight(p) { return (L("Interrotta fino a mezzanotte, poi riparte da sola"), .orange) }
            return (s.next.map { L("Interrotta fino alla prossima volta: %@", friendly($0)) } ?? L("Interrotta fino alla prossima volta"), .orange)
        }
        if let n = s.next { return (L("Prossima: %@", friendly(n)), .secondary) }
        return (L("Non ricapita più"), .secondary)
    }

    var body: some View {
        Section {
            HStack(alignment: .top) {
                VStack(alignment: .leading, spacing: 3) {
                    Text(scheduleWhen(p.child("quando"))).font(.callout)
                    Text(L("Telecamere: %@", (p.child("telecamere")?.children.map(\.text) ?? []).joined(separator: ", ").nonEmpty ?? L("nessuna")))
                        .font(.callout).foregroundStyle(.secondary)
                    let silent = scheduleSilentCameras(model.root, cameras: p.child("telecamere")?.children.map(\.text) ?? [])
                    Text(silent.isEmpty ? L("Avvisi: quelli scelti nella scheda di ogni telecamera.")
                         : L("Senza avvisi attivi nella loro scheda (solo analisi e spezzoni): %@.", silent.joined(separator: ", ")))
                        .font(.callout).foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true)
                    Label(stateLine.0, systemImage: status?.running == true ? "dot.radiowaves.left.and.right" : "calendar")
                        .font(.caption).foregroundStyle(stateLine.1).padding(.top, 2)
                }
                Spacer()
                Toggle("", isOn: Binding(get: { p.child("attiva")?.flag ?? true }, set: { setField(p, "attiva", $0); p.objectWillChange.send() }))
                    .labelsHidden().toggleStyle(.switch).help("Abilitata / sospesa")
            }
            HStack {
                Button { onEdit() } label: { Label("Modifica…", systemImage: "pencil") }
                if status?.running == true { Button { onStop() } label: { Label("Interrompi ora", systemImage: "stop.circle") } }
                Spacer()
                Button(role: .destructive) { onDelete() } label: { Label("Elimina…", systemImage: "trash") }.foregroundStyle(.red)
            }
            .buttonStyle(.borderless)
        } header: { Text(p.child("nome")?.text.nonEmpty ?? L("Programmazione")) }
    }
}

extension String { var nonEmpty: String? { isEmpty ? nil : self } }

/// La programmazione e' nel file com'e' a video (lo stato letto dal servizio vale solo per quella salvata).
func scheduleIsSaved(_ p: JNode, _ savedText: String) -> Bool {
    guard let saved = savedSchedules(savedText)[p.child("id")?.text ?? ""] else { return false }
    return serialize(p) == saved
}

/// Programmazioni del file salvato (id -> testo serializzato), rilette solo quando il file salvato cambia.
private var savedSchedulesCache: (text: String, byId: [String: String])?
private func savedSchedules(_ text: String) -> [String: String] {
    if let c = savedSchedulesCache, c.text == text { return c.byId }
    var p = JParser(text)
    var out: [String: String] = [:]
    for s in (try? p.parse())?.child("programmazioni")?.children ?? [] {
        if let id = s.child("id")?.text { out[id] = serialize(s) }
    }
    savedSchedulesCache = (text, out)
    return out
}

// ---------------------------------------------------------------- editor

struct ScheduleEditor: View {
    @ObservedObject var draft: JNode
    let isNew: Bool
    let done: (JNode?) -> Void
    @EnvironmentObject var model: SettingsModel

    var q: JNode { draft.child("quando")! }
    var cams: [PhysCam] { physicalCameras(model.root) }
    var chosen: Set<String> { Set(draft.child("telecamere")?.children.map(\.text) ?? []) }
    func touch() { draft.objectWillChange.send() }
    func text(_ n: JNode, _ k: String) -> Binding<String> { Binding(get: { n.child(k)?.text ?? "" }, set: { setField(n, k, $0); touch() }) }
    func setCams(_ names: [String]) { draft.child("telecamere")?.children = names.map { JNode(kind: .string, text: $0) }; touch() }
    func array(_ k: String) -> JNode { if let a = q.child(k) { return a }; let a = JNode(key: k, kind: .array); q.children.append(a); return a }
    func time(_ k: String) -> Binding<Date> {
        let f = DateFormatter(); f.dateFormat = "HH:mm"; f.locale = Locale(identifier: "en_US_POSIX")
        return Binding(get: { f.date(from: q.child(k)?.text ?? "22:00") ?? Date() }, set: { setField(q, k, f.string(from: $0)); touch() })
    }
    var general: JNode { model.root }
    var valid: Bool { !(draft.child("nome")?.text ?? "").trimmingCharacters(in: .whitespaces).isEmpty && !chosen.isEmpty }
    /// Primo motivo per cui «Aggiungi/Fatto» e' spento (nessun pulsante grigio senza spiegazione).
    var invalidReason: String? {
        if (draft.child("nome")?.text ?? "").trimmingCharacters(in: .whitespaces).isEmpty { return L("Scrivi un nome") }
        if chosen.isEmpty { return L("Scegli almeno una telecamera") }
        return nil
    }
    /// Non partira' mai: nessun giorno, nessuna data o nessun periodo da oggi in poi. Solo avviso (si puo' salvare
    /// una bozza), come «Nessuna sera programmata» della simulazione di presenza.
    var neverRuns: Bool {
        let today = PresenceSchedule.iso.string(from: Date())
        switch q.child("modo")?.text ?? "ogni_giorno" {
        case "giorni": return (q.child("giorni")?.children ?? []).isEmpty
        case "date": return !(q.child("date")?.children ?? []).contains { $0.text >= today }
        case "periodi": return !(q.child("periodi")?.children ?? []).contains { ($0.child("al")?.text ?? "") >= today }
        default: return false
        }
    }

    var body: some View {
        VStack(spacing: 0) {
            Text(isNew ? L("Nuova programmazione") : L("Modifica programmazione")).font(.title2.weight(.semibold))
                .frame(maxWidth: .infinity, alignment: .leading).padding([.horizontal, .top], 20).padding(.bottom, 8)
            Form {
                Section {
                    LabeledContent("Nome") { TextField("", text: text(draft, "nome"), prompt: Text("Per esempio: Notte")).labelsHidden().textFieldStyle(.roundedBorder).frame(width: 260) }
                }
                Section("Quando") { whenSection }
                Section {
                    HStack(spacing: 8) {
                        Button("Tutte") { setCams(cams.filter(\.ready).map(\.name)) }
                        if cams.contains(where: { $0.ready && $0.place == "esterna" }) { Button("Esterne") { setCams(cams.filter { $0.ready && $0.place == "esterna" }.map(\.name)) } }
                        if cams.contains(where: { $0.ready && $0.place == "interna" }) { Button("Interne") { setCams(cams.filter { $0.ready && $0.place == "interna" }.map(\.name)) } }
                        Button("Nessuna") { setCams([]) }
                    }
                    .controlSize(.small)
                    ForEach(cams, id: \.name) { c in
                        Toggle(isOn: Binding(get: { chosen.contains(c.name) }, set: { on in
                            var s = chosen; if on { s.insert(c.name) } else { s.remove(c.name) }
                            setCams(cams.map(\.name).filter(s.contains))
                        })) {
                            HStack {
                                Text(c.name)
                                Text(c.ready ? (c.place == "esterna" ? L("esterna") : c.place == "interna" ? L("interna") : "") : L("da completare"))
                                    .font(.caption).foregroundStyle(c.ready ? Color.secondary : Color.orange)
                            }
                        }
                        .disabled(!c.ready)
                    }
                    ForEach(silentNotes, id: \.self) {
                        Label($0, systemImage: "info.circle").font(.caption).foregroundStyle(.secondary)
                            .fixedSize(horizontal: false, vertical: true)
                    }
                } header: { Text("Telecamere") } footer: {
                    Text("Durante la programmazione queste telecamere sono accese e analizzate, anche se nella loro scheda sono spente. La programmazione decide solo quando: cosa inviano e cosa fanno partire lo decide la loro scheda, sezione «Notifiche».")
                        .font(.caption).foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true)
                }
            }
            .formStyle(.grouped)
            Divider()
            HStack {
                if let r = invalidReason {
                    Label(r, systemImage: "exclamationmark.triangle.fill").font(.caption).foregroundStyle(warningColor)
                } else {
                    Text(scheduleWhen(q)).font(.caption).foregroundStyle(.secondary).lineLimit(1)
                }
                Spacer()
                Button("Annulla") { done(nil) }.keyboardShortcut(.cancelAction)
                Button(isNew ? L("Aggiungi") : L("Fatto")) { done(draft) }.keyboardShortcut(.defaultAction).buttonStyle(.borderedProminent).disabled(!valid)
            }
            .padding(14)
        }
        .frame(width: 600, height: 600)
    }

    /// Telecamere scelte senza avvisi attivi nella loro scheda: si dice, non blocca.
    var silentNotes: [String] {
        scheduleSilentCameras(general, cameras: draft.child("telecamere")?.children.map(\.text) ?? [])
            .map { L("%@: nessun avviso attivo nella sua scheda, solo analisi e spezzoni.", $0) }
    }

    @ViewBuilder var whenSection: some View {
        let mode = q.child("modo")?.text ?? "ogni_giorno"
        VStack(alignment: .leading, spacing: 6) {
            Text("Giorni")
            Picker("Giorni", selection: text(q, "modo")) {
                Text("Ogni giorno").tag("ogni_giorno"); Text("Alcuni giorni").tag("giorni")
                Text("Date").tag("date"); Text("Periodi").tag("periodi")
            }
            .pickerStyle(.segmented).labelsHidden()
        }
        if mode == "giorni" {
            HStack(spacing: 6) {
                ForEach(Array(PresenceSchedule.days.enumerated()), id: \.offset) { i, d in
                    let on = array("giorni").children.contains { $0.text == d }
                    Button(PresenceSchedule.dayNames[i]) {
                        var s = Set(array("giorni").children.map(\.text)); if on { s.remove(d) } else { s.insert(d) }
                        array("giorni").children = PresenceSchedule.days.filter(s.contains).map { JNode(kind: .string, text: $0) }; touch()
                    }
                    .buttonStyle(.borderless).padding(.horizontal, 10).padding(.vertical, 5)
                    .background(on ? Color.accentColor : Color.secondary.opacity(0.15), in: Capsule())
                    .foregroundStyle(on ? Color.white : Color.primary)
                }
            }
        }
        if mode == "date" {
            ForEach(array("date").children) { n in
                HStack {
                    DatePicker("Il", selection: Binding(get: { PresenceSchedule.iso.date(from: n.text) ?? Date() },
                                                        set: { n.text = PresenceSchedule.iso.string(from: $0); touch() }), displayedComponents: .date)
                    Spacer()
                    Button { array("date").children.removeAll { $0.id == n.id }; touch() } label: { Image(systemName: "minus.circle") }.buttonStyle(.borderless)
                        .help("Togli questa data").accessibilityLabel("Togli questa data")
                }
                .environment(\.locale, itLocale)
            }
            Button { array("date").children.append(JNode(kind: .string, text: PresenceSchedule.iso.string(from: Date()))); touch() } label: {
                Label("Aggiungi una data", systemImage: "plus.circle") }.buttonStyle(.borderless)
        }
        if mode == "periodi" {
            ForEach(array("periodi").children) { p in PeriodRow(period: p) { array("periodi").children.removeAll { $0.id == p.id }; touch() } }
            Button {
                let a = Date(), b = Calendar.current.date(byAdding: .day, value: 7, to: a)!
                array("periodi").children.append(JNode(kind: .object, children: [JNode(key: "dal", kind: .string, text: PresenceSchedule.iso.string(from: a)),
                                                                                  JNode(key: "al", kind: .string, text: PresenceSchedule.iso.string(from: b))]))
                touch()
            } label: { Label("Aggiungi un periodo", systemImage: "plus.circle") }.buttonStyle(.borderless)
        }
        if neverRuns {
            Label("Non ricapita mai: scegli almeno un giorno, una data o un periodo futuro.", systemImage: "exclamationmark.triangle.fill")
                .font(.caption).foregroundStyle(warningColor)
        }
        VStack(alignment: .leading, spacing: 6) {
            Text("Orario")
            Picker("Orario", selection: text(q, "fascia")) {
                Text("Tutto il giorno").tag("sempre"); Text("Di notte").tag("notte"); Text("Di giorno").tag("giorno"); Text("Orari").tag("orari")
            }
            .pickerStyle(.segmented).labelsHidden()
        }
        switch q.child("fascia")?.text ?? "sempre" {
        case "notte": Text("Dal tramonto all'alba della località di casa (Generale).").font(.caption).foregroundStyle(.secondary)
        case "giorno": Text("Dall'alba al tramonto.").font(.caption).foregroundStyle(.secondary)
        case "orari":
            HStack {
                DatePicker("Dalle", selection: time("dalle"), displayedComponents: .hourAndMinute)
                DatePicker("alle", selection: time("alle"), displayedComponents: .hourAndMinute)
            }
            .environment(\.locale, itLocale)
            Text("Se l'ora di fine è prima di quella d'inizio, finisce il giorno dopo.").font(.caption).foregroundStyle(.secondary)
        default: EmptyView()
        }
    }
}
