# Zielarchitektur (Entwurf, nichts implementiert)

Stand: Entwurf auf Basis von `main` (f3182f3). Diagramme sind Mermaid und rendern auf GitHub.

## 1. Ausgangslage

Gut und beizubehalten:
- Schichten `view / controller / checks / managers / system` sind schon getrennt.
- `shell.py` ist die einzige Stelle, die Prozesse startet.
- Fixture-basierte Integrationstests mit Mock-Binaries.

Schmerzpunkte, die die Roadmap verschärft (8+ neue Manager, `--background`, Scheduler, App-Tracking):

| # | Problem | Folge |
|---|---|---|
| P1 | Manager liefern **Strings** (`"name  1.0 → 2.0"`), `view` und `controller` parsen sie erneut (`item_from_package_line`, `package_name`) | Kein typisiertes Modell, Format ist Vertrag |
| P2 | `controller/app.py` ist ein Orchestrator mit vier fast gleichen `run_*_mode`-Funktionen | Jeder neue Modus dupliziert die Pipeline |
| P3 | Controller mischen Logik und Prompting (`resolve_issues`, `apply_updates`) | `--background` (ohne Prompts) nicht sauber möglich |
| P4 | Globaler Zustand in `system/shell.py` (`_run_environment`, Listener) | Schwer testbar, Reihenfolge-abhängig |
| P5 | `Findings` ist ein Sammelbeutel mit ~12 Feldern; jede neue Prüfung ändert ihn, den Report und die Probleme-Liste | Open/Closed verletzt |
| P6 | Jeder neue Manager = neue Klasse + Parser, obwohl 80 % deklarativ sind | Roadmap-Tabelle ließe sich als Daten ausdrücken |

## 2. Vorbilder (an den Quellen geprüft, Stand 2026-12-24)

- **[topgrade](https://github.com/topgrade-rs/topgrade)**: `Step` ist ein fest einkompiliertes Enum ([`step.rs`](https://github.com/topgrade-rs/topgrade/blob/main/src/step.rs), ein großes `match`, kein Plugin-System). Ein [`Runner`](https://github.com/topgrade-rs/topgrade/blob/main/src/runner.rs) führt jeden Step aus und sammelt ein Ergebnis: `Success`, `Failure`, `Ignored`, `Skipped(Grund)`, `SkippedMissingSudo`. Ein nicht installiertes Tool wird über einen `SkipStep`-Fehler als *Skipped* gemeldet. Bei Fehlern fragt der Runner nach (Retry / Weiter / Beenden), mit konfigurierbarem Auto-Retry und `ignore_failure` je Step. → Übernommen: explizite Registry, Ergebnis-Typ mit Skipped/Ignored, Retry-Politik. Nicht übernommen: Detection per Exception.
- **[Cosmic Python](https://github.com/cosmicpython/book)** (Percival/Gregory): Ports & Adapters in [Kap. 2](https://github.com/cosmicpython/book/blob/master/chapter_02_repository.asciidoc), Composition Root als `bootstrap.py` in [Kap. 13](https://github.com/cosmicpython/book/blob/master/chapter_13_dependency_injection.asciidoc). → `ports/` + `adapters/` und `bootstrap.py`.
- **[pre-commit](https://github.com/pre-commit/pre-commit)**: Hooks sind Daten mit Pflichtfeldern `id`, `entry`, `language` und optionalen `args`, `files`, `pass_filenames` ([`clientlib.py`](https://github.com/pre-commit/pre-commit/blob/main/pre_commit/clientlib.py)); `language` wählt die generische Ausführungs-Engine. → `CliSpec` als Daten, generische Engine in `CliSource`.
- **[Homebrew](https://github.com/Homebrew/brew)**: Casks sind eine Ruby-DSL mit `url`, `version`, `sha256`, `depends_on` ([`cask/dsl.rb`](https://github.com/Homebrew/brew/blob/HEAD/Library/Homebrew/cask/dsl.rb)), ausgeführt von einer generischen Engine. → gleiches Muster: Daten für den Normalfall, Code für Sonderfälle.
- **Command-Pattern** (GoF, Buchwissen, nicht an einem Repo belegt) für `Remedy`.

## 3. Leitprinzipien

1. **Abhängigkeitsrichtung nach innen**: `adapters → usecases → domain`. Die Domäne importiert nichts außer stdlib.
2. **Typen statt Strings**: ein `Outdated(name, installed, latest)` von der Quelle bis zum Report.
3. **Ein Pipeline-Lauf, mehrere Interaktionsrichtlinien**: `interactive`, `check`, `background`, `updates-only` sind keine eigenen Abläufe, sondern Kombinationen aus *Stages* und einem `Prompter`.
4. **Daten vor Code**: Standard-Manager sind Spezifikationen; nur Homebrew und App Store bleiben Klassen.
5. **Befunde bringen ihre Abhilfe mit** (`Finding.remedies`), die UI kennt keine Befundtypen.
6. **Kein globaler Zustand**: `RunContext` wird im Composition Root gebaut und injiziert.
7. **Destruktives nie ohne Zustimmung**: `Remedy.risk` entscheidet, ob `--background` sie je ausführen darf (nie, außer `SAFE`).

## 4. Schichten und Pakete

```text
src/update_my_mac/
  domain/                 # rein, keine I/O
    models.py             #   Outdated, SourceReport, App, Decision
    findings.py           #   Finding, Remedy, Risk
  ports/                  # typing.Protocol, keine Implementierung
    runner.py             #   CommandRunner
    prompter.py           #   Prompter
    presenter.py          #   Presenter
    stores.py             #   DecisionStore, StateStore
    system.py             #   BundleReader, Notifier, Scheduler, Clock
  sources/                # Paketquellen (Plugins)
    base.py               #   Source (Protocol) + SourceCapabilities
    cli_source.py         #   CliSource: deklarative Spezifikation + generische Engine
    registry.py           #   SOURCES = [...] (explizit, kein Magic-Discovery)
    homebrew/  app_store.py  specs.py (npm, pnpm, uv, pipx, gem, cargo, ...)
  inspectors/             # Prüfungen über das System, liefern Findings
    duplicates.py  stale_apps.py  untracked_apps.py  cask_drift.py  install_scripts.py
  usecases/               # Anwendungslogik, nur gegen Ports
    pipeline.py           #   Pipeline, Stage, RunContext, RunPolicy
    stages.py             #   SelfUpdate, Check, Inspect, Resolve, Upgrade, Restart
    track_app.py  schedule.py
  adapters/
    process/subprocess_runner.py
    tui/                  #   rich + prompt_toolkit: RichPresenter, MenuPrompter
    headless/             #   NoPrompter, LogPresenter, MacNotifier
    storage/json_store.py
    macos/                #   PlistBundleReader, LaunchdScheduler
    testing/              #   FakeRunner (Fixtures), ScriptedPrompter
  cli.py                  # Argumente → RunPolicy
  bootstrap.py            # Composition Root: verdrahtet Adapter und Registry
```

## 5. Diagramme

### 5.1 Komponenten: Hexagon (Ports & Adapters)

```mermaid
flowchart LR
  subgraph IN["Eingang"]
    CLI["cli.py<br/>Flags → RunPolicy"]
    LD["launchd<br/>--background"]
  end

  subgraph APP["usecases (Anwendung)"]
    PIPE["Pipeline<br/>+ Stages"]
    TRACK["track_app"]
    SCHED["schedule"]
  end

  subgraph DOM["domain (rein)"]
    MODEL["models<br/>Outdated, SourceReport, App"]
    FIND["findings<br/>Finding, Remedy, Risk"]
  end

  subgraph PORTS["ports (Protocols)"]
    P1(["CommandRunner"])
    P2(["Prompter"])
    P3(["Presenter"])
    P4(["DecisionStore"])
    P5(["BundleReader / Notifier / Scheduler"])
  end

  subgraph PLUG["Plugins"]
    SRC["sources<br/>CliSource-Specs, Homebrew, AppStore"]
    INS["inspectors<br/>Duplicates, Stale, Untracked, CaskDrift"]
  end

  subgraph AD["adapters"]
    A1["SubprocessRunner / FakeRunner"]
    A2["TUI (rich, prompt_toolkit)<br/>Headless (Log, Notification)"]
    A3["JsonStore"]
    A4["PlistBundleReader, Launchd"]
  end

  CLI --> PIPE
  LD --> PIPE
  CLI --> TRACK
  CLI --> SCHED
  PIPE --> SRC
  PIPE --> INS
  PIPE --> P2
  PIPE --> P3
  SRC --> MODEL
  INS --> FIND
  SRC --> P1
  INS --> P1
  INS --> P5
  TRACK --> P4
  SCHED --> P5
  P1 -.implementiert von.-> A1
  P2 -.-> A2
  P3 -.-> A2
  P4 -.-> A3
  P5 -.-> A4
```

### 5.2 Klassen: Domäne und Quellen

```mermaid
classDiagram
  direction LR

  class Outdated {
    <<value object>>
    +str name
    +str installed
    +str latest
    +str note
  }
  class SourceReport {
    <<value object>>
    +str source_key
    +list~Outdated~ outdated
    +str error
    +list~str~ ignored
    +Outcome outcome
    +ok() bool
  }
  class Outcome {
    <<value object>>
    +OutcomeStatus status
    +str reason
  }
  class OutcomeStatus {
    <<enumeration>>
    SUCCESS
    FAILED
    IGNORED
    SKIPPED
  }
  class Finding {
    <<abstract>>
    +str kind
    +str title
    +list~Remedy~ remedies
  }
  class Remedy {
    <<command>>
    +str label
    +Risk risk
    +describe() str
    +apply(ctx) Outcome
  }
  class Risk {
    <<enumeration>>
    SAFE
    CHANGES_FILES
    DESTRUCTIVE
  }
  class Source {
    <<protocol>>
    +str key
    +str label
    +SourceCapabilities caps
    +is_installed(ctx) bool
    +check(ctx) SourceReport
    +upgrade(ctx, status) Outcome
    +check_self(ctx) SelfUpdate
    +upgrade_self(ctx, status) Outcome
    +cleanup(ctx) Outcome
  }
  class SourceCapabilities {
    <<flags>>
    CHECK
    UPGRADE
    SELF_UPDATE
    CLEANUP
    NEEDS_PASSWORD
  }
  class CliSource {
    +CliSpec spec
    +check(ctx)
    +upgrade(ctx, status)
  }
  class CliSpec {
    <<dataclass frozen>>
    +str command
    +tuple outdated_args
    +tuple upgrade_args
    +tuple ok_exit_codes
    +Parser parser
    +str self_package
  }
  class Homebrew
  class AppStore
  class Inspector {
    <<protocol>>
    +inspect(ctx) list~Finding~
  }

  Source <|.. CliSource
  Source <|.. Homebrew
  Source <|.. AppStore
  CliSource *-- CliSpec
  Source --> SourceCapabilities
  Source ..> SourceReport : liefert
  SourceReport o-- Outdated
  SourceReport *-- Outcome
  Outcome --> OutcomeStatus
  Remedy ..> Outcome : liefert
  Inspector ..> Finding : liefert
  Finding o-- Remedy
  Remedy --> Risk
  Finding <|-- DuplicateInstall
  Finding <|-- StaleApp
  Finding <|-- UntrackedApp
  Finding <|-- CaskDrift
```

### 5.3 Klassen: Pipeline und Ports

```mermaid
classDiagram
  direction TB

  class RunPolicy {
    <<frozen>>
    +bool interactive
    +bool report
    +bool resolve
    +bool upgrade
    +bool self_update
    +bool notify
    +from_flags(args)$ RunPolicy
  }
  class RunContext {
    +CommandRunner runner
    +Prompter prompter
    +Presenter presenter
    +DecisionStore decisions
    +Mapping env
    +RunPolicy policy
  }
  class Pipeline {
    +list~Stage~ stages
    +run(ctx) ExitCode
  }
  class Stage {
    <<protocol>>
    +enabled(policy) bool
    +execute(ctx, state) 
  }
  class RunState {
    +list~SourceReport~ reports
    +list~Finding~ findings
    +list~Outcome~ outcomes
    +skipped() list~Outcome~
    +failed() list~Outcome~
  }

  class SelfUpdateStage
  class CheckStage
  class InspectStage
  class ResolveStage
  class UpgradeStage
  class RestartStage

  class CommandRunner {
    <<protocol>>
    +run(args, env, ok_codes) Result
    +stream(args, env, on_output) int
  }
  class Prompter {
    <<protocol>>
    +choose(question, options) Choice
    +confirm(question) bool
  }
  class Presenter {
    <<protocol>>
    +show_report(reports, findings)
    +progress(label)
    +summary(outcomes)
  }
  class DecisionStore {
    <<protocol>>
    +get(app) Decision
    +set(app, decision)
  }

  class SubprocessRunner
  class FakeRunner
  class MenuPrompter
  class NoPrompter
  class RichPresenter
  class LogPresenter

  Pipeline o-- Stage
  Pipeline ..> RunContext
  Pipeline ..> RunState
  RunContext --> RunPolicy
  Stage <|.. SelfUpdateStage
  Stage <|.. CheckStage
  Stage <|.. InspectStage
  Stage <|.. ResolveStage
  Stage <|.. UpgradeStage
  Stage <|.. RestartStage
  RunContext o-- CommandRunner
  RunContext o-- Prompter
  RunContext o-- Presenter
  RunContext o-- DecisionStore
  CommandRunner <|.. SubprocessRunner
  CommandRunner <|.. FakeRunner
  Prompter <|.. MenuPrompter
  Prompter <|.. NoPrompter
  Presenter <|.. RichPresenter
  Presenter <|.. LogPresenter
```

### 5.4 Sequenz: interaktiver Lauf (`update`)

```mermaid
sequenceDiagram
  actor U as Nutzer
  participant CLI as cli / bootstrap
  participant P as Pipeline
  participant S as Source (alle)
  participant I as Inspector (alle)
  participant R as CommandRunner
  participant UI as Prompter + Presenter

  U->>CLI: update
  CLI->>CLI: Flags → RunPolicy(interactive)
  CLI->>P: run(ctx)
  P->>S: check_self()
  S->>R: run(...)
  P->>UI: Manager zuerst aktualisieren?
  UI-->>P: ja
  P->>S: upgrade_self()
  P->>S: check() je Quelle
  S-->>P: SourceReport[] (nicht installiert: Outcome Skipped mit Grund)
  P->>I: inspect()
  I-->>P: Finding[] (+ Remedies)
  P->>UI: show_report + Menü der Befunde
  U->>UI: wählt Abhilfe
  UI-->>P: Remedy
  P->>P: remedy.apply(ctx)
  P->>UI: Menü der Updates
  U->>UI: wählt Quellen
  P->>S: upgrade() je gewählte Quelle
  S->>R: stream(...)
  S-->>P: Outcome (Success / Failed / Ignored)
  P->>I: Rückfrage: veraltete Apps neu starten?
  P->>UI: summary
  P-->>CLI: ExitCode
```

### 5.5 Sequenz: `--background` (ohne Prompts)

```mermaid
sequenceDiagram
  participant L as launchd
  participant CLI as cli / bootstrap
  participant P as Pipeline
  participant S as Source
  participant I as Inspector
  participant N as Notifier
  participant ST as StateStore

  L->>CLI: update --background
  CLI->>CLI: RunPolicy(interactive=false, upgrade=false, notify=true)
  Note over CLI: NoPrompter + LogPresenter statt TUI
  CLI->>P: run(ctx)
  P->>S: check() je Quelle
  S-->>P: SourceReport[] (Skipped / Failed bleiben im Report)
  P->>I: inspect()
  I-->>P: Finding[]
  Note over P: ResolveStage und UpgradeStage sind disabled
  P->>ST: save(last_run, counts)
  alt etwas veraltet
    P->>N: notify("3 Updates, 1 Befund")
  end
  P-->>CLI: ExitCode
```

### 5.6 Zustände: Entscheidung über eine nicht verwaltete App (Roadmap D7)

```mermaid
stateDiagram-v2
  [*] --> Untracked: Inspector findet App
  Untracked --> LeftAlone: "in Ruhe lassen"
  Untracked --> AdoptedByCask: Cask passt, adoptieren
  Untracked --> Watched: Update-Feed eintragen
  LeftAlone --> Untracked: --retry-app
  AdoptedByCask --> Untracked: Abgleich nachher schlägt fehl
  Watched --> Untracked: Feed nicht mehr lesbar
  AdoptedByCask --> [*]: von Homebrew verwaltet
  Watched --> Watched: Check vergleicht Bundle-Version mit Feed
```

### 5.7 Aktivität: Anlegen einer neuen Quelle

```mermaid
flowchart TD
  A([Neue Quelle, z. B. uv]) --> B{Gibt es einen<br/>Befehl mit parsebarer Ausgabe?}
  B -- ja --> C[CliSpec in sources/specs.py<br/>command, outdated_args, parser]
  B -- nein --> D[Eigene Source-Klasse<br/>wie Homebrew]
  C --> E[Fixture-Verzeichnis<br/>tests/fixtures/uv/*.txt]
  D --> E
  E --> F[In registry.SOURCES eintragen]
  F --> G([Fertig: Report, Menü, Background<br/>funktionieren ohne weitere Änderung])
```

## 6. Zentrale Entwurfsentscheidungen

| Entscheidung | Begründung | Verworfen |
|---|---|---|
| Protocols (`typing.Protocol`) statt ABC für Ports | Strukturelle Typisierung, Fakes ohne Vererbung | ABC (so heute `PackageManager`): koppelt Tests an Basisklasse |
| `RunPolicy` + abschaltbare Stages | Neue Modi = Konfiguration, kein neuer Ablauf (P2) | Je Modus eigene Funktion |
| `Finding` mit `remedies` | UI und `--background` brauchen keine Typkenntnis (P5) | `Findings`-Sammelbeutel erweitern |
| `CliSource` deklarativ | 7 von 9 geplanten Quellen sind reine Daten (P6) | Je Quelle eine Klasse |
| Explizite Registry-Liste (wie topgrade-`Step`-Enum) | Reihenfolge ist fachlich (Manager vor Paketen), Import-Fehler sichtbar | Entry-Points / Auto-Discovery |
| `Outcome` = Success / Failed / Ignored / Skipped(Grund) (aus topgrade) | Nicht installierte Quelle und bewusst ignorierter Fehler sind im Report unterscheidbar | Nur bool / Exit-Code |
| `RunContext` statt Modul-Globals | Testbar, parallele Läufe möglich (P4) | `shell.use_environment` beibehalten |
| Python bleibt, kein Framework | Kleines CLI, rich + prompt_toolkit reichen | Textual/Typer-Rewrite: Nutzen < Aufwand |
| Prüfen parallel, Upgrade seriell | Check ist read-only, Upgrade braucht Terminal und ggf. Passwort | Alles seriell (heute) |

## 7. Qualitätsziele und Teststrategie

- **Domäne und Usecases**: Unit-Tests mit `FakeRunner` und `ScriptedPrompter`, keine PATH-Mocks.
- **Quellen**: je Quelle Fixture-Verzeichnis (`clean`, `outdated`, `failure`), Parser einzeln getestet.
- **Contract-Tests**: eine Testsuite, die jede `Source` aus der Registry gegen das Protocol prüft.
- **Integration**: bestehende Mock-Binary-Tests bleiben als dünne End-to-End-Schicht.
- **Import-Regeln** in CI (z. B. `import-linter`): `domain` importiert nichts, `usecases` nicht `adapters`.

## 8. Migrationspfad (Strangler, jeder Schritt einzeln lauffähig)

1. `Outdated` / `SourceReport` einführen, bestehende String-Parser dahinter kapseln (P1).
2. `CommandRunner`-Port, `shell.py` wird `SubprocessRunner`; `RunContext` ersetzt Globals (P4).
3. `Prompter` / `Presenter` aus `resolve_issues` und `apply_updates` herauslösen (P3).
4. `Finding` + `Remedy`, `Findings`-Beutel schrittweise ersetzen (P5).
5. `Pipeline` + `RunPolicy`, vier Modus-Funktionen zusammenführen (P2).
6. `CliSource`: npm und pnpm zuerst umstellen, dann neue Quellen (P6).
7. `--background`, `NoPrompter`, `MacNotifier`, danach Scheduler.

## 9. Offene Fragen

- `Remedy.risk`: soll `--background` je `SAFE`-Abhilfen automatisch ausführen, oder nur melden?
- Retry-Politik nach topgrade: Auto-Retry und `ignore_failure` je Quelle konfigurierbar?
- Parallelität der Checks: `ThreadPoolExecutor` reicht, oder soll `asyncio` rein?
- Soll der Zustand (Entscheidungen, letzter Lauf) in einer Datei (`state.json`) oder getrennt liegen?
