import SwiftUI
import Charts

// ---------------------------------------------------------------- colori e formati

/// Prima serie e anelli: blu fisso, NON l'accento di sistema (se l'utente ha scelto arancione o rosso sembrerebbe un avviso).
let perfFirst = Color(nsColor: .systemBlue)
/// Seconda serie dei grafici a due serie (coppia con l'accento blu verificata per daltonismo, chiaro e scuro).
let perfSecond = Color(nsColor: NSColor(name: nil) { $0.bestMatch(from: [.darkAqua, .aqua]) == .darkAqua
    ? NSColor(srgbRed: 0.165, green: 0.639, blue: 0.722, alpha: 1) : NSColor(srgbRed: 0.118, green: 0.604, blue: 0.690, alpha: 1) })

func perfNum(_ v: Double, _ dec: Int = 0) -> String {
    let f = NumberFormatter(); f.locale = Locale(identifier: currentInterfaceLanguage); f.minimumFractionDigits = dec; f.maximumFractionDigits = dec
    return f.string(from: v as NSNumber) ?? "\(v)"
}
func perfGB(_ bytes: UInt64) -> String { perfNum(Double(bytes) / 1073741824, 1) + " GB" }
func level(_ v: Double, warn: Double, crit: Double) -> PerfLevel { v >= crit ? .crit : v >= warn ? .warn : .ok }

// ---------------------------------------------------------------- componenti

struct PerfCard<Content: View>: View {
    let title: String; let icon: String
    @ViewBuilder var content: Content
    var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            Label(title, systemImage: icon).font(.headline).labelStyle(.titleAndIcon)
            content
        }
        .padding(14)
        .frame(maxWidth: .infinity, alignment: .topLeading)
        .background(Color(nsColor: .controlBackgroundColor), in: RoundedRectangle(cornerRadius: 10))
        .overlay(RoundedRectangle(cornerRadius: 10).strokeBorder(Color(nsColor: .separatorColor).opacity(0.6)))
    }
}

/// Anello per il valore istantaneo (0...1): colore d'accento, arancione o rosso sopra le soglie.
struct RingGauge: View {
    let value: Double; let text: String; var level: PerfLevel = .ok
    var body: some View {
        ZStack {
            Circle().stroke(Color.primary.opacity(0.08), lineWidth: 7)
            Circle().trim(from: 0, to: max(0.004, min(1, value)))
                .stroke(level == .ok ? perfFirst : level.color, style: StrokeStyle(lineWidth: 7, lineCap: .round))
                .rotationEffect(.degrees(-90))
            Text(text).font(.system(size: 15, weight: .semibold, design: .rounded)).monospacedDigit()
                .contentTransition(.numericText())
        }
        .frame(width: 62, height: 62)
        .accessibilityElement().accessibilityValue(text)
    }
}

/// Etichetta di stato: sempre icona + parola, mai solo colore.
struct StatusChip: View {
    let level: PerfLevel; let text: String
    var body: some View {
        Label(text, systemImage: level.icon).font(.caption.weight(.medium))
            .foregroundStyle(level.color).labelStyle(.titleAndIcon)
    }
}

struct Detail: View {
    let label: String; let value: String
    var body: some View {
        VStack(alignment: .leading, spacing: 1) {
            Text(label).font(.caption2).foregroundStyle(.secondary)
            Text(value).font(.callout).monospacedDigit().contentTransition(.numericText())
        }
    }
}

/// Grafico scorrevole degli ultimi 2 minuti. `down` = seconda serie disegnata sotto lo zero (stesso asse, a specchio).
struct RollingChart: View {
    let up: [PerfPoint]; var down: [PerfPoint] = []
    let now: Date
    var fixedMax: Double? = nil; var minMax: Double = 1
    var unit: String = "%"; var upName = ""; var downName = ""
    @State private var hover: Date?

    var top: Double {
        if let fixedMax { return fixedMax }
        let m = max(up.map(\.v).max() ?? 0, down.map(\.v).max() ?? 0, minMax)
        let step = pow(10, floor(log10(m))); return ceil(m / step) * step      // 1, 2, ... 10, 20 ...
    }
    func nearest(_ s: [PerfPoint], _ d: Date) -> PerfPoint? { s.min { abs($0.t.timeIntervalSince(d)) < abs($1.t.timeIntervalSince(d)) } }

    func tip(_ p: PerfPoint) -> String {
        let dec = top < 10 ? 1 : 0
        var t = (upName.isEmpty ? "" : upName + " ") + perfNum(p.v, dec) + " " + unit
        if let d = nearest(down, p.t) { t += " · " + downName + " " + perfNum(d.v, dec) + " " + unit }
        return t + " · " + p.t.formatted(date: .omitted, time: .standard)
    }

    var body: some View {
        VStack(spacing: 2) {
            Chart {
                ForEach(up) { p in
                    AreaMark(x: .value("ora", p.t), y: .value(upName, p.v), series: .value("s", "up"))
                        .foregroundStyle(LinearGradient(colors: [perfFirst.opacity(0.28), perfFirst.opacity(0.03)], startPoint: .top, endPoint: .bottom))
                        .interpolationMethod(.monotone)
                    LineMark(x: .value("ora", p.t), y: .value(upName, p.v), series: .value("s", "up"))
                        .foregroundStyle(perfFirst).lineStyle(StrokeStyle(lineWidth: 2, lineCap: .round, lineJoin: .round))
                        .interpolationMethod(.monotone)
                }
                ForEach(down) { p in
                    AreaMark(x: .value("ora", p.t), y: .value(downName, -p.v), series: .value("s", "down"))
                        .foregroundStyle(LinearGradient(colors: [perfSecond.opacity(0.03), perfSecond.opacity(0.28)], startPoint: .top, endPoint: .bottom))
                        .interpolationMethod(.monotone)
                    LineMark(x: .value("ora", p.t), y: .value(downName, -p.v), series: .value("s", "down"))
                        .foregroundStyle(perfSecond).lineStyle(StrokeStyle(lineWidth: 2, lineCap: .round, lineJoin: .round))
                        .interpolationMethod(.monotone)
                }
                if let hover, let p = nearest(up, hover) {
                    RuleMark(x: .value("ora", p.t)).foregroundStyle(Color.secondary.opacity(0.5)).lineStyle(StrokeStyle(lineWidth: 1))
                        .annotation(position: .top, overflowResolution: .init(x: .fit(to: .chart), y: .disabled)) {
                            Text(tip(p))
                                .font(.caption2).monospacedDigit().padding(.horizontal, 6).padding(.vertical, 2)
                                .background(.regularMaterial, in: RoundedRectangle(cornerRadius: 4))
                        }
                }
            }
            .chartXScale(domain: now.addingTimeInterval(-PerformanceModel.window)...now)
            .chartYScale(domain: (down.isEmpty ? 0 : -top)...top)
            .chartXAxis(.hidden)
            .chartYAxis {
                AxisMarks(position: .trailing, values: down.isEmpty ? [0, top / 2, top] : [-top, 0, top]) { v in
                    AxisGridLine(stroke: StrokeStyle(lineWidth: 0.5)).foregroundStyle(Color.primary.opacity(0.12))
                    AxisValueLabel { if let d = v.as(Double.self) { Text(perfNum(abs(d), top < 2 ? 1 : 0)).font(.caption2).foregroundStyle(.secondary) } }
                }
            }
            .chartLegend(.hidden)
            .chartOverlay { proxy in
                GeometryReader { geo in
                    Rectangle().fill(.clear).contentShape(Rectangle())
                        .onContinuousHover { phase in
                            switch phase {
                            case .active(let pt):
                                if let frame = proxy.plotFrame { hover = proxy.value(atX: pt.x - geo[frame].origin.x) }
                            case .ended: hover = nil
                            }
                        }
                }
            }
            .padding(.vertical, 6)          // le etichette dell'asse ai bordi non vengono tagliate
            .frame(height: down.isEmpty ? 84 : 104)
            HStack {
                Text("2 minuti fa"); Spacer()
                if !down.isEmpty {
                    HStack(spacing: 10) {
                        HStack(spacing: 4) { Capsule().fill(perfFirst).frame(width: 10, height: 3); Text(L("%@ (sopra)", upName)) }
                        HStack(spacing: 4) { Capsule().fill(perfSecond).frame(width: 10, height: 3); Text(L("%@ (sotto)", downName)) }
                    }
                    Spacer()
                }
                Text("adesso")
            }
            .font(.caption2).foregroundStyle(.secondary)
        }
    }
}

/// Una barretta per core, raggruppate in "prestazioni" ed "efficienza".
struct CoreBars: View {
    let cores: [Double]; let kinds: [String]
    func group(_ k: String, _ title: String) -> some View {
        let v = zip(cores, kinds).filter { $0.1 == k }.map(\.0)
        return VStack(alignment: .leading, spacing: 3) {
            HStack(alignment: .bottom, spacing: 2) {
                ForEach(Array(v.enumerated()), id: \.offset) { _, u in
                    ZStack(alignment: .bottom) {
                        Capsule().fill(Color.primary.opacity(0.08))
                        Capsule().fill(u >= 0.9 ? Color.orange : perfFirst).frame(height: max(3, 26 * u))
                    }
                    .frame(width: 5, height: 26)
                }
            }
            Text(verbatim: "\(title) · \(v.count)").font(.caption2).foregroundStyle(.secondary)
        }
    }
    var body: some View {
        HStack(alignment: .top, spacing: 14) {
            group("P", L("Core veloci"))
            if kinds.contains("E") { group("E", L("Core a basso consumo")) }
        }
    }
}

/// Barra a segmenti della memoria (2 px di stacco fra i segmenti).
struct MemoryBar: View {
    let m: MemorySample
    var body: some View {
        let parts: [(String, UInt64, Color)] = [(L("Programmi"), m.app, perfFirst), (L("Sistema"), m.wired, perfSecond),
                                                (L("Compressa"), m.compressed, .secondary), (L("Libera o riutilizzabile"), m.total > m.used ? m.total - m.used : 0, Color.primary.opacity(0.10))]
        VStack(alignment: .leading, spacing: 5) {
            GeometryReader { g in
                HStack(spacing: 2) {
                    ForEach(parts, id: \.0) { p in
                        RoundedRectangle(cornerRadius: 3).fill(p.2)
                            .frame(width: max(2, (g.size.width - 6) * Double(p.1) / Double(max(m.total, 1))))
                    }
                }
            }
            .frame(height: 10)
            HStack(spacing: 10) {
                ForEach(parts.prefix(3), id: \.0) { p in
                    HStack(spacing: 4) { Circle().fill(p.2).frame(width: 7, height: 7); Text(L("%@ %@ GB", p.0, perfNum(Double(p.1) / 1073741824))) }
                }
            }
            .font(.caption2).foregroundStyle(.secondary).lineLimit(1)
        }
    }
}

// ---------------------------------------------------------------- schermata

struct PerformanceView: View {
    @StateObject var model = PerformanceModel()
    @Environment(\.controlActiveState) private var active
    /// Numeri e grafici in un gruppo chiuso: in vista il verdetto e gli avvisi (aperto/chiuso ricordato)
    @AppStorage("prestazioni.dettagliAperti") private var detailsOpen = false

    var body: some View {
        let s = model.now
        ScrollView {
            VStack(alignment: .leading, spacing: 12) {
                Text("Come sta lavorando il Mac che sorveglia le telecamere. I valori si aggiornano ogni secondo solo mentre questa schermata è aperta.")
                    .font(.callout).foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true)
                ForEach(model.alerts) { a in
                    VStack(alignment: .leading, spacing: 4) {
                        Label(a.text, systemImage: a.level.icon)
                            .font(.callout.weight(.medium)).foregroundStyle(a.level.color)
                            .fixedSize(horizontal: false, vertical: true)
                        if a.id == "disco" {
                            // il pulsante della scheda del disco sta nei dettagli chiusi: qui resta sempre in vista
                            Button("Apri Spazio su disco") { (NSApp.delegate as? App)?.settings.show(section: "spazio") }
                                .buttonStyle(.link).font(.caption).padding(.leading, 24)
                        }
                    }
                        .padding(10).frame(maxWidth: .infinity, alignment: .leading)
                        .background(a.level.color.opacity(0.10), in: RoundedRectangle(cornerRadius: 8))
                        .transition(.move(edge: .top).combined(with: .opacity))
                }
                // nessun avviso: lo si dice, ma solo se l'analisi sta davvero girando (c'e' almeno un dato dei fotogrammi)
                if model.alerts.isEmpty && s.serviceRunning && (s.camerasOn > 0 || !runningSchedules.isEmpty) && !s.analysis.isEmpty {
                    Label("Tutto regolare: il Mac regge la sorveglianza senza fatica.", systemImage: "checkmark.circle.fill")
                        .font(.callout.weight(.medium)).foregroundStyle(.green)
                        .padding(10).frame(maxWidth: .infinity, alignment: .leading)
                        .background(Color.green.opacity(0.10), in: RoundedRectangle(cornerRadius: 8))
                }
                surveillance(s)
                DisclosureGroup(isExpanded: $detailsOpen) {
                    VStack(alignment: .leading, spacing: 12) {
                        LazyVGrid(columns: [GridItem(.adaptive(minimum: 300), spacing: 12, alignment: .top)], spacing: 12) {
                            cpu(s); gpu(s); ram(s); service(s); disk(s); network(s)
                        }
                        heat(s)
                    }
                    .padding(.top, 8)
                } label: {
                    Text("Dettagli tecnici").font(.headline)
                        .contentShape(Rectangle()).onTapGesture { withAnimation { detailsOpen.toggle() } }
                }
            }
            .padding(16)
        }
        .background(Color(nsColor: .windowBackgroundColor))
        .onAppear { model.start() }
        .onDisappear { model.stop() }
        // finestra ridotta nel Dock o coperta: niente campionamento (progetto 1.5)
        .onReceive(NotificationCenter.default.publisher(for: NSWindow.didChangeOcclusionStateNotification)) { n in
            guard let w = n.object as? NSWindow, w.identifier == mainWindowID else { return }
            if w.occlusionState.contains(.visible) { model.start() } else { model.stop() }
        }
    }

    // --- Sorveglianza
    func surveillance(_ s: PerfSnapshot) -> some View {
        // come il menu della barra: attiva solo con telecamere accese (o una programmazione in corso)
        let watching = s.serviceRunning && (s.camerasOn > 0 || !runningSchedules.isEmpty)
        return PerfCard(title: L("Sorveglianza"), icon: "video.badge.checkmark") {
            HStack(alignment: .top, spacing: 24) {
                VStack(alignment: .leading, spacing: 4) {
                    StatusChip(level: watching ? .ok : .warn,
                               text: watching ? L("Attiva", contesto: "stato della sorveglianza") : s.serviceRunning ? L("Programma acceso, nessuna telecamera accesa") : L("Ferma", contesto: "stato della sorveglianza"))
                    Text(!s.analysis.isEmpty ? (s.analysis.count == 1 ? L("1 telecamera in analisi") : L("%lld telecamere in analisi", s.analysis.count))
                         : watching ? L("Nessun dato sull'analisi") : L("Nessuna telecamera in analisi"))
                        .font(.title3.weight(.semibold))
                }
                Spacer(minLength: 0)
                ForEach(s.analysis, id: \.camera) { a in
                    VStack(alignment: .leading, spacing: 1) {
                        Text(a.camera).font(.caption).foregroundStyle(.secondary).lineLimit(1)
                        HStack(alignment: .firstTextBaseline, spacing: 4) {
                            Text(perfNum(a.fps, 1)).font(.title3.weight(.semibold)).monospacedDigit().contentTransition(.numericText())
                            Text("fotogrammi/s").font(.caption).foregroundStyle(.secondary)
                        }
                        Text(L("%@ ms per fotogramma", perfNum(a.ms))).font(.caption2).foregroundStyle(.secondary)
                    }
                }
            }
            if s.analysis.isEmpty && watching {
                Text("Per vedere quanti fotogrammi al secondo vengono analizzati accendi «Registro dettagliato» in Eventi e spezzoni › Avanzate.")
                    .font(.caption).foregroundStyle(.secondary)
            } else if !watching {
                Text(s.serviceRunning ? L("Per accendere le telecamere usa «Telecamere» nel menu SentiaVMS della barra.")
                                      : L("Il programma sta ripartendo: la sorveglianza riprende da sola fra pochi secondi."))
                    .font(.caption).foregroundStyle(.secondary)
            }
        }
    }

    // --- Processore
    func cpu(_ s: PerfSnapshot) -> some View {
        PerfCard(title: L("Processore"), icon: "cpu") {
            HStack(spacing: 14) {
                RingGauge(value: s.cpuTotal, text: perfNum(s.cpuTotal * 100) + "%", level: level(s.cpuTotal, warn: 0.85, crit: 0.95))
                CoreBars(cores: s.cpuCores, kinds: model.coreKinds)
                Spacer(minLength: 0)
            }
            RollingChart(up: model.history["cpu"] ?? [], now: s.time, fixedMax: 100)
            Text(verbatim: model.chip + " · \(s.cpuCores.count) core").font(.caption).foregroundStyle(.secondary)
        }
    }

    // --- Scheda grafica
    func gpu(_ s: PerfSnapshot) -> some View {
        let u = s.gpu?.utilization ?? 0
        return PerfCard(title: L("Scheda grafica"), icon: "square.stack.3d.up") {
            HStack(spacing: 14) {
                RingGauge(value: u, text: perfNum(u * 100) + "%", level: model.alerts.contains { $0.id == "gpu" } ? .warn : .ok)
                VStack(alignment: .leading, spacing: 6) {
                    Detail(label: L("Memoria usata dalla grafica"), value: perfGB(s.gpu?.memoryInUse ?? 0))
                    Text("La usano il riconoscimento delle persone e la seconda verifica.").font(.caption2).foregroundStyle(.secondary)
                        .fixedSize(horizontal: false, vertical: true)
                }
                Spacer(minLength: 0)
            }
            RollingChart(up: model.history["gpu"] ?? [], now: s.time, fixedMax: 100)
            Text("È normale che resti alta mentre le telecamere sono in analisi.").font(.caption).foregroundStyle(.secondary)
        }
    }

    // --- Memoria
    func ram(_ s: PerfSnapshot) -> some View {
        let frac = s.mem.total > 0 ? Double(s.mem.used) / Double(s.mem.total) : 0
        let lv: PerfLevel = s.mem.pressure >= 4 ? .crit : s.mem.pressure >= 2 ? .warn : .ok
        return PerfCard(title: L("Memoria"), icon: "memorychip") {
            HStack(spacing: 14) {
                RingGauge(value: frac, text: perfNum(frac * 100) + "%", level: lv)
                VStack(alignment: .leading, spacing: 4) {
                    Text(L("%@ di %@ GB", perfGB(s.mem.used), perfNum(Double(s.mem.total) / 1073741824))).font(.callout.weight(.medium)).monospacedDigit()
                    StatusChip(level: lv, text: lv == .ok ? L("Pressione normale") : lv == .warn ? L("Sotto pressione") : L("Quasi esaurita"))
                    Text(L("Su disco (swap): %@", perfGB(s.mem.swapUsed))).font(.caption2).foregroundStyle(.secondary)
                }
                Spacer(minLength: 0)
            }
            MemoryBar(m: s.mem)
            RollingChart(up: model.history["ram"] ?? [], now: s.time, fixedMax: Double(s.mem.total) / 1073741824, unit: "GB")
        }
    }

    // --- Servizio
    func service(_ s: PerfSnapshot) -> some View {
        let cores = Double(max(s.cpuCores.count, 1))
        return PerfCard(title: L("Consumo della sorveglianza"), icon: "gearshape.2") {
            HStack(spacing: 14) {
                RingGauge(value: s.serviceCPU / cores, text: perfNum(s.serviceCPU / cores * 100) + "%")
                VStack(alignment: .leading, spacing: 6) {
                    HStack(spacing: 18) {
                        Detail(label: L("Processore"), value: L("%@%% del Mac", perfNum(s.serviceCPU / cores * 100)))
                        Detail(label: L("Memoria"), value: perfGB(s.serviceMemory))
                    }
                    Text(s.serviceRunning ? L("Servizio + %lld lettori video (ffmpeg)", s.ffmpegCount) : L("Servizio fermo"))
                        .font(.caption2).foregroundStyle(.secondary)
                }
                Spacer(minLength: 0)
            }
            RollingChart(up: model.history["svcCPU"] ?? [], now: s.time, fixedMax: 100, unit: L("% del Mac"))
            Text("Quanto del processore del Mac usa la sorveglianza. La memoria comprende i modelli di riconoscimento.")
                .font(.caption).foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true)
        }
    }

    // --- Disco
    func disk(_ s: PerfSnapshot) -> some View {
        let free = Double(s.disk?.free ?? 0) / 1e9, total = Double(s.disk?.total ?? 1) / 1e9
        let lv: PerfLevel = free < model.minFreeGB ? .crit : free < model.minFreeGB + 10 ? .warn : .ok
        return PerfCard(title: L("Disco del Mac"), icon: "internaldrive") {
            HStack(spacing: 14) {
                RingGauge(value: 1 - free / max(total, 1), text: perfNum((1 - free / max(total, 1)) * 100) + "%", level: lv)
                VStack(alignment: .leading, spacing: 4) {
                    Text(L("%@ GB liberi di %@ · %@%% occupato", perfNum(free), perfNum(total), perfNum((1 - free / max(total, 1)) * 100))).font(.callout.weight(.medium)).monospacedDigit()
                    StatusChip(level: lv, text: lv == .ok ? L("Spazio sufficiente") : lv == .warn ? L("Poco spazio") : L("Disco quasi pieno"))
                    Text(L("Sotto %@ GB si cancellano i giorni più vecchi.", perfNum(model.minFreeGB))).font(.caption2).foregroundStyle(.secondary)
                }
                Spacer(minLength: 0)
            }
            RollingChart(up: model.history["diskW"] ?? [], down: model.history["diskR"] ?? [], now: s.time, minMax: 1, unit: "MB/s", upName: L("Scrittura"), downName: L("Lettura"))
            HStack(spacing: 18) {
                Detail(label: L("Scrittura"), value: perfNum(s.diskWrite / 1e6, 1) + " MB/s")
                Detail(label: L("Lettura"), value: perfNum(s.diskRead / 1e6, 1) + " MB/s")
            }
            if lv != .ok {
                // porta dove il problema si capisce e si risolve (previsione, «Libera spazio»)
                Button("Apri Spazio su disco") { (NSApp.delegate as? App)?.settings.show(section: "spazio") }
                    .buttonStyle(.link).font(.caption)
            }
        }
    }

    // --- Rete
    func network(_ s: PerfSnapshot) -> some View {
        PerfCard(title: L("Rete"), icon: "network") {
            HStack(spacing: 18) {
                Detail(label: L("In arrivo"), value: perfNum(s.netIn * 8 / 1e6, 2) + " Mbit/s")
                Detail(label: L("In uscita"), value: perfNum(s.netOut * 8 / 1e6, 2) + " Mbit/s")
                Spacer(minLength: 0)
            }
            RollingChart(up: model.history["netIn"] ?? [], down: model.history["netOut"] ?? [], now: s.time, minMax: 1, unit: "Mbit/s", upName: L("In arrivo"), downName: L("In uscita"))
            Text("Tutto il traffico del Mac, comprese le telecamere.").font(.caption).foregroundStyle(.secondary)
        }
    }

    // --- Temperatura e consumo
    func heat(_ s: PerfSnapshot) -> some View {
        let lv: PerfLevel = s.thermal == .critical ? .crit : (s.thermal == .serious || (s.temperature ?? 0) >= 95) ? .warn : .ok
        return PerfCard(title: L("Temperatura e consumo"), icon: "thermometer.medium") {
            HStack(spacing: 28) {
                Detail(label: L("Chip"), value: s.temperature.map { perfNum($0) + " °C" } ?? L("non disponibile"))
                Detail(label: L("Consumo del Mac"), value: s.watts.map { perfNum($0) + " W" } ?? L("non disponibile"))
                Detail(label: L("Ventola"), value: s.fanRPM.map { L("%@ giri/min", perfNum($0)) } ?? L("non disponibile"))
                Spacer(minLength: 0)
                StatusChip(level: lv, text: lv == .ok ? L("Temperatura regolare") : lv == .warn ? L("Mac caldo") : L("Mac troppo caldo"))
            }
        }
    }
}
