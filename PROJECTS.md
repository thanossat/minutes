# Projects του dashboard — δομή και αφαίρεση

Κάθε project έχει τα δικά του αρχεία και κανένα project δεν διαβάζει αρχεία άλλου.
Το μόνο κοινό σημείο είναι η λίστα στο `nav.js` (μία γραμμή ανά project).

| Project | Αρχεία στο repo | Στον Pi | Ώρα |
|---|---|---|---|
| Minutes / Market Lab | `index.html`, `market-lab.html`, `market-data.json`, `minutes-context-data.json` | pipeline στο `~/minutes/` | 07:00 |
| Middle + Χ | `middle-x.html`, `middle-x-data.json`, `middle-x-results.json` | δικά του scripts | 01:30, 06:00, 15:20, 18:15 |
| Φαβορί O0.5 | `fav-o05.html`, `fav-o05-data.json` | μαζί με το Middle + Χ | ίδιες |
| Stake | **όλα μέσα στο `stake/`** (σελίδα `stake/index.html`, δεδομένα `stake/data.json`, κώδικας) | `~/stake.env`, `~/stake_data/`, 1 γραμμή crontab | 06:30 |

Κοινό: `nav.js` (λίστα projects για την μπάρα). Αν λείπει ή σπάσει, οι σελίδες δουλεύουν κανονικά·
απλώς η μπάρα δείχνει μόνο τα στατικά links της κάθε σελίδας.

## Αφαίρεση Stake
1. Pi: σβήσε τη γραμμή `stake_daily.sh` από το `crontab -e`.
2. Repo: `git rm -r stake/` και σβήσε τη γραμμή `{ href: "stake/", ... }` στο `nav.js`. Commit, push.
3. Pi (προαιρετικά): `rm -r ~/stake_data ~/stake.env`.

Τίποτα άλλο δεν αλλάζει: τα αρχεία των άλλων projects δεν αναφέρουν το `stake/`.
(Αν έχει μπει η γραμμή `<script src="nav.js"></script>` στις άλλες σελίδες, μπορεί να μείνει.)

## Αφαίρεση Middle + Χ ή Φαβορί O0.5
1. Pi: σταμάτησε το αντίστοιχο cron.
2. Repo: σβήσε τα αρχεία του από τον πίνακα + τη γραμμή του στο `nav.js`.
3. Αν η άλλη σελίδα του ζευγαριού έχει στατικό link προς αυτό, σβήσε το και στο αντίγραφο του Pi
   (ο Pi ανεβάζει τις σελίδες αυτές από δικά του αντίγραφα και θα ξανάγραφε την αλλαγή).

## Κανόνες για νέα projects
- Νέο project = νέος φάκελος (π.χ. `nextproj/index.html`, `nextproj/data.json`) + μία γραμμή στο `nav.js`.
- Το script του κάνει commit **μόνο** τα δικά του αρχεία (`git commit -- <φάκελος>/...`) και περιμένει
  να μην τρέχει άλλη git εντολή στο ίδιο clone (βλ. `stake/stake_daily.sh`).
