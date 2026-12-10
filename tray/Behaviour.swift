import AppKit
import SwiftUI

// Analisi comportamentale (2/12, docs/COMPORTAMENTI.md): due schede della finestra «Analisi forense».
//  - «Da archiviare»: le analisi eseguite e non archiviate, una per giornata, con i comportamenti nel loro contesto
//    (fuori dal solito, nuovi, gia' visti, come al solito), le prove proposte con «Tieni come prova» e «Archivia».
//  - «Quadro»: abitudini e ricorrenze di persone e veicoli su tutto lo storico, con le prove tenute.
// Dati da comportamenti.py (--stato, --analisi, --quadro, --archivia, --togli-prova).

func behaviourDay(_ g: String?, long: Bool = true) -> String {
    guard let g else { return "" }
    let f = DateFormatter(); f.dateFormat = "yyyy-MM-dd"
    guard let d = f.date(from: g) else { return g }
    let o = DateFormatter(); o.locale = Locale(identifier: currentInterfaceLanguage == "it" ? "it_IT" : "en_GB")
    o.dateFormat = long ? "EEEE d MMMM" : "d MMM"
    return o.string(from: d)
}

/// Nome del comportamento nella lingua dell'app, dal codice (comportamenti.TYPE_TITLE); un codice sconosciuto resta
/// il titolo dato dallo script.
func behaviourTypeTitle(_ o: [String: Any]) -> String {
    let titles = ["entra": L("entra nella proprietà"), "esce": L("esce dalla proprietà"), "passa": L("passa"),
                  "si_ferma": L("si ferma"), "arriva": L("arriva"), "riparte": L("riparte"),
                  "passa_veicolo": L("passa")]
    return (o["tipo"] as? String).flatMap { titles[$0] } ?? (o["titolo_tipo"] as? String ?? "")
}

func behaviourTime(_ s: String?) -> String {
    guard let s, s.count >= 16 else { return "" }
    return String(s.dropFirst(11).prefix(5))
}

func behaviourDuration(_ s: Double) -> String {
    if s < 60 { return "\(Int(s)) s" }
    let m = Int(s / 60)
    return m < 60 ? "\(m) min" : "\(m / 60) h \(m % 60) min"
}

/// Stato comune alle due schede: giornate in attesa di classificazioni, analisi da archiviare.
struct BehaviourStatusBox: View {
    let st: [String: Any]
    var body: some View {
        let waiting = st["in_attesa"] as? [[String: Any]] ?? []
        VStack(alignment: .leading, spacing: 8) {
            if let last = st["ultima_analizzata"] as? String {
                Text("Ultima giornata analizzata: \(behaviourDay(last)).").font(.callout).foregroundStyle(.secondary)
            } else if st["prima_giornata"] as? String != nil {
                Text("Nessuna giornata ancora analizzata.").font(.callout).foregroundStyle(.secondary)
            }
            ForEach(Array(waiting.enumerated()), id: \.offset) { _, w in
                let cls = w["classificazioni"] as? [[String: Any]] ?? []
                VStack(alignment: .leading, spacing: 6) {
                    if !cls.isEmpty {
                        Label(L("Analisi di %@ in attesa: %@", behaviourDay(w["giornata"] as? String),
                                cls.count == 1 ? L("serve 1 classificazione") : L("servono %lld classificazioni", cls.count)),
                              systemImage: "hourglass").font(.callout.weight(.semibold)).foregroundStyle(warningColor)
                        Text("Parte da sola appena gli eventi con persone e veicoli di quella giornata sono classificati.")
                            .font(.caption).foregroundStyle(.secondary)
                        ForEach(Array(cls.prefix(12).enumerated()), id: \.offset) { _, x in
                            HStack(spacing: 8) {
                                Text("\(behaviourTime(x["inizio"] as? String)) · \(x["camera"] as? String ?? "") · \((x["specie"] as? String) == "veicolo" ? L("veicolo") : L("persona"))")
                                    .font(.caption.monospacedDigit())
                                Button("Classifica…") { if let e = x["evento"] as? String { openForensicForEvent(named: e) } }
                                    .controlSize(.mini)
                            }
                        }
                        if cls.count > 12 { Text("…e altre \(cls.count - 12) in «Da classificare».").font(.caption).foregroundStyle(.secondary) }
                    } else if (w["motivo"] as? String) == "archivio" {
                        Label("Analisi di \(behaviourDay(w["giornata"] as? String)) in attesa: l'archivio sta ancora preparando la giornata (analisi del mattino, separazione delle figure).",
                              systemImage: "clock").font(.callout).foregroundStyle(.secondary)
                    } else {
                        Label("Analisi di \(behaviourDay(w["giornata"] as? String)) pronta: parte entro un paio di minuti.",
                              systemImage: "clock").font(.callout).foregroundStyle(.secondary)
                    }
                }
                .padding(10).frame(maxWidth: .infinity, alignment: .leading)
                .background(RoundedRectangle(cornerRadius: 8).fill(warningColor.opacity(0.08)))
            }
        }
    }
}

// ---------------------------------------------------------------- Da archiviare

final class BehaviourArchiveModel: ObservableObject {
    @Published var st: [String: Any] = [:]
    @Published var day: String?
    @Published var view: [String: Any] = [:]
    @Published var keep: [String: Set<String>] = [:]      // giornata -> prove scelte
    @Published var loading = false
    @Published var busy = false
    @Published var error: String?
    @Published var notice: String?

    var days: [[String: Any]] { st["da_archiviare"] as? [[String: Any]] ?? [] }

    func load() {
        loading = true
        runAppScript("comportamenti.py", ["--stato"], timeout: 120) { [weak self] o in
            guard let self else { return }
            self.loading = false
            guard let d = o as? [String: Any], d["errore"] == nil else {
                self.error = L("Non riesco a leggere le analisi.") + (scriptErrorText("comportamenti.py").map { " \($0)" } ?? "")
                return
            }
            self.error = nil
            self.st = d
            let ds = self.days.compactMap { $0["giornata"] as? String }
            if self.day == nil || !ds.contains(self.day!) { self.day = ds.last }   // la piu' vecchia per prima
            if let g = self.day { self.open(g) } else { self.view = [:] }
        }
    }

    func open(_ g: String) {
        day = g
        runAppScript("comportamenti.py", ["--analisi", g], timeout: 120) { [weak self] o in
            guard let self, self.day == g else { return }
            self.view = o as? [String: Any] ?? [:]
        }
    }

    func archive(_ g: String) {
        busy = true
        let ids = Array(keep[g] ?? [])
        runAppScriptInput("comportamenti.py", ["--archivia", g], input: ["tieni": ids], timeout: 900) { [weak self] o in
            guard let self else { return }
            self.busy = false
            if let e = o?["errore"] as? String { self.error = e; return }
            guard o != nil else { self.error = L("Archiviazione non riuscita.") + (scriptErrorText("comportamenti.py").map { " \($0)" } ?? ""); return }
            let n = (o?["tenute"] as? NSNumber)?.intValue ?? 0
            self.notice = L("Analisi di %@ archiviata: %@. Gli altri file tornano alla rotazione; i comportamenti restano nel Quadro.",
                            behaviourDay(g), n == 1 ? L("1 prova tenuta") : L("%lld prove tenute", n))
            self.keep[g] = nil
            self.day = nil
            self.load()
        }
    }
}

struct BehaviourArchiveView: View {
    @StateObject private var model = BehaviourArchiveModel()
    @State private var confirm = false
    @State private var showDaily = false

    var obs: [[String: Any]] { model.view["osservazioni"] as? [[String: Any]] ?? [] }
    var proofs: [[String: Any]] { model.view["prove"] as? [[String: Any]] ?? [] }

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            ScrollView {
                VStack(alignment: .leading, spacing: 14) {
                    HStack {
                        Text("Da archiviare").font(.title2.weight(.semibold))
                        Spacer()
                        if model.loading || model.busy { ProgressView().controlSize(.small) }
                        Button { model.load() } label: { Label("Aggiorna", systemImage: "arrow.clockwise") }.disabled(model.loading)
                    }
                    Text("Ogni giornata, quando i suoi eventi con persone e veicoli sono classificati, viene analizzata da sola: comportamenti, abitudini e confronti con lo storico. Scegli le prove da tenere e archivia: si tengono solo le prove scelte, i comportamenti restano tutti per le analisi successive.")
                        .font(.callout).foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true)
                    if let e = model.error {
                        Label(e, systemImage: "exclamationmark.triangle.fill").font(.callout).foregroundStyle(warningColor)
                    }
                    if let n = model.notice {
                        Label(n, systemImage: "checkmark.circle.fill").font(.callout).foregroundStyle(.green)
                    }
                    BehaviourStatusBox(st: model.st)
                    if model.days.isEmpty && !model.loading {
                        Label("Nessuna analisi da archiviare.", systemImage: "tray").foregroundStyle(.secondary)
                    }
                    if !model.days.isEmpty {
                        Picker("Giornata", selection: Binding(get: { model.day ?? "" }, set: { model.open($0) })) {
                            ForEach(Array(model.days.reversed().enumerated()), id: \.offset) { _, d in
                                let g = d["giornata"] as? String ?? ""
                                Text(L("%@ · %lld comportamenti", behaviourDay(g), (d["osservazioni"] as? NSNumber)?.intValue ?? 0)).tag(g)
                            }
                        }
                        .frame(maxWidth: 420)
                        if let g = model.day, model.view["giornata"] as? String == g { dayBody(g) }
                    }
                }
                .padding(16)
            }
            if let g = model.day, !model.days.isEmpty, model.view["giornata"] as? String == g {
                Divider()
                HStack {
                    let k = model.keep[g]?.count ?? 0
                    Text(k == 0 ? L("Nessuna prova scelta: archiviando non si tiene nessun filmato.") : (k == 1 ? L("1 prova da tenere") : L("%lld prove da tenere", k)))
                        .font(.callout).foregroundStyle(.secondary)
                    Spacer()
                    Button("Archivia…") { confirm = true }.buttonStyle(.borderedProminent).disabled(model.busy)
                }
                .padding(.horizontal, 16).padding(.vertical, 10)
                .confirmationDialog("Archiviare l'analisi di \(behaviourDay(g))?", isPresented: $confirm, titleVisibility: .visible) {
                    Button("Archivia") { model.archive(g) }
                    Button("Annulla", role: .cancel) {}
                } message: {
                    let k = model.keep[g]?.count ?? 0
                    let others = max(0, proofs.filter { ($0["scelta"] as? String) == "proposta" }.count - k)
                    Text(L("%@ nell'archivio permanente. ", k == 0 ? L("Nessuna prova viene tenuta") : k == 1 ? L("1 prova viene copiata") : L("%lld prove vengono copiate", k))
                         + (others > 0 ? L("Le altre %lld non servono più e la rotazione delle registrazioni le cancella. ", others) : "")
                         + L("I comportamenti della giornata restano tutti nel Quadro e nelle analisi successive. Non si può annullare."))
                }
            }
        }
        .onAppear { model.load() }
    }

    @ViewBuilder func dayBody(_ g: String) -> some View {
        let groups: [(String, String, Color)] = [("fuori_abitudine", L("Fuori dal solito"), warningColor),
                                                  ("nuovo", L("Nuovi"), .blue), ("gia_visto", L("Già visti"), .secondary),
                                                  ("abitudine", L("Come al solito"), .green)]
        Text(L("Eseguita %@ · %@", elementTime(model.view["eseguita_il"] as? String), obs.count == 1 ? L("1 comportamento") : L("%lld comportamenti", obs.count)))
            .font(.caption).foregroundStyle(.secondary)
        if obs.isEmpty {
            Text("Nessun comportamento di persone o veicoli in questa giornata.").foregroundStyle(.secondary)
        }
        ForEach(groups, id: \.0) { key, title, tint in
            let rows = obs.filter { (($0["contesto"] as? [String: Any])?["esito"] as? String) == key }
            if !rows.isEmpty {
                let content = VStack(alignment: .leading, spacing: 6) {
                    ForEach(Array(rows.enumerated()), id: \.offset) { _, o in obsRow(o, g) }
                }
                if key == "abitudine" {
                    DisclosureGroup(L("%@ (%lld)", title, rows.count)) { content }.font(.headline)
                } else {
                    VStack(alignment: .leading, spacing: 6) {
                        Text(L("%@ (%lld)", title, rows.count)).font(.headline).foregroundStyle(tint)
                        content
                    }
                }
            }
        }
        DisclosureGroup("Resoconto della giornata (copertura, linea del tempo, allarmi, cosa ha fatto il sistema)", isExpanded: $showDaily) {
            if showDaily { DailyReportView(fixedDay: g, embedded: true).frame(minHeight: 500) }
        }
        .font(.headline)
    }

    func extraText(_ o: [String: Any]) -> String {
        var x: [String] = [(o["telecamere"] as? [String])?.joined(separator: " " + L("e") + " ") ?? o["camera"] as? String ?? ""]
        if let d = (o["durata_s"] as? NSNumber)?.doubleValue, d >= 5 { x.append(L("in vista %@", behaviourDuration(d))) }
        if let m = (o["permanenza_min"] as? NSNumber)?.doubleValue { x.append(L("permanenza %@", behaviourDuration(m * 60))) }
        return x.joined(separator: " · ")
    }

    func proofFor(_ o: [String: Any]) -> [String: Any]? {
        let id = o["id"] as? String ?? ""
        return proofs.first { ($0["osservazioni"] as? [String] ?? []).contains(id) }
    }

    @ViewBuilder func obsRow(_ o: [String: Any], _ g: String) -> some View {
        let chi = o["chi"] as? [String: Any] ?? [:]
        let ctx = o["contesto"] as? [String: Any] ?? [:]
        let p = proofFor(o)
        HStack(alignment: .top, spacing: 10) {
            VStack(alignment: .leading, spacing: 3) {
                HStack(spacing: 6) {
                    Text(chi["titolo"] as? String ?? "").font(.callout.weight(.semibold))
                    Text(behaviourTypeTitle(o)).font(.callout)
                    Text("alle \(behaviourTime(o["inizio"] as? String))").font(.callout.monospacedDigit())
                    if (o["notte"] as? NSNumber)?.boolValue == true {
                        Text("notte fonda").font(.caption2.weight(.semibold)).foregroundStyle(.white)
                            .padding(.horizontal, 5).padding(.vertical, 1).background(Color.indigo, in: Capsule())
                    }
                }
                Text(extraText(o)).font(.caption).foregroundStyle(.secondary)
                Text(ctx["testo"] as? String ?? "").font(.caption).fixedSize(horizontal: false, vertical: true)
                let kept = o["prove_tenute"] as? [[String: Any]] ?? []
                if !kept.isEmpty { BehaviourProofsButton(title: chi["titolo"] as? String ?? "", proofs: kept) }
            }
            Spacer(minLength: 8)
            if let p, let pid = p["id"] as? String {
                VStack(alignment: .trailing, spacing: 4) {
                    let foto = p["foto"] as? String
                    ElementImage(path: foto, maxPixel: 300).frame(width: 150, height: 85)
                        .clipShape(RoundedRectangle(cornerRadius: 5))
                        .onTapGesture(count: 2) { if let s = p["sorgente"] as? String { NSWorkspace.shared.open(URL(fileURLWithPath: s)) } }
                    if (p["disponibile"] as? Bool) == true {
                        Toggle("Tieni come prova (filmato e foto)", isOn: Binding(get: { model.keep[g]?.contains(pid) ?? false },
                                                                 set: { on in
                                                                     var s = model.keep[g] ?? []
                                                                     if on { s.insert(pid) } else { s.remove(pid) }
                                                                     model.keep[g] = s }))
                            .toggleStyle(.checkbox).font(.caption)
                            .help("Archiviando, copia nell'archivio permanente lo spezzone video dell'evento (anche quello dell'obiettivo di dettaglio, se c'è) e la foto: restano consultabili dal Quadro e si possono consegnare")
                        Button("Guarda") { if let s = p["sorgente"] as? String { NSWorkspace.shared.open(URL(fileURLWithPath: s)) } }
                            .controlSize(.mini)
                    } else {
                        Text("file non più disponibile").font(.caption2).foregroundStyle(.secondary)
                    }
                }
            }
        }
        .padding(8)
        .background(RoundedRectangle(cornerRadius: 8).fill(Color.secondary.opacity(0.06)))
    }
}

/// «Visualizza prove (N)»: le prove tenute di un'identita'.
struct BehaviourProofsButton: View {
    let title: String
    let proofs: [[String: Any]]
    var onRemoved: (() -> Void)? = nil
    @State private var open = false
    var body: some View {
        Button("Visualizza prove (\(proofs.count))") { open = true }
            .controlSize(.small)
            .sheet(isPresented: $open) { BehaviourProofsSheet(title: title, proofs: proofs, onRemoved: onRemoved) }
    }
}

struct BehaviourProofsSheet: View {
    let title: String
    @State var proofs: [[String: Any]]
    var onRemoved: (() -> Void)?
    @State private var removing: String?
    @Environment(\.dismiss) private var dismiss

    init(title: String, proofs: [[String: Any]], onRemoved: (() -> Void)?) {
        self.title = title; _proofs = State(initialValue: proofs); self.onRemoved = onRemoved
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            Text("Prove tenute · \(title)").font(.title3.weight(.semibold))
            ScrollView {
                LazyVGrid(columns: [GridItem(.adaptive(minimum: 220), spacing: 10)], spacing: 10) {
                    ForEach(Array(proofs.enumerated()), id: \.offset) { _, p in
                        VStack(alignment: .leading, spacing: 4) {
                            ElementImage(path: p["foto"] as? String ?? p["file"] as? String, maxPixel: 500)
                                .frame(height: 124).frame(maxWidth: .infinity).clipShape(RoundedRectangle(cornerRadius: 6))
                            Text(behaviourDay(p["giornata"] as? String)).font(.caption)
                            HStack {
                                Button("Guarda") { if let f = p["file"] as? String { NSWorkspace.shared.open(URL(fileURLWithPath: f)) } }
                                    .controlSize(.small)
                                if let f = p["file"] as? String {
                                    let det = URL(fileURLWithPath: f).deletingPathExtension().path + "_dettaglio.mp4"
                                    if FileManager.default.fileExists(atPath: det) {
                                        Button("Dettaglio") { NSWorkspace.shared.open(URL(fileURLWithPath: det)) }.controlSize(.small)
                                    }
                                    Button("Mostra nel Finder") {
                                        let urls = [f, p["foto"] as? String, FileManager.default.fileExists(atPath: det) ? det : nil]
                                            .compactMap { $0 }.map { URL(fileURLWithPath: $0) }
                                        NSWorkspace.shared.activateFileViewerSelecting(urls)
                                    }
                                    .controlSize(.small)
                                    .help("Apre la cartella con filmato, foto e dettaglio selezionati, da copiare o consegnare")
                                }
                                Spacer()
                                Button("Togli…", role: .destructive) { removing = p["id"] as? String }.controlSize(.small)
                            }
                        }
                    }
                }
            }
            .frame(minHeight: 260, maxHeight: 520)
            HStack { Spacer(); Button("Chiudi") { dismiss() }.keyboardShortcut(.cancelAction) }
        }
        .padding(20).frame(width: 720)
        .confirmationDialog("Togliere questa prova?", isPresented: Binding(get: { removing != nil }, set: { if !$0 { removing = nil } }),
                            titleVisibility: .visible) {
            Button("Togli la prova", role: .destructive) {
                guard let id = removing else { return }
                runAppScript("comportamenti.py", ["--togli-prova", id]) { o in
                    if (o as? [String: Any])?["errore"] == nil {
                        proofs.removeAll { ($0["id"] as? String) == id }
                        onRemoved?()
                    }
                }
                removing = nil
            }
            Button("Annulla", role: .cancel) { removing = nil }
        } message: { Text("Il filmato e la foto vengono cancellati. Il comportamento resta nello storico. Non si può annullare.") }
    }
}

// ---------------------------------------------------------------- Quadro

final class BehaviourOverviewModel: ObservableObject {
    @Published var st: [String: Any] = [:]
    @Published var data: [String: Any] = [:]
    @Published var loading = false
    @Published var error: String?

    func load() {
        loading = true
        runAppScript("comportamenti.py", ["--stato"], timeout: 120) { [weak self] o in self?.st = o as? [String: Any] ?? [:] }
        runAppScript("comportamenti.py", ["--quadro"], timeout: 180) { [weak self] o in
            guard let self else { return }
            self.loading = false
            guard let d = o as? [String: Any], d["errore"] == nil else {
                self.error = L("Non riesco a leggere il quadro.") + (scriptErrorText("comportamenti.py").map { " \($0)" } ?? "")
                return
            }
            self.error = nil
            self.data = d
        }
    }
}

struct BehaviourOverviewView: View {
    @StateObject private var model = BehaviourOverviewModel()
    @State private var kind = "tutti"
    @State private var search = ""
    @State private var onlyHabits = false

    var items: [[String: Any]] {
        (model.data["identita"] as? [[String: Any]] ?? []).filter { e in
            let chi = e["chi"] as? [String: Any] ?? [:]
            if kind == "persone" && (chi["specie"] as? String) != "persona" { return false }
            if kind == "veicoli" && (chi["specie"] as? String) != "veicolo" { return false }
            if kind == "sconosciuti" && (chi["gruppo"] as? String) != "sconosciuti" { return false }
            if onlyHabits && (e["abitudini"] as? [Any] ?? []).isEmpty { return false }
            if !search.isEmpty && !((chi["titolo"] as? String ?? "").localizedCaseInsensitiveContains(search)) { return false }
            return true
        }
    }

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 14) {
                HStack {
                    Text("Quadro").font(.title2.weight(.semibold))
                    Spacer()
                    if model.loading { ProgressView().controlSize(.small) }
                    Button { model.load() } label: { Label("Aggiorna", systemImage: "arrow.clockwise") }.disabled(model.loading)
                }
                Text("Cosa fanno di solito persone e veicoli, su tutte le giornate analizzate (\((model.data["osservazioni"] as? NSNumber)?.intValue ?? 0) comportamenti). Un'abitudine nasce da almeno 3 volte in 3 giornate diverse; la fascia oraria si stringe con i dati. «Visualizza prove» c'è solo dove hai tenuto delle prove.")
                    .font(.callout).foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true)
                if let e = model.error { Label(e, systemImage: "exclamationmark.triangle.fill").foregroundStyle(warningColor) }
                BehaviourStatusBox(st: model.st)
                HStack(spacing: 12) {
                    Picker("", selection: $kind) {
                        Text("Tutti").tag("tutti"); Text("Persone").tag("persone"); Text("Veicoli").tag("veicoli")
                        Text("Sconosciuti").tag("sconosciuti")
                    }
                    .pickerStyle(.segmented).labelsHidden().frame(maxWidth: 420)
                    Toggle("Solo con abitudini", isOn: $onlyHabits).toggleStyle(.checkbox)
                    TextField("Cerca per nome", text: $search).textFieldStyle(.roundedBorder).frame(maxWidth: 220)
                }
                if items.isEmpty && !model.loading {
                    Text("Niente da mostrare.").foregroundStyle(.secondary)
                }
                LazyVStack(alignment: .leading, spacing: 10) {
                    ForEach(Array(items.enumerated()), id: \.offset) { _, e in card(e) }
                }
            }
            .padding(16)
        }
        .onAppear { model.load() }
    }

    @ViewBuilder func card(_ e: [String: Any]) -> some View {
        let chi = e["chi"] as? [String: Any] ?? [:]
        let hab = e["abitudini"] as? [[String: Any]] ?? []
        let rec = e["ricorrenze"] as? [[String: Any]] ?? []
        let proofs = e["prove"] as? [[String: Any]] ?? []
        VStack(alignment: .leading, spacing: 6) {
            HStack(spacing: 8) {
                Image(systemName: (chi["specie"] as? String) == "veicolo" ? "car.fill" : "person.fill").foregroundStyle(.secondary)
                Text(chi["titolo"] as? String ?? "").font(.headline)
                if let g = chi["gruppo"] as? String {
                    Text(groupTitle(g, vehicle: (chi["specie"] as? String) == "veicolo")).font(.caption)
                        .padding(.horizontal, 6).padding(.vertical, 1).background(Color.secondary.opacity(0.15), in: Capsule())
                }
                Spacer()
                Text(L("%lld volte · ultima %@", (e["volte"] as? NSNumber)?.intValue ?? 0, behaviourDay(e["ultima"] as? String, long: false)))
                    .font(.caption).foregroundStyle(.secondary)
                if (chi["radice"] as? String)?.hasPrefix("A-") == true || chi["identita"] as? Bool == true {
                    Button("Apri la scheda") {
                        if let r = chi["radice"] as? String, let f = (NSApp.delegate as? App)?.forensic.model {
                            openForensicIdentity(f, radice: r, gruppo: chi["gruppo"] as? String, specie: chi["specie"] as? String)
                        }
                    }
                    .controlSize(.small)
                }
            }
            if let p = e["permanenza"] as? [String: Any], let med = (p["mediana_min"] as? NSNumber)?.doubleValue {
                Text(L("Permanenza: di solito %@ (%lld volte, da %@ a %@)", behaviourDuration(med * 60), (p["volte"] as? NSNumber)?.intValue ?? 0,
                       behaviourDuration(((p["da_min"] as? NSNumber)?.doubleValue ?? 0) * 60), behaviourDuration(((p["a_min"] as? NSNumber)?.doubleValue ?? 0) * 60)))
                    .font(.callout)
            }
            ForEach(Array(hab.enumerated()), id: \.offset) { _, h in
                HStack(spacing: 6) {
                    Image(systemName: (h["interrotta"] as? Bool) == true ? "pause.circle" : "repeat").foregroundStyle((h["interrotta"] as? Bool) == true ? Color.secondary : Color.green)
                    Text("\(behaviourTypeTitle(h)): \(h["testo"] as? String ?? "")\((h["interrotta"] as? Bool) == true ? " · " + L("non succede da più di 14 giorni") : "")")
                        .font(.callout).fixedSize(horizontal: false, vertical: true)
                }
            }
            if !rec.isEmpty {
                DisclosureGroup("Altre volte, non ancora abitudine (\(rec.count))") {
                    ForEach(Array(rec.enumerated()), id: \.offset) { _, h in
                        let gs = (h["giornate"] as? [String] ?? []).map { behaviourDay($0, long: false) }.joined(separator: ", ")
                        Text(L("%@ verso le %@ · %@", behaviourTypeTitle(h), (h["fascia"] as? [String])?.first ?? "", gs))
                            .font(.caption).frame(maxWidth: .infinity, alignment: .leading)
                    }
                }
                .font(.caption)
            }
            if !proofs.isEmpty {
                BehaviourProofsButton(title: chi["titolo"] as? String ?? "", proofs: proofs, onRemoved: { model.load() })
            }
        }
        .padding(10)
        .background(RoundedRectangle(cornerRadius: 8).fill(Color.secondary.opacity(0.06)))
    }
}
