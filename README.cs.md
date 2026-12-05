# Stats Cleaner pro Home Assistant

[English](README.md) | **Česky**

![Panel Stats Cleaner](https://raw.githubusercontent.com/mclei/ha-stats-cleaner/main/docs/panel-nahled.png)

Custom integrace, která přidá akci **`stats_cleaner.delete_range`** pro mazání historie a statistik
(krátkodobých i dlouhodobých) za časový úsek. Hodí se, když čidlo nějakou dobu měřilo nesmysly
(teplota, vítr, vlhkost…) a vadné hodnoty kazí grafy a min/max.

Mazání běží jako úloha přímo ve vlákně recorderu (stejně jako vestavěný purge), takže není potřeba
zastavovat HA a funguje se SQLite, PostgreSQL i MariaDB.

Před každým smazáním se mazané řádky uloží do zálohy, ze které je jde v panelu nebo akcí
`stats_cleaner.restore_backup` vrátit zpět. Zálohy se drží 30 dní.

> ⚠️ Pořád jde o přímý zásah do databáze. Před prvním použitím si udělej zálohu databáze a vždy začni s `dry_run: true`.

## Instalace

[![Otevřít v Home Assistantu](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/marketplace_repository/?owner=mclei&repository=ha-stats-cleaner&category=integration)

- **Marketplace (HA 2026.11 a novější):** Klikni na tlačítko výše, nebo v *Nastavení → Marketplace* přidej
  vlastní repozitář `https://github.com/mclei/ha-stats-cleaner` (typ *Integration*). Nainstaluj a restartuj HA.
- **HACS (HA 2026.10 a starší):** Přidej repozitář jako *Custom repository* (typ *Integration*), nainstaluj a restartuj HA.
- **Ručně:** Zkopíruj `custom_components/stats_cleaner` do `config/custom_components/` a restartuj HA.

Potom jdi do *Nastavení → Zařízení a služby → Přidat integraci → Stats Cleaner*.

## Panel s grafem

Panel s grafem je pro občasné použití, proto nemá položku v postranním menu. Otevřeš ho:

- z průvodce: *Nastavení → Zařízení a služby → Stats Cleaner → Konfigurovat* → odkaz *panel s grafem*,
- přímo na adrese `/stats-cleaner`, např. `http://homeassistant.local:8123/stats-cleaner`,
- nebo si dej na dashboard tlačítko s akcí *Navigovat* na `/stats-cleaner`.

Otevřít ho můžou jen administrátoři.

1. Vyber **senzor** (našeptávač podle názvu nebo `entity_id`) a období. Rychlé volby jsou 24 h, 7 dní, 30 dní a 1 rok.
2. Graf ukazuje průměr, pásmo min–max ze statistik a za posledních ≤ 31 dní i surovou **historii stavů**.
   Rozlišení se volí samo (5 min, 1 h, 1 den). Najetím myší zobrazíš hodnoty.
3. **Tažením myší** v grafu vyber úsek ke smazání. Dvojklik výběr zruší, *Přiblížit na výběr* ho zvětší.
   Úsek můžeš upravit i ručně v polích *Smazat od/do*.
4. Volitelně zadej **meze** *Smazat hodnoty pod/nad*. V grafu se objeví jako čárkované čáry a hodnoty,
   které se smažou, budou označené červeně. Bez mezí se smaže celý vybraný úsek.
5. **Náhled** spočítá řádky ke smazání. **Smazat…** se ještě zeptá na potvrzení, pak data smaže a graf se znovu načte.
6. Karta **Zálohy smazaných dat** ukazuje zálohy. *Náhled obnovy* spočítá, co by se vrátilo,
   *Obnovit…* data po potvrzení vrátí.

Součtové statistiky (energie, měřáky) panel mazat nedovolí.

## Průvodce v nastavení

*Nastavení → Zařízení a služby → Stats Cleaner → Konfigurovat* (ozubené kolečko) otevře průvodce bez grafu:

1. **Výběr:** Vybereš senzory, období (Od/Do) a případně meze *Smazat hodnoty nad/pod*. Bez mezí se smaže vše v období.
2. **Náhled:** Pro každý senzor uvidíš počet řádků ke smazání a nejnižší a nejvyšší hodnotu v období,
   takže hned poznáš, kde jsou nesmysly. Když se nic nenajde, zůstaneš v prvním kroku a uvidíš rozsah hodnot,
   podle kterého můžeš meze upravit.
3. **Potvrzení:** Zaškrtneš *Ano, smazat data* a data se smažou. Na konci se zobrazí, kolik řádků se smazalo,
   a název zálohy.

Průvodce nedovolí mazat součtové statistiky (energie, měřáky). To jde jen přes akci s `allow_sum: true`.

## Použití jako akce (automatizace, skripty)

V *Nástroje pro vývojáře → Akce* vyber **Stats Cleaner: Smazat data za časový úsek**.

### Smazat vše za období

```yaml
action: stats_cleaner.delete_range
data:
  entity_id:
    - sensor.venkovni_teplota
    - sensor.rychlost_vetru
  start_time: "2026-11-20 00:00:00"
  end_time: "2026-11-23 00:00:00"
  dry_run: true        # nejdřív jen spočítat, pak přepnout na false
```

### Smazat jen špičky (mimo platný rozsah)

```yaml
action: stats_cleaner.delete_range
data:
  entity_id: sensor.rychlost_vetru
  start_time: "2026-01-01 00:00:00"
  end_time: "2026-12-05 00:00:00"
  delete_above: 60     # m/s
  delete_below: 0
```

S volbou *Vrátit odpověď* (`response_variable`) dostaneš počty smazaných, resp. nalezených řádků:

```yaml
dry_run: true
results:
  sensor.rychlost_vetru:
    statistics: 3
    statistics_short_term: 0
    states: 0
```

### Záloha a obnova

Každé ostré smazání nejdřív uloží všechny mazané řádky do `config/stats_cleaner_backups/` a název souboru
vrátí v odpovědi (`backup`). Smazání proběhne, jen když se záloha podaří zapsat. Zálohy starší než 30 dní
se mažou automaticky. Jsou ve složce config, takže se dostanou i do běžných záloh HA.

Obnovit je jde v panelu (karta *Zálohy smazaných dat*) nebo akcí:

```yaml
action: stats_cleaner.restore_backup
data:
  backup: 20261205-171500_sensor.rychlost_vetru.jsonl.gz
  dry_run: true        # nejdřív jen spočítat
```

Obnova vloží jen to, co v databázi chybí. Pokud HA mezitím danou hodinu přepočítal nebo stav už existuje,
řádek se přeskočí a započítá do `conflicts`. Dvojí obnova tedy nic nezdvojí.

## Parametry

Akci smí volat jen administrátor. Automatizace a skripty spuštěné samotným HA ji volat můžou, ostatní uživatelé dostanou chybu oprávnění.

| Parametr | Výchozí | Popis |
|---|---|---|
| `entity_id` | – | Jedna nebo víc entit. |
| `statistic_id` | – | Externí statistiky bez entity (`sensor:xyz`). Vyplň aspoň jedno z `entity_id` a `statistic_id`. |
| `start_time`, `end_time` | povinné | Úsek `<od, do)`. Čas bez zóny se bere v časovém pásmu HA. |
| `delete_above`, `delete_below` | – | Smaže jen hodnoty nad, resp. pod mezí. U statistik se porovnává `max`, resp. `min` dané hodiny nebo pětiminutovky. Meze musí být konečná čísla a při zadání obou musí platit `delete_below` < `delete_above`, jinak akce skončí chybou a nic nesmaže. |
| `include_states` | `true` | Smaže i historii stavů (tabulka `states`). |
| `include_statistics` | `true` | Smaže řádky ze `statistics` a `statistics_short_term`. |
| `allow_sum` | `false` | Povolí mazání u statistik `total`/`total_increasing`. Bez toho akce skončí chybou a nic nesmaže. |
| `dry_run` | `false` | Nic nemaže, jen vrátí počty. Zálohu nevytváří. |

## Jak to funguje

- Smaže se každý řádek statistik, jehož období do úseku zasahuje. Pokud úsek začíná v 10:30, smaže se i hodina 10:00–11:00,
  protože vadná hodnota by zkreslila její průměr i min/max. V grafu pak v tom místě bude mezera.
- U historie stavů se mažou jen číselné hodnoty, pokud je zadaná mez. `unknown` a `unavailable` se tedy nechají.
- Před smazáním stavů se zruší odkazy `old_state_id` na ně a recorder se o smazaných řádcích dozví,
  aby na ně nenavázal další záznam (stejně to dělá vestavěný purge).
- Statistiky se znovu nepočítají, takže smazané hodiny zůstanou prázdné. Pokud je chceš doplnit opravenými hodnotami,
  použij import statistik (např. integraci *homeassistant-statistics* z Marketplace).

## Do budoucna

Nesmyslné hodnoty je lepší odfiltrovat ještě předtím, než se zapíšou do statistik. Postaví se nad čidlem
[filter senzor](https://www.home-assistant.io/integrations/filter/) (`outlier` nebo `range`) a statistiky se
pak sbírají jen z něj.

## Testy

```bash
python3 -m pytest -q                              # mazání proti SQLite se schématem recorderu
python3 tests/ui/run_panel_demo.py                # panel v headless Chromiu (vyžaduje Playwright)
```

Testy pouštějí skutečný `cleaner.py` proti skutečné SQLite databázi se schématem tabulek recorderu
(`statistics`, `statistics_short_term`, `statistics_meta`, `states`, `states_meta`, `state_attributes`,
cizí klíče zapnuté).
Home Assistant ani SQLAlchemy nepotřebují: `tests/ha_stubs.py` obsahuje malou náhradní vrstvu,
která skládá stejné SQL dotazy. Každý test porovná celou databázi před a po a ověří, že zmizely
přesně ty řádky, které měly, a nic jiného se nezměnilo.

Zadání, sémantika mazání, stav ověření a otevřené úkoly: [docs/ZADANI.md](docs/ZADANI.md).

## Licence

[MIT](LICENSE)
