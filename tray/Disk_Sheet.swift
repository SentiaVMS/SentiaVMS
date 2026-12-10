import SwiftUI

// Foglio «Libera spazio»: sposta nel Cestino quello che si sceglie (mai definitivo, mai la cartella CODE).
// File di oggi (aperti dal servizio): si ferma la sorveglianza, si spostano per primi, si riavvia subito.

enum DiscoPeriod: Int, CaseIterable, Identifiable { case exceptToday, keep7, keep30, single, everything
    var id: Int { rawValue }
    var title: String { [L("Tutto tranne oggi"), L("Tutto tranne gli ultimi 7 giorni"), L("Tutto tranne gli ultimi 30 giorni"), L("Un solo giorno"), L("Tutto, anche oggi")][rawValue] }
    var phrase: String { [L("tutto tranne oggi"), L("tutto tranne gli ultimi 7 giorni"), L("tutto tranne gli ultimi 30 giorni"), L("un solo giorno"), L("tutto, anche oggi")][rawValue] }
}

struct DiscoSelection: Identifiable {
    let id = UUID()
    var kinds: Set<DiscoKind> = Set(DiscoKind.allCases)   // tutto: lo usa la prova da riga di comando
    /// Preselezione dei fogli aperti dalla pagina: solo i tipi che si cancellano gia' da soli; clip e screenshot,
    /// salvati a mano, si spuntano a mano (cambia solo cio' che e' spuntato all'apertura, non cosa si puo' spostare).
    static let rotating = Set(DiscoKind.allCases.filter(\.rotates))
    var cams: Set<String> = []                 // vuoto = tutte
    var period: DiscoPeriod = .exceptToday
    var day: Date? = nil

    func matches(_ s: DiscoScan) -> [DiscoEntry] {
        let cal = Calendar.current
        func keep(_ n: Int) -> Date { cal.date(byAdding: .day, value: -(n - 1), to: s.today)! }
        return s.entries.filter { e in
            guard kinds.contains(e.kind), cams.isEmpty || cams.contains(e.cam) else { return false }
            switch period {
            case .exceptToday: return e.day < s.today
            case .keep7: return e.day < keep(7)
            case .keep30: return e.day < keep(30)
            case .single: return e.day == cal.startOfDay(for: day ?? s.today)
            case .everything: return true
            }
        }
    }
    /// I file di oggi di registrazione continua ed eventi sono aperti dal servizio.
    func touchesToday(_ s: DiscoScan) -> Bool { matches(s).contains { $0.day == s.today && $0.kind.rotates } }
}

enum DiscoPhase: Equatable { case choose, working(Int, Int, String), done(Int, Int64, [String]) }

struct DiscoCleanSheet: View {
    @ObservedObject var store: DiscoStore
    @State var selection: DiscoSelection
    @State var phase: DiscoPhase = .choose
    @State private var confirm = false
    @State private var held = 0              // file trattenuti fra quelli scelti (comportamenti.py --conta-trattenuti)
    @State private var checking = false
    var svcRunning = serviceRunning()
    @State private var stopFlag = StopFlag()
    @Environment(\.dismiss) private var dismiss

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            switch phase {
            case .choose: choose
            case .working(let n, let total, let step): working(n, total, step)
            case .done(let n, let bytes, let failed): done(n, bytes, failed)
            }
        }
        .frame(width: 520)
    }

    // --- scelta
    @ViewBuilder var choose: some View {
        let s = store.scan ?? DiscoScan()
        let m = selection.matches(s)
        let bytes = m.reduce(Int64(0)) { $0 + $1.bytes }, files = m.reduce(0) { $0 + $1.files }
        let today = selection.touchesToday(s)
        VStack(alignment: .leading, spacing: 14) {
            VStack(alignment: .leading, spacing: 2) {
                Text("Libera spazio").font(.title3.weight(.semibold))
                Text("Scegli cosa spostare nel Cestino. Niente viene cancellato per sempre.").font(.callout).foregroundStyle(.secondary)
            }
            group(L("Cosa")) {
                ForEach(DiscoKind.allCases) { k in
                    let one = DiscoSelection(kinds: [k], cams: selection.cams, period: selection.period, day: selection.day).matches(s).reduce(Int64(0)) { $0 + $1.bytes }
                    Toggle(isOn: Binding(get: { selection.kinds.contains(k) }, set: { if $0 { selection.kinds.insert(k) } else { selection.kinds.remove(k) } })) {
                        HStack(spacing: 6) {
                            RoundedRectangle(cornerRadius: 2).fill(k.color).frame(width: 9, height: 9)
                            Text(k.title)
                            if !k.rotates { Text("salvati da te").font(.caption).foregroundStyle(.secondary) }
                            Spacer()
                            Text(one == 0 ? L("niente") : discoSize(one)).monospacedDigit().foregroundStyle(.secondary)
                        }
                    }
                    .toggleStyle(.checkbox)
                }
            }
            group(L("Di quali telecamere")) {
                HStack {
                    // una voce per telecamera fisica: i suoi obiettivi si scelgono insieme
                    let rows = sheetRows(s)
                    let chosen = rows.filter { !selection.cams.isDisjoint(with: $0.names) }
                    Menu {
                        Toggle("Tutte le telecamere", isOn: Binding(get: { selection.cams.isEmpty }, set: { if $0 { selection.cams = [] } }))
                        Divider()
                        ForEach(rows) { r in
                            Toggle(r.title + (r.members.count > 1 ? " " + L("(%lld obiettivi)", r.members.count) : "") + (r.known ? "" : " " + L("(non più in elenco)")),
                                   isOn: Binding(get: { !selection.cams.isDisjoint(with: r.names) },
                                                 set: { if $0 { selection.cams.formUnion(r.names) } else { selection.cams.subtract(r.names) } }))
                        }
                    } label: {
                        Text(selection.cams.isEmpty ? L("Tutte le telecamere") : chosen.count == 1 ? chosen[0].title : L("%lld telecamere", chosen.count))
                    }
                    .fixedSize()
                    Spacer()
                }
            }
            group(L("Di quando")) {
                Picker("", selection: $selection.period) { ForEach(DiscoPeriod.allCases) { Text($0.title).tag($0) } }
                    .pickerStyle(.radioGroup).labelsHidden()
                if selection.period == .single {
                    DatePicker("Giorno", selection: Binding(get: { selection.day ?? s.today }, set: { selection.day = $0 }), in: ...s.date, displayedComponents: .date)
                        .datePickerStyle(.field).fixedSize().padding(.leading, 20)
                }
            }
            VStack(alignment: .leading, spacing: 6) {
                if files == 0 {
                    Label("Con questa scelta non c'è niente da eliminare.", systemImage: "tray").font(.callout).foregroundStyle(.secondary)
                } else {
                    HStack(alignment: .firstTextBaseline) {
                        Text("Nel Cestino").font(.callout).foregroundStyle(.secondary)
                        Spacer()
                        Text(verbatim: "\(discoFiles(files)) · \(discoSize(bytes))").font(.title3.weight(.semibold)).monospacedDigit()
                    }
                    if today && svcRunning {
                        Label("Comprende le registrazioni di oggi. Per spostarle la sorveglianza si ferma qualche secondo (fino a mezzo minuto se sta chiudendo un evento) e poi riparte da sola: in quei secondi le telecamere non registrano e non riconoscono le persone.", systemImage: "exclamationmark.triangle.fill")
                            .font(.caption).foregroundStyle(.orange).fixedSize(horizontal: false, vertical: true)
                    }
                    if !selection.kinds.isDisjoint(with: [.clip, .screenshot]) && m.contains(where: { !$0.kind.rotates }) {
                        Label("Comprende clip e screenshot che hai salvato tu: la pulizia automatica non li tocca mai.", systemImage: "exclamationmark.triangle.fill")
                            .font(.caption).foregroundStyle(warningColor).fixedSize(horizontal: false, vertical: true)
                    }
                }
            }
            .padding(12).frame(maxWidth: .infinity, alignment: .leading)
            .background(Color.primary.opacity(0.05), in: RoundedRectangle(cornerRadius: 8))
        }
        .padding(20)
        Divider()
        HStack {
            Spacer()
            Button("Annulla") { dismiss() }.keyboardShortcut(.cancelAction)
            Button("Sposta nel Cestino…") {
                // file trattenuti (classificazioni in sospeso, giornate non analizzate, analisi da archiviare): detto
                // prima di cestinarli (2/12, l'autore)
                checking = true
                runAppScriptInput("comportamenti.py", ["--conta-trattenuti"],
                                  input: ["percorsi": m.flatMap { $0.urls.map(\.path) }], timeout: 120) { o in
                    checking = false
                    held = (o?["file"] as? NSNumber)?.intValue ?? 0
                    confirm = true
                }
            }.disabled(files == 0 || checking)
        }
        .padding(.horizontal, 20).padding(.vertical, 12)
        .alert(L("Spostare nel Cestino %@ (%@)?", discoFiles(files), discoSize(bytes)), isPresented: $confirm) {
            Button("Sposta nel Cestino", role: .destructive) { run(m, files, bytes, today && svcRunning) }
            Button("Annulla", role: .cancel) {}
        } message: {
            Text(confirmMessage(s, today: today))
        }
    }

    /// Testo della conferma: cosa, file trattenuti, sorveglianza ferma per poco, Cestino.
    func confirmMessage(_ s: DiscoScan, today: Bool) -> String {
        var t = describe(s)
        if held > 0 {
            t += "\n\n" + L("ATTENZIONE: %@ sono trattenuti da classificazioni in sospeso o da analisi non ancora archiviate: cestinandoli quelle classificazioni e decisioni non si potranno più fare con le immagini.", discoFiles(held))
        }
        if today && svcRunning {
            t += "\n\n" + L("La sorveglianza si ferma qualche secondo (fino a mezzo minuto se sta chiudendo un evento) e poi riparte da sola.")
        }
        return t + "\n\n" + L("Puoi recuperarli dal Cestino finché non lo svuoti.")
    }

    func describe(_ s: DiscoScan) -> String {
        let k = selection.kinds.count == DiscoKind.allCases.count ? L("Tutte le registrazioni") : DiscoKind.allCases.filter(selection.kinds.contains).map(\.title).joined(separator: ", ")
        let c = selection.cams.isEmpty ? L("tutte le telecamere")
            : sheetRows(s).filter { !selection.cams.isDisjoint(with: $0.names) }.map(\.title).sorted().joined(separator: ", ")
        let p = selection.period == .single ? discoDay(selection.day ?? s.today, long: true) : selection.period.phrase
        return "\(k) · \(c) · \(p)."
    }

    /// Telecamere con registrazioni, una per telecamera fisica (come la tabella della pagina).
    func sheetRows(_ s: DiscoScan) -> [DiscoCamRow] {
        discoCamRows(s.cameras.filter { c in s.entries.contains(where: { $0.cam == c.name }) || selection.cams.contains(c.name) })
    }

    func group<C: View>(_ title: String, @ViewBuilder _ content: () -> C) -> some View {
        VStack(alignment: .leading, spacing: 6) {
            Text(title).font(.caption.weight(.semibold)).foregroundStyle(.secondary).textCase(.uppercase)
            content()
        }
    }

    // --- avanzamento
    func run(_ m: [DiscoEntry], _ files: Int, _ bytes: Int64, _ stop: Bool) {
        let s = store.scan ?? DiscoScan()
        // prima i giorni di oggi (si riavvia la sorveglianza appena finiti), poi il resto
        let today = m.filter { $0.day == s.today && $0.kind.rotates }, rest = m.filter { !($0.day == s.today && $0.kind.rotates) }
        let root = recordingsRoot().standardizedFileURL.path, code = Paths.program.standardizedFileURL.path
        let flag = stopFlag
        phase = .working(0, files, stop ? L("Fermo la sorveglianza…") : L("Sposto i file nel Cestino…"))
        DispatchQueue.global(qos: .userInitiated).async {
            let r = discoMoveToTrash(today: today, rest: rest, stopService: stop, root: root, code: code, flag: flag) { k, text in
                DispatchQueue.main.async { phase = .working(k, files, text) }
            }
            DispatchQueue.main.async {
                store.lastResult = L("Spostati nel Cestino %@ (%@). Lo spazio si libera quando svuoti il Cestino.", discoFiles(r.files), discoSize(r.bytes))
                phase = .done(r.files, r.bytes, r.failed)
                store.refresh()
            }
        }
    }
    func working(_ n: Int, _ total: Int, _ step: String) -> some View {
        VStack(alignment: .leading, spacing: 12) {
            Text("Libera spazio").font(.title3.weight(.semibold))
            ProgressView(value: Double(n), total: Double(max(total, 1)))
            HStack {
                Text(step).font(.callout)
                Spacer()
                Text(L("%@ di %@", discoNum(Double(n)), discoNum(Double(total)))).font(.callout).monospacedDigit().foregroundStyle(.secondary)
            }
            HStack { Spacer(); Button("Interrompi") { stopFlag.on = true } }
        }
        .padding(20)
    }
    func done(_ n: Int, _ bytes: Int64, _ failed: [String]) -> some View {
        VStack(alignment: .leading, spacing: 12) {
            HStack(alignment: .top, spacing: 12) {
                Image(systemName: failed.isEmpty ? "checkmark.circle.fill" : "exclamationmark.triangle.fill").font(.system(size: 30))
                    .foregroundStyle(failed.isEmpty ? .green : .orange)
                VStack(alignment: .leading, spacing: 3) {
                    Text(failed.isEmpty ? L("Fatto") : L("Fatto, ma non tutto")).font(.title3.weight(.semibold))
                    Text(L("Spostati nel Cestino %@ (%@).", discoFiles(n), discoSize(bytes))).font(.callout)
                    Text("Lo spazio si libera davvero quando svuoti il Cestino. Fino ad allora puoi recuperare tutto.")
                        .font(.caption).foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true)
                    if !failed.isEmpty {
                        Text(failed.count == 1 ? L("Non sono riuscito a spostare 1 elemento:") : L("Non sono riuscito a spostare %lld elementi:", failed.count)).font(.callout).padding(.top, 6)
                        ForEach(failed, id: \.self) { Text("• " + $0).font(.caption).foregroundStyle(.secondary) }
                        Text("Di solito succede se un file è aperto in un altro programma. Chiudilo e riprova.").font(.caption).foregroundStyle(.secondary)
                    }
                }
            }
            HStack { Spacer(); Button("Apri il Cestino") { openTrash() }; Button("Fine") { dismiss() }.keyboardShortcut(.defaultAction) }
        }
        .padding(20)
    }
}


/// Interruzione dell'avanzamento (letta dal thread che sposta i file).
final class StopFlag { var on = false }

/// Riavvio della sorveglianza dopo aver spostato i file di oggi (come "Avvia sorveglianza" del menu).
func startServiceAgain() {
    if serviceLoaded() {
        _ = launchctl(["kickstart", "\(domain)/\(label)"])
    } else if !Disclaimer.blocking {     // avvertenze legali non accettate: la sorveglianza non parte
        _ = launchctl(["bootstrap", domain, masterPlist.path])
    }
}

/// Motore della pulizia (anche per la prova da riga di comando): prima i file di oggi con la sorveglianza ferma,
/// poi il resto. Solo dentro `root`, mai dentro `code`; le cartelle dei giorni rimaste vuote si tolgono.
func discoMoveToTrash(today: [DiscoEntry], rest: [DiscoEntry], stopService: Bool, root: String, code: String,
                      flag: StopFlag, progress: (Int, String) -> Void) -> (files: Int, bytes: Int64, failed: [String]) {
    let fm = FileManager.default
    var n = 0, moved: Int64 = 0, failed: [String] = []
    func move(_ e: DiscoEntry) {
        for u in e.urls {
            let p = u.standardizedFileURL.path
            guard p.hasPrefix(root + "/"), !p.hasPrefix(code + "/"), p != code else { failed.append("\(e.cam) · \(u.lastPathComponent)"); continue }
            // si conta solo cio' che e' stato davvero spostato (misurato prima dello spostamento)
            var isDir: ObjCBool = false
            let size: (Int64, Int) = fm.fileExists(atPath: u.path, isDirectory: &isDir) && isDir.boolValue
                ? DiscoScanner.tree(u) : (DiscoScanner.onDisk(u), 1)
            do { try fm.trashItem(at: u, resultingItemURL: nil) } catch { failed.append("\(e.cam) · \(u.lastPathComponent)"); continue }
            n += size.1; moved += size.0
            let parent = u.deletingLastPathComponent()
            if !["CLIP", "SCREENSHOT"].contains(parent.lastPathComponent) { pruneEmpty(day: parent) }   // CLIP/SCREENSHOT restano
        }
        progress(n, L("Sposto i file nel Cestino…"))
    }
    if stopService {
        _ = launchctl(["bootout", "\(domain)/\(label)"])
        for _ in 0..<175 where serviceLoaded() { Thread.sleep(forTimeInterval: 0.2) }   // fino a 35 s, come installa.sh: il servizio chiude prima gli eventi
    }
    for e in today { if flag.on { break }; move(e) }
    if stopService { progress(n, L("Riavvio la sorveglianza…")); startServiceAgain() }
    for e in rest { if flag.on { break }; move(e) }
    return (n, moved, failed)
}
