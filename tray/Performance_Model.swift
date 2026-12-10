import Foundation
import SwiftUI
import IOKit

struct PerfPoint: Identifiable { let t: Date; let v: Double; var id: Date { t } }

enum PerfLevel: Int { case ok = 0, warn, crit
    var color: Color { self == .ok ? .green : self == .warn ? .orange : .red }
    var icon: String { self == .ok ? "checkmark.circle.fill" : self == .warn ? "exclamationmark.triangle.fill" : "xmark.octagon.fill" }
}
struct PerfAlert: Identifiable { let id: String; let level: PerfLevel; let text: String }

/// Fotografia pubblicata a ogni campione (una sola assegnazione @Published = un solo ridisegno).
struct PerfSnapshot {
    var time = Date()
    var cpuTotal = 0.0; var cpuCores: [Double] = []; var cpuP = 0.0; var cpuE = 0.0
    var gpu: GPUSample?
    var mem = MemorySample()
    var disk: DiskSpace?; var diskRead = 0.0; var diskWrite = 0.0        // byte/s
    var netIn = 0.0; var netOut = 0.0                                    // byte/s
    var serviceRunning = false; var serviceCPU = 0.0                     // 1.0 = un core intero
    var camerasOn = 0                                                    // accese, pronte e che registrano o riconoscono (come il menu)
    var serviceMemory: UInt64 = 0; var pythonCount = 0; var ffmpegCount = 0
    var temperature: Double?; var watts: Double?; var fanRPM: Double?; var thermal = ProcessInfo.ThermalState.nominal
    var analysis: [AnalysisLine] = []
}

final class PerformanceModel: ObservableObject {
    static let window: TimeInterval = 120          // secondi mostrati nei grafici
    @Published var now = PerfSnapshot()
    @Published var history: [String: [PerfPoint]] = [:]
    @Published var alerts: [PerfAlert] = []
    let coreKinds: [String]                          // "E"/"P" per core
    let chip: String

    // parametri dal config (nell'app: letti da SettingsModel.root)
    var recordings = URL(fileURLWithPath: NSString(string: "~/Movies/SentiaVMS").expandingTildeInPath)
    var minFreeGB = 20.0
    var targetFPS = 5.0

    private let queue = DispatchQueue(label: "camere.prestazioni", qos: .utility)
    private var timer: DispatchSourceTimer?
    private var tick = 0
    private var lastCPU: [CoreTicks] = []
    private var lastDisk: (read: UInt64, written: UInt64)?
    private var lastNet: (rx: UInt64, tx: UInt64)?
    private var lastProc: [pid_t: UInt64] = [:]
    private var lastTime: UInt64 = 0
    private var procs: [ServiceProcess] = []
    private var driver: io_registry_entry_t = 0
    private var temp: TemperatureReader?
    private var smc: SMCReader?
    private var slow = PerfSnapshot()               // valori lenti riusati fra un giro e l'altro
    private var gpuHigh = 0, fpsLow = 0
    private var gpuTimer: DispatchSourceTimer?
    private var gpuAcc: [GPUSample] = []            // letture a 5 Hz, mediate a ogni campione

    init() {
        coreKinds = coreTypes()
        chip = perfSysctlString("machdep.cpu.brand_string") ?? "Mac"
        // parametri dal config dell'app
        recordings = recordingsRoot()
        if let root = readConfigRoot() {
            if let v = Double(root.child("spazio_libero_minimo_gb")?.text ?? "") { minFreeGB = v }
            if let v = Double(root.child("eventi")?.child("fotogrammi_al_secondo_analisi")?.text ?? "") { targetFPS = v }
        }
    }

    /// Avvia il campionamento (la vista lo chiama in onAppear e quando la finestra torna visibile).
    func start() {
        guard timer == nil else { return }
        let t = DispatchSource.makeTimerSource(queue: queue)
        t.schedule(deadline: .now(), repeating: 1.0, leeway: .milliseconds(50))
        t.setEventHandler { [weak self] in self?.sample() }
        timer = t
        queue.async { [self] in
            tick = 0; lastCPU = []; lastDisk = nil; lastNet = nil; lastProc = [:]
            if driver == 0 { driver = physicalDiskDriver(forPath: recordings.path) }
            if temp == nil { temp = TemperatureReader() }
            if smc == nil { smc = SMCReader() }
        }
        t.resume()
        // la GPU cambia molto da un istante all'altro (0-100%): 5 letture al secondo, se ne pubblica la media
        let g = DispatchSource.makeTimerSource(queue: queue)
        g.schedule(deadline: .now(), repeating: 0.2, leeway: .milliseconds(20))
        g.setEventHandler { [weak self] in if let x = gpuSample() { self?.gpuAcc.append(x) } }
        gpuTimer = g; g.resume()
    }
    /// Ferma tutto (onDisappear, finestra chiusa, ridotta o coperta): nessun costo quando non si guarda.
    func stop() { timer?.cancel(); timer = nil; gpuTimer?.cancel(); gpuTimer = nil }

    private func sample() {
        var s = PerfSnapshot()
        let clock = DispatchTime.now().uptimeNanoseconds
        let dt = lastTime == 0 ? 1.0 : max(0.2, Double(clock - lastTime) / 1e9)
        lastTime = clock

        let ticks = cpuTicks()
        let cores = cpuUsage(lastCPU, ticks); lastCPU = ticks
        s.cpuCores = cores
        if !cores.isEmpty {
            s.cpuTotal = cores.reduce(0, +) / Double(cores.count)
            let p = zip(cores, coreKinds).filter { $0.1 == "P" }.map(\.0), e = zip(cores, coreKinds).filter { $0.1 == "E" }.map(\.0)
            s.cpuP = p.isEmpty ? s.cpuTotal : p.reduce(0, +) / Double(p.count)
            s.cpuE = e.isEmpty ? 0 : e.reduce(0, +) / Double(e.count)
        }
        if var g = gpuAcc.last {
            g.utilization = gpuAcc.map(\.utilization).reduce(0, +) / Double(gpuAcc.count)
            s.gpu = g
        }
        gpuAcc.removeAll(keepingCapacity: true)
        s.mem = memorySample() ?? MemorySample()
        if let d = diskBytes(driver) {
            if let l = lastDisk { s.diskRead = Double(d.read &- l.read) / dt; s.diskWrite = Double(d.written &- l.written) / dt }
            lastDisk = d
        }
        if let n = networkBytes() {
            if let l = lastNet { s.netIn = Double(n.rx &- l.rx) / dt; s.netOut = Double(n.tx &- l.tx) / dt }
            lastNet = n
        }
        // valori lenti: elenco dei processi, spazio su disco, temperatura, log (ogni 5 s)
        if tick % 5 == 0 {
            procs = serviceProcesses(scriptPath: Paths.script("recorder.py").path)
            slow.disk = diskSpace(recordings)
            slow.temperature = temp?.maxCelsius()
            slow.fanRPM = smc?.read("F0Ac")
            slow.analysis = analysisFromLog(Paths.log("recorder.log")).filter { Date().timeIntervalSince($0.time) < 150 }
            slow.camerasOn = physicalCameras(readConfigRoot()).filter { $0.on && $0.ready && $0.works }.count
        }
        s.disk = slow.disk; s.temperature = slow.temperature; s.fanRPM = slow.fanRPM; s.analysis = slow.analysis
        s.camerasOn = slow.camerasOn
        s.watts = smc?.read("PSTR")
        s.thermal = ProcessInfo.processInfo.thermalState
        var cur: [pid_t: UInt64] = [:]
        for p in procs {
            guard let u = procUsage(p.pid) else { continue }
            cur[p.pid] = u.cpuNs
            if let before = lastProc[p.pid], u.cpuNs >= before { s.serviceCPU += Double(u.cpuNs - before) / 1e9 / dt }
            s.serviceMemory += u.footprint
            if p.name.lowercased().hasPrefix("python") { s.pythonCount += 1 } else if p.name == "ffmpeg" { s.ffmpegCount += 1 }
        }
        lastProc = cur
        s.serviceRunning = !cur.isEmpty
        let first = tick == 0
        tick += 1
        if first { return }                       // il primo giro serve solo da riferimento per le differenze

        // avvisi (con isteresi: contatori dei secondi sopra soglia)
        gpuHigh = (s.gpu?.utilization ?? 0) >= 0.97 ? gpuHigh + 1 : 0
        let slowest = s.analysis.map(\.fps).min()
        fpsLow = (slowest ?? targetFPS) < targetFPS * 0.8 ? fpsLow + 1 : 0
        var a: [PerfAlert] = []
        if !s.serviceRunning { a.append(PerfAlert(id: "servizio", level: .warn, text: "La sorveglianza è ferma: nessuna telecamera viene analizzata.")) }
        if let f = slowest, fpsLow >= 5 {
            a.append(PerfAlert(id: "fps", level: .warn, text: String(format: "L'analisi è in ritardo: %.1f fotogrammi al secondo invece di %.0f. Le persone vengono viste più tardi.", f, targetFPS)))
        } else if gpuHigh >= 30 {
            a.append(PerfAlert(id: "gpu", level: .warn, text: String(format: "Scheda grafica al %.0f%% da più di 30 secondi: l'analisi potrebbe rallentare.", (s.gpu?.utilization ?? 0) * 100)))
        }
        if s.mem.pressure >= 4 { a.append(PerfAlert(id: "ram", level: .crit, text: "Memoria quasi esaurita: il Mac sta rallentando. Chiudi qualche programma.")) }
        else if s.mem.pressure >= 2 { a.append(PerfAlert(id: "ram", level: .warn, text: "Memoria sotto pressione: il Mac potrebbe rallentare.")) }
        if let d = s.disk {
            let gb = Double(d.free) / 1e9
            if gb < minFreeGB { a.append(PerfAlert(id: "disco", level: .crit, text: String(format: "Disco quasi pieno (%.0f GB liberi). Sotto la riserva, con le telecamere accese, si cancellano i giorni più vecchi (mai oggi), ma solo se basta a tornare sopra la riserva; altrimenti non si cancella niente e devi liberare spazio tu (in Spazio su disco).", gb))) }
            else if gb < minFreeGB + 10 { a.append(PerfAlert(id: "disco", level: .warn, text: String(format: "Poco spazio sul disco: %.0f GB liberi. Sotto %.0f GB, con le telecamere accese, si cancellano i giorni più vecchi (mai oggi), ma solo se basta a tornare sopra; altrimenti non si cancella niente e devi liberare spazio tu.", gb, minFreeGB))) }
        }
        if s.thermal == .serious || s.thermal == .critical { a.append(PerfAlert(id: "caldo", level: s.thermal == .critical ? .crit : .warn, text: "Il Mac è molto caldo e sta riducendo la potenza: l'analisi può rallentare.")) }

        let snap = s, alerts = a
        DispatchQueue.main.async { [weak self] in self?.publish(snap, alerts) }
    }

    private func publish(_ s: PerfSnapshot, _ a: [PerfAlert]) {
        let cut = s.time.addingTimeInterval(-Self.window - 2)
        var h = history
        func add(_ k: String, _ v: Double) { h[k, default: []].append(PerfPoint(t: s.time, v: v)); h[k]!.removeAll { $0.t < cut } }
        add("cpu", s.cpuTotal * 100); add("gpu", (s.gpu?.utilization ?? 0) * 100)
        add("ram", Double(s.mem.used) / 1073741824)
        add("diskW", s.diskWrite / 1e6); add("diskR", s.diskRead / 1e6)
        add("netIn", s.netIn * 8 / 1e6); add("netOut", s.netOut * 8 / 1e6)
        add("svcCPU", s.serviceCPU / Double(max(s.cpuCores.count, 1)) * 100)   // % di tutto il Mac, come l'anello
        // un'unica transazione animata, lineare e lunga quanto l'intervallo: il grafico scorre senza scatti
        withAnimation(.linear(duration: 1.0)) { history = h; now = s }
        if a.map(\.id) != alerts.map(\.id) { withAnimation(.snappy) { alerts = a } } else { alerts = a }
    }
}
