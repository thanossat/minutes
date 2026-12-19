#!/usr/bin/env bash
# stake_daily.sh — ημερήσια ροή Stake για το dashboard (Pi), μία φορά στις 06:30:
#   settlement προηγούμενων → σάρωση → stake/data.json → commit ΜΟΝΟ αυτού του αρχείου → push
#
# Ασφάλεια απέναντι στα άλλα projects του ίδιου repo:
#   - γράφει και κάνει commit μόνο το stake/data.json (pathspec commit)
#   - πριν από κάθε git εντολή περιμένει να μην τρέχει άλλη git εντολή (index.lock) και να μην
#     υπάρχουν αλλαγές άλλων projects που δεν έχουν γίνει commit ακόμα (= η άλλη σάρωση τρέχει)
#   - αν η αναμονή ξεπεράσει το STAKE_GIT_WAIT_MIN, δεν κάνει push σήμερα (κανένα ρίσκο για τα άλλα)
#
# Ρυθμίσεις μέσω env (ή ~/stake.env):
#   SITE_REPO       clone του thanossat/minutes που κάνει push ο Pi (υποχρεωτικό)
#   STAKE_PAPER_DB  default: $HOME/stake_data/stake_paper.db (εκτός repo)
#   STAKE_PROXY     προαιρετικό, αν το VPN είναι SOCKS proxy
#   STAKE_SPORTS    προαιρετικό, π.χ. "tennis basketball soccer" (default: όλα)
#   STAKE_MAX_ODDS  default 1.05
#   STAKE_MAX_TOURNAMENTS  default 40
#   STAKE_GIT_WAIT_MIN     default 45
set -euo pipefail
export LC_ALL=C.UTF-8 LANG=C.UTF-8

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
[ -f "$HOME/stake.env" ] && . "$HOME/stake.env"

: "${SITE_REPO:?όρισε SITE_REPO (clone του thanossat/minutes)}"
export STAKE_PAPER_DB="${STAKE_PAPER_DB:-$HOME/stake_data/stake_paper.db}"
mkdir -p "$(dirname "$STAKE_PAPER_DB")"
MAX_ODDS="${STAKE_MAX_ODDS:-1.05}"
MAX_T="${STAKE_MAX_TOURNAMENTS:-40}"
WAIT_MIN="${STAKE_GIT_WAIT_MIN:-45}"
OUT_REL="stake/data.json"
SPORTS_ARG=()
[ -n "${STAKE_SPORTS:-}" ] && SPORTS_ARG=(--sports $STAKE_SPORTS)

log() { echo "[$(date '+%F %T')] $*"; }

# true όταν το repo είναι «ήσυχο»: καμία git εντολή σε εξέλιξη και καμία εκκρεμής αλλαγή εκτός της δικής μας
repo_idle() {
  [ ! -e "$SITE_REPO/.git/index.lock" ] || return 1
  local other
  other="$(git -C "$SITE_REPO" status --porcelain --untracked-files=no | grep -v " $OUT_REL\$" || true)"
  [ -z "$other" ]
}

wait_idle() {
  local deadline=$(( $(date +%s) + WAIT_MIN * 60 ))
  until repo_idle; do
    if [ "$(date +%s)" -ge "$deadline" ]; then return 1; fi
    sleep 30
  done
}

cd "$HERE"
log "stake start"

python3 stake_paper.py settle --min-age-hours 3 || log "settle απέτυχε (συνεχίζω)"
python3 stake_paper.py record "${SPORTS_ARG[@]}" --max-odds "$MAX_ODDS" --max-tournaments "$MAX_T" \
  || log "record απέτυχε (συνεχίζω με export)"

if ! wait_idle; then
  log "το repo δεν ησύχασε σε ${WAIT_MIN}' (τρέχει άλλη σάρωση;) — χωρίς push σήμερα"
  exit 0
fi

# export στη μνήμη πρώτα, μετά ενημέρωση του repo και αντιγραφή
TMP_OUT="$(dirname "$STAKE_PAPER_DB")/data.json"
python3 stake_export.py --db "$STAKE_PAPER_DB" --out "$TMP_OUT" --max-odds "$MAX_ODDS"

cd "$SITE_REPO"
git pull --rebase -q || { log "git pull απέτυχε — χωρίς push σήμερα"; exit 0; }
mkdir -p stake
cp "$TMP_OUT" "$OUT_REL"
git add -- "$OUT_REL"
if git diff --cached --quiet -- "$OUT_REL"; then
  log "καμία αλλαγή στο $OUT_REL"
else
  git commit -q -m "Stake low-odds $(date +%F' '%H:%M)" -- "$OUT_REL"
  for i in 1 2 3; do
    git push -q && break
    log "push retry $i"; sleep $((i * 5))
    wait_idle && git pull --rebase -q || true
  done
fi
log "stake done"
