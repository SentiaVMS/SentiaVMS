import AppKit
import SwiftUI

/// Finestra «Analisi forense»: classificazione,
/// schede dell'archivio degli elementi e dell'analisi comportamentale (comportamenti.py).

// ---------------------------------------------------------------- stato della finestra

func forensicRoot() -> URL { analysisRoot() }   // cartella_analisi, o <registrazioni>/FORENSE (FolderMove.swift)

final class ForensicModel: ObservableObject {
    @Published var tab = 2            // si apre su «Da classificare»
    @Published var reportToken = 0    // cambia = schede dell'analisi da rileggere (finestra riaperta dal menu)
    // modelli delle schede: vivono quanto la finestra (cambiando scheda restano selezione e scelte)
    lazy var classifyPage = ElementsClassifyModel()
    private var pages: [String: ElementsPageModel] = [:]

    func page(_ which: String) -> ElementsPageModel {
        if let p = pages[which] { return p }
        let p = ElementsPageModel(which: which)
        p.forensic = self
        pages[which] = p
        return p
    }

    /// Ricarica la scheda visibile (finestra gia' aperta, riaperta dal menu): selezione e scelte restano.
    func refreshVisible() {
        switch tab {
        case 2: classifyPage.load()
        case 3: page("persone").load()
        case 4: page("veicoli").load()
        case 6: page("imparati").load()
        default: reportToken += 1
        }
    }
}

/// Pagina «Analisi forense» della finestra unica. Il modello resta finche' la finestra e' aperta: tornando alla pagina
/// si ritrovano scheda, selezione e scelte (le schede si rileggono comparendo).
final class ForensicPageController {
    var model: ForensicModel?

    func show(tab: Int? = nil) {
        let tab = tab == 7 ? 6 : tab            // la vecchia scheda Oggetti (7) e' ora «Imparati» (6)
        let was = (NSApp.delegate as? App)?.main.isShowing(.forensic) == true
        guard (NSApp.delegate as? App)?.main.show(.forensic) == true, let m = model else { return }
        let changed = tab != nil && tab != m.tab      // scheda nuova: si carica da sola quando compare
        if let t = tab { m.tab = t }
        if was && !changed { m.refreshVisible() }     // come tornare alla finestra gia' aperta dal menu
    }

    func pageEntered() {
        guard model == nil else { return }
        let m = ForensicModel()
        if let i = CommandLine.arguments.firstIndex(of: "--forense-scheda"), i + 1 < CommandLine.arguments.count,
           let t = Int(CommandLine.arguments[i + 1]) {   // solo per le prove: 2 Da classificare, 3 Persone, 4 Veicoli,
            // 6 Imparati (anche 7, la vecchia scheda Oggetti), 5 Da archiviare (anche 0), 8 Quadro
            m.tab = t == 7 ? 6 : t
        }
        model = m
        // solo per le prove: --forense-evento NOME fa cio' che fa «Classifica…» in Eventi e registrazioni
        if let i = CommandLine.arguments.firstIndex(of: "--forense-evento"), i + 1 < CommandLine.arguments.count {
            let ev = CommandLine.arguments[i + 1]
            DispatchQueue.main.asyncAfter(deadline: .now() + 2) { openForensicForEvent(named: ev) }
        }
    }

    /// Uscita: come la chiusura della finestra di prima.
    func pageLeft() {
        // ritagli e fotogrammi temporanei (elementi.py --ritaglio / --fotogramma) di oltre un giorno: la pulizia unica
        // dell'app (main.swift, solo $TMPDIR/sentiavms-elementi; sentiavms-memoria la sposta nel Cestino il servizio)
        DispatchQueue.global(qos: .utility).async { cleanTempCaches() }
        (NSApp.delegate as? App)?.updateTodo(force: true)     // promemoria nella barra subito aggiornato
    }

    func windowClosed() { model = nil }
}

// ---------------------------------------------------------------- finestra

struct ForensicView: View {
    @ObservedObject var model: ForensicModel
    static var tabs: [(Int, String)] {
        [(2, L("Da classificare")), (3, L("Persone")), (4, L("Veicoli")), (6, L("Elementi che non generano eventi")),
         (5, L("Da archiviare")), (8, L("Quadro"))]
    }
    var body: some View {
        VStack(spacing: 0) {
            HStack {
                // schede larghe quanto il loro nome: con il controllo a segmenti (tutti larghi come il nome piu' lungo)
                // la prima scheda finiva fuori dalla finestra
                HStack(spacing: 2) {
                    ForEach(Self.tabs, id: \.0) { tag, title in
                        Button { model.tab = tag } label: {
                            Text(title).lineLimit(1).fixedSize()
                                .padding(.horizontal, 12).padding(.vertical, 4)
                                .background(RoundedRectangle(cornerRadius: 6)
                                    .fill(model.tab == tag ? Color.primary.opacity(0.16) : Color.clear))
                                .contentShape(Rectangle())
                        }
                        .buttonStyle(.plain)
                        .accessibilityAddTraits(model.tab == tag ? .isSelected : [])
                    }
                }
                .padding(2)
                .background(RoundedRectangle(cornerRadius: 8).fill(Color.primary.opacity(0.06)))
                Spacer()
                // per esperti: solo l'icona, per non invitare a toccare archivio e registri in catena
                Button { NSWorkspace.shared.open(forensicRoot()) } label: { Image(systemName: "folder") }
                    .buttonStyle(.borderless)
                    .help("Apri la cartella dei dati (per esperti): archivio, registri e prove, da non spostare né modificare")
                    .accessibilityLabel("Apri la cartella dei dati (per esperti)")
            }
            .padding(12)
            Divider()
            switch model.tab {
            case 8: BehaviourOverviewView().id(model.reportToken)
            case 2: ElementsClassifyView(model: model.classifyPage)
            case 3: ElementsPageView(model: model.page("persone")).id("persone")
            case 4: ElementsPageView(model: model.page("veicoli")).id("veicoli")
            case 6, 7: ElementsPageView(model: model.page("imparati")).id("imparati")
            default: BehaviourArchiveView().id(model.reportToken)     // 5 (e 0): «Da archiviare»
            }
        }
        .frame(minWidth: 900, minHeight: 600)
    }
}

