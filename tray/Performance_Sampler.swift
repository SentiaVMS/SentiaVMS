import Foundation
import IOKit
import Darwin

/// Campionatori di sistema per la schermata "Prestazioni": solo letture, niente root, app non sandboxed.
/// Tutte le funzioni sono sincrone e vanno chiamate dalla coda del campionatore (mai dal thread principale).

// ---------------------------------------------------------------- sysctl

func perfSysctlInt(_ name: String) -> Int? {
    var v: Int64 = 0; var s = MemoryLayout<Int64>.size
    return sysctlbyname(name, &v, &s, nil, 0) == 0 ? Int(v) : nil
}
func perfSysctlString(_ name: String) -> String? {
    var s = 0
    guard sysctlbyname(name, nil, &s, nil, 0) == 0, s > 0 else { return nil }
    var b = [CChar](repeating: 0, count: s)
    guard sysctlbyname(name, &b, &s, nil, 0) == 0 else { return nil }
    return String(cString: b)
}

// ---------------------------------------------------------------- CPU

struct CoreTicks { var busy: UInt32; var idle: UInt32 }

/// Tick cumulativi per core (host_processor_info): l'uso e' la differenza fra due letture.
func cpuTicks() -> [CoreTicks] {
    var n: natural_t = 0; var info: processor_info_array_t?; var cnt: mach_msg_type_number_t = 0
    guard host_processor_info(mach_host_self(), PROCESSOR_CPU_LOAD_INFO, &n, &info, &cnt) == KERN_SUCCESS, let info else { return [] }
    defer { vm_deallocate(mach_task_self_, vm_address_t(bitPattern: info), vm_size_t(cnt) * vm_size_t(MemoryLayout<integer_t>.stride)) }
    return (0..<Int(n)).map { i in
        let b = i * Int(CPU_STATE_MAX)
        func t(_ s: Int32) -> UInt32 { UInt32(bitPattern: info[b + Int(s)]) }
        return CoreTicks(busy: t(CPU_STATE_USER) &+ t(CPU_STATE_SYSTEM) &+ t(CPU_STATE_NICE), idle: t(CPU_STATE_IDLE))
    }
}
func cpuUsage(_ a: [CoreTicks], _ b: [CoreTicks]) -> [Double] {
    guard a.count == b.count else { return [] }
    return zip(a, b).map { x, y in
        let busy = Double(y.busy &- x.busy), tot = busy + Double(y.idle &- x.idle)
        return tot > 0 ? busy / tot : 0
    }
}
/// "E" o "P" per ogni core logico, nell'ordine di host_processor_info (albero dei dispositivi; letto una volta).
func coreTypes() -> [String] {
    var out: [(Int, String)] = []; var it: io_iterator_t = 0
    let cpus = IORegistryEntryFromPath(kIOMainPortDefault, "IODeviceTree:/cpus")
    guard cpus != 0 else { return [] }
    defer { IOObjectRelease(cpus) }
    guard IORegistryEntryGetChildIterator(cpus, "IODeviceTree", &it) == KERN_SUCCESS else { return [] }
    defer { IOObjectRelease(it) }
    while case let s = IOIteratorNext(it), s != 0 {
        defer { IOObjectRelease(s) }
        func prop(_ k: String) -> Data? { IORegistryEntryCreateCFProperty(s, k as CFString, kCFAllocatorDefault, 0)?.takeRetainedValue() as? Data }
        guard let idData = prop("cpu-id"), idData.count >= 4 else { continue }
        let id = idData.withUnsafeBytes { Int($0.loadUnaligned(as: UInt32.self)) }
        let t = prop("cluster-type").map { String(decoding: $0.prefix { $0 != 0 }, as: UTF8.self) } ?? "P"
        out.append((id, t))
    }
    return out.sorted { $0.0 < $1.0 }.map(\.1)
}

// ---------------------------------------------------------------- GPU

struct GPUSample { var utilization: Double; var memoryInUse: UInt64; var name: String }

/// IOAccelerator -> PerformanceStatistics -> "Device Utilization %" (0-100) e memoria in uso.
func gpuSample() -> GPUSample? {
    var it: io_iterator_t = 0; var best: GPUSample?
    guard IOServiceGetMatchingServices(kIOMainPortDefault, IOServiceMatching("IOAccelerator"), &it) == KERN_SUCCESS else { return nil }
    defer { IOObjectRelease(it) }
    while case let s = IOIteratorNext(it), s != 0 {
        defer { IOObjectRelease(s) }
        guard let st = IORegistryEntryCreateCFProperty(s, "PerformanceStatistics" as CFString, kCFAllocatorDefault, 0)?.takeRetainedValue() as? [String: Any],
              let u = (st["Device Utilization %"] as? NSNumber)?.doubleValue else { continue }
        let model = (IORegistryEntryCreateCFProperty(s, "model" as CFString, kCFAllocatorDefault, 0)?.takeRetainedValue() as? String) ?? "GPU"
        let g = GPUSample(utilization: u / 100, memoryInUse: (st["In use system memory"] as? NSNumber)?.uint64Value ?? 0, name: model)
        if best == nil || g.utilization > best!.utilization { best = g }
    }
    return best
}

// ---------------------------------------------------------------- RAM

struct MemorySample {
    var total: UInt64 = 0, app: UInt64 = 0, wired: UInt64 = 0, compressed: UInt64 = 0, cached: UInt64 = 0, free: UInt64 = 0
    var swapUsed: UInt64 = 0, swapTotal: UInt64 = 0
    var pressure: Int = 1            // 1 normale, 2 avviso, 4 critica
    var used: UInt64 { app + wired + compressed }      // come "Memoria utilizzata" di Monitoraggio Attivita'
}
func memorySample() -> MemorySample? {
    var s = vm_statistics64(); var c = mach_msg_type_number_t(MemoryLayout<vm_statistics64>.stride / MemoryLayout<integer_t>.stride)
    let r = withUnsafeMutablePointer(to: &s) { $0.withMemoryRebound(to: integer_t.self, capacity: Int(c)) { host_statistics64(mach_host_self(), HOST_VM_INFO64, $0, &c) } }
    guard r == KERN_SUCCESS else { return nil }
    var ps: vm_size_t = 0; host_page_size(mach_host_self(), &ps)
    let page = UInt64(ps)
    var m = MemorySample()
    m.total = UInt64(perfSysctlInt("hw.memsize") ?? 0)
    m.app = UInt64(max(0, Int64(s.internal_page_count) - Int64(s.purgeable_count))) * page
    m.wired = UInt64(s.wire_count) * page
    m.compressed = UInt64(s.compressor_page_count) * page
    m.cached = (UInt64(s.external_page_count) + UInt64(s.purgeable_count)) * page
    m.free = UInt64(s.free_count) * page
    var sw = xsw_usage(); var sws = MemoryLayout<xsw_usage>.size
    if sysctlbyname("vm.swapusage", &sw, &sws, nil, 0) == 0 { m.swapUsed = sw.xsu_used; m.swapTotal = sw.xsu_total }
    var lvl: Int32 = 1; var ls = MemoryLayout<Int32>.size
    if sysctlbyname("kern.memorystatus_vm_pressure_level", &lvl, &ls, nil, 0) == 0 { m.pressure = Int(lvl) }
    return m
}

// ---------------------------------------------------------------- disco

struct DiskSpace { var total: Int64; var free: Int64; var volume: String }
func diskSpace(_ folder: URL) -> DiskSpace? {
    // spazio libero come lo vede il servizio (statfs), lo stesso di «Spazio su disco»
    guard let v = try? folder.resourceValues(forKeys: [.volumeAvailableCapacityKey, .volumeTotalCapacityKey, .volumeNameKey]) else { return nil }
    return DiskSpace(total: Int64(v.volumeTotalCapacity ?? 0), free: Int64(v.volumeAvailableCapacity ?? 0), volume: v.volumeName ?? "")
}
/// Driver del disco fisico su cui sta la cartella (si risale da IOMedia del volume fino a IOBlockStorageDriver).
/// Da chiamare una volta; il chiamante rilascia con IOObjectRelease.
func physicalDiskDriver(forPath path: String) -> io_registry_entry_t {
    var sf = statfs(); guard statfs(path, &sf) == 0 else { return 0 }
    let dev = withUnsafePointer(to: &sf.f_mntfromname) { $0.withMemoryRebound(to: CChar.self, capacity: Int(MAXPATHLEN)) { String(cString: $0) } }
    var e = IOServiceGetMatchingService(kIOMainPortDefault, IOBSDNameMatching(kIOMainPortDefault, 0, dev.replacingOccurrences(of: "/dev/", with: "")))
    var hops = 0
    while e != 0, hops < 40 {
        if IOObjectConformsTo(e, "IOBlockStorageDriver") != 0 { return e }
        var p: io_registry_entry_t = 0
        let r = IORegistryEntryGetParentEntry(e, kIOServicePlane, &p)
        IOObjectRelease(e); e = r == KERN_SUCCESS ? p : 0; hops += 1
    }
    return 0
}
/// Byte letti e scritti dall'accensione (cumulativi).
func diskBytes(_ driver: io_registry_entry_t) -> (read: UInt64, written: UInt64)? {
    guard driver != 0, let st = IORegistryEntryCreateCFProperty(driver, "Statistics" as CFString, kCFAllocatorDefault, 0)?.takeRetainedValue() as? [String: Any] else { return nil }
    return ((st["Bytes (Read)"] as? NSNumber)?.uint64Value ?? 0, (st["Bytes (Write)"] as? NSNumber)?.uint64Value ?? 0)
}

// ---------------------------------------------------------------- rete

/// Byte ricevuti e inviati (cumulativi, 64 bit) sommati sulle interfacce fisiche "en*" (sysctl NET_RT_IFLIST2).
func networkBytes() -> (rx: UInt64, tx: UInt64)? {
    var mib: [Int32] = [CTL_NET, PF_ROUTE, 0, 0, NET_RT_IFLIST2, 0]; var len = 0
    guard sysctl(&mib, 6, nil, &len, nil, 0) == 0, len > 0 else { return nil }
    var buf = [UInt8](repeating: 0, count: len)
    guard sysctl(&mib, 6, &buf, &len, nil, 0) == 0 else { return nil }
    var rx: UInt64 = 0, tx: UInt64 = 0, off = 0
    buf.withUnsafeBytes { p in
        while off + MemoryLayout<if_msghdr>.size <= len {
            let h = p.loadUnaligned(fromByteOffset: off, as: if_msghdr.self)
            if Int32(h.ifm_type) == RTM_IFINFO2, off + MemoryLayout<if_msghdr2>.size <= len {
                let m = p.loadUnaligned(fromByteOffset: off, as: if_msghdr2.self)
                var nm = [CChar](repeating: 0, count: Int(IF_NAMESIZE))
                if if_indextoname(UInt32(m.ifm_index), &nm) != nil, String(cString: nm).hasPrefix("en") {
                    rx &+= m.ifm_data.ifi_ibytes; tx &+= m.ifm_data.ifi_obytes
                }
            }
            if h.ifm_msglen == 0 { break }
            off += Int(h.ifm_msglen)
        }
    }
    return (rx, tx)
}

// ---------------------------------------------------------------- processi del servizio

struct ProcUsage { var cpuNs: UInt64; var footprint: UInt64 }
struct ServiceProcess { var pid: pid_t; var name: String }

private let timebase: mach_timebase_info_data_t = { var t = mach_timebase_info_data_t(); mach_timebase_info(&t); return t }()

func procUsage(_ pid: pid_t) -> ProcUsage? {
    var r = rusage_info_v4()
    let rc = withUnsafeMutablePointer(to: &r) { $0.withMemoryRebound(to: rusage_info_t?.self, capacity: 1) { proc_pid_rusage(pid, RUSAGE_INFO_V4, $0) } }
    guard rc == 0 else { return nil }
    // ri_user_time/ri_system_time sono in unita' mach (su Apple Silicon 125/3 ns): vanno convertite
    let ns = (r.ri_user_time + r.ri_system_time) * UInt64(timebase.numer) / UInt64(timebase.denom)
    return ProcUsage(cpuNs: ns, footprint: r.ri_phys_footprint)
}
private func procArgs(_ pid: pid_t) -> [String] {
    var mib: [Int32] = [CTL_KERN, KERN_PROCARGS2, pid]; var size = 0
    guard sysctl(&mib, 3, nil, &size, nil, 0) == 0, size > 4 else { return [] }
    var buf = [UInt8](repeating: 0, count: size)
    guard sysctl(&mib, 3, &buf, &size, nil, 0) == 0, size > 4 else { return [] }
    let argc = buf.withUnsafeBytes { Int($0.loadUnaligned(as: Int32.self)) }
    let parts = buf[4..<size].split(separator: 0, omittingEmptySubsequences: true).map { String(decoding: $0, as: UTF8.self) }
    return Array(parts.dropFirst().prefix(argc))
}
private func procName(_ pid: pid_t) -> String { var b = [CChar](repeating: 0, count: 256); proc_name(pid, &b, 256); return String(cString: b) }
private func procParent(_ pid: pid_t) -> pid_t {
    var i = proc_bsdinfo()
    return proc_pidinfo(pid, PROC_PIDTBSDINFO, 0, &i, Int32(MemoryLayout<proc_bsdinfo>.size)) > 0 ? pid_t(i.pbi_ppid) : -1
}
/// Il python che esegue `<scriptPath>` (recorder.py del servizio) e tutti i suoi discendenti (ffmpeg, caffeinate...).
func serviceProcesses(scriptPath: String) -> [ServiceProcess] {
    let n = proc_listallpids(nil, 0)
    var pids = [pid_t](repeating: 0, count: Int(n) + 64)
    let m = proc_listallpids(&pids, Int32(pids.count * MemoryLayout<pid_t>.size))
    pids = Array(pids.prefix(Int(max(m, 0))))
    let names = Dictionary(uniqueKeysWithValues: pids.map { ($0, procName($0)) })
    let roots = pids.filter { (names[$0] ?? "").lowercased().hasPrefix("python") && procArgs($0).contains(scriptPath) }
    guard !roots.isEmpty else { return [] }
    let parent = Dictionary(uniqueKeysWithValues: pids.map { ($0, procParent($0)) })
    var out = roots, frontier = Set(roots)
    while !frontier.isEmpty {
        let next = pids.filter { frontier.contains(parent[$0] ?? -1) && !out.contains($0) }
        out += next; frontier = Set(next)
    }
    return out.map { ServiceProcess(pid: $0, name: names[$0] ?? "") }
}

// ---------------------------------------------------------------- temperatura (API privata IOHID) e potenza (SMC)

@_silgen_name("IOHIDEventSystemClientCreate") private func IOHIDEventSystemClientCreate(_ a: CFAllocator?) -> Unmanaged<AnyObject>?
@_silgen_name("IOHIDEventSystemClientSetMatching") private func IOHIDEventSystemClientSetMatching(_ c: AnyObject, _ m: CFDictionary) -> Int32
@_silgen_name("IOHIDEventSystemClientCopyServices") private func IOHIDEventSystemClientCopyServices(_ c: AnyObject) -> Unmanaged<CFArray>?
@_silgen_name("IOHIDServiceClientCopyProperty") private func IOHIDServiceClientCopyProperty(_ s: AnyObject, _ k: CFString) -> Unmanaged<CFTypeRef>?
@_silgen_name("IOHIDServiceClientCopyEvent") private func IOHIDServiceClientCopyEvent(_ s: AnyObject, _ type: Int64, _ opt: Int32, _ ts: Int64) -> Unmanaged<AnyObject>?
@_silgen_name("IOHIDEventGetFloatValue") private func IOHIDEventGetFloatValue(_ e: AnyObject, _ field: Int32) -> Double

/// Sensori di temperatura del chip ("PMU tdie*"): il client e l'elenco si creano una volta, poi si legge il massimo.
final class TemperatureReader {
    private var client: AnyObject?
    private var sensors: [AnyObject] = []
    init() {
        guard let c = IOHIDEventSystemClientCreate(kCFAllocatorDefault)?.takeRetainedValue() else { return }
        client = c
        _ = IOHIDEventSystemClientSetMatching(c, ["PrimaryUsagePage": 0xff00, "PrimaryUsage": 5] as CFDictionary)
        let all = (IOHIDEventSystemClientCopyServices(c)?.takeRetainedValue() as? [AnyObject]) ?? []
        sensors = all.filter { ((IOHIDServiceClientCopyProperty($0, "Product" as CFString)?.takeRetainedValue() as? String) ?? "").contains("tdie") }
        if sensors.isEmpty { sensors = all }
    }
    /// Temperatura massima in °C, nil se i sensori non rispondono.
    func maxCelsius() -> Double? {
        var best: Double?
        for s in sensors {
            guard let e = IOHIDServiceClientCopyEvent(s, 15, 0, 0)?.takeRetainedValue() else { continue }   // 15 = temperatura
            let v = IOHIDEventGetFloatValue(e, 15 << 16)
            if v > 0 && v < 130 && v > (best ?? 0) { best = v }
        }
        return best
    }
}

private struct SMCVers { var major: UInt8 = 0, minor: UInt8 = 0, build: UInt8 = 0, reserved: UInt8 = 0; var release: UInt16 = 0 }
private struct SMCPLimit { var version: UInt16 = 0, length: UInt16 = 0; var cpu: UInt32 = 0, gpu: UInt32 = 0, mem: UInt32 = 0 }
private struct SMCKeyInfo { var dataSize: UInt32 = 0; var dataType: UInt32 = 0; var dataAttributes: UInt8 = 0 }
private struct SMCParam {
    var key: UInt32 = 0; var vers = SMCVers(); var pLimit = SMCPLimit(); var keyInfo = SMCKeyInfo()
    var padding: UInt16 = 0; var result: UInt8 = 0; var status: UInt8 = 0; var data8: UInt8 = 0; var data32: UInt32 = 0
    var bytes: (UInt64, UInt64, UInt64, UInt64) = (0, 0, 0, 0)
}
/// AppleSMC in sola lettura: "PSTR" = potenza assorbita dal Mac (W), "F0Ac" = giri della ventola.
final class SMCReader {
    private var conn: io_connect_t = 0
    private var sizes: [String: (UInt32, UInt32)] = [:]
    init?() {
        let s = IOServiceGetMatchingService(kIOMainPortDefault, IOServiceMatching("AppleSMC"))
        guard s != 0 else { return nil }
        defer { IOObjectRelease(s) }
        guard IOServiceOpen(s, mach_task_self_, 0, &conn) == KERN_SUCCESS else { return nil }
    }
    deinit { IOServiceClose(conn) }
    private func fourCC(_ s: String) -> UInt32 { s.utf8.reduce(0) { $0 << 8 | UInt32($1) } }
    private func call(_ inp: inout SMCParam) -> SMCParam? {
        var out = SMCParam(); var size = MemoryLayout<SMCParam>.stride
        return IOConnectCallStructMethod(conn, 2, &inp, MemoryLayout<SMCParam>.stride, &out, &size) == KERN_SUCCESS && out.result == 0 ? out : nil
    }
    func read(_ key: String) -> Double? {
        if sizes[key] == nil {
            var i = SMCParam(); i.key = fourCC(key); i.data8 = 9
            guard let info = call(&i) else { return nil }
            sizes[key] = (info.keyInfo.dataSize, info.keyInfo.dataType)
        }
        guard let (size, type) = sizes[key] else { return nil }
        var r = SMCParam(); r.key = fourCC(key); r.keyInfo.dataSize = size; r.data8 = 5
        guard let o = call(&r) else { return nil }
        return withUnsafeBytes(of: o.bytes) { b in
            if type == fourCC("flt "), size == 4 { return Double(b.loadUnaligned(as: Float32.self)) }
            if type == fourCC("ui8 "), size == 1 { return Double(b[0]) }
            return nil
        }
    }
}

// ---------------------------------------------------------------- stato dell'analisi dal log

struct AnalysisLine { var camera: String; var fps: Double; var ms: Double; var time: Date }

/// Ultima riga "analisi: X fotogrammi/s, N ms ciascuno" per camera, dagli ultimi 64 kB di recorder.log.
func analysisFromLog(_ log: URL) -> [AnalysisLine] {
    guard let h = try? FileHandle(forReadingFrom: log) else { return [] }
    defer { try? h.close() }
    let size = (try? h.seekToEnd()) ?? 0
    try? h.seek(toOffset: size > 65536 ? size - 65536 : 0)
    let text = String(decoding: (try? h.readToEnd()) ?? Data(), as: UTF8.self)
    let df = DateFormatter(); df.locale = Locale(identifier: "en_US_POSIX"); df.dateFormat = "yyyy-MM-dd HH:mm:ss"
    guard let re = try? NSRegularExpression(pattern: #"^(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d),\d+ \w+ \[(.+?)\] analisi: ([\d.]+) fotogrammi/s, ([\d.]+) ms"#, options: .anchorsMatchLines) else { return [] }
    var last: [String: AnalysisLine] = [:]
    for m in re.matches(in: text, range: NSRange(text.startIndex..., in: text)) {
        func g(_ i: Int) -> String { String(text[Range(m.range(at: i), in: text)!]) }
        if let d = df.date(from: g(1)) { last[g(2)] = AnalysisLine(camera: g(2), fps: Double(g(3)) ?? 0, ms: Double(g(4)) ?? 0, time: d) }
    }
    return last.values.sorted { $0.camera < $1.camera }
}
