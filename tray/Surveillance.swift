import AppKit
import SwiftUI

/// Avviare e fermare la sorveglianza scegliendo le telecamere (progetto di Fable, SORVEGLIANZA.md; scelte dell'autore
/// 20/11; un solo sottomenu «Telecamere» dal 26/11). Spegnere spegne solo le telecamere: il programma resta acceso, il bot Telegram risponde sempre.
/// I cambi passano da sorveglianza.py (stesso codice del bot): scrive solo "attiva" e avvisa su Telegram; il servizio
/// mette in uso da solo le telecamere cambiate (senza ripartire).

/// Telecamera fisica (gli obiettivi della stessa camera insieme).
struct PhysCam {
    let name: String
    var place: String          // "interna" / "esterna" / ""
    var on: Bool
    var ready: Bool
    /// almeno un obiettivo acceso registra o analizza (= sorveglianza.physical «efficace»); vale anche se la tiene una
    /// programmazione in corso
    var works = false
}

func physicalCameras(_ root: JNode?) -> [PhysCam] {
    var out: [PhysCam] = []
    for c in root?.child("telecamere")?.children ?? [] {
        guard let n = c.child("nome")?.text, !n.isEmpty else { continue }
        let key = n.range(of: lensSuffixPattern, options: .regularExpression) != nil ? cameraBaseName(n) : n
        let url = c.child("url")?.text ?? ""
        let ready = !url.isEmpty && !url.contains("INSERISCI")
        let on = c.child("attiva")?.flag ?? false
        let place = c.child("posizione")?.text ?? ""
        // come il servizio (sorveglianza.physical, versione 2): accesa con un indirizzo locale = sempre in analisi
        // programmazione in corso: runningScheduleInfo si tocca solo dal thread principale (le Prestazioni contano
        // le camere da un'altra coda: li' resta il solo config)
        let works = on && ((c.child("registrazione_continua")?.flag ?? true) || !url.isEmpty || c.child("input_args") != nil
                           || (Thread.isMainThread && scheduleKeeping(key, root) != nil))
        if let i = out.firstIndex(where: { $0.name == key }) {
            if out[i].place.isEmpty { out[i].place = place }
            out[i].on = out[i].on || on
            out[i].ready = out[i].ready && ready
            out[i].works = out[i].works || works
        } else {
            out.append(PhysCam(name: key, place: place, on: on, ready: ready, works: works))
        }
    }
    return out
}

/// Programmazione in corso: id (per «Interrompi»), nome e fine ("AAAA-MM-GGTHH:MM"; endless = senza fine).
struct RunningSchedule: Equatable { let id: String; let name: String; let end: String?; var endless = false }
/// Programmazioni in corso, lette da programmazioni.py al massimo una volta al minuto, in sottofondo.
var runningScheduleInfo: [RunningSchedule] = []
/// Nomi delle programmazioni in corso (svuotarlo toglie anche i dettagli).
var runningSchedules: [String] {
    get { runningScheduleInfo.map(\.name) }
    set { runningScheduleInfo = runningScheduleInfo.filter { newValue.contains($0.name) } }
}
private var schedulesFetched = Date.distantPast
func refreshRunningSchedules(_ then: @escaping () -> Void) {
    guard Date().timeIntervalSince(schedulesFetched) > 60 else { return }
    schedulesFetched = Date()
    runAppScript("programmazioni.py", ["--stato"]) { obj in
        // risposta non valida (file in scrittura, errore dello script): resta lo stato di prima, si riprova fra ~10 s
        guard let list = (obj as? [String: Any])?["programmazioni"] as? [[String: Any]] else {
            schedulesFetched = Date().addingTimeInterval(-50)
            return
        }
        let now = list.filter { $0["in_corso"] as? Bool == true }.compactMap { d -> RunningSchedule? in
            guard let n = d["nome"] as? String else { return nil }
            return RunningSchedule(id: d["id"] as? String ?? "", name: n, end: d["fine"] as? String,
                                   endless: d["senza_fine"] as? Bool ?? false)
        }
        if now != runningScheduleInfo { runningScheduleInfo = now; then() }
    }
}

/// "fino alle 06:30" / "fino a domani alle 06:30" / "fino al 24/12 alle 06:30" / "senza fine" (come programmazioni.until).
func scheduleUntil(_ iso: String?, endless: Bool = false) -> String {
    if endless { return L("senza fine") }
    let f = DateFormatter(); f.dateFormat = "yyyy-MM-dd'T'HH:mm"; f.locale = Locale(identifier: "en_US_POSIX")
    guard let iso, let d = f.date(from: iso) else { return "" }
    let t = DateFormatter(); t.dateFormat = "HH:mm"
    let cal = Calendar.current
    if cal.isDateInToday(d) { return L("fino alle %@", t.string(from: d)) }
    if cal.isDateInTomorrow(d) { return L("fino a domani alle %@", t.string(from: d)) }
    let g = DateFormatter(); g.dateFormat = "dd/MM"
    return L("fino al %@ alle %@", g.string(from: d), t.string(from: d))
}

/// «Nome» seguito dalla fine, se si conosce ("«Notte» fino alle 06:30").
func scheduleLabel(_ s: RunningSchedule) -> String {
    let u = scheduleUntil(s.end, endless: s.endless)
    return "«\(s.name)»" + (u.isEmpty ? "" : " " + u)
}

/// Programmazione in corso che tiene accesa la telecamera fisica (camere elencate nella programmazione del config).
func scheduleKeeping(_ cam: String, _ root: JNode?) -> RunningSchedule? {
    runningScheduleInfo.first { s in
        let p = root?.child("programmazioni")?.children.first { $0.child("id")?.text == s.id }
        return (p?.child("telecamere")?.children.map(\.text) ?? []).contains(cam)
    }
}

/// Telegram configurato come lo controlla il servizio (telegram.configured): senza, il bot non risponde.
func telegramCommandsOn(_ root: JNode?) -> Bool {
    guard let t = root?.child("notifiche_telegram") else { return false }
    let tok = (t.child("bot_token")?.text ?? "").trimmingCharacters(in: .whitespaces)
    return !tok.isEmpty && !tok.contains("INSERISCI") && !(t.child("utenti")?.children.isEmpty ?? true)
}

/// Un cambio di telecamere dalla barra alla volta (la conferma arriva dopo la lettura di /carico, in sottofondo).
private var applyingSurveillance = false

extension App {
    /// Prima e seconda riga di stato del menu.
    func surveillanceStatus(_ cams: [PhysCam], running: Bool) -> (String, String) {
        let usable = cams.filter(\.ready)
        // il servizio gira finche' gira l'app (fase 4): fermo solo per poco, mentre riparte da solo
        if !running { return (L("◌ Il programma sta ripartendo…"), "   " + L("La sorveglianza e i comandi da Telegram riprendono da soli fra pochi secondi")) }
        if cams.isEmpty { return (L("○ Nessuna telecamera"), "   " + L("Aggiungine una dalle Impostazioni")) }
        // contano solo le accese che registrano o riconoscono (il servizio ignora le altre: solo Live view)
        let on = usable.filter { $0.on && $0.works }.count
        let idle = usable.filter { $0.on && !$0.works }.map(\.name)
        let idleText = idle.isEmpty ? "" : idle.count == 1 ? L("%@ accesa ma non registra e non riconosce", idle[0])
            : L("%@ accese ma non registrano e non riconoscono", idle.joined(separator: ", "))
        let prog = runningSchedules.isEmpty ? "" : "   " + L("Programmazione in corso: %@", runningSchedules.map { "«\($0)»" }.joined(separator: ", "))
        if on == 0 {
            if !runningSchedules.isEmpty { return (L("● Sorveglianza attiva per programmazione"), prog) }
            return (L("○ Sorveglianza ferma"), "   " + (idleText.isEmpty ? L("Nessuna telecamera accesa") : idleText))
        }
        var parts: [String] = []
        for (p, t) in [("esterna", L("Esterne")), ("interna", L("Interne"))] {
            let g = usable.filter { $0.place == p }
            if !g.isEmpty { parts.append(L("%@ %lld di %lld", t, g.filter { $0.on && $0.works }.count, g.count)) }
        }
        let other = usable.filter { $0.place != "interna" && $0.place != "esterna" }
        if !other.isEmpty { parts.append(L("Altre %lld di %lld", other.filter { $0.on && $0.works }.count, other.count)) }
        if !idleText.isEmpty { parts.append(idleText) }
        return (on == 1 ? L("● Sorveglianza attiva su 1 telecamera") : L("● Sorveglianza attiva su %lld telecamere", on), "   " + parts.joined(separator: " · "))
    }

    /// Sottomenu «Telecamere» (decisione dell'autore 26/11, al posto dei due Avvia/Ferma): in cima «Accendi …» e
    /// «Spegni …» (solo i gruppi che cambiano qualcosa), poi le telecamere con la spunta = accesa (clic = accende o
    /// spegne quella), «Scegli le telecamere…» e le programmazioni in corso da interrompere.
    /// Ogni cambio passa da applySurveillance (conferma a ogni spegnimento, avviso di cio' che e' in corso).
    /// root: config per riconoscere le telecamere tenute accese da una programmazione (nil = solo il file).
    /// running: programma acceso; da spento si puo' solo accendere (sorveglianza.py accende anche il programma).
    func buildCamerasMenu(_ cams: [PhysCam], root: JNode? = nil, running: Bool) -> NSMenu {
        let m = NSMenu()
        m.autoenablesItems = false
        let usable = cams.filter(\.ready)
        let est = usable.filter { $0.place == "esterna" }, int = usable.filter { $0.place == "interna" }
        var groups: [(String, [PhysCam])] = []
        if !usable.isEmpty { groups.append((L("tutte"), usable)) }
        if !est.isEmpty && est.count != usable.count { groups.append((L("le esterne"), est)) }
        if !int.isEmpty && int.count != usable.count { groups.append((L("le interne"), int)) }
        var top = 0
        for start in [true, false] where start || running {
            for (title, list) in groups {
                let changes = list.filter { $0.on != start }
                if changes.isEmpty { continue }           // solo le voci che cambiano qualcosa
                // il numero dice quante cambiano davvero (se non cambiano tutte)
                let n = changes.count
                let suffix = n == list.count ? "(\(n))" : (start ? L("(%lld da accendere su %lld)", n, list.count) : L("(%lld da spegnere su %lld)", n, list.count))
                // spegnimento sempre con conferma (applySurveillance)
                let i = NSMenuItem(title: start ? L("Accendi %@ %@", title, suffix) : L("Spegni %@ %@", title, suffix),
                                   action: #selector(surveillanceGroup(_:)), keyEquivalent: "")
                i.target = self
                i.representedObject = ["start": start, "names": list.map(\.name)] as [String: Any]
                m.addItem(i)
                top += 1
            }
        }
        if top > 0 { m.addItem(.separator()) }
        for (place, title) in [("esterna", L("ESTERNE")), ("interna", L("INTERNE")), ("", L("SENZA POSIZIONE"))] {
            let list = cams.filter { place.isEmpty ? ($0.place != "interna" && $0.place != "esterna") : $0.place == place }
            if list.isEmpty { continue }
            let h = NSMenuItem(title: title, action: nil, keyEquivalent: "")
            h.isEnabled = false
            h.attributedTitle = NSAttributedString(string: title, attributes: [.font: NSFont.systemFont(ofSize: 11, weight: .semibold),
                                                                               .foregroundColor: NSColor.secondaryLabelColor])
            m.addItem(h)
            for c in list {
                if !c.ready {
                    let i = NSMenuItem(title: L("%@ — da completare…", c.name), action: #selector(openCameraCard(_:)), keyEquivalent: "")
                    i.target = self; i.representedObject = c.name
                    m.addItem(i)
                    continue
                }
                // spenta nel file ma accesa da una programmazione in corso: spuntata; il clic interrompe la programmazione
                if !c.on, let kept = scheduleKeeping(c.name, root) {
                    let can = running && !kept.id.isEmpty
                    let i = NSMenuItem(title: L("%@ — accesa dalla programmazione %@", c.name, scheduleLabel(kept)) + (can ? "…" : ""),
                                       action: can ? #selector(interruptSchedule(_:)) : nil, keyEquivalent: "")
                    i.target = self
                    i.state = .on
                    i.representedObject = ["id": kept.id, "name": kept.name, "end": kept.end ?? ""]
                    i.isEnabled = can
                    m.addItem(i)
                    continue
                }
                let i = NSMenuItem(title: c.name, action: #selector(surveillanceGroup(_:)), keyEquivalent: "")
                i.target = self
                i.state = c.on ? .on : .off                 // spunta = accesa adesso
                i.isEnabled = !c.on || running              // clic = accende o spegne quella (da spento: solo accendere)
                i.toolTip = c.on ? L("Clic per spegnerla (chiede conferma)") : L("Clic per accenderla")
                i.representedObject = ["start": !c.on, "names": [c.name]] as [String: Any]
                m.addItem(i)
            }
        }
        m.addItem(.separator())
        let ch = NSMenuItem(title: L("Scegli le telecamere…"), action: #selector(openCameraChooser), keyEquivalent: "")
        ch.target = self
        ch.isEnabled = !usable.isEmpty
        m.addItem(ch)
        // con una programmazione in corso le sue telecamere restano accese anche spente qui: si ferma da questa voce
        if running && !runningScheduleInfo.isEmpty {
            m.addItem(.separator())
            for s in runningScheduleInfo {
                let i = NSMenuItem(title: L("Interrompi la programmazione «%@»…", s.name), action: #selector(interruptSchedule(_:)), keyEquivalent: "")
                i.target = self
                i.representedObject = ["id": s.id, "name": s.name, "end": s.end ?? ""]
                i.isEnabled = !s.id.isEmpty
                m.addItem(i)
            }
        }
        return m
    }

    /// «Interrompi la programmazione «X»…»: conferma (come ogni spegnimento), poi programmazioni.py --interrompi.
    /// Il servizio riparte con le impostazioni normali entro mezzo minuto (controllo delle programmazioni).
    @objc func interruptSchedule(_ sender: NSMenuItem) {
        guard let info = sender.representedObject as? [String: String], let id = info["id"], !id.isEmpty else { return }
        let name = info["name"] ?? ""
        // senza fine e «ogni giorno, tutto il giorno»: l'interruzione decade a mezzanotte (programmazioni.stop_until_midnight)
        let endless = runningScheduleInfo.first { $0.id == id }?.endless ?? false
        let midnight = endless && scheduleStopsAtMidnight(readConfigRoot()?.child("programmazioni")?.children.first { $0.child("id")?.text == id })
        let a = NSAlert()
        a.messageText = L("Interrompere la programmazione «%@»?", name)
        a.informativeText = L("Le sue telecamere tornano alle loro impostazioni normali entro 30 secondi circa: quelle spente non registrano e non fanno scattare notifiche, allarme o automazioni.") + " "
            + (midnight ? L("La programmazione non ha una fine: l'interruzione vale fino a mezzanotte, poi riparte da sola.")
                        : L("La programmazione ripartirà la prossima volta."))
        a.addButton(withTitle: L("Interrompi"))
        a.addButton(withTitle: L("Annulla"))
        NSApp.activate(ignoringOtherApps: true)
        guard a.runModal() == .alertFirstButtonReturn else { return }
        runAppScript("programmazioni.py", ["--interrompi", id]) { [weak self] obj in
            let d = obj as? [String: Any]
            if (d?["ok"] as? Bool) != true {
                self?.alert(L("Programmazione non interrotta"),
                            (d?["errore"] as? String).map { $0 + "." } ?? scriptErrorText("programmazioni.py") ?? L("Riprova."))
            }
            schedulesFetched = .distantPast      // rilegge subito lo stato delle programmazioni
            self?.refresh()
        }
    }

    @objc func openCameraChooser() {
        let all = physicalCameras(readConfigRoot())
        let cams = all.filter(\.ready)
        let todo = all.filter { !$0.ready }.map(\.name)       // da completare: escluse, ma si dice quali sono
        chooserWindow?.close()
        // altezza secondo il numero di telecamere e di gruppi (al massimo l'80% dello schermo), ridimensionabile
        let groups = [cams.contains { $0.place == "esterna" }, cams.contains { $0.place == "interna" },
                      cams.contains { $0.place != "esterna" && $0.place != "interna" }].filter { $0 }.count
        let h = min(max(460, CGFloat(230 + 44 * cams.count + 40 * groups)), NSScreen.main.map { $0.visibleFrame.height * 0.8 } ?? 700)
        let w = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 420, height: h), styleMask: [.titled, .closable, .resizable],
                         backing: .buffered, defer: false)
        w.title = L("Scegli le telecamere")
        w.isReleasedWhenClosed = false
        let hc = NSHostingController(rootView: CameraChooserView(cams: cams, height: h, apply: { [weak self, weak w] change in
            w?.close()
            self?.applySurveillance(change)
        }, cancel: { [weak w] in w?.close() }, todo: todo, openTodo: { [weak self, weak w] name in
            w?.close()
            self?.openCameraNamed(name)
        }))
        hc.sizingOptions = [.minSize]     // la finestra resta della misura scelta e si puo' ingrandire
        w.contentViewController = hc
        w.setContentSize(NSSize(width: 420, height: h))
        w.center()
        chooserWindow = w
        NSApp.activate(ignoringOtherApps: true)
        w.makeKeyAndOrderFront(nil)
    }

    @objc func openCameraCard(_ sender: NSMenuItem) {
        guard let name = sender.representedObject as? String else { return }
        openCameraNamed(name)
    }

    /// Scheda della telecamera fisica nelle Impostazioni (per una a piu' obiettivi il primo obiettivo).
    func openCameraNamed(_ name: String) {
        let root = readConfigRoot()
        let first = root?.child("telecamere")?.children.first {
            let n = $0.child("nome")?.text ?? ""
            return n == name || cameraBaseName(n) == name
        }?.child("nome")?.text
        settings.show(camera: first ?? name)
    }

    @objc func surveillanceGroup(_ sender: NSMenuItem) {
        guard let info = sender.representedObject as? [String: Any], let start = info["start"] as? Bool,
              let names = info["names"] as? [String] else { return }
        // Impostazioni aperte con modifiche non salvate: un Salva dopo cancellerebbe il cambio
        if settings.model?.dirty == true {
            let a = NSAlert()
            a.messageText = L("Hai modifiche non salvate nelle Impostazioni")
            a.informativeText = L("Salvale o annullale prima di cambiare le telecamere da qui.")
            a.addButton(withTitle: L("Apri Impostazioni"))
            a.addButton(withTitle: L("Annulla"))
            NSApp.activate(ignoringOtherApps: true)
            if a.runModal() == .alertFirstButtonReturn { settings.show() }
            return
        }
        applySurveillance(Dictionary(uniqueKeysWithValues: names.map { ($0, start) }))
    }

    /// Applica un cambio (nome fisico -> accesa): conferma a ogni spegnimento (scelta dell'autore), poi sorveglianza.py
    /// (scrive e avvisa su Telegram). Nessun avviso «in corso» (2/12, l'autore): il servizio mette in uso il cambio da
    /// solo, ogni telecamera spenta appena finisce l'evento in corso; le altre non si fermano.
    func applySurveillance(_ change: [String: Bool]) {
        guard !applyingSurveillance else { return }
        if settings.model?.dirty == true {
            let a = NSAlert()
            a.messageText = L("Hai modifiche non salvate nelle Impostazioni")
            a.informativeText = L("Salvale o annullale prima di cambiare le telecamere da qui.")
            a.addButton(withTitle: L("Apri Impostazioni"))
            a.addButton(withTitle: L("Annulla"))
            NSApp.activate(ignoringOtherApps: true)
            if a.runModal() == .alertFirstButtonReturn { settings.show() }
            return
        }
        let root = readConfigRoot()
        let cams = physicalCameras(root).filter(\.ready)
        let real = change.filter { k, v in cams.first { $0.name == k }.map { $0.on != v } ?? false }
        guard !real.isEmpty else { return }
        applyingSurveillance = true
        defer { applyingSurveillance = false }
        confirmSurveillance(real, cams: cams, root: root)
    }

    /// Conferma degli spegnimenti ed esecuzione del cambio.
    private func confirmSurveillance(_ real: [String: Bool], cams: [PhysCam], root: JNode?) {
        let after = cams.map { real[$0.name] ?? $0.on }
        let off = cams.filter { $0.on && real[$0.name] == false }.map(\.name)
        // spente qui ma tenute accese da una programmazione in corso (programmazioni.overlay nel servizio)
        let kept = off.compactMap { n in scheduleKeeping(n, root).map { (n, $0) } }
        let keptText = kept.isEmpty ? "" : "\n" + kept.map { n, s in
            L("%@ resta accesa per la programmazione %@ (per fermarla usa «Interrompi la programmazione» nel menu «Telecamere»).", n, scheduleLabel(s))
        }.joined(separator: "\n")
        if !off.isEmpty {            // ogni spegnimento si conferma (scelta dell'autore)
            let a = NSAlert()
            if cams.contains(where: \.on) && !after.contains(true) {
                a.messageText = L("Fermare tutta la sorveglianza?")
                let tg = telegramCommandsOn(root)
                    ? L("I comandi da Telegram e la simulazione di presenza continuano a funzionare.")
                    : L("Telegram è spento: potrai riaccenderla solo dal Mac. La simulazione di presenza continua a funzionare.")
                if runningScheduleInfo.isEmpty {
                    a.informativeText = L("Si spengono: %@.\nNon resterà accesa nessuna telecamera: niente notifiche, allarme né automazioni finché non la riavvii.", off.joined(separator: ", ")) + " " + tg
                } else {
                    let progs = runningScheduleInfo.map(scheduleLabel).joined(separator: ", ")
                    a.informativeText = L("Si spengono: %@.\nRestano accese le telecamere della programmazione %@: per fermarle usa «Interrompi la programmazione» nel menu «Telecamere».", off.joined(separator: ", "), progs) + " " + tg
                }
                a.addButton(withTitle: L("Ferma tutto"))
            } else {
                a.messageText = off.count == 1 ? L("Spegnere %@?", off[0]) : L("Spegnere queste telecamere?")
                a.informativeText = (off.count == 1 ? "" : off.joined(separator: ", ") + ".\n")
                    + (off.count == 1 ? L("Non registrerà e non farà scattare notifiche, allarme o automazioni finché non la riaccendi.")
                                      : L("Non registreranno e non faranno scattare notifiche, allarme o automazioni finché non le riaccendi."))
                    + keptText
                a.addButton(withTitle: L("Spegni"))
            }
            a.addButton(withTitle: L("Annulla"))
            NSApp.activate(ignoringOtherApps: true)
            guard a.runModal() == .alertFirstButtonReturn else { return }
        }
        runAppScript("sorveglianza.py", ["--imposta", String(data: try! JSONSerialization.data(withJSONObject: real), encoding: .utf8)!,
                                         "--da", "dal Mac"]) { [weak self] obj in
            let d = obj as? [String: Any]
            if d == nil { self?.alert(L("Non sono riuscito a salvare la scelta"), (scriptErrorText("sorveglianza.py").map { $0 + "\n" } ?? "") + L("Riprova.")) }
            if (d?["cambiato"] as? Bool) == true {
                // l'esito completo va su Telegram; sul Mac solo gli avvisi («Attenzione: …»), che altrimenti
                // arriverebbero solo a chi ha Telegram
                let warn = (d?["avvisi"] as? [String])
                    ?? ((d?["testo"] as? String) ?? "").components(separatedBy: "\n").filter { $0.hasPrefix("Attenzione:") }
                if !warn.isEmpty { self?.alert(L("Sorveglianza cambiata"), warn.joined(separator: "\n")) }
            }
            DispatchQueue.main.asyncAfter(deadline: .now() + 2) { self?.refresh() }
        }
    }
}


/// «Scegli le telecamere…»: tutte le telecamere pronte con un interruttore ciascuna, scorciatoie per gruppo, un solo
/// riavvio con «Applica» (come «Scegli le telecamere…» del bot).
struct CameraChooserView: View {
    let cams: [PhysCam]
    var height: CGFloat = 460
    let apply: ([String: Bool]) -> Void
    let cancel: () -> Void
    /// telecamere da completare (escluse dalla scelta) e come aprire la loro scheda
    var todo: [String] = []
    var openTodo: (String) -> Void = { _ in }
    @State private var sel: Set<String>

    init(cams: [PhysCam], height: CGFloat = 460, apply: @escaping ([String: Bool]) -> Void, cancel: @escaping () -> Void,
         todo: [String] = [], openTodo: @escaping (String) -> Void = { _ in }) {
        self.cams = cams; self.height = height; self.apply = apply; self.cancel = cancel
        self.todo = todo; self.openTodo = openTodo
        _sel = State(initialValue: Set(cams.filter(\.on).map(\.name)))
    }

    var change: [String: Bool] {
        Dictionary(uniqueKeysWithValues: cams.filter { sel.contains($0.name) != $0.on }.map { ($0.name, sel.contains($0.name)) })
    }

    func groups() -> [(String, [PhysCam])] {
        [(L("Esterne"), cams.filter { $0.place == "esterna" }), (L("Interne"), cams.filter { $0.place == "interna" }),
         (L("Senza posizione"), cams.filter { $0.place != "esterna" && $0.place != "interna" })].filter { !$0.1.isEmpty }
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            Text("Quali telecamere vuoi accese?").font(.headline)
            HStack {
                Button("Tutte") { sel = Set(cams.map(\.name)) }
                Button("Solo esterne") { sel = Set(cams.filter { $0.place == "esterna" }.map(\.name)) }
                Button("Solo interne") { sel = Set(cams.filter { $0.place == "interna" }.map(\.name)) }
                Button("Nessuna") { sel = [] }
            }
            .controlSize(.small)
            Form {
                ForEach(groups(), id: \.0) { g in
                    Section(g.0) {
                        ForEach(g.1, id: \.name) { c in
                            Toggle(isOn: Binding(get: { sel.contains(c.name) }, set: { v in if v { sel.insert(c.name) } else { sel.remove(c.name) } })) {
                                HStack {
                                    Text(c.name)
                                    if c.on { Text("accesa ora").font(.caption).foregroundStyle(.secondary) }
                                }
                            }
                            .toggleStyle(.switch)
                        }
                    }
                }
            }
            .formStyle(.grouped)
            .frame(maxHeight: .infinity)
            if !todo.isEmpty {
                // come il bot («Da completare nelle Impostazioni: …»): non si possono accendere finche' manca l'indirizzo
                HStack(spacing: 8) {
                    Text(L("Da completare nelle Impostazioni: %@", todo.joined(separator: ", ")))
                        .font(.caption).foregroundStyle(.secondary)
                    Spacer()
                    Button("Apri…") { openTodo(todo[0]) }.controlSize(.small)
                }
            }
            let on = change.filter { $0.value }.keys.sorted(), off = change.filter { !$0.value }.keys.sorted()
            Text(change.isEmpty ? L("Nessun cambio.") :
                    [on.isEmpty ? nil : L("Si accendono: %@.", on.joined(separator: ", ")),
                     off.isEmpty ? nil : L("Si spengono: %@.", off.joined(separator: ", "))].compactMap { $0 }.joined(separator: " "))
                .font(.caption).foregroundStyle(.secondary)
            HStack {
                Spacer()
                Button("Annulla", action: cancel).keyboardShortcut(.cancelAction)
                Button("Applica") { apply(change) }.keyboardShortcut(.defaultAction).disabled(change.isEmpty)
            }
        }
        .padding(16)
        .frame(minWidth: 420, idealWidth: 420, minHeight: 360, idealHeight: height)
    }
}
