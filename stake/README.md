# Stake low-odds scanner (tab «Stake» του dashboard)

Βρίσκει επιλογές με απόδοση 1.01–1.05 (ρυθμιζόμενο εύρος) σε όλα τα αθλήματα της Stake
και τις ταξινομεί κατά **κόστος όγκου**: πόσο αναμένεται να «κοστίσει» κάθε 1.000 μονάδες
VIP wager (τα αθλητικά μετράνε 3x). Διαβάζει μόνο δημόσιες αποδόσεις: δεν κάνει login
και δεν ποντάρει.

## Εγκατάσταση στο Pi
```bash
mkdir -p ~/stake_scanner && cd ~/stake_scanner   # αντέγραψε εδώ τα αρχεία
python3 -m pip install requests                  # υπάρχει ήδη από τα άλλα projects
python3 stake_lowodds_scan.py --mock tests/mock_tournament.json   # offline δοκιμή
python3 stake_lowodds_scan.py --sports tennis --max-tournaments 5  # πρώτη πραγματική δοκιμή
```
Το VPN πρέπει να είναι ενεργό. Αν τρέχει ως SOCKS proxy και όχι σε επίπεδο συστήματος,
δώσε `--proxy socks5h://127.0.0.1:PORT` (θέλει `pip install requests[socks]`).
Αν το Cloudflare ζητήσει cookie, δώσε `--cookie "cf_clearance=..."` (από το cookie_refresh.py).

## Βασικές επιλογές
| flag | default | τι κάνει |
|---|---|---|
| `--sports` | όλα | π.χ. `tennis basketball soccer ice-hockey` |
| `--min-odds / --max-odds` | 1.01 / 1.05 | εύρος απόδοσης |
| `--max-margin` | — | μόνο αγορές με περιθώριο ≤ X% |
| `--live-only` | off | μόνο αγώνες σε εξέλιξη |
| `--groups` | main | ομάδες αγορών του site |
| `--max-tournaments` | 60 | ανά άθλημα (περιορίζει τις κλήσεις) |

## Στήλες εξόδου
- `cost_pct`: αναμενόμενο κόστος % ανά πόνταρισμα = 1 − p·odds. Το p είναι το πεδίο
  `probabilities` της Stake όταν υπάρχει, αλλιώς πιθανότητα μετά από αφαίρεση περιθωρίου (μέθοδος power).
- `cost_per_1k_vip`: αναμενόμενο κόστος για 1.000 VIP wager (= 333 πραγματικός τζίρος).
- `wins_to_cover_loss`: πόσες νίκες σβήνει μία ήττα (1.01 → 100, 1.02 → 50).
- `breakeven_p`: η πιθανότητα που χρειάζεται για να μη χάνεις.

## Paper καταγραφή & settlement (`stake_paper.py`)
```bash
python3 stake_paper.py record --sports tennis basketball --max-odds 1.03   # σκανάρει + γράφει στη SQLite
python3 stake_paper.py settle                                             # κλείνει όσα τελείωσαν
python3 stake_paper.py report --by sport band                             # hit% vs need% ανά άθλημα/ζώνη
python3 stake_paper.py report --by market --min-n 20
```
- Κάθε (αγώνας, αγορά, επιλογή) καταγράφεται **μία φορά**, με την πρώτη απόδοση που είδαμε.
  Paper πόνταρισμα: 1 μονάδα.
- Το settlement ζητά τον αγώνα από το API (`slugFixture`) και κλείνει αυτόματα μόνο απλές
  αγορές πλήρους αγώνα: νικητής/1X2/moneyline, DNB, double chance, over/under συνόλου.
  Οτιδήποτε άλλο (ημίχρονα, σετ, παίκτες, ακυρωμένοι αγώνες) → `review` για χειροκίνητο έλεγχο.
- Το κρίσιμο μέτρο στο report: **hit% πρέπει να είναι πάνω από need%**. Αν είναι κάτω, ο όγκος
  από αυτό το άθλημα/ζώνη κοστίζει περισσότερο από όσο δείχνει η αγορά.
- Βάση: `stake_paper.db` (ή env `STAKE_PAPER_DB`).

## Dashboard (tab «Stake»)
Όλα τα αρχεία της Stake είναι μέσα σε αυτόν τον φάκελο: η σελίδα `stake/index.html` διαβάζει το
`stake/data.json`, που το παράγει το `stake_export.py`. Το κουμπί στην μπάρα έρχεται από το `../nav.js`.
Για αφαίρεση χωρίς να πειραχτεί κάτι άλλο, βλ. `../PROJECTS.md`.

## Πρόγραμμα (Pi): μία φορά στις 06:30
Μισή ώρα μετά τη σάρωση των 06:00 του Middle + Χ. Δεδομένα έτοιμα πριν τις 08:00.
`stake_daily.sh`: settlement χθεσινών → σάρωση → `stake/data.json` → commit μόνο αυτού → push.
Πριν από κάθε git εντολή περιμένει (έως 45') να τελειώσει η άλλη σάρωση στο ίδιο clone.

```
# ~/stake.env
SITE_REPO=/home/thanos/<clone του thanossat/minutes που κάνει push ο Pi>
# STAKE_PROXY=socks5h://127.0.0.1:1080   # μόνο αν το VPN είναι SOCKS
```
```
30 6 * * * /home/thanos/<clone>/stake/stake_daily.sh >> /home/thanos/stake_data/stake.log 2>&1
```
Η βάση SQLite μένει εκτός repo (`~/stake_data/stake_paper.db`), ώστε να ανεβαίνει μόνο το JSON.

## Τεστ
```bash
python3 tests/test_paper.py
python3 stake_lowodds_scan.py --mock tests/mock_tournament.json
```

## Ανοιχτά σημεία
- Ελέγχθηκε μόνο offline: συντακτικό των queries και parsing με mock δεδομένα. Από τον
  cloud server η Stake μπλοκάρει την IP, άρα η πρώτη πραγματική εκτέλεση γίνεται στο Pi.
- Η μορφή του `fixture_url` είναι εκτίμηση.
- Το πεδίο `probabilities` δεν είναι τεκμηριωμένο: να συγκριθεί με το `fair_p` στα πρώτα δεδομένα.
- Οι τιμές `status`/`matchStatus` για τελειωμένο ή ακυρωμένο αγώνα είναι εκτίμηση
  (`ended`, `closed`, `cancelled` κ.λπ.). Μετά τα πρώτα settlement πρέπει να ελεγχθούν οι πραγματικές τιμές.
- Τένις: το `homeScore/awayScore` αναμένεται να είναι σετ· αν είναι games, ο νικητής βγαίνει
  ακόμα σωστά, αλλά τα totals όχι.
- Προαιρετικά αργότερα: συγχρονισμός στο Supabase/dashboard όπως στο Minutes, και Telegram ειδοποίηση.
