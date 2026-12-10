import SwiftUI

/// Zone da ignorare a contorno libero, legate alla vista della telecamera (zone.py). Config, per camera:
///   zone_ignorate = [{nome, riferimenti: [JPEG base64], zone: [{nome, punti: [[x, y]]}]}]   (frazioni 0..1)
/// Una vista = un'inquadratura: i contorni si disegnano punto per punto sull'immagine di riferimento (media di 3 s presa
/// dalla camera), quindi si possono modificare anche se la telecamera ora guarda altrove. Durante l'analisi il servizio
/// riconosce la vista e sposta i contorni con l'immagine; se non la riconosce le zone sono sospese.
struct IgnoreZonesSection: View {
    @ObservedObject var cam: JNode
    /// "aree": aree dentro / fuori dalla proprieta' (classificazione unica, 25/11); "zone_ignorate": vecchie zone
    var key = "aree"
    var areas: Bool { key == "aree" }
    @EnvironmentObject var model: SettingsModel
    @State private var busy: String?
    @State private var error: String?
    @State private var version = 0
    /// falso per l'obiettivo di dettaglio (sezione grigia): niente invito a disegnare
    @Environment(\.isEnabled) private var enabled

    /// voce assente = accesa (come il servizio)
    var camOff: Bool { (cam.child("attiva") ?? cam.child("enabled")).map { $0.kind == .bool && !$0.flag } ?? false }
    /// stessa condizione che spegne «Prendi l'inquadratura attuale…»
    var addressIncomplete: Bool { url.contains("INSERISCI") || url.count < 10 }

    var camName: String { cam.child("nome")?.text ?? "" }
    var url: String { cam.child("url")?.text ?? "" }
    var listNode: JNode? { cam.child(key) }
    /// solo le viste del formato nuovo (le vecchie zone rettangolari, se ci sono, restano come zone fisse)
    var views: [JNode] { (listNode?.children ?? []).filter { $0.child("zone") != nil } }
    /// come events.py / elementi.areas_cfg: conta solo la prima inquadratura, area con tipo «dentro» e almeno 3 punti
    var firstViewHasInside: Bool {
        (views.first?.child("zone")?.children ?? []).contains { $0.child("tipo")?.text == "dentro" && ($0.child("punti")?.children.count ?? 0) >= 3 }
    }

    func ensureList() -> JNode {
        if let z = listNode { return z }
        let z = JNode(key: key, kind: .array)
        let after = ["filtro_nebbia", "giorni_conservazione"].compactMap { k in cam.children.firstIndex { $0.key == k } }.first
        if let i = after { cam.children.insert(z, at: i + 1) } else { cam.children.append(z) }
        return z
    }

    func changed() {
        listNode?.objectWillChange.send(); cam.objectWillChange.send(); model.objectWillChange.send(); version += 1
    }

    func grabReference(_ done: @escaping (String) -> Void) {
        busy = L("Prendo l'immagine dalla telecamera (3 secondi)…"); error = nil
        // indirizzo com'e' a video (anche non salvato), sull'ingresso standard: niente password sulla riga di comando
        runAppScriptInput("zone.py", ["--riferimento", camName], input: ["url": url]) { d in
            busy = nil
            if let b = d?["immagine"] as? String { done(b) }
            else { error = (d?["errore"] as? String) ?? scriptErrorText("zone.py") ?? L("La telecamera non risponde") }
        }
    }

    /// Dati per «Controlla l'inquadratura attuale»: indirizzo e inquadrature come sono a video (anche non salvati).
    func checkInput() -> [String: Any] {
        ["url": url, "viste": listNode.map(plainJSON) ?? []]
    }

    func addView() {
        grabReference { b in
            let v = JNode(kind: .object, children: [
                JNode(key: "nome", kind: .string, text: views.isEmpty ? L("Inquadratura principale") : L("Inquadratura %lld", views.count + 1)),
                JNode(key: "riferimenti", kind: .array, children: [JNode(kind: .string, text: b)]),
                JNode(key: "zone", kind: .array)])
            ensureList().children.append(v)
            changed()
        }
    }

    var body: some View {
        Section {
            // aree senza un'area «dentro» nella prima inquadratura (quella che legge il servizio): l'Estraneo non scatta
            if areas && enabled && !firstViewHasInside {
                Label(views.isEmpty ? L("Nessuna area: finché non ne disegni una «dentro», questa telecamera non manda l'avviso «Estraneo nella proprietà».")
                                    : L("Nessuna area «dentro»: finché non ne disegni una, questa telecamera non manda l'avviso «Estraneo nella proprietà»."),
                      systemImage: "exclamationmark.triangle")
                    .font(.callout).foregroundStyle(warningColor)
            }
            if views.isEmpty {
                Text(areas ? L("Punta la telecamera come la usi di solito e prendi l'immagine dell'inquadratura: poi disegni sopra le aree dentro e fuori dalla proprietà.") : L("Nessuna zona. Per crearne una, punta la telecamera come la usi di solito e prendi l'immagine dell'inquadratura: poi disegni i contorni sopra."))
                    .font(.callout).foregroundStyle(.secondary)
                if areas && camOff && enabled {
                    Text("Si possono disegnare anche a telecamera spenta, purché risponda in rete.")
                        .font(.caption).foregroundStyle(.secondary)
                }
            }
            ForEach(views, id: \.id) { v in
                ViewZonesEditor(view: v, camName: camName, areas: areas, key: key, onChange: changed,
                                onDelete: { listNode?.children.removeAll { $0 === v }; changed() },
                                addReference: { done in grabReference(done) }, checkInput: checkInput)
            }
            if areas && views.count > 1 {
                Label("L'avviso «Estraneo nella proprietà» e l'analisi giornaliera usano solo la prima inquadratura: le aree delle altre non contano.", systemImage: "exclamationmark.triangle")
                    .font(.caption).foregroundStyle(warningColor)
            }
            HStack {
                // aree: l'analisi giornaliera usa solo la prima inquadratura, quindi niente inquadrature in piu'
                if !(areas && !views.isEmpty) {
                    Button { addView() } label: {
                        Label(views.isEmpty ? L("Prendi l'inquadratura attuale…") : L("Aggiungi un'altra inquadratura…"), systemImage: "camera.viewfinder")
                    }
                    .disabled(busy != nil || addressIncomplete)
                    if addressIncomplete && busy == nil {
                        Text("Compila prima indirizzo IP e codice della telecamera (sezione «Telecamera»).")
                            .font(.caption).foregroundStyle(.orange)
                    }
                }
                if let b = busy { ProgressView().controlSize(.small); Text(b).font(.caption).foregroundStyle(.secondary) }
            }
            if let e = error { Label(e, systemImage: "exclamationmark.triangle.fill").font(.caption).foregroundStyle(.orange) }
        } header: {
            areas ? Text("Aree della proprietà") : Text("Zone da ignorare")
        } footer: {
            Text(areas ? L("Le aree «dentro» servono all'avviso «Estraneo nella proprietà»: una persona confermata e non riconosciuta come familiare che vi mette piede lo fa scattare; senza un'area dentro non scatta mai. Per l'analisi dei comportamenti tutto ciò che non è «dentro» conta come fuori dalla proprietà (entra / esce). Disegna il terreno: conta dove la persona poggia i piedi. Le aree valgono per questa inquadratura: se la telecamera viene girata non corrispondono più finché non torna in quella posizione. Valgono dopo «Salva».") : L("Le figure che stanno per più di metà dentro un contorno non contano, né per gli eventi né per l'analisi forense. Ogni zona appartiene a un'inquadratura: se la telecamera si sposta un po' il programma la ritrova e sposta i contorni con l'immagine; se guarda altrove le zone di quell'inquadratura restano sospese (meglio un avviso in più che una persona ignorata). Valgono dopo «Salva»."))
                .font(.caption).foregroundStyle(.secondary)
        }
        .id(version)
    }
}

/// Un'inquadratura: immagine di riferimento con i contorni, disegno punto per punto, punti trascinabili.
struct ViewZonesEditor: View {
    @ObservedObject var view: JNode
    let camName: String
    var areas = false
    /// voce del config ("aree" / "zone_ignorate"), passata a zone.py --riconosci --chiave
    var key = "zone_ignorate"
    let onChange: () -> Void
    let onDelete: () -> Void
    let addReference: (@escaping (String) -> Void) -> Void
    /// indirizzo e inquadrature come sono a video, per il controllo
    var checkInput: () -> [String: Any] = { [:] }
    @State private var drawing: [CGPoint]?          // contorno in disegno (frazioni)
    @State private var check: String?
    @State private var checking = false
    @State private var confirmDelete = false
    /// area appena chiusa: si chiede se e' dentro o fuori (decide l'avviso «Estraneo»)
    @State private var askType: JNode?
    /// area o zona da togliere (con conferma)
    @State private var zoneToDelete: JNode?

    var refs: [JNode] { view.child("riferimenti")?.children ?? [] }
    var zonesNode: JNode? { view.child("zone") }
    var image: NSImage? {
        guard let s = refs.first?.text, let d = Data(base64Encoded: s) else { return nil }
        return NSImage(data: d)
    }

    func points(_ z: JNode) -> [CGPoint] {
        (z.child("punti")?.children ?? []).compactMap { p in
            guard p.children.count == 2, let x = Double(p.children[0].text), let y = Double(p.children[1].text) else { return nil }
            return CGPoint(x: x, y: y)
        }
    }

    func num(_ v: Double) -> String { String(format: "%.4f", min(max(v, 0), 1)) }

    func finish() {
        guard let pts = drawing, pts.count >= 3, let zn = zonesNode else { drawing = nil; return }
        // proposta: dentro se l'area sta soprattutto nella meta' bassa dell'immagine (vicino alla telecamera)
        let cy = pts.reduce(0.0) { $0 + Double($1.y) } / Double(pts.count)
        var kids = [JNode(key: "nome", kind: .string, text: areas ? L("Area %lld", zn.children.count + 1) : L("Zona %lld", zn.children.count + 1))]
        if areas { kids.append(JNode(key: "tipo", kind: .string, text: cy > 0.5 ? "dentro" : "fuori")) }
        let z = JNode(kind: .object, children: kids + [
            JNode(key: "punti", kind: .array, children: pts.map { p in
                JNode(kind: .array, children: [JNode(kind: .number, text: num(p.x)), JNode(kind: .number, text: num(p.y))]) })])
        zn.children.append(z)
        drawing = nil
        if areas {
            // onChange() ricreerebbe la sezione e chiuderebbe la domanda: si ridisegna solo l'inquadratura,
            // onChange() dopo la risposta
            view.objectWillChange.send()
            askType = z
        } else {
            onChange()
        }
    }

    func setType(_ t: String?) {
        if let t { askType?.child("tipo")?.text = t }
        askType = nil
        onChange()
    }

    func runCheck() {
        checking = true; check = nil
        // indirizzo e inquadrature come sono a video (anche non ancora salvati), sull'ingresso standard
        runAppScriptInput("zone.py", ["--riconosci", camName, "--chiave", key], input: checkInput()) { d in
            checking = false
            if let e = d?["errore"] as? String { check = e; return }
            guard let d else { check = scriptErrorText("zone.py") ?? L("Controllo non riuscito: riprova."); return }
            let name = view.child("nome")?.text ?? ""
            let dx = Int(((d["dx"] as? Double) ?? 0) * 100), dy = Int(((d["dy"] as? Double) ?? 0) * 100)
            let shifted = abs(dx) + abs(dy) > 1
            if areas {
                // le aree non seguono la telecamera: valgono solo se inquadra ancora come nell'immagine
                if let v = d["vista"] as? String, v == name {
                    check = shifted ? L("La telecamera è spostata di %lld%% / %lld%% rispetto all'immagine: le aree non corrispondono esattamente.", dx, dy)
                                    : L("La telecamera inquadra ancora come nell'immagine: le aree corrispondono.")
                } else if (d["viste"] as? Int ?? 0) == 0 {
                    check = L("Disegna prima le aree, poi controlla.")
                } else {
                    check = L("La telecamera è stata girata (o l'immagine ha pochi dettagli): le aree non corrispondono.")
                }
            } else if let v = d["vista"] as? String {
                check = v == name ? (shifted ? L("La telecamera ora inquadra questa vista (spostata di %lld%% / %lld%%): le zone seguono l'immagine.", dx, dy)
                                             : L("La telecamera ora inquadra questa vista: zone attive."))
                                  : L("La telecamera ora inquadra «%@»: le zone di questa vista sono sospese.", v)
            } else {
                check = (d["viste"] as? Int ?? 0) == 0 ? L("Disegna prima le zone, poi controlla.") :
                    L("La telecamera ora guarda altrove (o l'immagine ha pochi dettagli): le zone sono sospese.")
            }
        }
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            HStack {
                Image(systemName: "camera.viewfinder").foregroundStyle(.secondary)
                // solo objectWillChange: onChange ricreerebbe la sezione e il campo perderebbe il cursore a ogni tasto
                TextField("", text: Binding(get: { view.child("nome")?.text ?? "" },
                                            set: { view.child("nome")?.text = $0; view.objectWillChange.send() }), prompt: Text("Nome dell'inquadratura"))
                    .labelsHidden().textFieldStyle(.plain).font(.headline)
                Spacer()
                Button(role: .destructive) { confirmDelete = true } label: { Image(systemName: "trash") }
                    .buttonStyle(.borderless).help("Elimina questa inquadratura e le sue zone")
            }
            if let img = image { canvas(img) }
            HStack(spacing: 12) {
                if drawing == nil {
                    Button { drawing = [] } label: { Label(areas ? L("Disegna un'area") : L("Disegna una zona"), systemImage: "pencil.and.outline") }
                } else {
                    Text(drawing!.count < 3 ? (areas ? L("Clicca lungo il bordo del terreno: conta dove una persona poggia i piedi (almeno 3 punti)")
                                               : L("Clicca sull'immagine lungo il contorno (almeno 3 punti)")) :
                            L("Continua, oppure clicca il primo punto per chiudere")).font(.caption).foregroundStyle(.secondary)
                    Spacer()
                    Button("Togli l'ultimo punto") { if !(drawing ?? []).isEmpty { drawing!.removeLast() } }.disabled((drawing ?? []).isEmpty)
                    Button("Annulla") { drawing = nil }
                    Button(areas ? L("Chiudi l'area") : L("Chiudi la zona")) { finish() }.buttonStyle(.borderedProminent).disabled((drawing ?? []).count < 3)
                }
            }
            .controlSize(.small)
            if drawing == nil {
                ForEach(Array((zonesNode?.children ?? []).enumerated()), id: \.element.id) { i, z in
                    HStack {
                        Image(systemName: "hexagon").foregroundStyle(areas ? (z.child("tipo")?.text == "fuori" ? Color.orange : Color.green) : Color.red)
                        TextField("", text: Binding(get: { z.child("nome")?.text ?? L("Zona %lld", i + 1) },
                                                    set: { v in z.child("nome")?.text = v; z.objectWillChange.send() }), prompt: Text("Nome della zona"))
                            .labelsHidden().textFieldStyle(.plain)
                        if areas {
                            Picker("", selection: Binding(get: { z.child("tipo")?.text ?? "dentro" }, set: { v in
                                if let t = z.child("tipo") { t.text = v } else { z.children.insert(JNode(key: "tipo", kind: .string, text: v), at: 1) }
                                onChange()
                            })) {
                                Text("Dentro la proprietà").tag("dentro")
                                Text("Fuori dalla proprietà").tag("fuori")
                            }
                            .labelsHidden().fixedSize()
                        }
                        Text("\(points(z).count) punti").font(.caption).foregroundStyle(.secondary)
                        Button(role: .destructive) { zoneToDelete = z } label: { Image(systemName: "trash") }
                            .buttonStyle(.borderless).help(areas ? L("Togli questa area") : L("Togli questa zona"))
                    }
                }
                HStack {
                    Button { runCheck() } label: { Label("Controlla l'inquadratura attuale", systemImage: "checkmark.viewfinder") }
                        .disabled(checking)
                    if checking { ProgressView().controlSize(.small) }
                    Spacer()
                    Button {
                        addReference { b in
                            view.child("riferimenti")?.children.append(JNode(kind: .string, text: b)); onChange()
                        }
                    } label: { Label("Aggiungi un'immagine (es. di notte)", systemImage: "plus.square.on.square") }
                        .help(refs.count == 1 ? L("Con la telecamera nella stessa posizione: aiuta a riconoscere la vista anche quando la luce cambia molto (giorno/notte). Ora: 1 immagine.")
                              : L("Con la telecamera nella stessa posizione: aiuta a riconoscere la vista anche quando la luce cambia molto (giorno/notte). Ora: %lld immagini.", refs.count))
                }
                .controlSize(.small).buttonStyle(.borderless)
                if let c = check { Text(c).font(.caption).foregroundStyle(.secondary) }
            }
        }
        .padding(.vertical, 4)
        .confirmationDialog("Eliminare l'inquadratura «\(view.child("nome")?.text ?? "")» e le sue zone?", isPresented: $confirmDelete) {
            Button("Elimina", role: .destructive, action: onDelete)
            Button("Annulla", role: .cancel) {}
        }
        .background {
            // dialoghi su viste diverse: piu' confirmationDialog sulla stessa vista possono non aprirsi
            Color.clear
                .confirmationDialog(areas ? L("Togliere l'area «%@»?", zoneToDelete?.child("nome")?.text ?? "") : L("Togliere la zona «%@»?", zoneToDelete?.child("nome")?.text ?? ""),
                                    isPresented: Binding(get: { zoneToDelete != nil }, set: { if !$0 { zoneToDelete = nil } })) {
                    Button("Togli", role: .destructive) {
                        if let z = zoneToDelete { zonesNode?.children.removeAll { $0 === z } }
                        zoneToDelete = nil; onChange()
                    }
                    Button("Annulla", role: .cancel) { zoneToDelete = nil }
                }
            Color.clear
                .confirmationDialog("«\(askType?.child("nome")?.text ?? "")»: questa area è dentro o fuori dalla proprietà?",
                                    isPresented: Binding(get: { askType != nil }, set: { if !$0 && askType != nil { setType(nil) } })) {
                    // la proposta (dal centro dell'area nell'immagine) per prima; Annulla la tiene
                    let order = askType?.child("tipo")?.text == "fuori" ? ["fuori", "dentro"] : ["dentro", "fuori"]
                    ForEach(order, id: \.self) { t in
                        Button(t == "dentro" ? L("Dentro la proprietà") : L("Fuori dalla proprietà")) { setType(t) }
                    }
                    Button("Annulla", role: .cancel) { setType(nil) }
                } message: {
                    Text("Dentro: una persona non riconosciuta che vi mette piede fa scattare l'avviso «Estraneo nella proprietà». Fuori: non serve disegnarla, per l'analisi dei comportamenti è fuori tutto ciò che non è dentro. Si può cambiare dopo dall'elenco sotto l'immagine.")
                }
        }
    }

    func canvas(_ img: NSImage) -> some View {
        let aspect = img.size.width / max(1, img.size.height)
        return GeometryReader { geo in
            let W = geo.size.width, H = geo.size.height
            ZStack(alignment: .topLeading) {
                Image(nsImage: img).resizable().frame(width: W, height: H)
                ForEach(Array((zonesNode?.children ?? []).enumerated()), id: \.element.id) { i, z in
                    ZoneOverlay(zone: z, index: i, W: W, H: H, editable: drawing == nil, onChange: onChange)
                }
                if let d = drawing {
                    let pts = d.map { CGPoint(x: $0.x * W, y: $0.y * H) }
                    Path { p in if let f = pts.first { p.move(to: f); pts.dropFirst().forEach { p.addLine(to: $0) } } }
                        .stroke(Color.yellow, style: StrokeStyle(lineWidth: 2, dash: [6, 4]))
                    ForEach(Array(pts.enumerated()), id: \.offset) { i, p in
                        Circle().fill(i == 0 ? Color.yellow : Color.white).frame(width: i == 0 ? 12 : 8, height: i == 0 ? 12 : 8)
                            .position(p).allowsHitTesting(false)
                    }
                }
            }
            .contentShape(Rectangle())
            .onTapGesture(coordinateSpace: .local) { loc in
                guard drawing != nil else { return }
                let p = CGPoint(x: min(max(loc.x / W, 0), 1), y: min(max(loc.y / H, 0), 1))
                if let first = drawing!.first, drawing!.count >= 3, hypot((first.x - p.x) * W, (first.y - p.y) * H) < 12 {
                    finish()
                } else {
                    drawing!.append(p)
                }
            }
        }
        .aspectRatio(aspect, contentMode: .fit)
        .clipShape(RoundedRectangle(cornerRadius: 8))
    }
}


/// Un contorno sull'immagine: area, bordo, nome al centro e punti trascinabili.
struct ZoneOverlay: View {
    /// aree: verde dentro, arancione fuori; zone da ignorare: rosso
    var tint: Color { switch zone.child("tipo")?.text { case "dentro": return .green; case "fuori": return .orange; default: return .red } }
    @ObservedObject var zone: JNode
    let index: Int
    let W: CGFloat
    let H: CGFloat
    let editable: Bool
    let onChange: () -> Void

    var pts: [CGPoint] {
        (zone.child("punti")?.children ?? []).compactMap { p in
            guard p.children.count == 2, let x = Double(p.children[0].text), let y = Double(p.children[1].text) else { return nil }
            return CGPoint(x: x * W, y: y * H)
        }
    }

    func path(_ pts: [CGPoint]) -> Path {
        var p = Path()
        guard let f = pts.first else { return p }
        p.move(to: f)
        for q in pts.dropFirst() { p.addLine(to: q) }
        p.closeSubpath()
        return p
    }

    var center: CGPoint {
        let ps = pts
        guard !ps.isEmpty else { return .zero }
        let sx = ps.reduce(CGFloat(0)) { $0 + $1.x }, sy = ps.reduce(CGFloat(0)) { $0 + $1.y }
        return CGPoint(x: sx / CGFloat(ps.count), y: sy / CGFloat(ps.count))
    }

    func num(_ v: Double) -> String { String(format: "%.4f", min(max(v, 0), 1)) }

    var body: some View {
        let ps = pts
        ZStack(alignment: .topLeading) {
            path(ps).fill(tint.opacity(0.25))
            path(ps).stroke(tint, lineWidth: 2)
            if !ps.isEmpty {
                Text(zone.child("nome")?.text ?? L("Zona %lld", index + 1)).font(.caption2.weight(.bold)).foregroundStyle(.white)
                    .padding(.horizontal, 4).background(tint.opacity(0.85))
                    .position(center).allowsHitTesting(false)
            }
            if editable { handles }
        }
    }

    var handles: some View {
        ForEach(zone.child("punti")?.children ?? [], id: \.id) { pn in
            Handle(point: pn, W: W, H: H, tint: tint, onMove: { zone.objectWillChange.send() }, onEnd: onChange)
        }
    }
}

struct Handle: View {
    @ObservedObject var point: JNode
    let W: CGFloat
    let H: CGFloat
    /// colore della sua area (verde dentro, arancione fuori, rosso zone da ignorare)
    var tint: Color = .red
    let onMove: () -> Void
    let onEnd: () -> Void

    var body: some View {
        let x = Double(point.children.first?.text ?? "") ?? 0
        let y = Double(point.children.dropFirst().first?.text ?? "") ?? 0
        Circle().fill(Color.white).overlay(Circle().stroke(tint, lineWidth: 2))
            .frame(width: 10, height: 10)
            .position(x: x * W, y: y * H)
            .gesture(DragGesture().onChanged { g in
                guard point.children.count == 2 else { return }
                point.children[0].text = String(format: "%.4f", min(max(g.location.x / W, 0), 1))
                point.children[1].text = String(format: "%.4f", min(max(g.location.y / H, 0), 1))
                point.objectWillChange.send(); onMove()
            }.onEnded { _ in onEnd() })
            .help("Trascina per spostare il punto")
    }
}
