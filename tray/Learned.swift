import SwiftUI
import AppKit

// Scheda «Imparati» della finestra «Analisi forense» (26/11, scelta dell'autore): al posto delle pagine Animali e Oggetti.
// Quando una figura e' classificata «oggetti» o «animali» le sue prove si possono togliere, ma il sistema deve saperla
// riconoscere e scartare da solo: oggetti -> memoria della scena, animali -> impronta d'aspetto nella galleria. Qui si
// vede, per ogni oggetto e animale, se il filtro c'e' davvero, con una miniatura che resta anche senza le prove.
// Dati: elementi.py --imparati; azioni: --dimentica (oggetti), --dimentica-animale, --non-imparato.

struct ELearned: Identifiable {
    let id: String; let gruppo: String; let nome: String?; let telecamere: [String]; let visto: Int
    let ultimo: String?; let miniatura: String?; let foto: String?; let box: [Double]?
    let stato: String; let spiegazione: String; let conImmagini: Int
    let impronte: Int; let inMemoria: Bool; let nonImparati: Int
    init(_ d: [String: Any]) {
        id = d["id"] as? String ?? ""; gruppo = d["gruppo"] as? String ?? ""; nome = d["nome"] as? String
        telecamere = d["telecamere"] as? [String] ?? []; visto = (d["visto"] as? NSNumber)?.intValue ?? 0
        ultimo = d["ultimo"] as? String; miniatura = d["miniatura"] as? String
        let r = d["ritratto"] as? [String: Any]
        foto = r?["foto"] as? String; box = (r?["riquadro"] as? [NSNumber])?.map(\.doubleValue)
        stato = d["stato"] as? String ?? ""; spiegazione = d["spiegazione"] as? String ?? ""
        conImmagini = (d["con_immagini"] as? NSNumber)?.intValue ?? 0
        impronte = (d["impronte"] as? NSNumber)?.intValue ?? 0
        inMemoria = d["in_memoria_scena"] as? Bool ?? false
        nonImparati = (d["non_imparati"] as? NSNumber)?.intValue ?? 0
    }
    var isAnimal: Bool { gruppo == "animali" }
    var title: String { elementName(nome, gruppo, id) }
    var cameras: String { telecamere.isEmpty ? L("telecamera sconosciuta") : telecamere.joined(separator: ", ") }
    /// Da sistemare: il sistema non lo sa ancora riconoscere, puo' ancora far scattare eventi.
    var toFix: Bool { stato != "filtrato" && stato != "in attesa" }
    // in corso = grigio (non c'e' niente da fare); da sistemare = colore degli avvisi, sempre con il triangolo
    var stateColor: Color { stato == "filtrato" ? .green : (stato == "in attesa" ? .secondary : warningColor) }
    var stateIcon: String { stato == "filtrato" ? "checkmark.circle.fill" : (stato == "in attesa" ? "clock" : "exclamationmark.triangle.fill") }
    var stateTitle: String {
        switch stato {
        case "filtrato": return isAnimal ? L("Riconosciuto") : L("Ignorato dalla sorveglianza")
        case "in attesa": return L("In corso")
        default: return L("Non ancora imparato")
        }
    }
}

final class LearnedModel: ObservableObject {
    @Published var items: [ELearned] = []
    @Published var loading = false
    @Published var loadError: String?
    @Published var filter = "tutti"          // tutti / oggetti / animali / da_sistemare
    @Published var search = ""
    @Published var selected: String?
    @Published var busy = false
    @Published var message: String?
    @Published var notice: String?

    var shown: [ELearned] {
        items.filter { i in
            (filter == "tutti" || (filter == "da_sistemare" ? i.toFix : i.gruppo == filter))
                && (search.isEmpty || i.title.localizedCaseInsensitiveContains(search)
                    || i.cameras.localizedCaseInsensitiveContains(search))
        }
    }
    var current: ELearned? { items.first { $0.id == selected } }

    func load() {
        loading = true
        runAppScript("elementi.py", ["--imparati"], timeout: 120) { [weak self] o in
            absorbElementNumbers(o)
            guard let self else { return }
            self.loading = false
            guard let d = o as? [String: Any] else { self.loadError = elementsReadError(); return }
            self.loadError = nil
            let objs = (d["oggetti"] as? [[String: Any]] ?? []).map(ELearned.init)
            let anis = (d["animali"] as? [[String: Any]] ?? []).map(ELearned.init)
            self.items = (objs + anis).sorted { ($0.ultimo ?? "") > ($1.ultimo ?? "") }
            if let s = self.selected, !self.items.contains(where: { $0.id == s }) { self.selected = nil }
        }
    }

    private func run(_ args: [String], ok: @escaping ([String: Any]) -> Void) {
        busy = true; message = nil; notice = nil
        runAppScript("elementi.py", args) { [weak self] o in
            guard let self else { return }
            self.busy = false
            if let d = o as? [String: Any], d["errore"] == nil { ok(d) } else { self.message = elementsFailure(o) }
            self.load()
        }
    }

    /// «Dimentica»: oggetti come la vecchia pagina Oggetti (la memoria della scena lo dimentica), animali fuori dalla
    /// galleria (le rilevazioni senza immagini si eliminano).
    func forget(_ i: ELearned) {
        if i.isAnimal {
            run(["--dimentica-animale", i.id]) { [weak self] d in
                let gone = (d["eliminate"] as? NSNumber)?.intValue ?? 0, back = (d["tornate"] as? NSNumber)?.intValue ?? 0
                var t = L("«%@» non è più fra gli animali conosciuti: eventi e presenze simili non vengono più scartati.", i.title)
                if gone > 0 { t += gone == 1 ? " " + L("1 passaggio senza immagini eliminato.") : " " + L("%lld passaggi senza immagini eliminati.", gone) }
                if back > 0 { t += " " + L("%lld immagini tornano in «Da classificare».", back) }
                self?.notice = t
            }
        } else {
            run(["--dimentica", i.id]) { [weak self] d in
                let k = (d["da_dimenticare"] as? NSNumber)?.intValue ?? 0
                self?.notice = k > 0 ? L("«%@» non verrà più ignorato: la sorveglianza lo dimentica entro 2 minuti (col programma acceso). Le sue immagini rimaste tornano in «Da classificare».", i.title)
                                     : L("«%@» tolto dagli oggetti (la memoria della scena non lo conosceva). Le sue immagini rimaste tornano in «Da classificare».", i.title)
            }
        }
    }

    /// «Non è un oggetto / animale…»: la classificazione era sbagliata, le immagini tornano da classificare.
    func wrong(_ i: ELearned) {
        run(["--non-imparato", i.id]) { [weak self] _ in
            self?.notice = i.isAnimal ? L("«%@» tolto dagli animali: le sue immagini sono di nuovo in «Da classificare».", i.title)
                                      : L("«%@» tolto dagli oggetti: le sue immagini sono di nuovo in «Da classificare».", i.title)
        }
    }
}

struct EMergeKind: Identifiable { let id: String }

struct LearnedView: View {
    @ObservedObject var model: LearnedModel
    /// Pagine degli animali e degli oggetti: proposte di accorpamento dubbie (accorpa.py, 30/11)
    @ObservedObject var animals: ElementsPageModel
    @ObservedObject var objects: ElementsPageModel
    @State private var mergesOf: String?          // «animali» / «oggetti»: foglio delle proposte aperto
    @State private var forgetAsk: ELearned?
    @State private var wrongAsk: ELearned?

    private let cols = [GridItem(.adaptive(minimum: 150, maximum: 190), spacing: 12)]

    var body: some View {
        VStack(spacing: 0) {
            HStack(spacing: 10) {
                Picker("", selection: $model.filter) {
                    Text("Tutti (\(model.items.count))").tag("tutti")
                    Text("Oggetti (\(model.items.filter { !$0.isAnimal }.count))").tag("oggetti")
                    Text("Animali (\(model.items.filter { $0.isAnimal }.count))").tag("animali")
                    Text("Da sistemare (\(model.items.filter(\.toFix).count))").tag("da_sistemare")
                }
                .pickerStyle(.segmented).labelsHidden().frame(maxWidth: 520)
                TextField("Cerca per nome, codice o telecamera", text: $model.search).textFieldStyle(.roundedBorder).frame(maxWidth: 280)
                Spacer()
                ForEach([(animals, "animali"), (objects, "oggetti")], id: \.1) { pm, k in
                    if !pm.merges.isEmpty {
                        Button("\(pm.mergesTitle) (\(pm.mergesTotal))") { mergesOf = k }
                            .help("Si somigliano ma il sistema non li ha uniti da solo: decidi tu")
                    }
                }
                if model.loading { ProgressView().controlSize(.small) }
                Button { model.load(); animals.loadMerges(); objects.loadMerges() } label: { Image(systemName: "arrow.clockwise") }.help("Aggiorna")
            }
            .padding(12)
            Text("Oggetti e animali che hai classificato: la sorveglianza li riconosce e li scarta da sola, senza avvisarti. Le loro prove possono essere già state tolte: resta una miniatura.")
                .font(.caption).foregroundStyle(.secondary).frame(maxWidth: .infinity, alignment: .leading)
                .padding(.horizontal, 12).padding(.bottom, 4)
            legend.padding(.horizontal, 12).padding(.bottom, 8)
            if let n = model.notice { bar(n, icon: "info.circle", color: .blue) { model.notice = nil } }
            if let m = model.message { bar(m, icon: "exclamationmark.triangle", color: .red) { model.message = nil } }
            if let e = model.loadError { bar(e, icon: "exclamationmark.triangle", color: .red) { model.loadError = nil } }
            Divider()
            HStack(spacing: 0) {
                ScrollView {
                    if model.shown.isEmpty && !model.loading {
                        Text(model.items.isEmpty ? L("Niente qui per ora: gli oggetti e gli animali classificati compaiono qui.")
                             : model.filter == "da_sistemare" && model.search.isEmpty ? L("Niente da sistemare: il sistema sa riconoscere tutti gli oggetti e gli animali classificati.")
                             : L("Nessun oggetto o animale con questi filtri."))
                            .foregroundStyle(.secondary).padding(40)
                    }
                    LazyVGrid(columns: cols, spacing: 12) {
                        ForEach(model.shown) { i in tile(i) }
                    }
                    .padding(12)
                }
                if let i = model.current {
                    Divider()
                    detail(i).frame(width: 300)
                }
            }
        }
        .onAppear { model.load(); animals.loadMerges(); objects.loadMerges() }
        .sheet(item: Binding(get: { mergesOf.map { EMergeKind(id: $0) } }, set: { mergesOf = $0?.id })) { k in
            VStack(spacing: 0) {
                MergeProposalsView(model: k.id == "animali" ? animals : objects)
                HStack { Spacer(); Button("Chiudi") { mergesOf = nil; model.load() }.keyboardShortcut(.cancelAction) }.padding(12)
            }
            .frame(minWidth: 820, minHeight: 600)
        }
        .alert(item: $forgetAsk) { i in
            Alert(title: Text(i.isAnimal ? L("Dimenticare «%@»?", i.title) : L("Non ignorare più «%@»?", i.title)),
                  message: Text(i.isAnimal
                    ? L("Esce dagli animali conosciuti: eventi e presenze simili non verranno più scartati in automatico. I passaggi senza immagini vengono eliminati dall'archivio; quelli con immagini tornano in «Da classificare». Si può rifare classificandolo di nuovo «Animali».")
                    : L("La sorveglianza tornerà ad aprire eventi in quel punto. Le immagini rimaste tornano in «Da classificare», dove potrai dire cos'è; per ignorarlo di nuovo va classificato ancora «Oggetti».")),
                  primaryButton: .destructive(Text(i.isAnimal ? L("Dimentica") : L("Non ignorarlo più"))) { model.forget(i) }, secondaryButton: .cancel(Text("Annulla")))
        }
        .sheet(item: $wrongAsk) { i in
            VStack(alignment: .leading, spacing: 12) {
                Text(i.isAnimal ? L("«%@» non è un animale?", i.title) : L("«%@» non è un oggetto?", i.title)).font(.headline)
                Text(i.isAnimal
                     ? L("Esce dagli animali conosciuti e le sue %lld immagini tornano in «Da classificare», dove potrai dire cos'è. Finché non è riclassificato, eventi e presenze simili non vengono scartati.", i.conImmagini)
                     : L("La sorveglianza smette di ignorarlo (entro 2 minuti, col programma acceso) e le sue %lld immagini tornano in «Da classificare», dove potrai dire cos'è.", i.conImmagini))
                    .fixedSize(horizontal: false, vertical: true)
                HStack {
                    Spacer()
                    Button("Annulla") { wrongAsk = nil }.keyboardShortcut(.cancelAction)
                    Button("Rimetti da classificare") { model.wrong(i); wrongAsk = nil }.keyboardShortcut(.defaultAction)
                }
            }
            .padding(20).frame(width: 420)
        }
    }

    func bar(_ text: String, icon: String, color: Color, close: @escaping () -> Void) -> some View {
        HStack(spacing: 8) {
            Image(systemName: icon).foregroundStyle(color)
            Text(text).font(.callout).fixedSize(horizontal: false, vertical: true)
            Spacer(minLength: 0)
            Button { close() } label: { Image(systemName: "xmark") }.buttonStyle(.borderless).help("Chiudi")
        }
        .padding(10).background(color.opacity(0.08))
    }

    /// Legenda dello stato: le stesse parole di stateTitle, con icona (il colore da solo non basta).
    var legend: some View {
        HStack(spacing: 14) {
            Label("Ignorato o riconosciuto", systemImage: "checkmark.circle.fill").foregroundStyle(.green)
            Label("In corso", systemImage: "clock").foregroundStyle(.secondary)
            Label("Non ancora imparato: può ancora far scattare eventi", systemImage: "exclamationmark.triangle.fill").foregroundStyle(warningColor)
            Spacer(minLength: 0)
        }
        .font(.caption)
    }

    func thumb(_ i: ELearned, height: CGFloat) -> some View {
        Group {
            if let m = i.miniatura { ElementImage(path: m, maxPixel: 320) }
            else { ElementImage(path: i.foto, box: i.box, crop: i.box != nil, maxPixel: 320) }
        }
        .frame(height: height).frame(maxWidth: .infinity)
        .clipShape(RoundedRectangle(cornerRadius: 6))
    }

    func tile(_ i: ELearned) -> some View {
        let sel = model.selected == i.id
        return VStack(alignment: .leading, spacing: 4) {
            ZStack(alignment: .topTrailing) {
                thumb(i, height: 100)
                Image(systemName: i.stateIcon).font(.caption).foregroundStyle(i.stateColor)
                    .padding(3).background(Circle().fill(.background.opacity(0.85))).padding(4)
                    .help(i.stateTitle).accessibilityLabel(i.stateTitle)
            }
            HStack(spacing: 4) {
                Image(systemName: i.isAnimal ? "pawprint" : "cube").font(.caption2).foregroundStyle(elementGroupColor(i.gruppo))
                Text(i.title).font(.caption.weight(i.nome == nil ? .regular : .semibold)).lineLimit(1).truncationMode(.middle)
            }
            Text(i.cameras).font(.caption2).foregroundStyle(.secondary).lineLimit(1)
            if i.stato != "filtrato" {
                Text(i.stateTitle).font(.caption2.weight(.semibold)).foregroundStyle(i.stateColor).lineLimit(1)
            }
            Text((i.visto == 1 ? L("visto 1 volta") : L("visto %lld volte", i.visto)) + (i.ultimo.map { " · " + L("ultima %@", elementTime($0)) } ?? ""))
                .font(.caption2).foregroundStyle(.secondary).lineLimit(1)
        }
        .padding(6)
        .background(RoundedRectangle(cornerRadius: 8).fill(sel ? Color.accentColor.opacity(0.18) : Color.secondary.opacity(0.06)))
        .overlay(RoundedRectangle(cornerRadius: 8).stroke(sel ? Color.accentColor : .clear, lineWidth: 1.5))
        .contentShape(Rectangle())
        .onTapGesture { model.selected = sel ? nil : i.id }
    }

    func detail(_ i: ELearned) -> some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 10) {
                thumb(i, height: 170)
                Text(i.title).font(.headline).textSelection(.enabled)
                Text(i.id).font(.caption.monospaced()).foregroundStyle(.secondary).textSelection(.enabled)
                Label(i.isAnimal ? L("Animale") : L("Oggetto"), systemImage: i.isAnimal ? "pawprint" : "cube").font(.callout)
                Text(i.cameras).font(.callout)
                Text((i.visto == 1 ? L("Visto 1 volta") : L("Visto %lld volte", i.visto)) + (i.ultimo.map { ", " + L("l'ultima il %@", elementTime($0)) } ?? "")).font(.callout)
                HStack(alignment: .top, spacing: 6) {
                    Image(systemName: i.stateIcon).font(.callout).foregroundStyle(i.stateColor)
                    VStack(alignment: .leading, spacing: 2) {
                        Text(i.stateTitle).font(.callout.weight(.semibold))
                        Text(i.spiegazione).font(.caption).foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true)
                        if !i.isAnimal && i.nonImparati > 0 {
                            Label(i.nonImparati == 1 ? L("1 passaggio non imparato: nell'evento si era spostato.")
                                                     : L("%lld passaggi non imparati: nell'evento si era spostato.", i.nonImparati),
                                  systemImage: "exclamationmark.triangle.fill").font(.caption).foregroundStyle(warningColor)
                        }
                    }
                }
                Text(i.conImmagini > 0 ? L("Immagini ancora presenti: %lld.", i.conImmagini) : L("Prove tolte: resta solo la miniatura."))
                    .font(.caption).foregroundStyle(.secondary)
                Divider()
                if i.isAnimal {
                    Button("Dimentica…", role: .destructive) { forgetAsk = i }.disabled(model.busy)
                        .help("Esce dagli animali conosciuti: non viene più scartato in automatico")
                    Button("Non è un animale…") { wrongAsk = i }
                        .disabled(model.busy || i.conImmagini == 0)
                    Text(i.conImmagini == 0 ? L("«Non è un animale» non serve più: non ci sono immagini da riclassificare.")
                                            : L("«Non è un animale»: la classificazione era sbagliata, le immagini tornano in «Da classificare»."))
                        .font(.caption).foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true)
                } else {
                    // per un oggetto «Dimentica» e «Non è un oggetto» facevano la stessa cosa (elementi.wrong_learned):
                    // un solo pulsante
                    Button("Non ignorarlo più…", role: .destructive) { forgetAsk = i }.disabled(model.busy)
                        .help("La sorveglianza tornerà ad aprire eventi in quel punto; le immagini rimaste tornano in «Da classificare» per dire cos'è")
                }
                if model.busy { ProgressView().controlSize(.small) }
            }
            .padding(12)
        }
    }
}
