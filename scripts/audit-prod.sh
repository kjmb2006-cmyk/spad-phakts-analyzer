#!/usr/bin/env bash
#
# Audit de la production : vérifie, sans rien modifier, que ce qui est dans
# le dépôt tourne réellement sur le VPS — version déployée, services,
# dépendances, fonctionnalités du Studio et de l'Analyzer, sauvegardes.
# À lancer après chaque ./scripts/deploy-lws.sh.
#
# Usage : ./scripts/audit-prod.sh
set -uo pipefail

SSH_KEY="$HOME/.ssh/spad_lws_vps"
VPS_HOST="root@185.98.137.200"
REPO_DIR="$(cd "$(dirname "$0")/.." && pwd)"
LOCAL_HEAD=$(git -C "$REPO_DIR" rev-parse --short HEAD)
FAIL=0

echo "── Dépôt local ──"
git -C "$REPO_DIR" fetch -q origin main 2>/dev/null
if [ "$(git -C "$REPO_DIR" rev-parse HEAD)" = "$(git -C "$REPO_DIR" rev-parse origin/main)" ]; then
  echo "  ✓ main ($LOCAL_HEAD) est poussé sur GitHub"
else
  echo "  ✗ main ($LOCAL_HEAD) diffère de origin/main : pousser avant de déployer"; FAIL=$((FAIL + 1))
fi

REMOTE_OUT=$(ssh -i "$SSH_KEY" -o BatchMode=yes -o ConnectTimeout=10 "$VPS_HOST" "bash -s -- $LOCAL_HEAD" <<'REMOTE'
REPO=/var/www/spad-analyzer
EXPECTED=$1
ok() { echo "  ✓ $1"; }
ko() { echo "  ✗ $1"; }
check() { if eval "$2" >/dev/null 2>&1; then ok "$1"; else ko "$1"; fi; }
# comme check, mais affiche la sortie de la commande quand elle échoue
check_why() { local out; if out=$(eval "$2" 2>&1); then ok "$1"; else ko "$1"; echo "$out" | tail -${3:-8} | sed 's/^/      ↳ /'; fi; }

echo "── Version déployée ──"
HEAD=$(git -C $REPO rev-parse --short HEAD)
if [ "$HEAD" = "$EXPECTED" ]; then ok "le serveur est sur $HEAD, comme le dépôt"; else ko "le serveur est sur $HEAD, le dépôt sur $EXPECTED : lancer ./scripts/deploy-lws.sh"; fi
DIRTY=$(git -C $REPO status --porcelain --untracked-files=no)
if [ -z "$DIRTY" ]; then ok "aucun fichier de code modifié à la main sur le serveur"; else ko "aucun fichier de code modifié à la main sur le serveur"; echo "$DIRTY" | sed 's/^/      ↳ /'; fi

echo "── Services ──"
for u in spad-analyzer.service phakts-studio.service spad-kobo-refresh.timer spad-backup.timer; do
  check "$u actif" "systemctl is-active --quiet $u"
done
ERRS=$(journalctl -u spad-analyzer -u phakts-studio --since "-60min" -p err --no-pager -q 2>/dev/null | wc -l)
if [ "$ERRS" -eq 0 ]; then ok "aucune erreur dans les journaux depuis 1 h"; else ko "$ERRS ligne(s) d'erreur dans les journaux depuis 1 h (journalctl -u spad-analyzer -u phakts-studio -p err)"; fi

echo "── Dépendances ──"
cd $REPO
for p in multer:2 express:4.22 mammoth:1.13; do
  name=${p%%:*}; want=${p#*:}
  have=$(node -p "require('$name/package.json').version" 2>/dev/null)
  if [[ "$have" == "$want"* ]]; then ok "$name $have"; else ko "$name $have (attendu $want.x)"; fi
done
check_why "exceljs : correction minimatch en place, lecture/écriture Excel et zip fonctionnels" "node scripts/check-dependencies.js"
echo "      ↳ node $(node -v) · npm $(npm -v) · minimatch installés : $(npm ls minimatch --omit=dev --all 2>/dev/null | grep -o 'minimatch@[0-9.]*' | sort -u | tr '\n' ' ')"
check_why "npm audit (production) : aucune vulnérabilité connue" "timeout 120 npm audit --omit=dev" 14
check "pyreadstat installé (exports SPSS/Stata)" "analyzer/venv/bin/python3 -c 'import pyreadstat'"
WZ=$(analyzer/venv/bin/python3 -c 'from importlib.metadata import version; print(version("werkzeug"))' 2>/dev/null)
[ "$WZ" = "3.1.9" ] && ok "Werkzeug $WZ" || ko "Werkzeug $WZ (attendu 3.1.9)"

echo "── Sécurité ──"
for f in /etc/spad-analyzer.env /etc/phakts-studio.env; do
  check "$f lisible par root seul" "[ \"\$(stat -c %a $f)\" = 600 ]"
done
for k in SECRET_KEY ANALYZER_PASSWORD_ADMIN; do
  check "$k défini pour l'Analyzer" "grep -qE '^$k=.+' /etc/spad-analyzer.env"
done
check "sauvegardes lisibles par root seul" "[ -z \"\$(find /var/backups/spad -name 'spad-*.tar.gz' -perm /077)\" ]"

echo "── PHAKTS Studio ──"
TOKEN=$(grep -E '^API_TOKEN=' /etc/phakts-studio.env 2>/dev/null | cut -d= -f2- | tr -d "\"'")
AUTH=(-H "Authorization: Bearer $TOKEN")
S=http://127.0.0.1:8010
check "page servie = page du dépôt" "curl -sf '$S/PHAKTS%C2%B7STUDIO.html' | cmp -s - '$REPO/public/PHAKTS·STUDIO.html'"
check "noyau phakts-core.js servi = dépôt" "curl -sf $S/phakts-core.js | cmp -s - $REPO/public/phakts-core.js"
check "service worker à jour (les navigateurs rechargeront la page)" "curl -sf $S/service-worker.js | cmp -s - $REPO/public/service-worker.js"
check "Correction DPF : moteur phakts-audit.js servi = dépôt" "curl -sf $S/phakts-audit.js | cmp -s - $REPO/public/phakts-audit.js"
check "Correction DPF : registre des variables du DPF servi = dépôt" "curl -sf $S/dpf-registry.js | cmp -s - $REPO/public/dpf-registry.js"
check "Correction DPF : onglet présent dans la page" "curl -sf '$S/PHAKTS%C2%B7STUDIO.html' | grep -q 'panelCorrection'"
check "Correction DPF : règles clés du moteur (corrections sûres, décisions du 02/11 et 03/12/2026)" "node $REPO/scripts/check-audit-engine.js"
XLS=$(curl -sf "${AUTH[@]}" -H 'Content-Type: application/json' $S/api/xlsform -d '{
  "formTitle": "Audit", "factum": "PGT14_OS2_RC2_2__CIV_MS__1C1_Audit__20251000__ES",
  "items": [
    {"libelle": "Sports pratiqués", "pf_question": "Sport__X!2*3Sport_", "pf_modalites": "Sport_=[Football|Basket|Tennis|Natation]"},
    {"libelle": "Position GPS", "pf_question": "Coordonnees_GPS__G!DMS", "pf_modalites": "GPS"},
    {"libelle": "Début", "pf_question": "Entretien__Debut__G!start", "pf_modalites": "Automatique"}]}')
echo "$XLS" | python3 -c '
import json, sys
x = json.load(sys.stdin); s = x["survey"]
def say(ok, msg): print(("  ✓ " if ok else "  ✗ ") + msg)
say(any(r.get("name") == "Factum__G" and r.get("type") == "calculate" for r in s), "XLSForm : Factum__G de l’étude dans chaque soumission")
say(any("count-selected(.) >= 2" in r.get("constraint", "") and "<= 3" in r.get("constraint", "") for r in s), "XLSForm : multiplicité N*M (2*3 = entre 2 et 3)")
say(any(r.get("type") == "geopoint" and "capture-accuracy=10" in r.get("parameters", "") for r in s), "XLSForm : précision GPS 10 m")
say(any(r.get("type") == "start" for r in s), "XLSForm : __G!start = métadonnée Kobo")
' 2>/dev/null || ko "XLSForm : réponse invalide de /api/xlsform"
CODE=$(curl -s -o /dev/null -w '%{http_code}' "${AUTH[@]}" -H 'Content-Type: application/json' -d '{}' $S/api/learned/review)
[ "$CODE" = 400 ] && ok "Comité DPF : /api/learned/review en service" || ko "Comité DPF : /api/learned/review répond $CODE"
curl -sf "${AUTH[@]}" $S/api/learned | python3 -c '
import json, sys
d = json.load(sys.stdin)["items"]
v, p, r = (sum(1 for i in d if i.get("statut") == s) for s in ("valide", "propose", "rejete"))
ok = v + p + r == len(d)
print(("  ✓ " if ok else "  ✗ ") + f"registre du Comité : {len(d)} codification(s) — {v} validée(s), {p} proposée(s), {r} rejetée(s)")
' 2>/dev/null || ko "registre du Comité illisible"

echo "── SPAD Analyzer ──"
sudo -u spadapp $REPO/analyzer/venv/bin/python3 - <<'PY' 2>/dev/null || ko "Analyzer : contrôle impossible"
import os, sys
os.chdir('/var/www/spad-analyzer/analyzer'); sys.path.insert(0, '.')
import app as m
c = m.app.test_client()
def say(ok, msg): print(("  ✓ " if ok else "  ✗ ") + msg)
hub = c.get('/analyse-donnees').get_data(as_text=True)
say('Validation des données' in hub, "menu : « Validation des données » visible sans données chargées")
say('Base centrale (GDB)' in hub, "menu : « Base centrale (GDB) »")
r = c.get('/qualite/validation')
say(r.status_code == 302 and r.location.endswith('/analyse-donnees'), "validation sans données → renvoi vers le chargement des données")
say('existent-elles déjà' in c.get('/gdb').get_data(as_text=True), "page Base centrale")
j = c.post('/api/factum', json={'factum': 'PGT14_OS2_RC2_2__CIV_MS__1C1_Etude_CAP_Personnel_Sante_PEC_Tabac__20250900__ES'}).get_json()
say(j and j.get('valid'), "vérification du Factum")
say(c.get('/data/export.sav').status_code == 302, "export SPSS en place (sans données : renvoi)")
from modules import gdb
say(True, f"base centrale : {len(gdb.enquetes())} enquête(s) versée(s)")
from modules.multi_survey import phakts_radical
say(phakts_radical('Age__1M') != phakts_radical('Age__1Y') and phakts_radical('Allaitement__B') != phakts_radical('Allaitement__Duree__1W'),
    "multi-enquête : alignement sur le code PHAKTS complet (années ≠ mois)")
ms = c.get('/multi-survey').get_data(as_text=True)
say('Base centrale (GDB)' in ms and 'Ajouter à la pile' in ms, "multi-enquête : import depuis la base centrale")
say(c.get('/multi-survey/export.xlsx').status_code == 302, "multi-enquête : export du jeu fusionné en place (sans enquêtes : renvoi)")
say('.csv' in ms, "multi-enquête : import CSV accepté")
from modules import multi_comments
lecture = multi_comments.interpret({'kind': 'categorical', 'variable': 'X', 'evolution': [],
    'stats': {'surveys': [{'name': 'A', 'n': 80, 'top': 'OUI', 'top_pct': 55.0}, {'name': 'B', 'n': 90, 'top': 'OUI', 'top_pct': 70.0}], 'n_modalites': 2},
    'test': {'test': 'χ² (indépendance)', 'p_value': 0.01, 'q_value': 0.01, 'cramers_v': 0.2}})
say('diffèrent' in lecture and 'V de Cramér' in lecture and 'faible' in lecture, "multi-enquête : lecture automatique sous chaque comparaison (écart, intensité)")
import pandas as pd
from modules import multi_report
rapport, _ = multi_report.generate({'title': 'Audit', 'author': 'Audit', 'mode': 'phakts', 'order': ['A', 'B'], 'pile': [], 'checks': [],
    'synthese': 'Audit', 'n_obs_merged': 2, 'results': [{'variable': 'X', 'kind': 'categorical', 'evolution': [], 'chart': None,
    'stats': {'surveys': []}, 'test': None, 'frames': {'counts': pd.DataFrame({'A': [1]}, index=['oui']), 'pct': pd.DataFrame({'A': [100.0]}, index=['oui'])}}]}, 'docx')
say(rapport[:2] == b'PK' and any(r.rule.startswith('/multi-survey/report.') for r in m.app.url_map.iter_rules()),
    "multi-enquête : rapport d'analyse (PDF, Word, Excel) disponible")
import numpy as np
from modules import multivariate, crosstabs, xlsform_expr, validation_rules as vrules
_d = pd.DataFrame({'a': [1., 2, 3, 4, 5, 6, 7, 8], 'b': [2., 4, 5, 4, 5, 7, 8, 9], 'c': [5., 3, 6, 1, 2, 8, 4, 3]})
_p = multivariate.run_pca(_d, list('abc'), 2)
say(np.allclose(_p['loadings']['F1'].abs().values, [abs(np.corrcoef(_d[k], _p['scores']['F1'].values)[0, 1]) for k in 'abc'], atol=.01),
    "ACP : les saturations sont de vraies corrélations variable-axe")
_c = pd.DataFrame({'a': list('xyxyzzxyxy') * 6, 'b': list('uvwuvwuvwu') * 6})
say(abs(multivariate.run_mca(_c, ['a', 'b'], 2)['eigenvalues'][0] - (1 + np.sqrt(multivariate.run_ca(_c, 'a', 'b')['eigenvalues'][0])) / 2) < 2e-4,
    "ACM : le premier axe est conservé (identité avec l'AFC)")
_g = pd.DataFrame({'g': list('ab') * 20, 'h': list('cd') * 20, 'x': np.arange(40.)})
_t = crosstabs.tableau_croise_dynamique(_g, ['g'], ['h'], value_var='x', agg='mean')['frames']['Tableau']
say(abs(_t.loc['Total', 'Total'] - _g['x'].mean()) < 1e-9, "croisé dynamique : le total d'une moyenne est la vraie moyenne")
_v = vrules.run_validation(pd.DataFrame({'p': list(np.random.default_rng(1).normal(60, 5, 60)) + [900.]}))
say(_v['n_atypiques'] >= 1 and _v['pct_sans_anomalie'] == 100.0, "validation : une valeur extrême est comptée à part, pas comme défaut de collecte")
say(xlsform_expr.evaluate("${a} > 1 and selected(${b}, 'x')", lambda k: {'a': pd.Series([1, 2]), 'b': pd.Series(['x y', 'z'])}.get(k), pd.RangeIndex(2)).tolist() == [False, False],
    "validation : expressions XLSForm (sauts de logique, contraintes) évaluées")
from modules import choice_labels
shown = choice_labels.relabel_frame(pd.DataFrame({'Sexe__X': ['femme', 'homme']}),
                                    {'questions': {}, 'choices': {'Sexe__X': {'femme': 'Femme', 'homme': 'Homme'}}, 'multiple': []})
say(shown['Sexe__X'].tolist() == ['Femme', 'Homme'], "multi-enquête : modalités affichées avec leur vrai nom (libellés du formulaire)")
r = c.get('/qualite/validation?uid=audit', follow_redirects=False)
say(r.status_code == 302, "suivi multi-formulaires : contrôle de qualité d'un formulaire (sans connexion Kobo : renvoi)")
say(c.get('/data/preparer').status_code == 302 and c.get('/data/rows').status_code == 400 and c.get('/data/row/1').status_code == 400,
    "préparation, lignes et fiche d'une soumission en place (sans données : renvoi)")
from modules import raw_analysis, preview, dataset as _ds
_q = pd.DataFrame({'Sexe__X': ['f', 'h'] * 30, 'Grossesse__B': [np.nan, 'oui', np.nan, 'non'] * 15, 'Age__1Y': np.arange(60.)})
_t = {'Sexe__X': 'categorielle', 'Grossesse__B': 'binaire', 'Age__1Y': 'continue'}
_f = {'questions': [{'name': 'Grossesse__B', 'relevant': "${Sexe__X} = 'h'"}, {'name': 'Sexe__X', 'relevant': ''}]}
_m = raw_analysis.missing_profile(_q, _f, _t)
say(_m['real_missing_pct'] < _m['raw_missing_pct'] and raw_analysis.missing_profile(_q, None, _t)['real_missing_pct'] > _m['real_missing_pct'],
    "diagnostic : un vide prévu par le formulaire n'est pas compté comme un manque")
_s = raw_analysis.data_quality_score(_q, _t, _m, None, raw_analysis.duplicate_rows(_q, _t))
say([x['name'] for x in _s['components']] == ['Complétude réelle', 'Unicité', 'Variables exploitables'], "diagnostic : score de qualité sur des mesures vérifiables")
say(preview.query(_q, search='oui', per_page=10)['matched'] == 15 and preview.query(_q, sort='Age__1Y', ascending=False, per_page=10)['rows'][0]['line'] == 60,
    "aperçu : recherche et tri sur le jeu complet")
_r = _ds.compute_recipe(_q, {'kind': 'bins', 'name': 'x', 'source': 'Age__1Y', 'edges': [20, 40]})
say(_r.tolist()[:1] == ['< 20'] and _r.tolist()[-1] == '≥ 40', "préparation : classes calculées à partir d'une variable")
PY

echo "── Sauvegardes ──"
LAST=$(ls -t /var/backups/spad/spad-*.tar.gz 2>/dev/null | head -1)
if [ -n "$LAST" ]; then
  AGE=$(( ($(date +%s) - $(stat -c %Y "$LAST")) / 3600 ))
  [ "$AGE" -le 26 ] && ok "dernière sauvegarde il y a ${AGE} h ($(basename "$LAST"))" || ko "dernière sauvegarde il y a ${AGE} h : le minuteur ne tourne pas ?"
else
  ko "aucune sauvegarde dans /var/backups/spad"
fi
check "dernière exécution du minuteur réussie" "[ \"\$(systemctl show spad-backup.service -p Result --value)\" = success ]"
REMOTE
)
echo "$REMOTE_OUT"
FAIL=$((FAIL + $(grep -c '✗' <<< "$REMOTE_OUT")))

echo "── Accès publics ──"
ANALYZER=https://spad-analyzer.afriklearn-consulting.com
STUDIO=https://studio.spad-analyzer.afriklearn-consulting.com
for url in $ANALYZER/login $STUDIO/manifest.webmanifest; do
  code=$(curl -s -o /dev/null -w '%{http_code}' --max-time 15 "$url")
  if [ "$code" = 200 ]; then echo "  ✓ $url → 200"; else echo "  ✗ $url → $code"; FAIL=$((FAIL + 1)); fi
done
# Sans session, les pages et API protégées doivent renvoyer vers la connexion
for url in $ANALYZER/gdb $ANALYZER/qualite/validation $STUDIO/api/learned; do
  code=$(curl -s -o /dev/null -w '%{http_code}' --max-time 15 "$url")
  if [ "$code" = 302 ] || [ "$code" = 401 ]; then echo "  ✓ $url refusé sans connexion ($code)"; else echo "  ✗ $url accessible sans connexion ($code)"; FAIL=$((FAIL + 1)); fi
done

echo
if [ "$FAIL" -eq 0 ]; then echo "✅ Audit sans anomalie."; else echo "⚠️  $FAIL point(s) à corriger."; fi
exit "$FAIL"
