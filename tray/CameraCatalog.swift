import SwiftUI

/// Catalogo di marche e modelli di telecamera (progetto UX di Fable, 20/11): un solo posto che sa come si collega
/// ogni modello, usato dalla procedura "Aggiungi telecamera" e dalle caselle del collegamento nella scheda.
/// Il config non cambia: "url" resta una stringa (la compone CameraAddress); in piu' solo "_modello" facoltativo.

enum CameraAuth {
    case none                                     // RTSP senza password
    case optionalPassword(user: String)           // password facoltativa (utente fisso nelle Avanzate)
    case password(user: String, label: String, help: String, placeholder: String)   // utente fisso, password obbligatoria
    case userAndPassword                          // generico: utente e password liberi
}

/// Obiettivo: nome e descrizione come li chiama il produttore (EZVIZ H9c Dual: "top lens" grandangolare fisso,
/// "bottom lens" teleobiettivo motorizzato); suffix = come finisce il nome della telecamera in config.
struct CameraLens {
    let suffix: String
    let path: String
    var name = ""
    var detail = ""
    /// parola breve dell'obiettivo per i testi («superiore»): `name` senza «Obiettivo » (tradotta)
    var word = ""
}

enum CameraPTZ { case none, tuya, onvif(port: Int, lens: Int) }

struct CameraModel: Identifiable {
    let id: String
    let brand: String
    let name: String
    let subtitle: String
    let port: Int
    let auth: CameraAuth
    let lenses: [CameraLens]
    var ptz: CameraPTZ
    let tuyaProductNames: [String]
    let tuyaVersion: String?
    let defaultEvents: [String]
    let secondsAfterEvent: Int
    let note: String
    let setupSteps: [String]
    /// Catalogo delle marche (catalogo_telecamere.json): percorso del flusso leggero per la Live view, utente proposto.
    var lowPath: String? = nil
    var defaultUser = ""
    /// indirizzo scritto dall'utente (percorso non fisso: UniFi, Aqara, ...), con l'esempio da mostrare
    var example = ""
    var rawAddress: Bool { id == "altra.rtsp" || lenses[0].path.isEmpty }
    /// marca del catalogo (file): il movimento via ONVIF c'e' solo sui modelli motorizzati, lo dice l'utente
    var fromCatalog: Bool { !["tuya", "ezviz", "altra"].contains(brand) }
    var isTuya: Bool { brand == "tuya" }
    var isEzviz: Bool { brand == "ezviz" }
    var hasPath: Bool { rawAddress || id == "altra.onvif" }
}

struct CameraBrand: Identifiable {
    let id: String
    let name: String
    let subtitle: String
    let icon: String
    /// Dal catalogo: marca diffusa (in cima alla scelta), compatibile o no (e perche': solo cloud, ecc.)
    var popular = false
    var compatible = true
    var reason = ""
    var searchText = ""
    var models: [CameraModel] { cameraModels.filter { $0.brand == id } }
}

// ---------------------------------------------------------------- catalogo delle marche (file)

/// catalogo_telecamere.json (accanto agli script): marche e modi di collegarsi, dalla documentazione dei produttori.
/// Si amplia senza toccare il codice. Tuya ed EZVIZ restano qui sotto: hanno ricerca in rete e funzioni proprie.
struct CatalogFile: Decodable {
    struct Model: Decodable {
        let id: String; let nome: String; let sottotitolo: String?
        let porta: Int?; let principale: String; let leggero: String?
        let utente: String?; let utente_fisso: Bool?; let password: String?
        let etichetta_password: String?; let aiuto_password: String?; let esempio: String?
    }
    struct Brand: Decodable {
        let id: String; let nome: String; let sottotitolo: String?
        let popolare: Bool?; let compatibile: Bool?; let motivo: String?
        let passi: [String]?; let note: String?; let ptz_onvif: String?; let porta_onvif: Int?
        let produttori_onvif: [String]?; let alias: [String]?
        let modelli: [Model]?
    }
    let marche: [Brand]
}

let cameraCatalog: CatalogFile? = {
    guard let d = try? Data(contentsOf: Paths.script("catalogo_telecamere.json")) else { return nil }
    return try? JSONDecoder().decode(CatalogFile.self, from: d)
}()

/// I testi del catalogo (sottotitoli, motivi, passi, note) passano da L(): le traduzioni stanno nel catalogo della
/// lingua come gli altri testi (lingue/copertura.py --catalogo-telecamere li elenca).
private let catalogParts: (brands: [CameraBrand], models: [CameraModel]) = {
    var brands: [CameraBrand] = [], models: [CameraModel] = []
    for b in cameraCatalog?.marche ?? [] where !["tuya", "ezviz", "altra"].contains(b.id) {
        let compatible = b.compatibile ?? true
        brands.append(CameraBrand(id: b.id, name: b.nome, subtitle: L(b.sottotitolo ?? ""), icon: compatible ? "video" : "video.slash",
                                  popular: b.popolare ?? false, compatible: compatible, reason: L(b.motivo ?? ""),
                                  searchText: ([b.nome] + (b.alias ?? []) + (b.produttori_onvif ?? [])).joined(separator: " ").lowercased()))
        guard compatible else { continue }
        for m in b.modelli ?? [] {
            let user = m.utente ?? "admin"
            let auth: CameraAuth
            switch m.password ?? "obbligatoria" {
            case "nessuna": auth = .none
            case "facoltativa": auth = .userAndPassword
            default:
                auth = (m.utente_fisso ?? false)
                    ? .password(user: user, label: L(m.etichetta_password ?? "Password"), help: m.aiuto_password.map { L($0) } ?? L("La password della telecamera."),
                                placeholder: "INSERISCI_PASSWORD")
                    : .userAndPassword
            }
            let ptz: CameraPTZ = (b.ptz_onvif == "si" || b.ptz_onvif == "alcuni") ? .onvif(port: b.porta_onvif ?? 80, lens: 1) : .none
            models.append(CameraModel(id: m.id, brand: b.id, name: L(m.nome), subtitle: L(m.sottotitolo ?? ""), port: m.porta ?? 554, auth: auth,
                                      lenses: [CameraLens(suffix: "", path: m.principale)], ptz: ptz,
                                      tuyaProductNames: [], tuyaVersion: nil, defaultEvents: [], secondsAfterEvent: 20,
                                      note: L(b.note ?? ""), setupSteps: (b.passi ?? []).map { L($0) }, lowPath: m.leggero, defaultUser: user,
                                      example: m.esempio ?? ""))
        }
    }
    return (brands.sorted { $0.name.localizedCaseInsensitiveCompare($1.name) == .orderedAscending }, models)
}()

/// Marca riconosciuta dal produttore annunciato in ONVIF (ricerca in rete), nil se sconosciuta.
func catalogBrand(forManufacturer m: String) -> CameraBrand? {
    let low = m.lowercased()
    guard !low.isEmpty else { return nil }
    for b in cameraCatalog?.marche ?? [] where (b.produttori_onvif ?? []).contains(where: { low.contains($0.lowercased()) }) {
        return cameraBrands.first { $0.id == b.id }
    }
    return nil
}

let cameraBrands: [CameraBrand] = builtinBrands.prefix(2) + catalogParts.brands + builtinBrands.suffix(1)
let cameraModels: [CameraModel] = builtinModels + catalogParts.models

private let builtinBrands: [CameraBrand] = [
    CameraBrand(id: "tuya", name: "Tuya / Smart Life", subtitle: L("Telecamere che usi con l'app Smart Life o Tuya"), icon: "lightbulb.led", popular: true,
                searchText: "tuya smart life smartlife"),
    CameraBrand(id: "ezviz", name: "EZVIZ", subtitle: L("Telecamere che usi con l'app EZVIZ"), icon: "video", popular: true, searchText: "ezviz"),
    CameraBrand(id: "altra", name: L("Altra marca"), subtitle: L("Altre telecamere: serve l'indirizzo del video (rtsp://…) che trovi nel manuale o nell'app"), icon: "video.badge.ellipsis",
                searchText: "altra rtsp onvif generica"),
]

private let builtinModels: [CameraModel] = [
    CameraModel(id: "tuya.lampadina", brand: "tuya", name: L("Lampadina con telecamera (esterna)"),
                subtitle: L("Si avvita al portalampada, ruota e ha i fari"), port: 554, auth: .none,
                lenses: [CameraLens(suffix: "", path: "/stream1")], ptz: .tuya,
                tuyaProductNames: ["light bulb cam"], tuyaVersion: "3.3",
                defaultEvents: ["tuya:115", "tuya:185"], secondsAfterEvent: 120, note: L("Esterna."), setupSteps: []),
    CameraModel(id: "tuya.interna", brand: "tuya", name: L("Telecamera interna"),
                subtitle: L("Da appoggiare o da soffitto, ruota"), port: 8554, auth: .optionalPassword(user: "admin"),
                lenses: [CameraLens(suffix: "", path: "/profile0")], ptz: .tuya,
                tuyaProductNames: ["telecamera interna"], tuyaVersion: "3.4",
                defaultEvents: ["onvif:RuleEngine/CellMotionDetector/Motion"], secondsAfterEvent: 20, note: L("Interna."),
                setupSteps: [L("Apri la telecamera nell'app Smart Life › ingranaggio › ONVIF."), L("Accendi ONVIF."),
                             L("Se ti chiede una password, sceglila e scrivila qui sotto.")]),
    CameraModel(id: "ezviz.h9c", brand: "ezviz", name: L("H9c Dual 3K (due obiettivi)"),
                subtitle: L("Due obiettivi: superiore grandangolare e inferiore motorizzato"), port: 554,
                auth: .password(user: "admin", label: L("Codice di verifica"), help: L("Le 6 lettere maiuscole sull'etichetta della telecamera."),
                                placeholder: "INSERISCI_CODICE_VERIFICA"),
                // canale 1 = superiore, 2 = inferiore (con il PTZ): da confermare con "ezviz.py --prova" a installazione fatta
                lenses: [CameraLens(suffix: " superiore", path: "/Streaming/Channels/101", name: L("Obiettivo superiore"), detail: L("grandangolare, fisso"), word: L("superiore")),
                         CameraLens(suffix: " inferiore", path: "/Streaming/Channels/201", name: L("Obiettivo inferiore"), detail: L("teleobiettivo, motorizzato"), word: L("inferiore"))],
                ptz: .onvif(port: 80, lens: 2), tuyaProductNames: [], tuyaVersion: nil, defaultEvents: [], secondsAfterEvent: 20,
                note: "EZVIZ a due obiettivi: stesso indirizzo IP e codice di verifica per entrambi.",
                setupSteps: [L("Nell'app EZVIZ: Impostazioni › Visualizzazione LAN › scegli la telecamera › ingranaggio › Impostazioni servizio locale: accendi RTSP.")]),
    CameraModel(id: "ezviz.altro", brand: "ezviz", name: L("Altro modello EZVIZ"), subtitle: L("Un obiettivo"), port: 554,
                auth: .password(user: "admin", label: L("Codice di verifica"), help: L("Le 6 lettere maiuscole sull'etichetta della telecamera."),
                                placeholder: "INSERISCI_CODICE_VERIFICA"),
                lenses: [CameraLens(suffix: "", path: "/Streaming/Channels/101")], ptz: .none,
                tuyaProductNames: [], tuyaVersion: nil, defaultEvents: [], secondsAfterEvent: 20, note: "EZVIZ.",
                setupSteps: [L("Nell'app EZVIZ: Impostazioni › Visualizzazione LAN › scegli la telecamera › ingranaggio › Impostazioni servizio locale: accendi RTSP.")]),
    CameraModel(id: "altra.rtsp", brand: "altra", name: L("Ho l'indirizzo RTSP"), subtitle: L("Lo trovi nel manuale o nell'app della telecamera"),
                port: 554, auth: .userAndPassword, lenses: [CameraLens(suffix: "", path: "/")], ptz: .none,
                tuyaProductNames: [], tuyaVersion: nil, defaultEvents: [], secondsAfterEvent: 20, note: "", setupSteps: []),
]

func cameraModel(_ id: String?) -> CameraModel? { cameraModels.first { $0.id == id } }

// ---------------------------------------------------------------- indirizzi

/// Unico punto che compone e scompone gli indirizzi RTSP. Vale solo se l'indirizzo si ricompone identico:
/// cosi' le caselle non possono mai rovinare un indirizzo che non capiscono.
struct CameraAddress: Equatable {
    var user = "", password = "", host = "", port = 554, path = "/"

    static let special = CharacterSet(charactersIn: "@:/?#% ").inverted
    static func enc(_ s: String) -> String { s.addingPercentEncoding(withAllowedCharacters: special) ?? s }

    init(user: String = "", password: String = "", host: String = "", port: Int = 554, path: String = "/") {
        self.user = user; self.password = password; self.host = host; self.port = port; self.path = path
    }

    init?(url: String) {
        guard url.hasPrefix("rtsp://") else { return nil }
        let rest = url.dropFirst(7)
        let slash = rest.firstIndex(of: "/") ?? rest.endIndex
        var authority = String(rest[..<slash])
        path = String(rest[slash...])
        if let at = authority.lastIndex(of: "@") {
            let info = String(authority[..<at])
            authority = String(authority[authority.index(after: at)...])
            if let c = info.firstIndex(of: ":") {
                user = String(info[..<c]).removingPercentEncoding ?? String(info[..<c])
                let p = String(info[info.index(after: c)...])
                password = p.removingPercentEncoding ?? p
            } else {
                user = info.removingPercentEncoding ?? info
            }
        }
        if let c = authority.lastIndex(of: ":"), let p = Int(authority[authority.index(after: c)...]) {
            host = String(authority[..<c]); port = p
        } else {
            host = authority; port = 554
        }
        if self.url != url { return nil }   // non si ricompone identico: lo si tratta come indirizzo personalizzato
    }

    var url: String {
        var s = "rtsp://"
        if !user.isEmpty {
            s += CameraAddress.enc(user)
            if !password.isEmpty { s += ":" + CameraAddress.enc(password) }
            s += "@"
        }
        return s + host + ":\(port)" + path
    }

    /// Valori segnaposto (INSERISCI_...) mostrati come caselle vuote.
    static func blank(_ s: String) -> String { s.hasPrefix("INSERISCI") ? "" : s }
}

func validIP(_ s: String) -> Bool {
    let p = s.split(separator: ".", omittingEmptySubsequences: false)
    guard p.count == 4 else { return false }
    for part in p {
        guard let n = Int(part), (0...255).contains(n), String(n) == String(part) else { return false }
    }
    return true
}

/// Modello di una camera: "_modello", poi dall'indirizzo e dal blocco tuya.
func recognizeModel(_ cam: JNode) -> CameraModel {
    if let m = cameraModel(cam.child("_modello")?.text) { return m }
    let url = cam.child("url")?.text ?? ""
    let name = cam.child("nome")?.text ?? ""
    if url.contains("/Streaming/Channels/") { return cameraModel(name.range(of: lensSuffixPattern, options: .regularExpression) != nil ? "ezviz.h9c" : "ezviz.altro")! }
    if url.hasSuffix(":8554/profile0") || url.hasSuffix(":8554/profile1") { return cameraModel("tuya.interna")! }
    if url.hasSuffix("/stream1") && (cam.child("tuya") != nil || url.contains(":554/")) { return cameraModel("tuya.lampadina")! }
    if let a = CameraAddress(url: url), let m = catalogParts.models.first(where: { !$0.rawAddress && $0.lenses[0].path == a.path && $0.port == a.port }) { return m }
    return cameraModel("altra.rtsp")!
}

/// Fine del nome che indica l'obiettivo (" superiore", " inferiore"; " obiettivo N" dei nomi di prima).
let lensSuffixPattern = #" (obiettivo \d+|superiore|inferiore)$"#

/// Nome senza l'obiettivo: serve a trovare gli obiettivi della stessa telecamera.
func cameraBaseName(_ n: String) -> String { n.replacingOccurrences(of: lensSuffixPattern, with: "", options: .regularExpression) }

/// Obiettivo di una telecamera a piu' obiettivi (dal canale dell'indirizzo, poi dal nome); nil = un solo obiettivo.
func cameraLens(_ cam: JNode) -> CameraLens? {
    let m = recognizeModel(cam)
    guard m.lenses.count > 1 else { return nil }
    let url = cam.child("url")?.text ?? ""
    if let r = url.range(of: #"/Streaming/Channels/(\d)0\d"#, options: .regularExpression),
       let d = Int(String(url[r].dropLast(2).last!)), let l = m.lenses[safe: d - 1] { return l }
    let name = cam.child("nome")?.text ?? ""
    return m.lenses.first { name.hasSuffix($0.suffix) } ?? m.lenses[0]
}

/// Telecamere fisiche: gli obiettivi della stessa camera (stesso nome base, modello a piu' obiettivi) insieme,
/// nell'ordine degli obiettivi; le altre da sole.
func cameraGroups(_ cams: [JNode]) -> [(base: String, members: [JNode])] {
    var out: [(base: String, members: [JNode])] = []
    for c in cams {
        let name = c.child("nome")?.text ?? ""
        if cameraLens(c) != nil, let i = out.firstIndex(where: { $0.members.count > 0 && cameraLens($0.members[0]) != nil && $0.base == cameraBaseName(name) }) {
            out[i].members.append(c)
        } else {
            out.append((base: cameraLens(c) != nil ? cameraBaseName(name) : name, members: [c]))
        }
    }
    let m = cameraModel("ezviz.h9c")!
    return out.map { g in
        (g.base, g.members.sorted { a, b in
            (m.lenses.firstIndex { $0.suffix == cameraLens(a)?.suffix } ?? 0) < (m.lenses.firstIndex { $0.suffix == cameraLens(b)?.suffix } ?? 0)
        })
    }
}

// ---------------------------------------------------------------- nuove camere

/// Voce nuova di telecamere[] con le chiavi nell'ordine delle camere esistenti (non copia piu' la prima camera).
/// Posizione proposta dal modello (le lampadine e le EZVIZ stanno fuori, le "telecamera interna" dentro).
func defaultPlace(_ m: CameraModel) -> String {
    ["tuya.lampadina": "esterna", "tuya.interna": "interna"][m.id] ?? ""   // EZVIZ e altre: sceglie l'utente
}

/// Versione 2 (2/12): niente interruttori del riconoscimento (una telecamera accesa e' analizzata) e blocco
/// «notifiche» con eventi, invii e azioni tutti spenti («partenza pulita»).
func newCameraNode(model: CameraModel, lens: Int, name: String, address: CameraAddress, active: Bool, days: String, tuya: [String: String]?, place: String = "") -> JNode {
    var kids: [JNode] = [
        JNode(key: "nome", kind: .string, text: name),
        JNode(key: "posizione", kind: .string, text: place),
        JNode(key: "url", kind: .string, text: address.url),
        JNode(key: "attiva", kind: .bool, flag: active),
        JNode(key: "registrazione_continua", kind: .bool, flag: false),
        JNode(key: "giorni_conservazione", kind: .number, text: days),
        JNode(key: "avvio_analisi", kind: .object, children: [
            JNode(key: "solo_su_evento", kind: .bool, flag: false),
            JNode(key: "eventi", kind: .array, children: model.defaultEvents.map { JNode(kind: .string, text: $0) }),
            JNode(key: "secondi_buffer", kind: .number, text: "10"),
            JNode(key: "secondi_dopo_evento", kind: .number, text: "\(model.secondsAfterEvent)"),
        ]),
    ]
    if model.isTuya { kids.append(JNode(key: "inseguimento", kind: .bool, flag: false)) }
    kids += [
        newCameraNotifications(),
        JNode(key: "_nota", kind: .string, text: model.note),
        JNode(key: "_modello", kind: .string, text: model.id),
    ]
    if let t = tuya, model.isTuya {
        kids.append(JNode(key: "tuya", kind: .object, children: [
            JNode(key: "device_id", kind: .string, text: t["device_id"] ?? ""),
            JNode(key: "local_key", kind: .string, text: t["local_key"] ?? ""),
            JNode(key: "versione_protocollo", kind: .string, text: t["versione_protocollo"] ?? model.tuyaVersion ?? "3.3"),
            JNode(key: "nome_app", kind: .string, text: t["nome"] ?? name),
        ]))
    }
    if case .onvif(let port, let l) = model.ptz, l == lens {
        kids.append(JNode(key: "onvif", kind: .object, children: [
            JNode(key: "porta", kind: .number, text: "\(port)"),
            JNode(key: "profilo", kind: .string, text: ""),
            JNode(key: "velocita", kind: .number, text: "0.5"),
        ]))
    }
    return JNode(kind: .object, children: kids)
}

// ---------------------------------------------------------------- caselle del collegamento (3.1)

/// Collegamento della telecamera a caselle: Indirizzo IP, utente, password secondo il modello; porta, percorso e
/// indirizzo completo in "Avanzate del collegamento". Per le EZVIZ IP e codice valgono per tutti gli obiettivi.
struct CameraAddressFields: View {
    @ObservedObject var cam: JNode
    @EnvironmentObject var model: SettingsModel
    @State private var reveal = false
    @State private var advanced = false

    var url: String { cam.child("url")?.text ?? "" }
    var address: CameraAddress? { CameraAddress(url: url) }
    var camModel: CameraModel { recognizeModel(cam) }

    /// camere che condividono IP e password (obiettivi della stessa EZVIZ)
    var group: [JNode] {
        // solo gli obiettivi veri: una EZVIZ a un obiettivo con lo stesso nome base resta da sola
        guard camModel.isEzviz, cameraLens(cam) != nil else { return [cam] }
        let base = cameraBaseName(cam.child("nome")?.text ?? "")
        return model.cameras?.children.filter {
            cameraBaseName($0.child("nome")?.text ?? "") == base && recognizeModel($0).isEzviz && cameraLens($0) != nil
        } ?? [cam]
    }

    func update(_ change: (inout CameraAddress) -> Void, all: Bool = false) {
        for c in (all ? group : [cam]) {
            guard let n = c.child("url"), var a = CameraAddress(url: n.text) else { continue }
            change(&a)
            n.text = a.url
            c.objectWillChange.send()
        }
        cam.objectWillChange.send()
    }

    func binding(_ get: @escaping (CameraAddress) -> String, _ set: @escaping (inout CameraAddress, String) -> Void,
                 all: Bool = false, placeholder: String = "") -> Binding<String> {
        Binding(get: { address.map { CameraAddress.blank(get($0)) } ?? "" },
                set: { v in update({ set(&$0, v.isEmpty && !placeholder.isEmpty ? placeholder : v) }, all: all) })
    }

    var body: some View {
        if let a = address {
            LabeledContent("Marca") {
                Picker("Marca", selection: Binding(get: { camModel.brand }, set: { id in
                    if let m = cameraBrands.first(where: { $0.id == id })?.models.first { changeModel(m.id) }
                })) {
                    ForEach(cameraBrands.filter { $0.compatible }) { b in Text(b.name).tag(b.id) }
                }
                .labelsHidden().fixedSize()
            }
            if let b = cameraBrands.first(where: { $0.id == camModel.brand }), b.models.count > 1 {
                LabeledContent("Modello") {
                    Picker("Modello", selection: Binding(get: { camModel.id }, set: { id in changeModel(id) })) {
                        ForEach(b.models) { m in Text(m.name).tag(m.id) }
                    }
                    .labelsHidden().fixedSize()
                }
            }
            ipRow(a)
            switch camModel.auth {
            case .none:
                EmptyView()
            case .optionalPassword:
                secretRow(L("Password ONVIF"), L("Lasciala vuota se non l'hai mai impostata."), binding({ $0.password }, { a, v in
                    a.password = v; if v.isEmpty { a.user = "" } else if a.user.isEmpty { a.user = "admin" }
                }))
            case .password(_, let label, let help, let ph):
                secretRow(label, group.count > 1 ? L("%@ Vale per tutti gli obiettivi.", help) : help,
                          binding({ $0.password }, { $0.password = $1 }, all: true, placeholder: ph))
            case .userAndPassword:
                LabeledContent("Utente") {
                    TextField("Utente", text: binding({ $0.user }, { $0.user = $1 })).labelsHidden()
                        .textFieldStyle(.roundedBorder).frame(width: 180)
                }
                secretRow(L("Password"), "", binding({ $0.password }, { $0.password = $1 }))
            }
            DisclosureGroup(isExpanded: $advanced) {
                if case .optionalPassword = camModel.auth {
                    LabeledContent("Utente") {
                        TextField("Utente", text: binding({ $0.user }, { $0.user = $1 })).labelsHidden()
                            .textFieldStyle(.roundedBorder).frame(width: 180)
                    }
                }
                LabeledContent("Porta") {
                    TextField("Porta", text: Binding(get: { "\(a.port)" }, set: { v in if let p = Int(v), (1...65535).contains(p) { update { $0.port = p } } }))
                        .labelsHidden().textFieldStyle(.roundedBorder).frame(width: 80).multilineTextAlignment(.trailing)
                }
                LabeledContent("Percorso del video") {
                    TextField("Percorso", text: Binding(get: { a.path }, set: { v in update { $0.path = v.hasPrefix("/") ? v : "/" + v } }))
                        .labelsHidden().textFieldStyle(.roundedBorder).frame(width: 220).font(.callout.monospaced())
                }
                fullURLRow
            } label: { Text("Avanzate del collegamento").foregroundStyle(.secondary) }
        } else {
            // indirizzo che non si scompone: campo completo
            VStack(alignment: .leading, spacing: 4) {
                fullURLRow
                Text("Indirizzo personalizzato: non posso dividerlo in caselle.").font(.caption).foregroundStyle(.secondary)
            }
        }
    }

    @ViewBuilder func ipRow(_ a: CameraAddress) -> some View {
        let ip = CameraAddress.blank(a.host)
        LabeledContent {
            TextField("es. 192.168.1.50", text: binding({ $0.host }, { $0.host = $1 }, all: true, placeholder: "INSERISCI_IP"))
                .labelsHidden().textFieldStyle(.roundedBorder).frame(width: 170)
        } label: {
            VStack(alignment: .leading, spacing: 2) {
                HStack(spacing: 6) {
                    Text("Indirizzo IP")
                    if ip.isEmpty { DaCompilare() }
                }
                if !ip.isEmpty && !validIP(ip) && camModel.brand != "altra" {
                    Text("Scrivi un indirizzo come 192.168.1.50.").font(.caption).foregroundStyle(.red)
                }
            }
        }
    }

    func secretRow(_ title: String, _ help: String, _ b: Binding<String>) -> some View {
        LabeledContent {
            HStack {
                if reveal { TextField(title, text: b) } else { SecureField(title, text: b) }
                Button { reveal.toggle() } label: { Image(systemName: reveal ? "eye.slash" : "eye") }
                    .buttonStyle(.borderless).help(reveal ? L("Nascondi") : L("Mostra"))
            }
            .labelsHidden().textFieldStyle(.roundedBorder).frame(width: 200)
        } label: {
            VStack(alignment: .leading, spacing: 2) {
                HStack(spacing: 6) {
                    Text(title)
                    if b.wrappedValue.isEmpty, case .password = camModel.auth { DaCompilare() }
                }
                if !help.isEmpty { Text(help).font(.caption).foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true) }
            }
        }
    }

    var fullURLRow: some View {
        LabeledContent {
            HStack {
                if reveal {
                    TextField("rtsp://", text: Binding(get: { url }, set: { cam.child("url")?.text = $0; cam.objectWillChange.send() }))
                        .labelsHidden().textFieldStyle(.roundedBorder).font(.callout.monospaced())
                } else {
                    Text(maskedURL(url).masked).font(.callout.monospaced()).foregroundStyle(.secondary).lineLimit(1).truncationMode(.middle)
                }
                Button { reveal.toggle() } label: { Image(systemName: reveal ? "eye.slash" : "eye") }
                    .buttonStyle(.borderless).help(reveal ? L("Nascondi") : L("Mostra e modifica"))
                Button {
                    NSPasteboard.general.clearContents(); NSPasteboard.general.setString(url, forType: .string)
                } label: { Image(systemName: "doc.on.doc") }.buttonStyle(.borderless).help("Copia l'indirizzo completo")
            }
        } label: { Text("Indirizzo completo") }
    }

    /// Cambio di modello: porta e percorso del nuovo modello, IP e password restano.
    func changeModel(_ id: String) {
        guard let m = cameraModel(id), m.id != camModel.id else { return }
        let lensIndex = Int((cam.child("nome")?.text ?? "").range(of: #"\d+$"#, options: .regularExpression).map { (cam.child("nome")!.text)[$0] } ?? "1") ?? 1
        let lens = m.lenses[safe: lensIndex - 1] ?? m.lenses[0]
        update { a in
            a.port = m.port
            if !m.hasPath { a.path = lens.path }
            switch m.auth {
            case .none: a.user = ""; a.password = ""
            case .optionalPassword(let u): if !a.password.isEmpty && a.user.isEmpty { a.user = u }
            case .password(let u, _, _, let ph): a.user = u; if a.password.isEmpty { a.password = ph }
            case .userAndPassword: if a.user.isEmpty || a.user == camModel.defaultUser { a.user = m.defaultUser.isEmpty ? a.user : m.defaultUser }
            }
        }
        if let n = cam.child("_modello") { n.text = m.id } else { cam.children.append(JNode(key: "_modello", kind: .string, text: m.id)) }
        cam.objectWillChange.send()
    }
}

struct DaCompilare: View {
    var body: some View {
        // colore degli avvisi (non l'arancione dell'accento) con il triangolo; niente capsula: in tema scuro
        // warningColor e' giallo e il testo bianco sopra non si leggerebbe
        Label("da completare", systemImage: "exclamationmark.triangle.fill")
            .font(.caption.weight(.semibold)).foregroundStyle(warningColor)
    }
}
