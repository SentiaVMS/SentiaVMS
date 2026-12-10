// Editor dei dispositivi della "simulazione di presenza" (simulazione_presenza.dispositivi di config.json):
// uscite Shelly scelte dall'elenco shelly_dispositivi.json (creato da shelly.py leggendo il cloud Shelly),
// ognuna con un comportamento (zona giorno, passaggio, camera da letto, occasionale, tutta la sera).
import AppKit
import MapKit
import SwiftUI

struct ShellyOutput: Identifiable, Hashable {
    let deviceID: String
    let channel: Int
    let name, room, kind, model: String
    var id: String { "\(deviceID):\(channel)" }
    var title: String { room.isEmpty ? name : "\(room) – \(name)" }
}

let shellyCatalogPath = Paths.data("shelly_dispositivi.json")

func loadShellyCatalog() -> [ShellyOutput] {
    guard let data = try? Data(contentsOf: shellyCatalogPath),
          let obj = try? JSONSerialization.jsonObject(with: data) as? [String: Any],
          let list = obj["dispositivi"] as? [[String: Any]] else { return [] }
    return list.map {
        ShellyOutput(deviceID: $0["device_id"] as? String ?? "", channel: $0["canale"] as? Int ?? 0,
                     name: $0["nome"] as? String ?? "", room: $0["stanza"] as? String ?? "",
                     kind: $0["tipo"] as? String ?? "presa", model: $0["modello"] as? String ?? "")
    }
}

let presenceBehaviours: [(key: String, label: String, help: String)] = [
    ("zona giorno", L("Zona giorno"), L("Soggiorno, cucina: accesa a lungo (25–80 min) con pause, per tutta la serata.")),
    ("passaggio", L("Passaggio"), L("Bagno, corridoio, scale: pochi minuti, più volte a sera.")),
    ("camera da letto", L("Camera da letto"), L("Qualche visita breve; a fine serata si accende quando la zona giorno si spegne.")),
    ("occasionale", L("Occasionale"), L("Una volta a sera, non tutte le sere, per 10–40 min (studio, lavanderia…).")),
    ("tutta la sera", L("Tutta la sera"), L("Accesa dall'inizio alla fine della serata (luce d'ingresso, esterno).")),
]

/// Comportamento proposto dal nome della stanza o del dispositivo (si puo' sempre cambiare).
func guessBehaviour(_ o: ShellyOutput) -> String {
    let t = (o.room + " " + o.name).lowercased()
    func has(_ words: [String]) -> Bool { words.contains { t.contains($0) } }
    if has(["bagno", "corridoio", "scale", "scala", "disimpegno", "antibagno", "wc", "lavanderia"]) { return "passaggio" }
    if has(["letto", "camera", "notte", "cameretta"]) { return "camera da letto" }
    if has(["soggiorno", "cucina", "sala", "salotto", "living", "pranzo", "tavolo", "divano", "tv"]) { return "zona giorno" }
    if has(["ingresso", "esterno", "giardino", "portico", "terrazzo", "balcone", "cancello", "vialetto"]) { return "tutta la sera" }
    return "occasionale"
}

struct PresenceEditor: View {
    @ObservedObject var list: JNode
    @EnvironmentObject var model: SettingsModel
    @State private var catalog = loadShellyCatalog()
    @State private var busy = false
    @State private var message: (title: String, text: String)?

    var blocked: [DepRule] {
        guard let loc = locate(list, in: model.root) else { return [] }
        return evaluateDependencies(model.root).blocked[loc.ref] ?? []
    }
    var rooms: [String] { Array(Set(catalog.map(\.room))).sorted() }
    var chosen: Set<String> {
        Set(list.children.map { "\($0.child("device_id")?.text ?? ""):\($0.child("canale")?.text ?? "0")" })
    }

    var body: some View {
        let off = !blocked.isEmpty
        Section {
            if list.children.isEmpty {
                Text("Nessun dispositivo: aggiungine uno o una stanza intera.").foregroundStyle(.secondary)
            }
            ForEach(list.children) { d in
                // senza effetto non vuol dire bloccato: i dispositivi si preparano anche prima di accendere
                PresenceRow(dev: d, catalog: catalog) { list.children.removeAll { $0.id == d.id } }
            }
        } header: {
            Text("Dispositivi della simulazione (\(list.children.count))")
        } footer: {
            // il tooltip del menu non si vede scegliendo: le cinque frasi brevi restano sempre a vista
            Text(L("Zona giorno: a lungo, con pause · Passaggio: pochi minuti, più volte · Camera da letto: a fine serata · Occasionale: una volta, non tutte le sere · Tutta la sera: dall'inizio alla fine."))
                .font(.caption).foregroundStyle(.secondary)
        }
        Section {
            if catalog.isEmpty {
                HStack {
                    Label("Nessun dispositivo Shelly letto. Collega l'account Shelly, poi torna qui e premi «Aggiorna elenco dal cloud Shelly».",
                          systemImage: "exclamationmark.triangle.fill")
                        .foregroundStyle(warningColor).fixedSize(horizontal: false, vertical: true)
                    Spacer()
                    Button("Apri Shelly Cloud…") { model.selection = "sec:shelly" }
                }
            }
            HStack {
                Menu {
                    ForEach(catalog.filter { !chosen.contains($0.id) }) { o in Button(o.title) { add(o) } }
                } label: { Label("Aggiungi dispositivo", systemImage: "plus.circle") }
                    .fixedSize().disabled(catalog.isEmpty)
                Menu {
                    ForEach(rooms, id: \.self) { r in
                        Button(r.isEmpty ? L("Senza stanza") : r) { catalog.filter { $0.room == r && !chosen.contains($0.id) }.forEach(add) }
                    }
                } label: { Label("Aggiungi una stanza", systemImage: "square.grid.2x2") }
                    .fixedSize().disabled(catalog.isEmpty)
                Spacer()
            }
            HStack {
                Button { run(["shelly.py"], title: L("Elenco Shelly")) { catalog = loadShellyCatalog() } } label: {
                    Label("Aggiorna elenco dal cloud Shelly", systemImage: "arrow.clockwise")
                }
                Button {
                    // l'anteprima legge il file salvato: con modifiche in sospeso non corrisponderebbe a cio' che si vede
                    if model.dirty { message = (L("Anteprima del programma"), L("Salva per vedere l'anteprima.")) }
                    else { run(["presenza.py", "2"], title: L("Anteprima del programma")) }
                } label: {
                    Label("Anteprima del programma", systemImage: "calendar")
                }
                .disabled(model.dirty)
                if busy { ProgressView().controlSize(.small) }
                Spacer()
            }
            .disabled(busy)
            if model.dirty && !busy { Text("Salva per vedere l'anteprima.").font(.caption).foregroundStyle(.secondary) }
            if off { BlockedBadge(rules: blocked) }
        } footer: {
            Text(catalog.isEmpty
                 ? L("Negli orari della simulazione queste uscite seguono il programma: se una risulta accesa o spenta quando non dovrebbe, viene rimessa a posto, e alla fine tutto viene spento. Fuori da quegli orari non vengono toccate.")
                 : L("%lld uscite Shelly nell'elenco. Negli orari della simulazione queste uscite seguono il programma: se una risulta accesa o spenta quando non dovrebbe, viene rimessa a posto, e alla fine tutto viene spento. Fuori da quegli orari non vengono toccate.", catalog.count))
                .font(.caption).foregroundStyle(.secondary)
        }
        .buttonStyle(.borderless)
        .alert(message?.title ?? "", isPresented: Binding(get: { message != nil }, set: { if !$0 { message = nil } })) {
            Button("OK", role: .cancel) { message = nil }
        } message: { Text(message?.text ?? "") }
    }

    func add(_ o: ShellyOutput) {
        let d = JNode(kind: .object)
        setField(d, "attivo", true)
        setField(d, "nome", o.name)
        setField(d, "stanza", o.room)
        setField(d, "comportamento", guessBehaviour(o))
        setField(d, "device_id", o.deviceID)
        setField(d, "canale", o.channel)
        setField(d, "tipo", o.kind)
        list.children.append(d)
    }

    func run(_ args: [String], title: String, done: (() -> Void)? = nil) {
        busy = true
        DispatchQueue.global().async {
            let p = Process()
            p.executableURL = Paths.python
            p.arguments = ["-I", Paths.script(args[0]).path] + args.dropFirst()
            let out = Pipe()
            p.standardOutput = out; p.standardError = out
            var text = ""
            do {
                try p.run()
                text = String(decoding: out.fileHandleForReading.readDataToEndOfFile(), as: UTF8.self)
                p.waitUntilExit()
            } catch { text = "\(error)" }
            DispatchQueue.main.async {
                busy = false
                done?()
                let lines = text.trimmingCharacters(in: .whitespacesAndNewlines).components(separatedBy: "\n")
                message = (title, lines.suffix(60).joined(separator: "\n"))
            }
        }
    }
}

struct PresenceRow: View {
    @ObservedObject var dev: JNode
    let catalog: [ShellyOutput]
    let onDelete: () -> Void

    var known: Bool { catalog.contains { $0.deviceID == dev.child("device_id")?.text && "\($0.channel)" == dev.child("canale")?.text } }

    var body: some View {
        HStack(spacing: 10) {
            Toggle("", isOn: Binding(get: { dev.child("attivo")?.flag ?? true },
                                     set: { setField(dev, "attivo", $0); dev.objectWillChange.send() }))
                .labelsHidden().toggleStyle(.switch).controlSize(.small)
                .help("Spento: resta nell'elenco ma la simulazione non lo usa")
            VStack(alignment: .leading, spacing: 1) {
                Text(dev.child("nome")?.text ?? "?")
                let room = dev.child("stanza")?.text.isEmpty == false ? dev.child("stanza")!.text : L("senza stanza")
                Text(catalog.isEmpty || known ? room : L("%@ · non più nell'elenco Shelly", room))
                    .font(.caption).foregroundStyle(catalog.isEmpty || known ? Color.secondary : Color.orange)
            }
            Spacer()
            Picker("", selection: Binding(get: { dev.child("comportamento")?.text ?? "zona giorno" },
                                          set: { setField(dev, "comportamento", $0); dev.objectWillChange.send() })) {
                ForEach(presenceBehaviours, id: \.key) { b in Text(b.label).tag(b.key) }
            }
            .labelsHidden().frame(width: 160)
            .help(presenceBehaviours.first { $0.key == dev.child("comportamento")?.text }?.help ?? "")
            Button(role: .destructive) { onDelete() } label: { Image(systemName: "trash") }
                .buttonStyle(.borderless).help("Togli dalla simulazione")
        }
    }
}

// ---------------------------------------------------------------- localita' di casa (tramonto e alba)


/// Alba e tramonto (algoritmo NOAA, come presenza.py) in ora locale.
func sunTimes(_ day: Date, lat: Double, lon: Double) -> (rise: Date, set: Date)? {
    if lat == 0 && lon == 0 { return nil }
    var cal = Calendar(identifier: .gregorian); cal.timeZone = .current
    let n = Double(cal.ordinality(of: .day, in: .year, for: day) ?? 1)
    let g = 2 * Double.pi / 365 * (n - 1)
    let eqt = 229.18 * (0.000075 + 0.001868 * cos(g) - 0.032077 * sin(g) - 0.014615 * cos(2 * g) - 0.040849 * sin(2 * g))
    let decl = 0.006918 - 0.399912 * cos(g) + 0.070257 * sin(g) - 0.006758 * cos(2 * g) + 0.000907 * sin(2 * g)
        - 0.002697 * cos(3 * g) + 0.00148 * sin(3 * g)
    let la = lat * .pi / 180
    let cosH = (cos(90.833 * .pi / 180) - sin(la) * sin(decl)) / (cos(la) * cos(decl))
    if abs(cosH) > 1 { return nil }
    let ha = acos(cosH) * 180 / .pi
    // minuti UTC dalla mezzanotte UTC del giorno locale
    let utcMidnight = Calendar(identifier: .gregorian).date(from: {
        var c = cal.dateComponents([.year, .month, .day], from: day); c.timeZone = TimeZone(identifier: "UTC"); return c }())!
    return (utcMidnight.addingTimeInterval((720 - 4 * (lon + ha) - eqt) * 60),
            utcMidnight.addingTimeInterval((720 - 4 * (lon - ha) - eqt) * 60))
}

final class PlaceSearch: NSObject, ObservableObject, MKLocalSearchCompleterDelegate {
    @Published var results: [MKLocalSearchCompletion] = []
    @Published var error: String?
    @Published var searching = false     // richiesta partita, risposta non ancora arrivata
    @Published var answered = false      // e' arrivata una risposta (anche vuota) per il testo attuale
    private let completer = MKLocalSearchCompleter()
    private var timeout: DispatchWorkItem?   // senza rete il completamento spesso non risponde affatto
    override init() {
        super.init()
        completer.delegate = self
        completer.resultTypes = .address
    }
    func query(_ text: String) {
        timeout?.cancel(); timeout = nil
        error = nil
        answered = false
        if text.trimmingCharacters(in: .whitespaces).count < 2 { results = []; searching = false; return }
        searching = true
        completer.queryFragment = text
        let w = DispatchWorkItem { [weak self] in
            guard let self, self.searching else { return }
            self.searching = false; self.answered = true; self.results = []
            self.error = L("Nessuna risposta dalla ricerca: controlla la connessione a Internet.")
        }
        timeout = w
        DispatchQueue.main.asyncAfter(deadline: .now() + 8, execute: w)
    }
    func completerDidUpdateResults(_ c: MKLocalSearchCompleter) {
        timeout?.cancel(); timeout = nil
        results = Array(c.results.prefix(8)); searching = false; answered = true; error = nil
    }
    func completer(_ c: MKLocalSearchCompleter, didFailWithError e: Error) {
        timeout?.cancel(); timeout = nil
        results = []; searching = false; answered = true
        error = L("Ricerca non riuscita: %@. Controlla la connessione a Internet.", e.localizedDescription)
    }

    func resolve(_ r: MKLocalSearchCompletion, done: @escaping (String, CLLocationCoordinate2D) -> Void) {
        MKLocalSearch(request: MKLocalSearch.Request(completion: r)).start { resp, err in
            DispatchQueue.main.async {
                if let item = resp?.mapItems.first {
                    let name = [r.title, r.subtitle].filter { !$0.isEmpty }.joined(separator: ", ")
                    done(name, item.placemark.coordinate)
                } else {
                    self.error = err.map { L("Posizione non trovata: %@", $0.localizedDescription) } ?? L("Posizione non trovata")
                }
            }
        }
    }
}

struct LocationPicker: View {
    @ObservedObject var section: JNode
    @StateObject private var search = PlaceSearch()
    @State private var text = ""
    @State private var editing = false

    var lat: Double { Double(section.child("latitudine")?.text ?? "") ?? 0 }
    var lon: Double { Double(section.child("longitudine")?.text ?? "") ?? 0 }
    var place: String { section.child("localita")?.text ?? "" }

    var body: some View {
        Section {
            LabeledContent {
                VStack(alignment: .trailing, spacing: 2) {
                    Text(place.isEmpty ? (lat == 0 && lon == 0 ? L("non impostata") : L("coordinate impostate")) : place)
                    Text(lat == 0 && lon == 0 ? L("senza località il tramonto vale alle 18 e l'alba alle 7")
                         : String(format: "%.2f, %.2f", lat, lon) + (sunLine.isEmpty ? "" : " · " + sunLine))
                        .font(.caption).foregroundStyle(.secondary)
                }
            } label: {
                HStack(spacing: 6) {
                    Text("Località di casa")
                    InfoButton(text: L("Serve per l'ora del tramonto e dell'alba: inizio della serata della simulazione di presenza, \"buio\" per le luci quando c'è un estraneo, programmazioni \"di notte\" e \"di giorno\". Cerca il comune: bastano le coordinate del paese, non serve l'indirizzo."))
                }
            }
            if editing {
                HStack {
                    TextField("Cerca il comune (es. Pavia)", text: $text)
                        .onChange(of: text) { _, v in search.query(v) }
                    if search.searching { ProgressView().controlSize(.small) }
                }
                if !search.results.isEmpty { Text("Scegli il comune:").font(.caption).foregroundStyle(.secondary) }
                // risposta vuota (o nessuna risposta in 8 s: errore in search.error) -> lo si dice
                if search.answered && search.results.isEmpty && search.error == nil {
                    Label("Nessun comune trovato. Controlla il nome o la connessione a Internet.", systemImage: "exclamationmark.triangle.fill")
                        .font(.caption).foregroundStyle(warningColor)
                }
                ForEach(search.results, id: \.self) { r in
                    Button {
                        search.resolve(r) { name, c in
                            setField(section, "localita", name)
                            setField(section, "latitudine", (c.latitude * 100).rounded() / 100)
                            setField(section, "longitudine", (c.longitude * 100).rounded() / 100)
                            section.objectWillChange.send()
                            editing = false; text = ""
                        }
                    } label: {
                        VStack(alignment: .leading) {
                            Text(r.title)
                            if !r.subtitle.isEmpty { Text(r.subtitle).font(.caption).foregroundStyle(.secondary) }
                        }
                    }
                    .buttonStyle(.borderless)
                }
                if let e = search.error {
                    Label(e, systemImage: "exclamationmark.triangle.fill").font(.caption).foregroundStyle(warningColor)
                }
            }
            HStack {
                Button(editing ? L("Chiudi la ricerca") : L("Cambia località…")) { editing.toggle(); text = "" }
                    .buttonStyle(.borderless)
                Spacer()
            }
        }
    }

    var sunLine: String {
        guard let s = sunTimes(Date(), lat: lat, lon: lon) else { return "" }
        let f = DateFormatter(); f.dateFormat = "HH:mm"
        return L("oggi alba %@, tramonto %@", f.string(from: s.rise), f.string(from: s.set))
    }
}

// ---------------------------------------------------------------- programmazione delle sere

/// In quali sere la simulazione (accesa) lavora: ogni sera, alcuni giorni della settimana o periodi (es. vacanze).
/// config: simulazione_presenza.programmazione {modo, giorni, periodi: [{dal, al}]}; presenza.scheduled().
struct PresenceSchedule: View {
    @ObservedObject var section: JNode
    @EnvironmentObject var model: SettingsModel   // localita' di casa (generale) per l'ora del tramonto
    static let days = ["lun", "mar", "mer", "gio", "ven", "sab", "dom"]
    static let dayNames = [L("Lun", contesto: "giorno"), L("Mar", contesto: "giorno"), L("Mer", contesto: "giorno"), L("Gio", contesto: "giorno"),
                           L("Ven", contesto: "giorno"), L("Sab", contesto: "giorno"), L("Dom", contesto: "giorno")]
    static let iso: DateFormatter = { let f = DateFormatter(); f.dateFormat = "yyyy-MM-dd"; f.locale = Locale(identifier: "en_US_POSIX"); return f }()

    var prog: JNode {
        if let p = section.child("programmazione") { return p }
        let p = JNode(key: "programmazione", kind: .object, children: [
            JNode(key: "modo", kind: .string, text: "ogni_giorno"),
            JNode(key: "giorni", kind: .array, children: PresenceSchedule.days.map { JNode(kind: .string, text: $0) }),
            JNode(key: "periodi", kind: .array)])
        DispatchQueue.main.async {
            if section.child("programmazione") == nil {
                let i = (section.children.firstIndex { $0.key == "attiva" } ?? -1) + 1
                section.children.insert(p, at: i); section.objectWillChange.send()
            }
        }
        return p
    }
    var mode: String { section.child("programmazione")?.child("modo")?.text ?? "ogni_giorno" }
    var chosenDays: Set<String> { Set(section.child("programmazione")?.child("giorni")?.children.map(\.text) ?? []) }
    var periods: [JNode] { section.child("programmazione")?.child("periodi")?.children ?? [] }

    func changed() { prog.objectWillChange.send(); section.objectWillChange.send() }

    var body: some View {
        Section {
            Picker("", selection: Binding(get: { mode }, set: { v in setField(prog, "modo", v); changed() })) {
                Text("Ogni sera").tag("ogni_giorno")
                Text("Alcuni giorni").tag("giorni")
                Text("Periodi").tag("periodi")
            }
            .pickerStyle(.segmented).labelsHidden()
            if mode == "giorni" {
                HStack(spacing: 6) {
                    ForEach(Array(PresenceSchedule.days.enumerated()), id: \.offset) { i, d in
                        let on = chosenDays.contains(d)
                        Button(PresenceSchedule.dayNames[i]) { toggle(d) }
                            .buttonStyle(.borderless).font(.callout.weight(on ? .semibold : .regular))
                            .padding(.horizontal, 10).padding(.vertical, 5)
                            .background(on ? Color.accentColor : Color.secondary.opacity(0.15), in: Capsule())
                            .foregroundStyle(on ? Color.white : Color.primary)
                    }
                }
            }
            if mode == "periodi" {
                ForEach(periods) { p in PeriodRow(period: p) { remove(p) } }
                Button { addPeriod() } label: { Label("Aggiungi un periodo", systemImage: "plus.circle") }.buttonStyle(.borderless)
            }
            if !simulationOn || nextDate == nil {
                Label(nextText, systemImage: "exclamationmark.triangle.fill").font(.caption).foregroundStyle(warningColor)
            } else {
                Text(nextText).font(.caption).foregroundStyle(.secondary)
            }
        } header: {
            HStack(spacing: 6) { Text("Quando"); InfoButton(text: helpText("simulazione_presenza", "programmazione")) }
        } footer: {
            Text("Vale solo per le luci della simulazione. Le telecamere hanno i loro giorni in «Programmazioni».")
                .font(.caption).foregroundStyle(.secondary)
        }
    }

    func toggle(_ d: String) {
        var s = chosenDays
        if s.contains(d) { s.remove(d) } else { s.insert(d) }
        let list = prog.child("giorni") ?? { let n = JNode(key: "giorni", kind: .array); prog.children.append(n); return n }()
        list.children = PresenceSchedule.days.filter { s.contains($0) }.map { JNode(kind: .string, text: $0) }
        changed()
    }

    func addPeriod() {
        let list = prog.child("periodi") ?? { let n = JNode(key: "periodi", kind: .array); prog.children.append(n); return n }()
        let start = Date(), end = Calendar.current.date(byAdding: .day, value: 7, to: start)!
        list.children.append(JNode(kind: .object, children: [
            JNode(key: "dal", kind: .string, text: PresenceSchedule.iso.string(from: start)),
            JNode(key: "al", kind: .string, text: PresenceSchedule.iso.string(from: end))]))
        changed()
    }

    func remove(_ p: JNode) { prog.child("periodi")?.children.removeAll { $0.id == p.id }; changed() }

    /// Stessa regola di presenza.scheduled(): prossima sera programmata da oggi (o da `from` giorni dopo).
    var nextDate: Date? { nextScheduled(from: 0) }
    func nextScheduled(from first: Int) -> Date? {
        let cal = Calendar.current
        let today = cal.startOfDay(for: Date())
        for i in first..<400 {
            let d = cal.date(byAdding: .day, value: i, to: today)!
            switch mode {
            case "giorni":
                let wd = (cal.component(.weekday, from: d) + 5) % 7   // lun = 0
                if chosenDays.contains(PresenceSchedule.days[wd]) { return d }
            case "periodi":
                let s = PresenceSchedule.iso.string(from: d)
                if periods.contains(where: { ($0.child("dal")?.text ?? "") <= s && s <= ($0.child("al")?.text ?? "") }) { return d }
            default: return d
            }
        }
        return nil
    }
    var simulationOn: Bool { section.child("attiva")?.flag ?? false }
    var nextText: String {
        // spenta: nessuna promessa di «oggi» (presenza.py lavora solo con «attiva»)
        if !simulationOn { return L("Simulazione spenta: nessuna sera simulata finché non la accendi.") }
        guard var d = nextDate else { return L("Nessuna sera programmata: la simulazione non partirà.") }
        let cal = Calendar.current
        // serata di oggi gia' finita: la prossima e' quella programmata da domani
        if cal.isDateInToday(d), let w = eveningWindow(d), w.end < Date() {
            guard let n = nextScheduled(from: 1) else { return L("Serata di oggi finita; nessun'altra sera programmata.") }
            d = n
        }
        let day: String
        if cal.isDateInToday(d) { day = L("oggi") }
        else if cal.isDateInTomorrow(d) { day = L("domani") }
        else { let f = DateFormatter(); f.locale = itLocale; f.dateFormat = "EEEE d MMMM"; day = f.string(from: d) }
        return eveningHours(d).map { L("Prossima sera simulata: %@, %@.", day, $0) } ?? L("Prossima sera simulata: %@.", day)
    }

    /// «dalle 17:05 alle 23:30 circa»: stessa regola di presenza.evening_window senza la variazione casuale (da qui
    /// «circa»): tramonto del giorno + minuti_dopo_tramonto (senza localita' le 18:00) oppure l'ora fissa.
    /// Coordinate come presenza.home: generali, ripiego sul vecchio posto nella sezione.
    func eveningHours(_ day: Date) -> String? {
        guard let w = eveningWindow(day) else { return nil }
        let fmt = DateFormatter(); fmt.dateFormat = "HH:mm"; fmt.locale = Locale(identifier: "en_US_POSIX")
        return L("dalle %@ alle %@ circa", fmt.string(from: w.start), fmt.string(from: w.end))
    }

    /// Finestra della serata (inizio, fine) come presenza.evening_window senza variazione casuale: fine dopo
    /// mezzanotte se viene prima dell'inizio meno 2 ore, almeno 30 minuti dopo l'inizio.
    func eveningWindow(_ day: Date) -> (start: Date, end: Date)? {
        let fmt = DateFormatter(); fmt.dateFormat = "HH:mm"; fmt.locale = Locale(identifier: "en_US_POSIX")
        let cal = Calendar.current
        func at(_ hm: String) -> Date? {
            guard let t = fmt.date(from: hm.trimmingCharacters(in: .whitespaces)) else { return nil }
            let c = cal.dateComponents([.hour, .minute], from: t)
            return cal.date(bySettingHour: c.hour ?? 0, minute: c.minute ?? 0, second: 0, of: day)
        }
        let start: Date?
        let begin = section.child("inizio")?.text ?? "tramonto"
        if begin.trimmingCharacters(in: .whitespaces).lowercased() == "tramonto" {
            var lat = Double(model.root.child("latitudine")?.text ?? "") ?? 0, lon = Double(model.root.child("longitudine")?.text ?? "") ?? 0
            if lat == 0 && lon == 0 {
                lat = Double(section.child("latitudine")?.text ?? "") ?? 0; lon = Double(section.child("longitudine")?.text ?? "") ?? 0
            }
            let minutes = Double(section.child("minuti_dopo_tramonto")?.text ?? "15") ?? 15
            start = (sunTimes(day, lat: lat, lon: lon)?.set ?? at("18:00")).map { $0.addingTimeInterval(minutes * 60) }
        } else {
            start = at(begin)
        }
        guard let s = start, var e = at(section.child("fine")?.text ?? "23:30") else { return nil }
        if e <= s.addingTimeInterval(-2 * 3600) { e = cal.date(byAdding: .day, value: 1, to: e) ?? e }   // dopo mezzanotte
        return (s, max(e, s.addingTimeInterval(30 * 60)))
    }
}

struct PeriodRow: View {
    @ObservedObject var period: JNode
    let onDelete: () -> Void
    func date(_ k: String) -> Binding<Date> {
        Binding(get: { PresenceSchedule.iso.date(from: period.child(k)?.text ?? "") ?? Date() },
                set: { v in
                    setField(period, k, PresenceSchedule.iso.string(from: v))
                    // la fine non puo' venire prima dell'inizio
                    if let a = period.child("dal")?.text, let b = period.child("al")?.text, b < a {
                        setField(period, k == "dal" ? "al" : "dal", PresenceSchedule.iso.string(from: v))
                    }
                    period.objectWillChange.send()
                })
    }
    var body: some View {
        HStack {
            DatePicker("Dal", selection: date("dal"), displayedComponents: .date)
            DatePicker("al", selection: date("al"), displayedComponents: .date)
            Spacer()
            Button { onDelete() } label: { Image(systemName: "minus.circle") }.buttonStyle(.borderless).help("Togli il periodo").accessibilityLabel("Togli il periodo")
        }
        .environment(\.locale, itLocale)
    }
}


/// In «Simulazione presenza»: la localita' di casa ora e' in Generale.
struct HomeLocationNote: View {
    @EnvironmentObject var model: SettingsModel
    var body: some View {
        Section {
            HStack {
                // stessa regola di LocationPicker (Generale): nome del comune, altrimenti le sole coordinate
                let place = model.root.child("localita")?.text ?? ""
                let lat = Double(model.root.child("latitudine")?.text ?? "") ?? 0
                let lon = Double(model.root.child("longitudine")?.text ?? "") ?? 0
                if !place.isEmpty {
                    Text(L("Località di casa: %@", place)).foregroundStyle(.secondary)
                } else if lat != 0 || lon != 0 {
                    Text("Località di casa: coordinate impostate").foregroundStyle(.secondary)
                } else {
                    Label("Località di casa non impostata: il tramonto vale alle 18.", systemImage: "exclamationmark.triangle.fill")
                        .foregroundStyle(warningColor)
                }
                Spacer()
                Button("Cambia in Generale…") { model.selection = "generale" }.buttonStyle(.borderless)
            }
        } footer: {
            Text("Serve per l'ora del tramonto: è un'impostazione generale, usata anche dalle programmazioni.").font(.caption).foregroundStyle(.secondary)
        }
    }
}
