# Fedora QA — Build Test Tracker

Webowa wersja arkusza "Build Test" z Google Docs: siatka **testy × spiny** per build,
sign-offy per tester (klik w komórkę), notatki per spin i komórkę, progres per release.
Python + Flask + SQLite, bez autoryzacji (narzędzie wewnętrzne).

## Struktura

- `app.py` — aplikacja Flask (routing, API, formularze)
- `db.py` — schemat SQLite (`qatracker.db`)
- `import_sheet.py` — import danych z arkusza
- `templates/`, `static/` — UI (Jinja2 + vanilla JS)
- `data/sheet.xlsx` — pobrana kopia arkusza

## Setup

Venv trzymamy **poza projektem** (projekt leży na NFS) — w `~/.venvs/respins`:

```bash
python3 -m venv ~/.venvs/respins
~/.venvs/respins/bin/pip install -r requirements.txt
```

## Import danych z arkusza

Arkusz ma **122 zakładki** (każda = jeden build test). CSV eksportuje tylko jedną
zakładkę (`?format=csv&gid=...`), dlatego importer działa na **`.xlsx`, który zawiera
wszystkie zakładki naraz**:

```
https://docs.google.com/spreadsheets/d/<ID>/export?format=xlsx
```

```bash
~/.venvs/respins/bin/python import_sheet.py --url          # pobiera workbook i importuje wszystkie zakładki
~/.venvs/respins/bin/python import_sheet.py                # importuje data/sheet.xlsx
~/.venvs/respins/bin/python import_sheet.py --tabs 20261215,20261201
~/.venvs/respins/bin/python import_sheet.py --csv data/sheet.csv   # pojedyncza zakładka jako CSV
~/.venvs/respins/bin/python import_sheet.py --list         # tylko podsumowanie, bez zapisu
~/.venvs/respins/bin/python import_sheet.py --fresh --url  # baza od zera + pełny import
```

Importer sam wykrywa strukturę zakładek: spiny z wiersza `ISO:`, sekcje (Live USB/DVD,
Live VM, Install VM/Hyper-V/HDD), sign-offy (inicjały testerów), legendę testów
i notatki (w tym wielolinijkowe). Zakładka "Master" jest pomijana. Ponowny import
buildu nadpisuje jego dane.

## Uruchomienie

```bash
./run.sh                        # albo: ~/.venvs/respins/bin/python app.py
```

Aplikacja wstaje na http://127.0.0.1:5000 (zmienne: `QAT_HOST`, `QAT_PORT`, `QAT_DEBUG`,
`QAT_DB`).

## Użycie

- **Releases** — lista buildów z progresem (URL-e po nazwie builda, np.
  `/release/F45-20261215`); pasek „New release" tworzy kolejny build
  (domyślnie kopiuje spiny i testy z najnowszego), a „+ New release" na
  siatce kopiuje strukturę z aktualnego buildu i podpowiada nazwę z
  dzisiejszą datą.
- **Edit structure** (przycisk na siatce) — zarządzanie spinami (kolumnami)
  oraz sekcjami i testami (wierszami) per build: dołączanie, usuwanie,
  zmiana nazwy (globalna) i kolejność; spin/test nieużywany przez żaden
  build znika całkowicie.
- **Testers** (górny pasek) — statystyki udziału: w ilu buildach każdy tester
  się podpisał (build liczy się raz), udział procentowy, łączna liczba
  sign-offów i ostatni build, plus odznaki Fedora za przetestowaną liczbę
  buildów (progi 1/10/20/30/40/50; artwork: Fedora Badges, CC-BY-SA).
- **Siatka** — klik w komórkę otwiera modal: odhacz testery (sign-off), opcjonalnie
  dodaj notatkę do komórki (Ctrl+Enter zapisuje, Clear czyści). Pasek u góry = progres
  całego buildu, dolny wiersz = progres per spin. Kolory plakietek = testerzy.
- **Notes** — notatki per spin (np. `Nik: Can't sign off on updates, 241MB of updates`).
- **Testers** — osoby podpisujące się w komórkach; nowych można też dodać w modalu.
- **What the tests mean** — legenda z arkusza.
