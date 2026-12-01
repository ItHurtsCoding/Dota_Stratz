# Математические формулы и алгоритмы Dota 2 Meta Tracker

Этот документ содержит **все точные формулы, веса, пороги и эвристики**, по которым работают аналитические модули приложения (`v1.4.0`).
Каждая формула напрямую соответствует исходному коду в `src/`.

## Содержание
1. [Мета героев: Win Rate, Pick Rate и тренд 3д](#1-мета-героев-win-rate-pick-rate-и-тренд-3д)
2. [Умный позиционный тирлист («Мета и билды»)](#2-умный-позиционный-тирлист-мета-и-билды)
3. [Витрина 7k+ Immortal Meta по 5 позициям («Обзор»)](#3-витрина-7k-immortal-meta-по-5-позициям-обзор)
4. [Draft Simulator 9000: оценка драфта](#4-draft-simulator-9000-оценка-драфта)
5. [Draft Simulator 9000: 5 стадий игры (Laning → End game)](#5-draft-simulator-9000-5-стадий-игры-laning--end-game)
6. [Draft Simulator 9000: генератор случайного драфта](#6-draft-simulator-9000-генератор-случайного-драфта)
7. [Анализатор матчей и ошибок v2 («Матчи» и «Ошибки команды»)](#7-анализатор-матчей-и-ошибок-v2-матчи-и-ошибки-команды)
8. [Предметные билды и порядок прокачки скиллов 1–10](#8-предметные-билды-и-порядок-прокачки-скиллов-110)
9. [KPI-метрики команды («Обзор»)](#9-kpi-метрики-команды-обзор)

---

## 1. Мета героев: Win Rate, Pick Rate и тренд 3д

**Файл:** `src/services/sync_service.py` → `compute_meta_rows(...)`
**Источник данных:** `STRATZ GraphQL` → `heroStats.winDay(take: 7)` (агрегация за последние 7 дней).

Обозначения для героя $h$ в срезе `(game_mode, bracket_id, position_id)`:
- $M_{7d}(h), W_{7d}(h)$ — матчи и победы за 7 дней;
- $M_{3d}(h), W_{3d}(h)$ — матчи и победы за последние 3 дня;
- $M_{old}(h), W_{old}(h)$ — матчи и победы за предыдущие 4 дня (`all_days[:-3]`);
- $N_{\text{total}} = \sum_{h} M_{7d}(h)$ — сумма всех пиков героев в срезе.

### Win Rate (%)
$$\text{WR}(h) = \frac{W_{7d}(h)}{M_{7d}(h)} \cdot 100$$

### Pick Rate (%) с поправкой на число слотов в матче
В общем срезе (`ALL`) в каждом матче участвует 10 героев, а на конкретной позиции (`Carry / Mid / Offlane / Soft Support / Hard Support`) — ровно **2 игрока** этой роли (по одному за Radiant и Dire):

$$s = \begin{cases} 10, & \text{если } \text{position} = \text{ALL} \\ 2, & \text{если } \text{position} \in \{\text{Pos 1} \dots \text{Pos 5}\} \end{cases}$$

$$N_{\text{matches}} = \max\!\left(1,\ \frac{N_{\text{total}}}{s}\right), \qquad \text{PR}(h) = \frac{M_{7d}(h)}{N_{\text{matches}}} \cdot 100$$

### Тренд винрейта за 3 дня ($\Delta \text{WR}$)
$$\Delta \text{WR}(h) = \begin{cases} \frac{W_{3d}(h)}{M_{3d}(h)} \cdot 100 - \frac{W_{old}(h)}{M_{old}(h)} \cdot 100, & M_{3d} > 0 \land M_{old} > 0 \\ 0, & \text{иначе} \end{cases}$$

---

## 2. Умный позиционный тирлист («Мета и билды»)

**Файл:** `src/config.py` → `compute_position_meta_tier(...)`

Алгоритм защищает позиционный тирлист от «случайных» героев с высокой долей побед на микровыборке (например, *Ringmaster на Offlane*).

### Входные доли
- **Доля героя внутри позиции:**
  $$p_{\text{pos}} = \frac{M(h, r)}{\max(1, N_{\text{slice}})} \cdot 100$$
- **Профильность героя (какая доля всех Immortal-игр героя приходится на роль $r$):**
  $$p_{\text{hero\_role}} = \frac{M_{\text{Immortal}}(h, r)}{\sum_{k=1}^{5} M_{\text{Immortal}}(h, k)} \cdot 100$$

### Шаг 1. Отсечение непрофильных героев (Off-Role Filter)
Если выбрана конкретная позиция $r \ne \text{ALL}$, герой считается **непрофильным**, лишается иконки тира (`tier = ""`) и опускается в самый низ списка (`sort_score = -1000 + 0.1 \cdot p_{\text{hero\_role}} + p_{\text{pos}}`), если выполнено **любое** из условий:
1. $N_{\text{slice}} \ge 10\,000 \;\land\; \bigl(p_{\text{pos}} < 0.45\% \;\lor\; M(h, r) < 120\bigr)$, или
2. $p_{\text{hero\_role}} < 5.0\%$.

### Шаг 2. Байесовское сглаживание Win Rate (Empirical Bayes Shrinkage)
Стягивает винрейт малопопулярных героев к априорному среднему $50\%$:

$$m_0 = \begin{cases} \max(350,\ 0.004 \cdot N_{\text{slice}}), & N_{\text{slice}} \ge 10\,000 \\ 100, & \text{иначе} \end{cases}$$

$$\text{WR}_{\text{smooth}} = \frac{W + 0.5 \cdot m_0}{M + m_0} \cdot 100$$

### Шаг 3. Интегральный балл `score` $\in [10, 100]$
$$\text{score} = \text{clip}_{[10, 100]}\!\Bigl(44 + T_{\text{WR}} + T_{\text{share}} + T_{\Delta} + T_{\text{affinity}} + P_{\text{niche}}\Bigr)$$

Где слагаемые равны:
- $T_{\text{WR}} = (\text{WR}_{\text{smooth}} - 50.0) \cdot 5.0$
- $T_{\text{share}} = \begin{cases} \min(24.0,\ p_{\text{pos}} \cdot 3.6), & r \ne \text{ALL} \\ \min(22.0,\ p_{\text{pos}} \cdot 9.0), & r = \text{ALL} \end{cases}$
- $T_{\Delta} = \text{clip}_{[-4.0,\ 5.0]}(\Delta \text{WR} \cdot 1.4)$
- $T_{\text{affinity}}$ (только для $r \ne \text{ALL}$):
  $$T_{\text{affinity}} = \begin{cases} +3.0, & p_{\text{hero\_role}} \ge 30\% \\ -6.0, & p_{\text{hero\_role}} < 12\% \\ 0.0, & \text{иначе} \end{cases}$$
- $P_{\text{niche}}$: $-8.0$ при $r \ne \text{ALL}, N_{\text{slice}} \ge 10\,000, p_{\text{pos}} < 1.0\%$; либо $-6.0$ при $r = \text{ALL}, N_{\text{slice}} \ge 50\,000, p_{\text{pos}} < 0.25\%$.

### Шаг 4. Пороги тиров и сортировка
| Тир | Условие `score` | Ключ сортировки `sort_score` |
| :-: | :-: | :-: |
| **S** | $\ge 82.0$ | $5000 + \text{score}$ |
| **A** | $68.0 \dots 81.99$ | $4000 + \text{score}$ |
| **B** | $54.0 \dots 67.99$ | $3000 + \text{score}$ |
| **C** | $40.0 \dots 53.99$ | $2000 + \text{score}$ |
| **D** | $< 40.0$ | $1000 + \text{score}$ |
| **—** (непрофильный) | Off-Role | $-1000 + 0.1 \cdot p_{\text{hero\_role}} + p_{\text{pos}}$ |

---

## 3. Витрина 7k+ Immortal Meta по 5 позициям («Обзор»)

**Файл:** `src/services/sync_service.py` → `compute_role_meta_entries(...)`
**Источник данных:** `STRATZ GraphQL` → `heroStats.winWeek(take: 1, bracketIds: [IMMORTAL], positionIds: [POSITION_k])` (все 127 × 5 = 635 записей сохраняются в `overview_role_meta`).

Для героя $h$ на позиции $r$ с числом матчей $M$, побед $W$ и суммарными пиками позиции $N_r = \sum_h M(h, r)$:

1. **Байесовский WR** (приор $m_0 = 1200$ при $N_r \ge 50\,000$, иначе $m_0 = 120$):
   $$\text{WR}_{\text{smooth}} = \frac{W + 0.5 \cdot m_0}{M + m_0} \cdot 100$$
2. **Доля пиков позиции:** $q = \frac{M}{N_r}$.
3. **Итоговый рейтинг `rating` $\in [15, 100]$** (в стиле Dota2ProTracker):
   $$\text{rating} = \text{clip}_{[15, 100]}\!\Bigl(\text{round}\bigl(42 + 4.8(\text{WR}_{\text{smooth}} - 50) + \min(28,\ 340q) + \min(14,\ \max(0,\ (\log_{10}(\max(10, M)) - 2)\cdot 5.2)) + P_{\text{niche}}\bigr)\Bigr)$$
   где штраф за чизовых/нишевых героев при $N_r \ge 50\,000$:
   $$P_{\text{niche}} = \begin{cases} -16, & q < 0.015 \\ -7, & 0.015 \le q < 0.025 \\ 0, & q \ge 0.025 \end{cases}$$
4. **Тиры витрины:** `S` ($\ge 84$), `A` ($70\dots 83$), `B` ($56\dots 69$), `C` ($42\dots 55$), `D` ($< 42$).

---

## 4. Draft Simulator 9000: оценка драфта

**Файл:** `src/services/draft_analyzer.py` → `evaluate_team_draft(...)`

Итоговый балл драфта строится из 4 независимых компонент + жёсткого штрафа за пики не на свою позицию.

### 4.1. Личный опыт игроков (`players_score`, вес 35%)
Для каждого слота $i \in \{1..5\}$ с личным числом игр $G_i$, винрейтом $\text{WR}_i$ и средним импактом $\text{IMP}_i$ (смягчённая 4-уровневая шкала):

$$P_i = \begin{cases} \text{clip}_{[68, 100]}\!\Bigl(86 + 1.4(\text{WR}_i - 50) + \text{clip}_{[-6, 8]}(0.45 \cdot \text{IMP}_i)\Bigr), & G_i \ge 100 \quad (\text{хорошо · зелёный}) \\ \text{clip}_{[60, 88]}\!\Bigl(74 + 1.3(\text{WR}_i - 50) + \text{clip}_{[-6, 7]}(0.40 \cdot \text{IMP}_i)\Bigr), & 75 \le G_i < 100 \quad (\text{окей · оранжевый}) \\ \text{clip}_{[48, 76]}\!\Bigl(62 + 1.2(\text{WR}_i - 50) + \text{clip}_{[-6, 7]}(0.35 \cdot \text{IMP}_i)\Bigr), & 35 \le G_i < 75 \quad (\text{норм · жёлтый}) \\ \text{clip}_{[16, 52]}\!\Bigl(22 + \frac{G_i}{35}\cdot 28 + 0.35(\text{WR}_i - 50)\Bigr), & 1 \le G_i < 35 \quad (\text{плохо · красный}) \\ 14, & G_i = 0 \quad (\text{плохо · красный}) \end{cases}$$

$$\text{players\_score} = \text{round}\!\left(\frac{1}{k}\sum_{i=1}^{k} P_i\right)$$

### 4.2. Соответствие позициям 1–5 (`role_fit_score`, вес 25%)
По данным `overview_role_meta` (Immortal) вычисляется доля игр героя на выбранной позиции:
$$p_{\text{role}}(i) = \frac{M_{\text{Immortal}}(h_i, r_i)}{\sum_{r=1}^{5} M_{\text{Immortal}}(h_i, r)} \cdot 100$$

Оценка слота $R_i$ (без понятия «флекс-пик» — проверка бинарно строгая):
$$R_i = \begin{cases} 4, & p_{\text{role}}(i) < 3.0\% \quad (\text{Ужасно, } n_{\text{off}}++, n_{\text{ext}}++) \\ 12, & 3.0\% \le p_{\text{role}}(i) < 10.0\% \quad (\text{Плохо, } n_{\text{off}}++) \\ \text{clip}_{[72, 100]}\!\bigl(86 + 1.8(\text{WR}_{\text{role}} - 50)\bigr), & p_{\text{role}}(i) \ge 10.0\% \quad (\text{Профильный}) \end{cases}$$

Среднее по слотам дополнительно штрафуется при наличии хотя бы одного off-role героя:
$$\text{role\_fit\_score} = \max\!\left(10,\ \text{round}\!\left(\frac{1}{k}\sum R_i\right) - \bigl(14 \cdot n_{\text{off}} + 6 \cdot n_{\text{ext}}\bigr)\right)$$

### 4.3. Синергия и баланс 5 героев (`synergy_score`, вес 25%)
Состоит из двух частей: **парные синергии STRATZ** ($62\%$) и **композиция команды** ($38\%$):

1. **Парные синергии (`pair_score`):**
   По всем $\binom{5}{2} = 10$ парам $(h_a, h_b)$ из `heroStats.matchUp.with` ($\ge 50$ матчей) учитывается **только положительная синергия** (антисинергия полностью исключена):
   $$\bar{S}_{+} = \frac{1}{|E|}\sum_{(a,b)\in E} \max(0, S(h_a, h_b)), \qquad \text{pair\_score} = \text{clip}_{[54, 100]}\!\Bigl(56 + 14 \cdot \bar{S}_{+} + 6 \cdot |\{(a,b) : S > 3.5\%\}|\Bigr)$$
   - В плюсы драфта попадают только ярко выраженные связки с синергией **$> 3.5\%$**.
   *(если синергии ещё не загружены — нейтральное базовое значение `54.0`)*.

2. **Баланс композиции (`comp_score`):** стартует с `55.0` и корректируется:
   - Дубликаты героев: $-35.0$
   - Контроль ($n_{\text{ctrl}}$ героев из `CONTROL_HERO_IDS`): $\ge 3 \Rightarrow +14$, $= 2 \Rightarrow +6$, $\le 1 \Rightarrow -16$
   - Фронтлайн ($n_{\text{front}}$ из `FRONTLINE_HERO_IDS`): $\ge 1 \Rightarrow +10$, $= 0 \Rightarrow -14$
   - **3-уровневый Tower Damage** (`src/services/hero_profiles.py` → `get_hero_push_tier`):
     $$T_{\text{push}} = 2 \cdot |\{\text{осадные пушеры}\}| + 1 \cdot |\{\text{хороший Tower Damage, напр. PA}\}|$$
     $$\Delta_{\text{push}} = \begin{cases} +11.0\ \text{(зелёный)}, & T_{\text{push}} \ge 3 \\ +5.0\ \text{(жёлтый)}, & T_{\text{push}} = 2 \\ +2.0\ \text{(жёлтый)}, & T_{\text{push}} = 1 \\ -11.0\ \text{(красный)}, & T_{\text{push}} = 0 \end{cases}$$
   - Тимфайт/сейв ($n_{\text{save}} \ge 2$): $+8.0$
   - Перекос по атрибуту ($\ge 4$ героя одного типа): $-8.0$
   - Ограничение: $\text{comp\_score} = \text{clip}_{[10, 100]}(\text{comp\_score})$.

$$\text{synergy\_score} = \text{round}\bigl(0.62 \cdot \text{pair\_score} + 0.38 \cdot \text{comp\_score}\bigr)$$

### 4.4. Сила в текущей мете (`meta_score`, вес 15%)
Для каждого слота берётся `rating` из Immortal-витрины роли (`overview_role_meta`), либо `15.0`, если герой не на своей роли (`terrible`), либо fallback $\text{clip}_{[15, 95]}(52 + 6.5(\text{WR}_{\text{gen}} - 50))$:
$$\text{meta\_score} = \text{round}\!\left(\frac{1}{k}\sum_{i=1}^{k} M_i\right)$$

### 4.5. Итоговая оценка драфта и жёсткие потолки
$$\text{base\_score} = 0.35 \cdot \text{players\_score} + 0.25 \cdot \text{role\_fit\_score} + 0.25 \cdot \text{synergy\_score} + 0.15 \cdot \text{meta\_score}$$

$$\text{total\_score} = \text{round}\!\Bigl(\text{base\_score} - \bigl(10 \cdot n_{\text{off}} + 5 \cdot n_{\text{ext}}\bigr)\Bigr)$$

**Жёсткие потолки (Caps):**
- $n_{\text{off}} = 1$ и $n_{\text{ext}} = 0$ (доля $3\%\dots 10\%$): $\text{total\_score} \le 57$
- $n_{\text{off}} = 1$ и $n_{\text{ext}} \ge 1$ (доля $< 3\%$): $\text{total\_score} \le 50$
- $n_{\text{off}} \ge 2$: $\text{total\_score} \le 36$
- Есть дубликат героя: $\text{total\_score} \le 32$

**Вердикт:**
- **ХОРОШИЙ ДРАФТ** — `total_score >= 68` **и** $n_{\text{off}} = 0$;
- **НОРМАЛЬНЫЙ ДРАФТ** — `50 <= total_score < 68` (либо `>= 68` невозможен из-за cap при $n_{\text{off}} \ge 1$);
- **ПЛОХОЙ ДРАФТ** — `total_score < 50`.

### 4.6. Оценка «чистого» драфта без учёта личного пула (`pure_draft_score`)
Выводится ненавязчивой плашкой в правом верхнем углу блока объяснения. Исключает `players_score` (`35%`) и перенормирует оставшиеся веса (`0.25 + 0.25 + 0.15 = 0.65`) к `100%` (`38.5%` роли, `38.5%` синергия и баланс, `23.0%` мета), сохраняя те же штрафы и потолки за off-role:

$$\text{pure\_base} = \frac{0.25 \cdot \text{role\_fit\_score} + 0.25 \cdot \text{synergy\_score} + 0.15 \cdot \text{meta\_score}}{0.65}$$

$$\text{pure\_draft\_score} = \text{clip}_{[5, 100]}\!\Bigl(\text{cap}\bigl(\text{round}(\text{pure\_base} - (10 \cdot n_{\text{off}} + 5 \cdot n_{\text{ext}}))\bigr)\Bigr)$$

### 4.7. Потенциал убийства Рошана (`roshan_score`)
В `src/services/hero_profiles.py` каждому герою присвоен уровень `get_hero_roshan_tier(h)` $\in \{3, 2, 1, 0\}$ (`3` — элитные сольники вроде *Ursa, Huskar, TA, Troll, Slardar, Lycan*; `2` — сильный DPS/минус-броня; `1` — вспомогательный урон/бафф; `0` — слабый вклад). Сумма по 5 слотам $R_{\text{pts}} = \sum_{i=1}^{5} t(h_i)$:

$$\text{roshan\_score} = \text{clip}_{[15, 98]}\!\Bigl(20 + 11 \cdot R_{\text{pts}} + 8 \cdot \mathbb{1}_{[\exists\, t=3]} + 6 \cdot \mathbb{1}_{[\text{минус-броня} \land \exists\, t\ge 2]}\Bigr)$$

**Уровни:** `Очень быстрый` ($\ge 78$, зелёный), `Хороший` ($65\dots 77$, зелёный), `Средний` ($48\dots 64$, жёлтый), `Слабый` ($< 48$, красный + жёлтое замечание).

---

## 5. Draft Simulator 9000: 5 стадий игры (Laning → End game)

**Файлы:** `src/services/hero_profiles.py` и `src/services/draft_analyzer.py`

Каждому из 127 героев сопоставлен 5-мерный вектор силы $\mathbf{c}(h) = (c_0, c_1, c_2, c_3, c_4) \in [20, 100]^5$ для стадий:
`0: Laning (0–10м)`, `1: Early game (10–20м)`, `2: Mid game (20–35м)`, `3: Late game (35–50м)`, `4: End game (50м+)`.

### Матрица весов позиций $w_{j, i}$ по стадиям
| Стадия $j$ | Carry (1) | Mid (2) | Offlane (3) | Soft Support (4) | Hard Support (5) |
| :--- | :-: | :-: | :-: | :-: | :-: |
| **Laning** (0–10м) | `0.20` | `0.22` | `0.20` | `0.19` | `0.19` |
| **Early game** (10–20м) | `0.12` | `0.26` | `0.22` | `0.22` | `0.18` |
| **Mid game** (20–35м) | `0.22` | `0.24` | `0.22` | `0.16` | `0.16` |
| **Late game** (35–50м) | `0.32` | `0.25` | `0.18` | `0.13` | `0.12` |
| **End game** (50м+) | `0.36` | `0.26` | `0.16` | `0.11` | `0.11` |

### Расчёт силы стадии $S_j$
Если герой в слоте $i$ выбран **не на свою позицию** (`terrible`), к его силе применяется штраф $d_j = (14, 12, 8, 6, 4)_j$:
$$\tilde{c}_{i, j} = \begin{cases} \max(20,\ c_j(h_i) - d_j), & \text{если слот } i \text{ off-role} \\ c_j(h_i), & \text{иначе} \end{cases}$$

$$S_j = \text{clip}_{[15, 98]}\!\left(\text{round}\!\left(\frac{\sum_i w_{j, i} \cdot \tilde{c}_{i, j}}{\sum_i w_{j, i}}\right)\right)$$

### Классификация стадий
- **Пик силы / Сильно (зелёный):** $S_j \ge 74$ (`Пик силы`, если $S_j = \max_k S_k$ и $S_j \ge 70$).
- **Норм (голубой):** $62 \le S_j < 74$.
- **Проседает (красный):** $S_j < 62$ (при $< 58$ попадает в красные риски, при $58\dots 61$ — в жёлтые замечания).
- **Слабее (жёлтый):** если ни одна стадия не $< 62$, но $\max_k S_k - \min_k S_k \ge 12$, то минимальная стадия помечается жёлтым (`caution`).

---

## 6. Draft Simulator 9000: генератор случайного драфта

**Файл:** `src/services/draft_analyzer.py` → `generate_random_draft(...)`

1. **Строгий позиционный фильтр:** допускаются только герои с долей $p_{\text{role}}(h, r) \ge 10.0\%$ и $M_{\text{Immortal}}(h, r) \ge 20$.
2. **Вес меты героя на роли:**
   $$W_{\text{meta}}(h, r) = \bigl(0.65 \cdot \text{rating} + B_{\text{tier}} + 3 \cdot \max(0, \text{WR} - 47)\bigr) \cdot \mathbb{1}_{[p_{\text{role}} \ge 35\% \ ?\ 1.15 : 1.0]}$$
   где $B_{\text{tier}} \in \{S: 48,\ A: 34,\ B: 19,\ C: 7,\ D: 2\}$.
3. **Вес личного пула игрока:**
   $$W_{\text{pers}}(h) = B_{\text{games}} \cdot M_{\text{WR}}$$
   - $B_{\text{games}}$: `96` ($\ge 150$), `64` ($50\dots 149$), `28` ($20\dots 49$), `12` ($10\dots 19$);
   - $M_{\text{WR}}$: `1.45` ($\ge 56\%$), `1.22` ($52\dots 56\%$), `1.00` ($49\dots 52\%$), `0.62` ($46\dots 49\%$), `0.28` ($< 46\%$).
4. **Итоговые вероятности выбора (Weighted Sampling):**
   - `meta`: Топ-18 героев роли, вероятность $\propto (W_{\text{meta}} / 22)^{2.1}$.
   - `our_best`: Топ-14 личных героев на роли, вероятность $\propto (W_{\text{pers}} / 18)^{1.85}$ (если у игрока 0 игр — авто-фоллбек на `meta`).
   - `best_mixed`: комбинированный скор $(0.65 \cdot W_{\text{pers}} + 0.45 \cdot W_{\text{meta}}) \cdot \mathbb{1}_{[\text{игр}\ge 50 \land \text{tier}\in\{S,A,B\} \ ?\ 1.25 : 1.0]}$, с подмешиванием Топ-6 S/A меты роли (`× 0.55`).
5. **Уникальность и разнообразие:** слоты заполняются от самого узкого пула к самому широкому (чтобы исключить дубли), а герой, выпавший в прошлый раз в этом слоте, получает штраф веса `× 0.12`.

---

## 7. Анализатор матчей и ошибок v2 («Матчи» и «Ошибки команды»)

**Файл:** `src/services/match_analyzer.py` → `analyze_match_detailed(...)`

### 7.1. Оценка 4 стадий матча
Пусть $\text{NW}(t)$ — преимущество нашей команды по нетворсу на минуте $t$:
- $\Delta_{\text{mid}} = \text{NW}(25) - \text{NW}(10)$, $\quad \Delta_{\text{late}} = \text{NW}(T_{\text{end}}) - \text{NW}(25)$.
- **Очки линий** (`lane_score`): сумма по 3 линиям (Top / Mid / Bot): `STOMPED_FOR = +2`, `WIN = +1`, `TIE = 0`, `LOSS = -1`, `STOMPED = -2`.

| Стадия | Хорошо (`good`) | Плохо (`bad`) |
| :--- | :--- | :--- |
| **Драфт** | $\text{draft\_wr} \ge 52.5\%$ | $\text{draft\_wr} < 46.0\%$ |
| **Линии 0–10м** | $\text{lane\_score} \ge 2 \;\lor\; \text{NW}(10) \ge +2200$ | $\text{lane\_score} \le -2 \;\lor\; \text{разгром линии} \;\lor\; \text{NW}(10) \le -2200$ |
| **Мидгейм 10–25м** | $\Delta_{\text{mid}} \ge +2800$ | $\Delta_{\text{mid}} \le -2800$ |
| **Лейт 25м+** | $\Delta_{\text{late}} \ge +3000$ | $\Delta_{\text{late}} \le -3000$ |

### 7.2. Детекция переломной минуты, Throw и Comeback
- **Точка перелома (2-минутный сдвиг):**
  $$t^* = \arg\max_{t \ge 4} \bigl|\text{NW}(t) - \text{NW}(t-2)\bigr| \quad \text{(с учётом знака исхода, порог } \ge 2500\text{ NW)}$$
- **Throw (слив преимущества):** поражение при $\max_t \text{NW}(t) \ge +4500 \;\lor\; \max_t P_{\text{STRATZ}}(t) \ge 68\%$.
  - Если при этом длительность $\ge 30$ мин, командный урон по вышкам $< 9500$ и пик $\ge +5000$ → **«Не дожали / провал на HG»**.
- **Comeback:** победа при $\min_t \text{NW}(t) \le -4500 \;\lor\; \text{lane\_score} \le -2 \;\lor\; \text{draft\_wr} < 44\%$.

### 7.3. Пороги персональных и командных ошибок
- **Участие в драках (KP%):** $\text{KP}_i = \frac{K_i + A_i}{\max(1, K_{\text{team}})} \cdot 100$. Риск при длительности $\ge 20$м и $K_{\text{team}} \ge 12$: Carry $< 35\%$, остальные $< 42\%$.
- **Доля смертей:** $D_i = \frac{\text{Deaths}_i}{\max(1, \text{Deaths}_{\text{team}})} \cdot 100$. Риск: кор $\ge 9$ смертей, саппорт $\ge 12$, либо $\ge 8$ при $D_i \ge 32\%$.
- **Недофарм кора против визави:** $\text{GPM}_i < 0.78 \cdot \text{GPM}_{\text{opp}}$ (при $\text{GPM}_{\text{opp}} > 250$).
- **Просадка импакта:** $\text{IMP}_i \le -15$.
- **Низкий урон по вышкам:** командный $< 9000$ (матч $\ge 28$м, поражение) или у Carry/Mid $< 1200$ (матч $\ge 32$м, поражение).
- **Нет защитного слота (BKB / Linken / Manta / Satanic / Aeon и др.):** кор в поражении $\ge 30$м при $\ge 6$ смертях.
- **Глубокий разбор (`playbackData`):** CS к 10-й минуте ниже ориентира на $>12$ (ориентиры: Carry `54`, Mid `52`, Offlane `44`), либо на Hard Support `< 10` вардов (Obs + Sen) за игру $\ge 25$м.

---

## 8. Предметные билды и порядок прокачки скиллов 1–10

**Файл:** `src/services/sync_service.py` → `compute_hero_item_builds(...)`, `reconstruct_skill_order_1_to_10(...)`

- **Винрейт и средневзвешенная минута покупки предмета $x$:**
  $$\text{WR}(x) = \frac{\sum W(x, t)}{\sum M(x, t)} \cdot 100, \qquad \bar{t}(x) = \frac{\sum t \cdot M(x, t)}{\sum M(x, t)}$$
- **Восстановление порядка скиллов 1–10:** на каждом уровне $L \in \{1..10\}$ из `abilityMinLevel` и `abilityMaxLevel` (STRATZ) выбирается способность с наибольшим числом прокачек, не нарушающая правила Dota 2 (ульта на уровне 6, не более $\lceil L/2 \rceil$ очков в обычную способность, максимум 4 очка в обычную и 1 в ульту до 10-го уровня).

---

## 9. KPI-метрики команды («Обзор»)

**Файлы:** `src/config.py` → `compute_average_team_rank(...)`, `src/ui/pages/overview_page.py`

### Средний рейтинг команды
STRATZ отдаёт ранг в формате `tier * 10 + star` (например, `73` = *Divine 3*, `80` = *Immortal*). Он переводится в линейный индекс медали $s \in [0, 35]$:
$$s(\text{tier}, \text{star}) = \begin{cases} 35, & \text{tier} \ge 8 \\ 5(\text{tier} - 1) + (\text{star} - 1), & 1 \le \text{tier} \le 7 \end{cases}$$

Средний индекс и оценочный MMR по всем $k$ игрокам команды с рангом:
$$\bar{s} = \text{round}\!\left(\frac{1}{k}\sum_{i=1}^{k} s_i\right), \qquad \overline{\text{MMR}} = 10 \cdot \text{round}\!\left(\frac{1}{10k}\sum_{i=1}^{k} \text{MMR}_{\text{table}}[s_i]\right)$$

### MVP последних игр
Из последних 10 матчей 5-стака (если их $\ge 3$, иначе из последних 10 матчей команды) выбирается игрок с максимальным кортежем:
$$\text{MVP} = \arg\max_{p}\ \bigl(\overline{\text{IMP}}_p,\ \text{WR}_p,\ \overline{\text{KP}}_p\bigr)$$

### Форма команды (общий WR)
$$\overline{\text{WR}}_{\text{team}} = \frac{\sum_{i=1}^{5} W_i}{\sum_{i=1}^{5} M_i} \cdot 100$$

---

## Где здесь точки роста для Data Science / ML

### Реализованные Data Science модули (`v1.4.0`)

#### A. Проверка статистических гипотез и FDR («Ошибки команды»)
**Файл:** `src/services/stats_hypothesis.py` → `run_team_hypothesis_tests(...)`
- **Корректная привязка линий Dota 2 (Radiant vs Dire):**
  - **Easy Lane (`Pos 1 + Pos 5`)**: `Bot` за Radiant, `Top` за Dire;
  - **Mid Lane (`Pos 2`)**: `Mid` за обе стороны;
  - **Hard Lane (`Pos 3 + Pos 4`)**: `Top` за Radiant, `Bot` за Dire.
- **Бинарные факторы ($2 \times 2$):** точный двусторонний тест Фишера (`scipy.stats.fisher_exact`) + Effect Size $\Delta \text{WR} = \text{WR}_1 - \text{WR}_0$ + понятная уверенность $(1 - p) \cdot 100\%$.
- **Непрерывные метрики (Победы vs Поражения):** U-тест Манна–Уитни (`scipy.stats.mannwhitneyu`) + Rank-Biserial Correlation:
  $$r_{\text{rb}} = \frac{2 U}{n_1 n_2} - 1 \in [-1, 1]$$
- **Поправка на множественные сравнения (Benjamini–Hochberg FDR):**
  $$q_{(i)} = \min\!\left(1,\ \min_{j \ge i} \frac{m}{j} p_{(j)}\right)$$
  Статус: $q < 0.05$ → **Доказано (FDR)**; $p < 0.05$ → **Сильный сигнал**; $p \ge 0.05$ → **Пока шум**.

#### B. Рекомендательная система пиков — RecSys («Draft Simulator 9000»)
**Файл:** `src/services/draft_recommender.py` → `recommend_picks_for_slot(...)`
- **Empirical Bayes личного скилла** ($m_0 = 15,\ \mu_0 = 0.50$):
  $$\text{WR}_{\text{Bayes}} = \frac{W + m_0 \mu_0}{G + m_0} \cdot 100, \qquad S_{\text{pers}} = \text{clip}_{[15, 100]}\!\Bigl(38 + 4.2(\text{WR}_{\text{Bayes}} - 50) + \min(32,\ 4.4 \log_2(1 + G))\Bigr)$$
- **Гибридная матричная факторизация (Truncated SVD + Cosine Similarity):**
  Строится матрица $X \in \mathbb{R}^{127 \times F}$ из 10 контентных признаков героя + матриц взаимодействий `with` и `vs` STRATZ, центрируется и раскладывается через `numpy.linalg.svd`:
  $$X_{\text{centered}} \approx U_k \Sigma_k V_k^T, \qquad \hat{\mathbf{e}}_h = \frac{(U_k \Sigma_k)_h}{\|(U_k \Sigma_k)_h\|_2}, \qquad \text{sim}(a, b) = \hat{\mathbf{e}}_a \cdot \hat{\mathbf{e}}_b$$
- **Многокритериальное ранжирование** (строго профильные герои с $p_{\text{role}} \ge 10\%$):
  $$\text{RecSys} = 0.32 \cdot S_{\text{pers}} + 0.30 \cdot S_{\text{MatchUp+SVD}} + 0.23 \cdot S_{\text{GapFill}} + 0.15 \cdot S_{\text{Meta}}$$

#### C. ML-предсказание исхода драфта `P(Win)` + SHAP-объяснение («Draft Simulator 9000»)
**Файл:** `src/services/draft_ml_model.py` → `predict_draft_win_probability(...)`
- **Модель:** `scikit-learn` `Pipeline(StandardScaler, LogisticRegression(C=0.5))` по 10 признакам драфта (`personal_skill`, `role_fit`, `ally_synergy`, `enemy_matchup`, `meta_diff`, `laning_diff`, `midgame_diff`, `lategame_diff`, `comp_control`, `objectives_rosh`).
- **Обучение:** гибридная выборка из реальных матчей команды (повышенный вес $w = 3.5$) + 360 калибровочных Immortal-примеров; качество оценивается через 5-fold Stratified Cross-Validation (**ROC-AUC** и **Brier Score**).
- **Точные аддитивные Linear SHAP-значения:**
  $$\phi_j^{\text{logit}} = w_j \cdot z_j, \qquad P(\text{Win}) = \sigma\!\left(\beta_0 + \sum_{j=1}^{10} \phi_j^{\text{logit}}\right), \qquad \Delta P_j = \frac{\phi_j^{\text{logit}}}{\eta - \beta_0} \cdot (P(\text{Win}) - P_{\text{base}}) \cdot 100$$
  Соблюдается точная аддитивность: $P_{\text{base}} + \sum_{j=1}^{10} \Delta P_j = P(\text{Win})$.

### Дальнейшие идеи для ML

| Текущая эвристика | Возможная DS/ML-замена |
| :--- | :--- |
| Порог перелома `2500 NW` за 2 минуты | **Change-Point Detection** (алгоритм PELT / `ruptures`) на временном ряде $\text{NW}(t)$ |
| Ручные пороги ошибок (`GPM < 0.78×opp`, `Deaths >= 9`) | **Isolation Forest** / Z-score внутри кластера `(hero, role, duration)` |
| Ручная таблица `HERO_STAGE_CURVES` | Автоматический расчёт кривых из **WR героев по бакетам длительности матча** (`<25м`, `25–35м`, `35–45м`, `45–55м`, `55м+`) |
