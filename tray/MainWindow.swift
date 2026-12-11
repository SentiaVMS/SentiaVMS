// Finestra unica (fase 3 di docs/APP_NATIVA.md): un menu a sinistra con le quattro schermate di sempre (Live view,
// Eventi e registrazioni, Analisi forense, Impostazioni); ogni pagina e' la schermata di prima, con la sua navigazione.
//
// Come si comportano le pagine:
//  - entrando si fa cio' che faceva l'apertura della sua finestra (o il ritorno a una finestra gia' aperta);
//  - uscendo si fa cio' che faceva la chiusura della sua finestra (Impostazioni: domanda sulle modifiche non salvate,
//    «Resta qui» = si resta; Live view: ffmpeg fermi; Eventi: filmato temporaneo cancellato; Forense: conteggio);
//  - lo stato delle pagine sta nei loro modelli, tenuti finche' la finestra e' aperta: tornando si ritrovano sezione,
//    scheda, selezione e filtri. La Live view si ricollega.
//  - la Live view si puo' staccare in una finestra a parte (LiveController in LiveView.swift).
import AppKit
import SwiftUI

enum AppPage: String, CaseIterable, Identifiable {
    case live, events, forensic, assistant, settings
    var id: String { rawValue }
    var title: String {
        switch self {
        case .live: return L("Live view")
        case .events: return L("Eventi e registrazioni")
        case .forensic: return L("Analisi forense")
        case .assistant: return L("Assistente")
        case .settings: return L("Impostazioni")
        }
    }
    var icon: String {
        switch self {
        case .live: return "video"
        case .events: return "film.stack"
        case .forensic: return "person.text.rectangle"
        case .assistant: return "bubble.left.and.text.bubble.right"
        case .settings: return "gearshape"
        }
    }
}

/// La finestra unica si riconosce da qui (il titolo cambia con la pagina).
let mainWindowID = NSUserInterfaceItemIdentifier("FinestraSentiaVMS")

final class MainWindowController: NSObject, NSWindowDelegate, ObservableObject {
    private static let pageKey = "SentiaVMSPagina"
    private static let sidebarKey = "SentiaVMSMenuNascosto"

    /// Pagina mostrata (ricordata fra un'apertura e l'altra, non nelle prove grafiche con --alta).
    @Published private(set) var page: AppPage = AppPage(rawValue: UserDefaults.standard.string(forKey: pageKey) ?? "") ?? .live {
        didSet { if testWindowSize == nil { UserDefaults.standard.set(page.rawValue, forKey: Self.pageKey) } }
    }
    /// Menu a sinistra visibile o nascosto (pulsante standard della barra della finestra), ricordato come la pagina.
    @Published var columns: NavigationSplitViewVisibility = UserDefaults.standard.bool(forKey: sidebarKey) ? .detailOnly : .all {
        didSet { if testWindowSize == nil { UserDefaults.standard.set(columns == .detailOnly, forKey: Self.sidebarKey) } }
    }
    private(set) var window: NSWindow?
    /// Chat dell'assistente in una colonna a destra della pagina mostrata: si accende quando l'assistente apre una
    /// pagina dell'app (strumento «apri_pagina»), si spegne tornando alla pagina «Assistente», chiudendola dalla
    /// colonna (= «Termina chat») o quando la chat finisce.
    @Published var chatColumn = false

    private var app: App? { NSApp.delegate as? App }

    /// Cosa ha davanti l'utente mentre la chat e' in colonna: va all'assistente insieme a ogni domanda, cosi' «alza
    /// questa soglia» o «configura questa telecamera» si riferiscono alla pagina aperta. Vuoto a chat intera.
    func chatContext() -> String {
        guard chatColumn, window != nil, page != .assistant, let app else { return "" }
        switch page {
        case .live: return "Live view"
        case .events: return "Eventi e registrazioni › " + (app.browser.model?.section.title ?? "")
        case .forensic:
            let tabs = [2: "Da classificare", 3: "Persone", 4: "Veicoli", 5: "Da archiviare", 6: "Elementi che non generano eventi", 8: "Quadro"]
            return "Analisi forense › " + (tabs[app.forensic.model?.tab ?? 2] ?? "")
        case .settings:
            guard let m = app.settings.model else { return "Impostazioni" }
            let sel = m.selection ?? "generale"
            var s = "Impostazioni › " + m.pageTitle(sel)
            if sel.hasPrefix("cam:") { s += " (scheda della telecamera «\(m.pageTitle(sel))»)" }
            else if sel.hasPrefix("sec:") { s += " (voce «\(sel.dropFirst(4))» delle impostazioni)" }
            else if sel == "generale" { s += " (voci generali in cima alle impostazioni, per esempio spazio_libero_minimo_gb, giorni_conservazione, localita, e sezione «generale»)" }
            let pending = m.unsavedChanges()
            if !pending.isEmpty {
                s += ". Modifiche fatte dall'utente nella finestra e NON ancora salvate (gli strumenti leggono ancora i valori di prima; finché non salva, le impostazioni non si possono cambiare con gli strumenti): " + pending.joined(separator: "; ")
            } else if m.dirty { s += ". Ci sono modifiche non salvate nella finestra" }
            return s
        case .assistant: return ""
        }
    }

    /// Pulsante comune a tutte le pagine: apre o chiude la chat di lato (chiuderla da qui non termina la chat).
    func toggleChatColumn() {
        guard page != .assistant else { return }
        chatColumn.toggle()
        if chatColumn { app?.assistant.pageEntered() }
    }

    /// Una pagina chiesta dalla chat (evento «apri» dell'assistente): la chat resta a destra.
    @discardableResult func openFromChat(_ page: String, camera: String) -> Bool {
        guard let app else { return false }
        let wanted: AppPage = page == "live_view" ? .live
            : ["eventi", "avvisi_inviati", "registrazioni"].contains(page) ? .events
            : ["da_classificare", "persone", "veicoli", "da_archiviare", "imparati", "quadro"].contains(page) ? .forensic : .settings
        chatColumn = true
        switch page {
        case "live_view": show(.live)
        case "eventi": app.browser.show(section: .allEvents)
        case "avvisi_inviati": app.browser.show(section: .alerts)
        case "registrazioni": app.browser.show(section: .recordings)
        case "da_classificare": app.forensic.show(tab: 2)
        case "persone": app.forensic.show(tab: 3)
        case "veicoli": app.forensic.show(tab: 4)
        case "da_archiviare": app.forensic.show(tab: 5)
        case "imparati": app.forensic.show(tab: 6)
        case "quadro": app.forensic.show(tab: 8)
        case "impostazioni": show(.settings)
        case "cosa_ti_avvisa": app.settings.show(section: "avvisi")
        case "programmazioni": app.settings.show(section: "programmazioni")
        case "telegram": app.settings.show(section: "sec:notifiche_telegram")
        case "alexa": app.settings.show(section: "sec:notifiche_alexa")
        case "allarme": app.settings.show(section: "sec:allarme_tuya")
        case "automazioni": app.settings.show(section: "sec:azioni_tuya")
        case "simulazione_presenza": app.settings.show(section: "sec:simulazione_presenza")
        case "spazio_su_disco": app.settings.show(section: "spazio")
        case "prestazioni": app.settings.show(section: "prestazioni")
        case "generale": app.settings.show(section: "generale")
        case "server_mcp": app.settings.show(section: "mcp")
        case "telecamera": app.settings.show(camera: camera)
        default: return false
        }
        if self.page == .assistant { chatColumn = false }     // non si e' potuto cambiare pagina: resta la chat intera
        return window != nil && self.page == wanted
    }

    func isShowing(_ p: AppPage) -> Bool { window != nil && page == p }

    /// Apre la finestra (o la porta davanti) sulla pagina. Falso se si resta dove si era: modifiche non salvate nelle
    /// Impostazioni e «Resta qui», un foglio aperto sulla pagina attuale, impostazioni illeggibili.
    @discardableResult func show(_ p: AppPage) -> Bool {
        guard let app else { return false }
        if let w = window, p != page {
            // un foglio (aggiungi telecamera, procedura Alexa, conferme) si chiude prima di cambiare pagina
            if w.attachedSheet != nil { raise(); return false }
            if page == .settings, !app.settings.confirmLeave(closing: false) { raise(); return false }
        }
        if p == .settings, !app.settings.prepare() { return false }
        if p == .assistant { chatColumn = false }
        let entering = window == nil || p != page
        if window != nil, p != page { leave(page) }
        page = p
        let created = window == nil
        if created { createWindow() }
        if entering { enter(p) }
        objectWillChange.send()
        raise()
        if created {
            // come le Impostazioni di prima: sopra le altre finestre all'apertura, poi normale e nessun campo selezionato
            // (un tasto premuto per sbaglio non sovrascrive nulla)
            window?.level = .floating
            DispatchQueue.main.asyncAfter(deadline: .now() + 0.5) { [weak self] in
                self?.window?.level = .normal
                self?.window?.makeFirstResponder(nil)
            }
        }
        return true
    }

    /// Finestra davanti (icona nel Dock finche' c'e' una finestra aperta).
    func raise() {
        guard let w = window else { return }
        NSApp.setActivationPolicy(.regular); NSApp.applicationIconImage = makeAppIcon(512)
        NSApp.activate(ignoringOtherApps: true)
        if w.isMiniaturized { w.deminiaturize(nil) }
        w.makeKeyAndOrderFront(nil)
        w.orderFrontRegardless()
    }

    /// Scelta dal menu a sinistra (dopo l'aggiornamento della lista: le domande sono finestre modali).
    func pick(_ p: AppPage) {
        guard p != page else { return }
        DispatchQueue.main.async { [weak self] in
            guard let self else { return }
            if !self.show(p) { self.objectWillChange.send() }   // si resta: la voce evidenziata torna quella giusta
        }
    }

    private func enter(_ p: AppPage) {
        guard let app else { return }
        switch p {
        case .live: app.live.pageEntered()
        case .events: app.browser.pageEntered()
        case .forensic: app.forensic.pageEntered()
        case .assistant: app.assistant.pageEntered()
        case .settings: break     // modello letto in prepare(): la pagina ritrova sezione e modifiche
        }
    }

    private func leave(_ p: AppPage) {
        guard let app else { return }
        switch p {
        case .live: app.live.pageLeft()
        case .events: app.browser.pageLeft()
        case .forensic: app.forensic.pageLeft()
        case .assistant: break    // l'agente resta acceso: la risposta in corso continua
        case .settings: break     // la domanda sulle modifiche e' gia' stata fatta (confirmLeave)
        }
    }

    private func createWindow() {
        let w = makeAppWindow(contentRect: NSRect(x: 0, y: 0, width: 1480, height: 820),
                              styleMask: [.titled, .closable, .resizable, .miniaturizable, .fullSizeContentView])
        w.title = page.title
        w.identifier = mainWindowID
        w.isReleasedWhenClosed = false
        w.delegate = self
        if let app { w.contentViewController = NSHostingController(rootView: MainView(main: self, live: app.live)) }
        w.setContentSize(NSSize(width: 1480, height: 820))
        w.center()
        rememberFrame(w, "SentiaVMSFinestra")   // grandezza e posizione ricordate (non con --alta)
        window = w
    }

    // ------------------------------------------------ chiusura della finestra = chiusura delle schermate di prima

    func windowShouldClose(_ sender: NSWindow) -> Bool {
        // Impostazioni con modifiche non salvate: Salva / Non salvare / Annulla, come alla chiusura della loro finestra
        if page == .settings, !(app?.settings.confirmLeave(closing: true) ?? true) { return false }
        // Generale › «Resta attiva in background» spento: chiudere la finestra chiude tutto, dopo la conferma
        return app?.windowClosingQuits() ?? true
    }

    func windowWillClose(_ n: Notification) {
        leave(page)
        // alla prossima apertura ogni pagina riparte dal file e dalle cartelle, come una finestra nuova
        app?.settings.windowClosed()
        app?.browser.windowClosed()
        app?.forensic.windowClosed()
        window = nil
        updateActivationPolicy(closing: n.object as? NSWindow)
    }
}

// ---------------------------------------------------------------- vista

struct MainView: View {
    @ObservedObject var main: MainWindowController
    @ObservedObject var live: LiveController

    var body: some View {
        NavigationSplitView(columnVisibility: $main.columns) {
            List(selection: Binding(get: { Optional(main.page) }, set: { if let p = $0 { main.pick(p) } })) {
                ForEach(AppPage.allCases) { p in
                    Label(p.title, systemImage: p.icon).tag(p)
                }
            }
            .navigationSplitViewColumnWidth(min: 180, ideal: 200, max: 260)
        } detail: {
            // ogni pagina nel suo NSHostingController, nuovo a ogni entrata: titolo, barra della finestra e
            // scorciatoie sono sempre quelli della pagina mostrata, e il contenuto non eredita lo spazio del menu
            HStack(spacing: 0) {
                PageHost(page: main.page, main: main, live: live).id(main.page)
                if main.chatColumn, main.page != .assistant, let a = (NSApp.delegate as? App)?.assistant {
                    Divider()
                    AssistantView(model: a, column: true).frame(width: 400)
                }
            }
        }
    }
}

/// Contenitore AppKit della pagina (un NSHostingController per entrata, rilasciato uscendo).
struct PageHost: NSViewControllerRepresentable {
    let page: AppPage
    let main: MainWindowController
    let live: LiveController
    func makeNSViewController(context: Context) -> NSHostingController<PageContent> {
        let h = NSHostingController(rootView: PageContent(page: page, main: main, live: live))
        h.sizingOptions = [.minSize]
        return h
    }
    func updateNSViewController(_ h: NSHostingController<PageContent>, context: Context) {}
}

/// La schermata di sempre per ogni voce del menu a sinistra.
struct PageContent: View {
    let page: AppPage
    @ObservedObject var main: MainWindowController
    @ObservedObject var live: LiveController

    var body: some View {
        let app = NSApp.delegate as? App
        Group { pageBody(app) }
            .toolbar {
                if page != .assistant {
                    ToolbarItem {
                        Button { main.toggleChatColumn() } label: {
                            Label("Assistente", systemImage: main.chatColumn ? "bubble.left.and.text.bubble.right.fill" : "bubble.left.and.text.bubble.right")
                                .labelStyle(.titleAndIcon)
                        }
                        .help(main.chatColumn ? L("Nascondi la chat di lato (la chat resta avviata)")
                                              : L("Apri l'assistente di lato: sa quale pagina hai davanti e ti aiuta da lì"))
                    }
                }
            }
    }

    @ViewBuilder private func pageBody(_ app: App?) -> some View {
        switch page {
        case .live:
            if live.detached {
                LiveDetachedNote(live: live)
            } else if let m = live.model {
                LiveView(model: m)
                    .toolbar {
                        ToolbarItem {
                            Button { live.detach() } label: { Label("Apri in una nuova finestra", systemImage: "macwindow.badge.plus") }
                                .help("Apri la Live view in una finestra a parte, per esempio su un secondo schermo")
                        }
                    }
            }
        case .events:
            if let m = app?.browser.model { BrowserView(model: m) }
        case .forensic:
            if let m = app?.forensic.model { ForensicView(model: m).navigationTitle("Analisi forense") }
        case .assistant:
            if let a = app?.assistant { AssistantView(model: a) }
        case .settings:
            if let m = app?.settings.model {
                SettingsView(model: m, close: { [weak main] in main?.window?.performClose(nil) }).environmentObject(m)
            }
        }
    }
}

/// Pagina «Live view» mentre la Live view sta nella sua finestra a parte.
struct LiveDetachedNote: View {
    @ObservedObject var live: LiveController
    var body: some View {
        ContentUnavailableView {
            Label("La Live view è in una finestra a parte", systemImage: "macwindow.on.rectangle")
        } description: {
            Text(live.windowOpen ? L("La trovi nella sua finestra, anche su un altro schermo.")
                                 : L("La finestra a parte è chiusa."))
        } actions: {
            if !live.windowOpen { Button("Apri la finestra a parte") { live.openWindow() } }
            Button("Riporta qui") { live.reattach() }
                .help("Chiude la finestra a parte e mostra la Live view in questa pagina")
        }
        .navigationTitle("Live view")
    }
}
