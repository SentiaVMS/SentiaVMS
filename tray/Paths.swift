// Percorsi dell'app, in un solo posto (2/12, piano docs/APP_NATIVA.md). Stesse regole di percorsi.py.
//
//  - sviluppo / copia di prova: il binario sta in <cartella>/SentiaVMS.app; codice, dati, registro e .venv stanno in
//    <cartella> (come sempre: la cartella sopra l'app);
//  - app installata (SentiaVMS.app con Resources/codice): codice e ambiente dentro l'app, dati in
//    ~/Library/Application Support/SentiaVMS, registro in ~/Library/Logs/SentiaVMS.
//  --cartella-dati <cartella> (o SENTIAVMS_DATI) cambia la cartella dei dati; vale anche per gli script lanciati dall'app.
import Foundation

enum Paths {
    /// La cartella che contiene l'app (sviluppo: CODE).
    static let besideApp = Bundle.main.bundleURL.deletingLastPathComponent()
    static let resources = Bundle.main.resourceURL ?? Bundle.main.bundleURL.appendingPathComponent("Contents/Resources")
    static let inApp = FileManager.default.fileExists(atPath: resources.appendingPathComponent("codice/recorder.py").path)
    private static let home = FileManager.default.homeDirectoryForCurrentUser

    /// Script Python.
    static let code: URL = inApp ? resources.appendingPathComponent("codice") : besideApp

    /// Dati dell'app: config.json, stati, cataloghi, disposizione della Live view, plist del servizio.
    static let data: URL = {
        let a = CommandLine.arguments
        if let i = a.firstIndex(of: "--cartella-dati"), i + 1 < a.count {
            let d = URL(fileURLWithPath: (a[i + 1] as NSString).expandingTildeInPath)
            setenv("SENTIAVMS_DATI", d.path, 1)          // anche per gli script lanciati dall'app
            return d
        }
        if let d = ProcessInfo.processInfo.environment["SENTIAVMS_DATI"], !d.isEmpty { return URL(fileURLWithPath: d) }
        return inApp ? home.appendingPathComponent("Library/Application Support/SentiaVMS") : besideApp
    }()

    /// Registro del programma (recorder.log, launchd.*.log).
    static let logs: URL = inApp ? home.appendingPathComponent("Library/Logs/SentiaVMS") : besideApp

    /// Python che esegue gli script.
    static let python: URL = inApp ? resources.appendingPathComponent("ambiente/python/bin/python3")
                                   : besideApp.appendingPathComponent(".venv/bin/python")

    /// ffmpeg dell'app (nil in sviluppo: quello di Homebrew).
    static let ffmpegDir: URL? = inApp ? resources.appendingPathComponent("ambiente/ffmpeg/bin") : nil

    /// Cio' che si misura come «programma e modelli» in Spazio su disco.
    static let program: URL = inApp ? Bundle.main.bundleURL : besideApp

    /// Cartella delle registrazioni se il config non la dice.
    static let defaultRecordings: URL = inApp ? home.appendingPathComponent("Movies/SentiaVMS") : besideApp.deletingLastPathComponent()

    static func data(_ name: String) -> URL { data.appendingPathComponent(name) }
    static func script(_ name: String) -> URL { code.appendingPathComponent(name) }
    static func log(_ name: String) -> URL { logs.appendingPathComponent(name) }
}
