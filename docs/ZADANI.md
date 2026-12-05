# Stats Cleaner – zadání a stav projektu

Tento dokument shrnuje všechno, na čem jsme se dohodli: proč integrace vznikla, co má umět,
jak přesně má mazat, jak je postavená, co je ověřené a co zbývá udělat.

## 1. Proč

V Home Assistantu nejde jednoduše smazat vadná data za určité období, například když nefungovalo měření
teploty nebo rychlosti větru. Úprava v *Nástroje pro vývojáře → Statistiky* funguje jen pro statistiky
`total` a `total_increasing`, ne pro `measurement`. Akce `recorder.purge_entities` nemaže dlouhodobé statistiky
a neumí zvolit časový úsek. Jediná cesta bylo ruční SQL přímo v databázi.

**Cíl:** uživatelsky si vybrat senzor a období, nejlépe v grafu, a data za to období smazat, nebo jen hodnoty mimo
platný rozsah. Musí se smazat **přesně to, co má, a nic jiného**.

## 2. Funkce (vše hotové)

Doména `stats_cleaner`. Integrace se nastavuje přes UI (config flow, `single_config_entry`) a umí tři věci:

### 2.1 Panel s grafem (hlavní UI)
- Nahoře krátký odstavec, k čemu panel slouží a jak se používá (cs/en, od 0.5.2).
- Adresa `/stats-cleaner`, jen pro administrátory (`require_admin`). Od 0.4.1 **bez položky v postranním menu**
  (registrace bez `sidebar_title` / `sidebar_icon`), protože jde o nástroj pro občasné použití. Otevírá se odkazem
  z tlačítka *Konfigurovat* u integrace, přímou adresou nebo tlačítkem na dashboardu (akce *Navigovat*).
- **Výběr senzoru:** našeptávač z entit s `state_class` nebo číselnou hodnotou s jednotkou. Poslední senzor si panel pamatuje v `localStorage`.
- **Období zobrazení:** rychlé volby 24 h / 7 dní / 30 dní / 1 rok, ruční Od/Do, *Přiblížit na výběr*, *Oddálit*.
- **Graf (canvas, bez externích knihoven):**
  - Průměr a pásmo min–max ze statistik. Rozlišení se volí samo: 5 min pro úsek ≤ 3 dny v posledních 9 dnech,
    jinak 1 h, nad 400 dní 1 den.
  - Surová historie stavů (oranžová schodovitá čára) pro úsek ≤ 31 dní.
  - Mezery v datech přeruší čáru.
  - Po najetí myší se zobrazí hodnoty.
- **Výběr úseku ke smazání:** tažením myší v grafu, zaokrouhleno na minuty. Dvojklik výběr zruší. Jde upravit i ručně v polích *Smazat od/do*.
- **Meze „Smazat hodnoty pod/nad“:** v grafu se ukážou jako čárkované čáry. Hodnoty, které se smažou, jsou červené tečky
  (plná barva uvnitř výběru, slabá mimo něj).
- **Přepínače:** *Statistiky* a *Historie stavů*.
- **Náhled** (dry run) ukáže počty řádků v každé tabulce a min/max v úseku. **Smazat…** se zeptá na potvrzení přímo v panelu
  (ne přes `confirm()`), smaže data a znovu načte graf.
- Součtové statistiky (energie, měřáky) panel mazat nedovolí a zobrazí varování.
- Barvy bere z motivu HA (CSS proměnné), funguje ve světlém i tmavém režimu a na mobilu, texty má česky i anglicky podle jazyka HA.

### 2.2 Tlačítko Konfigurovat (options flow)
*Nastavení → Zařízení a služby → Stats Cleaner → Konfigurovat* jen ukáže odkaz na panel s grafem (options flow
= formulář bez polí s odkazem v popisu; `abort` nejde, hassfest vyžaduje v `strings.json` sekci `options.step`).
Integrace nemá co nastavovat. Dřívější dvoukrokový průvodce mazáním (do 0.4.1)
byl odstraněn v 0.5.0: panel umí všechno, co uměl, a víc senzorů najednou smaže akce.

### 2.3 Akce `stats_cleaner.delete_range` (automatizace, skripty)
Parametry: `entity_id` (seznam), `statistic_id` (externí statistiky `sensor:xyz`; je nutné aspoň jedno z těchto dvou),
`start_time`, `end_time` (povinné), `delete_above`, `delete_below`, `include_states` (výchozí true),
`include_statistics` (výchozí true), `allow_sum` (výchozí false), `dry_run` (výchozí false).
Odpověď (`response_variable`) vrací počty řádků po statistikách a název zálohy (`backup`). Akci smí volat jen administrátor
(volání bez uživatele, tedy automatizace a skripty spuštěné HA, je povolené).

### 2.4 Záloha smazaných dat a obnova (od 0.4.0)
- Každé ostré smazání nejdřív uloží všechny mazané řádky do `config/stats_cleaner_backups/<čas>_<id>.jsonl.gz`.
- Obnova: karta *Zálohy smazaných dat* v panelu (náhled obnovy, *Obnovit…* s potvrzením), nebo akce
  `stats_cleaner.restore_backup` (`backup` = název souboru, `dry_run`). Jen pro administrátory.
- Náhled obnovy v panelu (od 0.5.3) přepne graf na senzor a období zálohy a hodnoty ze zálohy dokreslí zeleně
  (WS `stats_cleaner/backup_data`, jen čte soubor, `backup.chart_data`). Výběr ke smazání se přitom zruší.
- Zálohy starší než **30 dní** se mažou automaticky (při startu, jednou denně a před každou novou zálohou).

## 3. Sémantika mazání (závazná)

- **Rozsah:** jen řádky vybraného `statistic_id` nebo `entity_id`. Pro statistiky platí `StatisticsMeta.statistic_id` → `metadata_id`,
  pro historii `StatesMeta.entity_id` → `metadata_id`. Shoda musí být přesná, nikdy přes LIKE nebo prefix.
- **Časový úsek `<start, end)`.** Čas bez zóny se bere v časovém pásmu HA (`dt_util.as_utc`). Panel posílá ISO časy v UTC.
- **Statistiky:** maže se každý řádek, jehož perioda do úseku **zasahuje**:
  `start_ts > start - perioda AND start_ts < end`, kde perioda je 3600 s pro `statistics` a 300 s pro `statistics_short_term`.
  Vadná hodnota kdekoli v hodině zkreslí průměr i min/max celé hodiny. Řádek, který končí přesně ve `start`,
  nebo začíná přesně v `end`, zůstává.
- **Historie stavů:** `last_updated_ts ∈ [start, end)`.
- **Meze** (nepovinné; když chybí obě, maže se vše v úseku):
  - Statistiky: smaže se řádek, kde `coalesce(max, mean, state) > above` **NEBO** `coalesce(min, mean, state) < below`.
  - Stavy: smaže se řádek, kde `float(state) > above` nebo `< below`. Nečíselné stavy (`unknown`, `unavailable`)
    se při zadané mezi **nemažou**.
  - Meze musí být konečná čísla (`nan`, `inf` se odmítnou; NaN je v PostgreSQL větší než každé číslo, takže
    `< NaN` by smazalo vše). Při zadání obou musí platit `below < above`, jinak by podmínka `> above OR < below`
    platila pro každou hodnotu. Obojí se odmítne chybou dřív, než se úloha předá recorderu.
- **Součtové statistiky** (`has_sum`) se bez `allow_sum` odmítnou chybou `SumStatisticError`, a to dřív, než se cokoli smaže.
  Smazání hodin by rozbilo průběžný součet. Panel `allow_sum` nenabízí.
- **dry_run** nic nemění a vrací stejné počty jako ostré smazání. Navíc vrací `range_min` a `range_max` (bez ohledu na meze).
- **Externí statistiky** (`id` obsahuje `:`) nemají historii stavů, maže se jen ze statistik.

### 3.1 Záloha a obnova (závazné)
- **Obsah zálohy:** celé řádky (všechny sloupce) smazaných `statistics`, `statistics_short_term` a `states`, řádky
  `state_attributes`, na které smazané stavy odkazují (v DB zůstávají, zálohují se pro případ, že je HA mezitím uklidí),
  a dvojice `state_id → old_state_id` přeživších stavů, kterým se odkaz vynuloval. Hlavička: ID, úsek, meze, počty.
  Formát: gzip JSON Lines, verze formátu 1, bajty jako `{"$b64"}`, datumy jako `{"$dt"}`.
- **Záloha = přesně smazané řádky:** řádky se nejdřív načtou celé a pak se mažou podle jejich ID.
- **Bez zálohy se nemaže:** soubor se zapíše (dočasný soubor, `fsync`, přejmenování) ještě před commitem, ve stejné úloze
  recorderu. Selhání zápisu znamená rollback. Když selže commit nebo vyprší čas, soubor se smaže. Dry run zálohu nevytváří,
  smazání bez řádků také ne (`backup: null`).
- **Obnova** běží jako `RecorderTask` v jedné transakci, chyba znamená rollback. Vkládá jen to, co chybí:
  - metadata se párují podle `statistic_id` / `entity_id` (ne podle uloženého čísla); když statistika nebo entita
    už neexistuje, příslušné řádky se přeskočí a vrátí se důvod (metadata se nevytvářejí, recorder si je drží v cache);
  - statistiky: obsazený slot `(metadata_id, start_ts)` = konflikt, řádek se přeskočí (např. mezitím přepočítaná hodina);
  - stavy: existující stav se stejnou entitou a `last_updated_ts` = konflikt; dvojí obnova tak nic nezdvojí;
  - původní ID (`id`, `state_id`, `attributes_id`) se použije, když je volné, jinak se přidělí nové a `old_state_id`
    se přepojí; odkazy přeživších stavů se vrátí jen tam, kde je `old_state_id` pořád `NULL`;
  - atributy: použije se existující řádek se stejným ID a hashem, jinak shodný řádek podle `hash` + `shared_attrs`,
    jinak se vloží ze zálohy.
- Obnova nemění nic jiného: test smaže, obnoví a porovná celou DB s původní (bit po bitu shodná).
- Název souboru pro obnovu: jen prostý název ve složce záloh (`[A-Za-z0-9_.+-]+.jsonl.gz`), bez cest a symbolických
  odkazů ven ze složky.

## 4. Bezpečnostní pravidla implementace

1. Mazání běží jako **`RecorderTask` ve vlákně recorderu** (`instance.queue_task`), stejně jako vestavěný purge
   a `clear_statistics`. Nesoupeří tak se zápisy recorderu a funguje se SQLite, PostgreSQL i MariaDB a není potřeba zastavovat HA.
2. Celá úloha běží v **jedné session a transakci** (`session_scope`). Chyba nebo odmítnutí kdekoli znamená rollback, takže se nesmaže nic.
3. Než se smaže stav, nastaví se `states.old_state_id = NULL` u řádků, které na něj odkazují (cizí klíč).
   Pak se zavolá `instance.states_manager.evict_purged_state_ids(ids)`, aby recorder nenavázal další stav na smazaný řádek.
4. Mazání stavů probíhá **po dávkách po 500 ID** (limit bind parametrů starších SQLite).
5. Výsledek se do event loopu vrací přes `loop.call_soon_threadsafe`. Na dokončení se čeká nejvýš 600 s.
   Po vypršení se úloha zruší: pokud ještě necommitla, provede rollback (nebo se vůbec nespustí) a uživatel dostane
   chybu „nic se nesmazalo“. Pokud už commit běží, počká se na jeho skutečný výsledek. Zámek v úloze
   (`cancel` / `begin_commit`) zajišťuje, že nastane právě jedno z toho.
6. WebSocket příkaz `stats_cleaner/run` je `require_admin`. Panel je jen pro administrátory. Akce `delete_range`
   kontroluje `user.is_admin` stejně jako admin služby HA (`Unauthorized` / `UnknownUser`).
7. Každé ostré smazání i obnova se zapíše do logu na úrovni WARNING (období, meze, počty, název zálohy).
8. Ostré smazání nikdy nedoběhne bez zálohy na disku (§3.1). WS `stats_cleaner/backups`, `stats_cleaner/backup_data` a `stats_cleaner/restore`
   jsou `require_admin`, akce `restore_backup` kontroluje admina stejně jako `delete_range`.

## 5. Architektura a soubory

```
custom_components/stats_cleaner/
  __init__.py      – akce delete_range a restore_backup, denní úklid záloh, setup: statická cesta + WS, setup_entry: panel
  cleaner.py       – veškerá logika mazání a obnovy (async_delete_range, async_restore_backup, úlohy recorderu, SQL)
  backup.py        – soubory záloh: zápis, čtení, výpis, retence 30 dní (bez SQL)
  config_flow.py   – config flow (jedna položka) + options flow s odkazem na panel
  panel.py         – registrace panelu (panel_custom), statická cesta /stats_cleaner_static,
                     WS stats_cleaner/run, stats_cleaner/backups, stats_cleaner/backup_data, stats_cleaner/restore
  www/stats-cleaner-panel.js – webová komponenta panelu (bez build kroku, bez závislostí)
  services.yaml, strings.json, translations/{en,cs}.json, icons.json, manifest.json, const.py
tests/
  test_cleaner.py  – 58 testů mazání, zálohy a obnovy, mezí, timeoutu, oprávnění akcí a odkazu z Konfigurovat proti skutečné SQLite DB se schématem recorderu
  ha_stubs.py      – náhrada HA (recorder fronta ve vlákně, session_scope, dt_util) a mini SQLAlchemy
  ui/              – test panelu v headless Chromiu proti napodobenému hass (mock.html, run_panel_demo.py)
docs/ZADANI.md, docs/panel-preview.png (EN, README.md), docs/panel-nahled.png (CS, README.cs.md)
  – screenshoty generuje tests/ui/docs_screenshots.py
custom_components/stats_cleaner/brand/icon.png, icon@2x.png – ikona pro Marketplace
.github/workflows/ – validate (hacs/action), hassfest, tests (pytest, py_compile, node --check)
hacs.json, README.md (anglicky, zobrazuje ho Marketplace), README.cs.md, CLAUDE.md
```

Data pro graf bere panel ze standardních WS příkazů HA `recorder/statistics_during_period`
(`types: mean,min,max`) a `history/history_during_period` (`minimal_response`, `no_attributes`).

**Kompatibilita:** Home Assistant ≥ 2024.7 (`StaticPathConfig` / `async_register_static_paths`, `ConfigFlowResult`,
`single_config_entry`). Python ≥ 3.12 (`asyncio.timeout`).

## 6. Stav ověření

| Co | Stav |
|---|---|
| Logika mazání (`cleaner.py`) | ✅ 58 testů proti SQLite se schématem recorderu (cizí klíče zapnuté). Každý test porovná celou DB před a po. |
| Záloha a obnova (0.4.0) | ✅ Záloha = přesně smazané řádky; smazat + obnovit = identická DB; dvojí obnova; obsazená ID a sloty; chybějící metadata a atributy; selhání zápisu zálohy i commitu; retence 30 dní; špatné názvy, cizí soubor a symlink; akce jen pro admina. Mutační test: všech 13 zanesených chyb testy zachytí. |
| Oprávnění akce, meze, timeout | ✅ Testy pro ne-admina, neznámého uživatele, admina a automatizaci, `nan`/`inf`, obrácené meze, timeout před commitem a během něj. Mutační test: všech 6 zanesených chyb testy zachytí. |
| Citlivost testů | ✅ Mutační test: 8 z 9 zanesených chyb testy zachytí. Nezachycený „dry run bez rollbacku“ nevadí, dry run dělá jen SELECTy. |
| Panel (JS) | ✅ Headless Chrome proti napodobenému `hass`: načtení, výběr myší, meze, náhled, potvrzení, smazání, přiblížení, mobil, senzor energie, odmítnutí obrácených mezí bez volání WS, seznam záloh po smazání, náhled obnovy se zelenými hodnotami v grafu a obnova s potvrzením (2026-12-05). |
| Syntaxe Pythonu, JSON, YAML | ✅ |
| **Běh ve skutečném HA** | ❌ **Neověřeno.** Registrace panelu, odkaz z Konfigurovat, akce ani WS příkaz zatím nebyly spuštěné ve skutečném HA. |
| **Interní API HA proti zdrojovým kódům** | ❌ **Neověřeno.** Psáno podle znalostí HA do poloviny roku 2026. |
| **PostgreSQL / MariaDB** | ❌ Testy běží jen na SQLite. |
| **Nezávislé review** | ✅ Fable 5.1 (2026-12-05). Opraveno: akce bez kontroly admina, `nan`/`inf` v mezích, obrácené meze, commit po timeoutu. Zbytek v §7. |

Omezení testů: místo skutečné SQLAlchemy se používá náhradní vrstva (`tests/ha_stubs.py`), která skládá ekvivalentní SQL.
Ověřuje se tedy logika a podmínky, ne chování konkrétní verze SQLAlchemy nebo recorderu.

## 7. Otevřené úkoly (v pořadí priority)

1. **Zbývající nálezy z review (2026-12-05):**
   - Odmítnutí součtové statistiky se v HA zaloguje jako ERROR s tracebackem (`session_scope` loguje každou výjimku).
     Kontrolu `has_sum` udělat v samostatné read-only session před mazáním.
   - Když `states_manager.evict_purged_state_ids` v HA chybí, tiše se přeskočí. Raději odmítnout mazání stavů předem.
   - Panel (`parseFloat`) a backend (`float()`) se liší u stavů jako `"12abc"`, `"1_000"`, `"inf"` (jen náhled v grafu).
   - `_delete_states` načte do Pythonu všechny stavy z úseku; u dlouhých úseků to blokuje recorder.
   - Testovací náhrada SQLAlchemy překládá `col == None` na `= NULL` (skutečná SQLAlchemy na `IS NULL`) a `session_scope`
     ve stubu volá `rollback()` explicitně (HA spoléhá na `close()`).
2. ~~**Nezávislé review**~~ (hotovo, viz výše). Původní kontrolní seznam:
   - každá SQL podmínka: hranice, `NULL` v `coalesce`, rozsah podle `metadata_id`, dávky přes `IN`,
     `UPDATE old_state_id` (může se dotknout jen řádků odkazujících na mazané stavy);
   - transakce: `session_scope`, rollback při dry run, příznak `commit_before`, předání výsledku mezi vlákny;
   - jestli recorder nemůže smazaná data znovu vytvořit nebo na ně navázat (stavy v paměti, `old_state_id` dalšího záznamu,
     kompilace statistik aktuální hodiny, krátkodobé → dlouhodobé, interní stav `states_manager`);
   - časová pásma v obou vstupech (akce, WS/JS), včetně přechodu letního času a polí `datetime-local`;
   - shoda červených teček v panelu s tím, co backend opravdu smaže.
3. **Ověřit interní API proti zdrojovým kódům HA core** (`github.com/home-assistant/core`, `homeassistant/components/recorder/`):
   `recorder.tasks.RecorderTask` (dataclass, abstraktní `run(instance)`, `commit_before`), `Recorder.queue_task`,
   `recorder.util.session_scope(session=...)`, názvy sloupců v `db_schema`, `Recorder.states_manager.evict_purged_state_ids`,
   argumenty `panel_custom.async_register_panel`, `frontend.async_remove_panel`, `http.StaticPathConfig`,
   pořadí dekorátorů `websocket_api`, `OptionsFlow` bez vlastního `__init__`. Zkontrolovat i nový sloupec `mean_type`
   ve `statistics_meta` (novější HA) a případný dopad na `has_mean`.
4. **Vyzkoušet na skutečném HA** (nejlépe testovací instance nebo kopie DB): nastavení integrace, odkaz z Konfigurovat, panel,
   akce s `dry_run`, pak ostré smazání na jednom senzoru a krátkém úseku. Ověřit, že recorder dál zapisuje bez chyb
   v logu (hlavně chyby cizího klíče u `old_state_id`).
5. **Otestovat na PostgreSQL** (u MariaDB volitelně).
6. ~~**Metadata a CI**~~ (2026-12-05): `manifest.json` (GitHub `mclei/ha-stats-cleaner`, `codeowners`, `categories`),
   ikona v `brand/`, workflow `validate`, `hassfest` a `tests`. Licence MIT (`LICENSE`). Zbývá: ověřit, že obě validace na GitHubu projdou.
7. **Zveřejnění v Marketplace:** veřejný repozitář s popisem, tématy a zapnutými issues, GitHub release `0.3.1`
   (tag = `version` v manifestu), pak PR do `hacs/default` (soubor `integration`, abecedně `mclei/ha-stats-cleaner`,
   z osobního účtu, s odkazy na release a úspěšné běhy validací). Až po vyzkoušení ve skutečném HA (bod 4).

## 8. Nápady na později (nedohodnuté)

- Výběr více senzorů najednou v panelu.
- Místo smazání nahradit úsek interpolovanými hodnotami nebo daty z jiného senzoru (import statistik).
- Upozornit v panelu, když vybraný úsek zasahuje do aktuální, ještě nezkompilované hodiny.

## 9. Historie rozhodnutí

1. Začali jsme ručním SQL nad tabulkami `statistics`, `statistics_short_term` a `states`.
2. Pak jsme to zabalili do custom integrace s akcí `delete_range`: s dry runem, mezemi a odmítnutím součtových statistik.
3. Přibyl průvodce v UI (options flow) s náhledem a potvrzením.
4. Pak panel v sidebaru s grafem a výběrem úseku myší. Vlastní JS bez build kroku, aby šel nahrát přímo přes HACS (od HA 2026.11 Marketplace).
5. Testy proti SQLite se schématem recorderu a test panelu v headless prohlížeči.
6. Review s modelem Fable se nespustilo kvůli chybějícím kreditům.
7. Review s Fable 5.1 (2026-12-05): akce `delete_range` nově jen pro administrátory, odmítnutí `nan`/`inf` a obrácených mezí
   (i v průvodci a panelu), timeout už nemůže skončit pozdějším commitem. Verze 0.3.1.
8. Záloha smazaných dat a obnova (2026-12-05, verze 0.4.0): každé smazání nejdřív uloží mazané řádky do souboru,
   obnova v panelu a akcí `restore_backup`, retence 30 dní.
9. Panel bez položky v postranním menu (2026-12-05, verze 0.4.1): nástroj je pro občasné použití, otevírá se
   odkazem z průvodce nebo adresou `/stats-cleaner`. Ve skutečném HA ověřit, že se v menu opravdu neukáže.
10. Průvodce mazáním odstraněn (2026-12-05, verze 0.5.0): panel s grafem ho plně nahradil. Tlačítko *Konfigurovat*
    jen odkazuje na panel. Ve skutečném HA ověřit, že se odkaz v okně zobrazí a funguje.
