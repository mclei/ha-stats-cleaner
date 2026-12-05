# Stats Cleaner – kontext pro Claude

Custom integrace pro Home Assistant (doména `stats_cleaner`). Maže historii stavů a krátkodobé i dlouhodobé
statistiky vybraného senzoru za časový úsek, volitelně jen hodnoty mimo platný rozsah. UI tvoří panel s grafem
(`/stats-cleaner`, bez položky v postranním menu, odkaz z tlačítka Konfigurovat u integrace), k tomu akce `stats_cleaner.delete_range`. Smazané řádky se před commitem
uloží do zálohy (30 dní), obnova v panelu nebo akcí `stats_cleaner.restore_backup`.

**Celé zadání, závazná sémantika mazání, stav ověření a otevřené úkoly jsou v [docs/ZADANI.md](docs/ZADANI.md).
Přečti si ho před jakoukoli změnou.**

## Komunikace
- S uživatelem česky. Texty v UI česky i anglicky (`translations/cs.json`, `translations/en.json`, slovník `TEXTS` v JS).
- Kód, komentáře a commity anglicky.
- Dokumentace pro uživatele: `README.md` anglicky (zobrazuje ho Marketplace), `README.cs.md` česky. Při změně upravit obě.

## Příkazy
```bash
python3 -m pytest -q                                   # testy mazání (bez HA a SQLAlchemy)
python3 tests/ui/run_panel_demo.py [--chrome PATH]     # test panelu v headless Chromiu (Playwright), screenshoty v tests/ui/out/
python3 tests/ui/docs_screenshots.py [--chrome PATH]   # screenshoty do README (docs/panel-preview.png EN, docs/panel-nahled.png CS)
python3 -m py_compile custom_components/stats_cleaner/*.py
node --check custom_components/stats_cleaner/www/stats-cleaner-panel.js
```

## Nepřekročitelná pravidla
- Mazat **jen** řádky vybraného `metadata_id` v úseku a podle mezí přesně podle docs/ZADANI.md §3. Každá změna SQL
  v `cleaner.py` musí mít test v `tests/test_cleaner.py`, který porovná celou DB před a po (`assert_nothing_else_changed`).
- Mazání musí běžet jako `RecorderTask` ve vlákně recorderu, v jedné transakci. Chyba znamená rollback a nesmaže se nic.
- Před smazáním stavů vynulovat `old_state_id`, který na ně odkazuje, a zavolat `states_manager.evict_purged_state_ids`.
- Ostré smazání nesmí doběhnout bez zálohy: mazané řádky se zapíšou do souboru (`backup.py`) před commitem,
  selhání zápisu = rollback. Záloha musí obsahovat přesně smazané řádky (docs/ZADANI.md §3.1).
- Obnova vkládá jen chybějící řádky, nic nepřepisuje a nemaže. Každá změna obnovy musí mít test, který porovná celou DB.
- Součtové statistiky (`has_sum`) se odmítnou bez `allow_sum`. Panel `allow_sum` nenabízí.
- Panel, WS příkazy ani akce (`delete_range`, `restore_backup`) nesmí být dostupné ne-administrátorům.
- Panel zůstává čistý JS bez build kroku a bez externích závislostí, aby šel instalovat přes Marketplace (dříve HACS) tak, jak je.
- Při změně verze aktualizovat `manifest.json` `version` a `VERSION` v `panel.py` (cache-busting URL panelu).
- Novou verzi vybrat podle tagů na GitHubu (`git fetch --tags && git tag`), ne jen podle manifestu: tag releasu musí
  být stejný jako `version` v manifestu (vyžaduje to Marketplace).

## Kde co je
- `cleaner.py` – logika mazání a obnovy (jediné místo s SQL).
- `backup.py` – soubory záloh: zápis, čtení, výpis, retence (bez SQL).
- `panel.py` – registrace panelu a WS `stats_cleaner/run`, `stats_cleaner/backups`, `stats_cleaner/backup_data`, `stats_cleaner/restore`.
- `config_flow.py` – config flow; options flow (Konfigurovat) jen odkazuje na panel.
- `__init__.py` – akce `delete_range` a `restore_backup`, denní úklid záloh, napojení setupu.
- `www/stats-cleaner-panel.js` – panel (canvas graf, výběr, meze, náhled, smazání).
- `tests/ha_stubs.py` – náhrada HA a mini SQLAlchemy pro testy. Při použití nového konstruktu SQLAlchemy v `cleaner.py` ho sem doplň.
