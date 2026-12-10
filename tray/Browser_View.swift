// Finestra «Eventi e registrazioni»: a sinistra le raccolte, al centro le schede per giorno, a destra il filmato.
import AppKit
import AVKit
import SwiftUI

/// Pagina «Eventi e registrazioni» della finestra unica. Il modello resta finche' la finestra e' aperta: tornando alla
/// pagina si ritrovano raccolta, filtri ed evento scelto.
final class BrowserPageController {
    var model: BrowserModel?

    func show(section: BrowserSection? = nil) {
        let was = (NSApp.delegate as? App)?.main.isShowing(.events) == true
        guard (NSApp.delegate as? App)?.main.show(.events) == true else { return }
        if was { model?.scan() }          // come tornare alla finestra gia' aperta dal menu
        if let s = section { model?.setQuietly(s) }
    }

    /// Entrata: la prima volta come l'apertura della finestra; poi si riprende a seguire la cartella.
    func pageEntered() {
        if let m = model { m.resume(); return }
        RecordingSegment.cleanup()   // tratti rimasti da una chiusura improvvisa
        let m = BrowserModel()
        if let i = CommandLine.arguments.firstIndex(of: "--eventi-sezione"), i + 1 < CommandLine.arguments.count,
           let s = BrowserSection(rawValue: CommandLine.arguments[i + 1]) { m.setQuietly(s) }   // solo per le prove
        if CommandLine.arguments.contains("--eventi-primo") {
            DispatchQueue.main.asyncAfter(deadline: .now() + 1.5) { m.selection = m.filtered.first?.id }
        }
        model = m
    }

    /// Uscita: come la chiusura della finestra (niente piu' controlli della cartella, filmato temporaneo cancellato;
    /// il lettore si ferma con la sua vista).
    func pageLeft() {
        model?.close()
        RecordingSegment.cleanup()
    }

    func windowClosed() { model = nil }
}

/// Apre «Eventi e registrazioni» sull'evento il cui file inizia con «nome» (nome dell'evento senza esito ne'
/// estensione, es. «Cam ingresso_2026-11-26_13-23-29»). Se non lo trova apre comunque la pagina.
func openEventInBrowser(named eventName: String) {
    guard let app = NSApp.delegate as? App else { return }
    app.browser.show()
    guard app.main.isShowing(.events) else { return }      // rimasti sulla pagina di prima («Resta qui»)
    app.browser.model?.reveal(eventName)
}

/// Colore dei segni di un evento: rosso solo per gli avvisi (estraneo, accecamento), il resto neutro.
func eventTint(_ m: MediaItem) -> Color {
    if m.kind == .blinding || m.isEstraneo { return .red }
    return m.confirmed ? .accentColor : .gray
}

// ---------------------------------------------------------------- struttura

struct BrowserView: View {
    @ObservedObject var model: BrowserModel

    var body: some View {
        NavigationSplitView {
            BrowserSidebar(model: model)
                .navigationSplitViewColumnWidth(min: 210, ideal: 230, max: 280)
        } content: {
            BrowserGrid(model: model)
                .navigationSplitViewColumnWidth(min: 380, ideal: 560)
        } detail: {
            if let m = model.selected {
                MediaDetail(model: model, item: m).id(m.id)
            } else {
                ContentUnavailableView {
                    Label(pickText, systemImage: "play.rectangle")
                } description: {
                    Text(model.filtered.isEmpty ? "" : L("Clicca una miniatura per guardarla qui. Con le frecce ← → passi alla precedente e alla successiva."))
                }
            }
        }
        .navigationTitle("Eventi e registrazioni")
    }

    var pickText: String {
        switch model.section {
        case .recordings: return L("Scegli una registrazione")
        case .clips: return L("Scegli una clip")
        case .screenshots: return L("Scegli uno screenshot")
        case .vehicles: return L("Scegli un veicolo")
        default: return L("Scegli un evento")
        }
    }
}

struct BrowserSidebar: View {
    @ObservedObject var model: BrowserModel

    func row(_ s: BrowserSection) -> some View {
        Label {
            HStack {
                Text(s.title)
                Spacer()
                let n = model.count(s)
                if n > 0 { Text("\(n)").font(.caption.monospacedDigit()).foregroundStyle(.secondary) }
            }
        } icon: {
            Image(systemName: s.icon).foregroundStyle(s == .alerts ? Color.red : s == .unconfirmed ? .secondary : .accentColor)
        }
        .tag(s)
    }

    var body: some View {
        List(selection: Binding(get: { model.section }, set: { if let s = $0 { model.section = s } })) {
            Section("Eventi") { ForEach([BrowserSection.alerts, .allEvents, .confirmed, .unconfirmed, .vehicles]) { row($0) } }
            Section("Registrazioni") { row(.recordings) }
            Section("Dalla Live view") { ForEach([BrowserSection.clips, .screenshots]) { row($0) } }
        }
        .listStyle(.sidebar)
        .safeAreaInset(edge: .bottom) {
            VStack(alignment: .leading, spacing: 4) {
                Divider()
                let total = model.items.reduce(Int64(0)) { $0 + $1.size }
                // la pulizia si fa in «Spazio su disco» (Impostazioni)
                Button { (NSApp.delegate as? App)?.settings.show(section: "spazio") } label: {
                    Label("\(fmtSize(total)) occupati · Gestisci lo spazio…", systemImage: "internaldrive")
                        .multilineTextAlignment(.leading).fixedSize(horizontal: false, vertical: true)
                }
                .buttonStyle(.borderless).font(.caption)
                .help("Apri «Spazio su disco» nelle Impostazioni: quanto occupano le registrazioni e come liberare spazio")
                Button {
                    NSWorkspace.shared.open(recordingsRoot())
                } label: { Label("Apri la cartella", systemImage: "folder") }
                .buttonStyle(.borderless).font(.caption)
            }
            .padding(.horizontal, 14).padding(.bottom, 10)
        }
    }
}

// ---------------------------------------------------------------- schede per giorno

struct BrowserGrid: View {
    @ObservedObject var model: BrowserModel

    var body: some View {
        Group {
            if model.filtered.isEmpty {
                let t = model.section.emptyText
                let filteredOut = model.count(model.section) > 0
                ContentUnavailableView {
                    Label(filteredOut ? L("Niente con questi filtri") : t.0, systemImage: filteredOut ? "line.3.horizontal.decrease.circle" : model.section.icon)
                } description: {
                    Text(filteredOut ? L("Prova «Tutte le telecamere» o «Tutto il periodo».") : t.1)
                } actions: {
                    if filteredOut { Button("Togli i filtri") { model.camera = nil; model.period = .all } }
                    else if model.section == .recordings {
                        Button("Apri le impostazioni delle telecamere") { NotificationCenter.default.post(name: .openCameraSettings, object: nil) }
                    }
                }
            } else if model.section == .recordings {
                List(selection: $model.selection) {
                    ForEach(model.groups, id: \.day) { g in
                        Section(dayTitle(g.day)) {
                            ForEach(g.items) { m in RecordingRow(model: model, item: m).tag(m.id) }
                        }
                    }
                }
            } else {
                ScrollViewReader { proxy in
                    ScrollView {
                        if model.section == .unconfirmed {
                            Label("La seconda verifica non ha visto una persona. Per dire cosa era usa «Classifica…» nel dettaglio.",
                                  systemImage: "info.circle")
                                .font(.callout).foregroundStyle(.secondary)
                                .frame(maxWidth: .infinity, alignment: .leading)
                                .padding(.horizontal, 16).padding(.top, 12)
                        }
                        LazyVGrid(columns: [GridItem(.adaptive(minimum: 210, maximum: 320), spacing: 14)], spacing: 14,
                                  pinnedViews: [.sectionHeaders]) {
                            ForEach(model.groups, id: \.day) { g in
                                Section {
                                    ForEach(g.items) { m in
                                        MediaCard(model: model, item: m, selected: model.selection == m.id)
                                            .id(m.id)
                                            .onTapGesture { model.selection = m.id }
                                    }
                                } header: { DayHeader(day: g.day, items: g.items) }
                            }
                        }
                        .padding(16)
                    }
                    .onChange(of: model.selection) { _, s in
                        if let s { withAnimation(.easeInOut(duration: 0.2)) { proxy.scrollTo(s) } }
                    }
                }
            }
        }
        .toolbar {
            ToolbarItemGroup {
                Picker(selection: $model.camera) {
                    Text("Tutte le telecamere").tag(String?.none)
                    Divider()
                    ForEach(model.cameras, id: \.self) { Text($0).tag(String?.some($0)) }
                } label: { Label("Telecamera", systemImage: "video") }
                .help("Mostra solo una telecamera")
                Picker(selection: $model.period) {
                    ForEach(model.periods) { Text($0.title).tag($0) }
                } label: { Label("Periodo", systemImage: "calendar") }
                .help("Mostra solo un periodo")
                Button { model.scan() } label: { Label("Aggiorna", systemImage: "arrow.clockwise") }
                    .help("Rileggi la cartella delle registrazioni (succede anche da solo ogni 30 secondi)")
            }
        }
        .navigationSubtitle(subtitle)
        .background(KeyNav(model: model))
    }

    var subtitle: String {
        let n = model.filtered.count
        let what: String
        switch model.section {
        case .recordings: what = n == 1 ? L("1 registrazione") : L("%lld registrazioni", n)
        case .clips: what = n == 1 ? L("1 clip") : L("%lld clip", n)
        case .screenshots: what = n == 1 ? L("1 screenshot") : L("%lld screenshot", n)
        case .vehicles: what = n == 1 ? L("1 veicolo") : L("%lld veicoli", n)
        case .alerts: what = n == 1 ? L("1 avviso") : L("%lld avvisi", n)
        default: what = n == 1 ? L("1 evento") : L("%lld eventi", n)
        }
        return what + (model.camera.map { " · \($0)" } ?? "") + (model.period == .all ? "" : " · " + model.period.title.lowercased())
    }
}

/// ⌘← / ⌘→: elemento piu' recente / piu' vecchio (← → da sole vanno al filmato: MediaDetail).
struct KeyNav: View {
    @ObservedObject var model: BrowserModel
    var body: some View {
        HStack {
            Button("") { if let m = model.neighbor(-1) { model.selection = m.id } }.keyboardShortcut(.leftArrow, modifiers: .command)
            Button("") { if let m = model.neighbor(1) { model.selection = m.id } }.keyboardShortcut(.rightArrow, modifiers: .command)
        }
        .opacity(0).frame(width: 0, height: 0).allowsHitTesting(false)
    }
}

struct DayHeader: View {
    let day: Date
    let items: [MediaItem]
    var body: some View {
        HStack(alignment: .firstTextBaseline, spacing: 8) {
            Text(dayTitle(day)).font(.title3.weight(.semibold))
            if !Calendar.current.isDateInToday(day) && !Calendar.current.isDateInYesterday(day) {
            } else {
                Text(fmtDate(day, "d MMMM")).foregroundStyle(.secondary)
            }
            Spacer()
            let ev = items.filter { $0.kind == .event }
            let sent = items.filter(\.alertSent).count
            if sent > 0 {
                Label(sent == 1 ? L("1 avviso") : L("%lld avvisi", sent), systemImage: "exclamationmark.triangle.fill")
                    .font(.caption.weight(.semibold)).foregroundStyle(.red)
            }
            if !ev.isEmpty {
                let p = ev.filter(\.confirmed).count
                let n = ev.count == 1 ? L("1 evento") : L("%lld eventi", ev.count)
                Text(p > 0 ? L("%@ · %lld con persone", n, p) : n).font(.caption).foregroundStyle(.secondary)
            } else if items.allSatisfy({ $0.kind == .vehicle }) {
                Text(items.count == 1 ? L("1 veicolo") : L("%lld veicoli", items.count)).font(.caption).foregroundStyle(.secondary)
            } else if !items.allSatisfy({ $0.kind == .blinding }) {
                Text("\(items.count)").font(.caption).foregroundStyle(.secondary)
            }
        }
        .padding(.vertical, 8).padding(.horizontal, 4)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(.bar)
    }
}

/// Rosso solo per i due eventi che avvisano; «Persona» e il resto in colori neutri.
struct VerdictBadge: View {
    let item: MediaItem
    var badge: (String, String)? {
        switch item.kind {
        case .blinding: return (L("Telecamera accecata"), "eye.slash.fill")
        case .vehicle: return (L("Veicolo"), "car.fill")
        case .event:
            if item.isEstraneo { return (L("Estraneo"), "exclamationmark.triangle.fill") }
            return item.confirmed ? (L("Persona"), "person.fill") : (L("Non confermato"), "questionmark")
        default: return nil
        }
    }
    var body: some View {
        if let (t, icon) = badge {
            Label(t, systemImage: icon)
                .font(.caption2.weight(.bold)).foregroundStyle(.white)
                .padding(.horizontal, 7).padding(.vertical, 3)
                .background(eventTint(item).opacity(0.9), in: Capsule())
        }
    }
}

struct Thumb: View {
    @ObservedObject var model: BrowserModel
    let item: MediaItem
    @State private var image: NSImage?
    var body: some View {
        ZStack {
            Rectangle().fill(Color.black.opacity(0.85))
            if let img = image {
                Image(nsImage: img).resizable().aspectRatio(contentMode: .fill)
            } else {
                Image(systemName: item.kind == .screenshot || item.kind == .blinding ? "photo" : "video").font(.title2).foregroundStyle(.white.opacity(0.35))
            }
        }
        .onAppear { model.thumbnail(item) { image = $0 } }
    }
}

struct MediaCard: View {
    @ObservedObject var model: BrowserModel
    let item: MediaItem
    let selected: Bool
    @State private var hover = false

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            Thumb(model: model, item: item)
                .aspectRatio(16 / 9, contentMode: .fit)
                .clipped()
                .overlay(alignment: .topLeading) { VerdictBadge(item: item).padding(8) }
                .overlay(alignment: .bottomLeading) {
                    if let rs = model.held[item.id], !rs.isEmpty { HeldBadge(item: item, reasons: rs).padding(8) }
                }
                .overlay(alignment: .topTrailing) {
                    if model.fresh.contains(item.id) {
                        Text("Nuovo").font(.caption2.weight(.bold)).foregroundStyle(.white)
                            .padding(.horizontal, 7).padding(.vertical, 3)
                            .background(Color.accentColor, in: Capsule()).padding(8)
                    }
                }
                .overlay(alignment: .bottomTrailing) {
                    if let d = model.durations[item.id] {
                        Text(fmtDuration(d)).font(.caption2.monospacedDigit().weight(.semibold)).foregroundStyle(.white)
                            .padding(.horizontal, 6).padding(.vertical, 2)
                            .background(.black.opacity(0.6), in: RoundedRectangle(cornerRadius: 4)).padding(8)
                    }
                }
                .overlay {
                    if hover && item.kind != .screenshot && item.kind != .blinding {
                        Image(systemName: "play.circle.fill").font(.system(size: 40)).foregroundStyle(.white.opacity(0.9))
                            .shadow(radius: 6)
                    }
                }
            VStack(alignment: .leading, spacing: 2) {
                Text(fmtDate(item.date, "HH:mm:ss")).font(.headline.monospacedDigit())
                Text(item.camera).font(.subheadline).foregroundStyle(.secondary).lineLimit(1)
            }
            .padding(.horizontal, 10).padding(.vertical, 8)
        }
        .background(Color(nsColor: .controlBackgroundColor))
        .clipShape(RoundedRectangle(cornerRadius: 10))
        .overlay(RoundedRectangle(cornerRadius: 10).stroke(selected ? Color.accentColor : Color.primary.opacity(hover ? 0.18 : 0.08),
                                                           lineWidth: selected ? 3 : 1))
        .shadow(color: .black.opacity(hover ? 0.18 : 0.06), radius: hover ? 8 : 3, y: 2)
        .scaleEffect(hover ? 1.01 : 1)
        .animation(.easeOut(duration: 0.12), value: hover)
        .onHover { hover = $0 }
        .contentShape(Rectangle())
        .help("\(item.camera) · \(fmtDate(item.date, "d MMMM, HH:mm:ss"))")
    }
}

struct RecordingRow: View {
    @ObservedObject var model: BrowserModel
    let item: MediaItem
    var body: some View {
        HStack(spacing: 12) {
            Image(systemName: "film.stack").font(.title2).foregroundStyle(Color.accentColor).frame(width: 34)
            VStack(alignment: .leading, spacing: 4) {
                HStack {
                    Text(item.camera).font(.headline)
                    if item.isToday {
                        Label("in registrazione", systemImage: "record.circle").font(.caption2.weight(.semibold))
                            .foregroundStyle(.red).labelStyle(.titleAndIcon)
                    }
                    Spacer()
                    Text(fmtSize(item.size)).font(.caption).foregroundStyle(.secondary)
                }
                DayTimeline(events: model.events(camera: item.camera, day: item.date), span: model.spans[item.id], height: 10, marker: nil, onPick: nil)
            }
        }
        .padding(.vertical, 6)
    }
}

/// Linea del giorno 0-24 h con i segni degli eventi (rossi = avvisi, blu = persona, grigi = non confermati).
struct DayTimeline: View {
    let events: [MediaItem]
    var span: (Double, Double)? = nil       // tratto registrato
    var height: CGFloat = 10
    var marker: Double?                    // secondi dalla mezzanotte (punto in riproduzione)
    var onPick: ((Double) -> Void)?

    func secs(_ d: Date) -> Double { d.timeIntervalSince(Calendar.current.startOfDay(for: d)) }
    func eventWord(_ e: MediaItem) -> String {
        e.kind == .blinding ? L("Telecamera accecata") : e.isEstraneo ? L("Estraneo") : e.confirmed ? L("Persona") : L("Non confermato")
    }

    var body: some View {
        GeometryReader { geo in
            let w = geo.size.width
            ZStack(alignment: .leading) {
                RoundedRectangle(cornerRadius: height / 2).fill(Color.primary.opacity(0.08))
                if let (a, b) = span, b > a {
                    RoundedRectangle(cornerRadius: height / 2).fill(Color.accentColor.opacity(0.45))
                        .frame(width: max(height, w * (b - a) / 86400), height: height)
                        .offset(x: w * a / 86400)
                        .help(L("Registrato dalle %@ alle %@", String(format: "%02d:%02d", Int(a) / 3600, (Int(a) % 3600) / 60), String(format: "%02d:%02d", Int(b) / 3600, (Int(b) % 3600) / 60)))
                }
                ForEach(events) { e in
                    RoundedRectangle(cornerRadius: 1.5).fill(eventTint(e))
                        .overlay(RoundedRectangle(cornerRadius: 1.5).stroke(Color.black.opacity(0.25), lineWidth: 0.5))
                        .frame(width: 3, height: height + 4)
                        .offset(x: w * secs(e.date) / 86400 - 1.5)
                        .help(L("%@ alle %@", eventWord(e), fmtDate(e.date, "HH:mm")))
                        .onTapGesture { onPick?(max(0, secs(e.date) - 10)) }
                }
                if let m = marker {
                    Circle().fill(Color.white).overlay(Circle().stroke(Color.accentColor, lineWidth: 3))
                        .frame(width: height + 8, height: height + 8)
                        .offset(x: w * m / 86400 - (height + 8) / 2)
                }
            }
            .frame(height: height + 8)
            .contentShape(Rectangle())
            .gesture(DragGesture(minimumDistance: 0).onEnded { v in
                guard let pick = onPick else { return }
                pick(min(86399, max(0, Double(v.location.x / w) * 86400)))
            })
        }
        .frame(height: height + 8)
    }
}

// ---------------------------------------------------------------- dettaglio

struct PlayerView: NSViewRepresentable {
    let player: AVPlayer
    func makeNSView(context: Context) -> AVPlayerView {
        let v = AVPlayerView()
        v.controlsStyle = .floating
        v.showsFullScreenToggleButton = true
        v.player = player
        return v
    }
    func updateNSView(_ v: AVPlayerView, context: Context) { if v.player !== player { v.player = player } }
}

struct MediaDetail: View {
    @ObservedObject var model: BrowserModel
    let item: MediaItem
    @State private var player: AVPlayer?
    @State private var showPhoto = false
    @State private var showDetail = false      // spezzone dell'obiettivo di dettaglio (telecamere a due obiettivi)
    @State private var confirmTrash = false
    @State private var error: String?
    // registrazioni continue
    @State private var segStart: Double?
    @State private var segURL: URL?
    @State private var loadingSeg = false

    var title: String {
        switch item.kind {
        case .event:
            if item.isEstraneo { return L("Estraneo nella proprietà") }
            return item.confirmed ? L("Persona confermata") : L("Possibile persona, non confermata")
        case .blinding: return L("Telecamera accecata o oscurata")
        case .vehicle: return L("Veicolo in movimento")
        case .recording: return L("Registrazione continua")
        case .clip: return L("Clip dalla Live view")
        case .screenshot: return L("Screenshot dalla Live view")
        }
    }

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 16) {
                VStack(alignment: .leading, spacing: 6) {
                    media
                    keyLegend
                }
                header
                if item.kind == .recording { recordingControls }
                info
                actions
                if let e = error { Label(e, systemImage: "exclamationmark.triangle.fill").foregroundStyle(.orange).font(.callout) }
            }
            .padding(20)
        }
        .onAppear(perform: start)
        .onDisappear { player?.pause(); player = nil; if let u = segURL { try? FileManager.default.removeItem(at: u) } }
        .confirmationDialog("Spostare nel Cestino?", isPresented: $confirmTrash) {
            Button("Sposta nel Cestino", role: .destructive) {
                player?.pause()
                error = model.trash(item)
            }
            Button("Annulla", role: .cancel) {}
        } message: {
            Text(trashMessage)
        }
    }

    /// Testo della conferma del Cestino (con l'avviso dei file trattenuti, 2/12).
    var trashMessage: String {
        let base: String = item.kind == .blinding
                 ? L("La foto della telecamera accecata delle %@ di %@. Puoi recuperarla dal Cestino.", fmtDate(item.date, "HH:mm"), item.camera)
                 : item.kind == .vehicle
                 ? L("Il veicolo delle %@ di %@: filmato e foto. Nell'Analisi forense resterà senza filmato. Puoi recuperarli dal Cestino.", fmtDate(item.date, "HH:mm"), item.camera)
                 : item.kind == .event
                 ? (eventDetailURL(item) != nil
                    ? L("L'evento delle %@ di %@: filmato, foto e filmato del dettaglio. Eliminarlo non insegna niente al sistema e nell'Analisi forense resterà senza filmato: se era un falso allarme, classificalo prima in Analisi forense → Da classificare. Puoi recuperarli dal Cestino.", fmtDate(item.date, "HH:mm"), item.camera)
                    : L("L'evento delle %@ di %@: filmato e foto. Eliminarlo non insegna niente al sistema e nell'Analisi forense resterà senza filmato: se era un falso allarme, classificalo prima in Analisi forense → Da classificare. Puoi recuperarli dal Cestino.", fmtDate(item.date, "HH:mm"), item.camera))
                 : L("%@. Puoi recuperarlo dal Cestino.", item.url.lastPathComponent)
        let held = model.held[item.id] ?? []
        guard !held.isEmpty else { return base }
        return base + "\n\n" + L("ATTENZIONE: questo file è trattenuto: %@. Cestinandolo queste classificazioni o decisioni non si potranno più fare con le immagini.", held.map(\.text).joined(separator: "; "))
    }

    /// filmato a schermo (non la foto): le frecce lo spostano
    var playing: Bool { player != nil && !showPhoto && item.kind != .screenshot && item.kind != .blinding }

    /// Legenda dei tasti, piccola ma sempre visibile sotto il filmato (richiesta dell'autore).
    var keyLegend: some View {
        Text(playing ? L("← → nel filmato · ⌘← ⌘→ evento precedente / successivo") : L("⌘← ⌘→ evento precedente / successivo"))
            .font(.caption).foregroundStyle(.secondary)
            .frame(maxWidth: .infinity, alignment: .trailing)
            .background(alignment: .leading) {
                // ← → senza tasti speciali: 5 secondi indietro / avanti nel filmato
                HStack {
                    Button("") { seek(-5) }.keyboardShortcut(.leftArrow, modifiers: [])
                    Button("") { seek(5) }.keyboardShortcut(.rightArrow, modifiers: [])
                }
                .disabled(!playing)   // senza filmato le frecce restano all'elenco
                .opacity(0).frame(width: 0, height: 0).allowsHitTesting(false).accessibilityHidden(true)
            }
    }

    func seek(_ by: Double) {
        guard playing, let p = player else { return }
        let now = p.currentTime().seconds
        var t = max(0, (now.isFinite ? now : 0) + by)
        if let d = p.currentItem?.duration.seconds, d.isFinite, d > 0 { t = min(t, d) }
        p.seek(to: CMTime(seconds: t, preferredTimescale: 600), toleranceBefore: .zero, toleranceAfter: .zero)
    }

    @ViewBuilder var media: some View {
        ZStack {
            RoundedRectangle(cornerRadius: 12).fill(Color.black)
            if item.kind == .screenshot || item.kind == .blinding || (showPhoto && item.photo != nil), let p = item.photo, let img = NSImage(contentsOf: p) {
                Image(nsImage: img).resizable().aspectRatio(contentMode: .fit)
            } else if let p = player {
                PlayerView(player: p)
            } else if item.kind == .recording {
                VStack(spacing: 10) {
                    if loadingSeg { ProgressView().controlSize(.large).tint(.white); Text("Preparo il filmato…").foregroundStyle(.white.opacity(0.7)) }
                    else {
                        Image(systemName: "hand.tap").font(.largeTitle).foregroundStyle(.white.opacity(0.5))
                        Text("Clicca sulla linea del giorno qui sotto, o su un evento, per guardare da quel momento")
                            .multilineTextAlignment(.center).foregroundStyle(.white.opacity(0.7)).padding(.horizontal, 30)
                    }
                }
            }
        }
        .aspectRatio(16 / 9, contentMode: .fit)
        .clipShape(RoundedRectangle(cornerRadius: 12))
        .overlay(alignment: .topTrailing) {
            if item.kind == .event || item.kind == .vehicle, item.photo != nil || eventDetailURL(item) != nil {
                let detail = eventDetailURL(item)
                Picker("", selection: Binding(get: { showPhoto ? 2 : (showDetail ? 1 : 0) }, set: { v in
                    let wasDetail = showDetail
                    showPhoto = v == 2
                    showDetail = v == 1
                    if showPhoto { player?.pause(); return }
                    if wasDetail != showDetail {     // altro obiettivo: stesso istante dello spezzone
                        let t = player?.currentTime() ?? .zero
                        let p = AVPlayer(url: showDetail ? (detail ?? item.url) : item.url)
                        p.seek(to: t)
                        player = p
                    }
                    player?.play()
                })) {
                    Label("Video", systemImage: "play.fill").tag(0)
                    if detail != nil {
                        if eventDetailMissed(item) { Label("Dettaglio (non inquadrato)", systemImage: "exclamationmark.triangle").tag(1) }
                        else { Label("Dettaglio", systemImage: "scope").tag(1) }
                    }
                    if item.photo != nil { Label("Foto", systemImage: "person.crop.rectangle").tag(2) }
                }
                .pickerStyle(.segmented).labelsHidden().fixedSize().padding(10)
                .help(item.kind == .vehicle ? L("La foto mostra con il riquadro il veicolo") : detail != nil ? (eventDetailMissed(item)
                                       ? L("Il secondo obiettivo non ha inquadrato la persona: l'evento resta quello del primo obiettivo. La foto mostra con il riquadro la figura riconosciuta")
                                       : L("Dettaglio: lo stesso evento ripreso dal secondo obiettivo. La foto mostra con il riquadro la figura riconosciuta"))
                                    : L("La foto mostra con il riquadro la figura riconosciuta"))
            }
        }
    }

    var header: some View {
        HStack(alignment: .center, spacing: 12) {
            VStack(alignment: .leading, spacing: 4) {
                HStack(spacing: 8) {
                    Text(title).font(.title2.weight(.semibold))
                    VerdictBadge(item: item)
                    if let rs = model.held[item.id], !rs.isEmpty { HeldBadge(item: item, reasons: rs) }
                }
                Text(item.kind == .recording
                     ? "\(item.camera) · \(dayTitle(item.date))"
                     : L("%@ · %@ alle %@", item.camera, dayTitle(item.date), fmtDate(item.date, "HH:mm:ss")))
                    .foregroundStyle(.secondary)
            }
            Spacer()
            ControlGroup {
                Button { if let m = model.neighbor(-1) { model.selection = m.id } } label: { Image(systemName: "chevron.left") }
                    .disabled(model.neighbor(-1) == nil).help("Più recente (⌘←)")
                Button { if let m = model.neighbor(1) { model.selection = m.id } } label: { Image(systemName: "chevron.right") }
                    .disabled(model.neighbor(1) == nil).help("Più vecchio (⌘→)")
            }
            .fixedSize()
        }
    }

    @ViewBuilder var recordingControls: some View {
        let evs = model.events(camera: item.camera, day: item.date)
        VStack(alignment: .leading, spacing: 8) {
            DayTimeline(events: evs, span: model.spans[item.id], height: 14, marker: segStart, onPick: { load(at: $0) })
            HStack {
                ForEach([0, 6, 12, 18, 24], id: \.self) { h in
                    Text(String(format: "%02d:00", h)).font(.caption2.monospacedDigit()).foregroundStyle(.secondary)
                    if h < 24 { Spacer() }
                }
            }
            if let s = segStart {
                Text("Stai guardando dalle \(clock(s)) alle \(clock(min(86399, s + RecordingSegment.length))). Clicca un altro punto per spostarti.")
                    .font(.caption).foregroundStyle(.secondary)
            }
            if !evs.isEmpty {
                ScrollView(.horizontal, showsIndicators: false) {
                    HStack(spacing: 6) {
                        ForEach(evs) { e in
                            Button { load(at: max(0, secs(e.date) - 10)) } label: {
                                Label(fmtDate(e.date, "HH:mm"), systemImage: e.kind == .blinding ? "eye.slash.fill"
                                      : e.isEstraneo ? "exclamationmark.triangle.fill" : e.confirmed ? "person.fill" : "questionmark")
                            }
                            .buttonStyle(.bordered).tint(eventTint(e)).controlSize(.small)
                            .help("Guarda la registrazione da poco prima dell'evento")
                        }
                    }
                }
            }
        }
        .padding(12)
        .background(Color(nsColor: .controlBackgroundColor), in: RoundedRectangle(cornerRadius: 10))
    }

    var info: some View {
        Grid(alignment: .leading, horizontalSpacing: 16, verticalSpacing: 6) {
            if item.kind == .event {
                GridRow {
                    Text("Esito").foregroundStyle(.secondary)
                    Text(item.isEstraneo ? L("Persona confermata dentro la proprietà, non riconosciuta come familiare")
                         : item.confirmed ? L("Persona confermata") : L("Il sistema ha visto una figura, ma la seconda verifica non l'ha confermata come persona"))
                }
            }
            if item.kind == .blinding {
                GridRow {
                    Text("Esito").foregroundStyle(.secondary)
                    Text(blindingText)
                }
                if let a = item.alert, a.ended, let d = a.duration {
                    GridRow { Text("Durata").foregroundStyle(.secondary); Text("immagine tornata normale dopo \(fmtDuration(d))") }
                }
            }
            if let a = item.alert {
                GridRow {
                    Text("Avviso").foregroundStyle(.secondary)
                    Label(a.text.prefix(1).uppercased() + a.text.dropFirst(),
                          systemImage: a.sent.isEmpty ? "bell.slash" : "bell.fill")
                        .foregroundStyle(a.sent.isEmpty ? Color.secondary : Color.primary)
                }
            }
            if let d = model.durations[item.id] {
                GridRow { Text("Durata").foregroundStyle(.secondary); Text(fmtDuration(d)) }
            }
            GridRow { Text("Dimensione").foregroundStyle(.secondary); Text(fmtSize(item.size)) }
            GridRow {
                Text("File").foregroundStyle(.secondary)
                Text(item.url.lastPathComponent).lineLimit(1).truncationMode(.middle).textSelection(.enabled)
            }
        }
        .font(.callout)
    }

    var blindingText: String {
        let k = item.alert?.kind ?? item.verdict ?? ""
        return ["abbagliamento": L("Abbagliamento (luce diretta nell'obiettivo)"),
                "oscuramento": L("Oscuramento (obiettivo coperto o immagine nera)"),
                "sfocatura": L("Sfocatura (obiettivo spruzzato o coperto)")][k] ?? L("Immagine persa")
    }

    var actions: some View {
        ViewThatFits(in: .horizontal) {
            actionRow(level: 0)
            actionRow(level: 1)
            actionRow(level: 2)
        }
    }

    func actionRow(level: Int) -> some View {
        HStack(spacing: 10) {
            if item.kind == .event || item.kind == .vehicle {
                // si classifica solo nell'Analisi forense: questa finestra serve a guardare
                Button { openForensicForEvent(named: item.eventName) } label: {
                    actLabel(L("Classifica…"), "tag", level, short: L("Classifica"))
                }
                .help("Apri questo evento nell'Analisi forense, dove si dice chi o cosa era")
            }
            if item.kind != .recording {
                let photoOnly = item.kind == .screenshot || item.kind == .blinding
                Button { NSWorkspace.shared.open(item.url) } label: {
                    actLabel(photoOnly ? L("Apri in Anteprima") : L("Apri in QuickTime"), "arrow.up.forward.app", level,
                             short: photoOnly ? L("Anteprima") : "QuickTime")
                }
            } else if let u = segURL {
                Button { NSWorkspace.shared.open(u) } label: { actLabel(L("Apri questo tratto"), "arrow.up.forward.app", level, short: L("Apri")) }
            }
            Button { NSWorkspace.shared.activateFileViewerSelecting([item.url]) } label: { actLabel(L("Mostra nel Finder"), "folder", level, short: "Finder") }
            if item.kind != .recording {
                ShareLink(item: item.url) { actLabel(L("Condividi"), "square.and.arrow.up", level) }
            }
            Spacer()
            Button(role: .destructive) { confirmTrash = true } label: { actLabel(L("Cestino"), "trash", level) }
                .disabled(item.kind == .recording && item.isToday)
                .help(item.kind == .recording && item.isToday ? L("La registrazione di oggi è ancora in scrittura") : L("Sposta nel Cestino"))
        }
        .controlSize(.large)
    }

    /// level 0 = nome intero, 1 = nome breve, 2 = solo icona (colonna stretta)
    @ViewBuilder func actLabel(_ t: String, _ icon: String, _ level: Int, short: String? = nil) -> some View {
        if level >= 2 { Image(systemName: icon).help(t) }
        else { Label(level == 1 ? (short ?? t) : t, systemImage: icon).help(t) }
    }

    func secs(_ d: Date) -> Double { d.timeIntervalSince(Calendar.current.startOfDay(for: d)) }
    func clock(_ s: Double) -> String { String(format: "%02d:%02d", Int(s) / 3600, (Int(s) % 3600) / 60) }

    func start() {
        switch item.kind {
        case .event, .vehicle, .clip:
            let p = AVPlayer(url: item.url)
            player = p
            p.play()
        case .recording:
            // si parte dal primo evento del giorno, se c'e'
            if let e = model.events(camera: item.camera, day: item.date).first { load(at: max(0, secs(e.date) - 10)) }
            else if let (a, _) = model.spans[item.id] { load(at: a) }
        case .screenshot, .blinding:
            break
        }
    }

    func load(at s: Double) {
        guard !loadingSeg else { return }
        loadingSeg = true
        player?.pause(); player = nil
        error = nil
        let old = segURL
        let ts = item.url
        DispatchQueue.global(qos: .userInitiated).async {
            let r = RecordingSegment.extract(ts, at: s)
            DispatchQueue.main.async {
                loadingSeg = false
                if let o = old { try? FileManager.default.removeItem(at: o) }
                guard let (u, from) = r else {
                    segURL = nil
                    error = L("Questo momento non è nella registrazione (la telecamera non registrava, o il file è più corto).")
                    return
                }
                segURL = u; segStart = from
                let p = AVPlayer(url: u); player = p; p.play()
            }
        }
    }
}


/// Badge sull'anteprima (2/12, l'autore): il file non viene cancellato dalla rotazione finche' non si fa cio' che lo
/// trattiene; clic = elenco con i pulsanti per farlo.
struct HeldBadge: View {
    let item: MediaItem
    let reasons: [HeldReason]
    @State private var open = false

    var pendingClass: Bool { reasons.contains { $0.motivo == "classificazione" || $0.motivo == "verifica" } }
    var title: String {
        pendingClass ? L("Classificazioni in sospeso")
            : reasons.contains { $0.motivo == "analisi" } ? L("Da decidere nell'analisi") : L("Giornata da analizzare")
    }
    var tint: Color { pendingClass ? .orange : reasons.contains { $0.motivo == "analisi" } ? .blue : .gray }

    var body: some View {
        Button { open = true } label: {
            Label(title, systemImage: pendingClass ? "tag" : "archivebox")
                .font(.caption2.weight(.bold)).foregroundStyle(.white)
                .padding(.horizontal, 7).padding(.vertical, 3)
                .background(tint, in: Capsule())
        }
        .buttonStyle(.plain)
        .help("Non viene cancellato con la rotazione finché non fai ciò che lo trattiene: clic per vedere cosa")
        .popover(isPresented: $open, arrowEdge: .bottom) {
            VStack(alignment: .leading, spacing: 10) {
                Text("Perché resta sul disco").font(.headline)
                ForEach(Array(reasons.enumerated()), id: \.offset) { _, r in
                    HStack(spacing: 8) {
                        Text("• " + r.text).font(.callout).fixedSize(horizontal: false, vertical: true)
                        Spacer(minLength: 8)
                        if r.motivo == "classificazione" || r.motivo == "verifica" {
                            Button("Classifica…") { open = false; openForensicForEvent(named: r.evento ?? item.eventName) }
                                .controlSize(.small)
                        } else if r.motivo == "analisi" {
                            Button("Apri l'analisi") { open = false; (NSApp.delegate as? App)?.forensic.show(tab: 5) }
                                .controlSize(.small)
                        }
                    }
                }
                if reasons.allSatisfy({ $0.motivo == "giornata" }) {
                    Text("L'analisi della giornata parte da sola quando tutti i suoi eventi con persone e veicoli sono classificati.")
                        .font(.caption).foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true)
                }
            }
            .padding(14).frame(width: 380)
        }
    }
}
