import SwiftUI
import Charts

// ---------------------------------------------------------------- colori (nuovi; gli altri vengono da Prestazioni)

func discoDyn(_ light: (Double, Double, Double), _ dark: (Double, Double, Double)) -> Color {
    Color(nsColor: NSColor(name: nil) { $0.bestMatch(from: [.darkAqua, .aqua]) == .darkAqua
        ? NSColor(srgbRed: dark.0, green: dark.1, blue: dark.2, alpha: 1) : NSColor(srgbRed: light.0, green: light.1, blue: light.2, alpha: 1) })
}
let discoPurple = discoDyn((0.557, 0.353, 0.804), (0.706, 0.510, 0.933))
let discoOchre = discoDyn((0.776, 0.565, 0.094), (0.878, 0.690, 0.275))
let discoGreen = discoDyn((0.204, 0.596, 0.294), (0.353, 0.765, 0.443))
let discoProgram = discoDyn((0.557, 0.557, 0.576), (0.557, 0.557, 0.576))
let discoOther = Color.primary.opacity(0.22)
let discoForensic = Color.purple.opacity(0.75)
let discoFreeColor = Color.primary.opacity(0.08)
extension DiscoKind { var color: Color { [perfFirst, perfSecond, discoGreen, discoPurple, discoOchre][rawValue] } }

// ---------------------------------------------------------------- stato della pagina

final class DiscoStore: ObservableObject {
    @Published var scan: DiscoScan?
    @Published var scanning = false
    @Published var scanningWhat = ""
    @Published var lastResult: String?
    weak var model: SettingsModel?

    init(model: SettingsModel) { self.model = model; refresh() }

    /// Telecamere del config: nome, accesa, giorni di conservazione, telecamera fisica (obiettivi).
    func knownCameras() -> [DiscoCamera] {
        (model?.cameras?.children ?? []).compactMap { c in
            guard let name = c.child("nome")?.text, !name.isEmpty else { return nil }
            return DiscoCamera(name: name, group: cameraLens(c) != nil ? cameraBaseName(name) : nil,
                               active: c.child("attiva")?.flag ?? true,
                               keepDays: Int(Double(c.child("giorni_conservazione")?.text ?? "1") ?? 1))
        }
    }
    var minFreeGB: Double { Double(model?.root.child("spazio_libero_minimo_gb")?.text ?? "20") ?? 20 }

    /// Scansione in sola lettura, in sottofondo (la cartella CODE si misura soltanto).
    func refresh() {
        guard !scanning else { return }
        scanning = true; scanningWhat = ""
        let root = recordingsRoot(), archive = analysisRoot(), prog = Paths.program, known = knownCameras(), minFree = minFreeGB
        DispatchQueue.global(qos: .userInitiated).async {
            let s = DiscoScanner.scan(root: root, analysis: archive, program: prog, service: Paths.inApp ? nil : discoServiceDir, known: known, minFreeGB: minFree,
                                      progress: { n in DispatchQueue.main.async { self.scanningWhat = n } })
            DispatchQueue.main.async { self.scan = s; self.scanning = false }
        }
    }

    /// Valori del config modificati dalla pagina: restano "Modifiche non salvate" fino a Salva.
    func setKeepDays(_ cam: String, _ days: Int) {
        guard let c = model?.cameras?.children.first(where: { $0.child("nome")?.text == cam }) else { return }
        setField(c, "giorni_conservazione", days)
        if let i = scan?.cameras.firstIndex(where: { $0.name == cam }) { scan?.cameras[i].keepDays = days }
        model?.objectWillChange.send()
    }
    func setMinFree(_ gb: Double) {
        guard let root = model?.root else { return }
        setField(root, "spazio_libero_minimo_gb", Int(gb))
        scan?.minFreeGB = gb
        model?.objectWillChange.send()
    }
    func folder(_ cam: String) -> URL { recordingsRoot().appendingPathComponent(cam) }
    func openSettings(_ cam: String) {
        if let c = model?.cameras?.children.first(where: { $0.child("nome")?.text == cam }) { model?.selection = "cam:" + c.id.uuidString }
    }
}

// ---------------------------------------------------------------- componenti

/// Barra del disco intero: registrazioni per tipo, programma, resto del Mac, libero; in fondo la riserva (tratteggio).
struct DiskBar: View {
    let scan: DiscoScan
    var body: some View {
        let total = Double(max(scan.diskTotal, 1))
        let reserve = Double(min(scan.minFree, scan.diskFree)), usable = Double(scan.diskFree) - reserve
        let parts: [(String, Double, Color, Bool)] =
            [(L("Registrazioni"), Double(scan.recordings), perfFirst, false), (L("Programma e modelli"), Double(scan.programBytes), discoProgram, false), (L("Analisi forense"), Double(scan.forensicHere), discoForensic, false), (L("Altro sul Mac"), Double(scan.other), discoOther, false),
             (L("Libero"), usable, discoFreeColor, false), (L("Riserva"), reserve, discoFreeColor, true)]
        let shown = parts.filter { $0.1 > 0 }
        GeometryReader { g in
            let w = g.size.width - CGFloat(max(shown.count - 1, 0)) * 2
            HStack(spacing: 2) {
                ForEach(shown, id: \.0) { p in
                    RoundedRectangle(cornerRadius: 3).fill(p.2)
                        .overlay { if p.3 { Stripes().stroke(Color.primary.opacity(0.28), lineWidth: 1).clipShape(RoundedRectangle(cornerRadius: 3)) } }
                        .frame(width: max(3, w * p.1 / total))
                        .help("\(p.0): \(discoSize(p.1))")
                }
            }
        }
        .frame(height: 18)
        .accessibilityElement().accessibilityLabel("Occupazione del disco")
        .accessibilityValue(shown.map { "\($0.0) \(discoSize($0.1))" }.joined(separator: ", "))
    }
}
struct Stripes: Shape {
    func path(in r: CGRect) -> Path {
        var p = Path(); var x = -r.height
        while x < r.width { p.move(to: CGPoint(x: x, y: r.height)); p.addLine(to: CGPoint(x: x + r.height, y: 0)); x += 5 }
        return p
    }
}

struct LegendDot: View {
    let color: Color; let title: String; let value: String; var striped = false
    var body: some View {
        HStack(alignment: .firstTextBaseline, spacing: 6) {
            RoundedRectangle(cornerRadius: 2).fill(color).frame(width: 9, height: 9)
                .overlay { if striped { Stripes().stroke(Color.primary.opacity(0.35), lineWidth: 1).clipShape(RoundedRectangle(cornerRadius: 2)) } }
            VStack(alignment: .leading, spacing: 0) {
                Text(title).font(.caption).foregroundStyle(.secondary).lineLimit(1)
                Text(value).font(.callout.weight(.medium)).monospacedDigit()
            }
        }
    }
}

/// Barretta a segmenti di una telecamera, in scala con la telecamera piu' grande.
struct CamBar: View {
    let parts: [(DiscoKind, Int64)]; let maxBytes: Int64
    var body: some View {
        GeometryReader { g in
            HStack(spacing: 1.5) {
                ForEach(parts.filter { $0.1 > 0 }, id: \.0) { p in
                    RoundedRectangle(cornerRadius: 2).fill(p.0.color).frame(width: max(2, g.size.width * Double(p.1) / Double(max(maxBytes, 1))))
                }
                Spacer(minLength: 0)
            }
            .background(Color.primary.opacity(0.06), in: RoundedRectangle(cornerRadius: 2))
        }
        .frame(height: 8)
    }
}

// ---------------------------------------------------------------- pagina

struct DiscoView: View {
    @StateObject var store: DiscoStore
    @State private var range = 14
    @State private var selectedDay: Date?
    @State private var hoverDay: Date?
    @State private var sheet: DiscoSelection?
    @State private var showEmptyCams = false

    var body: some View {
        ScrollViewReader { reader in
        ScrollView {
            VStack(alignment: .leading, spacing: 12) {
                Text("Quanto spazio occupano le registrazioni, per quanto basterà e cosa puoi eliminare. Tutto quello che elimini da qui finisce nel Cestino.")
                    .font(.callout).foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true)
                if let s = store.scan {
                    ForEach(alerts(s), id: \.1) { a in
                        Label(a.1, systemImage: a.0.icon).font(.callout.weight(.medium)).foregroundStyle(a.0.color)
                            .padding(10).frame(maxWidth: .infinity, alignment: .leading)
                            .background(a.0.color.opacity(0.10), in: RoundedRectangle(cornerRadius: 8))
                    }
                    if let r = store.lastResult { resultBanner(r) }
                    disk(s)
                    if let a = s.archive { archiveDisk(s, a) }
                    if s.entries.isEmpty { empty(s) } else {
                        LazyVGrid(columns: [GridItem(.adaptive(minimum: 300), spacing: 12, alignment: .top)], spacing: 12) { types(s); forecast(s) }
                        days(s)
                        cameras(s)
                    }
                    automatic(s)
                    if !s.entries.isEmpty { cleanup(s) }
                    footer(s).id("fine")
                } else { loading }
            }
            .padding(16)
        }
        .onAppear { if CommandLine.arguments.contains("--in-fondo") { DispatchQueue.main.asyncAfter(deadline: .now() + 0.6) { reader.scrollTo("fine", anchor: .bottom) } } }
        }
        .background(Color(nsColor: .windowBackgroundColor))
        .sheet(item: $sheet) { sel in DiscoCleanSheet(store: store, selection: sel) }
    }

    func alerts(_ s: DiscoScan) -> [(PerfLevel, String)] {
        var out: [(PerfLevel, String)] = []
        if let a = s.archive, a.free < s.minFree {
            out.append((.crit, L("Sul disco dell'analisi forense lo spazio libero è sotto il minimo di %@ GB: la raccolta delle prove dell'indagine è sospesa finché non liberi spazio su quel disco.", discoNum(s.minFreeGB))))
        }
        if s.diskFree < s.minFree { out.append((.crit, L("Lo spazio libero è sotto il minimo di %@ GB. Sotto la riserva, con le telecamere accese, si cancellano i giorni più vecchi (mai oggi), ma solo se basta a tornare sopra la riserva; altrimenti non si cancella niente e devi liberare spazio tu (qui sotto).", discoNum(s.minFreeGB)))) }
        else if let d = s.forecast().daysToLimit, d <= 3 { out.append((.warn, d == 0 ? L("Oggi lo spazio libero arriva al minimo di %@ GB.", discoNum(s.minFreeGB)) : L("Fra %@ lo spazio libero arriva al minimo di %@ GB.", discoDays(d), discoNum(s.minFreeGB)))) }
        return out
    }

    func resultBanner(_ r: String) -> some View {
        HStack(alignment: .firstTextBaseline) {
            Label(r, systemImage: "checkmark.circle.fill").font(.callout.weight(.medium)).foregroundStyle(.green)
            Spacer()
            Button("Apri il Cestino") { openTrash() }.controlSize(.small)
            Button { store.lastResult = nil } label: { Image(systemName: "xmark") }.buttonStyle(.borderless).help("Chiudi")
        }
        .padding(10).background(Color.green.opacity(0.10), in: RoundedRectangle(cornerRadius: 8))
    }

    var loading: some View {
        PerfCard(title: L("Disco del Mac"), icon: "internaldrive") {
            HStack(spacing: 12) {
                ProgressView().controlSize(.small)
                VStack(alignment: .leading, spacing: 2) {
                    Text("Sto misurando le registrazioni…").font(.callout.weight(.medium))
                    Text(store.scanningWhat.isEmpty ? L("Ci vogliono pochi secondi.") : store.scanningWhat).font(.caption).foregroundStyle(.secondary)
                }
            }
            RoundedRectangle(cornerRadius: 3).fill(discoFreeColor).frame(height: 18)
            HStack(spacing: 18) { ForEach(0..<4, id: \.self) { _ in RoundedRectangle(cornerRadius: 3).fill(discoFreeColor).frame(width: 110, height: 26) } }
        }
    }

    // --- Disco del Mac
    func disk(_ s: DiscoScan) -> some View {
        let used = 1 - Double(s.diskFree) / Double(max(s.diskTotal, 1))
        let lv: PerfLevel = s.diskFree < s.minFree ? .crit : Double(s.diskFree) < Double(s.minFree) + 10e9 ? .warn : .ok
        return PerfCard(title: L("Disco del Mac"), icon: "internaldrive") {
            HStack(spacing: 14) {
                RingGauge(value: used, text: discoNum(used * 100) + "%", level: lv)
                VStack(alignment: .leading, spacing: 4) {
                    Text(L("%@ liberi di %@ · %@%% occupato", discoSize(s.diskFree), discoSize(s.diskTotal), discoNum(used * 100))).font(.title3.weight(.semibold)).monospacedDigit()
                    StatusChip(level: lv, text: lv == .ok ? L("Spazio sufficiente") : lv == .warn ? L("Poco spazio") : L("Disco quasi pieno"))
                    Text(s.entries.isEmpty ? L("Sul disco non ci sono registrazioni.") : L("Le registrazioni occupano %@ (%@%% del disco).", discoSize(s.recordings), discoNum(Double(s.recordings) / Double(max(s.diskTotal, 1)) * 100, 1)))
                        .font(.caption).foregroundStyle(.secondary)
                }
                Spacer(minLength: 0)
                Button { sheet = DiscoSelection(kinds: DiscoSelection.rotating) } label: { Label("Libera spazio…", systemImage: "trash") }
                    .disabled(s.entries.isEmpty)
            }
            DiskBar(scan: s)
            LazyVGrid(columns: [GridItem(.adaptive(minimum: 150), spacing: 10, alignment: .leading)], alignment: .leading, spacing: 8) {
                LegendDot(color: perfFirst, title: L("Registrazioni"), value: discoSize(s.recordings))
                LegendDot(color: discoProgram, title: L("Programma e modelli"), value: discoSize(s.programBytes))
                    .help("Il programma e i modelli che riconoscono le persone (anche quelli nella cartella del servizio). Servono per funzionare: da qui non si eliminano.")
                if s.forensicHere > 0 {
                    LegendDot(color: discoForensic, title: L("Analisi forense"), value: discoSize(s.forensicHere))
                        .help(forensicHelp(s))
                }
                LegendDot(color: discoOther, title: L("Altro sul Mac"), value: discoSize(s.other))
                LegendDot(color: discoFreeColor, title: L("Libero"), value: discoSize(s.diskFree))
                LegendDot(color: discoFreeColor, title: L("di cui riserva"), value: discoNum(s.minFreeGB) + " GB", striped: true)
                    .help("Lo spazio che deve restare libero. Sotto la riserva, con le telecamere accese, si cancellano i giorni più vecchi (mai oggi), ma solo se basta a tornare sopra la riserva; altrimenti non si cancella niente e devi liberare spazio tu (nel menu della barra compare un avviso).")
            }
        }
    }

    // --- Disco dell'analisi forense (solo se diverso da quello delle registrazioni)
    func archiveDisk(_ s: DiscoScan, _ a: DiscoArchiveDisk) -> some View {
        let total = Double(max(a.total, 1)), used = 1 - Double(a.free) / total
        let lv: PerfLevel = a.free < s.minFree ? .crit : Double(a.free) < Double(s.minFree) + 10e9 ? .warn : .ok
        let reserve = Double(min(s.minFree, a.free)), otherHere = Double(max(0, a.total - a.free - s.forensicBytes))
        let parts: [(String, Double, Color, Bool)] = [(L("Analisi forense"), Double(s.forensicBytes), discoForensic, false),
                                                       (L("Altro su questo disco"), otherHere, discoOther, false),
                                                       (L("Libero"), Double(a.free) - reserve, discoFreeColor, false), (L("Riserva"), reserve, discoFreeColor, true)]
        let shown = parts.filter { $0.1 > 0 }
        return PerfCard(title: a.name.isEmpty ? L("Disco dell'analisi forense") : L("Disco dell'analisi forense · %@", a.name), icon: "externaldrive") {
            HStack(spacing: 14) {
                RingGauge(value: used, text: discoNum(used * 100) + "%", level: lv)
                VStack(alignment: .leading, spacing: 4) {
                    Text(L("%@ liberi di %@ · %@%% occupato", discoSize(a.free), discoSize(a.total), discoNum(used * 100))).font(.title3.weight(.semibold)).monospacedDigit()
                    StatusChip(level: lv, text: lv == .ok ? L("Spazio sufficiente") : lv == .warn ? L("Poco spazio") : L("Disco quasi pieno"))
                    Text("L'archivio dell'analisi sta su un altro disco: \(a.path)").font(.caption).foregroundStyle(.secondary)
                        .lineLimit(1).truncationMode(.middle).help(a.path)
                }
                Spacer(minLength: 0)
            }
            GeometryReader { g in
                let w = g.size.width - CGFloat(max(shown.count - 1, 0)) * 2
                HStack(spacing: 2) {
                    ForEach(shown, id: \.0) { p in
                        RoundedRectangle(cornerRadius: 3).fill(p.2)
                            .overlay { if p.3 { Stripes().stroke(Color.primary.opacity(0.28), lineWidth: 1).clipShape(RoundedRectangle(cornerRadius: 3)) } }
                            .frame(width: max(3, w * p.1 / total))
                            .help("\(p.0): \(discoSize(p.1))")
                    }
                }
            }
            .frame(height: 18)
            .accessibilityElement().accessibilityLabel("Occupazione del disco dell'analisi forense")
            LazyVGrid(columns: [GridItem(.adaptive(minimum: 150), spacing: 10, alignment: .leading)], alignment: .leading, spacing: 8) {
                LegendDot(color: discoForensic, title: L("Analisi forense"), value: discoSize(s.forensicBytes)).help(forensicHelp(s))
                LegendDot(color: discoOther, title: L("Altro su questo disco"), value: discoSize(otherHere))
                LegendDot(color: discoFreeColor, title: L("Libero"), value: discoSize(a.free))
                LegendDot(color: discoFreeColor, title: L("di cui riserva"), value: discoNum(s.minFreeGB) + " GB", striped: true)
                    .help("Lo spazio che deve restare libero anche su questo disco. Sotto la riserva si sospende la raccolta delle prove dell'indagine (le registrazioni continuano).")
            }
        }
    }

    func empty(_ s: DiscoScan) -> some View {
        PerfCard(title: L("Registrazioni"), icon: "film.stack") {
            VStack(spacing: 6) {
                Image(systemName: "tray").font(.system(size: 28)).foregroundStyle(.tertiary)
                Text("Nessuna registrazione").font(.callout.weight(.medium))
                Text("Qui vedrai quanto spazio occupano filmati, eventi, clip e screenshot, e per quanti giorni basta il disco.")
                    .font(.caption).foregroundStyle(.secondary).multilineTextAlignment(.center).fixedSize(horizontal: false, vertical: true)
            }
            .frame(maxWidth: .infinity).padding(.vertical, 18)
        }
    }

    // --- Cosa occupa spazio
    func types(_ s: DiscoScan) -> some View {
        let data = DiscoKind.allCases.map { k in (k, s.bytes { $0.kind == k }, s.files { $0.kind == k }) }
        return PerfCard(title: L("Registrazioni"), icon: "film.stack") {
            HStack(spacing: 16) {
                Chart(data.filter { $0.1 > 0 }, id: \.0) { d in
                    SectorMark(angle: .value("Spazio", Double(d.1)), innerRadius: .ratio(0.64), angularInset: 1.5)
                        .cornerRadius(3).foregroundStyle(d.0.color)
                }
                .chartLegend(.hidden)
                .chartBackground { _ in
                    VStack(spacing: 0) {
                        Text(discoSize(s.recordings)).font(.system(size: 15, weight: .semibold, design: .rounded)).monospacedDigit()
                        Text("in tutto").font(.caption2).foregroundStyle(.secondary)
                    }
                }
                .frame(width: 112, height: 112)
                .accessibilityLabel("Registrazioni per tipo")
                VStack(alignment: .leading, spacing: 7) {
                    ForEach(data, id: \.0) { d in
                        HStack(alignment: .firstTextBaseline, spacing: 6) {
                            RoundedRectangle(cornerRadius: 2).fill(d.0.color).frame(width: 9, height: 9)
                            VStack(alignment: .leading, spacing: 0) {
                                Text(d.0.title).font(.callout)
                                Text(d.1 == 0 ? L("niente") : discoSize(d.1) + " · " + (d.0 == .eventi ? eventsText(s) : discoFiles(d.2))).font(.caption).foregroundStyle(.secondary).monospacedDigit()
                            }
                        }
                    }
                }
                Spacer(minLength: 0)
            }
            Text("Filmati continui, eventi ed eventi dei veicoli si cancellano da soli dopo i giorni di conservazione. Clip e screenshot restano finché non li elimini tu.")
                .font(.caption).foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true)
        }
    }
    /// Le prove crescono solo con telecamere accese: come la previsione «Quanto durerà», che a telecamere spente non le conta.
    func forensicGrowing(_ s: DiscoScan) -> Bool { s.forensicRate > 0 && s.cameras.contains(where: \.active) }
    /// Archivio, prove dell'indagine e prove tenute dell'analisi comportamentale (FORENSE).
    func forensicHelp(_ s: DiscoScan) -> String {
        L("Archivio delle classificazioni, prove dell'indagine (ruotano come le registrazioni, tranne quelle ancora da classificare o da decidere in un'analisi) e prove che hai scelto di tenere archiviando le analisi (restano finché non le togli dal Quadro).")
    }

    func eventsText(_ s: DiscoScan) -> String { let n = s.files { $0.kind == .eventi } / 2; return n == 1 ? L("1 evento") : L("%@ eventi", discoNum(Double(n))) }

    // --- Quanto durera'
    func forecast(_ s: DiscoScan) -> some View {
        let f = s.forecast()
        let lv: PerfLevel = s.diskFree < s.minFree ? .crit : f.daysToLimit != nil ? .warn : .ok
        let head: String
        var body: String
        if f.ratePerDay <= 0 {
            head = L("Nessuna telecamera sta registrando"); body = L("Lo spazio occupato non cresce.")
        } else if let d = f.daysToLimit {
            head = d == 0 ? L("Lo spazio è già al minimo") : L("Spazio al minimo fra %@", discoDays(d))
            if let k = f.keptDays, !f.limitByForensic, !(f.forensicPerDay > 0 && Int(k.rounded(.down)) >= f.wanted) {
                body = L("Da quel momento i giorni più vecchi vengono cancellati prima: resteranno circa %@ invece di %lld.", discoDays(Int(k.rounded(.down))), f.wanted)
            } else {
                // registrazioni gia' a regime (o nessuna che cresce, o i giorni bastano): lo spazio lo prendono le prove dell'indagine
                body = L("Da quel momento i giorni più vecchi delle registrazioni vengono cancellati prima, perché le prove dell'indagine continuano a crescere.")
            }
        } else {
            head = L("Lo spazio basta")
            // con le prove dell'indagine lo spazio libero continua a scendere: si dice quanto ne resta fra 60 giorni
            let free = f.forensicPerDay > 0 ? (f.points.last?.1 ?? Double(s.diskFree))
                : Double(s.diskFree) - (f.steady - Double(s.bytes { $0.kind.rotates }))
            body = f.forensicPerDay > 0 ? L("A regime le registrazioni occupano circa %@; fra 60 giorni restano liberi circa %@.", discoSize(f.steady), discoSize(free))
                : L("A regime le registrazioni occupano circa %@ e restano liberi circa %@.", discoSize(f.steady), discoSize(free))
        }
        if f.forensicPerDay > 0 {
            body += " " + L("Nel conto ci sono anche le prove dell'indagine: crescono di circa %@ al giorno e non si cancellano da sole: le elimini tu da «Prove dell'indagine».", discoSize(f.forensicPerDay))
        }
        let top = max(Double(s.diskFree), Double(s.minFree) * 1.5) / 1e9
        return PerfCard(title: L("Quanto durerà"), icon: "calendar.badge.clock") {
            VStack(alignment: .leading, spacing: 3) {
                StatusChip(level: lv, text: lv == .ok ? L("Nessun intervento necessario") : lv == .warn ? L("Conservazione più corta del previsto") : L("Sotto il minimo"))
                Text(head).font(.title3.weight(.semibold))
                Text(body).font(.caption).foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true)
            }
            if f.ratePerDay > 0 {
                Chart {
                    ForEach(f.points, id: \.0) { p in
                        AreaMark(x: .value("giorni", p.0), y: .value("liberi", p.1 / 1e9))
                            .foregroundStyle(LinearGradient(colors: [perfFirst.opacity(0.28), perfFirst.opacity(0.03)], startPoint: .top, endPoint: .bottom))
                        LineMark(x: .value("giorni", p.0), y: .value("liberi", p.1 / 1e9))
                            .foregroundStyle(perfFirst).lineStyle(StrokeStyle(lineWidth: 2, lineCap: .round, lineJoin: .round))
                    }
                    RuleMark(y: .value("minimo", s.minFreeGB)).foregroundStyle(Color.orange).lineStyle(StrokeStyle(lineWidth: 1, dash: [4, 3]))
                        .annotation(position: .top, alignment: .trailing, spacing: 1) { Text(L("riserva %@ GB", discoNum(s.minFreeGB))).font(.caption2).foregroundStyle(.secondary) }
                }
                .chartYScale(domain: 0...top)
                .chartXAxis(.hidden)
                .chartYAxis {
                    AxisMarks(position: .trailing, values: [0, top / 2, top]) { v in
                        AxisGridLine(stroke: StrokeStyle(lineWidth: 0.5)).foregroundStyle(Color.primary.opacity(0.12))
                        AxisValueLabel { if let d = v.as(Double.self) { Text(discoNum(d)).font(.caption2).foregroundStyle(.secondary) } }
                    }
                }
                .padding(.vertical, 6).frame(height: 84)
                .accessibilityLabel("Spazio libero previsto nei prossimi 60 giorni")
                HStack { Text("oggi"); Spacer(); Text("GB liberi previsti"); Spacer(); Text("fra 60 giorni") }.font(.caption2).foregroundStyle(.secondary)
            }
            HStack(spacing: 18) {
                Detail(label: L("Ogni giorno"), value: f.ratePerDay > 0 ? (f.estimated ? L("circa %@", discoSize(f.ratePerDay)) : discoSize(f.ratePerDay)) : "—")
                Detail(label: L("A regime"), value: f.ratePerDay > 0 ? discoSize(f.steady) : "—")
                Detail(label: L("Posto sul disco per"), value: f.keptDays.map { $0 > 365 ? L("oltre un anno") : discoDays(Int($0)) } ?? "—")
            }
            if f.estimated { Text("Stima sulle sole ore di oggi: diventa più precisa da domani.").font(.caption2).foregroundStyle(.secondary) }
        }
    }

    // --- Giorno per giorno
    func days(_ s: DiscoScan) -> some View {
        let cal = Calendar.current
        let first = s.entries.map(\.day).min() ?? s.today
        let span = range == 0 ? max(7, (cal.dateComponents([.day], from: first, to: s.today).day ?? 0) + 1) : range
        let from = cal.date(byAdding: .day, value: -(span - 1), to: s.today)!
        let shown = Dictionary(grouping: s.entries.filter { $0.day >= from }) { "\($0.day.timeIntervalSince1970)|\($0.kind.rawValue)" }.values
            .map { g in DiscoEntry(cam: "", day: g[0].day, kind: g[0].kind, bytes: g.reduce(0) { $0 + $1.bytes }, files: 0) }
            .sorted { ($0.kind.rawValue, $0.day) < ($1.kind.rawValue, $1.day) }
        let sel = selectedDay ?? hoverDay
        let top = (Dictionary(grouping: shown, by: \.day).values.map { $0.reduce(0.0) { $0 + Double($1.bytes) } }.max() ?? 1e9) / 1e9
        return PerfCard(title: L("Giorno per giorno"), icon: "chart.bar") {
            HStack {
                Text(sel.map { d in "\(discoDay(d, long: true).capitalizedFirst) · \(discoSize(s.bytes { $0.day == d }))" } ?? L("Passa sopra un giorno per i dettagli, fai clic per selezionarlo."))
                    .font(.callout).foregroundStyle(sel == nil ? .secondary : .primary).monospacedDigit().lineLimit(1)
                Spacer()
                Picker("", selection: $range) { Text("14 giorni").tag(14); Text("30 giorni").tag(30); Text("Tutto").tag(0) }
                    .pickerStyle(.segmented).labelsHidden().fixedSize()
            }
            Chart {
                ForEach(shown) { e in
                    BarMark(x: .value("giorno", e.day, unit: .day), y: .value("GB", Double(e.bytes) / 1e9), width: .ratio(0.72))
                        .foregroundStyle(by: .value("tipo", e.kind.short))
                        .opacity(sel == nil || sel == e.day ? 1 : 0.35)
                }
            }
            .chartForegroundStyleScale(domain: DiscoKind.allCases.map(\.short), range: DiscoKind.allCases.map(\.color))
            .chartXScale(domain: from...cal.date(byAdding: .day, value: 1, to: s.today)!)
            .chartYScale(domain: 0...max(top * 1.1, 0.001))
            .chartXAxis {
                AxisMarks(values: .stride(by: .day, count: span <= 14 ? 1 : span <= 31 ? 3 : 7)) { v in
                    AxisValueLabel(centered: true) { if let d = v.as(Date.self) { Text(d, format: .dateTime.day().month(.defaultDigits)).font(.caption2) } }
                }
            }
            .chartYAxis {
                AxisMarks(position: .trailing, values: .automatic(desiredCount: 3)) { v in
                    AxisGridLine(stroke: StrokeStyle(lineWidth: 0.5)).foregroundStyle(Color.primary.opacity(0.12))
                    AxisValueLabel { if let d = v.as(Double.self) { Text(discoNum(d, top < 3 ? 1 : 0) + " GB").font(.caption2).foregroundStyle(.secondary) } }
                }
            }
            .chartLegend(.hidden)
            .chartOverlay { proxy in
                GeometryReader { geo in
                    Rectangle().fill(.clear).contentShape(Rectangle())
                        .onContinuousHover { ph in
                            if case .active(let pt) = ph, let f = proxy.plotFrame, let d: Date = proxy.value(atX: pt.x - geo[f].origin.x) { hoverDay = cal.startOfDay(for: d) } else { hoverDay = nil }
                        }
                        .onTapGesture { selectedDay = (hoverDay == selectedDay) ? nil : hoverDay }
                }
            }
            .frame(height: 150)
            HStack(spacing: 12) {
                ForEach(DiscoKind.allCases) { k in HStack(spacing: 4) { RoundedRectangle(cornerRadius: 2).fill(k.color).frame(width: 8, height: 8); Text(k.short) } }
                Spacer()
                if let d = selectedDay {
                    Button("Elimina questo giorno…") { sheet = DiscoSelection(kinds: DiscoSelection.rotating, period: .single, day: d) }.controlSize(.small)
                        .disabled(s.bytes { $0.day == d } == 0)
                }
            }
            .font(.caption2).foregroundStyle(.secondary)
        }
    }

    // --- Telecamere
    func cameras(_ s: DiscoScan) -> some View {
        let rows = discoCamRows(s.cameras).map { r in (r, DiscoKind.allCases.map { k in (k, s.bytes { r.names.contains($0.cam) && $0.kind == k }) }) }
        let full = rows.filter { $0.1.contains { $0.1 > 0 } }.sorted { $0.1.reduce(0) { $0 + $1.1 } > $1.1.reduce(0) { $0 + $1.1 } }
        let emptyRows = rows.filter { r in !r.1.contains { $0.1 > 0 } }
        let maxB = full.map { $0.1.reduce(0) { $0 + $1.1 } }.max() ?? 1
        return PerfCard(title: L("Telecamere"), icon: "video") {
            // finestra stretta: sparisce la colonna «Al giorno» (resta nel suggerimento della riga)
            ViewThatFits(in: .horizontal) {
                ForEach([false, true], id: \.self) { compact in
                    Grid(alignment: .leading, horizontalSpacing: compact ? 8 : 12, verticalSpacing: 9) {
                        GridRow {
                            Text("Telecamera"); Text("Spazio occupato").gridCellColumns(2); if !compact { Text("Al giorno") }; Text("Conserva per"); Text("")
                        }
                        .font(.caption2).foregroundStyle(.secondary)
                        Divider().gridCellUnsizedAxes(.horizontal)
                        ForEach(full, id: \.0.id) { r in camRow(s, r.0, r.1, maxB, compact) }
                        if showEmptyCams { ForEach(emptyRows, id: \.0.id) { r in camRow(s, r.0, r.1, maxB, compact) } }
                    }
                }
            }
            if !emptyRows.isEmpty {
                Button(showEmptyCams ? L("Nascondi le telecamere senza registrazioni") : emptyRows.count == 1 ? L("Mostra l'altra telecamera senza registrazioni") : L("Mostra altre %lld telecamere senza registrazioni", emptyRows.count)) { showEmptyCams.toggle() }
                    .buttonStyle(.link).font(.caption)
            }
            Text("«Conserva per» conta i giorni oltre a oggi: con 1 restano oggi e ieri. Il giorno si cancella intero, eventi compresi.")
                .font(.caption).foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true)
        }
    }

    @ViewBuilder func camRow(_ s: DiscoScan, _ r: DiscoCamRow, _ parts: [(DiscoKind, Int64)], _ maxB: Int64, _ compact: Bool) -> some View {
        let total = parts.reduce(0) { $0 + $1.1 }
        let rates = r.members.filter(\.active).map { s.dailyRate($0.name) }
        let rate = (rates.reduce(0) { $0 + $1.bytes }, rates.contains { $0.estimated })
        let state = !r.known ? L("non più in elenco") : r.active ? L("in funzione") : L("spenta")
        GridRow {
            VStack(alignment: .leading, spacing: 0) {
                Text(r.title).font(.callout).lineLimit(1)
                Text(r.members.count > 1 ? L("%lld obiettivi · %@", r.members.count, state) : state).font(.caption2).foregroundStyle(!r.known ? warningColor : .secondary)
            }
            .frame(minWidth: compact ? 70 : 120, alignment: .leading)
            .help(r.members.count > 1 ? L("Obiettivi: %@", r.names.joined(separator: ", ")) : "")
            CamBar(parts: parts, maxBytes: maxB).frame(minWidth: compact ? 40 : 90, maxWidth: .infinity)
                .help(parts.filter { $0.1 > 0 }.map { "\($0.0.title): \(discoSize($0.1))" }.joined(separator: "\n"))
            Text(total == 0 ? "—" : discoSize(total)).font(.callout).monospacedDigit().gridColumnAlignment(.trailing)
            if !compact { Text(rate.0 > 0 ? (rate.1 ? L("circa %@", discoSize(rate.0)) : discoSize(rate.0)) : "—").font(.callout).monospacedDigit().foregroundStyle(.secondary).gridColumnAlignment(.trailing) }
            if r.known {
                // un solo valore per la telecamera fisica: scritto su tutti i suoi obiettivi
                let days = r.members.map(\.keepDays).max() ?? 1
                VStack(alignment: .trailing, spacing: 0) {
                    Stepper(value: Binding(get: { days }, set: { v in r.names.forEach { store.setKeepDays($0, v) } }), in: 0...365) {
                        Text(days == 0 ? L("solo oggi") : discoDays(days)).font(.callout).monospacedDigit().frame(minWidth: 62, alignment: .trailing)
                    }
                    if Set(r.members.map(\.keepDays)).count > 1 {
                        Text("obiettivi diversi").font(.caption2).foregroundStyle(warningColor)
                            .help("Gli obiettivi di questa telecamera hanno giorni diversi: cambiando il valore li allinei tutti.")
                    }
                }
            } else { Text("—").foregroundStyle(.secondary) }
            Menu {
                Button("Elimina le registrazioni di questa telecamera…") {
                    sheet = DiscoSelection(kinds: r.known ? DiscoSelection.rotating : Set(DiscoKind.allCases), cams: Set(r.names), period: r.known ? .exceptToday : .everything)
                }.disabled(total == 0)
                Button("Mostra nel Finder") {
                    r.names.map(store.folder).filter { FileManager.default.fileExists(atPath: $0.path) }.forEach { NSWorkspace.shared.open($0) }
                }
                if r.known, let first = r.names.first { Button("Apri le impostazioni della telecamera") { store.openSettings(first) } }
            } label: { Image(systemName: "ellipsis.circle") }
            .menuStyle(.borderlessButton).menuIndicator(.hidden).fixedSize()
        }
    }

    // --- Pulizia automatica
    func automatic(_ s: DiscoScan) -> some View {
        PerfCard(title: L("Pulizia automatica"), icon: "arrow.3.trianglepath") {
            HStack {
                VStack(alignment: .leading, spacing: 1) {
                    Text("Tieni sempre liberi sul disco").font(.callout)
                    Text("Sotto la riserva, con le telecamere accese, si cancellano i giorni più vecchi (mai oggi), ma solo se basta a tornare sopra la riserva; altrimenti non si cancella niente e devi liberare spazio tu (nel menu della barra compare un avviso).")
                        .font(.caption).foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true)
                }
                Spacer()
                Stepper(value: Binding(get: { store.scan?.minFreeGB ?? 20 }, set: { store.setMinFree($0) }), in: 5...500, step: 5) {
                    Text("\(discoNum(s.minFreeGB)) GB").font(.callout).monospacedDigit()
                }
            }
            Divider()
            HStack(alignment: .firstTextBaseline) {
                Label("La pulizia automatica cancella per sempre, senza passare dal Cestino. Clip e screenshot non vengono mai toccati.", systemImage: "info.circle")
                    .font(.caption).foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true)
                Spacer()
                Button("Giorni per le nuove telecamere (Generale)") { store.model?.selection = "generale" }.buttonStyle(.link).font(.caption)
            }
        }
    }

    // --- Suggerimenti
    func suggestions(_ s: DiscoScan) -> [(String, String, Int64, DiscoSelection)] {
        let cal = Calendar.current
        var out: [(String, String, Int64, DiscoSelection)] = []
        let old = cal.date(byAdding: .day, value: -29, to: s.today)!
        let orphans = Set(s.cameras.filter { !$0.known }.map(\.name))
        let saved = s.bytes { !$0.kind.rotates && $0.day < old && !orphans.contains($0.cam) }
        if saved > 0 { out.append((L("Clip e screenshot più vecchi di 30 giorni"), L("Li hai salvati a mano dalla vista dal vivo: non si cancellano da soli."), saved, DiscoSelection(kinds: [.clip, .screenshot], period: .keep30))) }
        let ob = s.bytes { orphans.contains($0.cam) }
        if ob > 0 { out.append((L("Registrazioni di telecamere non più in elenco"), L("Telecamere eliminate o rinominate: le loro registrazioni sono rimaste sul disco e non si cancellano da sole per età (solo se manca spazio)."), ob, DiscoSelection(kinds: Set(DiscoKind.allCases), cams: orphans, period: .everything))) }
        return out
    }
    func cleanup(_ s: DiscoScan) -> some View {
        let sug = suggestions(s)
        return PerfCard(title: L("Libera spazio"), icon: "trash") {
            if sug.isEmpty {
                Text("Niente da segnalare: non ci sono vecchie clip, vecchi screenshot o registrazioni rimaste da telecamere eliminate.")
                    .font(.callout).foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true)
            }
            ForEach(sug, id: \.0) { g in
                HStack {
                    VStack(alignment: .leading, spacing: 1) {
                        Text(g.0).font(.callout)
                        Text(g.1).font(.caption).foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true)
                    }
                    Spacer()
                    Text(discoSize(g.2)).font(.callout.weight(.medium)).monospacedDigit()
                    Button("Rivedi…") { sheet = g.3 }
                }
                Divider()
            }
            HStack {
                Text("Puoi scegliere tu cosa eliminare: per tipo, per telecamera e per periodo.").font(.caption).foregroundStyle(.secondary)
                Spacer()
                Button("Scegli cosa eliminare…") { sheet = DiscoSelection(kinds: DiscoSelection.rotating) }
            }
        }
    }

    func footer(_ s: DiscoScan) -> some View {
        HStack(spacing: 8) {
            if store.scanning { ProgressView().controlSize(.small); Text("Aggiornamento in corso…") }
            else { Text("Aggiornato alle \(s.date.formatted(date: .omitted, time: .shortened))") }
            Spacer()
            Button("Aggiorna") { store.refresh() }.controlSize(.small).disabled(store.scanning)
        }
        .font(.caption).foregroundStyle(.secondary)
    }
}

/// Riga della tabella «Telecamere»: una telecamera fisica con i suoi obiettivi (uno solo per le telecamere normali).
struct DiscoCamRow: Identifiable {
    let id: String                  // chiave: "g:" telecamera in elenco, "o:" cartella non piu' in elenco
    let title: String               // nome mostrato: telecamera fisica, o nome della cartella
    var members: [DiscoCamera]
    var names: [String] { members.map(\.name) }
    var known: Bool { members.allSatisfy(\.known) }
    var active: Bool { members.contains(where: \.active) }
}
/// Una riga per telecamera fisica: gli obiettivi della stessa telecamera (cartelle separate) si sommano e hanno
/// un solo «Conserva per», come la barra laterale delle Impostazioni. Le cartelle non piu' in elenco restano a se'.
func discoCamRows(_ cams: [DiscoCamera]) -> [DiscoCamRow] {
    var rows: [DiscoCamRow] = []
    for c in cams {
        // spazi di nomi separati: una cartella non piu' in elenco non si unisce mai a una telecamera in elenco
        let title = c.known ? (c.group ?? c.name) : c.name
        let key = (c.known ? "g:" : "o:") + title
        if let i = rows.firstIndex(where: { $0.id == key }) { rows[i].members.append(c) }
        else { rows.append(DiscoCamRow(id: key, title: title, members: [c])) }
    }
    return rows
}

extension String { var capitalizedFirst: String { prefix(1).uppercased() + dropFirst() } }

func openTrash() {
    NSWorkspace.shared.open(FileManager.default.homeDirectoryForCurrentUser.appendingPathComponent(".Trash"))
}
