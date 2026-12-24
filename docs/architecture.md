# Zielarchitektur (Entwurf, nichts implementiert)

Stand: Entwurf auf Basis von `main` (f3182f3). Diagramme sind Mermaid und rendern auf GitHub.

## 1. Ausgangslage

Gut und beizubehalten:
- Schichten `view / controller / checks / managers / system` sind schon getrennt.
- `shell.py` ist die einzige Stelle, die Prozesse startet.
- Fixture-basierte Integrationstests mit Mock-Binaries, plus Unit-Tests mit eigenen Doubles (`tests/unit/fake_run.py`, `fake_terminal.py`, `fake_report.py`): Keimzellen für `FakeRunner` und `ScriptedPrompter`.
- `AppDecisions` ist schon ein versionierter Store; der Feed-Cache in `checks/appcast.py` ebenso.
- Exit-Code-Regel ist klar (`_exit_code`): nicht-null nur, wenn eine Prüfung nicht lief oder ein Update scheiterte, nie für „veraltet“.

Schmerzpunkte, die die Roadmap verschärft (8+ neue Manager, `--background`, Scheduler, App-Tracking):

| # | Problem | Folge |
|---|---|---|
| P1 | Manager liefern **Strings** (`"name  1.0 → 2.0"`), `view` und `controller` parsen sie erneut (`item_from_package_line`, `package_name`) | Kein typisiertes Modell, Format ist Vertrag |
| P2 | `controller/app.py` ist ein Orchestrator mit vier fast gleichen `run_*_mode`-Funktionen | Jeder neue Modus dupliziert die Pipeline |
| P3 | Controller mischen Logik und Prompting (`resolve_issues`, `apply_updates`) | `--background` (ohne Prompts) nicht sauber möglich |
| P4 | Globaler Zustand in `system/shell.py` (`_run_environment`, Listener) | Schwer testbar, Reihenfolge-abhängig |
| P5 | `Findings` ist ein Sammelbeutel mit ~12 Feldern; jede neue Prüfung ändert ihn, den Report und die Probleme-Liste | Open/Closed verletzt |
| P6 | Jeder neue Manager = neue Klasse + Parser, obwohl 80 % deklarativ sind | Roadmap-Tabelle ließe sich als Daten ausdrücken |
| P7 | Verstreute Modul-Globals und Caches: `shell._run_environment`, `shell._last_streamed`, `output._remembered`, `arrow_menu._pressed_ctrl_c`, `app._casks()` (`lru_cache`) | Tests patchen Module (`RecordingShell`, `fake_terminal`), Reihenfolge-Abhängigkeit |
| P8 | Querkopplung: Homebrew-Prüfungen brauchen den Manager-Report (`already_reported`) und den Cask-Index; `to_sort_out.blocking_brew_upgrade` kennt acht Findings-Felder; `AppStore` liest `shell.output_of_last_streamed_command()` | Prüfungen sind nicht unabhängig, Abhängigkeiten sind implizit |
| P9 | Prompting und Rendering sind verzahnt: ein Menü zeichnet den Report *darüber* (`pick_one_below`, `RecordingConsole`, Vollbild-Replay) | `Prompter` und `Presenter` lassen sich nicht sauber trennen |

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
7. **Abhängigkeiten zwischen Prüfungen sind explizit**: Inspektoren bekommen die `SourceReport`s und gemeinsame Dienste (`CaskIndex`, `Cache`) als Eingabe, statt sie über Globals zu holen (P7, P8).
8. **Destruktives nie ohne Zustimmung**: `Remedy.risk` entscheidet, ob `--background` sie je ausführen darf (nie, außer `SAFE`).

## 4. Schichten und Pakete

```text
src/update_my_mac/
  domain/                 # rein, keine I/O
    models.py             #   Outdated, SourceReport, App, Decision
    findings.py           #   Finding, Remedy, Risk
  ports/                  # typing.Protocol, keine Implementierung
    runner.py             #   CommandRunner (liefert auch den mitgeschnittenen Output)
    ui.py                 #   Prompter, Presenter (gemeinsames Terminal, siehe 6)
    stores.py             #   DecisionStore, StateStore, Cache
    system.py             #   BundleReader, Notifier, Scheduler, Clock
  services/               # geteilte, gecachte Dienste, im Composition Root gebaut
    cask_index.py         #   CaskIndex (heute: app._casks() per lru_cache)
  sources/                # Paketquellen (Plugins)
    base.py               #   Source (Protocol) + SourceCapabilities
    cli_source.py         #   CliSource: deklarative Spezifikation + generische Engine
    registry.py           #   SOURCES = [...] (explizit, kein Magic-Discovery)
    homebrew/             #   Source + eigene Inspektoren: behind_the_recipe, flagged, mounted_downloads
    app_store.py  specs.py (npm, pnpm, uv, pipx, gem, cargo, ...)
  inspectors/             # generische Prüfungen über das System, liefern FindingGroups
    duplicates.py  stale_apps.py  untracked_apps.py  foreign_owner.py  install_scripts.py
  installer/              # eigener Kontext: install_command.py + shell_configs.py (setup.sh), nutzt die Pipeline nicht
  usecases/               # Anwendungslogik, nur gegen Ports
    pipeline.py           #   Pipeline, Stage, RunContext, RunPolicy
    stages.py             #   SelfUpdate, Cleanup, Check, Inspect, Resolve (Schleife), Upgrade, Restart
    track_app.py  schedule.py
  adapters/
    process/subprocess_runner.py
    tui/                  #   rich + prompt_toolkit: RichPresenter, MenuPrompter
    headless/             #   NoPrompter, LogPresenter, MacNotifier
    storage/json_store.py #   JsonDecisionStore, JsonCache (Appcast-Feeds)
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
    SETUP["setup.sh → installer/<br/>eigener Kontext"]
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
    SVC["services<br/>CaskIndex, Cache"]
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
  INS --> SVC
  SRC --> SVC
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
    +Mapping details
  }
  class OutcomeStatus {
    <<enumeration>>
    SUCCESS
    FAILED
    IGNORED
    SKIPPED
  }
  class FindingGroup {
    <<value object>>
    +str section
    +list~Finding~ items
    +label(left) str
    +walk_through(ui) list~Finding~
    +fix_all(ui) list~Finding~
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
    +tuple command
    +str done_message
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
    +Mapping extra_env
    +Filter output_filter
    +str failure_hint
    +str counted_as
  }
  class Homebrew
  class AppStore
  class Inspector {
    <<protocol>>
    +inspect(ctx, reports) list~FindingGroup~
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
  Inspector ..> FindingGroup : liefert
  FindingGroup o-- Finding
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
    +CaskIndex casks
    +Cache cache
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
    +invalidate_reports()
    +skipped() list~Outcome~
    +failed() list~Outcome~
  }

  class SelfUpdateStage
  class CleanupStage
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
    +choose(question, options, above) Choice
    +choose_many(question, options) list~Choice~
    +confirm(question) bool
  }
  class Presenter {
    <<protocol>>
    +show_report(reports, groups)
    +progress(label) ContextManager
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
  Stage <|.. CleanupStage
  Stage <|.. CheckStage
  Stage <|.. InspectStage
  Stage <|.. ResolveStage
  Stage <|.. UpgradeStage
  Stage <|.. RestartStage
  RunContext o-- CommandRunner
  RunContext o-- Prompter
  RunContext o-- Presenter
  RunContext o-- DecisionStore
  Presenter ..> Prompter : teilen ein Terminal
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
  P->>S: cleanup() je Quelle
  P->>S: check() je Quelle
  S-->>P: SourceReport[] (nicht installiert: Outcome Skipped mit Grund)
  P->>I: inspect()
  I-->>P: FindingGroup[] (+ Remedies)
  loop solange Gruppen übrig sind und der Nutzer nicht "später" wählt
    P->>UI: choose(Menü der Gruppen, above = Report)
    U->>UI: wählt Gruppe, Einzeln oder "alles beheben"
    UI-->>P: Remedy
    P->>P: remedy.apply(ctx), erledigte Befunde verlassen die Gruppe
    P->>P: invalidate_reports()
  end
  P->>S: check() erneut, falls etwas geändert wurde
  P->>UI: Menü der Updates
  U->>UI: wählt Quellen
  P->>S: upgrade() je gewählte Quelle
  S->>R: stream(...)
  S-->>P: Outcome (Success / Failed / Ignored)
  P->>I: inspect(stale_apps): ersetzte laufende Apps
  P->>UI: Rückfrage: neu starten?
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
  I-->>P: FindingGroup[]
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
| `CliSource` deklarativ | Heute sind npm und pnpm bis auf `self_*`-Argumente identisch (P6). Von den 10 geplanten Quellen passen laut Roadmap MacPorts, uv, gem und cargo wahrscheinlich; `softwareupdate` (sudo, Neustart), Nix, Bun, Yarn (Roadmap: offene Entscheidung) und pipx (`list --json` kennt kein „outdated“) brauchen eigenen Code oder Entscheidungen | Je Quelle eine Klasse |
| Explizite Registry-Liste (wie topgrade-`Step`-Enum) | Reihenfolge ist fachlich (Manager vor Paketen), Import-Fehler sichtbar | Entry-Points / Auto-Discovery |
| `Outcome` = Success / Failed / Ignored / Skipped(Grund) (aus topgrade) | Nicht installierte Quelle und bewusst ignorierter Fehler sind im Report unterscheidbar | Nur bool / Exit-Code |
| `RunContext` statt Modul-Globals | Testbar, parallele Läufe möglich (P4) | `shell.use_environment` beibehalten |
| `Prompter` und `Presenter` sind zwei Ports, aber **ein** TUI-Adapter mit gemeinsamem Terminal | Menüs zeichnen den Report darüber (`pick_one_below`, Vollbild-Replay); Headless ignoriert `above` (P9) | Ein Port `UI` (zu grob für Tests), oder völlig getrennt (bricht das Layout) |
| `Source` darf zustandsbehaftet planen (`Homebrew._plan`) | Homebrew leitet das Upgrade aus dem Check ab (greedy Casks, fehlende Apps); `check()` und `upgrade()` teilen einen `UpgradePlan` im Source-Objekt oder im `RunState` | Check und Upgrade strikt getrennt: Planung würde doppelt laufen |
| Python bleibt, kein Framework | Kleines CLI, rich + prompt_toolkit reichen | Textual/Typer-Rewrite: Nutzen < Aufwand |
| Prüfen parallel, Upgrade seriell | Check ist read-only, Upgrade braucht Terminal und ggf. Passwort | Alles seriell (heute) |

## 6a. Abgleich mit dem Quellcode (Stand f3182f3)

Was der erste Entwurf übersehen hatte und jetzt enthält:

| Fund im Code | Auswirkung auf den Entwurf |
|---|---|
| `Homebrew` ist mehr als eine Spezifikation: `outdated()` plant das Upgrade (`_UpgradePlan`), `check_self()` prüft nur das Alter des Index, `rewrite_output_chunk` filtert Ausgabe, `extra_env` | Bleibt Klasse; `CliSpec` bekommt `extra_env`, `output_filter`, `failure_hint`, `counted_as`; zustandsbehaftetes Planen ist erlaubt |
| `AppStore` liest nach dem Upgrade `shell.output_of_last_streamed_command()` (`refused_in_last_upgrade`) | `CommandRunner.stream` liefert den Output mit, `Outcome.details` trägt z. B. die abgelehnten Apps; kein Modul-Global |
| `_clean_up` (`brew cleanup`) läuft zwischen Selbstupdate und Check | Eigene `CleanupStage` |
| Das Menü ist eine **Schleife**: erledigte Befunde verlassen ihre Gruppe, `_Updates` fragt veraltete Pakete erst bei Bedarf neu ab | `ResolveStage` als Schleife, `RunState.invalidate_reports()`, Diagramm 5.4 angepasst |
| `_problem(...)` bündelt Befunde zu Menüeinträgen mit „einzeln durchgehen“ und „alles beheben“; `resolve_by_command.Fix/Option` sind Befehle mit Meldung | `FindingGroup` (walk_through / fix_all) zwischen Inspector und Finding; `Remedy` trägt `command` und `done_message` |
| Homebrew-Prüfungen brauchen Manager-Report und Cask-Index (`already_reported`, `_casks()`); `blocking_brew_upgrade` ordnet Befunde nach Schwere | Inspektoren bekommen `reports`; `CaskIndex` und `Cache` als Dienste im `RunContext`; Homebrew-spezifische Prüfungen wohnen unter `sources/homebrew/` |
| Menüs zeichnen den Report oberhalb (`pick_one_below`) | Ein Terminal für `Prompter` und `Presenter`, `choose(..., above=)` (P9) |
| `install_command.py` und `shell_configs.py` (setup.sh) sind ein eigener Kontext ohne Bezug zur Pipeline | Eigenes Paket `installer/`, bewusst außerhalb der Hexagon-Umbauten |
| `appcast.py` liest Sparkle-Feeds bereits mit Cache und `app_decisions` ist versioniert | D7 „Watch it directly“ ist teilweise vorhanden; `Watched` im Zustandsdiagramm baut darauf auf, `JsonCache` kapselt den Feed-Cache |
| Die Roadmap-Zahl „7 von 9 deklarativ“ war zu optimistisch | Tabelle in Abschnitt 6 korrigiert |

## 7. Qualitätsziele und Teststrategie

- **Domäne und Usecases**: Unit-Tests mit `FakeRunner` und `ScriptedPrompter`, keine PATH-Mocks.
- **Doubles**: `fake_run.RecordingShell` wird zu `FakeRunner`, `fake_terminal.Terminal` zu `ScriptedPrompter`; kein Patchen von Modulen mehr.
- **Quellen**: je Quelle Fixture-Verzeichnis (`clean`, `outdated`, `failure`), Parser einzeln getestet.
- **Contract-Tests**: eine Testsuite, die jede `Source` aus der Registry gegen das Protocol prüft.
- **Integration**: bestehende Mock-Binary-Tests bleiben als dünne End-to-End-Schicht.
- **Import-Regeln** in CI (z. B. `import-linter`): `domain` importiert nichts, `usecases` nicht `adapters`.

## 8. Migrationspfad (Strangler, jeder Schritt einzeln lauffähig)

Begründung der Reihenfolge: zuerst die Globals (2) lösen, weil alles andere darauf aufbaut und die Tests heute Module patchen.

1. `Outdated` / `SourceReport` einführen, bestehende String-Parser dahinter kapseln (P1).
2. `CommandRunner`-Port, `shell.py` wird `SubprocessRunner`; `RunContext` ersetzt Globals (P4).
3. `Prompter` / `Presenter` aus `resolve_issues` und `apply_updates` herauslösen (P3).
4. `Finding` + `Remedy`, `Findings`-Beutel schrittweise ersetzen (P5).
5. `Pipeline` + `RunPolicy`, vier Modus-Funktionen zusammenführen (P2).
6. `CliSource`: npm und pnpm zuerst umstellen (Homebrew und App Store bleiben Klassen, siehe 9), dann neue Quellen (P6).
7. `--background`, `NoPrompter`, `MacNotifier`, danach Scheduler.

## 9. Offene Fragen

- Soll Homebrew langfristig in `Source` (Check/Upgrade) und `HomebrewInspectors` zerlegt werden, oder bleibt es ein Paket mit eigener Planung?
- `Remedy.risk`: soll `--background` je `SAFE`-Abhilfen automatisch ausführen, oder nur melden?
- Retry-Politik nach topgrade: Auto-Retry und `ignore_failure` je Quelle konfigurierbar?
- Parallelität der Checks: `ThreadPoolExecutor` reicht, oder soll `asyncio` rein?
- Soll der Zustand (Entscheidungen, letzter Lauf) in einer Datei (`state.json`) oder getrennt liegen?
