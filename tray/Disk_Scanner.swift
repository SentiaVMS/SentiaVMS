import Foundation

// Scansione vera, in SOLA LETTURA, di una cartella delle registrazioni:
//   <radice>/<telecamera>/<AAAA>/<MM>/<GG>/<file>            -> registrazione continua
//   <radice>/<telecamera>/<AAAA>/<MM>/<GG>/EVENTS/<file>     -> eventi
//   <radice>/<telecamera>/<AAAA>/<MM>/<GG>/VEICOLI/<file>    -> eventi dei veicoli
//   <radice>/<telecamera>/CLIP/<file>, .../SCREENSHOT/<file> -> clip e screenshot (giorno dal nome, se no dalla data del file)
// La cartella del programma (`program`) non viene mai percorsa come telecamera: se ne misura solo la grandezza
// (insieme alla cartella del servizio, `service`).

enum DiscoScanner {
    static func onDisk(_ u: URL) -> Int64 {
        let v = try? u.resourceValues(forKeys: [.totalFileAllocatedSizeKey, .fileSizeKey])
        return Int64(v?.totalFileAllocatedSize ?? v?.fileSize ?? 0)
    }
    /// Somma di una cartella intera (file nascosti compresi). `cancelled` permette di interrompere.
    static func tree(_ u: URL, hidden: Bool = true, cancelled: () -> Bool = { false }) -> (Int64, Int) {
        var size: Int64 = 0, n = 0
        guard let en = FileManager.default.enumerator(at: u, includingPropertiesForKeys: [.totalFileAllocatedSizeKey, .isRegularFileKey],
                                                      options: hidden ? [] : [.skipsHiddenFiles]) else { return (0, 0) }
        for case let f as URL in en {
            if n % 512 == 0 && cancelled() { break }
            guard let v = try? f.resourceValues(forKeys: [.totalFileAllocatedSizeKey, .isRegularFileKey]), v.isRegularFile == true else { continue }
            size += Int64(v.totalFileAllocatedSize ?? 0); n += 1
        }
        return (size, n)
    }
    static func numericDirs(_ u: URL, _ digits: Int) -> [URL] {
        ((try? FileManager.default.contentsOfDirectory(at: u, includingPropertiesForKeys: [.isDirectoryKey])) ?? []).filter {
            let n = $0.lastPathComponent
            return n.count == digits && n.allSatisfy(\.isNumber) && (try? $0.resourceValues(forKeys: [.isDirectoryKey]).isDirectory) == true
        }
    }

    /// `known`: telecamere dell'elenco (nome -> attiva, giorni). Le cartelle senza telecamera compaiono con known = false.
    /// `service`: cartella del servizio (python, venv, modelli) da sommare a «Programma e modelli»; nil nelle prove.
    /// `analysis`: archivio dell'analisi (cartella_analisi, o <root>/FORENSE): misurato una volta sola, anche se sta
    /// dentro le registrazioni; su un altro disco se ne leggono anche spazio totale e libero.
    static func scan(root: URL, analysis: URL? = nil, program: URL?, service: URL? = nil, known: [DiscoCamera], minFreeGB: Double,
                     progress: (String) -> Void = { _ in }, cancelled: () -> Bool = { false }) -> DiscoScan {
        let fm = FileManager.default, cal = Calendar.current
        var s = DiscoScan(); s.minFreeGB = minFreeGB; s.cameras = known
        let root = root.standardizedFileURL, prog = program?.standardizedFileURL.path
        let foro = (analysis ?? root.appendingPathComponent("FORENSE")).standardizedFileURL
        if let v = try? root.resourceValues(forKeys: [.volumeTotalCapacityKey, .volumeAvailableCapacityKey]) {
            s.diskTotal = Int64(v.volumeTotalCapacity ?? 0); s.diskFree = Int64(v.volumeAvailableCapacity ?? 0)   // come il servizio (statfs)
        }
        let nameDay = DateFormatter(); nameDay.dateFormat = "yyyy-MM-dd"; nameDay.locale = Locale(identifier: "en_US_POSIX")
        var acc: [String: DiscoEntry] = [:]
        func add(_ cam: String, _ day: Date, _ kind: DiscoKind, _ bytes: Int64, _ files: Int, _ url: URL) {
            guard files > 0 else { return }
            let k = "\(cam)|\(day.timeIntervalSince1970)|\(kind.rawValue)"
            if acc[k] == nil { acc[k] = DiscoEntry(cam: cam, day: day, kind: kind, bytes: 0, files: 0) }
            acc[k]!.bytes += bytes; acc[k]!.files += files; acc[k]!.urls.append(url)
        }
        let cams = ((try? fm.contentsOfDirectory(at: root, includingPropertiesForKeys: [.isDirectoryKey], options: [.skipsHiddenFiles])) ?? [])
            .filter { $0.standardizedFileURL.path != prog && $0.standardizedFileURL.path != foro.path && $0.lastPathComponent != "FORENSE" && (try? $0.resourceValues(forKeys: [.isDirectoryKey]).isDirectory) == true }
        for cam in cams {
            if cancelled() { break }
            let name = cam.lastPathComponent; progress(name)
            var found = false
            for y in numericDirs(cam, 4) { for m in numericDirs(y, 2) { for d in numericDirs(m, 2) {
                var c = DateComponents(); c.year = Int(y.lastPathComponent); c.month = Int(m.lastPathComponent); c.day = Int(d.lastPathComponent)
                guard let day = cal.date(from: c) else { continue }
                found = true
                for f in (try? fm.contentsOfDirectory(at: d, includingPropertiesForKeys: [.isDirectoryKey, .totalFileAllocatedSizeKey])) ?? [] {
                    if f.lastPathComponent == "EVENTS" { let t = tree(f); add(name, day, .eventi, t.0, t.1, f) }
                    else if f.lastPathComponent == "VEICOLI" { let t = tree(f); add(name, day, .veicoli, t.0, t.1, f) }
                    else if (try? f.resourceValues(forKeys: [.isDirectoryKey]).isDirectory) == true { let t = tree(f); add(name, day, .continui, t.0, t.1, f) }
                    else if f.lastPathComponent != ".DS_Store" { add(name, day, .continui, onDisk(f), 1, f) }
                }
            } } }
            for (folder, kind) in [("CLIP", DiscoKind.clip), ("SCREENSHOT", .screenshot)] {
                let files = (try? fm.contentsOfDirectory(at: cam.appendingPathComponent(folder), includingPropertiesForKeys: [.contentModificationDateKey, .totalFileAllocatedSizeKey],
                                                         options: [.skipsHiddenFiles])) ?? []          // i «.nome.part» in scrittura sono nascosti
                for f in files {
                    var day: Date?
                    let n = f.lastPathComponent
                    if let r = n.range(of: #"\d{4}-\d{2}-\d{2}(?=_\d{2}-\d{2}-\d{2})"#, options: .regularExpression) { day = nameDay.date(from: String(n[r])) }
                    if day == nil { day = (try? f.resourceValues(forKeys: [.contentModificationDateKey]).contentModificationDate).map { cal.startOfDay(for: $0) } }
                    add(name, day ?? s.today, kind, onDisk(f), 1, f); found = true
                }
            }
            if found && !s.cameras.contains(where: { $0.name == name }) { s.cameras.append(DiscoCamera(name: name, active: false, keepDays: 1, known: false)) }
        }
        s.entries = Array(acc.values)
        if let program, !cancelled() { progress(L("Programma e modelli")); s.programBytes = tree(program, cancelled: cancelled).0 }
        // .venv e models di CODE sono collegamenti alla cartella del servizio (26/11) e l'enumeratore non li segue:
        // senza questa somma i GB di python, venv e modelli finirebbero in «Altro sul Mac». Mai contata due volte.
        if let service, !cancelled(), fm.fileExists(atPath: service.path) { s.programBytes += tree(service, cancelled: cancelled).0 }
        // archivio su un altro disco: si mostra a parte e non conta nel disco delle registrazioni
        if let a = volumeID(foro), let r = volumeID(root), !a.isEqual(r) {
            var u = foro
            while !fm.fileExists(atPath: u.path) && u.path != "/" { u = u.deletingLastPathComponent() }
            let v = try? u.resourceValues(forKeys: [.volumeTotalCapacityKey, .volumeAvailableCapacityKey, .volumeLocalizedNameKey])
            s.archive = DiscoArchiveDisk(path: foro.path, name: v?.volumeLocalizedName ?? "",
                                         total: Int64(v?.volumeTotalCapacity ?? 0), free: Int64(v?.volumeAvailableCapacity ?? 0))
        }
        if !cancelled(), fm.fileExists(atPath: foro.path) {
            progress(L("Analisi forense")); s.forensicBytes = tree(foro, cancelled: cancelled).0
            // le prove dell'indagine ruotano con le registrazioni (2/12): nessuna crescita senza tetto da prevedere
        }
        s.date = Date()
        return s
    }
}

/// Cartella del servizio (python, venv e modelli: .venv e models di CODE vi puntano), misurata con il programma.
let discoServiceDir = FileManager.default.homeDirectoryForCurrentUser.appendingPathComponent("Library/Application Support/SentiaVMS/servizio")
