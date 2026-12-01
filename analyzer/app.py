import os, json, uuid, re, datetime, io, csv, threading, time
import requests
import pandas as pd
from flask import (Flask, render_template, request, session,
                   redirect, url_for, jsonify, send_file, flash, Response)
from flask_babel import Babel, gettext as _
from werkzeug.utils import secure_filename
from config import Config
from modules.data_loader import (load_excel, load_excel_sheets, load_csv, clean_kobo_dataframe,
                                  get_var_types, summarize_dataframe, get_filtered_vars)
from modules.descriptive import tris_a_plat, statistiques_continues, analyse_binaire_groupe, par_groupe
from modules.crosstabs import tableau_croise, tableau_croise_dynamique, croisement_choix_multiples
from modules import crosstabs as crosstabs_module
from modules.multi_survey import (merge_surveys, variable_coverage,
                                    common_variables, phakts_radical,
                                    is_phakts_coded,
                                    compare_categorical_by_survey,
                                    compare_continuous_by_survey, is_hidden_column,
                                    evolution_categorical, evolution_continuous,
                                    auto_analyze, cross_survey_test, apply_fdr)
from modules import multi_comments, multi_report, dataset, xlsform_checks, preview
from modules.multivariate import run_pca, run_mca, run_clustering, run_ca, select_viable_variables
from modules.report_generator import generate_pdf_report, generate_word_report, generate_excel_report
from modules.comments import (auto_comment_categorical, auto_comment_continuous,
                              auto_comment_crosstab, auto_comment_binary_group, auto_comment_group,
                              auto_comment_pivot, auto_comment_strata, auto_comment_choix_multiples,
                              auto_comment_multivariate)
from modules import ai_assistant
from modules.raw_analysis import (systematic_analysis, descriptive_summary,
                                   data_quality_gauge, composition_chart,
                                   distributions_chart, overview_stats, variable_profile,
                                   missing_bar_chart, missing_heatmap, correlation_matrix)

# Import sécurisé du connecteur KoboToolbox
# (nécessite le package 'requests' — installé via : venv/bin/pip install requests)
try:
    from modules.kobo_connector import (validate_token, list_assets,
                                         get_asset_info, get_asset_structure, load_data as kobo_load_data,
                                         deploy_xlsform, delete_asset as kobo_delete_asset)
    KOBO_AVAILABLE = True
except ImportError:
    KOBO_AVAILABLE = False
    def validate_token(*a, **k): return {"valid": False, "error": "Package 'requests' manquant. Lancez : venv/bin/pip install requests"}
    def list_assets(*a, **k):    return {"success": False, "error": "Package 'requests' manquant."}
    def get_asset_info(*a, **k): return {"success": False, "error": "Package 'requests' manquant."}
    def get_asset_structure(*a, **k): return {"success": False, "error": "Package 'requests' manquant."}
    def kobo_load_data(*a, **k): return {"success": False, "error": "Package 'requests' manquant."}
    def deploy_xlsform(*a, **k): return {"success": False, "error": "Package 'requests' manquant."}
    def kobo_delete_asset(*a, **k): return {"success": False, "error": "Package 'requests' manquant."}

from modules import kobo_sync
from modules import kobo_track
from modules import reference_data as ref_data
from modules import completeness as cp
from modules import projets as proj
from modules import tendance
from modules import completude_report
from modules import completude_cache
from modules import form_mapping
from modules import accounts
from modules import activity_log
from modules import forms_registry
from modules import validation_rules
from modules import factum as study_factum
from modules import gdb
from modules import stat_export
from modules import multi_checks
from modules import choice_labels
from modules import ai_form_assist
from modules.collecte_monitor import load_state, save_state, append_sync_event, build_dashboard_metrics, build_collecte_views

app = Flask(__name__)
app.config.from_object(Config)
os.makedirs(app.config['UPLOAD_FOLDER'], exist_ok=True)
os.makedirs(app.config['REPORTS_FOLDER'], exist_ok=True)

# ─── Langue de l'interface (2026-11-03) ───────────────────────────────────────
# Français restauré par défaut (Flask-Babel vaut 'en' sans ce réglage) : comportement
# actuel inchangé pour qui n'a jamais touché au sélecteur. Choix mémorisé dans la
# session (mêmes garanties — et mêmes limites — que tout le reste de cette app :
# cookie signé côté client, voir [[production-deploy-workflow]] / mémoire du projet,
# pas une vraie session serveur malgré SESSION_TYPE dans config.py).
app.config['LANGUAGES'] = {'fr': 'Français', 'en': 'English'}


def get_locale():
    lang = session.get('lang')
    if lang in app.config['LANGUAGES']:
        return lang
    return request.accept_languages.best_match(app.config['LANGUAGES'].keys()) or 'fr'


babel = Babel(app, locale_selector=get_locale, default_locale='fr')


@app.route('/set-language/<lang>')
def set_language(lang):
    """Change la langue de l'interface et revient à la page d'où le lien a été
    cliqué (comme le paramètre `next` déjà utilisé par /login, app.py:305,313) —
    jamais une destination fixe, pour ne pas perdre l'utilisateur de vue."""
    if lang in app.config['LANGUAGES']:
        session['lang'] = lang
    dest = request.referrer
    if not dest or not dest.startswith(request.host_url):
        dest = url_for('index')
    return redirect(dest)


@app.context_processor
def inject_locale():
    """Langue courante + langues disponibles, pour construire le sélecteur
    dans base.html (et login.html/register.html, hors de son arbre d'héritage)."""
    return {'current_locale': get_locale(), 'available_languages': app.config['LANGUAGES']}


@app.context_processor
def inject_current_year():
    """Année courante (calendrier grégorien) injectée dans tous les templates —
    évite de coder en dur « SPAD 2026 » dans le bandeau (voir base.html)."""
    return {'current_year': datetime.datetime.now().year}


@app.context_processor
def inject_phakts_studio_url():
    """URL de PHAKTS Studio, injectée dans tous les templates pour le lien
    « 🎨 PHAKTS STUDIO » de base.html. Deux sources possibles :
      - PHAKTS_STUDIO_PUBLIC_URL : déploiement web (VPS) où PHAKTS Studio
        tourne sur son propre sous-domaine, réservé au rôle admin (voir
        internal_authcheck_admin() + nginx auth_request) ;
      - PHAKTS_STUDIO_PORT : app Electron locale (electron-main.js passe
        le port du process Node lancé en interne).
    Absent des deux (ex. Render) : le lien reste masqué plutôt que de
    pointer vers un serveur inexistant."""
    public_url = os.environ.get('PHAKTS_STUDIO_PUBLIC_URL')
    if public_url:
        return {'phakts_studio_url': public_url}
    port = os.environ.get('PHAKTS_STUDIO_PORT')
    return {'phakts_studio_url': f'http://127.0.0.1:{port}' if port else None}


def _phakts_studio_internal_url():
    """URL interne (serveur-à-serveur) de PHAKTS Studio pour le relais
    /api/phakts-agent — distincte de phakts_studio_url ci-dessus, qui est
    l'URL PUBLIQUE donnée au navigateur. En prod, le process Node écoute en
    direct sur 127.0.0.1:8010 (nginx by-passé, même port que celui déjà
    utilisé par scripts/audit-prod.sh pour ses propres appels internes) —
    y passer par le sous-domaine public exigerait de ressortir par
    l'auth_request admin de nginx, que Flask ne peut pas satisfaire lui-même."""
    explicit = os.environ.get('PHAKTS_STUDIO_INTERNAL_URL')
    if explicit:
        return explicit.rstrip('/')
    port = os.environ.get('PHAKTS_STUDIO_PORT', '8080')
    return f'http://127.0.0.1:{port}'


@app.context_processor
def inject_phakts_agent_available():
    """Indique à base.html si la bulle flottante Agent IA PHAKTS doit être
    active : nécessite un PHAKTS_API_TOKEN configuré sur CE serveur (copie
    de API_TOKEN côté PHAKTS Studio — voir /api/phakts-agent). Sans cette
    variable, la bulle reste visible mais désactivée plutôt que de planter
    au premier clic (même logique que has_api_key dans ai_assistant.html)."""
    return {'phakts_agent_available': bool(os.environ.get('PHAKTS_API_TOKEN'))}


if (os.environ.get('ANALYZER_PASSWORD_ADMIN') or os.environ.get('ANALYZER_PASSWORD_INVITE')) \
        and not os.environ.get('SECRET_KEY'):
    print(
        "\n⚠️  ANALYZER_PASSWORD_ADMIN/ANALYZER_PASSWORD_INVITE défini(s) mais SECRET_KEY "
        "ne l'est pas — les sessions utilisent la clé par défaut du code source (non "
        "secrète). Définissez SECRET_KEY (valeur aléatoire) dans les variables "
        "d'environnement avant toute mise en production.\n"
    )


# ── Gestionnaire d'erreur 500 — affiche le traceback complet ─────────────────
import traceback

@app.errorhandler(500)
def internal_error(e):
    tb = traceback.format_exc()
    html = f"""
    <html><head><title>SPAD — Erreur 500</title>
    <style>
      body {{font-family:monospace;background:#1C2833;color:#FDFEFE;padding:30px}}
      h2   {{color:#E74C3C}}
      pre  {{background:#17202A;padding:20px;border-radius:8px;
             border-left:4px solid #E74C3C;overflow-x:auto;font-size:13px;line-height:1.6}}
      .tip {{background:#1A5276;padding:14px 18px;border-radius:8px;
             margin-top:20px;color:#AED6F1;font-size:13px}}
    </style></head><body>
    <h2>⚠ Erreur interne 500</h2>
    <pre>{tb}</pre>
    <div class="tip">
      📋 Copiez ce traceback complet et envoyez-le pour correction immédiate.
    </div>
    </body></html>
    """
    return html, 500


@app.route('/favicon.ico')
def favicon():
    """Redirige vers le vrai logo SPAD (static/img/spad_favicon.png) — certains
    navigateurs demandent /favicon.ico même quand un <link rel="icon"> existe."""
    return redirect(url_for('static', filename='img/spad_favicon.png'))


# ─── Authentification (3 rôles) ────────────────────────────────────────────────
#
# En local (poste de l'utilisateur), l'accès est déjà restreint par le système
# d'exploitation : seule la personne devant la machine peut atteindre 127.0.0.1.
# Dès que l'app est hébergée sur une URL publique (ex. Render), ce n'est plus
# vrai — d'où ce verrou, activé uniquement si un mot de passe Admin ou Invité
# est défini (donc sans impact sur l'usage desktop local existant tant
# qu'aucune des deux variables n'est positionnée).
#
#   - ANALYZER_PASSWORD_ADMIN  -> rôle 'admin'  : accès complet + gestion des
#     comptes Data (autoriser/bloquer) et consultation du journal d'activité.
#     Mot de passe partagé (un seul admin, ou peu), comme avant.
#   - Compte individuel (identifiant + mot de passe, voir modules/accounts.py)
#     -> rôle 'data' : accès complet, comme avant — mais chaque utilisateur a
#     désormais son propre compte plutôt qu'un mot de passe partagé, pour que
#     ses actions soient attribuables (voir modules/activity_log.py). Créé
#     par auto-inscription (/register), inactif tant qu'un admin ne l'a pas
#     approuvé. ANCIEN ANALYZER_PASSWORD (mot de passe Data partagé) retiré —
#     les comptes existants doivent migrer vers un compte individuel.
#   - ANALYZER_PASSWORD_INVITE -> rôle 'invite' : lecture seule, restreint au
#     tableau de bord Complétude nationale / par district & établissement /
#     performances superviseurs / performances enquêteurs, et Suivi d'un
#     formulaire (vue partagée en lecture seule du dernier formulaire
#     synchronisé par un compte Data, voir _mirror_collecte_shared()) — voir
#     INVITE_ALLOWED_ENDPOINTS ci-dessous. Pas d'export, pas de recalcul, pas
#     d'accès à la connexion KoboToolbox ni aux autres modules d'analyse.
ANALYZER_PASSWORD_ADMIN = os.environ.get('ANALYZER_PASSWORD_ADMIN', '').strip()
ANALYZER_PASSWORD_INVITE = os.environ.get('ANALYZER_PASSWORD_INVITE', '').strip()

# Endpoints accessibles au rôle 'invite'. Volontairement une liste blanche
# explicite (plutôt qu'une liste noire) : toute nouvelle route ajoutée plus
# tard reste bloquée pour ce rôle par défaut, jusqu'à décision explicite de
# l'ouvrir.
INVITE_ALLOWED_ENDPOINTS = {
    'login', 'logout', 'static', 'favicon',
    'index',
    'completude',
    'completude_districts', 'completude_district_detail', 'completude_etablissement_detail',
    'completude_superviseurs', 'completude_superviseur_detail',
    'completude_enqueteurs', 'completude_enqueteur_detail',
    'collecte_dashboard',
}

# Endpoints réservés au rôle 'admin' — bloqués pour 'data' et 'invite'.
ADMIN_ONLY_ENDPOINTS = {
    'admin_users', 'admin_user_approve', 'admin_user_block', 'admin_activity', 'admin_activity_reset',
    'admin_forms', 'admin_form_activate', 'admin_form_deactivate', 'admin_form_add',
    'gdb_supprimer',
}


@app.before_request
def require_login():
    if not ANALYZER_PASSWORD_ADMIN and not ANALYZER_PASSWORD_INVITE:
        return  # aucun mot de passe configuré : gate désactivée (usage desktop local)
    if request.method == 'OPTIONS':
        # Un préflight CORS ne porte jamais de cookie (par design du
        # navigateur) — le rediriger vers /login le ferait toujours
        # échouer, même pour un utilisateur réellement connecté, puisque
        # les navigateurs traitent une redirection en réponse à un
        # préflight comme un échec CORS. La vraie requête (POST) qui suit
        # porte, elle, le cookie et reste normalement vérifiée.
        return
    if request.endpoint in ('login', 'register', 'static', 'favicon', 'internal_authcheck_admin', 'set_language'):
        return
    if request.path.startswith('/static/'):
        return
    if not session.get('authenticated'):
        return redirect(url_for('login', next=request.path))
    role = session.get('role')
    if role == 'data' and not session.get('username'):
        # Session 'data' sans identifiant — cookie antérieur aux comptes
        # individuels (Phase A, ancien mot de passe Data partagé) ou
        # corrompu. Continuer journaliserait toute action sous '?', ce qui
        # va à l'encontre même de l'objectif du rôle Data (traçabilité :
        # « toute modification doit être vue par l'administrateur »).
        # Redemande une connexion plutôt que d'accepter une identité anonyme.
        session.clear()
        return redirect(url_for('login', next=request.path))
    if role != 'admin' and request.endpoint in ADMIN_ONLY_ENDPOINTS:
        flash(_("Cette page est réservée à l'administrateur."), 'warning')
        return redirect(url_for('index'))
    if role == 'invite' and request.endpoint not in INVITE_ALLOWED_ENDPOINTS:
        flash(_("Cette page n'est pas accessible avec un accès Invité."), 'warning')
        return redirect(url_for('index'))



# Sondage automatique en arrière-plan par le JS de la page (voir
# suivi.html : setInterval(refreshStatus, 10000)) — pas une action de
# l'utilisateur, ne rien y trouver de significatif à auditer. Sans cette
# exclusion, laisser un onglet Suivi ouvert produit ~6 lignes/minute et noie
# les vraies actions (changer une correspondance, lancer un calcul...) sous
# du bruit, à l'encontre même de l'objectif du journal.
_NOISY_POLL_ENDPOINTS = {'suivi_status'}


@app.after_request
def log_data_activity(response):
    """Journalise chaque action d'un utilisateur 'data' — voir
    modules/activity_log.py. Jamais 'invite' (lecture seule, rien à
    auditer) ni 'admin'. Best-effort : ne bloque jamais la réponse réelle."""
    if (session.get('role') == 'data' and session.get('username')
            and request.endpoint not in (None, 'static', 'favicon')
            and request.endpoint not in _NOISY_POLL_ENDPOINTS):
        activity_log.record(session['username'], 'data', request.method, request.path)
    return response


@app.before_request
def auto_kobo_connect():
    """Si un jeton KoboToolbox serveur est configuré (KOBO_API_TOKEN) et que
    l'utilisateur Data courant n'a pas encore de connexion Kobo en session,
    connecte automatiquement — pour que personne n'ait à saisir de token pour
    parcourir/charger un formulaire Kobo (cliquer « KoboToolbox » affiche
    directement la liste des formulaires). Un utilisateur peut toujours se
    connecter avec son propre token via /kobo/connect pour utiliser un autre
    compte Kobo que celui configuré sur le serveur.
    Portée : rôles 'data' et 'admin' — le rôle 'invite' n'accède à aucune
    page qui en a besoin (voir INVITE_ALLOWED_ENDPOINTS)."""
    if session.get('role') not in ('data', 'admin') or session.get('kobo_token'):
        return
    server_token = (os.environ.get('KOBO_API_TOKEN') or '').strip()
    if not server_token:
        return
    server_instance = (os.environ.get('KOBO_INSTANCE') or '').strip() or None
    result = validate_token(server_token, custom_instance=server_instance)
    if result.get('valid'):
        session['kobo_token']    = server_token
        session['kobo_username'] = result.get('username', '')
        session['kobo_instance'] = result.get('instance', '')
        kobo_track.resume(server_token, result.get('instance'))


@app.route('/internal/authcheck-admin')
def internal_authcheck_admin():
    """Endpoint de contrôle d'accès pour nginx `auth_request` — protège le
    sous-domaine studio.spad-analyzer.afriklearn-consulting.com (PHAKTS
    Studio) en le réservant au rôle admin. Corps vide volontairement :
    seul le code HTTP compte pour auth_request, tout le reste serait du
    bruit. Marqué `internal;` côté nginx — inaccessible directement depuis
    l'extérieur, uniquement via la sous-requête nginx elle-même."""
    if session.get('authenticated') and session.get('role') == 'admin':
        return '', 200
    return '', 401


@app.route('/login', methods=['GET', 'POST'])
def login():
    if not ANALYZER_PASSWORD_ADMIN and not ANALYZER_PASSWORD_INVITE:
        return redirect(url_for('index'))
    error = None
    if request.method == 'POST':
        entered = request.form.get('password', '')
        access  = request.form.get('access', '')
        # Chaque onglet de connexion (Admin / Data / Invité) ne valide que
        # son propre mécanisme — pas de mélange entre les mots de passe
        # partagés (Admin, Invité) et les comptes individuels (Data).
        if access == 'admin' and ANALYZER_PASSWORD_ADMIN and entered == ANALYZER_PASSWORD_ADMIN:
            session['authenticated'] = True
            session['role'] = 'admin'
            session.permanent = True
            return redirect(request.args.get('next') or url_for('index'))
        elif access == 'data':
            status, real_username = accounts.verify_login(request.form.get('username', ''), entered)
            if status == accounts.STATUS_APPROVED:
                session['authenticated'] = True
                session['role'] = 'data'
                session['username'] = real_username
                session.permanent = True
                return redirect(request.args.get('next') or url_for('index'))
            elif status == accounts.STATUS_PENDING:
                error = _("Ce compte est en attente de validation par un administrateur.")
            elif status == accounts.STATUS_BLOCKED:
                error = _("Ce compte a été bloqué. Contactez un administrateur.")
            else:
                error = _('Identifiant ou mot de passe incorrect.')
        elif access == 'invite' and ANALYZER_PASSWORD_INVITE and entered == ANALYZER_PASSWORD_INVITE:
            session['authenticated'] = True
            session['role'] = 'invite'
            session.permanent = True
            return redirect(url_for('index'))
        if not error:
            error = _('Mot de passe incorrect.')
    return render_template('login.html', error=error)


@app.route('/register', methods=['GET', 'POST'])
def register():
    """Auto-inscription d'un compte Data — reste en attente jusqu'à
    validation par un administrateur (voir /admin/users)."""
    if not ANALYZER_PASSWORD_ADMIN and not ANALYZER_PASSWORD_INVITE:
        return redirect(url_for('index'))
    error = None
    success = False
    if request.method == 'POST':
        username = request.form.get('username', '')
        password = request.form.get('password', '')
        confirm = request.form.get('confirm', '')
        if password != confirm:
            error = _("Les deux mots de passe ne correspondent pas.")
        else:
            ok, err = accounts.create_pending(username, password)
            if ok:
                success = True
            else:
                error = err
    return render_template('register.html', error=error, success=success, username=username if request.method == 'POST' else '')


@app.route('/logout')
def logout():
    session.pop('authenticated', None)
    session.pop('role', None)
    session.pop('username', None)
    return redirect(url_for('login'))


# ─── Administration (rôle 'admin' uniquement) ──────────────────────────────────

@app.route('/admin/users')
def admin_users():
    return render_template('admin_users.html', users=accounts.list_users())


@app.route('/admin/users/<username>/approve', methods=['POST'])
def admin_user_approve(username):
    if accounts.set_status(username, accounts.STATUS_APPROVED):
        flash(_("Compte « %(username)s » autorisé.", username=username), 'success')
    else:
        flash(_('Compte introuvable.'), 'danger')
    return redirect(url_for('admin_users'))


@app.route('/admin/users/<username>/block', methods=['POST'])
def admin_user_block(username):
    if accounts.set_status(username, accounts.STATUS_BLOCKED):
        flash(_("Compte « %(username)s » bloqué.", username=username), 'warning')
    else:
        flash(_('Compte introuvable.'), 'danger')
    return redirect(url_for('admin_users'))


@app.route('/admin/activity')
def admin_activity():
    return render_template('admin_activity.html', events=activity_log.list_events())


@app.route('/admin/activity/reset', methods=['POST'])
def admin_activity_reset():
    activity_log.clear()
    flash(_('Journal d\'activité réinitialisé.'), 'success')
    return redirect(url_for('admin_activity'))


@app.route('/admin/forms')
def admin_forms():
    """Registre des formulaires suivis (modules/forms_registry.py) — activer/
    désactiver les 7 formulaires SPAD historiques, en ajouter d'autres."""
    return render_template(
        'admin_forms.html',
        forms=forms_registry.all_forms(),
        rule_types=forms_registry.RULE_TYPES,
        rule_type_labels=forms_registry.RULE_TYPE_LABELS,
    )


@app.route('/admin/forms/<code>/activate', methods=['POST'])
def admin_form_activate(code):
    if forms_registry.set_active(code, True):
        flash(_("Formulaire « %(code)s » activé.", code=code), 'success')
    else:
        flash(_('Formulaire introuvable.'), 'danger')
    return redirect(url_for('admin_forms'))


@app.route('/admin/forms/<code>/deactivate', methods=['POST'])
def admin_form_deactivate(code):
    if forms_registry.set_active(code, False):
        flash(_("Formulaire « %(code)s » désactivé — il n'apparaîtra plus dans Suivi ni Complétude.", code=code), 'warning')
    else:
        flash(_('Formulaire introuvable.'), 'danger')
    return redirect(url_for('admin_forms'))


@app.route('/admin/forms/add', methods=['POST'])
def admin_form_add():
    rtype = request.form.get('rule_type', '')
    params = {}
    if rtype in ('fixed_per_etablissement', 'fixed_per_district', 'fixed_national'):
        try:
            params = {'n': int(request.form.get('rule_n', ''))}
        except ValueError:
            flash(_('La valeur numérique de la règle de cible est invalide.'), 'danger')
            return redirect(url_for('admin_forms'))
    elif rtype in ('etab_field_positive', 'floor_sum_district_field'):
        field = (request.form.get('rule_field') or '').strip()
        if not field:
            flash(_('Le nom du champ du référentiel est obligatoire pour ce type de règle.'), 'danger')
            return redirect(url_for('admin_forms'))
        params = {'field': field}

    grain = request.form.get('grain', '')
    role_filter = None
    identity_field = None
    if grain in ('enqueteur', 'superviseur'):
        rf_field = (request.form.get('role_filter_field') or '').strip()
        rf_value = (request.form.get('role_filter_value') or '').strip()
        if rf_field and rf_value:
            role_filter = {'field': rf_field, 'value': rf_value}
        idfield = (request.form.get('identity_field') or '').strip()
        if idfield:
            identity_field = idfield

    ok, err = forms_registry.add_form(
        code=request.form.get('code', ''),
        label=request.form.get('label', ''),
        name_hint=request.form.get('name_hint', ''),
        grain=grain,
        actor=request.form.get('actor', ''),
        etab_field=request.form.get('etab_field', ''),
        district_field=request.form.get('district_field', ''),
        target_rule={'type': rtype, 'params': params},
        role_filter=role_filter,
        identity_field=identity_field,
    )
    if ok:
        flash(_("Formulaire ajouté au registre."), 'success')
    else:
        flash(err, 'danger')
    return redirect(url_for('admin_forms'))


def allowed_file(filename):
    return '.' in filename and filename.rsplit('.', 1)[1].lower() in app.config['ALLOWED_EXTENSIONS']


ANALYSIS_STATE_KEYS = ('descriptive_form', 'crosstabs_form', 'crosstabs_multi', 'multivariate_form', 'report_form')


def _reset_analysis_state():
    """De nouvelles données sont chargées : les variables choisies pour l'ancien jeu n'ont plus de sens (la page restait vide)."""
    for key in ANALYSIS_STATE_KEYS:
        session.pop(key, None)


def get_dataframe(sheet_key='data_path', full=False, display=False):
    """Jeu de données chargé. Par défaut : les variables calculées (classes) y sont jointes et les lignes écartées de
    l'analyse (page « Validation des données ») en sont retirées. full=True rend le jeu complet (validation, exports,
    suivi de collecte). display=True le rend comme l'analyste le lit : modalités sous leur vrai nom, questions à
    choix multiples éclatées en une colonne par choix (voir modules/dataset.py)."""
    path = session.get(sheet_key)
    if not (path and os.path.exists(path)):
        return None
    df = dataset.read_frame(path)
    if df is None or sheet_key != 'data_path':
        return df
    df = dataset.attach_derived(df, path)
    if not full:
        df = dataset.apply_exclusions(df, path)
    if display:
        df = dataset.display_frame(df, dataset.load_labels(path), _ms_uid_names())
    return df


def _data_var_labels(df):
    """{colonne: texte de la question} du jeu chargé. Par ordre de priorité : libellé saisi par l'utilisateur (conservé avec le
    jeu), libellé saisi dans une version antérieure (session), question de l'XLSForm ou de la structure Kobo jointe."""
    path = session.get('data_path')
    if not path:
        return {}
    out = dataset.column_labels(df.columns, dataset.load_labels(path))
    out.update({c: v for c, v in (session.get('var_labels') or {}).items() if c in df.columns and v})
    out.update({c: v for c, v in dataset.user_labels(path).items() if c in df.columns})
    return out


def _var_types(df):
    """Type de chaque variable pour les analyses : détecté, corrigé par le code PHAKTS, puis par le choix de l'utilisateur."""
    return dataset.analysis_var_types(df, overrides=dataset.type_overrides(session.get('data_path')))


def _collecte_state_path():
    """Chemin du fichier d'état de "Suivi d'un formulaire", propre à CETTE
    session. Repli anciennement sur un nom de fichier fixe et partagé
    (uploads/collecte_state.json) entre TOUTES les sessions/utilisateurs —
    même bug que _load_completude_cache() : une session neuve, qui n'a rien
    synchronisé elle-même, affichait l'historique/cible/dernier effectif
    laissés par la dernière personne à avoir synchronisé quoi que ce soit,
    au lieu d'un état vide (cas réel signalé).

    Migration : une session déjà établie AVANT ce correctif (SESSION_TYPE
    = 'filesystem', donc la session survit à un déploiement) a encore
    l'ancien chemin partagé enregistré — sans ça, elle continuerait à lire
    l'état d'autrui indéfiniment malgré le correctif déployé."""
    state_path = session.get('collecte_state_path')
    if state_path and os.path.basename(state_path) == 'collecte_state.json':
        state_path = None
    if state_path:
        return state_path
    fname = f"collecte_state_{uuid.uuid4().hex[:8]}.json"
    path = os.path.join(app.config['UPLOAD_FOLDER'], fname)
    session['collecte_state_path'] = path
    return path


def _save_dataframe_to_session(df, name):
    fname = f"kobo_{uuid.uuid4().hex[:8]}.xlsx"
    save_path = os.path.join(app.config['UPLOAD_FOLDER'], fname)
    df.to_excel(save_path, index=False, engine='openpyxl')
    session['data_path'] = save_path
    session['data_meta'] = summarize_dataframe(df)
    session['data_meta']['source'] = 'KoboToolbox'
    session['data_meta']['name'] = name
    session['original_filename'] = f"{name}.xlsx"
    session.pop('child_path', None)
    return save_path


# ─── Vue partagée « Suivi d'un formulaire » pour le rôle invité ────────────
# Le rôle invité n'a jamais de session Kobo/formulaire actif à lui (lecture
# seule, aucun accès aux écrans de connexion/synchronisation) — sans ce
# mirroir, "Suivi d'un formulaire" lui serait donc toujours vide. On y copie
# le dernier formulaire réellement synchronisé par un compte Data (fichier
# partagé, même principe que _load_completude_cache()), écrasé à chaque
# synchronisation réussie. Les sessions 'data'/'admin' gardent, elles, leur
# état propre (_collecte_state_path()) — ce mirroir n'affecte jamais leur
# propre suivi.
_COLLECTE_SHARED_STATE_NAME = 'collecte_state_shared.json'
_COLLECTE_SHARED_DATA_NAME = 'collecte_shared_data.xlsx'


def _collecte_shared_state_path():
    return os.path.join(app.config['UPLOAD_FOLDER'], _COLLECTE_SHARED_STATE_NAME)


def _collecte_shared_data_path():
    return os.path.join(app.config['UPLOAD_FOLDER'], _COLLECTE_SHARED_DATA_NAME)


def _mirror_collecte_shared(df, name, state):
    try:
        df.to_excel(_collecte_shared_data_path(), index=False, engine='openpyxl')
        save_state(_collecte_shared_state_path(), state)
    except Exception:
        pass  # le mirroir partagé est un bonus pour le rôle invité, jamais bloquant


def _collecte_shared_dataframe():
    path = _collecte_shared_data_path()
    if not os.path.exists(path):
        return None
    try:
        return pd.read_excel(path)
    except Exception:
        return None


def _make_autosync_callback(data_path, state_path):
    """Callback appelé par kobo_sync._loop() (thread d'arrière-plan, sans
    accès à la session Flask) dès qu'une nouvelle soumission est détectée —
    écrit directement sur les CHEMINS capturés au démarrage de la synchro
    plutôt que dans `session`, pour que "Suivi d'un formulaire" (et le
    mirroir partagé Invité) se mettent à jour sans qu'aucun onglet de
    navigateur ne soit ouvert."""
    def _apply(df, name):
        if data_path:
            df.to_excel(data_path, index=False, engine='openpyxl')
        state = load_state(state_path)
        state = append_sync_event(state, state_path, form_name=name, count=len(df), status='réussi', target=state.get('target'))
        _mirror_collecte_shared(df, name, state)
    return _apply


# ─── Reprise de la synchronisation automatique après redémarrage ───────────
# kobo_sync.py garde son état EN MÉMOIRE (variables globales du processus) —
# tout redémarrage du service (déploiement, crash, reboot) l'arrête donc
# silencieusement, sans reprise automatique (cas réel constaté : la synchro
# s'arrête à chaque déploiement effectué pendant qu'elle tournait). Ce petit
# fichier persiste juste assez d'information pour la relancer au démarrage
# du processus suivant — jamais utilisé pour autre chose.
_AUTOSYNC_RESUME_NAME = 'kobo_autosync_resume.json'


def _autosync_resume_path():
    return os.path.join(app.config['UPLOAD_FOLDER'], _AUTOSYNC_RESUME_NAME)


def _save_autosync_resume(token, uid, instance, name, interval, data_path, state_path):
    try:
        with open(_autosync_resume_path(), 'w', encoding='utf-8') as f:
            json.dump({
                'token': token, 'uid': uid, 'instance': instance, 'name': name,
                'interval': interval, 'data_path': data_path, 'state_path': state_path,
            }, f)
    except Exception:
        pass


def _clear_autosync_resume():
    try:
        os.remove(_autosync_resume_path())
    except Exception:
        pass


def _resume_autosync_if_any():
    path = _autosync_resume_path()
    if not os.path.exists(path):
        return
    try:
        with open(path, 'r', encoding='utf-8') as f:
            data = json.load(f)
        data_path = data.get('data_path')
        if not data_path or not os.path.exists(data_path):
            return  # le fichier de données de cette session n'existe plus — rien de fiable à reprendre
        try:
            baseline = int(len(pd.read_excel(data_path)))
        except Exception:
            baseline = 0
        state_path = data.get('state_path')
        callback = _make_autosync_callback(data_path, state_path)
        kobo_sync.start(
            data.get('token'), data.get('uid'), data.get('instance'),
            data.get('name', 'Formulaire KoboToolbox'), data.get('interval', 300),
            baseline, on_new_data=callback,
        )
    except Exception:
        pass


@app.route('/collecte/dashboard')
def collecte_dashboard():
    # Le rôle invité n'a jamais de formulaire actif à lui (lecture seule,
    # aucun accès Kobo) — il voit à la place le dernier formulaire
    # réellement synchronisé par un compte Data (mirroir partagé, voir
    # _mirror_collecte_shared()). Les rôles 'data'/'admin' gardent leur
    # propre état de session, inchangé.
    is_invite = session.get('role') == 'invite'
    if is_invite:
        state_path = _collecte_shared_state_path()
        state = load_state(state_path)
        df = _collecte_shared_dataframe()
        meta = summarize_dataframe(df) if df is not None else {}
        current_count = int(meta['n_obs']) if meta.get('n_obs') is not None else None
        form_name = state.get('last_form_name')
        kobo_connected = False
    else:
        state_path = _collecte_state_path()
        state = load_state(state_path)
        current_count = None
        meta = session.get('data_meta') or {}
        if meta.get('n_obs') is not None:
            current_count = int(meta['n_obs'])
        # df transmis pour une répartition géographique RÉELLE (district/région/
        # établissement effectivement présents dans les données chargées) —
        # voir modules/collecte_monitor.py::real_geo_breakdown().
        df = get_dataframe(full=True)
        # Priorité au contenu RÉEL du fichier plutôt qu'à data_meta (un
        # instantané pris à la dernière action explicite de CETTE session) —
        # la synchronisation automatique en tâche de fond (voir
        # kobo_sync.py::_loop(), on_new_data) réécrit désormais le fichier
        # directement, sans jamais repasser par la session Flask (elle n'y a
        # pas accès depuis un thread). Sans ce correctif, le tableau de bord
        # resterait bloqué sur l'ancien effectif tant qu'aucune action
        # manuelle (Rafraîchir/Synchroniser) n'est faite dans CETTE session.
        if df is not None:
            current_count = int(len(df))
        form_name = session.get('kobo_asset_name')
        kobo_connected = bool(session.get('kobo_token'))

    metrics = build_dashboard_metrics(state, current_count=current_count, df=df)
    sync_status = kobo_sync.status() if hasattr(kobo_sync, 'status') else {}
    views = build_collecte_views(state, current_count=current_count, data_meta=meta, sync_status=sync_status, df=df)
    return render_template(
        'collecte_dashboard.html',
        form_name=form_name,
        received=metrics['received'],
        cible=metrics['cible'],
        taux=metrics['taux'],
        active_alerts=metrics['active_alerts'],
        evolution=metrics['evolution'],
        zones=metrics['zones'],
        geo_column=metrics['geo_column'],
        enqueteurs=metrics['enqueteurs'],
        enqueteur_column=metrics['enqueteur_column'],
        kobo_connected=kobo_connected,
        kobo_user=session.get('kobo_username', 'KoboToolbox'),
        last_sync=state.get('last_sync_at') or 'Aucune synchronisation',
        history=metrics['history'],
        daily_rate=metrics.get('daily_rate', 0),
        daily_target=metrics.get('daily_target', 0),
        sync_status=views['sync_status'],
        stratified_summary=views['stratified_summary'],
        interpretation=views['interpretation'],
        read_only_shared=is_invite,
    )


@app.route('/collecte/sync')
def collecte_sync():
    state_path = _collecte_state_path()
    state = load_state(state_path)
    history = []
    for item in state.get('history', []):
        history.append({
            'date': item.get('timestamp') or state.get('last_sync_at') or 'Non disponible',
            'form': item.get('form_name') or state.get('last_form_name') or 'Kobo',
            'count': item.get('count', 0),
            'status': item.get('status', 'inconnu').capitalize(),
            'badge_class': 'bg-success' if item.get('status') == 'réussi' else 'bg-warning',
        })
    assets = []
    # Le dernier formulaire réellement sélectionné pour la synchronisation
    # (mis à jour à chaque tentative, réussie ou non) prime sur
    # session['kobo_uid'] (le dataset actuellement chargé pour l'analyse,
    # qui ne bouge qu'en cas de succès) — sinon le menu retombait sur
    # l'ancien formulaire après un échec, comme si la sélection avait été
    # ignorée.
    selected_uid = session.get('collecte_sync_selected_uid') or session.get('kobo_uid')
    token = session.get('kobo_token')
    if token:
        assets_result = list_assets(token, instance=session.get('kobo_instance'))
        if assets_result.get('success'):
            assets = assets_result.get('assets', [])
            if not selected_uid and assets:
                selected_uid = assets[0].get('uid')
    return render_template(
        'collecte_sync.html',
        kobo_connected=bool(session.get('kobo_token')),
        kobo_user=session.get('kobo_username', 'KoboToolbox'),
        kobo_instance=session.get('kobo_instance') or 'KoboToolbox',
        sync_history=history,
        last_sync_status=state.get('last_sync_status', 'inconnu'),
        last_sync_count=state.get('last_sync_count', 0),
        assets=assets,
        selected_uid=selected_uid,
        target=state.get('target', 0),
        auto_interval=300,
        sync_status=kobo_sync.status() if hasattr(kobo_sync, 'status') else {},
    )


@app.route('/collecte/sync/run', methods=['POST'])
def collecte_sync_run():
    token = session.get('kobo_token')
    uid = (request.form.get('uid') or session.get('kobo_uid') or '').strip()
    instance = session.get('kobo_instance')
    if not token or not uid:
        flash(_('Connectez-vous d’abord à KoboToolbox pour synchroniser les données.'), 'warning')
        return redirect(url_for('collecte_sync'))
    # Mémorise ce qui a été réellement demandé (indépendamment du succès) —
    # sans ça, le menu déroulant retombait sur l'ancien formulaire chargé
    # (session['kobo_uid'], qui n'est mis à jour qu'en cas de succès) après
    # un échec, donnant l'impression que la sélection avait été ignorée.
    session['collecte_sync_selected_uid'] = uid
    # Résout le vrai nom du formulaire CIBLÉ par cette tentative (via
    # get_asset_info, qui fonctionne même pour un formulaire non déployé)
    # avant de savoir si le chargement des données réussira — sans ça, un
    # échec journalisait le nom de l'ANCIEN formulaire chargé
    # (session['kobo_asset_name']) au lieu de celui réellement tenté.
    asset_info = get_asset_info(token, uid, instance=instance)
    name = asset_info.get('name') or session.get('kobo_asset_name', 'Formulaire KoboToolbox')
    target_raw = (request.form.get('target') or '').strip()
    manual_target = int(target_raw) if target_raw else None
    state_path = _collecte_state_path()
    state = load_state(state_path)
    # La cible reste sinon « collante » d'un formulaire à l'autre : si vous
    # tracquiez F5 (cible réelle 1800) puis passez à F01 (cible réelle 12)
    # sans retaper « Cible prévue », l'ancienne valeur restait utilisée tel
    # quel — donnant des taux absurdes (ex. 250 % avec la cible de F5
    # laissée sur un autre formulaire). Priorité : cible saisie à la main >
    # cible nationale réelle si ce formulaire est reconnu par son nom (même
    # détection que Suivi multi-formulaires) > dernière cible connue (cas
    # d'un formulaire hors registre, jamais suivi automatiquement).
    target = manual_target
    if target is None:
        detected_code = ref_data.guess_form_type(name)
        if detected_code:
            target = ref_data.national_targets(ref_data.load()).get(detected_code)
    if target is None:
        target = state.get('target')
    result = kobo_load_data(token, uid, instance=instance)
    if not result.get('success'):
        state = append_sync_event(state, state_path, form_name=name, count=state.get('last_sync_count', 0), status='erreur', target=target)
        flash(_("Synchronisation échouée : %(error)s", error=result.get('error', 'Erreur inconnue')), 'danger')
        return redirect(url_for('collecte_sync'))
    df = result['df']
    _save_dataframe_to_session(df, name)
    session['kobo_uid'] = uid
    session['kobo_asset_name'] = name
    state = append_sync_event(state, state_path, form_name=name, count=int(result.get('n_obs', 0)), status='réussi', target=target)
    session['collecte_state_path'] = state_path
    _mirror_collecte_shared(df, name, state)
    flash(_("Synchronisation réussie — %(n_obs)s soumissions chargées depuis %(name)s.", n_obs=result.get('n_obs'), name=name), 'success')
    return redirect(url_for('collecte_sync'))


@app.route('/collecte/sync/auto', methods=['POST'])
def collecte_sync_auto():
    token = session.get('kobo_token')
    uid = session.get('kobo_uid')
    instance = session.get('kobo_instance')
    name = session.get('kobo_asset_name', 'Formulaire KoboToolbox')
    if not token or not uid:
        flash(_('Connectez-vous d’abord à KoboToolbox pour activer la synchronisation automatique.'), 'warning')
        return redirect(url_for('collecte_sync'))
    interval = int(request.form.get('interval_seconds', '300') or 300)
    baseline = int((session.get('data_meta') or {}).get('n_obs', 0) or 0)
    data_path = session.get('data_path')
    state_path = _collecte_state_path()
    callback = _make_autosync_callback(data_path, state_path)
    kobo_sync.start(token, uid, instance, name, interval, baseline, on_new_data=callback)
    _save_autosync_resume(token, uid, instance, name, interval, data_path, state_path)
    flash(_('Synchronisation automatique démarrée — les nouvelles soumissions seront appliquées automatiquement, même sans garder cette page ouverte.'), 'success')
    return redirect(url_for('collecte_sync'))


@app.route('/collecte/sync/reset', methods=['POST'])
def collecte_sync_reset():
    """Vide l'historique de "Suivi d'un formulaire" pour CETTE session
    uniquement (fichier propre à la session, voir _collecte_state_path())."""
    state_path = _collecte_state_path()
    save_state(state_path, {})
    flash(_('Historique de synchronisation vidé.'), 'success')
    return redirect(url_for('collecte_sync'))


@app.route('/collecte/refresh', methods=['POST'])
def collecte_refresh():
    token = session.get('kobo_token')
    uid = session.get('kobo_uid')
    instance = session.get('kobo_instance')
    if not token or not uid:
        flash(_('Aucun formulaire Kobo actif. Connectez-vous d’abord.'), 'warning')
        return redirect(url_for('collecte_sync'))

    state_path = _collecte_state_path()
    state = load_state(state_path)
    result = kobo_load_data(token, uid, instance=instance)
    if not result.get('success'):
        state = append_sync_event(state, state_path, form_name=session.get('kobo_asset_name', 'Formulaire KoboToolbox'), count=state.get('last_sync_count', 0), status='erreur', target=state.get('target'))
        flash(_("Rafraîchissement échoué : %(error)s", error=result.get('error', 'Erreur inconnue')), 'danger')
        return redirect(url_for('collecte_dashboard'))

    df = result['df']
    asset_info = get_asset_info(token, uid, instance=instance)
    name = asset_info.get('name') or session.get('kobo_asset_name', 'Formulaire KoboToolbox')
    _save_dataframe_to_session(df, name)
    session['kobo_uid'] = uid
    session['kobo_asset_name'] = name
    state = append_sync_event(state, state_path, form_name=name, count=int(result.get('n_obs', 0)), status='réussi', target=state.get('target'))
    _mirror_collecte_shared(df, name, state)
    flash(_("Données rafraîchies — %(n_obs)s soumissions disponibles.", n_obs=result.get('n_obs')), 'success')
    return redirect(url_for('collecte_dashboard'))


@app.route('/collecte/geographique')
def collecte_geographique():
    state_path = _collecte_state_path()
    state = load_state(state_path)
    current_count = None
    meta = session.get('data_meta') or {}
    if meta.get('n_obs') is not None:
        current_count = int(meta['n_obs'])
    sync_status = kobo_sync.status() if hasattr(kobo_sync, 'status') else {}
    views = build_collecte_views(state, current_count=current_count, data_meta=meta, sync_status=sync_status)
    return render_template('collecte_geographique.html', geo_items=views['geo_items'], sync_status=views['sync_status'])


@app.route('/collecte/equipes')
def collecte_equipes():
    state_path = _collecte_state_path()
    state = load_state(state_path)
    current_count = None
    meta = session.get('data_meta') or {}
    if meta.get('n_obs') is not None:
        current_count = int(meta['n_obs'])
    sync_status = kobo_sync.status() if hasattr(kobo_sync, 'status') else {}
    views = build_collecte_views(state, current_count=current_count, data_meta=meta, sync_status=sync_status)
    return render_template('collecte_equipes.html', teams=views['teams'], sync_status=views['sync_status'])


@app.route('/collecte/alertes')
def collecte_alertes():
    state_path = _collecte_state_path()
    state = load_state(state_path)
    current_count = None
    meta = session.get('data_meta') or {}
    if meta.get('n_obs') is not None:
        current_count = int(meta['n_obs'])
    sync_status = kobo_sync.status() if hasattr(kobo_sync, 'status') else {}
    views = build_collecte_views(state, current_count=current_count, data_meta=meta, sync_status=sync_status)
    return render_template('collecte_alertes.html', alerts=views['alerts'], sync_status=views['sync_status'])


@app.route('/collecte/qualite')
def collecte_qualite():
    meta = session.get('data_meta') or {}
    state_path = _collecte_state_path()
    state = load_state(state_path)
    sync_status = kobo_sync.status() if hasattr(kobo_sync, 'status') else {}
    views = build_collecte_views(state, current_count=meta.get('n_obs'), data_meta=meta, sync_status=sync_status)
    return render_template('collecte_qualite.html', quality_items=views['quality_items'], sync_status=views['sync_status'])


def detect_binary_groups(df: pd.DataFrame) -> list[dict]:
    """
    Détecte les groupes de variables binaires KoBoToolbox (questions à choix multiples).
    Ex: "Raison/Peur" "Raison/Cout" → groupe "Raison"
    """
    var_types = get_var_types(df)
    bin_cols = [c for c, t in var_types.items() if t == 'binaire']
    groups = {}
    for col in bin_cols:
        if '/' in col:
            parent = col.rsplit('/', 1)[0].strip()
            groups.setdefault(parent, []).append(col)
    # Keep only groups with ≥ 2 items
    return [{'parent': p, 'vars': v} for p, v in groups.items() if len(v) >= 2]


# ─── User comments helpers ──────────────────────────────────────────────────
def _get_user_comment(section: str, var: str) -> str:
    """Lit un commentaire libre stocké en session."""
    return (session.get('user_comments', {}) or {}).get(f"{section}:{var}", '')


@app.route('/api/save-comment', methods=['POST'])
def save_comment():
    """Stocke un commentaire libre dans la session (par section + variable)."""
    data = request.get_json(silent=True) or request.form
    section = (data.get('section') or '').strip()
    var = (data.get('var') or '').strip()
    text = (data.get('text') or '').strip()
    if not section or not var:
        return jsonify({'error': 'section et var requis'}), 400
    comments = dict(session.get('user_comments', {}) or {})
    key = f"{section}:{var}"
    if text:
        comments[key] = text[:2000]   # safety cap
    else:
        comments.pop(key, None)
    session['user_comments'] = comments
    return jsonify({'ok': True})


# ─── HOME ─────────────────────────────────────────────────────────────────────

@app.route('/')
def index():
    if session.get('role') == 'invite':
        return render_template('invite_dashboard.html')
    has_data = bool(session.get('data_path') and os.path.exists(session.get('data_path', '')))
    meta = session.get('data_meta', {})
    sheets = session.get('sheet_names', [])
    return render_template('index.html', has_data=has_data, meta=meta, sheets=sheets)


# ─── ANALYSE DE DONNÉES (point d'entrée unique : Kobo ou fichier local) ───────

@app.route('/analyse-donnees')
def analyse_donnees():
    path = session.get('data_path') or ''
    has_data = bool(path and os.path.exists(path))
    labels = dataset.load_labels(path) if has_data else None
    return render_template(
        'analyse_donnees.html',
        kobo_connected=bool(session.get('kobo_token')),
        has_data=has_data, meta=session.get('data_meta', {}),
        labels_n=len(labels['choices']) if labels else 0,
        excluded_n=len(dataset.excluded_rows(path)) if has_data else 0,
        derived=dataset.derived_names(path) if has_data else [],
        recipes=[r['name'] for r in dataset.recipes(path)] if has_data else [],
    )


@app.route('/data/labels', methods=['POST'])
def data_labels():
    """Joint l'XLSForm du formulaire au jeu chargé : modalités et questions s'affichent avec leur vrai texte."""
    path = session.get('data_path')
    f = request.files.get('xlsform')
    if not path or not os.path.exists(path):
        flash(_("Chargez d'abord des données."), 'warning')
    elif not f or not f.filename:
        flash(_("Choisissez l'XLSForm du formulaire."), 'warning')
    else:
        tmp = os.path.join(app.config['UPLOAD_FOLDER'], 'xlsform_' + uuid.uuid4().hex[:8] + '.xlsx')
        f.save(tmp)
        try:
            labels = choice_labels.from_xlsform(tmp)
            dataset.save_labels(path, labels)
            form = xlsform_checks.parse_xlsform(tmp)
            dataset.save_form(path, form)
            n_rules = sum(1 for q in form['questions'] if q['required'] or q['relevant'] or q['constraint'])
            flash(_("Formulaire lu dans « %(filename)s » : %(n_choices)s question(s) à choix, %(n_rules)s question(s) avec "
                  "règle (obligatoire, saut de logique, contrainte). Les analyses affichent les modalités avec leur vrai nom et la "
                  "validation contrôle les réponses d'après le formulaire.",
                  filename=f.filename, n_choices=len(labels['choices']), n_rules=n_rules), 'success')
        except ValueError as e:
            flash(str(e), 'danger')
        finally:
            try: os.remove(tmp)
            except Exception: pass
    return redirect(request.referrer or url_for('analyse_donnees'))


@app.route('/data/labels/clear', methods=['POST'])
def data_labels_clear():
    if session.get('data_path'):
        dataset.clear_labels(session['data_path'])
        flash(_("Libellés retirés : les modalités reprennent leurs noms internes (mis en forme)."), 'info')
    return redirect(request.referrer or url_for('analyse_donnees'))


@app.route('/data/exclusions/clear', methods=['POST'])
def data_exclusions_clear():
    if session.get('data_path'):
        dataset.clear_excluded(session['data_path'])
        flash(_("Toutes les lignes sont de nouveau prises en compte dans les analyses."), 'success')
    return redirect(request.referrer or url_for('analyse_donnees'))


@app.route('/data/derived/delete', methods=['POST'])
def data_derived_delete():
    name = request.form.get('name') or ''
    if session.get('data_path') and dataset.delete_derived(session['data_path'], name):
        flash(_("Variable « %(name)s » supprimée.", name=name), 'success')
    return redirect(request.referrer or url_for('analyse_donnees'))


# ─── Préparation des données : variables calculées et filtre de lignes ─────────

def _recipe_from_form(form):
    """(recette, erreur) d'après le formulaire de la page « Préparer les données »."""
    kind = (form.get('kind') or '').strip()
    recipe = {'kind': kind, 'name': (form.get('name') or '').strip()}
    if kind in ('mapping', 'bins', 'date_part'):
        recipe['source'] = (form.get('source') or '').strip()
        if not recipe['source']:
            return None, "Choisissez la variable de départ."
    if kind == 'mapping':
        mapping = {raw: group.strip() for raw, group in zip(form.getlist('map_value'), form.getlist('map_group')) if group.strip()}
        if not mapping:
            return None, "Indiquez le nom du groupe d'au moins une modalité."
        recipe['map'] = mapping
        recipe['other'] = (form.get('other') or '').strip() or None
    elif kind == 'bins':
        if form.get('mode') == 'quantiles':
            try:
                q = int(form.get('q') or 4)
            except ValueError:
                q = 0
            if not 2 <= q <= 10:
                return None, "Le nombre de classes d'effectifs égaux doit être compris entre 2 et 10."
            recipe.update(mode='quantiles', q=q)
        else:
            try:
                edges = [float(x.replace(',', '.').rstrip('.')) for x in re.split(r'[;\s]+|,\s+', (form.get('edges') or '').strip()) if x]
            except ValueError:
                return None, "Les bornes sont des nombres séparés par des espaces ou des points-virgules : 18 25 35 50 65."
            if not edges:
                return None, "Indiquez au moins une borne (par exemple 18 25 35 50 65)."
            recipe['edges'] = edges
    elif kind in ('formula', 'condition'):
        recipe['expression'] = (form.get('expression') or '').strip()
        if not recipe['expression']:
            return None, "Saisissez l'expression."
        if kind == 'formula':
            decimals = (form.get('decimals') or '').strip()
            if decimals:
                try:
                    recipe['decimals'] = max(0, min(int(decimals), 8))
                except ValueError:
                    return None, "Le nombre de décimales est un entier."
        else:
            recipe['yes'] = (form.get('yes') or '').strip() or 'Oui'
            recipe['no'] = (form.get('no') or '').strip() or 'Non'
    elif kind == 'date_part':
        recipe['part'] = form.get('part') if form.get('part') in dataset.DATE_PARTS else 'annee'
    else:
        return None, 'Genre de variable inconnu.'
    return recipe, None


def _recipe_summary(recipe, labels):
    """Phrase qui décrit une recette, pour la liste des variables créées."""
    src = labels.get(recipe.get('source')) or dataset.readable(recipe.get('source') or '')
    kind = recipe['kind']
    if kind == 'mapping':
        groups = sorted(set(recipe['map'].values()))
        return f"« {src} » regroupée : {len(recipe['map'])} modalité(s) en {len(groups)} groupe(s) ({', '.join(groups[:5])}{'…' if len(groups) > 5 else ''})"
    if kind == 'bins':
        if recipe.get('mode') == 'quantiles':
            return f"« {src} » en {recipe.get('q')} classes d'effectifs égaux"
        return f"« {src} » en classes aux bornes {', '.join(f'{e:g}' for e in recipe.get('edges', []))}"
    if kind == 'formula':
        return f"Calcul : {recipe.get('expression')}"
    if kind == 'condition':
        return f"« {recipe.get('yes') or 'Oui'} » si {recipe.get('expression')}, sinon « {recipe.get('no') or 'Non'} »"
    return f"{dataset.DATE_PARTS.get(recipe.get('part'), 'Partie')} de « {src} »"


def _column_digest(series, limit=8):
    """Résumé d'une colonne calculée : modalités et effectifs, ou statistiques, avec les valeurs manquantes."""
    n_missing = int(series.isna().sum())
    num = pd.to_numeric(series, errors='coerce')
    if series.notna().any() and num.notna().sum() >= 0.95 * series.notna().sum() and series.nunique() > 12:
        return {'kind': 'numeric', 'missing': n_missing, 'n': int(num.notna().sum()), 'mean': round(float(num.mean()), 2),
                'median': round(float(num.median()), 2), 'min': round(float(num.min()), 2), 'max': round(float(num.max()), 2)}
    counts = series.dropna().astype(str).value_counts()
    return {'kind': 'categorical', 'missing': n_missing, 'n': int(counts.sum()), 'distinct': int(len(counts)),
            'counts': [[str(k), int(v)] for k, v in counts.head(limit).items()]}


@app.route('/data/preparer')
def data_prepare():
    df = get_dataframe(full=True)
    if df is None:
        flash(_("Chargez d'abord des données."), 'warning')
        return redirect(url_for('analyse_donnees'))
    path = session['data_path']
    book = dataset.load_labels(path)
    labels = _data_var_labels(df)
    types = _var_types(df)
    created = {r['name'] for r in dataset.recipes(path)} | set(dataset.derived_names(path))
    base = [c for c in df.columns if c not in created and types.get(c) != 'technique']
    cat = {}
    for c in base:
        if types.get(c) in ('categorielle', 'binaire') and 1 < df[c].nunique() <= 60:
            cat[c] = [[raw, label, n] for raw, label, n in dataset.value_options(df[c], book, c)]
    num = {c: {'min': round(float(v.min()), 2), 'median': round(float(v.median()), 2), 'max': round(float(v.max()), 2)}
           for c in base if types.get(c) == 'continue' for v in [pd.to_numeric(df[c], errors='coerce').dropna()] if len(v)}
    dates = [c for c in base if types.get(c) == 'date']
    names = [{'name': str(c).split('/')[-1].split('!')[0], 'label': labels.get(c) or dataset.readable(c), 'type': types.get(c, '')} for c in base]
    errors = dataset.apply_recipes(df, path)[1]
    mine = []
    for r in dataset.recipes(path):
        mine.append({'name': r['name'], 'kind': dataset.RECIPE_LABELS.get(r['kind'], r['kind']), 'summary': _recipe_summary(r, labels),
                     'error': errors.get(r['name']), 'digest': _column_digest(df[r['name']]) if r['name'] in df.columns else None})
    old = [{'name': n, 'kind': 'Classes enregistrées (classification)', 'summary': 'Valeurs figées, issues d\'une classification', 'error': None,
            'digest': _column_digest(df[n]) if n in df.columns else None, 'legacy': True} for n in dataset.derived_names(path)]
    return render_template('data_prepare.html', cat=cat, num=num, dates=[{'name': c, 'label': labels.get(c) or dataset.readable(c)} for c in dates],
                           cat_labels={c: labels.get(c) or dataset.readable(c) for c in cat},
                           num_labels={c: labels.get(c) or dataset.readable(c) for c in num},
                           names=names, mine=mine + old, kinds=dataset.RECIPE_LABELS, date_parts=dataset.DATE_PARTS,
                           n=len(df), excluded_n=len(dataset.excluded_rows(path)),
                           excluded_note=dataset.excluded_info(path).get('note', ''))


@app.route('/data/preparer/apercu', methods=['POST'])
def data_prepare_preview():
    """Résultat d'une variable ou d'un filtre avant de l'enregistrer (JSON)."""
    df = get_dataframe(full=True)
    if df is None:
        return jsonify({'ok': False, 'error': 'Aucune donnée chargée.'})
    if request.form.get('kind') == 'filter':
        expression = (request.form.get('expression') or '').strip()
        try:
            lines = dataset.lines_matching(df, expression)
        except ValueError as e:
            return jsonify({'ok': False, 'error': str(e)})
        return jsonify({'ok': True, 'kind': 'filter', 'matching': len(lines), 'total': len(df)})
    recipe, error = _recipe_from_form(request.form)
    if error:
        return jsonify({'ok': False, 'error': error})
    try:
        column = dataset.compute_recipe(df, recipe)
    except (ValueError, KeyError, TypeError) as e:
        return jsonify({'ok': False, 'error': str(e)})
    return jsonify({'ok': True, **_column_digest(column)})


@app.route('/data/preparer/ajouter', methods=['POST'])
def data_prepare_add():
    df = get_dataframe(full=True)
    path = session.get('data_path')
    if df is None or not path:
        flash(_("Chargez d'abord des données."), 'warning')
        return redirect(url_for('analyse_donnees'))
    recipe, error = _recipe_from_form(request.form)
    if not error:
        try:
            dataset.compute_recipe(df, recipe)          # refusée ici plutôt qu'enregistrée en erreur
        except (ValueError, KeyError, TypeError) as e:
            error = str(e)
    if not error:
        ok, error = dataset.add_recipe(path, recipe, df.columns)
    if error:
        flash(error, 'danger')
    else:
        flash(_("Variable « %(name)s » créée : elle est disponible dans les statistiques, les croisements, les analyses multivariées et les rapports, "
              "et se recalcule pour les soumissions à venir.", name=recipe['name']), 'success')
    return redirect(url_for('data_prepare'))


@app.route('/data/preparer/supprimer', methods=['POST'])
def data_prepare_delete():
    path = session.get('data_path')
    name = request.form.get('name') or ''
    if path and (dataset.delete_recipe(path, name) or dataset.delete_derived(path, name)):
        flash(_("Variable « %(name)s » supprimée.", name=name), 'info')
    return redirect(url_for('data_prepare'))


@app.route('/data/preparer/filtrer', methods=['POST'])
def data_prepare_filter():
    """Garde (ou écarte) les lignes qui vérifient une condition, sans toucher au fichier : « Rétablir » remet tout."""
    df = get_dataframe(full=True)
    path = session.get('data_path')
    if df is None or not path:
        flash(_("Chargez d'abord des données."), 'warning')
        return redirect(url_for('analyse_donnees'))
    try:
        matching = set(dataset.lines_matching(df, (request.form.get('expression') or '').strip()))
    except ValueError as e:
        flash(str(e), 'danger')
        return redirect(url_for('data_prepare'))
    keep = request.form.get('mode') != 'ecarter'
    out = (set(range(1, len(df) + 1)) - matching) if keep else matching
    if keep and not matching:
        flash(_("Aucune ligne ne vérifie cette condition : le filtre garderait un jeu vide, il n'est donc pas appliqué."), 'warning')
        return redirect(url_for('data_prepare'))
    before = set(dataset.excluded_rows(path))
    total = dataset.set_excluded(path, before | out, note='filtre')
    flash(_("%(n_removed)s ligne(s) écartée(s) de l'analyse (%(n_remaining)s restent). Le fichier n'est pas modifié : « Rétablir » remet toutes les lignes.", n_removed=len(set(total) - before), n_remaining=len(df) - len(total)), 'success')
    return redirect(url_for('data_prepare'))


@app.context_processor
def _data_banner_context():
    """Nombre de lignes écartées de l'analyse, pour le bandeau des pages d'analyse."""
    path = session.get('data_path') if request else None
    try:
        return {'excluded_n': len(dataset.excluded_rows(path)) if path else 0}
    except Exception:
        return {'excluded_n': 0}


# ─── UPLOAD ───────────────────────────────────────────────────────────────────

@app.route('/upload', methods=['GET', 'POST'])
def upload():
    if request.method == 'POST':
        if 'file' not in request.files:
            flash(_('Aucun fichier sélectionné.'), 'danger')
            return redirect(request.url)
        f = request.files['file']
        if f.filename == '':
            flash(_('Aucun fichier sélectionné.'), 'danger')
            return redirect(request.url)
        if f and allowed_file(f.filename):
            fname = str(uuid.uuid4()) + '_' + secure_filename(f.filename)
            raw_path = os.path.join(app.config['UPLOAD_FOLDER'], fname)
            f.save(raw_path)
            try:
                # Load all sheets
                all_sheets = load_excel_sheets(raw_path)
                sheet_names = list(all_sheets.keys())
                session['sheet_names'] = sheet_names
                session['original_filename'] = f.filename

                # Main sheet (first)
                main_name = sheet_names[0]
                df_raw = all_sheets[main_name]
                df_clean = clean_kobo_dataframe(df_raw, keep_meta_cols=MS_KEEP_COLS)      # _uuid : repérer une soumission en double

                # Save cleaned main sheet
                base = fname.rsplit('.', 1)[0]
                clean_path = os.path.join(
                    app.config['UPLOAD_FOLDER'], f'clean_{base}.xlsx')
                df_clean.to_excel(clean_path, index=False, engine='openpyxl')
                session['data_path'] = clean_path
                _reset_analysis_state()
                session['data_meta'] = summarize_dataframe(df_clean)
                session['data_meta']['sheet_name'] = main_name

                # Save child sheet if exists
                if len(sheet_names) > 1:
                    df_child = all_sheets[sheet_names[1]]
                    df_child_clean = clean_kobo_dataframe(df_child)
                    child_path = os.path.join(
                        app.config['UPLOAD_FOLDER'], f'child_{base}.xlsx')
                    df_child_clean.to_excel(child_path, index=False, engine='openpyxl')
                    session['child_path'] = child_path
                    session['data_meta']['has_child_sheet'] = True
                    session['data_meta']['child_sheet_name'] = sheet_names[1]
                    session['data_meta']['n_child'] = len(df_child_clean)
                else:
                    session['data_meta']['has_child_sheet'] = False

                flash(
                    _('Fichier chargé avec succès — %(n_hh)s ménages × '
                      '%(n_vars)s variables analysables.',
                      n_hh=len(df_clean), n_vars=len(df_clean.columns)),
                    'success')
                return redirect(url_for('data_preview'))
            except Exception as e:
                flash(_('Erreur lors du chargement : %(error)s', error=str(e)), 'danger')
        else:
            flash(_('Format non supporté. Utilisez .xlsx ou .xls'), 'danger')
        return redirect(url_for('upload'))
    return render_template('upload.html')


def _phakts_libelle_from_code(col: str) -> str:
    """
    Reconstruit un libellé lisible à partir d'un nom de colonne PHAKTS.
    Ex.: 'Statut_Matrimonial__X!1*1Statut_Matrimonial_' → 'Statut Matrimonial'.
    Si le nom n'est pas codifié PHAKTS, renvoie le nom sans suffixe technique.
    """
    if not col:
        return ''
    s = str(col).strip()
    # Retire le suffixe PHAKTS (__TYPE...)
    base = s.split('__', 1)[0] if '__' in s else s
    # Retire un éventuel suffixe binaire « parent/enfant »
    base = base.split('/')[-1]
    return base.replace('_', ' ').strip()


def _extract_modalites(series, typ: str, max_items: int = 20, names=None) -> str:
    """
    Extrait les modalités/valeurs typiques d'une variable, sous une forme
    compacte adaptée à un questionnaire imprimé.
      - catégorielle / binaire : « Modalité1, Modalité2, … » (max 20)
      - continue : « plage : min – max »
      - date : « plage : min – max »
      - texte_libre : « (texte libre) »
    """
    try:
        s = series.dropna()
        if s.empty:
            return ''
        if typ in ('categorielle', 'binaire'):
            # binaire 0/1 → Oui/Non
            try:
                import pandas as pd
                num = pd.to_numeric(s, errors='raise')
                if set(num.unique()).issubset({0, 1, 0.0, 1.0}):
                    return 'Oui ; Non'
            except Exception:
                pass
            vals = [str(v).strip() for v in s.astype(str).value_counts().index[:max_items]]
            vals = [(names or {}).get(v) or v for v in vals]       # libellés de l'XLSForm quand il est joint
            extra = '' if len(set(s.astype(str))) <= max_items else f' (+{len(set(s.astype(str)))-max_items} autres)'
            return ' ; '.join(vals) + extra
        if typ == 'continue':
            import pandas as pd
            num = pd.to_numeric(s, errors='coerce').dropna()
            if num.empty:
                return ''
            return f'plage : {round(float(num.min()), 2)} – {round(float(num.max()), 2)}'
        if typ == 'date':
            try:
                import pandas as pd
                dt = pd.to_datetime(s, errors='coerce').dropna()
                if dt.empty:
                    return ''
                return f'plage : {dt.min().strftime("%Y-%m-%d")} – {dt.max().strftime("%Y-%m-%d")}'
            except Exception:
                return ''
        return '(texte libre)'
    except Exception:
        return ''


_VAR_TYPE_LABELS = {
    'categorielle': 'Choix unique / multiple',
    'continue':     'Numérique',
    'binaire':      'Booléen (Oui/Non)',
    'date':         'Date',
    'texte_libre':  'Texte libre',
    'identifiant':  'Identifiant',
    'technique':    'Technique (ignorée)',
}


def _build_var_types_table(df) -> list:
    """
    Dictionnaire des variables : { variable, libellé et sa source, type (détecté ou choisi), modalités sous leur vrai nom,
    effectifs, règles du formulaire }. Le libellé est celui de l'utilisateur (conservé avec le jeu), sinon la question de
    l'XLSForm joint, sinon le radical du code PHAKTS.
    """
    path = session.get('data_path')
    book = dataset.load_labels(path) if path else None
    form = (dataset.load_form(path) if path else None) or {}
    questions = {q['name']: q for q in form.get('questions', [])}
    overrides = dataset.type_overrides(path)
    types = _var_types(df)
    detected = dataset.analysis_var_types(df)
    from_form = dataset.column_labels(df.columns, book) if book else {}
    legacy = {c: v for c, v in (session.get('var_labels') or {}).items() if v}
    mine = dataset.user_labels(path)
    rows = []
    n = len(df)
    for i, (col, typ) in enumerate(types.items(), start=1):
        n_miss = int(df[col].isna().sum())
        custom = (mine.get(col) or legacy.get(col) or '').strip()
        base = from_form.get(col) or _phakts_libelle_from_code(col)
        q = questions.get(str(col).split('/')[-1].split('!')[0], {})
        rows.append({
            'idx': i,
            'variable': col,
            'libelle': custom or base,
            'libelle_auto': base,
            'is_custom': bool(custom),
            'source': 'utilisateur' if custom else ('XLSForm' if from_form.get(col) else 'automatique'),
            'modalites': _extract_modalites(df[col], typ, names=dataset.choice_names(col, book) if book else None),
            'type': typ,
            'type_detected': detected.get(col, typ),
            'type_forced': col in overrides,
            'section': dataset.section_of(col),
            'required': bool(q.get('required')),
            'relevant': q.get('relevant') or '',
            'constraint': q.get('constraint') or '',
            'n_obs': int(n - n_miss),
            'n_manq': n_miss,
            'pct_manq': round(n_miss / n * 100, 1) if n else 0,
        })
    return rows


@app.route('/api/var-label', methods=['POST'])
def save_var_label():
    """Enregistre le libellé d'une variable : il est conservé avec le jeu de données (et repris dans les analyses, les rapports et
    le questionnaire exporté). Un libellé vide revient à la question du formulaire ou au nom mis en forme."""
    data = request.get_json(silent=True) or request.form
    var = (data.get('variable') or '').strip()
    label = (data.get('label') or '').strip()
    if not var:
        return jsonify({'error': "variable requis"}), 400
    path = session.get('data_path')
    if path:
        dataset.set_user_label(path, var, label)
    labels = dict(session.get('var_labels', {}) or {})
    labels.pop(var, None)                       # l'ancien stockage en session cède la place à celui du jeu
    session['var_labels'] = labels
    return jsonify({'ok': True, 'variable': var, 'label': label[:500]})


@app.route('/api/var-type', methods=['POST'])
def save_var_type():
    """Corrige le type d'une variable (catégorielle, continue, binaire, date, identifiant, texte libre, technique) pour toutes les
    analyses. Un type vide revient au type détecté."""
    data = request.get_json(silent=True) or request.form
    var = (data.get('variable') or '').strip()
    kind = (data.get('type') or '').strip()
    path = session.get('data_path')
    if not var or not path:
        return jsonify({'error': 'variable ou jeu de données manquant'}), 400
    if kind and kind not in dataset.TYPE_CHOICES:
        return jsonify({'error': 'type inconnu'}), 400
    dataset.set_type_override(path, var, kind)
    _reset_analysis_state()                     # les variables choisies pour l'ancien type n'ont plus forcément de sens
    return jsonify({'ok': True, 'variable': var, 'type': kind or None})


_FLAGS_CACHE = {}
_FLAGS_TTL = 90


def _line_flags():
    """{ligne: [constats de validation]} du jeu chargé. Gardé 90 secondes : la table et la fiche le réclament à chaque page."""
    path = session.get('data_path')
    if not path:
        return {}
    key = dataset.signature(path)
    hit = _FLAGS_CACHE.get(key)
    if hit and time.time() - hit[0] < _FLAGS_TTL:
        return hit[1]
    df = get_dataframe(full=True)
    if df is None:
        return {}
    try:
        flags = preview.flags_by_line(_validation_compute(df, _validation_survey_key(), {})[0])
    except Exception:
        return {}
    _cache_put(_FLAGS_CACHE, key, (time.time(), flags), limit=3)
    return flags


def _preview_args(df):
    """Paramètres de la table d'aperçu (identiques pour la page, l'export et la fiche) : (colonnes, recherche, filtres, lignes, tri, sens)."""
    cols = request.args.get('cols')
    try:
        columns = [c for c in json.loads(cols) if c in df.columns] if cols else None
    except ValueError:
        columns = None
    try:
        filters = json.loads(request.args.get('f') or '{}')
        filters = {k: str(v) for k, v in filters.items()} if isinstance(filters, dict) else {}
    except ValueError:
        filters = {}
    lines = None
    if request.args.get('lines'):
        lines = {int(x) for x in re.findall(r'\d+', request.args['lines'])}
    only = request.args.get('flagged')
    if only in ('1', 'erreur'):
        flagged = {line for line, fl in _line_flags().items()
                   if preview.row_severity(fl) and (only == '1' or preview.row_severity(fl) == 'erreur')}
        lines = flagged if lines is None else lines & flagged
    return (columns, request.args.get('q', ''), filters, lines, request.args.get('sort') or None,
            request.args.get('dir', 'asc') != 'desc')


def _preview_frame():
    """Jeu de l'aperçu : toutes les lignes (même celles écartées de l'analyse), modalités sous leur nom, choix multiples éclatés."""
    return get_dataframe(full=True, display=True)


@app.route('/data/rows')
def data_rows():
    """Une page de lignes du jeu chargé (JSON) : recherche, tri, filtres par colonne, colonnes choisies, pagination."""
    df = _preview_frame()
    if df is None:
        return jsonify({'error': 'Aucune donnée chargée.'}), 400
    path = session.get('data_path')
    columns, search, filters, lines, sort, ascending = _preview_args(df)
    try:
        page, per_page = int(request.args.get('page', 1)), int(request.args.get('per_page', 25))
    except ValueError:
        page, per_page = 1, 25
    types = _var_types(df)
    out = preview.query(df, columns, search, filters, lines, sort, ascending, page, per_page, key=dataset.signature(path), types=types)
    labels = _data_var_labels(df)
    flags = _line_flags() if request.args.get('marks', '1') == '1' else {}
    excluded = set(dataset.excluded_rows(path))
    for row in out['rows']:
        row['severity'] = preview.row_severity(flags.get(row['line']))
        row['excluded'] = row['line'] in excluded
    out['columns'] = [{'name': c, 'label': labels.get(c) or dataset.readable(c), 'type': types.get(c, '')} for c in out['columns']]
    return jsonify(out)


@app.route('/data/rows.csv')
def data_rows_csv():
    """La vue filtrée et triée (toutes les lignes retenues, colonnes choisies) au format CSV."""
    df = _preview_frame()
    if df is None:
        flash(_("Veuillez d'abord importer un fichier."), 'warning')
        return redirect(url_for('upload'))
    columns, search, filters, lines, sort, ascending = _preview_args(df)
    cols, rows = preview.full_view(df, columns, search, filters, lines, sort, ascending, key=dataset.signature(session['data_path']),
                                   types=_var_types(df))
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(['N° ligne'] + cols)
    for row in rows:
        writer.writerow([row['line']] + row['cells'])
    fname = (session.get('original_filename', 'donnees') or 'donnees').rsplit('.', 1)[0]
    resp = Response('﻿' + buf.getvalue(), mimetype='text/csv; charset=utf-8')
    resp.headers['Content-Disposition'] = f'attachment; filename="{fname}_vue.csv"'
    return resp


@app.route('/data/row/<int:line>')
def data_row(line):
    """Fiche d'une soumission (JSON) : ses réponses par section et les anomalies relevées à la validation."""
    df = _preview_frame()
    if df is None:
        return jsonify({'error': 'Aucune donnée chargée.'}), 400
    path = session.get('data_path')
    out = preview.card(df, line, _data_var_labels(df), _line_flags(), _var_types(df), excluded=line in dataset.excluded_rows(path))
    if out is None:
        return jsonify({'error': f"La ligne {line} n'existe pas (le jeu en compte {len(df)})."}), 404
    return jsonify(out)


@app.route('/data/row/<int:line>/exclude', methods=['POST'])
def data_row_exclude(line):
    """Écarte (ou rétablit) une ligne de l'analyse, depuis sa fiche. Le fichier n'est pas modifié."""
    path = session.get('data_path')
    df = get_dataframe(full=True)
    if not path or df is None or not 1 <= line <= len(df):
        return jsonify({'error': 'ligne introuvable'}), 404
    current = set(dataset.excluded_rows(path))
    if request.form.get('action') == 'restore' or (request.get_json(silent=True) or {}).get('action') == 'restore':
        current.discard(line)
    else:
        current.add(line)
    dataset.set_excluded(path, current, note='fiche')
    return jsonify({'ok': True, 'excluded': line in current, 'n_excluded': len(current)})


@app.route('/data/preview')
def data_preview():
    df = get_dataframe(full=True)
    if df is None:
        flash(_('Veuillez d\'abord importer un fichier.'), 'warning')
        return redirect(url_for('upload'))
    path = session.get('data_path')
    var_types = _var_types(df)
    var_table = _build_var_types_table(df)
    bin_groups = detect_binary_groups(df)
    meta = session.get('data_meta', {})
    shown = _preview_frame()
    labels = _data_var_labels(shown)
    grid = {
        'catalog': preview.column_catalog(shown, labels, _var_types(shown)),
        'default': preview.default_columns(shown, _var_types(shown)),
        'per_page': list(preview.PER_PAGE_CHOICES),
        'storage': dataset.signature(path)[0].rsplit('/', 1)[-1],
        'line': request.args.get('ligne', type=int),
    }

    # Child sheet preview
    child_preview = None
    child_meta = {}
    if session.get('child_path') and os.path.exists(session['child_path']):
        df_child = pd.read_excel(session['child_path'])
        child_preview = df_child.head(20).to_html(
            classes='table table-sm table-striped table-hover',
            border=0, index=False, na_rep='—')
        child_meta = {'n': len(df_child), 'cols': len(df_child.columns)}

    return render_template('data_preview.html',
                           grid=grid, columns=df.columns.tolist(),
                           var_types=var_types, var_table=var_table,
                           type_choices=dataset.TYPE_CHOICES,
                           has_form=bool(dataset.load_form(path)),
                           excluded_n=len(dataset.excluded_rows(path)),
                           meta=meta, shape=df.shape,
                           bin_groups=bin_groups,
                           child_preview=child_preview, child_meta=child_meta)


@app.route('/data/var-types.xlsx')
def export_var_types_xlsx():
    """
    Export XLSX = vrai questionnaire reconstruit à partir des données.
    Feuille 1 « Questionnaire » : N° / Variable / Question / Type / Modalités attendues /
    Obs. valides / Manquantes / % manq.
    Feuille 2 « Métadonnées » : nom du fichier, taille, date d'export.
    """
    df = get_dataframe(full=True)
    if df is None:
        flash(_("Veuillez d'abord importer un fichier."), 'warning')
        return redirect(url_for('upload'))
    rows = _build_var_types_table(df)
    TYPE_LABEL = _VAR_TYPE_LABELS
    has_form = any(r['required'] or r['relevant'] or r['constraint'] for r in rows)
    table = pd.DataFrame([{
        'N°': r['idx'],
        'Section': r['section'],
        'Variable (code)': r['variable'],
        'Question / Libellé': r['libelle'],
        'Source du libellé': r['source'],
        'Type': TYPE_LABEL.get(r['type'], r['type']),
        'Modalités attendues': r['modalites'],
        **({'Obligatoire': 'oui' if r['required'] else '', "Condition d'affichage": r['relevant'], 'Contrainte': r['constraint']}
           if has_form else {}),
        'Obs. valides': r['n_obs'],
        'Manquantes': r['n_manq'],
        '% manquantes': r['pct_manq'],
    } for r in rows])

    meta = pd.DataFrame([
        ['Fichier source',  session.get('original_filename', '')],
        ['Nb. observations', int(len(df))],
        ['Nb. variables',    int(df.shape[1])],
        ['Date d\'export',   pd.Timestamp.now().strftime('%Y-%m-%d %H:%M')],
    ], columns=['Indicateur', 'Valeur'])

    from io import BytesIO
    from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
    buf = BytesIO()
    with pd.ExcelWriter(buf, engine='openpyxl') as writer:
        table.to_excel(writer, index=False, sheet_name='Questionnaire')
        meta.to_excel(writer, index=False, sheet_name='Métadonnées')

        # Mise en forme feuille « Questionnaire »
        ws = writer.sheets['Questionnaire']
        header_font = Font(bold=True, color='FFFFFF', size=11)
        header_fill = PatternFill('solid', fgColor='1A5276')
        thin = Side(border_style='thin', color='BDC3C7')
        border = Border(left=thin, right=thin, top=thin, bottom=thin)

        for cell in ws[1]:
            cell.font = header_font
            cell.fill = header_fill
            cell.alignment = Alignment(horizontal='center', vertical='center', wrap_text=True)
            cell.border = border

        for col_idx, col_cells in enumerate(ws.columns, start=1):
            max_len = 0
            for c in col_cells:
                if c.value is not None:
                    L = len(str(c.value))
                    if L > max_len: max_len = L
                if c.row > 1:
                    c.alignment = Alignment(vertical='top', wrap_text=True)
                    c.border = border
            ws.column_dimensions[col_cells[0].column_letter].width = min(max(12, max_len + 2), 60)
        ws.row_dimensions[1].height = 30

        # Feuille Métadonnées : entête simple
        ws2 = writer.sheets['Métadonnées']
        for cell in ws2[1]:
            cell.font = Font(bold=True)
            cell.fill = PatternFill('solid', fgColor='E8EAF0')

    buf.seek(0)
    fname = (session.get('original_filename', 'donnees') or 'donnees').rsplit('.', 1)[0]
    return send_file(buf, as_attachment=True,
                      download_name=f'{fname}_questionnaire.xlsx',
                      mimetype='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')


@app.route('/data/var-types.csv')
def export_var_types_csv():
    """Même questionnaire reconstruit que export_var_types_xlsx(), au format
    CSV — demandé en plus du XLSX (certains outils/habitudes d'équipe
    préfèrent le CSV, ex. réimport dans un autre logiciel)."""
    df = get_dataframe(full=True)
    if df is None:
        flash(_("Veuillez d'abord importer un fichier."), 'warning')
        return redirect(url_for('upload'))
    rows = _build_var_types_table(df)
    has_form = any(r['required'] or r['relevant'] or r['constraint'] for r in rows)

    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(['N°', 'Section', 'Variable (code)', 'Question / Libellé', 'Source du libellé', 'Type', 'Modalités attendues']
                    + (['Obligatoire', "Condition d'affichage", 'Contrainte'] if has_form else [])
                    + ['Obs. valides', 'Manquantes', '% manquantes'])
    for r in rows:
        writer.writerow([r['idx'], r['section'], r['variable'], r['libelle'], r['source'],
                          _VAR_TYPE_LABELS.get(r['type'], r['type']), r['modalites']]
                        + ([('oui' if r['required'] else ''), r['relevant'], r['constraint']] if has_form else [])
                        + [r['n_obs'], r['n_manq'], r['pct_manq']])

    fname = (session.get('original_filename', 'donnees') or 'donnees').rsplit('.', 1)[0]
    resp = Response(buf.getvalue(), mimetype='text/csv; charset=utf-8')
    resp.headers['Content-Disposition'] = f'attachment; filename="{fname}_questionnaire.csv"'
    return resp


@app.route('/data/export.xlsx')
def export_data_xlsx():
    """Export du jeu de données chargé tel quel (toutes les lignes, pas
    seulement l'aperçu des 20 premières affiché sur /data/preview) — par
    opposition à var-types.xlsx qui exporte le QUESTIONNAIRE reconstruit,
    pas les données."""
    df = get_dataframe(full=True)
    if df is None:
        flash(_("Veuillez d'abord importer un fichier."), 'warning')
        return redirect(url_for('upload'))
    buf = io.BytesIO()
    with pd.ExcelWriter(buf, engine='openpyxl') as writer:
        df.to_excel(writer, index=False, sheet_name='Données')
    buf.seek(0)
    fname = (session.get('original_filename', 'donnees') or 'donnees').rsplit('.', 1)[0]
    return send_file(buf, as_attachment=True,
                      download_name=f'{fname}_donnees.xlsx',
                      mimetype='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')


@app.route('/data/export.csv')
def export_data_csv():
    """Export CSV du jeu de données chargé tel quel — voir export_data_xlsx()."""
    df = get_dataframe(full=True)
    if df is None:
        flash(_("Veuillez d'abord importer un fichier."), 'warning')
        return redirect(url_for('upload'))
    fname = (session.get('original_filename', 'donnees') or 'donnees').rsplit('.', 1)[0]
    resp = Response(df.to_csv(index=False), mimetype='text/csv; charset=utf-8')
    resp.headers['Content-Disposition'] = f'attachment; filename="{fname}_donnees.csv"'
    return resp


@app.route('/data/export.<any(sav, dta):fmt>')
def export_data_stat(fmt):
    """Export SPSS (.sav) ou Stata (.dta) avec libellés de variables et de
    modalités — voir modules/stat_export.py. Pour un formulaire Kobo, les
    libellés des questions et des choix sont relus dans le formulaire."""
    df = get_dataframe(full=True)
    if df is None:
        flash(_("Veuillez d'abord charger des données (KoboToolbox ou fichier)."), 'warning')
        return redirect(url_for('analyse_donnees'))
    kobo = {}
    meta = session.get('data_meta') or {}
    if meta.get('source') == 'KoboToolbox' and session.get('kobo_uid') and session.get('kobo_token'):
        kobo = stat_export.kobo_dictionary(get_asset_structure(
            session['kobo_token'], session['kobo_uid'], instance=session.get('kobo_instance')))
    try:
        content = stat_export.export(df, fmt, kobo=kobo, user_labels=_data_var_labels(df),
                                     note=_current_factum(df))
    except ImportError:
        flash(_("Export indisponible : le module pyreadstat n'est pas installé sur ce serveur."), 'danger')
        return redirect(url_for('data_preview'))
    fname = (session.get('original_filename', 'donnees') or 'donnees').rsplit('.', 1)[0]
    return send_file(io.BytesIO(content), as_attachment=True, download_name=f'{fname}.{fmt}',
                     mimetype='application/x-spss-sav' if fmt == 'sav' else 'application/x-stata-dta')


@app.route('/data/reset')
def reset_data():
    # Ne purge que les fichiers propres à CETTE session (data_path,
    # child_path) — jamais le cache de Complétude nationale, désormais un
    # fichier CANONIQUE partagé (voir modules/completude_cache.py), tenu à
    # jour par le timer systemd pour tout le monde : un « Effacer mes
    # données » individuel ne doit jamais faire disparaître le calcul des
    # AUTRES utilisateurs.
    for key in ['data_path', 'child_path']:
        path = session.get(key)
        if path and os.path.exists(path):
            try:
                os.remove(path)
            except Exception:
                pass
    session.clear()
    flash(_('Données effacées.'), 'info')
    return redirect(url_for('index'))


# ─── ASSISTANT IA D'ANALYSE (SPAD AI COPILOT) ──────────────────────────────
# La clé API Anthropic n'est jamais lue depuis ni écrite dans la session
# utilisateur (voir modules/ai_assistant.py::get_api_key()) — même
# convention que modules/ai_form_assist.py (Suivi multi-formulaires) :
# uniquement ANTHROPIC_API_KEY côté serveur. Un cookie de session Flask
# n'est ici que signé, pas chiffré (et aucun backend de session serveur
# n'est configuré) : y stocker une clé API la laisserait lisible en clair
# depuis le navigateur de l'utilisateur.
@app.route('/ai-assistant')
def ai_assistant_view():
    df = get_dataframe()
    has_data = df is not None
    meta = session.get('data_meta', {})
    cached = _load_completude_cache()
    has_api_key = ai_assistant.is_available()

    return render_template(
        'ai_assistant.html',
        has_data=has_data,
        meta=meta,
        has_api_key=has_api_key,
        completude_cached=bool(cached),
    )


@app.route('/api/ai/chat', methods=['POST'])
def api_ai_chat():
    payload = request.get_json() or {}
    message = payload.get('message', '').strip()
    history = payload.get('history', [])

    if not message:
        return jsonify({'success': False, 'error': "Message vide."}), 400

    df = get_dataframe()
    cached = _load_completude_cache()

    res = ai_assistant.ask_ai(
        user_prompt=message,
        conversation_history=history,
        df=df,
        completude_data=cached,
    )
    return jsonify(res)


@app.route('/api/phakts-agent', methods=['POST'])
def api_phakts_agent():
    """Relais serveur-à-serveur vers l'Agent IA PHAKTS de PHAKTS Studio
    (api/server.js, route /api/agent) — jamais de token côté navigateur
    (voir _phakts_studio_internal_url() et inject_phakts_agent_available()
    ci-dessus). Contrat volontairement identique à /api/ai/chat
    (message + history) pour que le widget flottant de base.html réutilise
    le même JS que ai_assistant.html, qui gère déjà ce même genre d'échange.
    autoSave toujours forcé à False : pas d'écriture silencieuse dans le DPF
    depuis ce point d'entrée satellite (portée volontairement conservatrice
    pour cette première version)."""
    payload = request.get_json() or {}
    message = (payload.get('message') or '').strip()
    history = payload.get('history', [])

    if not message:
        return jsonify({'success': False, 'error': "Message vide."}), 400

    token = os.environ.get('PHAKTS_API_TOKEN')
    if not token:
        return jsonify({
            'success': False,
            'needs_config': True,
            'error': "Agent IA PHAKTS non configuré sur ce serveur (variable PHAKTS_API_TOKEN absente).",
        })

    cleaned_history = [
        {'role': m.get('role'), 'content': str(m.get('content', ''))}
        for m in (history if isinstance(history, list) else [])
        if isinstance(m, dict) and m.get('role') in ('user', 'assistant') and m.get('content')
    ]
    messages = cleaned_history + [{'role': 'user', 'content': message}]

    try:
        resp = requests.post(
            f'{_phakts_studio_internal_url()}/api/agent',
            headers={'Authorization': f'Bearer {token}', 'Content-Type': 'application/json'},
            json={'messages': messages, 'autoSave': False},
            timeout=30,
        )
    except requests.RequestException:
        return jsonify({'success': False, 'error': "Agent IA PHAKTS indisponible pour le moment."})

    if not resp.ok:
        try:
            err = resp.json().get('error')
        except ValueError:
            err = None
        return jsonify({'success': False, 'error': err or f"Erreur serveur Agent IA PHAKTS ({resp.status_code})."})

    try:
        data = resp.json()
    except ValueError:
        return jsonify({'success': False, 'error': "Réponse illisible de l'Agent IA PHAKTS."})

    reply = str(data.get('reply') or '')
    # Retire le bloc ```json ... ``` (codifications structurées, extraites
    # séparément dans "items" ci-dessous) du texte affiché — même principe
    # que _stripJson côté PHAKTS Studio (PHAKTS·STUDIO.html), fait ici côté
    # serveur pour garder le JS du widget minimal.
    clean_reply = re.sub(r'```json\s*[\s\S]*?```', '', reply).strip()
    items = data.get('items') if isinstance(data.get('items'), list) else []

    return jsonify({'success': True, 'response': clean_reply or reply, 'items': items})


@app.route('/api/ai/quick-analysis', methods=['POST'])
def api_ai_quick_analysis():
    payload = request.get_json() or {}
    analysis_type = payload.get('type', 'summary')

    df = get_dataframe()
    cached = _load_completude_cache()

    res = ai_assistant.generate_quick_analysis(
        analysis_type=analysis_type,
        df=df,
        completude_data=cached,
    )
    return jsonify(res)


def _diagnostic_inputs():
    """Ce que le diagnostic lit : les valeurs brutes de TOUT ce qui a été collecté (lignes écartées comprises), les types et libellés
    de l'utilisateur, le formulaire joint et le résultat de la validation. Partagé par la page et les rapports, pour qu'ils disent
    la même chose. None sans données."""
    df = get_dataframe(full=True)
    if df is None:
        return None
    return {'df': df, 'types': _var_types(df), 'labels': _data_var_labels(df),
            'form': dataset.load_form(session.get('data_path')),
            'validation': _validation_compute(df, _validation_survey_key(), {})[0]}


@app.route('/data/raw')
def raw_data():
    """Diagnostic des données : ces données sont-elles en état d'être analysées ? (voir modules/raw_analysis.py)"""
    inputs = _diagnostic_inputs()
    if inputs is None:
        return redirect(url_for('upload'))
    df, types, labels, form, validation = (inputs[k] for k in ('df', 'types', 'labels', 'form', 'validation'))
    path = session.get('data_path')
    shown = choice_labels.relabel_frame(df, dataset.load_labels(path), _ms_uid_names())

    diagnostic = systematic_analysis(df, types, form, validation, labels)
    profile = {'rows': diagnostic['missing']['rows']}
    return render_template('raw_data.html',
                           overview=overview_stats(df, types),
                           diagnostic=diagnostic, quality=diagnostic['quality'],
                           variables=variable_profile(df, shown, types, labels, profile),
                           chart_quality=data_quality_gauge(diagnostic['quality']),
                           chart_composition=composition_chart(diagnostic),
                           chart_miss=missing_bar_chart(df, profile),
                           chart_heat=missing_heatmap(df),
                           chart_distrib=distributions_chart(df, types),
                           chart_corr=correlation_matrix(df, types),
                           has_form=bool(form), n_excluded=len(dataset.excluded_rows(path)),
                           meta=session.get('data_meta', {}))


def _validation_survey_key():
    """Enquête à laquelle se rattachent les règles de validation : le formulaire
    Kobo chargé, sinon le fichier importé."""
    meta = session.get('data_meta') or {}
    if meta.get('source') == 'KoboToolbox' and session.get('kobo_uid'):
        return 'kobo:' + session['kobo_uid']
    return 'fichier:' + (session.get('original_filename') or '')


_KOBO_VALIDATION_CACHE = {}     # uid -> (heure, DataFrame) : évite de recharger le formulaire à chaque règle ajoutée
_KOBO_VALIDATION_TTL = 300


def _kobo_df_for_validation(uid):
    """Données d'un formulaire Kobo chargées à la demande (jamais en tâche de
    fond : le suivi multi-formulaires ne lit que les compteurs)."""
    token = session.get('kobo_token')
    if not token:
        flash(_("Connectez-vous à KoboToolbox pour contrôler ce formulaire."), 'warning')
        return None
    now = time.time()
    with _MS_CACHE_LOCK:
        hit = _KOBO_VALIDATION_CACHE.get(uid)
    if hit and now - hit[0] < _KOBO_VALIDATION_TTL:
        return hit[1]
    res = kobo_load_data(token, uid, instance=session.get('kobo_instance') or None, keep_meta_cols=MS_KEEP_COLS)
    if not res.get('success'):
        flash(_("Chargement KoboToolbox : %(error)s", error=res.get('error', 'erreur')), 'danger')
        return None
    _cache_put(_KOBO_VALIDATION_CACHE, uid, (now, res['df']), limit=3)
    return res['df']


def _validation_context():
    """(données, clé d'enquête, nom, arguments d'URL) de la page de validation.
    Trois sources : une enquête de la pile multi-enquête (?ms=N), un formulaire
    KoboToolbox suivi (?uid=…) ou, sans paramètre, l'enquête chargée."""
    ms = (request.values.get('ms') or '').strip()
    uid = (request.values.get('uid') or '').strip()
    if ms != '':
        try:
            idx = int(ms)
            entry = (session.get('multi_surveys', []) or [])[idx]
        except (ValueError, IndexError):
            return None, None, '', {'ms': ms}
        path = entry.get('path') or ''
        df = _read_cached_excel(path) if os.path.exists(path) else None
        return df, _ms_key(entry), entry.get('name') or '', {'ms': idx}
    if uid:
        tracked = next((t for t in kobo_track.list_tracked() if t.get('uid') == uid), None)
        return _kobo_df_for_validation(uid), 'kobo:' + uid, (tracked or {}).get('name') or uid, {'uid': uid}
    meta = session.get('data_meta') or {}
    return (get_dataframe(full=True), _validation_survey_key(),
            meta.get('name') or session.get('original_filename') or '', {})


def _validation_back(args):
    """Page d'où l'on vient : pile multi-enquête, suivi multi-formulaires ou hub d'analyse."""
    if 'ms' in args:
        return url_for('multi_survey'), "Analyse multi-enquête"
    if 'uid' in args:
        return url_for('suivi'), 'Suivi multi-formulaires'
    return url_for('analyse_donnees'), "Analyse de données"


def _study_rule_key(df, key):
    """Clé des règles qui valent pour TOUTES les vagues d'une étude (même entête, même juridiction, même sujet de Factum :
    l'étude CAP Tabac de 2023 et celle de 2025 partagent leurs règles). None si l'enquête n'a pas de Factum valide."""
    fac = study_factum.get_for_survey(key) or (study_factum.from_dataframe(df) if df is not None else '')
    parsed = study_factum.parse(fac) if fac else None
    if parsed and parsed['valid']:
        p = parsed['parts']
        return f"etude:{p['entete']}__{p['juridiction']}__{p['sujet']}"
    return None


def _validation_form(args):
    """Définition du formulaire pour contrôler les réponses : jointe aux données chargées (XLSForm ou Kobo), ou lue sur
    Kobo pour un formulaire suivi. None sans formulaire."""
    if 'ms' in args:
        return None
    if 'uid' in args:
        if not session.get('kobo_token'):
            return None
        try:
            return xlsform_checks.from_structure(get_asset_structure(session['kobo_token'], args['uid'],
                                                                      instance=session.get('kobo_instance') or None))
        except Exception:
            return None
    path = session.get('data_path')
    return dataset.load_form(path) if path else None


def _validation_compute(df, key, args):
    """(résultat, règles appliquées, clé d'étude, formulaire) : règles de l'enquête et de son étude, contrôles du formulaire."""
    study = _study_rule_key(df, key)
    rules = validation_rules.list_rules([key, study])
    form = _validation_form(args)
    extra = xlsform_checks.run_checks(df, form) if form else []
    return validation_rules.run_validation(df, rules, extra), rules, study, form


@app.route('/qualite/validation')
def validation_donnees():
    df, key, name, args = _validation_context()
    if df is None:
        if not session.get('_flashes'):     # un message précis a déjà été posté (Kobo absent, échec de chargement)
            flash(_("La validation porte sur les données d'une enquête : chargez-les d'abord (formulaire KoboToolbox ou fichier Excel)."), 'warning')
        return redirect(_validation_back(args)[0])
    result, rules, study, form = _validation_compute(df, key, args)
    candidates = validation_rules.group_candidates(df)
    par = request.args.get('par') or (candidates[0][0] if candidates else None)
    summary = validation_rules.summary_by(df, result, par) if par in df.columns else None
    back_url, back_label = _validation_back(args)
    path = session.get('data_path')
    return render_template('validation.html',
                           result=result, rules=rules, columns=list(df.columns),
                           symboles=validation_rules.OPERATEUR_SYMBOLES,
                           dataset_name=name, ctx_args=args,
                           back_url=back_url if args else None, back_label=back_label,
                           study_key=study, has_form=bool(form), n_form_questions=len(form['questions']) if form else 0,
                           candidates=candidates, par=par, par_kind=next((k for c, k in candidates if c == par), 'lieu'), summary=summary, labels=_data_var_labels(df) if not args else {},
                           can_exclude=not args and bool(path), excluded_n=len(dataset.excluded_rows(path)) if (path and not args) else 0)


@app.route('/qualite/validation/regles', methods=['POST'])
def validation_regle_ajouter():
    df, key, name, args = _validation_context()
    form = request.form
    operateur = form.get('operateur')
    scope_key = _study_rule_key(df, key) if (form.get('portee') == 'etude' and df is not None) else None
    target = scope_key or key
    if operateur == 'unique':
        ok, err = validation_rules.add_rule(target, '|'.join(form.getlist('cles')), 'unique', '', False,
                                            form.get('libelle'), session.get('username') or '')
    else:
        droite_est_variable = form.get('type_droite') == 'variable'
        ok, err = validation_rules.add_rule(
            target, form.get('gauche'), operateur,
            form.get('droite_variable') if droite_est_variable else form.get('droite_valeur'),
            droite_est_variable, form.get('libelle'), session.get('username') or '')
    where = "à toutes les vagues de cette étude" if scope_key else "à cette enquête"
    _FLAGS_CACHE.clear()
    flash(_('Règle ajoutée : elle est maintenant appliquée %(where)s à chaque contrôle.', where=where) if ok else err,
          'success' if ok else 'danger')
    return redirect(url_for('validation_donnees', **args))


@app.route('/qualite/validation/regles/<int:rule_id>/supprimer', methods=['POST'])
def validation_regle_supprimer(rule_id):
    df, key, name, args = _validation_context()
    _FLAGS_CACHE.clear()
    if validation_rules.delete_rule(rule_id, [key, _study_rule_key(df, key)]):
        flash(_('Règle supprimée.'), 'info')
    return redirect(url_for('validation_donnees', **args))


@app.route('/qualite/validation/exclure', methods=['POST'])
def validation_exclure():
    """Écarte de l'analyse (statistiques, croisements, multivariées, rapports) les lignes signalées. Rien n'est supprimé :
    le fichier reste intact et « Rétablir » remet toutes les lignes."""
    df, key, name, args = _validation_context()
    path = session.get('data_path')
    if df is None or args or not path:
        flash(_("L'écartement de lignes concerne les données chargées pour analyse."), 'warning')
        return redirect(url_for('validation_donnees', **args))
    result = _validation_compute(df, key, args)[0]
    mode = request.form.get('mode')
    if mode == 'erreurs':
        lines = validation_rules.error_lines(result)
    elif mode == 'toutes':
        lines = validation_rules.error_lines(result, (validation_rules.ERREUR, validation_rules.A_VERIFIER))
    elif mode == 'controle':
        try:
            lines = result['checks'][int(request.form.get('index', -1))]['lignes']
        except (ValueError, IndexError):
            lines = []
    else:
        lines = []
    if not lines:
        flash(_("Aucune ligne à écarter pour ce choix."), 'info')
    else:
        before = set(dataset.excluded_rows(path))
        total = dataset.set_excluded(path, before | set(lines), note=mode)
        flash(_("%(n)s ligne(s) écartée(s) de l'analyse (%(total)s au total). Le fichier n'est pas modifié : « Rétablir » remet toutes les lignes.", n=len(set(lines) - before), total=len(total)), 'success')
    return redirect(url_for('validation_donnees'))


@app.route('/qualite/validation/export.xlsx')
def validation_export():
    df, key, name, args = _validation_context()
    if df is None:
        if not session.get('_flashes'):     # un message précis a déjà été posté (Kobo absent, échec de chargement)
            flash(_("Veuillez d'abord charger des données (KoboToolbox ou fichier)."), 'warning')
        return redirect(_validation_back(args)[0])
    result = _validation_compute(df, key, args)[0]
    buf = io.BytesIO()
    with pd.ExcelWriter(buf, engine='openpyxl') as writer:
        validation_rules.flagged_rows(df, result).to_excel(writer, index=False, sheet_name='Lignes à vérifier')
    buf.seek(0)
    fname = secure_filename((name or 'donnees').rsplit('.', 1)[0]) or 'donnees'
    return send_file(buf, as_attachment=True,
                     download_name=f'{fname}_lignes_a_verifier.xlsx',
                     mimetype='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')


# ─── Factum et base centrale (GDB) ───────────────────────────────────────────
# Voir modules/factum.py (identifiant universel d'une étude) et modules/gdb.py
# (données de toutes les enquêtes versées, alignées sur les radicaux PHAKTS).

def _current_factum(df=None):
    """Factum de l'enquête chargée : celui enregistré pour elle, sinon celui
    du projet lié au même formulaire Kobo, sinon le champ Factum__G des
    données (XLSForm généré par PHAKTS Studio). '' si aucun."""
    stored = study_factum.get_for_survey(_validation_survey_key())
    if stored:
        return stored
    if (session.get('data_meta') or {}).get('source') == 'KoboToolbox' and session.get('kobo_uid'):
        for p in proj.list_projets():
            if p.get('kobo_uid') == session['kobo_uid'] and p.get('factum'):
                return p['factum']
    return study_factum.from_dataframe(df) if df is not None else ''


@app.route('/api/factum', methods=['POST'])
def factum_api():
    """Vérifie un Factum ({factum}) ou le compose à partir de ses parties
    ({parts: {entete, juridiction, n, m, sujet, date, domaine}})."""
    data = request.get_json(silent=True) or {}
    parts = data.get('parts')
    value = study_factum.build(**{k: parts.get(k, '') for k in ('entete', 'juridiction', 'n', 'm', 'sujet', 'date', 'domaine')}) \
        if isinstance(parts, dict) else str(data.get('factum') or '').strip()
    res = study_factum.parse(value) if value else {'valid': False, 'errors': [], 'warnings': [], 'parts': {}}
    return jsonify({'factum': res.get('normalized', value) if res['valid'] else value, **res})


@app.route('/gdb')
def gdb_index():
    df = get_dataframe(full=True)
    meta = session.get('data_meta') or {}
    terme = (request.args.get('q') or '').strip()
    tous = request.args.get('tous') == '1'
    factums, lignes = gdb.cube(1 if tous else 2)
    enquetes = gdb.enquetes()
    return render_template(
        'gdb.html',
        enquetes=enquetes, enquetes_par_factum={e['factum']: e for e in enquetes},
        factums=factums, lignes=lignes, tous=tous,
        terme=terme, resultats=gdb.rechercher(terme) if terme else None,
        has_data=df is not None, dataset_name=meta.get('name') or session.get('original_filename') or '',
        n_obs=len(df) if df is not None else 0,
        factum_courant=_current_factum(df) if df is not None else '',
    )


@app.route('/gdb/verser', methods=['POST'])
def gdb_verser():
    df = get_dataframe(full=True)
    if df is None:
        flash(_("Aucune donnée chargée à verser dans la base centrale."), 'warning')
        return redirect(url_for('gdb_index'))
    fac = (request.form.get('factum') or '').strip()
    res = study_factum.set_for_survey(_validation_survey_key(), fac, session.get('username') or '')
    if not res['valid']:
        flash(_('Factum invalide : ') + ' '.join(res['errors']), 'danger')
        return redirect(url_for('gdb_index'))
    meta = session.get('data_meta') or {}
    kobo = meta.get('source') == 'KoboToolbox'
    # Libellés des modalités : conservés avec l'enquête, pour la rouvrir plus tard avec ses vrais noms
    labels = None
    if kobo and session.get('kobo_token') and session.get('kobo_uid'):
        found = choice_labels.from_kobo_structure(get_asset_structure(
            session['kobo_token'], session['kobo_uid'], instance=session.get('kobo_instance')))
        labels = None if choice_labels.is_empty(found) else found
    ok, msg = gdb.deposer(df, res['normalized'], titre=(request.form.get('titre') or '').strip(),
                          source='KoboToolbox' if kobo else 'Fichier',
                          source_ref=(session.get('kobo_uid') if kobo else session.get('original_filename')) or '',
                          user=session.get('username') or '', labels=labels)
    if ok and kobo and not labels:
        msg += " Libellés des modalités indisponibles (connexion Kobo requise) : elles s'afficheront avec leurs noms internes."
    flash(msg, 'success' if ok else 'danger')
    return redirect(url_for('gdb_index'))


@app.route('/gdb/enquete/supprimer', methods=['POST'])
def gdb_supprimer():
    fac = request.form.get('factum') or ''
    if gdb.supprimer(fac):
        flash(_('Enquête %(fac)s retirée de la base centrale.', fac=fac), 'info')
    return redirect(url_for('gdb_index'))


@app.route('/gdb/variable/<path:radical>')
def gdb_variable(radical):
    serie = gdb.serie(radical)
    if not serie:
        flash(_('Aucune valeur pour la variable « %(radical)s » dans la base centrale.', radical=radical), 'warning')
        return redirect(url_for('gdb_index'))
    # Axe spatial du CUBE (géographie × variable) : facultatif, choisi par l'utilisateur
    # parmi les radicaux qui ressemblent à un découpage administratif — voir modules/gdb.py.
    lieu_radical = request.args.get('lieu') or ''
    return render_template(
        'gdb_variable.html', radical=radical, serie=serie,
        lieux_possibles=gdb.spatial_radicals(), lieu_radical=lieu_radical,
        repartition=gdb.repartition_spatiale(radical, lieu_radical) if lieu_radical else None)


@app.route('/gdb/valeurs.csv')
def gdb_variable_csv():
    radical = request.args.get('radical') or ''
    df = gdb.valeurs(radical)
    resp = Response(df.to_csv(index=False), mimetype='text/csv; charset=utf-8')
    resp.headers['Content-Disposition'] = f'attachment; filename="GDB_{secure_filename(radical) or "variable"}.csv"'
    return resp


@app.route('/map')
def map_view():
    """Carte géographique interactive — points GPS avec infobulles.
    source=gdb (voir _map_view_gdb) : mêmes carte/template, points de toutes
    les enquêtes versées dans la Base centrale au lieu de l'enquête chargée."""
    if request.args.get('source') == 'gdb':
        return _map_view_gdb()

    df = get_dataframe(full=True)
    if df is None:
        flash(_("Veuillez d'abord importer un fichier."), 'warning')
        return redirect(url_for('upload'))

    import re as _re, ast as _ast

    # ── 1. Parseur GPS : modules/gdb.py::parse_gps_value (partagé avec le
    # mode Base centrale ci-dessous, pour que les deux cartes décodent les
    # coordonnées à l'identique — plus de divergence possible entre les deux).
    _parse_gps = gdb.parse_gps_value

    # ── 2. Colonnes GPS candidates (par priorité) ───────────────────────
    # On accepte deux dispositions :
    #   (a) colonne unique combinée (Kobo : "_geolocation", "gps"…)
    #   (b) deux colonnes séparées lat/lon (Excel "à la main")
    GPS_PRIORITY = ['_geolocation', 'start_gps', 'end_gps',
                    'gps', 'location', 'position', 'coordonnees']
    gps_col = None
    lat_col = None
    lon_col = None

    for cand in GPS_PRIORITY:
        if cand in df.columns:
            gps_col = cand
            break

    if gps_col is None:
        # Tentative : colonnes lat / lon séparées.
        # On accepte que "latitude" / "longitude" apparaissent en fin ou
        # entourés de [_ ] dans le nom (ex: '_Géolocalisation_latitude').
        LAT_PATTERNS = [
            r'(?:^|[_ ])latitude(?:[_ ]|$)',
            r'(?:^|[_ ])lat(?:[_ ]|$)',
            r'^_?y$',
            r'coord[_ ]y',
        ]
        LON_PATTERNS = [
            r'(?:^|[_ ])longitude(?:[_ ]|$)',
            r'(?:^|[_ ])lon(?:[_ ]|$)',
            r'(?:^|[_ ])lng(?:[_ ]|$)',
            r'(?:^|[_ ])long(?:[_ ]|$)',
            r'^_?x$',
            r'coord[_ ]x',
        ]
        for pat in LAT_PATTERNS:
            for col in df.columns:
                if _re.search(pat, col, _re.IGNORECASE):
                    lat_col = col
                    break
            if lat_col:
                break
        for pat in LON_PATTERNS:
            for col in df.columns:
                if _re.search(pat, col, _re.IGNORECASE) and col != lat_col:
                    lon_col = col
                    break
            if lon_col:
                break

        # Sinon : nom de colonne avec un mot-clé GPS au sens strict.
        # Word boundaries pour éviter de matcher "geo" dans "Rougeole".
        if not (lat_col and lon_col):
            STRICT_GPS_PAT = _re.compile(
                r'(?:^|[\s_\-/])(gps|geolocation|geo[_\-]?point|geo[_\-]?code|'
                r'coord|coordonn[eé]es?|location|position|gps_?point)(?:$|[\s_\-/])',
                _re.IGNORECASE)
            for col in df.columns:
                if STRICT_GPS_PAT.search(col):
                    gps_col = col
                    break

        # Dernier recours : détection par les VALEURS — on échantillonne chaque
        # colonne objet et on garde celle dont le plus de cellules parsent comme GPS.
        if gps_col is None and not (lat_col and lon_col):
            best_col, best_hits = None, 0
            sample = df.head(min(20, len(df)))
            for col in df.columns:
                if not (df[col].dtype == object or pd.api.types.is_string_dtype(df[col])):
                    continue
                hits = 0
                for v in sample[col]:
                    la, lo = _parse_gps(v)
                    if la is not None and lo is not None:
                        hits += 1
                if hits > best_hits and hits >= 2:   # au moins 2 hits pour être convaincant
                    best_col, best_hits = col, hits
            if best_col:
                gps_col = best_col

    # ── 3. Colonnes contexte — détection flexible avec normalisation ────
    # Normalise pour absorber accents et casse : "Région sanitaire" → "region sanitaire"
    import unicodedata as _ud
    def _norm(s):
        s = str(s)
        # NFKD décompose les caractères accentués ; on supprime les marques combinantes
        s = ''.join(c for c in _ud.normalize('NFKD', s) if not _ud.combining(c))
        return s.lower()

    def _find_col(patterns, cols):
        """Retourne la 1re colonne dont le nom (normalisé) matche un motif."""
        normed = [(_norm(c), c) for c in cols]
        for pat in patterns:
            rx = _re.compile(pat, _re.IGNORECASE)
            for n, original in normed:
                if rx.search(n):
                    return original
        return None

    cols = df.columns.tolist()
    ctx = {
        # Région : "Région sanitaire", "Nom de la région", "Province", "Region 1"
        'region':      _find_col([
            r'region[_\s\-]?sanit',
            r'\bregion\b',
            r'\bprovince\b',
            r'zone[_\s\-]?admin',
        ], cols),
        # District : "District sanitaire", "Nom du district", "Département"
        'district':    _find_col([
            r'district[_\s\-]?sanit',
            r'\bdistrict\b',
            r'\bdepartement\b',
            r'sous[_\s\-]?(region|prefecture)',
        ], cols),
        # Aire de santé : "Aire de santé", "Aire sanitaire", "Secteur", "Localité"
        'aire':        _find_col([
            r'aire[_\s\-]?(de[_\s\-]?)?sant',
            r'aire[_\s\-]?sanit',
            r'\baire\b',
            r'\bsecteur\b',
            r'\blocalite\b',
            r'\bvillage\b',
        ], cols),
        # Superviseur : "Nom du superviseur", "Superviseur de l'enquête"
        'superviseur': _find_col([
            r'\bsupervis(eur|euse|ion)?\b',
            r'supervis',                    # filet de sécurité
        ], cols),
        # Enquêteur : "Nom de l'enquêteur", "Agent de collecte", "Collecteur"
        'enqueteur':   _find_col([
            r'\benqueteur\b',
            r'\benquetrice\b',
            r'agent[_\s\-]?(de[_\s\-]?)?collect',
            r'\bcollecteur\b',
            r'\benquet',                    # filet de sécurité
        ], cols),
        # Date : "Date de collecte", "Date enquête", "Date interview"
        'date':        _find_col([
            r'date[_\s\-]?(de[_\s\-]?)?collect',
            r'date[_\s\-]?(de[_\s\-]?)?(enquet|interview)',
            r'^date\b',
        ], cols),
        # Zone : "Zone d'habitation", "Zone de résidence", "Milieu", "Urbain/rural"
        'zone':        _find_col([
            r'zone[_\s\-]?(d[\'_\s\-])?(habit|resid)',
            r'zone[_\s\-]?(rural|urbain)',
            r'\bzone\b',
            r'\bmilieu\b',
            r'\burbain\b',
            r'\brural\b',
        ], cols),
    }

    # ── Durée d'enquête — calcul automatique depuis start/end ODK ──────
    # KoboToolbox stocke l'heure de début/fin dans les colonnes 'start' et 'end'
    # (questions méta ODK). Si présentes, on calcule la durée réelle d'entretien.
    start_col = _find_col([r'^start$', r'^heure_debut$', r'^debut$', r'^start_time$'], cols)
    end_col   = _find_col([r'^end$',   r'^heure_fin$',   r'^fin$',   r'^end_time$'],   cols)
    # Colonne de durée explicite (si le formulaire la calcule)
    explicit_dur_col = _find_col(
        [r'duree_entretien', r'duree_enquete', r'temps_enquete',
         r'interview_duration', r'survey_duration', r'duree_interview'],
        cols)

    duration_mode = 'none'   # 'computed', 'explicit', 'none'
    if start_col and end_col:
        duration_mode = 'computed'
    elif explicit_dur_col:
        duration_mode = 'explicit'

    # ── 4. Construction de geo_data ─────────────────────────────────────
    geo_data   = []
    no_gps_cnt = 0
    out_of_range_cnt = 0
    parse_fail_cnt = 0

    def _to_float(v):
        if v is None or (isinstance(v, float) and pd.isna(v)):
            return None
        try:
            return float(str(v).replace(',', '.').strip())
        except (ValueError, TypeError):
            return None

    for idx, row in df.iterrows():
        lat, lon = None, None
        if gps_col:
            lat, lon = _parse_gps(row[gps_col])
            if lat is None or lon is None:
                # cellule présente mais format pas reconnu vs cellule vide
                v = row[gps_col]
                if v is not None and not (isinstance(v, float) and pd.isna(v)):
                    parse_fail_cnt += 1
        elif lat_col and lon_col:
            la = _to_float(row.get(lat_col))
            lo = _to_float(row.get(lon_col))
            if la is not None and lo is not None:
                if -90 <= la <= 90 and -180 <= lo <= 180:
                    lat, lon = round(la, 6), round(lo, 6)
                else:
                    out_of_range_cnt += 1
        if lat is None or lon is None:
            no_gps_cnt += 1
            continue

        def _v(key):
            col = ctx.get(key)
            if col and col in row.index:
                v = row[col]
                return str(v) if pd.notna(v) else '—'
            return '—'

        # ── Calcul de la durée d'enquête ────────────────────────────────
        if duration_mode == 'computed':
            try:
                t_start = pd.to_datetime(row[start_col])
                t_end   = pd.to_datetime(row[end_col])
                diff_s  = (t_end - t_start).total_seconds()
                if diff_s > 0:
                    mins = int(diff_s // 60)
                    secs = int(diff_s % 60)
                    duration_str = f'{mins} min {secs:02d} s' if mins < 60 \
                                   else f'{mins // 60} h {mins % 60:02d} min'
                else:
                    duration_str = '—'
            except Exception:
                duration_str = '—'
        elif duration_mode == 'explicit':
            v = row.get(explicit_dur_col)
            duration_str = f'{v} min' if pd.notna(v) else '—'
        else:
            duration_str = None   # None = champ absent du formulaire

        geo_data.append({
            'lat':          lat,
            'lon':          lon,
            'region':       _v('region'),
            'district':     _v('district'),
            'aire':         _v('aire'),
            'superviseur':  _v('superviseur'),
            'enqueteur':    _v('enqueteur'),
            'date':         _v('date'),
            'duration':     duration_str,   # None si le form ne le capture pas
            'zone':         _v('zone'),
            'idx':          int(idx) + 1,
        })

    # ── 5. Centre & zoom ────────────────────────────────────────────────
    if geo_data:
        lats = [p['lat'] for p in geo_data]
        lons = [p['lon'] for p in geo_data]
        center_lat = round(sum(lats) / len(lats), 5)
        center_lon = round(sum(lons) / len(lons), 5)
        lat_range  = max(lats) - min(lats)
        lon_range  = max(lons) - min(lons)
        spread     = max(lat_range, lon_range)
        zoom = 14 if spread < 0.01 else 12 if spread < 0.05 else \
               10 if spread < 0.2  else 8  if spread < 1    else \
               6  if spread < 5    else 5
    else:
        center_lat, center_lon, zoom = 5.35, -4.00, 7

    # ── 6. Stats par région ─────────────────────────────────────────────
    region_counts = {}
    for p in geo_data:
        r = p['region']
        region_counts[r] = region_counts.get(r, 0) + 1

    # Couleurs par région (palette lisible)
    PALETTE = ['#2E86C1','#17A589','#E67E22','#8E44AD','#C0392B',
               '#1A5276','#148F77','#B7770D','#6C3483','#922B21',
               '#117A65','#A04000','#154360','#7D6608','#4D5656']
    regions_sorted = sorted(region_counts.keys())
    region_colors  = {r: PALETTE[i % len(PALETTE)]
                      for i, r in enumerate(regions_sorted)}
    for p in geo_data:
        p['color'] = region_colors.get(p['region'], '#1A5276')

    # Libellés des colonnes détectées (pour le panel d'info)
    ctx_labels = {k: v for k, v in ctx.items() if v}
    if duration_mode == 'computed':
        ctx_labels['durée enquête'] = f'{start_col} → {end_col} (calculée)'
    elif duration_mode == 'explicit':
        ctx_labels['durée enquête'] = explicit_dur_col

    # ── Diagnostic : si rien de trouvé, on liste ce qui a été inspecté ──
    diagnostic = None
    if not geo_data:
        sample_cols = [c for c in df.columns if pd.api.types.is_numeric_dtype(df[c]) or df[c].dtype == object][:30]
        if not gps_col and not (lat_col and lon_col):
            reason = "Aucune colonne GPS détectée. Renommez une colonne en 'latitude'/'longitude', '_geolocation' ou 'gps'."
        elif parse_fail_cnt:
            reason = f"Colonne '{gps_col}' trouvée mais le format des cellules n'est pas reconnu (échec de parsing : {parse_fail_cnt})."
        elif out_of_range_cnt:
            reason = f"Coordonnées hors limites : lat ∉ [-90,90] ou lon ∉ [-180,180] ({out_of_range_cnt} ligne(s))."
        else:
            reason = "Toutes les cellules GPS sont vides."
        diagnostic = {
            'reason': reason,
            'gps_col': gps_col,
            'lat_col': lat_col,
            'lon_col': lon_col,
            'sample_cols': sample_cols,
            'parse_fail_cnt': parse_fail_cnt,
            'out_of_range_cnt': out_of_range_cnt,
            'no_gps_cnt': no_gps_cnt,
            'total_rows': int(len(df)),
        }

    label = gps_col or (f'{lat_col} / {lon_col}' if lat_col and lon_col else '—')
    return render_template(
        'map_view.html',
        source        = 'enquete',
        geo_data      = geo_data,
        no_gps_cnt    = no_gps_cnt,
        center_lat    = center_lat,
        center_lon    = center_lon,
        zoom          = zoom,
        region_counts = region_counts,
        region_colors = region_colors,
        ctx_labels    = ctx_labels,
        gps_col       = label,
        diagnostic    = diagnostic,
        duration_mode = duration_mode,
        meta          = session.get('data_meta', {}),
        total_pts     = len(geo_data),
        group_label   = 'Région',
        group_label_plural = 'Régions',
        district_label = 'District',
        # Inutilisés en mode « enquête » (le sélecteur GDB est masqué) : évite 2 requêtes SQLite à chaque
        # chargement de /map pour une liste qui ne sera pas affichée.
        gdb_candidats = {'combines': [], 'lats': [], 'lons': []},
        gdb_lieux     = [],
        gdb_gps_radical = '', gdb_lat_radical = '', gdb_lon_radical = '', gdb_lieu_radical = '',
    )


def _map_view_gdb():
    """Carte géographique de la Base centrale (GDB) : points de toutes les
    enquêtes versées qui portent une donnée GPS — relie /map à modules/gdb.py
    (demande explicite du 2026-11-03). Diagnostic si rien n'est trouvé, même
    esprit que la carte « une enquête » ci-dessus : jamais une carte vide muette.

    Réutilise le gabarit map_view.html tel quel : le point GDB repose sur les
    DEUX mêmes champs que le mode « une enquête » utilise déjà pour filtrer/
    colorer/chercher (region, district) — ici « region » porte le lieu choisi
    (ou, à défaut, le titre de l'enquête) et « district » porte toujours le
    titre de l'enquête, pour pouvoir filtrer par l'un ET par l'autre. Les
    champs propres au mode enquête (aire, superviseur, enqueteur, zone,
    duration) restent à leur valeur neutre ('—' / None) : les gabarits qui
    les affichent sont déjà conditionnés à ne rien montrer dans ce cas."""
    candidats = gdb.gps_radicals()
    lieux = gdb.spatial_radicals()
    gps_radical = request.args.get('gps') or ''
    lat_radical = request.args.get('lat') or ''
    lon_radical = request.args.get('lon') or ''
    lieu_radical = request.args.get('lieu') or ''

    if not gps_radical and not (lat_radical and lon_radical):
        if candidats['combines']:
            gps_radical = candidats['combines'][0][0]
        elif candidats['lats'] and candidats['lons']:
            lat_radical, lon_radical = candidats['lats'][0][0], candidats['lons'][0][0]

    points, total = gdb.gps_points(gps_radical, lat_radical, lon_radical, lieu_radical)

    PALETTE = ['#2E86C1', '#17A589', '#E67E22', '#8E44AD', '#C0392B',
               '#1A5276', '#148F77', '#B7770D', '#6C3483', '#922B21',
               '#117A65', '#A04000', '#154360', '#7D6608', '#4D5656']
    group_of = (lambda p: p['lieu']) if lieu_radical else (lambda p: p['enquete_titre'])
    groups_sorted = sorted({group_of(p) for p in points})
    group_colors = {g: PALETTE[i % len(PALETTE)] for i, g in enumerate(groups_sorted)}

    geo_data = []
    for i, p in enumerate(points, 1):
        geo_data.append({
            'lat': p['lat'], 'lon': p['lon'], 'idx': i,
            'color': group_colors.get(group_of(p), '#1A5276'),
            'region': group_of(p), 'district': p['enquete_titre'],
            'aire': '—', 'superviseur': '—', 'enqueteur': '—', 'zone': '—',
            'date': p['enquete_date'] or '—', 'duration': None,
        })
    region_counts = {g: sum(1 for p in points if group_of(p) == g) for g in groups_sorted}

    if geo_data:
        lats = [p['lat'] for p in geo_data]
        lons = [p['lon'] for p in geo_data]
        center_lat = round(sum(lats) / len(lats), 5)
        center_lon = round(sum(lons) / len(lons), 5)
        spread = max(max(lats) - min(lats), max(lons) - min(lons))
        zoom = 14 if spread < 0.01 else 12 if spread < 0.05 else \
               10 if spread < 0.2 else 8 if spread < 1 else 6 if spread < 5 else 5
    else:
        center_lat, center_lon, zoom = 5.35, -4.00, 7

    diagnostic = None
    if not geo_data:
        if not candidats['combines'] and not (candidats['lats'] and candidats['lons']):
            reason = ("Aucune variable GPS détectée dans la Base centrale. Si vos enquêtes viennent de "
                      "KoboToolbox, reversez-les (le champ _geolocation n'était pas conservé avant le "
                      "2026-11-03). Pour un fichier Excel, une colonne « Latitude »/« Longitude » ou "
                      "« GPS » sera détectée automatiquement au prochain versement.")
        else:
            reason = ("Variable GPS sélectionnée, mais aucune valeur exploitable dans la Base centrale "
                      "(cellules vides ou hors limites).")
        diagnostic = {'reason': reason, 'no_gps_cnt': 0, 'total_rows': total}

    label = gps_radical or (f'{lat_radical} / {lon_radical}' if lat_radical and lon_radical else '—')
    return render_template(
        'map_view.html',
        source        = 'gdb',
        geo_data      = geo_data,
        no_gps_cnt    = 0,
        center_lat    = center_lat,
        center_lon    = center_lon,
        zoom          = zoom,
        region_counts = region_counts,
        region_colors = group_colors,
        ctx_labels    = {},
        gps_col       = label,
        diagnostic    = diagnostic,
        duration_mode = 'none',
        meta          = {},
        total_pts     = len(geo_data),
        group_label   = 'Lieu' if lieu_radical else 'Enquête',
        group_label_plural = 'Lieux' if lieu_radical else 'Enquêtes',
        district_label = 'Enquête',
        gdb_candidats = candidats,
        gdb_lieux     = lieux,
        gdb_gps_radical = gps_radical, gdb_lat_radical = lat_radical, gdb_lon_radical = lon_radical,
        gdb_lieu_radical = lieu_radical,
    )


@app.route('/dashboard')
def dashboard():
    """Tableau de bord synthétique."""
    df = get_dataframe()
    if df is None:
        flash(_("Veuillez d'abord importer un fichier."), 'warning')
        return redirect(url_for('upload'))
    meta = session.get('data_meta', {})
    return render_template('dashboard.html', meta=meta)


# ─── DESCRIPTIVE ──────────────────────────────────────────────────────────────

DESC_DEFAULT_CAT = 12       # première visite : ces variables d'abord, le reste à la demande
DESC_DEFAULT_BIN = 5
DESC_MAX_VARS = 60          # au-delà, la page devient illisible : on s'arrête là et on le dit
DESC_MAX_GROUP_VARS = 30
GROUP_MAX_LEVELS = 30


import hashlib
app.jinja_env.filters['hash8'] = lambda value: hashlib.md5(str(value).encode('utf-8')).hexdigest()[:6]


def _varname(value):
    return dataset.readable(value)


app.jinja_env.filters['varname'] = _varname


def _sections_of(variables):
    """[{nom, variables}] : les variables rangées par section du formulaire (groupe Kobo), dans l'ordre d'apparition."""
    out = {}
    for v in variables:
        out.setdefault(dataset.section_of(v) or 'Sans section', []).append(v)
    return [{'name': k, 'vars': v} for k, v in out.items()]


def _group_candidates(df, var_types):
    """Variables qui servent à décomposer une analyse (district, profession…) : 2 à 30 modalités."""
    out = []
    for v, t in var_types.items():
        if t in ('categorielle', 'identifiant', 'binaire') and 2 <= df[v].nunique() <= GROUP_MAX_LEVELS:
            out.append(v)
    return out


@app.route('/descriptive', methods=['GET', 'POST'])
def descriptive():
    df = get_dataframe(display=True)
    if df is None:
        return redirect(url_for('upload'))
    var_types = _var_types(df)
    cat_vars  = [v for v, t in var_types.items() if t == 'categorielle']
    num_vars  = [v for v, t in var_types.items() if t == 'continue']
    bin_groups = detect_binary_groups(df)
    group_vars = _group_candidates(df, var_types)
    labels = _data_var_labels(df)

    results_cat, results_num, results_bin = [], [], []
    selected_cat, selected_num, selected_bin_groups = [], [], []
    group_var = None
    limited_default = False

    if request.method == 'POST':
        selected_cat = request.form.getlist('cat_vars')
        selected_num = request.form.getlist('num_vars')
        selected_bin_groups = request.form.getlist('bin_groups')
        group_var = (request.form.get('group_var') or '').strip() or None
        # Persiste les sélections pour les retrouver au prochain GET
        session['descriptive_form'] = {
            'cat': selected_cat,
            'num': selected_num,
            'bin': selected_bin_groups,
            'group': group_var,
        }
        # Post/Redirect/Get : la page n'est jamais la réponse d'un formulaire (sinon « Précédent » du
        # navigateur affiche « Confirmer le nouvel envoi du formulaire » et peut rejouer l'action).
        return redirect(url_for('descriptive'))
    else:
        saved = session.get('descriptive_form')
        if saved:
            selected_cat = saved.get('cat', [])
            selected_num = saved.get('num', [])
            selected_bin_groups = saved.get('bin', [])
            group_var = saved.get('group')
        else:
            # Première visite : un premier aperçu, pas les centaines de variables d'un formulaire (106 variables, c'était
            # 138 graphiques d'un coup). Les premières variables de chaque type ; « Tout » reste à un clic.
            selected_cat = cat_vars[:DESC_DEFAULT_CAT]
            selected_num = num_vars[:DESC_MAX_VARS]
            selected_bin_groups = [g['parent'] for g in bin_groups][:DESC_DEFAULT_BIN]
            limited_default = len(cat_vars) > DESC_DEFAULT_CAT or len(bin_groups) > DESC_DEFAULT_BIN
    if group_var not in df.columns:
        group_var = None

    total = len(selected_cat) + len(selected_num) + len(selected_bin_groups)
    if total > DESC_MAX_VARS:
        flash(_("%(total)s analyses demandées : seules les %(max)s premières sont affichées (la page deviendrait illisible). Choisissez-en moins, ou décomposez-les par groupes.", total=total, max=DESC_MAX_VARS), 'warning')
    budget = DESC_MAX_VARS
    n_grouped = 0

    def decompose(r, var, kind):
        nonlocal n_grouped
        if not group_var or var == group_var or n_grouped >= DESC_MAX_GROUP_VARS:
            return
        try:
            g = par_groupe(df, var, group_var, kind)
            g['auto_comment'] = auto_comment_group(g)
            g['user_comment'] = _get_user_comment('descriptive_grp', f'{var}|{group_var}')
            r['by_group'] = g
            n_grouped += 1
        except ValueError:
            r['by_group'] = None

    for parent in selected_bin_groups:
        group = next((g for g in bin_groups if g['parent'] == parent), None)
        if group and budget > 0:
            r = {'parent': parent, **analyse_binaire_groupe(df, group['vars'])}
            r['auto_comment'] = auto_comment_binary_group(r)
            r['user_comment'] = _get_user_comment('descriptive_bin', parent)
            r['label'] = labels.get(parent)
            results_bin.append(r)
            budget -= 1

    for var in selected_cat:
        if var in df.columns and budget > 0:
            r = tris_a_plat(df, var)
            r['auto_comment'] = auto_comment_categorical(r)
            r['user_comment'] = _get_user_comment('descriptive_cat', var)
            r['label'] = labels.get(var)
            decompose(r, var, 'categorical')
            results_cat.append(r)
            budget -= 1

    for var in selected_num:
        if var in df.columns and budget > 0:
            r = statistiques_continues(df, var)
            r['auto_comment'] = auto_comment_continuous(r)
            r['user_comment'] = _get_user_comment('descriptive_num', var)
            r['label'] = labels.get(var)
            if 'error' not in r:
                decompose(r, var, 'continuous')
            results_num.append(r)
            budget -= 1

    return render_template('descriptive.html',
                           cat_vars=cat_vars, num_vars=num_vars,
                           bin_groups=bin_groups,
                           cat_sections=_sections_of(cat_vars), num_sections=_sections_of(num_vars),
                           group_vars=group_vars, group_var=group_var, labels=labels,
                           results_cat=results_cat, results_num=results_num,
                           results_bin=results_bin,
                           selected_cat=selected_cat,
                           selected_num=selected_num,
                           selected_bin_groups=selected_bin_groups,
                           limited_default=limited_default)


# ─── CROSSTABS ────────────────────────────────────────────────────────────────

def _crosstabs_inputs(df):
    """Variables proposées au croisement et libellés des questions."""
    var_types = _var_types(df)
    cat_vars = [v for v, t in var_types.items() if t in ('categorielle', 'binaire', 'identifiant')]
    num_vars = [v for v, t in var_types.items() if t == 'continue']
    # Une question à choix multiples se reconnaît à ses colonnes 0/1 « Question/Choix »
    groups = [g for g in detect_binary_groups(df)]
    return var_types, cat_vars, num_vars, groups


def _crosstabs_result(df, form, labels=None):
    """Calcule le tableau croisé demandé (ou lève ValueError) et sa lecture automatique."""
    names = {c: (labels.get(c) or _varname(c)) for c in df.columns} if labels is not None else None
    result = tableau_croise_dynamique(df, rows=form['rows'], cols=form['cols'], value_var=form['value_var'], agg=form['agg'],
                                      pct_type=form['pct_type'], filters=form['filters'], layer=form.get('layer'), names=names)
    if result['chi2'] is not None:
        result['auto_comment'] = auto_comment_crosstab(dict(result, row_var=form['rows'][0], col_var=form['cols'][0]))
    else:
        result['auto_comment'] = auto_comment_pivot(result)
    result['strata_comment'] = auto_comment_strata(result['strata']) if result.get('strata') else ''
    result['user_comment'] = _get_user_comment('crosstabs', '|'.join(form['rows']) + '||' + '|'.join(form['cols']))
    return result


def _crosstabs_multi_result(df, form, groups, labels=None):
    group = next((g for g in groups if g['parent'] == form.get('group')), None)
    if not group or form.get('var') not in df.columns:
        raise ValueError("Choisissez une question à choix multiples et une variable de croisement.")
    result = croisement_choix_multiples(df, group['vars'], form['var'], group['parent'],
                                        var_name=(labels or {}).get(form['var']) or _varname(form['var']))
    result['auto_comment'] = auto_comment_choix_multiples(result)
    result['user_comment'] = _get_user_comment('crosstabs_multi', f"{group['parent']}|{form['var']}")
    return result


@app.route('/crosstabs', methods=['GET', 'POST'])
def crosstabs():
    """Analyse Croisée Dynamique (style tableau croisé dynamique Excel) et croisement des questions à choix multiples."""
    df = get_dataframe(display=True)
    if df is None:
        return redirect(url_for('upload'))
    var_types, cat_vars, num_vars, multi_groups = _crosstabs_inputs(df)
    all_vars = list(df.columns)
    labels = _data_var_labels(df)

    if request.method == 'POST':
        if request.form.get('kind') == 'multi':
            session['crosstabs_multi'] = {'group': request.form.get('group') or '', 'var': request.form.get('var') or ''}
        else:
            filters = {}
            # Filtres : 'filter_<var>' = liste de valeurs
            for key in request.form.keys():
                if key.startswith('filter_'):
                    vals = [v for v in request.form.getlist(key) if v]
                    if vals:
                        filters[key[len('filter_'):]] = vals
            session['crosstabs_form'] = {
                'rows': [r for r in request.form.getlist('rows') if r], 'cols': [c for c in request.form.getlist('cols') if c],
                'value_var': (request.form.get('value_var') or '').strip() or None, 'agg': request.form.get('agg', 'count'),
                'pct_type': request.form.get('pct_type', 'none'), 'filters': filters,
                'layer': (request.form.get('layer') or '').strip() or None,
            }
        # Post/Redirect/Get : la page n'est jamais la réponse d'un formulaire (sinon « Précédent » du
        # navigateur affiche « Confirmer le nouvel envoi du formulaire » et peut rejouer l'action).
        return redirect(url_for('crosstabs'))

    saved = session.get('crosstabs_form') or {}
    form = {'rows': [r for r in saved.get('rows', []) if r in df.columns], 'cols': [c for c in saved.get('cols', []) if c in df.columns],
            'value_var': saved.get('value_var'), 'agg': saved.get('agg', 'count'), 'pct_type': saved.get('pct_type', 'none'),
            'filters': saved.get('filters', {}) or {}, 'layer': saved.get('layer') if saved.get('layer') in df.columns else None}
    multi_form = session.get('crosstabs_multi') or {}
    result = multi_result = None
    if form['rows']:
        try:
            result = _crosstabs_result(df, form, labels)
        except Exception as e:
            flash(_('Erreur : %(error)s', error=str(e)), 'danger')       # affiché à chaque affichage (le calcul suit le POST)
    if multi_form.get('group') and multi_form.get('var'):
        try:
            multi_result = _crosstabs_multi_result(df, multi_form, multi_groups, labels)
        except Exception as e:
            flash(_('Choix multiples : %(error)s', error=str(e)), 'danger')

    # Modalités disponibles pour le panneau de filtres (≤ 30 valeurs)
    filter_options = {}
    for v in cat_vars:
        try:
            vals = [str(x) for x in df[v].dropna().unique()[:30]]
            if vals:
                filter_options[v] = vals
        except Exception:
            pass

    return render_template('crosstabs.html',
                            cat_vars=cat_vars, num_vars=num_vars, all_vars=all_vars, labels=labels,
                            multi_groups=multi_groups, multi_form=multi_form,
                            filter_options=filter_options, result=result, multi_result=multi_result,
                            rows=form['rows'], cols=form['cols'], value_var=form['value_var'], agg=form['agg'],
                            pct_type=form['pct_type'], filters=form['filters'], layer=form['layer'])


@app.route('/crosstabs/export.xlsx')
def crosstabs_export():
    """Classeur Excel du croisement affiché : tableaux, pourcentages, résidus, tests, strates et lecture automatique."""
    df = get_dataframe(display=True)
    if df is None:
        return redirect(url_for('upload'))
    kind = request.args.get('kind', 'pivot')
    try:
        if kind == 'multi':
            result = _crosstabs_multi_result(df, session.get('crosstabs_multi') or {}, _crosstabs_inputs(df)[3], _data_var_labels(df))
            result['n'] = result['n_respondents']
        else:
            saved = session.get('crosstabs_form') or {}
            form = {'rows': [r for r in saved.get('rows', []) if r in df.columns], 'cols': [c for c in saved.get('cols', []) if c in df.columns],
                    'value_var': saved.get('value_var'), 'agg': saved.get('agg', 'count'), 'pct_type': saved.get('pct_type', 'none'),
                    'filters': saved.get('filters', {}) or {}, 'layer': saved.get('layer')}
            if not form['rows']:
                raise ValueError("Calculez d'abord un tableau croisé.")
            result = _crosstabs_result(df, form, _data_var_labels(df))
        content = crosstabs_module.export_workbook(result)
    except Exception as e:
        flash(_("Export impossible : %(error)s", error=e), 'warning')
        return redirect(url_for('crosstabs'))
    return send_file(io.BytesIO(content), as_attachment=True, download_name='croisement.xlsx',
                     mimetype='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')


# ─── MULTI-ENQUÊTE ────────────────────────────────────────────────────────────

# Identifiant de soumission conservé dans la pile (le nettoyage Kobo le retire d'ordinaire) : il permet de
# repérer une même soumission présente dans deux enquêtes. Jamais proposé comme variable à comparer.
MS_KEEP_COLS = ('_uuid',)

MS_EXTENSIONS = {'xlsx', 'xls', 'xlsm', 'csv'}
_MS_RELABEL_CACHE = {}         # empreinte -> DataFrame aux modalités lisibles
_MS_DF_CACHE = {}              # (chemin, date de modification) -> DataFrame (lecture seule)
_MS_QUALITY_CACHE = {}         # empreinte -> résumé de validation
_MS_CHECKS_CACHE = {}          # empreinte -> contrôles entre enquêtes
_MS_CACHE_LOCK = threading.Lock()
_MS_CACHE_MAX = 8


def _cache_put(cache, key, value, limit=_MS_CACHE_MAX):
    with _MS_CACHE_LOCK:
        while len(cache) >= limit:
            cache.pop(next(iter(cache)))
        cache[key] = value


def _read_cached_excel(path):
    """Classeur de la pile multi-enquête, avec un petit cache (chemin + date de
    modification) : la page relit chaque fichier à chaque action, et ses
    comparaisons, contrôles de qualité et exports le consomment plusieurs fois.
    Le DataFrame renvoyé est partagé : ne jamais le modifier sur place."""
    try:
        key = (path, os.path.getmtime(path))
    except OSError:
        return None
    with _MS_CACHE_LOCK:
        df = _MS_DF_CACHE.get(key)
    if df is None:
        df = pd.read_excel(path)
        _cache_put(_MS_DF_CACHE, key, df)
    return df


def _load_multi_surveys(with_meta=False):
    """Charge les enquêtes enregistrées en session sous forme {nom: DataFrame}.
    Deux enquêtes de même nom reçoivent un suffixe (2), (3)… — avant, la
    seconde écrasait la première. with_meta=True renvoie aussi {nom: entrée}
    (avec son rang dans la pile, « idx »)."""
    surveys, entries = {}, {}
    for idx, entry in enumerate(session.get('multi_surveys', []) or []):
        path = entry.get('path')
        if not (path and os.path.exists(path)):
            continue
        try:
            df = _read_cached_excel(path)
        except Exception:
            continue
        if df is None:
            continue
        base = name = entry.get('name') or os.path.basename(path)
        k = 2
        while name in surveys:
            name, k = f'{base} ({k})', k + 1
        surveys[name] = df
        entries[name] = dict(entry, idx=idx)
    return (surveys, entries) if with_meta else surveys


def _ms_allowed(filename):
    return '.' in filename and filename.rsplit('.', 1)[1].lower() in MS_EXTENSIONS


def _mtime(path):
    try:
        return os.path.getmtime(path) if path else 0
    except OSError:
        return 0


def _ms_uid_names():
    """{identifiant de formulaire Kobo: nom} : un identifiant (« aX28oe… ») figurant comme
    valeur dans les données est remplacé par le nom du formulaire qu'il désigne."""
    names = {t['uid']: t.get('name') for t in kobo_track.list_tracked() if t.get('uid') and t.get('name')}
    for a in session.get('ms_kobo_assets', []) or []:
        if a.get('uid') and a.get('name') and a['name'] != 'Sans nom':
            names.setdefault(a['uid'], a['name'])
    return names


def _ms_labels(entry):
    return choice_labels.load(entry.get('labels_path'))


def _ms_relabeled(entry, df, labels, uid_names):
    """Copie de l'enquête où les noms internes des modalités sont remplacés par
    leurs libellés (voir modules/choice_labels.py), mise en cache."""
    fingerprint = (entry.get('path'), _mtime(entry.get('path')), _mtime(entry.get('labels_path')),
                   hash(tuple(sorted(uid_names.items()))))
    with _MS_CACHE_LOCK:
        hit = _MS_RELABEL_CACHE.get(fingerprint)
    if hit is None:
        hit = choice_labels.relabel_frame(df, labels, uid_names)
        _cache_put(_MS_RELABEL_CACHE, fingerprint, hit)
    return hit


def _ms_set_labels(entry, labels, source):
    """Enregistre un dictionnaire de libellés à côté du fichier de l'enquête."""
    if choice_labels.is_empty(labels):
        return False
    path = entry['path'] + '.labels.json'
    choice_labels.save(path, labels)
    entry['labels_path'], entry['labels_source'] = path, source
    return True


def _ms_drop_files(entry):
    for key in ('path', 'labels_path'):
        try:
            os.remove(entry.get(key))
        except Exception:
            pass


def _ms_key(entry):
    """Clé sous laquelle se rangent les règles de validation et le Factum d'une
    enquête de la pile (même convention que _validation_survey_key)."""
    if entry.get('kobo_uid'):
        return 'kobo:' + entry['kobo_uid']
    if entry.get('source') == 'gdb' and entry.get('factum'):
        return 'gdb:' + entry['factum']
    return 'fichier:' + (entry.get('name') or '')


def _ms_factum(entry, df):
    """Factum d'une enquête de la pile : saisi dans la pile, sinon enregistré
    pour elle, sinon porté par ses données (champ Factum__G)."""
    return entry.get('factum') or study_factum.get_for_survey(_ms_key(entry)) or study_factum.from_dataframe(df)


def _ms_order(names, factums):
    """Enquêtes dans l'ordre du temps : date de référence du Factum, puis n° de
    collecte ; sans Factum, à la fin dans l'ordre d'import."""
    def when(item):
        i, name = item
        parts = study_factum.parse(factums.get(name) or '')['parts']
        return (parts.get('date') or '99999999', parts.get('collecte') or 0, i)
    return [name for _, name in sorted(enumerate(names), key=when)]


def _ms_quality(entry, df):
    """Résumé des contrôles de validation d'une enquête de la pile (règles de
    validation_rules.py + règles saisies pour elle), mis en cache."""
    key = _ms_key(entry)
    rules = validation_rules.list_rules([key, _study_rule_key(df, key)])
    try:
        stamp = os.path.getmtime(entry['path'])
    except (KeyError, OSError):
        stamp = 0
    fingerprint = (entry.get('path'), stamp, tuple((r['id'], r['gauche'], r['operateur'], r['droite']) for r in rules))
    with _MS_CACHE_LOCK:
        hit = _MS_QUALITY_CACHE.get(fingerprint)
    if hit is None:
        res = validation_rules.run_validation(df, rules)
        hit = {k: res[k] for k in ('n_lignes', 'n_signalees', 'pct_sans_anomalie', 'n_erreurs', 'n_a_verifier', 'n_atypiques')}
        _cache_put(_MS_QUALITY_CACHE, fingerprint, hit, limit=32)
    return hit


def _ms_cross_checks(surveys, entries, factums):
    stamps = tuple(sorted((n, entries[n].get('path'), os.path.getmtime(entries[n]['path']),
                           _mtime(entries[n].get('labels_path')), factums.get(n) or '')
                          for n in surveys if entries[n].get('path')))
    with _MS_CACHE_LOCK:
        hit = _MS_CHECKS_CACHE.get(stamps)
    if hit is None:
        hit = multi_checks.check_surveys(surveys, factums)
        _cache_put(_MS_CHECKS_CACHE, stamps, hit, limit=16)
    return hit


def _ms_state():
    """Tout ce qu'il faut pour travailler sur la pile : enquêtes dans l'ordre du temps,
    en version brute (contrôles de qualité : les règles portent sur les valeurs
    d'origine) et en version lisible (modalités remplacées par leurs libellés),
    Factum de chacune et libellés de variables."""
    raw, entries = _load_multi_surveys(with_meta=True)
    factums = {n: _ms_factum(e, raw[n]) for n, e in entries.items()}
    order = _ms_order(list(raw), factums)
    raw = {n: raw[n] for n in order}
    uid_names = _ms_uid_names()
    labels = {n: _ms_labels(entries[n]) for n in order}
    surveys = {n: _ms_relabeled(entries[n], raw[n], labels[n], uid_names) for n in order}
    return {'raw': raw, 'surveys': surveys, 'entries': entries, 'factums': factums, 'order': order,
            'labels': labels, 'var_labels': choice_labels.variable_label_map(choice_labels.merge(list(labels.values())))}


def _compute_ms_comparison(merged, variable, order=None):
    """Calcule la comparaison d'UNE variable entre enquêtes (ordre chronologique
    `order`, évolution entre enquêtes consécutives avec IC à 95 %). Renvoie un
    dict {kind: 'continuous'|'categorical', ...} ou {error: '...'}."""
    try:
        if variable not in merged.columns:
            return {'variable': variable, 'error': f"Variable '{variable}' absente après alignement."}
        serie = pd.to_numeric(merged[variable], errors='coerce')
        ratio_num = serie.notna().mean()
        if ratio_num > 0.8 and serie.nunique() > 10:
            r = compare_continuous_by_survey(merged, variable, order)
            r['kind'] = 'continuous'
            r['evolution'] = evolution_continuous(merged, variable, order)
        else:
            r = compare_categorical_by_survey(merged, variable, order)
            r['kind'] = 'categorical'
            r['evolution'] = evolution_categorical(merged, variable, order)
        r['variable'] = variable
        r['test'] = cross_survey_test(merged, variable, r['kind'])
        return r
    except Exception as e:
        return {'variable': variable, 'error': str(e)}


def _ms_interpret(results, order, cross_checks=()):
    """Ajoute à chaque comparaison sa lecture automatique et le commentaire libre déjà saisi,
    et renvoie la synthèse. La correction des tests multiples n'a de sens qu'à partir de deux tests."""
    corrected = sum(1 for r in results if r.get('test')) >= 2
    for r in results:
        r['interpretation'] = multi_comments.interpret(r, corrected)
        r['user_comment'] = _get_user_comment('multi_survey', r.get('variable') or r.get('radical') or '')
    n_errors = sum(1 for c in cross_checks if c.get('severite') == 'erreur')
    return multi_comments.synthese(results, order, corrected, n_errors)


def _ms_build_xlsx(mv_result: dict, mv_method: str) -> bytes:
    """Construit un fichier XLSX à partir du résultat d'une analyse multivariée."""
    import io
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill, Alignment
    from openpyxl.utils import get_column_letter

    wb = Workbook()
    wb.remove(wb.active)

    header_font  = Font(bold=True, color='FFFFFF')
    header_fill  = PatternFill('solid', fgColor='1a6fa8')
    title_font   = Font(bold=True, size=12)

    def _write_df(ws, df: pd.DataFrame, start_row: int = 1):
        ws.cell(row=start_row, column=1, value=df.index.name or 'Index')
        ws.cell(row=start_row, column=1).font = header_font
        ws.cell(row=start_row, column=1).fill = header_fill
        for ci, col in enumerate(df.columns, start=2):
            c = ws.cell(row=start_row, column=ci, value=str(col))
            c.font = header_font
            c.fill = header_fill
        for ri, (idx, row) in enumerate(df.iterrows(), start=start_row + 1):
            ws.cell(row=ri, column=1, value=str(idx))
            for ci, val in enumerate(row, start=2):
                ws.cell(row=ri, column=ci, value=round(float(val), 4) if isinstance(val, (float, int)) else str(val))
        for col_cells in ws.columns:
            length = max(len(str(c.value or '')) for c in col_cells) + 2
            ws.column_dimensions[get_column_letter(col_cells[0].column)].width = min(length, 40)

    def _write_html_table(ws, html: str, title: str, start_row: int = 1) -> int:
        try:
            dfs = pd.read_html(html)
            if dfs:
                df = dfs[0]
                t = ws.cell(row=start_row, column=1, value=title)
                t.font = title_font
                start_row += 1
                for ci, col in enumerate(df.columns, start=1):
                    c = ws.cell(row=start_row, column=ci, value=str(col))
                    c.font = header_font
                    c.fill = header_fill
                start_row += 1
                for _, row in df.iterrows():
                    for ci, val in enumerate(row, start=1):
                        try:
                            ws.cell(row=start_row, column=ci, value=float(val))
                        except Exception:
                            ws.cell(row=start_row, column=ci, value=str(val) if pd.notna(val) else '')
                    start_row += 1
                return start_row + 1
        except Exception:
            pass
        return start_row

    method_label = {
        'pca': 'ACP', 'mca': 'ACM', 'ca': 'AFC', 'clustering': 'Classification K-Means'
    }.get(mv_method, mv_method)

    # Feuille synthèse
    ws_info = wb.create_sheet('Synthèse')
    ws_info['A1'] = f'Méthode : {method_label}'
    ws_info['A1'].font = title_font
    ws_info['A2'] = f'Observations : {mv_result.get("n_obs", "—")}'
    ws_info['A3'] = f'Variables : {mv_result.get("n_vars", mv_result.get("n_vars", "—"))}'
    if 'variables' in mv_result:
        ws_info['A5'] = 'Variables utilisées :'
        ws_info['A5'].font = Font(bold=True)
        for i, v in enumerate(mv_result['variables'], start=6):
            ws_info.cell(row=i, column=1, value=v)

    row = 1
    if mv_method == 'pca':
        ws_eig = wb.create_sheet('Valeurs propres')
        row = _write_html_table(ws_eig, mv_result.get('eig_table', ''), 'Tableau des valeurs propres', 1)
        ws_load = wb.create_sheet('Saturations (loadings)')
        _write_html_table(ws_load, mv_result.get('loadings_table', ''), 'Saturations factorielles', 1)

    elif mv_method == 'mca':
        ws_eig = wb.create_sheet('Valeurs propres (ACM)')
        _write_html_table(ws_eig, mv_result.get('eig_table', ''), 'Tableau des axes', 1)

    elif mv_method == 'ca':
        ws_ct = wb.create_sheet('Tableau de contingence')
        _write_html_table(ws_ct, mv_result.get('ct_html', ''), 'Tableau de contingence', 1)
        ws_eig = wb.create_sheet('Valeurs propres (AFC)')
        _write_html_table(ws_eig, mv_result.get('eig_table', ''), 'Tableau des axes', 1)

    elif mv_method == 'clustering':
        ws_eff = wb.create_sheet('Effectifs des classes')
        _write_html_table(ws_eff, mv_result.get('counts_table', ''), 'Effectifs par classe', 1)
        ws_moy = wb.create_sheet('Moyennes par classe')
        _write_html_table(ws_moy, mv_result.get('means_table', ''), 'Moyennes par classe', 1)
        ws_info['A7'] = f'Indice de silhouette : {mv_result.get("silhouette", "—")}'

    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    return buf.read()


@app.route('/multi-survey', methods=['GET', 'POST'])
def multi_survey():
    """Analyse multi-enquête avec alignement DPF/PHAKTS — comparaisons multiples persistées."""
    surveys_meta = session.get('multi_surveys', []) or []
    auto_mode = session.get('ms_auto_mode', False)
    mode = request.form.get('align_mode') or session.get('ms_mode', 'phakts')
    compared_vars = list(session.get('ms_compared_vars', []) or [])
    results = []
    auto_results = []
    coverage_html = None
    merged_meta = None
    common_vars = []

    if request.method == 'POST':
        action = request.form.get('action', '')
        if request.form.get('align_mode'):
            session['ms_mode'] = request.form['align_mode']      # reprise par la page rechargée après la redirection

        if action == 'upload':
            files = request.files.getlist('files')
            added = 0
            for f in files:
                if not f or not f.filename or not _ms_allowed(f.filename):
                    continue
                fname = str(uuid.uuid4()) + '_' + secure_filename(f.filename)
                raw_path = os.path.join(app.config['UPLOAD_FOLDER'], 'ms_' + fname)
                f.save(raw_path)
                try:
                    if f.filename.lower().endswith('.csv'):
                        df_raw, notes = load_csv(raw_path)
                        for note in notes:
                            flash(_("« %(filename)s » : %(note)s", filename=f.filename, note=note), 'info')
                    else:
                        df_raw = load_excel(raw_path)
                    df_clean = clean_kobo_dataframe(df_raw, keep_meta_cols=MS_KEEP_COLS)
                    cleaned_path = os.path.join(app.config['UPLOAD_FOLDER'], 'ms_clean_' + os.path.splitext(fname)[0] + '.xlsx')
                    df_clean.to_excel(cleaned_path, index=False, engine='openpyxl')
                    surveys_meta.append({
                        'name': f.filename,
                        'path': cleaned_path,
                        'n_obs': int(len(df_clean)),
                        'n_vars': int(df_clean.shape[1]),
                        'phakts_vars': int(sum(1 for c in df_clean.columns if is_phakts_coded(c))),
                        'factum': (study_factum.get_for_survey('fichier:' + f.filename)
                                   or study_factum.from_dataframe(df_clean)),
                    })
                    added += 1
                except Exception as e:
                    flash(_("Erreur sur « %(filename)s » : %(error)s", filename=f.filename, error=e), 'danger')
                finally:
                    try: os.remove(raw_path)
                    except Exception: pass
            session['multi_surveys'] = surveys_meta
            if added:
                flash(_("%(added)s enquête(s) ajoutée(s) — total : %(total)s", added=added, total=len(surveys_meta)), 'success')

        elif action == 'remove':
            idx = int(request.form.get('idx', '-1'))
            if 0 <= idx < len(surveys_meta):
                _ms_drop_files(surveys_meta[idx])
                del surveys_meta[idx]
                session['multi_surveys'] = surveys_meta
                flash(_("Enquête retirée."), 'info')

        elif action == 'reset':
            for entry in surveys_meta:
                _ms_drop_files(entry)
            session['multi_surveys'] = []
            surveys_meta = []
            session['ms_compared_vars'] = []
            compared_vars = []
            flash(_("Toutes les enquêtes ont été effacées."), 'info')

        elif action == 'add_compare':
            # Ajoute une ou plusieurs variables à comparer
            new_vars = [v for v in request.form.getlist('variables') if v]
            session['ms_mode'] = mode
            added = 0
            for v in new_vars:
                if v not in compared_vars:
                    compared_vars.append(v)
                    added += 1
            session['ms_compared_vars'] = compared_vars
            if added:
                flash(_("%(added)s variable(s) ajoutée(s) aux comparaisons (total : %(total)s).", added=added, total=len(compared_vars)), 'success')
            elif new_vars:
                flash(_("Variable(s) déjà présente(s) dans les comparaisons."), 'info')

        elif action == 'remove_compare':
            v = request.form.get('variable', '')
            if v in compared_vars:
                compared_vars.remove(v)
                session['ms_compared_vars'] = compared_vars
                flash(_("« %(v)s » retirée des comparaisons.", v=v), 'info')

        elif action == 'clear_compare':
            session['ms_compared_vars'] = []
            compared_vars = []
            flash(_("Toutes les comparaisons ont été retirées."), 'info')

        elif action == 'change_mode':
            session['ms_mode'] = mode

        elif action == 'toggle_auto':
            auto_mode = request.form.get('auto_mode') == 'on'
            session['ms_auto_mode'] = auto_mode

        elif action == 'kobo_refresh_ms':
            token = session.get('kobo_token')
            instance = session.get('kobo_instance')
            if not token:
                flash(_("Connectez-vous d'abord à KoboToolbox (menu Connexion KoboToolbox)."), 'warning')
            else:
                res = list_assets(token, instance=instance or None)
                if res.get('success'):
                    session['ms_kobo_assets'] = res['assets']
                    session['kobo_instance'] = res.get('instance', instance)
                    flash(_("%(n)s formulaire(s) KoboToolbox chargé(s).", n=res['total']), 'success')
                else:
                    flash(_("KoboToolbox : %(error)s", error=res.get('error', 'Erreur inconnue')), 'danger')

        elif action == 'kobo_add':
            token = session.get('kobo_token')
            instance = session.get('kobo_instance')
            uid = request.form.get('kobo_uid', '').strip()
            if not token:
                flash(_("Connectez-vous d'abord à KoboToolbox."), 'warning')
            elif not uid:
                flash(_("Sélectionnez un formulaire KoboToolbox."), 'warning')
            else:
                res = kobo_load_data(token, uid, instance=instance or None, keep_meta_cols=MS_KEEP_COLS)
                if res.get('success'):
                    df_kobo = res['df']
                    asset_name = (request.form.get('kobo_asset_name')
                                  or next((a['name'] for a in session.get('ms_kobo_assets', []) or []
                                           if a.get('uid') == uid and a.get('name')), None)
                                  or f'Kobo_{uid[:8]}')
                    fname = f"ms_kobo_{uuid.uuid4().hex[:8]}.xlsx"
                    fpath = os.path.join(app.config['UPLOAD_FOLDER'], fname)
                    df_kobo.to_excel(fpath, index=False, engine='openpyxl')
                    surveys_meta.append({
                        'name': asset_name,
                        'path': fpath,
                        'n_obs': int(len(df_kobo)),
                        'n_vars': int(df_kobo.shape[1]),
                        'phakts_vars': int(sum(1 for c in df_kobo.columns if is_phakts_coded(c))),
                        'source': 'kobo',
                        'kobo_uid': uid,
                        'factum': (study_factum.get_for_survey('kobo:' + uid)
                                   or study_factum.from_dataframe(df_kobo)),
                    })
                    entry = surveys_meta[-1]
                    got = _ms_set_labels(entry, choice_labels.from_kobo_structure(
                        get_asset_structure(token, uid, instance=instance or None)), 'Kobo')
                    session['multi_surveys'] = surveys_meta
                    flash(_("Enquête KoboToolbox « %(asset_name)s » ajoutée (%(n)s obs.)", asset_name=asset_name, n=len(df_kobo))
                          + ('' if got else " — libellés des modalités indisponibles : joignez l'XLSForm pour les lire."),
                          'success' if got else 'warning')
                else:
                    flash(_("Chargement KoboToolbox : %(error)s", error=res.get('error', 'Erreur')), 'danger')

        elif action == 'gdb_add':
            known = {e['factum']: e for e in gdb.enquetes()}
            added = 0
            for fac in request.form.getlist('factums'):
                if fac not in known:
                    continue
                if any(m.get('source') == 'gdb' and m.get('factum') == fac for m in surveys_meta):
                    continue
                df_gdb = gdb.dataframe(fac)
                if df_gdb is None or df_gdb.empty:
                    flash(_("« %(titre)s » : aucune donnée dans la base centrale.", titre=known[fac]['titre']), 'warning')
                    continue
                if not all(re.fullmatch(r'L\d+', str(i)) for i in df_gdb.index):
                    df_gdb.insert(0, '_uuid', df_gdb.index.astype(str))     # identifiants de soumission d'origine
                fpath = os.path.join(app.config['UPLOAD_FOLDER'], f"ms_gdb_{uuid.uuid4().hex[:8]}.xlsx")
                df_gdb.to_excel(fpath, index=False, engine='openpyxl')
                surveys_meta.append({
                    'name': known[fac]['titre'] or fac, 'path': fpath, 'n_obs': int(len(df_gdb)),
                    'n_vars': int(df_gdb.shape[1]),
                    'phakts_vars': int(sum(1 for c in df_gdb.columns if is_phakts_coded(c))),
                    'source': 'gdb', 'factum': fac,
                })
                _ms_set_labels(surveys_meta[-1], gdb.labels_for(fac), 'Base centrale')
                added += 1
            session['multi_surveys'] = surveys_meta
            if added:
                flash(_("%(added)s enquête(s) ajoutée(s) depuis la base centrale.", added=added), 'success')

        elif action == 'attach_xlsform':
            try:
                entry = surveys_meta[int(request.form.get('idx', '-1'))]
            except (ValueError, IndexError):
                entry = None
            f = request.files.get('xlsform')
            if entry is None or not f or not f.filename:
                flash(_("Choisissez l'XLSForm de cette enquête."), 'warning')
            else:
                tmp = os.path.join(app.config['UPLOAD_FOLDER'], 'xlsform_' + uuid.uuid4().hex[:8] + '.xlsx')
                f.save(tmp)
                try:
                    labels = choice_labels.from_xlsform(tmp)
                    _ms_set_labels(entry, labels, 'XLSForm')
                    session['multi_surveys'] = surveys_meta
                    flash(_("Libellés lus dans « %(filename)s » : %(n)s question(s) à choix. Les modalités s'affichent maintenant avec leur vrai nom.", filename=f.filename, n=len(labels['choices'])), 'success')
                except ValueError as e:
                    flash(str(e), 'danger')
                finally:
                    try: os.remove(tmp)
                    except Exception: pass

        elif action == 'set_factum':
            try:
                entry = surveys_meta[int(request.form.get('idx', '-1'))]
            except (ValueError, IndexError):
                entry = None
            fac = (request.form.get('factum') or '').strip()
            if entry is None:
                flash(_('Enquête introuvable.'), 'warning')
            elif not fac:
                entry['factum'] = ''
                study_factum.clear_for_survey(_ms_key(entry))
                session['multi_surveys'] = surveys_meta
                flash(_('Factum retiré.'), 'info')
            else:
                res = study_factum.set_for_survey(_ms_key(entry), fac, session.get('username') or '')
                if res['valid']:
                    entry['factum'] = res['normalized']
                    session['multi_surveys'] = surveys_meta
                    flash(_('Factum enregistré : les enquêtes sont maintenant ordonnées selon sa date.'), 'success')
                else:
                    flash(_('Factum invalide : ') + ' '.join(res['errors']), 'danger')

        elif action == 'run_mv_ms':
            session['ms_mv_params'] = {
                'method':       request.form.get('mv_method', 'pca'),
                'variables':    request.form.getlist('mv_variables'),
                'n_components': int(request.form.get('mv_n_components', 2)),
                'n_clusters':   int(request.form.get('mv_n_clusters', 3)),
                'ca_row':       request.form.get('mv_ca_row', ''),
                'ca_col':       request.form.get('mv_ca_col', ''),
            }

        elif action == 'clear_mv_ms':
            session.pop('ms_mv_params', None)

        # Post/Redirect/Get : la page n'est jamais la réponse d'un formulaire. Sinon l'historique du
        # navigateur garde un résultat de POST, et le bouton « Retour » d'une autre page (ou Précédent)
        # affiche « Confirmer le nouvel envoi du formulaire », avec le risque de rejouer l'action.
        return redirect(url_for('multi_survey'))

    st = _ms_state()
    surveys, entries, factums, order, var_labels = st['surveys'], st['entries'], st['factums'], st['order'], st['var_labels']
    pile = {}
    for n, e in entries.items():
        parsed = study_factum.parse(factums[n]) if factums[n] else None
        pile[e['idx']] = {'name': n, 'factum': factums[n],
                          'parts': parsed['parts'] if parsed and parsed['valid'] else None,
                          'rank': order.index(n) + 1, 'quality': _ms_quality(e, st['raw'][n]),
                          'labels': {'source': e.get('labels_source') or '', 'n': len(st['labels'][n]['choices'])}}
    cross_checks = _ms_cross_checks(surveys, entries, factums) if surveys else []

    # Le panier garde des variables nommées par l'ancien alignement (radical seul) :
    # elles n'existent plus sous ce nom — on les retire plutôt que d'afficher des erreurs.
    if mode == 'phakts' and surveys and compared_vars:
        known = set().union(*(set(phakts_radical(c) for c in df.columns) for df in surveys.values()))
        kept = [v for v in compared_vars if v in known]
        if len(kept) != len(compared_vars):
            flash(_("%(n)s variable(s) du panier retirée(s) : l'alignement se fait maintenant sur le code PHAKTS complet (Age__1Y et Age__1M sont deux variables). Les ajouter de nouveau.", n=len(compared_vars) - len(kept)), 'info')
            compared_vars = kept
            session['ms_compared_vars'] = kept

    synthese_text = ''
    if len(surveys) >= 1:
        try:
            cov = variable_coverage(surveys, mode=mode)
            coverage_html = cov.head(80).to_html(
                classes='table table-sm table-bordered text-center',
                border=0, na_rep='—')
        except Exception:
            pass
        try:
            common_vars = common_variables(surveys, mode=mode)
        except Exception:
            common_vars = []

        if len(surveys) >= 2:
            try:
                merged = merge_surveys(surveys, mode=mode)
                merged_meta = {
                    'n_obs': int(len(merged)),
                    'n_vars': int(merged.shape[1] - 1),
                    'n_surveys': len(surveys),
                }
            except Exception as e:
                merged = None
                flash(_("Erreur d'analyse : %(error)s", error=e), 'danger')

            if auto_mode and merged is not None:
                # Interopérabilité : indicateurs communs détectés automatiquement
                # via le xType PHAKTS porté par le nom de chaque colonne (voir
                # modules/multi_survey.py::auto_analyze) — aucune sélection
                # manuelle de variable nécessaire.
                try:
                    auto_results = auto_analyze(surveys, mode=mode, order=order)
                    for r in auto_results:
                        r['label'] = var_labels.get(r.get('variable') or r.get('radical'))
                    synthese_text = _ms_interpret(auto_results, order, cross_checks)
                except Exception as e:
                    auto_results = []
                    flash(_("Erreur d'analyse automatique : %(error)s", error=e), 'danger')
            elif compared_vars and merged is not None:
                for v in compared_vars:
                    results.append(_compute_ms_comparison(merged, v, order))
                    results[-1]['label'] = var_labels.get(v)
                apply_fdr(results)
                synthese_text = _ms_interpret(results, order, cross_checks)

    # Variables proposées (union + variables PHAKTS)
    candidate_vars = []
    if surveys:
        all_cols_by_survey = []
        for df in surveys.values():
            if mode == 'phakts':
                all_cols_by_survey.append(set(phakts_radical(c) for c in df.columns))
            else:
                all_cols_by_survey.append(set(df.columns))
        if all_cols_by_survey:
            union = sorted(v for v in set().union(*all_cols_by_survey) if not is_hidden_column(v))
            candidate_vars = union

    # ── Analyse multivariée sur jeu fusionné ─────────────────────────────────
    mv_result = None
    mv_method = None
    mv_params = session.get('ms_mv_params') or {}
    mv_num_vars = []
    mv_cat_vars = []
    mv_merged_df = None

    if surveys:
        try:
            mv_merged_df = merge_surveys(surveys, mode=mode)
            vt = get_var_types(mv_merged_df)
            mv_num_vars = [v for v, t in vt.items() if t in ('continue', 'binaire') and not is_hidden_column(v)]
            mv_cat_vars = [v for v, t in vt.items() if t == 'categorielle' and not is_hidden_column(v)]
        except Exception:
            pass

    if mv_params and mv_merged_df is not None:
        mv_method = mv_params.get('method', 'pca')
        mv_sel    = [v for v in mv_params.get('variables', []) if v in (mv_merged_df.columns.tolist())]
        mv_nc     = mv_params.get('n_components', 2)
        mv_nk     = mv_params.get('n_clusters', 3)
        mv_row    = mv_params.get('ca_row', '')
        mv_col    = mv_params.get('ca_col', '')
        try:
            if mv_method == 'pca' and len(mv_sel) >= 2:
                mv_result = run_pca(mv_merged_df, mv_sel, mv_nc)
            elif mv_method == 'mca' and len(mv_sel) >= 2:
                mv_result = run_mca(mv_merged_df, mv_sel, mv_nc)
            elif mv_method == 'ca' and mv_row and mv_col:
                mv_result = run_ca(mv_merged_df, mv_row, mv_col)
            elif mv_method == 'clustering' and len(mv_sel) >= 2:
                mv_result = run_clustering(mv_merged_df, mv_sel, mv_nk)
        except Exception as e:
            flash(_("Analyse multivariée : %(error)s", error=e), 'danger')

    return render_template('multi_survey.html',
                            surveys_meta=surveys_meta,
                            mode=mode,
                            coverage_html=coverage_html,
                            common_vars=common_vars,
                            candidate_vars=candidate_vars,
                            compared_vars=compared_vars,
                            results=results,
                            auto_mode=auto_mode,
                            auto_results=auto_results,
                            merged_meta=merged_meta,
                            pile=pile, order=order, cross_checks=cross_checks, var_labels=var_labels,
                            synthese_text=synthese_text,
                            gdb_enquetes=[dict(e, in_pile=any(m.get('source') == 'gdb' and m.get('factum') == e['factum']
                                                              for m in surveys_meta)) for e in gdb.enquetes()],
                            kobo_connected=bool(session.get('kobo_token')),
                            ms_kobo_assets=session.get('ms_kobo_assets', []),
                            mv_result=mv_result,
                            mv_method=mv_method,
                            mv_params=mv_params,
                            mv_num_vars=mv_num_vars,
                            mv_cat_vars=mv_cat_vars)


@app.route('/multi-survey/export.<any(xlsx, sav, dta):fmt>')
def multi_survey_export(fmt):
    """Jeu de données fusionné (colonnes alignées sur le code PHAKTS) avec, pour
    chaque ligne, l'enquête d'origine et son Factum — Excel, SPSS ou Stata."""
    st = _ms_state()
    surveys, entries = st['surveys'], st['entries']
    if len(surveys) < 2:
        flash(_("Ajoutez au moins deux enquêtes pour exporter le jeu fusionné."), 'warning')
        return redirect(url_for('multi_survey'))
    mode = session.get('ms_mode', 'phakts')
    try:
        merged = merge_surveys(surveys, mode=mode)
    except Exception as e:
        flash(_("Fusion impossible : %(error)s", error=e), 'danger')
        return redirect(url_for('multi_survey'))
    factums, order = st['factums'], st['order']
    out = merged.rename(columns={'__survey__': 'Enquete'})
    out.insert(1, 'Factum', out['Enquete'].map(factums).fillna(''))
    out = out[['Enquete', 'Factum'] + [c for c in out.columns if c not in ('Enquete', 'Factum')]]
    note = f"Fusion de {len(surveys)} enquêtes (alignement {mode})"
    if fmt == 'xlsx':
        buf = io.BytesIO()
        with pd.ExcelWriter(buf, engine='openpyxl') as writer:
            out.to_excel(writer, index=False, sheet_name='Données fusionnées')
            pd.DataFrame([{'Rang': order.index(n) + 1, 'Enquête': n, 'Factum': factums[n],
                           'Source': e.get('source') or 'excel', 'Observations': len(surveys[n]),
                           'Variables': surveys[n].shape[1]} for n, e in entries.items()]
                         ).sort_values('Rang').to_excel(writer, index=False, sheet_name='Enquêtes')
            variable_coverage(surveys, mode=mode).to_excel(writer, sheet_name='Couverture')
        buf.seek(0)
        return send_file(buf, as_attachment=True, download_name='enquetes_fusionnees.xlsx',
                         mimetype='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
    try:
        content = stat_export.export(out, fmt, user_labels={**st['var_labels'], 'Enquete': "Enquête d'origine",
                                                            'Factum': "Factum de l'étude"}, note=note)
    except ImportError:
        flash(_("Export indisponible : le module pyreadstat n'est pas installé sur ce serveur."), 'danger')
        return redirect(url_for('multi_survey'))
    return send_file(io.BytesIO(content), as_attachment=True, download_name=f'enquetes_fusionnees.{fmt}',
                     mimetype='application/x-spss-sav' if fmt == 'sav' else 'application/x-stata-dta')


def _ms_report_payload(title, author):
    """Tout ce que le rapport multi-enquête reprend de la page : enquêtes de la pile, contrôles de
    cohérence, comparaisons (indicateurs détectés en mode automatique, sinon variables du panier)
    et synthèse. Renvoie (données, None) ou (None, message à afficher)."""
    st = _ms_state()
    surveys, entries, factums, order = st['surveys'], st['entries'], st['factums'], st['order']
    if len(surveys) < 2:
        return None, "Ajoutez au moins deux enquêtes pour produire le rapport."
    mode = session.get('ms_mode', 'phakts')
    auto_mode = session.get('ms_auto_mode', False)
    compared = list(session.get('ms_compared_vars', []) or [])
    if not auto_mode and not compared:
        return None, ("Aucune comparaison à rapporter : activez l'analyse automatique ou ajoutez des variables "
                      "au panier (section 4).")
    try:
        merged = merge_surveys(surveys, mode=mode)
        if auto_mode:
            results = auto_analyze(surveys, mode=mode, order=order)
        else:
            results = [_compute_ms_comparison(merged, v, order) for v in compared if v in merged.columns]
            apply_fdr(results)
    except Exception as e:
        return None, f"Analyse impossible : {e}"
    if not results:
        return None, "Aucun indicateur comparable entre ces enquêtes : rien à rapporter."
    for r in results:
        r['label'] = st['var_labels'].get(r.get('variable') or r.get('radical'))
    cross_checks = _ms_cross_checks(surveys, entries, factums)
    synthese = _ms_interpret(results, order, cross_checks)
    pile = sorted(({'rank': order.index(n) + 1, 'name': n, 'factum': factums[n], 'n_obs': len(surveys[n]),
                    'n_vars': surveys[n].shape[1], 'source': e.get('source') or 'excel',
                    'quality': _ms_quality(e, st['raw'][n])} for n, e in entries.items()), key=lambda e: e['rank'])
    return {'title': title, 'author': author, 'generated_at': datetime.datetime.now(), 'mode': mode, 'auto': auto_mode,
            'order': order, 'pile': pile, 'checks': cross_checks, 'results': results, 'synthese': synthese,
            'n_obs_merged': int(len(merged))}, None


@app.route('/multi-survey/report.<any(pdf, docx, xlsx):fmt>')
def multi_survey_report(fmt):
    """Rapport d'analyse multi-enquête (PDF, Word ou Excel) : enquêtes comparées, contrôles de cohérence,
    synthèse, détail de chaque comparaison avec sa lecture automatique et votre commentaire, notes de méthode."""
    title = (request.args.get('title') or '').strip()[:150] or "Rapport d'analyse multi-enquête"
    author = (request.args.get('author') or '').strip()[:80] or 'Équipe SPAD'
    data, error = _ms_report_payload(title, author)
    if error:
        flash(error, 'warning')
        return redirect(url_for('multi_survey'))
    try:
        content, mime = multi_report.generate(data, fmt)
    except Exception as e:
        app.logger.exception('Rapport multi-enquête')
        flash(_("Génération du rapport impossible : %(error)s", error=e), 'danger')
        return redirect(url_for('multi_survey'))
    return send_file(io.BytesIO(content), as_attachment=True, mimetype=mime,
                     download_name=f"rapport_multi-enquete_{datetime.datetime.now():%Y%m%d}.{fmt}")


@app.route('/multi-survey/download-xlsx')
def multi_survey_download_xlsx():
    """Télécharge en XLSX les résultats de l'analyse multivariée multi-enquête."""
    mv_params = session.get('ms_mv_params') or {}
    if not mv_params:
        flash(_("Lancez d'abord une analyse multivariée."), 'warning')
        return redirect(url_for('multi_survey'))

    surveys = _load_multi_surveys()
    if not surveys:
        flash(_("Aucune enquête chargée."), 'warning')
        return redirect(url_for('multi_survey'))

    mode = session.get('ms_mode', 'phakts')
    try:
        merged = merge_surveys(surveys, mode=mode)
    except Exception as e:
        flash(_("Fusion impossible : %(error)s", error=e), 'danger')
        return redirect(url_for('multi_survey'))

    mv_method = mv_params.get('method', 'pca')
    mv_sel    = [v for v in mv_params.get('variables', []) if v in merged.columns.tolist()]
    mv_nc     = mv_params.get('n_components', 2)
    mv_nk     = mv_params.get('n_clusters', 3)
    mv_row    = mv_params.get('ca_row', '')
    mv_col    = mv_params.get('ca_col', '')

    try:
        if mv_method == 'pca' and len(mv_sel) >= 2:
            result = run_pca(merged, mv_sel, mv_nc)
        elif mv_method == 'mca' and len(mv_sel) >= 2:
            result = run_mca(merged, mv_sel, mv_nc)
        elif mv_method == 'ca' and mv_row and mv_col:
            result = run_ca(merged, mv_row, mv_col)
        elif mv_method == 'clustering' and len(mv_sel) >= 2:
            result = run_clustering(merged, mv_sel, mv_nk)
        else:
            flash(_("Paramètres insuffisants pour l'analyse."), 'warning')
            return redirect(url_for('multi_survey'))
    except Exception as e:
        flash(_("Erreur lors de l'analyse : %(error)s", error=e), 'danger')
        return redirect(url_for('multi_survey'))

    import io
    xlsx_bytes = _ms_build_xlsx(result, mv_method)
    method_labels = {'pca': 'ACP', 'mca': 'ACM', 'ca': 'AFC', 'clustering': 'Classification'}
    fname = f"analyse_multi_{method_labels.get(mv_method, mv_method)}.xlsx"
    return send_file(io.BytesIO(xlsx_bytes),
                     mimetype='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
                     as_attachment=True,
                     download_name=fname)


# ─── MULTIVARIATE ─────────────────────────────────────────────────────────────

MV_METHOD_NAMES = {'pca': 'ACP', 'mca': 'ACM', 'ca': 'AFC', 'clustering': 'Classification'}


def _mv_inputs(df):
    var_types = _var_types(df)
    cat_vars = [v for v, t in var_types.items() if t == 'categorielle']
    num_vars = [v for v, t in var_types.items() if t in ('continue', 'binaire')]
    return cat_vars, num_vars


def _mv_form():
    saved = session.get('multivariate_form') or {}
    return {'method': saved.get('method'), 'selected': saved.get('selected', []), 'n_components': int(saved.get('n_components', 2) or 2),
            'n_clusters': saved.get('n_clusters', 3), 'ca_row': saved.get('ca_row'), 'ca_col': saved.get('ca_col'),
            'cluster_method': saved.get('cluster_method', 'kmeans'), 'cluster_kind': saved.get('cluster_kind', 'numeric')}


def _mv_run(df, form):
    """Lance l'analyse décrite par `form` ; renvoie le résultat avec sa lecture automatique (ou None)."""
    method, selected = form['method'], [v for v in form['selected'] if v in df.columns]
    result = None
    if method == 'pca' and len(selected) >= 2:
        result = run_pca(df, selected, form['n_components'])
    elif method == 'mca' and len(selected) >= 2:
        result = run_mca(df, selected, form['n_components'])
    elif method == 'ca' and form['ca_row'] in df.columns and form['ca_col'] in df.columns:
        result = run_ca(df, form['ca_row'], form['ca_col'])
    elif method == 'clustering' and len(selected) >= 2:
        k = None if str(form['n_clusters']) in ('0', '', 'auto', 'None') else int(form['n_clusters'])
        result = run_clustering(df, selected, k, method=form['cluster_method'], kind=form['cluster_kind'])
    if result is not None:
        result['auto_comment'] = auto_comment_multivariate(result)
        result['user_comment'] = _get_user_comment('multivariate', method)
    return result


@app.route('/multivariate', methods=['GET', 'POST'])
def multivariate():
    df = get_dataframe(display=True)
    if df is None:
        return redirect(url_for('upload'))
    cat_vars, num_vars_all = _mv_inputs(df)
    labels = _data_var_labels(df)

    if request.method == 'POST':
        form = {'method': request.form.get('method'), 'selected': request.form.getlist('variables'),
                'n_components': int(request.form.get('n_components', 2) or 2), 'n_clusters': request.form.get('n_clusters', '3'),
                'ca_row': request.form.get('ca_row'), 'ca_col': request.form.get('ca_col'),
                'cluster_method': request.form.get('cluster_method', 'kmeans'), 'cluster_kind': request.form.get('cluster_kind', 'numeric')}
        session['multivariate_form'] = form                          # tous les paramètres sont conservés pour le prochain GET
        usable = [v for v in form['selected'] if v in df.columns]
        if not ((form['method'] in ('pca', 'mca', 'clustering') and len(usable) >= 2)
                or (form['method'] == 'ca' and form['ca_row'] in df.columns and form['ca_col'] in df.columns)):
            flash(_('Sélectionnez au moins 2 variables.'), 'warning')
        # Post/Redirect/Get : la page n'est jamais la réponse d'un formulaire (sinon « Précédent » du
        # navigateur affiche « Confirmer le nouvel envoi du formulaire » et peut rejouer l'action).
        return redirect(url_for('multivariate'))

    form = _mv_form()
    if not session.get('multivariate_form'):
        # Première visite : ACP sur les variables numériques/binaires par défaut — un premier coup d'œil structurel ne demande
        # pas de choix méthodologique préalable. select_viable_variables() écarte les variables qui, combinées, tomberaient à
        # 0 ligne conjointement renseignée (variables mutuellement exclusives par logique de saut).
        pca_vars = select_viable_variables(df, num_vars_all, min_rows=10) if len(num_vars_all) >= 2 else []
        if len(pca_vars) >= 2:
            form.update(method='pca', selected=pca_vars)
        else:
            mca_vars = select_viable_variables(df, [v for v in cat_vars if 2 <= df[v].nunique() <= 12][:12], min_rows=10, numeric=False) \
                if len(cat_vars) >= 2 else []
            if len(mca_vars) >= 2:
                form.update(method='mca', selected=mca_vars)
    form['selected'] = [v for v in form['selected'] if v in df.columns]

    result = None
    if form['method']:
        try:
            result = _mv_run(df, form)
        except Exception as e:
            # Affiché même sur GET (pas seulement POST) : sinon l'analyse automatique au premier chargement peut échouer sans
            # qu'aucun message n'explique pourquoi la page reste vide.
            flash(_("Erreur d'analyse : %(error)s", error=str(e)), 'danger')

    path = session.get('data_path')
    return render_template('multivariate.html',
                           cat_vars=cat_vars, num_vars=num_vars_all, labels=labels,
                           result=result, method=form['method'], selected_vars=form['selected'],
                           n_components=form['n_components'], n_clusters=form['n_clusters'],
                           ca_row=form['ca_row'], ca_col=form['ca_col'],
                           cluster_method=form['cluster_method'], cluster_kind=form['cluster_kind'],
                           derived=dataset.derived_names(path) if path else [])


@app.route('/multivariate/classes', methods=['POST'])
def multivariate_save_classes():
    """Enregistre la classe de chaque individu comme variable du jeu : elle devient disponible dans toutes les analyses
    (tri à plat, croisements, décomposition par groupe) et dans les exports."""
    path = session.get('data_path')
    df = get_dataframe(display=True)
    form = _mv_form()
    if df is None or form['method'] != 'clustering':
        flash(_("Lancez d'abord une classification."), 'warning')
        return redirect(url_for('multivariate'))
    name = re.sub(r'[^A-Za-z0-9_\- ]', '', (request.form.get('name') or '').strip())[:40] or \
        ('Classe_CAH' if form['cluster_method'] == 'cah' else 'Classe_KMeans')
    try:
        result = _mv_run(df, form)
        full = get_dataframe(full=True)
        by_position = {int(i): lab for i, lab in zip(result['class_index'], result['class_labels'])}
        dataset.save_derived(path, name, by_position, len(full))
        flash(_("Variable « %(name)s » enregistrée (%(n_clusters)s classes, %(n_obs)s individus classés). "
              "Elle est maintenant proposée dans les analyses descriptives et croisées.",
              name=name, n_clusters=result['n_clusters'], n_obs=len(by_position)), 'success')
    except Exception as e:
        flash(_("Enregistrement impossible : %(error)s", error=e), 'danger')
    return redirect(url_for('multivariate'))


@app.route('/multivariate/export.xlsx')
def multivariate_export():
    """Classeur Excel de l'analyse affichée : valeurs propres, contributions, coordonnées, classes."""
    df = get_dataframe(display=True)
    form = _mv_form()
    try:
        result = _mv_run(df, form) if df is not None else None
        if result is None:
            raise ValueError("Lancez d'abord une analyse.")
        buf = io.BytesIO()
        with pd.ExcelWriter(buf, engine='openpyxl') as writer:
            pd.DataFrame({'Indicateur': ['Méthode', 'Individus', 'Variables', 'Lecture automatique'],
                          'Valeur': [result['method'], result.get('n_obs'), result.get('n_vars'), result.get('auto_comment', '')]}
                         ).to_excel(writer, sheet_name='Synthèse', index=False)
            for sheet, frame in (result.get('tables') or {}).items():
                frame.to_excel(writer, sheet_name=sheet[:31], index=not isinstance(frame.index, pd.RangeIndex))
        return send_file(io.BytesIO(buf.getvalue()), as_attachment=True, download_name=f"analyse_{MV_METHOD_NAMES.get(form['method'], 'multivariee')}.xlsx",
                         mimetype='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
    except Exception as e:
        flash(_("Export impossible : %(error)s", error=e), 'warning')
        return redirect(url_for('multivariate'))


# ─── REPORT ───────────────────────────────────────────────────────────────────

@app.route('/report', methods=['GET', 'POST'])
def report():
    df = get_dataframe(display=True)
    if df is None:
        return redirect(url_for('upload'))
    var_types  = _var_types(df)
    cat_vars   = [v for v, t in var_types.items() if t == 'categorielle']
    num_vars   = [v for v, t in var_types.items() if t == 'continue']
    bin_groups = detect_binary_groups(df)

    if request.method == 'POST':
        format_type        = request.form.get('report_format', 'pdf')
        title              = request.form.get('report_title', 'Rapport d\'analyse')
        author             = request.form.get('report_author', 'Analyste')
        selected_analyses  = request.form.getlist('analyses')
        if not selected_analyses:
            selected_analyses = ['descriptive']

        # Debug: log and show which analyses were selected (helps diagnose missing sections)
        app.logger.info('Selected analyses from form: %s', selected_analyses)
        flash(_("Analyses choisies : %(names)s", names=', '.join(selected_analyses)), 'info')
        selected_cat       = request.form.getlist('cat_vars')
        selected_num       = request.form.getlist('num_vars')
        selected_bin_grps  = request.form.getlist('bin_groups')
        crosstabs_row      = request.form.get('crosstabs_row')
        crosstabs_col      = request.form.get('crosstabs_col')
        # Les choix faits sont conservés : si la génération échoue, la page rechargée les reprend
        session['report_form'] = {'cat': selected_cat, 'num': selected_num, 'bin': selected_bin_grps,
                                  'row': crosstabs_row or '', 'col': crosstabs_col or ''}

        extension = 'pdf' if format_type == 'pdf' else ('xlsx' if format_type == 'excel' else 'docx')
        report_path = os.path.join(
            app.config['REPORTS_FOLDER'],
            f'rapport_{uuid.uuid4().hex[:8]}.{extension}')
        try:
            user_comments = session.get('user_comments', {}) or {}
            # ── Multi-enquête : si demandé, on calcule les comparaisons à partir
            # des variables du panier (session) et on les passe au générateur.
            multi_survey_results = []
            multi_survey_meta = None
            if 'multi_survey' in selected_analyses:
                compared = list(session.get('ms_compared_vars', []) or [])
                st = _ms_state()
                surveys, order = st['surveys'], st['order']
                if compared and len(surveys) >= 2:
                    try:
                        mode = session.get('ms_mode', 'phakts')
                        merged = merge_surveys(surveys, mode=mode)
                        multi_survey_meta = {
                            'n_obs': int(len(merged)),
                            'n_vars': int(merged.shape[1] - 1),
                            'n_surveys': len(surveys),
                            'mode': mode,
                        }
                        for v in compared:
                            multi_survey_results.append(_compute_ms_comparison(merged, v, order))
                        apply_fdr(multi_survey_results)
                        multi_survey_meta['synthese'] = _ms_interpret(
                            multi_survey_results, order, _ms_cross_checks(surveys, st['entries'], st['factums']))
                    except Exception as e:
                        flash(_("Erreur multi-enquête dans le rapport : %(error)s", error=e), 'warning')
                elif not compared:
                    flash(_("Aucune variable dans le panier multi-enquête — section ignorée."), 'warning')
                elif len(surveys) < 2:
                    flash(_("Moins de 2 enquêtes — section multi-enquête ignorée."), 'warning')

            diagnostic = _diagnostic_inputs() if 'raw' in selected_analyses else None

            if format_type == 'pdf':
                generate_pdf_report(
                    df, report_path,
                    title=title, author=author,
                    selected_analyses=selected_analyses,
                    cat_vars=selected_cat,
                    num_vars=selected_num,
                    bin_groups=[g for g in bin_groups if g['parent'] in selected_bin_grps],
                    crosstabs_row=crosstabs_row,
                    crosstabs_col=crosstabs_col,
                    user_comments=user_comments,
                    multi_survey_results=multi_survey_results,
                    multi_survey_meta=multi_survey_meta,
                    diagnostic=diagnostic,
                )
            elif format_type == 'excel':
                generate_excel_report(
                    df, report_path,
                    title=title, author=author,
                    selected_analyses=selected_analyses,
                    cat_vars=selected_cat,
                    num_vars=selected_num,
                    bin_groups=[g for g in bin_groups if g['parent'] in selected_bin_grps],
                    crosstabs_row=crosstabs_row,
                    crosstabs_col=crosstabs_col,
                    user_comments=user_comments,
                    multi_survey_results=multi_survey_results,
                    multi_survey_meta=multi_survey_meta,
                    diagnostic=diagnostic,
                )
            else:  # word
                generate_word_report(
                    df, report_path,
                    title=title, author=author,
                    selected_analyses=selected_analyses,
                    cat_vars=selected_cat,
                    num_vars=selected_num,
                    bin_groups=[g for g in bin_groups if g['parent'] in selected_bin_grps],
                    crosstabs_row=crosstabs_row,
                    crosstabs_col=crosstabs_col,
                    user_comments=user_comments,
                    multi_survey_results=multi_survey_results,
                    multi_survey_meta=multi_survey_meta,
                    diagnostic=diagnostic,
                )
            return send_file(report_path, as_attachment=True,
                             download_name=f'{title.replace(" ","_")}.{extension}')
        except Exception as e:
            flash(_('Erreur génération rapport : %(error)s', error=str(e)), 'danger')
        return redirect(url_for('report'))

    # Pré-remplir le formulaire avec les sélections faites dans les onglets
    # descriptive / crosstabs (sinon : tout cocher par défaut, comportement précédent).
    desc_state = session.get('descriptive_form', {})
    ct_state   = session.get('crosstabs_form', {})
    default_cat = desc_state.get('cat') if desc_state else cat_vars
    default_num = desc_state.get('num') if desc_state else num_vars
    default_bin = desc_state.get('bin') if desc_state else [g['parent'] for g in bin_groups]
    default_ct_row = ct_state.get('row_var', '') if ct_state else ''
    default_ct_col = ct_state.get('col_var', '') if ct_state else ''
    saved_report = session.get('report_form')          # dernier rapport demandé (relu après un échec)
    if saved_report:
        default_cat, default_num, default_bin = saved_report['cat'], saved_report['num'], saved_report['bin']
        default_ct_row = saved_report['row'] or default_ct_row
        default_ct_col = saved_report['col'] or default_ct_col

    return render_template('report.html',
                           cat_vars=cat_vars, num_vars=num_vars,
                           bin_groups=bin_groups,
                           default_cat=default_cat,
                           default_num=default_num,
                           default_bin=default_bin,
                           default_ct_row=default_ct_row,
                           default_ct_col=default_ct_col,
                           meta=session.get('data_meta', {}))



# ─── KOBO CONNECT ─────────────────────────────────────────────────────────────

@app.route('/kobo/connect', methods=['GET', 'POST'])
def kobo_connect():
    """Page de connexion KoboToolbox — saisie et validation du token."""
    if request.method == 'POST':
        token           = request.form.get('token', '').strip()
        custom_instance = request.form.get('custom_instance', '').strip()
        if not token:
            flash(_('Veuillez saisir votre token API.'), 'warning')
            return redirect(url_for('kobo_connect'))
        result = validate_token(token, custom_instance=custom_instance or None)
        if result['valid']:
            session['kobo_token']    = token
            session['kobo_username'] = result.get('username', '')
            session['kobo_instance'] = result.get('instance', '')
            kobo_track.resume(token, result.get('instance'))
            flash(
                _("Connecté en tant que <strong>%(username)s</strong> "
                "— Instance : <strong>%(instance)s</strong>.",
                username=result.get('username','—'), instance=result.get('instance_label','KoboToolbox')),
                'success'
            )
            return redirect(url_for('kobo_assets'))
        else:
            flash(_("Connexion échouée : %(error)s", error=result['error']), 'danger')
            return redirect(url_for('kobo_connect'))
    already = bool(session.get('kobo_token'))
    return render_template('kobo_connect.html', already=already,
                           username=session.get('kobo_username', ''),
                           instance=session.get('kobo_instance', ''))


@app.route('/kobo/assets')
def kobo_assets():
    """Liste les formulaires disponibles pour le token en session."""
    token    = session.get('kobo_token')
    instance = session.get('kobo_instance')
    if not token:
        flash(_("Connectez-vous d'abord à KoboToolbox."), 'warning')
        return redirect(url_for('kobo_connect'))
    result = list_assets(token, instance=instance)
    if not result['success']:
        flash(_("Impossible de lister les formulaires : %(error)s", error=result['error']), 'danger')
        return redirect(url_for('kobo_connect'))
    # Mémoriser l'instance si elle a été détectée
    if result.get('instance'):
        session['kobo_instance'] = result['instance']
    return render_template('kobo_connect.html',
                           assets=result['assets'],
                           total=result['total'],
                           username=session.get('kobo_username', ''),
                           instance=session.get('kobo_instance', ''),
                           already=True)


def _deactivated_form_code(uid, name):
    """Code SPAD désactivé correspondant à ce formulaire Kobo, ou None si
    rien n'empêche de le charger pour analyse. Demande explicite : un
    formulaire désactivé dans le registre (Administration → Formulaires) ne
    doit plus non plus être chargeable dans « Analyse de données ».

    Deux façons de reconnaître le formulaire, dans l'ordre :
    1. une correspondance déjà enregistrée (form_mapping.py — la plus
       fiable, explicite) ;
    2. à défaut, une déduction depuis le nom — mais forms_registry.
       name_hints() ne renvoie que les formulaires ACTIFS (c'est le point :
       Suivi ne doit pas deviner un type désactivé), donc on parcourt le
       registre complet ici (include_inactive=True) pour pouvoir détecter
       spécifiquement un nom qui correspond à un formulaire désactivé.
    """
    mapping = form_mapping.load()
    code = next((c for c, u in mapping.items() if u == uid), None)
    if not code:
        name_low = (name or '').lower()
        for f in forms_registry.all_forms(include_inactive=True):
            hint = f.get('name_hint')
            if hint and hint.lower() in name_low:
                code = f['code']
                break
    if not code:
        return None
    form = forms_registry.get(code)
    if form and not form.get('active', True):
        return code
    return None


@app.route('/kobo/load', methods=['POST'])
def kobo_load():
    """
    Charge les soumissions du formulaire sélectionné depuis KoboToolbox.
    Sauvegarde le DataFrame en Excel et redirige vers data_preview
    — même mécanique que le flux upload fichier.
    """
    token = session.get('kobo_token')
    uid   = request.form.get('uid', '').strip()
    name  = request.form.get('name', 'Formulaire KoboToolbox')
    if not token:
        flash(_('Session expirée. Reconnectez-vous à KoboToolbox.'), 'warning')
        return redirect(url_for('kobo_connect'))
    if not uid:
        flash(_('UID de formulaire manquant.'), 'danger')
        return redirect(url_for('kobo_assets'))

    blocked_code = _deactivated_form_code(uid, name)
    if blocked_code:
        flash(
            _("« %(name)s » correspond au formulaire %(code)s, désactivé dans le registre "
            "(Administration → Formulaires) — réactivez-le d'abord pour l'analyser.",
            name=name, code=blocked_code),
            'warning'
        )
        return redirect(url_for('kobo_assets'))

    kobo_sync.stop()  # un nouveau formulaire est chargé : le polling précédent ne s'applique plus
    result = kobo_load_data(token, uid, keep_meta_cols=MS_KEEP_COLS)
    if not result['success']:
        flash(_("Erreur de chargement : %(error)s", error=result['error']), 'danger')
        return redirect(url_for('kobo_assets'))

    df        = result['df']
    fname     = f"kobo_{uuid.uuid4().hex[:8]}.xlsx"
    save_path = os.path.join(app.config['UPLOAD_FOLDER'], fname)
    df.to_excel(save_path, index=False, engine='openpyxl')

    try:                # libellés des modalités (« Sage-femme », pas « sage_femme ») et définition du formulaire (contrôles)
        structure = get_asset_structure(token, uid, instance=session.get('kobo_instance') or None)
        dataset.save_labels(save_path, choice_labels.from_kobo_structure(structure))
        dataset.save_form(save_path, xlsform_checks.from_structure(structure))
    except Exception:
        pass
    session['data_path']           = save_path
    _reset_analysis_state()
    session['data_meta']           = summarize_dataframe(df)
    session['data_meta']['source'] = 'KoboToolbox'
    session['data_meta']['name']   = name
    session['kobo_uid']            = uid
    session['kobo_asset_name']     = name
    session['original_filename']   = f"{name}.xlsx"
    session.pop('child_path', None)

    flash(
        _("<strong>%(name)s</strong> chargé avec succès — "
        "%(n_obs)s soumissions × %(n_vars)s variables analysables.",
        name=name, n_obs=result['n_obs'], n_vars=result['n_vars']),
        'success'
    )
    return redirect(url_for('collecte_dashboard'))


@app.route('/kobo/refresh')
def kobo_refresh():
    """
    Re-télécharge les dernières soumissions du formulaire en session.
    Accessible depuis data_preview via le bouton Rafraîchir.
    """
    token = session.get('kobo_token')
    uid   = session.get('kobo_uid')
    name  = session.get('kobo_asset_name', 'Formulaire KoboToolbox')
    if not token or not uid:
        flash(_('Aucun formulaire KoboToolbox actif en session.'), 'warning')
        return redirect(url_for('kobo_connect'))

    blocked_code = _deactivated_form_code(uid, name)
    if blocked_code:
        flash(
            _("« %(name)s » correspond au formulaire %(code)s, désactivé dans le registre "
            "(Administration → Formulaires) — réactivez-le d'abord pour continuer à l'analyser.",
            name=name, code=blocked_code),
            'warning'
        )
        return redirect(url_for('data_preview'))

    result = kobo_load_data(token, uid)
    if not result['success']:
        flash(_("Erreur de rafraîchissement : %(error)s", error=result['error']), 'danger')
        return redirect(url_for('data_preview'))

    df = result['df']
    old_path = session.get('data_path')
    if old_path and os.path.exists(old_path):
        try: os.remove(old_path)
        except Exception: pass

    fname     = f"kobo_{uuid.uuid4().hex[:8]}.xlsx"
    save_path = os.path.join(app.config['UPLOAD_FOLDER'], fname)
    df.to_excel(save_path, index=False, engine='openpyxl')

    session['data_path']           = save_path
    session['data_meta']           = summarize_dataframe(df)
    session['data_meta']['source'] = 'KoboToolbox'
    session['data_meta']['name']   = name
    kobo_sync.set_baseline(result['n_obs'])

    flash(
        _("Données rafraîchies — %(n_obs)s soumissions "
        "× %(n_vars)s variables.",
        n_obs=result['n_obs'], n_vars=result['n_vars']),
        'success'
    )
    return redirect(url_for('data_preview'))


@app.route('/kobo/disconnect')
def kobo_disconnect():
    """Efface le token KoboToolbox de la session."""
    kobo_sync.stop()
    kobo_track.clear_all()
    for k in ('kobo_token', 'kobo_username', 'kobo_uid', 'kobo_asset_name', 'kobo_instance'):
        session.pop(k, None)
    flash(_('Déconnecté de KoboToolbox.'), 'info')
    return redirect(url_for('kobo_connect'))


# ─── Suivi multi-formulaires (plusieurs enquêtes en parallèle) ────────────────
#
# Complète /kobo/sync/* (qui suit UN formulaire, celui en cours d'analyse) par
# un suivi simultané de PLUSIEURS formulaires — sondage léger (compteur de
# soumissions uniquement, jamais les données complètes) pour rester rapide
# même avec plusieurs formulaires suivis en parallèle.

@app.route('/suivi')
def suivi():
    """Page de suivi multi-formulaires."""
    token = session.get('kobo_token')
    if not token:
        flash(_("Connectez-vous d'abord à KoboToolbox pour suivre des formulaires."), 'warning')
        return redirect(url_for('kobo_connect'))
    instance = session.get('kobo_instance')
    assets_result = list_assets(token, instance=instance)
    assets = assets_result.get('assets', []) if assets_result.get('success') else []
    tracked = kobo_track.list_tracked()
    tracked_uids = {t['uid'] for t in tracked}
    guessed_types = {a['uid']: ref_data.guess_form_type(a['name']) for a in assets}

    # Rôles déjà associés à chaque formulaire Kobo (form_mapping.py) — pré-
    # sélectionne le <select multiple> pour un formulaire déjà suivi, et
    # permet de corriger la sélection sans perdre les rôles déjà en place
    # (voir /suivi/retype, _apply_form_types()).
    mapping = form_mapping.load()
    mapped_codes_by_uid = {}
    for code, uid in mapping.items():
        mapped_codes_by_uid.setdefault(uid, []).append(code)

    # Même logique d'alerte que « Complétude nationale » (validate_mapping) :
    # un type manuellement choisi qui ne correspond pas au nom du formulaire,
    # ou le même type SPAD assigné à 2 formulaires suivis différents, sont
    # des erreurs de sélection qui passeraient sinon inaperçues.
    suivi_avertissements = []
    types_vus = {}
    for t in tracked:
        if not t.get('form_type'):
            continue
        types_vus.setdefault(t['form_type'], []).append(t['name'])
        guess = ref_data.guess_form_type(t['name'])
        if guess and guess != t['form_type']:
            suivi_avertissements.append(
                f"« {t['name']} » est suivi comme {t['form_type']}, mais son nom correspond "
                f"plutôt à {guess} — vérifiez la sélection."
            )
    for code, noms in types_vus.items():
        if len(noms) > 1:
            suivi_avertissements.append(
                f"{code} est assigné à {len(noms)} formulaires suivis différents "
                f"({', '.join(noms)}) — un seul devrait normalement porter ce type."
            )

    return render_template(
        'suivi.html',
        assets=assets,
        tracked_uids=tracked_uids,
        assets_error=None if assets_result.get('success') else assets_result.get('error'),
        form_codes=ref_data.FORM_CODES,
        form_labels=ref_data.FORM_LABELS,
        guessed_types=guessed_types,
        mapped_codes_by_uid=mapped_codes_by_uid,
        suivi_avertissements=suivi_avertissements,
        ai_available=ai_form_assist.available(),
    )


def _parse_target_form(request_form):
    """Lit uid/name/target/form_type communs à /suivi/add et /suivi/target."""
    target_raw = (request_form.get('target') or '').strip()
    form_type = (request_form.get('form_type') or '').strip() or None
    if form_type and form_type not in ref_data.FORM_CODES:
        form_type = None
    target = None
    if target_raw:
        try:
            target = int(target_raw)
            if target <= 0:
                target = None
        except ValueError:
            return None, None, "Cible invalide (nombre entier attendu)."
    return target, form_type, None


def _sync_completude_mapping(form_type, uid):
    """Cas à UN SEUL type — voir _apply_form_types() pour le cas général
    (plusieurs rôles sur un même formulaire, motif roster)."""
    if not form_type:
        return None
    return _apply_form_types(uid, [form_type], prune_others=False)


def _apply_form_types(uid, types, prune_others=True):
    """Associe CE formulaire Kobo (uid) à zéro, un ou PLUSIEURS codes SPAD à
    la fois — un formulaire « roster » (voir forms_registry.py) comme RAA
    Phase 1 porte légitimement plusieurs rôles (DRS/DDS/Superviseur/
    Enquêteurs) sur le même UID, chacun avec sa propre cible déjà définie
    dans le registre (pas de cible manuelle à ressaisir par rôle).

    Si prune_others, retire d'abord toute correspondance EXISTANTE qui
    pointait vers cet uid mais n'est plus dans `types` — sinon changer la
    sélection de rôles laisserait une association périmée (cas réel qui a
    fait disparaître le mapping RAA_DRS/DDS/SUP/ENQ en silence après un
    enregistrement partiel depuis Complétude nationale).

    Renvoie un avertissement (str) si un rôle sélectionné appartient à une
    famille roster (même name_hint) dont un AUTRE rôle n'est pas inclus
    dans la sélection — probablement un oubli — sinon None."""
    types = [t for t in types if t and forms_registry.get(t) and forms_registry.get(t).get('active', True)]
    mapping = form_mapping.load()
    if prune_others:
        for code in list(mapping.keys()):
            if mapping[code] == uid and code not in types:
                mapping.pop(code)
    for t in types:
        mapping[t] = uid
    form_mapping.save(mapping)

    warning = None
    for t in types:
        form = forms_registry.get(t) or {}
        if not form.get('role_filter'):
            continue
        siblings = [
            f['code'] for f in forms_registry.all_forms(include_inactive=False)
            if f['code'] != t and f.get('name_hint') == form.get('name_hint')
            and f.get('grain') in ('enqueteur', 'superviseur')
            and f['code'] not in types
        ]
        if siblings:
            warning = (
                f"{', '.join(siblings)} partage(nt) le même formulaire Kobo (autre(s) rôle(s) "
                f"du même questionnaire) mais n'est/ne sont pas sélectionné(s) — ajoutez-le(s) "
                f"si ce(s) rôle(s) doit/doivent aussi être suivi(s)."
            )
            break
    return warning


def _prune_completude_mapping(uid):
    """Contrepartie de _sync_completude_mapping() : quand un formulaire est
    retiré du suivi (ou supprimé sur Kobo), retire aussi toute correspondance
    SPAD qui pointait encore vers lui — sinon la correspondance reste
    périmée indéfiniment (cas réel : "F5 et F7 pointent vers le même
    formulaire" alors que ce formulaire n'était même plus dans Suivi,
    bloquant le calcul de Complétude nationale)."""
    mapping = form_mapping.load()
    changed = {code: u for code, u in mapping.items() if u != uid}
    if len(changed) != len(mapping):
        form_mapping.save(changed)


def _parse_form_types(request_form):
    """Lit la sélection de rôles (0, 1 ou plusieurs) envoyée par le
    <select multiple> de Suivi multi-formulaires — form_types[] pour la
    sélection multiple, avec repli sur l'ancien champ singulier form_type
    (compat formulaires déjà soumis avant ce changement)."""
    types = [t.strip() for t in request_form.getlist('form_types') if t.strip()]
    legacy = (request_form.get('form_type') or '').strip()
    if legacy and legacy not in types:
        types.append(legacy)
    return types


@app.route('/suivi/add', methods=['POST'])
def suivi_add():
    token = session.get('kobo_token')
    instance = session.get('kobo_instance')
    if not token:
        return jsonify({"success": False, "error": "Non connecté à KoboToolbox."}), 400
    uid = (request.form.get('uid') or '').strip()
    name = (request.form.get('name') or 'Formulaire').strip()
    if not uid:
        return jsonify({"success": False, "error": "Formulaire manquant."}), 400
    types = _parse_form_types(request.form)
    target_raw = (request.form.get('target') or '').strip()
    target = None
    if target_raw:
        try:
            target = int(target_raw)
            if target <= 0:
                target = None
        except ValueError:
            return jsonify({"success": False, "error": "Cible invalide (nombre entier attendu)."}), 400
    # Un seul rôle reconnu : comportement historique (carte avec cible/jauge
    # dédiée). Plusieurs rôles : kobo_track n'a pas de cible unique à afficher
    # — le détail par rôle vit dans Complétude nationale (voir mapped_codes
    # dans _enrich_tracked_district_reel()).
    single_type = types[0] if len(types) == 1 else None
    kobo_track.add(token, instance, uid, name, target=target, form_type=single_type)
    warning = _apply_form_types(uid, types) if types else None
    return jsonify({"success": True, "tracked": kobo_track.list_tracked(), "warning": warning})


@app.route('/suivi/retype', methods=['POST'])
def suivi_retype():
    """Change les rôles SPAD associés à un formulaire DÉJÀ suivi, sans
    redémarrer son sondage (contrairement à /suivi/add, qui recrée l'entrée
    kobo_track et repartirait de compteurs vides) — jusqu'ici, il n'existait
    aucun moyen de corriger un type après le premier ajout au suivi."""
    uid = (request.form.get('uid') or '').strip()
    if not uid:
        return jsonify({"success": False, "error": "Formulaire manquant."}), 400
    if not kobo_track.is_tracked(uid):
        return jsonify({"success": False, "error": "Ce formulaire n'est pas suivi."}), 400
    types = _parse_form_types(request.form)
    single_type = types[0] if len(types) == 1 else None
    current = next((t for t in kobo_track.list_tracked() if t['uid'] == uid), None)
    manual_target = (current or {}).get('target') if (current or {}).get('target_source') == 'manuelle' else None
    kobo_track.set_target(uid, target=manual_target, form_type=single_type)
    warning = _apply_form_types(uid, types)
    return jsonify({"success": True, "tracked": kobo_track.list_tracked(), "warning": warning})


@app.route('/suivi/remove', methods=['POST'])
def suivi_remove():
    uid = (request.form.get('uid') or '').strip()
    kobo_track.remove(uid)
    _prune_completude_mapping(uid)
    return jsonify({"success": True, "tracked": kobo_track.list_tracked()})


@app.route('/suivi/delete_asset', methods=['POST'])
def suivi_delete_asset():
    """Supprime DÉFINITIVEMENT le formulaire sur KoboToolbox (pas seulement
    du suivi local) — pour les formulaires fantômes/sans nom issus d'imports
    échoués, que l'interface Kobo elle-même n'arrive parfois pas à supprimer
    (cas réel signalé)."""
    token = session.get('kobo_token')
    if not token:
        return jsonify({"success": False, "error": "Non connecté à KoboToolbox."}), 401
    uid = (request.form.get('uid') or '').strip()
    if not uid:
        return jsonify({"success": False, "error": "Formulaire manquant."}), 400
    instance = session.get('kobo_instance')
    res = kobo_delete_asset(token, uid, instance=instance)
    if res.get("success"):
        kobo_track.remove(uid)  # au cas où il aurait aussi été suivi
        _prune_completude_mapping(uid)
    return jsonify(res), (200 if res.get("success") else 502)


@app.route('/suivi/target', methods=['POST'])
def suivi_target():
    uid = (request.form.get('uid') or '').strip()
    target, form_type, err = _parse_target_form(request.form)
    if err:
        return jsonify({"success": False, "error": err}), 400
    if not kobo_track.is_tracked(uid):
        return jsonify({"success": False, "error": "Formulaire non suivi."}), 400
    kobo_track.set_target(uid, target=target, form_type=form_type)
    warning = _sync_completude_mapping(form_type, uid)
    return jsonify({"success": True, "tracked": kobo_track.list_tracked(), "warning": warning})


@app.route('/suivi/ai_suggest', methods=['POST'])
def suivi_ai_suggest():
    """Propose un type de formulaire (registre existant ou nouveau) et une
    cible via l'IA (modules/ai_form_assist.py) — pré-remplit uniquement les
    champs du formulaire de suivi côté client, n'enregistre jamais rien lui-
    même. Renvoie {'available': False} sans erreur si ANTHROPIC_API_KEY
    n'est pas configurée (le bouton reste alors masqué côté template)."""
    name = (request.form.get('name') or '').strip()
    if not name:
        return jsonify({'available': False, 'error': 'Nom de formulaire manquant.'}), 400
    return jsonify(ai_form_assist.suggest_for_kobo_form(name))


@app.route('/suivi/ai_analyze_structure', methods=['POST'])
def suivi_ai_analyze_structure():
    """Analyse la structure complète (survey + choices) d'un formulaire
    Kobo pour détecter s'il est rempli par plusieurs rôles distincts (motif
    « roster » — voir forms_registry.py) — voir
    modules/ai_form_assist.py::suggest_multi_role(). Ne propose jamais de
    cible chiffrée ni n'enregistre rien : affiche seulement un diagnostic
    que l'utilisateur utilise pour configurer /admin/forms lui-même."""
    uid = (request.form.get('uid') or '').strip()
    if not uid:
        return jsonify({'available': False, 'error': 'Formulaire manquant.'}), 400
    token = session.get('kobo_token')
    if not token:
        return jsonify({'available': False, 'error': "Non connecté à KoboToolbox."}), 400
    instance = session.get('kobo_instance')
    structure = get_asset_structure(token, uid, instance=instance)
    if not structure.get('success'):
        return jsonify({'available': True, 'error': structure.get('error', 'Lecture de la structure Kobo impossible.')})
    name = (request.form.get('name') or '').strip()
    return jsonify(ai_form_assist.suggest_multi_role(name, structure))


def _enrich_tracked_district_reel(tracked):
    """Ajoute la cible réelle par district (voir cp.district_reel) aux
    formulaires suivis reconnus comme un code SPAD officiel (form_type) —
    réutilise le dernier calcul de « Complétude nationale » en cache s'il
    couvre ce formulaire. Reste None pour les formulaires Kobo non-SPAD :
    kobo_track.py ne connaît volontairement aucun référentiel régions/
    districts pour eux (sondage léger, voir modules/kobo_track.py).

    Ajoute aussi mapped_codes : TOUS les codes SPAD de la correspondance
    Complétude nationale (form_mapping.py) qui pointent vers ce même UID —
    pas seulement t['form_type'] (une seule valeur, affichée par la carte).
    Un formulaire « roster » (voir forms_registry.py) a légitimement
    PLUSIEURS codes sur le même UID (un par rôle) ; sans cette liste, la
    carte ne montre jamais que l'un des deux, ce qui pousse à (re)choisir
    l'autre dans le menu — écrasant silencieusement la bonne correspondance
    de ce second code (cas réel rencontré)."""
    cached = _load_completude_cache()
    district_table = cached.get('district') if cached else None
    mapping = form_mapping.load()
    codes_by_uid = {}
    for code, uid in mapping.items():
        codes_by_uid.setdefault(uid, []).append(code)
    for t in tracked:
        t['district_reel'] = None
        if district_table and t.get('form_type'):
            t['district_reel'] = cp.district_reel(district_table, t['form_type'])
        t['mapped_codes'] = sorted(codes_by_uid.get(t['uid'], []))
    return tracked


@app.route('/suivi/status')
def suivi_status():
    return jsonify({"tracked": _enrich_tracked_district_reel(kobo_track.list_tracked())})


@app.route('/suivi/analyser/<uid>')
def suivi_analyser(uid):
    """Charge ce formulaire suivi dans le flux d'analyse mono-enquête existant."""
    token = session.get('kobo_token')
    if not token:
        flash(_("Connectez-vous d'abord à KoboToolbox."), 'warning')
        return redirect(url_for('kobo_connect'))
    tracked = {t['uid']: t for t in kobo_track.list_tracked()}
    name = tracked.get(uid, {}).get('name', 'Formulaire KoboToolbox')
    kobo_sync.stop()
    result = kobo_load_data(token, uid)
    if not result['success']:
        flash(_("Erreur de chargement : %(error)s", error=result['error']), 'danger')
        return redirect(url_for('suivi'))
    df = result['df']
    fname = f"kobo_{uuid.uuid4().hex[:8]}.xlsx"
    save_path = os.path.join(app.config['UPLOAD_FOLDER'], fname)
    df.to_excel(save_path, index=False, engine='openpyxl')
    session['data_path']           = save_path
    session['data_meta']           = summarize_dataframe(df)
    session['data_meta']['source'] = 'KoboToolbox'
    session['data_meta']['name']   = name
    session['kobo_uid']            = uid
    session['kobo_asset_name']     = name
    session.pop('child_path', None)
    flash(_("<strong>%(name)s</strong> chargé pour analyse — %(n_obs)s soumissions × %(n_vars)s variables.", name=name, n_obs=result['n_obs'], n_vars=result['n_vars']), 'success')
    return redirect(url_for('data_preview'))


# ─── Complétude nationale (référentiel + moteur de complétude) ────────────────
#
# Reproduit le tableau de bord de complétude façon spadapp-zeta.vercel.app :
# l'utilisateur associe chacun des 7 formulaires SPAD à son formulaire Kobo
# réel (un mapping, pas une détection automatique — les UID Kobo ne portent
# aucune information sur le formulaire), puis « Calculer » tire les données
# de chaque formulaire mappé et calcule reçu/cible/taux/statut via
# modules/completeness.py, au regard du référentiel modules/reference_data.py.

def _load_completude_cache():
    """Relit le cache canonique partagé (voir modules/completude_cache.py).

    Historique : avant ce module, le résultat était stocké dans un fichier
    par SESSION (chemin en cookie), avec un filet de sécurité "session ->
    fichier le plus récent du dossier" retiré après un bug réel (une
    session neuve affichait le calcul, potentiellement sans rapport, d'un
    autre utilisateur). Ce risque ne s'applique pas au fichier canonique :
    form_mapping.py (la correspondance SPAD -> Kobo) est déjà global, pas
    par session — il n'existe donc jamais deux calculs "légitimement
    différents" au même instant, seulement des instantanés plus ou moins
    récents du même calcul, tenu à jour automatiquement toutes les 2 min
    (scripts/kobo_completude_refresh.py + timer systemd) et rafraîchissable
    immédiatement via le bouton « Calculer »."""
    return completude_cache.load_cache(app.config['UPLOAD_FOLDER'])


def _kobo_credentials():
    """Jeton/instance Kobo à utiliser pour la Complétude nationale : la session
    de l'utilisateur connecté a priorité, sinon le jeton serveur
    (KOBO_API_TOKEN, KOBO_INSTANCE) — pour que ce tableau reste à jour sans
    qu'aucun rôle (Data ou Invité) n'ait à se connecter à KoboToolbox."""
    token = session.get('kobo_token') or (os.environ.get('KOBO_API_TOKEN') or '').strip() or None
    instance = session.get('kobo_instance') or (os.environ.get('KOBO_INSTANCE') or '').strip() or None
    return token, instance


def _completude_scope(codes=None):
    """Restreint une liste de codes SPAD à ceux réellement associés à un
    formulaire KoboToolbox (form_mapping.py — alimenté automatiquement par
    Suivi multi-formulaires, voir _sync_completude_mapping()).

    ref_data.FORM_CODES liste tout ce que le registre CONNAÎT (des types
    qu'on a un jour su calculer, actifs ou non) — mais un formulaire donné
    peut disparaître de Kobo d'une période de collecte à l'autre sans que le
    registre ne change. Complétude nationale (et ses sous-pages) ne doit
    montrer que ce qui est concrètement suivi sur le terrain en ce moment,
    pas un catalogue figé de 7 formulaires devenus obsolètes. Sans effet
    régressif attendu : un code non mappé n'a de toute façon jamais eu de
    donnée réelle à afficher (voir complude_mapper() pour la persistance de
    la correspondance elle-même, jamais modifiée par cette fonction)."""
    mapped = set(form_mapping.load().keys())
    base = ref_data.FORM_CODES if codes is None else codes
    return [c for c in base if c in mapped]


@app.route('/completude')
def completude():
    # Le menu de correspondance liste les formulaires déjà ajoutés dans
    # « Suivi multi-formulaires » (kobo_track.list_tracked()) plutôt qu'un
    # appel indépendant à l'API Kobo — la sélection reste cohérente entre
    # les deux écrans, et accessible sans session Kobo (y compris au rôle
    # 'invite', qui n'en a jamais). Ajoutez d'abord un formulaire dans
    # Suivi pour qu'il devienne sélectionnable ici.
    assets = [{'uid': t['uid'], 'name': t['name'], 'submission_count': t.get('count')}
              for t in kobo_track.list_tracked()]
    assets_error = None
    mapping = form_mapping.load()
    cached = _load_completude_cache()
    mapping_erreurs, mapping_avertissements = ref_data.validate_mapping(mapping, assets)
    scoped_codes = _completude_scope()
    district_reel = None
    if cached and cached.get('district'):
        district_reel = {code: cp.district_reel(cached['district'], code) for code in scoped_codes}
    return render_template(
        'completude.html',
        assets=assets,
        assets_error=assets_error,
        mapping=mapping,
        form_codes=scoped_codes,
        form_labels=ref_data.FORM_LABELS,
        result=cached['national'] if cached else None,
        district_reel=district_reel,
        computed_at=(cached or {}).get('computed_at'),
        mapping_erreurs=mapping_erreurs,
        mapping_avertissements=mapping_avertissements,
        roster_forms=[f for f in forms_registry.all_forms(include_inactive=False)
                      if f.get('grain') in ('enqueteur', 'superviseur')],
        roster_data=cached.get('roster', {}) if cached else {},
        named_roster_forms=[f for f in forms_registry.all_forms(include_inactive=False)
                             if f.get('grain') == 'roster_national'],
        named_roster_data=cached.get('named_roster', {}) if cached else {},
    )


@app.route('/completude/equipe-spad')
def completude_equipe_spad():
    """Complétude de l'équipe SPAD (motif RAA Phase 1) : regroupe TOUS les
    formulaires roster national (grain 'roster_national' — UGP, Programmes
    de santé...) sur une seule page, détectés automatiquement depuis le
    registre plutôt que codés en dur — un futur formulaire de ce grain y
    apparaîtrait sans changement de code. Volontairement distinct de
    « Complétude par région » : ces entités n'ont pas de dimension
    géographique (voir modules/completeness.py::named_roster_detail())."""
    cached = _load_completude_cache()
    if not cached:
        flash(_("Calculez d'abord la complétude depuis la page « Complétude nationale »."), 'warning')
        return redirect(url_for('completude'))
    forms = [f for f in forms_registry.all_forms(include_inactive=False)
             if f.get('grain') == 'roster_national']
    named_roster = cached.get('named_roster', {})
    return render_template(
        'completude_equipe_spad.html',
        forms=forms, named_roster=named_roster,
        computed_at=(cached or {}).get('computed_at'),
    )


@app.route('/completude/regions')
def completude_regions():
    token = session.get('kobo_token')
    if not token:
        flash(_("Connectez-vous d'abord à KoboToolbox."), 'warning')
        return redirect(url_for('kobo_connect'))
    cached = _load_completude_cache()
    if not cached:
        flash(_("Calculez d'abord la complétude depuis la page « Complétude nationale »."), 'warning')
        return redirect(url_for('completude'))
    return render_template(
        'completude_table.html',
        title='Complétude par région', echelon='région',
        rows=cached['region'], form_codes=_completude_scope(cp.geographic_forms()), form_labels=ref_data.FORM_LABELS,
        computed_at=(cached or {}).get('computed_at'),
    )


@app.route('/completude/districts')
def completude_districts():
    # Lecture seule d'un calcul déjà en cache — aucun besoin d'une session
    # Kobo active (accessible au rôle 'invite', qui n'en a jamais).
    cached = _load_completude_cache()
    if not cached:
        flash(_("Calculez d'abord la complétude depuis la page « Complétude nationale »."), 'warning')
        return redirect(url_for('completude'))
    return render_template(
        'completude_table.html',
        title='Complétude par district', echelon='district',
        rows=cached['district'], form_codes=_completude_scope(cp.geographic_forms()), form_labels=ref_data.FORM_LABELS,
        computed_at=(cached or {}).get('computed_at'),
    )


@app.route('/completude/enqueteurs')
def completude_enqueteurs():
    # Lecture seule d'un calcul déjà en cache — accessible au rôle 'invite'.
    cached = _load_completude_cache()
    if not cached:
        flash(_("Calculez d'abord la complétude depuis la page « Complétude nationale »."), 'warning')
        return redirect(url_for('completude'))
    return render_template(
        'completude_table.html',
        title='Complétude par enquêteur', echelon='enquêteur', sous_titre_label='District',
        rows=cached['enqueteur'], form_codes=_completude_scope(cp.enqueteur_table_forms()), form_labels=ref_data.FORM_LABELS,
        computed_at=(cached or {}).get('computed_at'),
    )


@app.route('/completude/superviseurs')
def completude_superviseurs():
    # Lecture seule d'un calcul déjà en cache — accessible au rôle 'invite'.
    cached = _load_completude_cache()
    if not cached:
        flash(_("Calculez d'abord la complétude depuis la page « Complétude nationale »."), 'warning')
        return redirect(url_for('completude'))
    return render_template(
        'completude_table.html',
        title='Complétude par superviseur', echelon='superviseur', sous_titre_label='District',
        rows=cached['superviseur'], form_codes=_completude_scope(cp.superviseur_table_forms()), form_labels=ref_data.FORM_LABELS,
        computed_at=(cached or {}).get('computed_at'),
    )


@app.route('/completude/enqueteurs/<enq_code>')
def completude_enqueteur_detail(enq_code):
    # Lecture seule d'un calcul déjà en cache — accessible au rôle 'invite'.
    cached = _load_completude_cache()
    if not cached:
        flash(_("Calculez d'abord la complétude depuis la page « Complétude nationale »."), 'warning')
        return redirect(url_for('completude'))
    enq = cached['enqueteur'].get(enq_code)
    if not enq:
        flash(_('Enquêteur introuvable.'), 'warning')
        return redirect(url_for('completude_enqueteurs'))

    etablissements = {c: e for c, e in cached['etablissement'].items() if e['enqueteur_code'] == enq_code}
    etab_codes = set(etablissements)
    zeros = [a for a in cached.get('anomalies_zero', []) if a.get('etablissement_code') in etab_codes]
    excess = [a for a in cached.get('anomalies_excess', []) if a.get('etablissement_code') in etab_codes]

    return render_template(
        'completude_enqueteur_detail.html',
        enq_code=enq_code, enq=enq, etablissements=etablissements,
        form_codes=_completude_scope(cp.enqueteur_table_forms()), form_labels=ref_data.FORM_LABELS,
        anomalies_zero=zeros, anomalies_excess=excess,
        computed_at=(cached or {}).get('computed_at'),
    )


@app.route('/completude/superviseurs/<sup_code>')
def completude_superviseur_detail(sup_code):
    # Lecture seule d'un calcul déjà en cache — accessible au rôle 'invite'.
    cached = _load_completude_cache()
    if not cached:
        flash(_("Calculez d'abord la complétude depuis la page « Complétude nationale »."), 'warning')
        return redirect(url_for('completude'))
    sup = cached['superviseur'].get(sup_code)
    if not sup:
        flash(_('Superviseur introuvable.'), 'warning')
        return redirect(url_for('completude_superviseurs'))

    district_code = sup['sous_titre']
    district = cached['district'].get(district_code)
    etablissements = {c: e for c, e in cached['etablissement'].items() if e['district_code'] == district_code}
    zeros, excess = _anomalies_scope(cached, district_code=district_code)

    superviseur_forms = _completude_scope(cp.superviseur_table_forms())
    return render_template(
        'completude_superviseur_detail.html',
        sup_code=sup_code, sup=sup, district_code=district_code, district=district,
        etablissements=etablissements,
        superviseur_form_codes=list(superviseur_forms),
        # Parmi les formulaires du volet RDM, ceux au grain établissement
        # (motif F02) — la table « détail établissement » ci-dessous s'y
        # adapte plutôt que de supposer qu'il n'y en a toujours qu'un (F02).
        superviseur_etab_form_codes=[c for c in superviseur_forms if c in cp.etablissement_forms()],
        form_labels=ref_data.FORM_LABELS,
        anomalies_zero=zeros, anomalies_excess=excess,
        computed_at=(cached or {}).get('computed_at'),
    )


@app.route('/completude/roster/<form_code>')
def completude_roster_detail(form_code):
    # Lecture seule d'un calcul déjà en cache — accessible au rôle 'invite'.
    cached = _load_completude_cache()
    if not cached:
        flash(_("Calculez d'abord la complétude depuis la page « Complétude nationale »."), 'warning')
        return redirect(url_for('completude'))

    form = forms_registry.get(form_code)
    if not form or form.get('grain') not in ('enqueteur', 'superviseur'):
        flash(_('Formulaire roster introuvable.'), 'warning')
        return redirect(url_for('completude'))

    # Vue combinée par famille (même name_hint → même formulaire Kobo
    # source, plusieurs rôles) — motif RAA Phase 1 : DRS/DDS/Superviseur/
    # Enquêteurs forment UNE SEULE famille, affichée dans UN tableau régional
    # combiné plutôt qu'une page par rôle (voir cp.all_roster_families()).
    hint = form.get('name_hint') or form_code
    families = cached.get('roster_families', {})
    family_data = families.get(hint)
    if not family_data:
        flash(_('Complétude non encore calculée pour ce formulaire.'), 'warning')
        return redirect(url_for('completude'))

    # Regroupe by_district par région, avec nom de région depuis le cache
    cached_regions = cached.get('region', {})
    regions = {}
    for d_code, row in family_data['by_district'].items():
        r_code = row['region_code']
        if r_code not in regions:
            regions[r_code] = {
                'nom': cached_regions.get(r_code, {}).get('nom', r_code),
                'districts': {},
            }
        regions[r_code]['districts'][d_code] = row

    return render_template(
        'completude_roster_detail.html',
        form=form, form_code=form_code, family=family_data,
        regions=regions,
        computed_at=(cached or {}).get('computed_at'),
    )


@app.route('/completude/roster-national/<form_code>')
def completude_roster_national_detail(form_code):
    # Lecture seule d'un calcul déjà en cache — accessible au rôle 'invite'.
    cached = _load_completude_cache()
    if not cached:
        flash(_("Calculez d'abord la complétude depuis la page « Complétude nationale »."), 'warning')
        return redirect(url_for('completude'))

    form = forms_registry.get(form_code)
    if not form or form.get('grain') != 'roster_national':
        flash(_('Formulaire roster national introuvable.'), 'warning')
        return redirect(url_for('completude'))

    data = cached.get('named_roster', {}).get(form_code)
    if not data:
        flash(_('Complétude non encore calculée pour ce formulaire.'), 'warning')
        return redirect(url_for('completude'))

    return render_template(
        'completude_roster_national_detail.html',
        form=form, form_code=form_code, data=data,
        computed_at=(cached or {}).get('computed_at'),
    )


def _anomalies_scope(cached, **scope):
    """Filtre les anomalies (0 % / excédent) déjà calculées selon un ou
    plusieurs codes (region_code / district_code / etablissement_code)."""
    def _match(a):
        return all(a.get(k) == v for k, v in scope.items())
    zeros = [a for a in cached.get('anomalies_zero', []) if _match(a)]
    excess = [a for a in cached.get('anomalies_excess', []) if _match(a)]
    return zeros, excess


@app.route('/completude/regions/<region_code>')
def completude_region_detail(region_code):
    token = session.get('kobo_token')
    if not token:
        flash(_("Connectez-vous d'abord à KoboToolbox."), 'warning')
        return redirect(url_for('kobo_connect'))
    cached = _load_completude_cache()
    if not cached:
        flash(_("Calculez d'abord la complétude depuis la page « Complétude nationale »."), 'warning')
        return redirect(url_for('completude'))
    region = cached['region'].get(region_code)
    if not region:
        flash(_('Région introuvable.'), 'warning')
        return redirect(url_for('completude_regions'))

    districts = {c: d for c, d in cached['district'].items() if d['region_code'] == region_code}
    zeros, excess = _anomalies_scope(cached, region_code=region_code)

    return render_template(
        'completude_region_detail.html',
        region_code=region_code, region=region, districts=districts,
        form_codes=_completude_scope(cp.geographic_forms()), form_labels=ref_data.FORM_LABELS,
        anomalies_zero=zeros, anomalies_excess=excess,
        computed_at=(cached or {}).get('computed_at'),
    )


@app.route('/completude/districts/<district_code>')
def completude_district_detail(district_code):
    # Lecture seule d'un calcul déjà en cache — accessible au rôle 'invite'.
    cached = _load_completude_cache()
    if not cached:
        flash(_("Calculez d'abord la complétude depuis la page « Complétude nationale »."), 'warning')
        return redirect(url_for('completude'))
    district = cached['district'].get(district_code)
    if not district:
        flash(_('District introuvable.'), 'warning')
        return redirect(url_for('completude_districts'))

    etablissements = {c: e for c, e in cached['etablissement'].items() if e['district_code'] == district_code}
    enqueteurs = {c: e for c, e in cached['enqueteur'].items() if e['sous_titre'] == district_code}
    superviseur = next(((c, s) for c, s in cached['superviseur'].items() if s['sous_titre'] == district_code), None)
    zeros, excess = _anomalies_scope(cached, district_code=district_code)

    return render_template(
        'completude_district_detail.html',
        district_code=district_code, district=district, etablissements=etablissements,
        enqueteurs=enqueteurs, superviseur=superviseur,
        form_codes=_completude_scope(cp.geographic_forms()),
        etablissement_form_codes=_completude_scope(cp.etablissement_forms()),
        enqueteur_form_codes=_completude_scope(cp.enqueteur_table_forms()), superviseur_form_codes=_completude_scope(cp.superviseur_table_forms()),
        form_labels=ref_data.FORM_LABELS,
        anomalies_zero=zeros, anomalies_excess=excess,
        computed_at=(cached or {}).get('computed_at'),
    )


@app.route('/completude/etablissements/<etablissement_code>')
def completude_etablissement_detail(etablissement_code):
    # Lecture seule d'un calcul déjà en cache — accessible au rôle 'invite'.
    cached = _load_completude_cache()
    if not cached:
        flash(_("Calculez d'abord la complétude depuis la page « Complétude nationale »."), 'warning')
        return redirect(url_for('completude'))
    etab = cached['etablissement'].get(etablissement_code)
    if not etab:
        flash(_('Établissement introuvable.'), 'warning')
        return redirect(url_for('completude_districts'))

    enqueteur = cached['enqueteur'].get(etab['enqueteur_code'])
    superviseur = next(((c, s) for c, s in cached['superviseur'].items() if s['sous_titre'] == etab['district_code']), None)
    zeros, excess = _anomalies_scope(cached, etablissement_code=etablissement_code)

    return render_template(
        'completude_etablissement_detail.html',
        etablissement_code=etablissement_code, etab=etab,
        enqueteur_code=etab['enqueteur_code'], enqueteur=enqueteur, superviseur=superviseur,
        form_codes=_completude_scope(cp.etablissement_forms()), form_labels=ref_data.FORM_LABELS,
        anomalies_zero=zeros, anomalies_excess=excess,
        computed_at=(cached or {}).get('computed_at'),
    )


@app.route('/completude/anomalies')
def completude_anomalies():
    token = session.get('kobo_token')
    if not token:
        flash(_("Connectez-vous d'abord à KoboToolbox."), 'warning')
        return redirect(url_for('kobo_connect'))
    cached = _load_completude_cache()
    if not cached:
        flash(_("Calculez d'abord la complétude depuis la page « Complétude nationale »."), 'warning')
        return redirect(url_for('completude'))
    return render_template(
        'completude_anomalies.html',
        zeros=cached.get('anomalies_zero', []),
        excess=cached.get('anomalies_excess', []),
        computed_at=(cached or {}).get('computed_at'),
    )


@app.route('/completude/graphiques')
def completude_graphiques():
    token = session.get('kobo_token')
    if not token:
        flash(_("Connectez-vous d'abord à KoboToolbox."), 'warning')
        return redirect(url_for('kobo_connect'))
    cached = _load_completude_cache()
    if not cached:
        flash(_("Calculez d'abord la complétude depuis la page « Complétude nationale »."), 'warning')
        return redirect(url_for('completude'))

    statut_counts = {'zero': 0, 'critique': 0, 'en_cours': 0, 'cible': 0, 'exces': 0, 'verifier': 0}
    for r in cached.get('export', []):
        if r['statut'] in statut_counts:
            statut_counts[r['statut']] += 1

    return render_template(
        'completude_graphiques.html',
        district_table=cached.get('district', {}),
        form_codes=_completude_scope(),
        form_labels=ref_data.FORM_LABELS,
        statut_counts=statut_counts,
        historique=tendance.load_history(10),
        computed_at=(cached or {}).get('computed_at'),
    )


def _export_filename(ext):
    return f"spad_completude_{datetime.datetime.now().strftime('%Y%m%d_%H%M')}.{ext}"


@app.route('/completude/export.csv')
def completude_export_csv():
    cached = _load_completude_cache()
    if not cached:
        flash(_("Calculez d'abord la complétude depuis la page « Complétude nationale »."), 'warning')
        return redirect(url_for('completude'))
    rows = cached.get('export', [])

    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(['région', 'district', 'établissement', 'formulaire', 'libellé formulaire',
                      'cible', 'reçu', 'taux (%)', 'statut'])
    for r in rows:
        writer.writerow([r['region'], r['district'], r['unite'], r['formulaire'], r['formulaire_label'],
                          r['cible'], r['recu'], r['taux'] if r['taux'] is not None else '', r['statut']])

    resp = Response(buf.getvalue(), mimetype='text/csv; charset=utf-8')
    resp.headers['Content-Disposition'] = f'attachment; filename="{_export_filename("csv")}"'
    return resp


@app.route('/completude/export.xlsx')
def completude_export_xlsx():
    cached = _load_completude_cache()
    if not cached:
        flash(_("Calculez d'abord la complétude depuis la page « Complétude nationale »."), 'warning')
        return redirect(url_for('completude'))
    rows = cached.get('export', [])

    df = pd.DataFrame(rows, columns=['region', 'district', 'unite', 'formulaire', 'formulaire_label',
                                      'cible', 'recu', 'taux', 'statut'])
    df.columns = ['Région', 'District', 'Établissement', 'Formulaire', 'Libellé formulaire',
                  'Cible', 'Reçu', 'Taux (%)', 'Statut']
    buf = io.BytesIO()
    with pd.ExcelWriter(buf, engine='openpyxl') as writer:
        df.to_excel(writer, index=False, sheet_name='Complétude')
    buf.seek(0)
    return send_file(
        buf, as_attachment=True, download_name=_export_filename('xlsx'),
        mimetype='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
    )


@app.route('/completude/export.docx')
def completude_export_docx():
    """Rapport de complétude au format Word — voir modules/completude_report.py
    (structure inspirée d'un compte rendu de débriefing terrain fourni par
    l'utilisateur : indicateurs clés, points d'alerte, complétude par
    formulaire/district, actions suggérées à partir des anomalies détectées)."""
    cached = _load_completude_cache()
    if not cached:
        flash(_("Calculez d'abord la complétude depuis la page « Complétude nationale »."), 'warning')
        return redirect(url_for('completude'))
    ref = ref_data.load()
    docx_bytes = completude_report.build_docx(
        cached, ref, computed_at=(cached or {}).get('computed_at'))
    buf = io.BytesIO(docx_bytes)
    return send_file(
        buf, as_attachment=True, download_name=_export_filename('docx'),
        mimetype='application/vnd.openxmlformats-officedocument.wordprocessingml.document',
    )


# ─── Projets d'enquête génériques (Kobo/ODK — hors référentiel SPAD) ──────────
#
# Généralise le suivi de complétude (reçu/cible/taux/statut) à n'importe
# quelle autre enquête, à partir d'un fichier de référence fourni par
# l'utilisateur (colonnes minimales : code, cible) plutôt que du référentiel
# SPAD figé. Voir modules/projets.py pour le détail.

@app.route('/projets')
def projets_liste():
    token = session.get('kobo_token')
    instance = session.get('kobo_instance')
    assets = []
    assets_error = None
    if token:
        assets_result = list_assets(token, instance=instance)
        assets = assets_result.get('assets', []) if assets_result.get('success') else []
        assets_error = None if assets_result.get('success') else assets_result.get('error')
    return render_template(
        'projets.html',
        projets=proj.list_projets(),
        kobo_connected=bool(token),
        assets=assets,
        assets_error=assets_error,
    )


@app.route('/projets/creer', methods=['POST'])
def projets_creer():
    nom = (request.form.get('nom') or '').strip()
    champ_unite = (request.form.get('champ_unite') or '').strip()
    kobo_uid = (request.form.get('kobo_uid') or '').strip() or None
    kobo_name = (request.form.get('kobo_name') or '').strip() or None
    fac = (request.form.get('factum') or '').strip()

    if not nom or not champ_unite:
        flash(_("Nom du projet et champ d'identification de l'unité obligatoires."), 'warning')
        return redirect(url_for('projets_liste'))
    if 'reference' not in request.files or request.files['reference'].filename == '':
        flash(_('Fichier de référence manquant (colonnes minimales : code, cible).'), 'warning')
        return redirect(url_for('projets_liste'))
    if fac and not study_factum.parse(fac)['valid']:
        flash(_('Factum invalide : ') + ' '.join(study_factum.parse(fac)['errors']), 'danger')
        return redirect(url_for('projets_liste'))

    f = request.files['reference']
    if not allowed_file(f.filename):
        flash(_('Format non supporté pour le fichier de référence (.xlsx / .xls attendu).'), 'danger')
        return redirect(url_for('projets_liste'))

    try:
        entry = proj.create_projet(
            nom, f, champ_unite,
            kobo_uid=kobo_uid, kobo_name=kobo_name,
            kobo_instance=session.get('kobo_instance'),
            factum=study_factum.parse(fac)['normalized'] if fac else '',
        )
    except ValueError as e:
        flash(str(e), 'danger')
        return redirect(url_for('projets_liste'))

    flash(_("Projet « %(nom)s » créé — %(n)s unité(s) dans le référentiel.", nom=entry['nom'], n=entry['n_unites']), 'success')
    return redirect(url_for('projets_detail', projet_id=entry['id']))


@app.route('/projets/<projet_id>')
def projets_detail(projet_id):
    p = proj.get_projet(projet_id)
    if not p:
        flash(_('Projet introuvable.'), 'warning')
        return redirect(url_for('projets_liste'))
    result = proj.load_result(projet_id)
    token = session.get('kobo_token')
    instance = session.get('kobo_instance')
    assets = []
    if token:
        assets_result = list_assets(token, instance=instance)
        assets = assets_result.get('assets', []) if assets_result.get('success') else []
    return render_template(
        'projet_detail.html',
        p=p, assets=assets, kobo_connected=bool(token),
        unites=result['unites'] if result else None,
        groupes=result['groupes'] if result else None,
        analyse_resume=proj.load_analyse_resume(projet_id),
        rapport_disponible=bool(proj.rapport_path(projet_id)),
    )


@app.route('/projets/<projet_id>/factum', methods=['POST'])
def projets_factum(projet_id):
    fac = (request.form.get('factum') or '').strip()
    res = study_factum.parse(fac) if fac else {'valid': True, 'normalized': '', 'errors': []}
    if not res['valid']:
        flash(_('Factum invalide : ') + ' '.join(res['errors']), 'danger')
    elif proj.set_factum(projet_id, res['normalized']):
        flash(_('Factum du projet enregistré.') if fac else _('Factum du projet retiré.'), 'success')
    return redirect(url_for('projets_detail', projet_id=projet_id))


@app.route('/projets/<projet_id>/lier', methods=['POST'])
def projets_lier(projet_id):
    p = proj.get_projet(projet_id)
    if not p:
        flash(_('Projet introuvable.'), 'warning')
        return redirect(url_for('projets_liste'))
    kobo_uid = (request.form.get('kobo_uid') or '').strip()
    kobo_name = (request.form.get('kobo_name') or '').strip()
    if kobo_uid:
        proj.update_kobo_link(projet_id, kobo_uid, kobo_name, kobo_instance=session.get('kobo_instance'))
        flash(_("Formulaire KoboToolbox « %(kobo_name)s » associé au projet.", kobo_name=kobo_name), 'success')
    return redirect(url_for('projets_detail', projet_id=projet_id))


@app.route('/projets/<projet_id>/calculer', methods=['POST'])
def projets_calculer(projet_id):
    p = proj.get_projet(projet_id)
    if not p:
        flash(_('Projet introuvable.'), 'warning')
        return redirect(url_for('projets_liste'))
    token = session.get('kobo_token')
    if not token:
        flash(_("Connectez-vous d'abord à KoboToolbox."), 'warning')
        return redirect(url_for('kobo_connect'))
    if not p.get('kobo_uid'):
        flash(_("Associez d'abord un formulaire KoboToolbox à ce projet."), 'warning')
        return redirect(url_for('projets_detail', projet_id=projet_id))

    res = kobo_load_data(token, p['kobo_uid'], instance=p.get('kobo_instance') or session.get('kobo_instance'))
    if not res.get('success'):
        flash(_("Erreur de chargement : %(error)s", error=res.get('error')), 'danger')
        return redirect(url_for('projets_detail', projet_id=projet_id))

    reference = proj.load_reference(projet_id)
    unites = proj.unit_completeness(reference, p['champ_unite'], res['df'])
    groupes = proj.group_completeness(unites)
    proj.save_result(projet_id, unites, groupes)

    flash(_("Complétude recalculée — %(n_obs)s soumissions traitées.", n_obs=res['n_obs']), 'success')
    return redirect(url_for('projets_detail', projet_id=projet_id))


# ─── Analyse épidémiologique générique (XLSForm → dictionnaire → rapport) ─────
#
# Étend un projet avec un XLSForm optionnel : dictionnaire de variables
# auto-généré (suggestions éditables), puis statistiques univariées, scores
# composites, stratification et rapport Word — pour n'importe quel
# questionnaire, pas seulement les formulaires SPAD. Voir modules/
# xlsform_dictionary.py et modules/enquete_analyse.py.

@app.route('/projets/<projet_id>/xlsform', methods=['POST'])
def projets_xlsform(projet_id):
    p = proj.get_projet(projet_id)
    if not p:
        flash(_('Projet introuvable.'), 'warning')
        return redirect(url_for('projets_liste'))
    if 'xlsform' not in request.files or request.files['xlsform'].filename == '':
        flash(_("Fichier XLSForm manquant (feuilles 'survey' et 'choices' attendues)."), 'warning')
        return redirect(url_for('projets_detail', projet_id=projet_id))
    f = request.files['xlsform']
    if not allowed_file(f.filename):
        flash(_('Format non supporté (.xlsx / .xls attendu).'), 'danger')
        return redirect(url_for('projets_detail', projet_id=projet_id))

    try:
        n = proj.attach_xlsform(projet_id, f)
    except ValueError as e:
        flash(str(e), 'danger')
        return redirect(url_for('projets_detail', projet_id=projet_id))

    flash(_("XLSForm chargé — dictionnaire généré (%(n)s variables). Révisez-le avant de lancer l'analyse.", n=n),
          'success')
    return redirect(url_for('projets_dictionnaire', projet_id=projet_id))


@app.route('/projets/<projet_id>/dictionnaire')
def projets_dictionnaire(projet_id):
    p = proj.get_projet(projet_id)
    if not p:
        flash(_('Projet introuvable.'), 'warning')
        return redirect(url_for('projets_liste'))
    dic = proj.load_dictionnaire(projet_id)
    if dic is None:
        flash(_("Aucun XLSForm attaché à ce projet."), 'warning')
        return redirect(url_for('projets_detail', projet_id=projet_id))
    return render_template(
        'projet_dictionnaire.html', p=p,
        lignes=dic.to_dict('records'),
        domaines_existants=sorted({d for d in dic['domaine'] if d}),
    )


@app.route('/projets/<projet_id>/dictionnaire/save', methods=['POST'])
def projets_dictionnaire_save(projet_id):
    p = proj.get_projet(projet_id)
    if not p:
        flash(_('Projet introuvable.'), 'warning')
        return redirect(url_for('projets_liste'))
    dic = proj.load_dictionnaire(projet_id)
    if dic is None:
        flash(_("Aucun XLSForm attaché à ce projet."), 'warning')
        return redirect(url_for('projets_detail', projet_id=projet_id))

    for i in dic.index:
        nom = dic.at[i, 'nom']
        dic.at[i, 'role'] = request.form.get(f'role_{nom}', dic.at[i, 'role'])
        dic.at[i, 'domaine'] = (request.form.get(f'domaine_{nom}') or '').strip()
        dic.at[i, 'inclure_score_composite'] = request.form.get(f'inclure_{nom}') == 'on'
        dic.at[i, 'sens_item'] = request.form.get(f'sens_{nom}', '')
        dic.at[i, 'valeurs_favorables'] = (request.form.get(f'favorables_{nom}') or '').strip()

    proj.save_dictionnaire(projet_id, dic)
    flash(_('Dictionnaire enregistré.'), 'success')
    return redirect(url_for('projets_dictionnaire', projet_id=projet_id))


@app.route('/projets/<projet_id>/analyser', methods=['POST'])
def projets_analyser(projet_id):
    p = proj.get_projet(projet_id)
    if not p:
        flash(_('Projet introuvable.'), 'warning')
        return redirect(url_for('projets_liste'))
    if proj.load_dictionnaire(projet_id) is None:
        flash(_("Attachez et validez un dictionnaire avant de lancer l'analyse."), 'warning')
        return redirect(url_for('projets_detail', projet_id=projet_id))
    token = session.get('kobo_token')
    if not token:
        flash(_("Connectez-vous d'abord à KoboToolbox."), 'warning')
        return redirect(url_for('kobo_connect'))
    if not p.get('kobo_uid'):
        flash(_("Associez d'abord un formulaire KoboToolbox à ce projet."), 'warning')
        return redirect(url_for('projets_detail', projet_id=projet_id))

    res = kobo_load_data(token, p['kobo_uid'], instance=p.get('kobo_instance') or session.get('kobo_instance'))
    if not res.get('success'):
        flash(_("Erreur de chargement : %(error)s", error=res.get('error')), 'danger')
        return redirect(url_for('projets_detail', projet_id=projet_id))

    try:
        proj.run_analysis(projet_id, res['df'])
    except Exception as e:
        flash(_("Erreur pendant l'analyse : %(error)s", error=e), 'danger')
        return redirect(url_for('projets_detail', projet_id=projet_id))

    flash(_("Analyse terminée — %(n_obs)s soumissions traitées. Rapport disponible au téléchargement.", n_obs=res['n_obs']),
          'success')
    return redirect(url_for('projets_detail', projet_id=projet_id))


@app.route('/projets/<projet_id>/rapport.docx')
def projets_rapport_docx(projet_id):
    p = proj.get_projet(projet_id)
    if not p:
        flash(_('Projet introuvable.'), 'warning')
        return redirect(url_for('projets_liste'))
    path = proj.rapport_path(projet_id)
    if not path:
        flash(_("Aucun rapport disponible — lancez d'abord l'analyse."), 'warning')
        return redirect(url_for('projets_detail', projet_id=projet_id))
    fname = f"rapport_analyse_{p['nom'].replace(' ', '_')}.docx"
    return send_file(
        path, as_attachment=True, download_name=fname,
        mimetype='application/vnd.openxmlformats-officedocument.wordprocessingml.document',
    )


@app.route('/projets/<projet_id>/supprimer', methods=['POST'])
def projets_supprimer(projet_id):
    proj.delete_projet(projet_id)
    flash(_('Projet supprimé.'), 'info')
    return redirect(url_for('projets_liste'))


@app.route('/completude/mapper', methods=['POST'])
def completude_mapper():
    # On part du mapping existant (et non d'un dict vide) : cette route ne
    # doit modifier que les codes réellement présents dans le formulaire
    # soumis (les formulaires actifs au moment de l'affichage de la page).
    # Un code temporairement désactivé dans le registre (donc absent de
    # ref_data.FORM_CODES à cet instant) ne doit jamais perdre son
    # association déjà enregistrée simplement parce que ce bouton a été
    # cliqué — sinon désactiver puis réactiver un formulaire effacerait sa
    # correspondance Kobo sans qu'aucun utilisateur ne l'ait demandé.
    mapping = form_mapping.load()
    n_soumis = 0
    for code in ref_data.FORM_CODES:
        uid = (request.form.get(f'uid_{code}') or '').strip()
        if uid:
            mapping[code] = uid
            n_soumis += 1
        else:
            mapping.pop(code, None)
    form_mapping.save(mapping)
    flash(_("Correspondance enregistrée pour %(n_soumis)s formulaire(s) sur %(n_total)s.", n_soumis=n_soumis, n_total=len(ref_data.FORM_CODES)), 'success')
    return redirect(url_for('completude'))


@app.route('/completude/calculer', methods=['POST'])
def completude_calculer():
    token, instance = _kobo_credentials()
    mapping = form_mapping.load()
    if not token:
        flash(_("Connectez-vous d'abord à KoboToolbox."), 'warning')
        return redirect(url_for('completude'))
    if not mapping:
        flash(_("Associez au moins un formulaire avant de calculer."), 'warning')
        return redirect(url_for('completude'))

    # Filet de sécurité : un même formulaire Kobo mappé sur 2 codes SPAD
    # différents est toujours une erreur de sélection (jamais un cas
    # légitime) — elle fausserait silencieusement les taux des deux
    # formulaires concernés si on la laissait passer. Voir
    # modules/reference_data.py::validate_mapping().
    assets_result = list_assets(token, instance=instance)
    assets = assets_result.get('assets', []) if assets_result.get('success') else []
    mapping_erreurs, avertissements = ref_data.validate_mapping(mapping, assets)
    if mapping_erreurs:
        for e in mapping_erreurs:
            flash(_("Correspondance incorrecte : %(error)s", error=e), 'danger')
        return redirect(url_for('completude'))

    ref = ref_data.load()
    # Même calcul, même fichier canonique que le rafraîchissement automatique
    # toutes les 2 min (scripts/kobo_completude_refresh.py) — voir
    # modules/completude_cache.py. Cliquer ici force juste un recalcul
    # immédiat plutôt que d'attendre le prochain passage du timer, ex.
    # juste après avoir changé la correspondance formulaire.
    cache, errors, n_ok = completude_cache.build_cache(ref, token, instance, mapping)
    if cache is None:
        flash(_("Calcul impossible — erreurs : ") + " · ".join(errors), 'danger')
        return redirect(url_for('completude'))

    tendance.add_snapshot(cache['national'])  # un point d'historique par jour calendaire (voir modules/tendance.py)
    computed_at = datetime.datetime.now().strftime('%d/%m/%Y %H:%M:%S')
    completude_cache.save_cache(cache, app.config['UPLOAD_FOLDER'], computed_at)

    if errors:
        flash(_("Calcul partiel — erreurs : ") + " · ".join(errors), 'warning')
    else:
        flash(_("Complétude calculée pour %(n_ok)s formulaire(s).", n_ok=n_ok), 'success')
    return redirect(url_for('completude'))


# ─── Actualisation automatique KoboToolbox (polling en tâche de fond) ─────────
#
# Application desktop mono-utilisateur, sans URL publique : impossible de
# recevoir un webhook KoboToolbox en conditions réelles (voir note sur
# /webhook/kobo plus bas). L'actualisation « quasi temps réel » repose donc
# sur un sondage périodique de l'API, dans un thread dédié (modules/kobo_sync.py).
# Les nouvelles données ne remplacent jamais silencieusement le jeu de données
# en cours d'analyse : l'utilisateur les applique explicitement.

@app.route('/kobo/sync/start', methods=['POST'])
def kobo_sync_start():
    token    = session.get('kobo_token')
    instance = session.get('kobo_instance')
    uid      = session.get('kobo_uid')
    name     = session.get('kobo_asset_name', 'Formulaire KoboToolbox')
    if not token or not uid:
        return jsonify({"success": False, "error": "Aucun formulaire KoboToolbox actif en session."}), 400

    payload = request.get_json(silent=True) or {}
    try:
        interval = int(payload.get('interval_seconds', 300))
    except (TypeError, ValueError):
        interval = 300

    baseline = (session.get('data_meta') or {}).get('n_obs')
    kobo_sync.start(token, uid, instance, name, interval, baseline)
    return jsonify({"success": True, "status": kobo_sync.status()})


@app.route('/kobo/sync/stop', methods=['POST'])
def kobo_sync_stop():
    kobo_sync.stop()
    _clear_autosync_resume()
    return jsonify({"success": True})


@app.route('/kobo/sync/status')
def kobo_sync_status():
    return jsonify(kobo_sync.status())


@app.route('/kobo/sync/apply', methods=['POST'])
def kobo_sync_apply():
    """Applique les nouvelles soumissions détectées par le polling en cours."""
    df = kobo_sync.pop_pending_df()
    if df is None:
        return jsonify({"success": False, "error": "Aucune nouvelle donnée à appliquer."}), 400

    name     = session.get('kobo_asset_name', 'Formulaire KoboToolbox')
    old_path = session.get('data_path')
    if old_path and os.path.exists(old_path):
        try: os.remove(old_path)
        except Exception: pass

    fname     = f"kobo_{uuid.uuid4().hex[:8]}.xlsx"
    save_path = os.path.join(app.config['UPLOAD_FOLDER'], fname)
    df.to_excel(save_path, index=False, engine='openpyxl')

    session['data_path']           = save_path
    session['data_meta']           = summarize_dataframe(df)
    session['data_meta']['source'] = 'KoboToolbox'
    session['data_meta']['name']   = name
    session.pop('child_path', None)

    # La synchronisation automatique (polling en arrière-plan) contournait
    # jusqu'ici l'historique de "Suivi d'un formulaire" ET le mirroir partagé
    # pour le rôle invité (voir _mirror_collecte_shared()) — seuls
    # collecte_sync_run()/collecte_refresh() les mettaient à jour. Un
    # visiteur ne voyait donc jamais les soumissions arrivées par
    # auto-synchronisation, même après leur apparition côté Data (cas réel
    # constaté : 1 soumission bien reçue et visible en session Data, mais
    # absente de la vue partagée Invité).
    state_path = _collecte_state_path()
    state = load_state(state_path)
    state = append_sync_event(state, state_path, form_name=name, count=len(df), status='réussi', target=state.get('target'))
    _mirror_collecte_shared(df, name, state)

    return jsonify({"success": True, "n_obs": len(df), "n_vars": int(df.shape[1])})


# ─── Webhook KoboToolbox (REST Services) ──────────────────────────────────────
#
# NOTE : cet endpoint ne peut recevoir de requêtes que si l'application est
# exposée sur une URL publique (ex. tunnel ngrok/Cloudflare) — non configuré
# à ce jour. En l'état, KoboToolbox (hébergé dans le cloud) ne peut pas
# atteindre 127.0.0.1 sur le poste de l'utilisateur : ce chemin est inactif
# tant qu'aucun tunnel n'est mis en place. Le mécanisme actif est le polling
# ci-dessus (/kobo/sync/*). À corriger avant toute mise en service de ce
# webhook : il écrit dans `session`, qui est liée au cookie de la requête
# entrante (celle de KoboToolbox) et non à la session du navigateur de
# l'utilisateur — la mise à jour ne serait donc pas visible dans l'interface.

@app.route('/webhook/kobo', methods=['GET', 'POST'])
def kobo_webhook():
    """
    Endpoint reçu par KoboToolbox REST Services à chaque nouvelle soumission.
    GET  → retourne 200 + JSON de confirmation (test de connectivité KoboToolbox).
    POST → reçoit la soumission JSON, la sauvegarde et recharge le DataFrame en session.
    """
    if request.method == 'GET':
        return jsonify({'status': 'ok', 'service': 'SPAD Analyzer Webhook'}), 200

    payload = request.get_json(silent=True) or request.form.to_dict()
    if not payload:
        return jsonify({'status': 'error', 'message': 'Corps vide'}), 400

    # Accumulation des soumissions dans un fichier NDJSON local
    webhook_dir  = os.path.join(app.config['UPLOAD_FOLDER'], 'webhook')
    os.makedirs(webhook_dir, exist_ok=True)
    webhook_file = os.path.join(webhook_dir, 'submissions.jsonl')

    with open(webhook_file, 'a', encoding='utf-8') as f:
        f.write(json.dumps(payload, ensure_ascii=False) + '\n')

    # Reconstruction du DataFrame et mise à jour de la session
    try:
        rows = []
        with open(webhook_file, 'r', encoding='utf-8') as f:
            for line in f:
                line = line.strip()
                if line:
                    rows.append(json.loads(line))
        if rows:
            df_raw   = pd.DataFrame(rows)
            df_clean = clean_kobo_dataframe(df_raw)
            fname    = f"webhook_{uuid.uuid4().hex[:8]}.xlsx"
            fpath    = os.path.join(app.config['UPLOAD_FOLDER'], fname)
            df_clean.to_excel(fpath, index=False)
            meta = summarize_dataframe(df_clean)
            session['data_path']          = fpath
            session['original_filename']  = 'KoboToolbox (webhook)'
            session['data_meta']          = meta
    except Exception as e:
        app.logger.error(f'Webhook rebuild error: {e}')

    return jsonify({'status': 'ok', 'received': True}), 200


# ─── API JSON (AJAX) ──────────────────────────────────────────────────────────

@app.route('/api/kobo/assets')
def api_kobo_assets():
    """Endpoint JSON — liste les formulaires (appel AJAX)."""
    token = session.get('kobo_token')
    if not token:
        return jsonify({'success': False, 'error': 'Non connecté.'})
    return jsonify(list_assets(token))


@app.route('/api/kobo/asset_info')
def api_kobo_asset_info():
    """Endpoint JSON — info d'un formulaire par UID (appel AJAX)."""
    token = session.get('kobo_token')
    uid   = request.args.get('uid', '')
    if not token or not uid:
        return jsonify({'success': False, 'error': 'Paramètres manquants.'})
    return jsonify(get_asset_info(token, uid))


@app.route('/kobo/diagnostic', methods=['GET', 'POST'])
def kobo_diagnostic():
    """Diagnostic KoboToolbox — teste chaque instance × endpoint."""
    from modules.kobo_connector import diagnose as kobo_diagnose
    results = []
    token   = ''
    if request.method == 'POST':
        token = request.form.get('token', '').strip()
        if token:
            results = kobo_diagnose(token)

    rows_html = ''
    global_ok = False

    for inst in results:
        base      = inst.get('instance', '')
        reachable = inst.get('reachable', False)
        username  = inst.get('username', '')
        label     = '🌍 ONU/WHO/GPEI' if 'humanitarian' in base else '🌐 Publique'

        ep_rows = ''
        for ep in inst.get('endpoints', []):
            s  = ep.get('status', '')
            hc = ep.get('http_code', '—')
            er = ep.get('error', '')
            if s == 'ok':
                icon = '✅'; color = '#17A589'; global_ok = True
            elif 'invalide' in s:
                icon = '🔑'; color = '#E67E22'
            elif s == 'injoignable':
                icon = '🚫'; color = '#C0392B'
            elif s == 'ssl_error':
                icon = '🔒'; color = '#E67E22'
            elif s == 'timeout':
                icon = '⏱'; color = '#E67E22'
            else:
                icon = '❓'; color = '#85929E'

            ep_rows += f"""
            <tr>
              <td style="font-family:monospace;font-size:.78rem">{ep['endpoint']}</td>
              <td><span style="color:{color};font-weight:700">{icon} {s}</span></td>
              <td class="text-center"><span class="badge bg-secondary">{hc}</span></td>
              <td style="font-size:.75rem;color:#C0392B">{er}</td>
            </tr>"""

        border = '#17A589' if reachable else '#C0392B'
        rows_html += f"""
        <div class="card mb-3" style="border-left:4px solid {border}">
          <div class="card-header d-flex justify-content-between align-items-center"
               style="background:#F8F9FA">
            <span style="font-weight:700;color:#1A5276">{label} &nbsp;·&nbsp; {base}</span>
            {'<span style="color:#17A589;font-weight:700">✅ Connecté — ' + username + '</span>'
              if username else
              '<span style="color:#C0392B">✗ Non connecté</span>'}
          </div>
          <div class="card-body p-0">
            <table class="table table-sm mb-0">
              <thead><tr>
                <th>Endpoint testé</th><th>Statut</th>
                <th class="text-center">HTTP</th><th>Détail</th>
              </tr></thead>
              <tbody>{ep_rows}</tbody>
            </table>
          </div>
        </div>"""

    # Conseil final
    conseil = ''
    if results:
        if global_ok:
            conseil = '''<div class="alert alert-success mt-3">
              ✅ <strong>Connexion opérationnelle.</strong>
              Retournez à <a href="/kobo/connect">la page de connexion</a>
              et entrez votre token — il sera accepté.
            </div>'''
        else:
            all_ep_statuses = [
                ep.get('status','')
                for inst in results
                for ep in inst.get('endpoints', [])
            ]
            if any('invalide' in s for s in all_ep_statuses):
                conseil = '''<div class="alert alert-warning mt-3">
                  🔑 <strong>Token invalide ou expiré.</strong><br>
                  Régénérez votre clé API : KoboToolbox → Profil →
                  Paramètres du compte → Sécurité → <strong>Clé API → Régénérer</strong>.
                </div>'''
            elif any(s == 'injoignable' for s in all_ep_statuses):
                conseil = '''<div class="alert alert-danger mt-3">
                  🚫 <strong>Instances injoignables.</strong><br>
                  Vérifiez votre connexion internet. Si vous êtes derrière un
                  proxy ONU/WHO, contactez votre administrateur réseau.
                </div>'''
            else:
                conseil = '''<div class="alert alert-warning mt-3">
                  ❓ <strong>Résultat inattendu.</strong>
                  Copiez les détails ci-dessus et partagez-les pour analyse.
                </div>'''

    html = f"""<!DOCTYPE html>
<html lang="fr"><head>
  <meta charset="UTF-8">
  <title>Diagnostic KoboToolbox</title>
  <link rel="stylesheet"
        href="https://cdn.jsdelivr.net/npm/bootstrap@5.3.3/dist/css/bootstrap.min.css">
  <style>
    body {{ background:#F0F4F8; font-family:'Inter',sans-serif; padding:30px }}
    .card {{ border-radius:10px; box-shadow:0 1px 6px rgba(0,0,0,.08) }}
    thead th {{ background:#1A5276; color:#fff; font-size:.75rem;
               text-transform:uppercase; letter-spacing:.05em }}
  </style>
</head><body>
<div style="max-width:800px;margin:0 auto">
  <h4 style="color:#1A5276;margin-bottom:4px">🔍 Diagnostic KoboToolbox</h4>
  <p class="text-muted small mb-4">
    Teste chaque instance × endpoint pour identifier la cause exacte.
  </p>

  <div class="card p-4 mb-4">
    <form method="POST">
      <label class="form-label fw-bold">Token API</label>
      <input type="password" name="token" class="form-control mb-3"
             placeholder="Collez votre token ici…" required
             style="font-family:monospace;font-size:.85rem"/>
      <button type="submit" class="btn btn-primary me-2">▶ Lancer le diagnostic</button>
      <a href="/" class="btn btn-outline-secondary">← Application</a>
    </form>
  </div>

  {rows_html}
  {conseil}
</div></body></html>"""

    return html


# ─── XLSForm IMPORT (V2 — handoff depuis PHAKTS·STUDIO) ──────────────────────
# Permet à PHAKTS de pousser son XLSForm directement dans SPAD pour
# prévisualisation de la structure (sans passer par un upload manuel).

# Origines web supplémentaires (hors 127.0.0.1/localhost) autorisées à
# appeler ces endpoints en cross-origin avec cookies — ex. le sous-domaine
# PHAKTS Studio en déploiement VPS (studio.spad-analyzer... appelant
# spad-analyzer...), qui n'est ni du 127.0.0.1 ni du localhost.
_CORS_EXTRA_ORIGINS = {o.strip() for o in os.environ.get('CORS_EXTRA_ORIGINS', '').split(',') if o.strip()}


@app.after_request
def _add_cors_for_local(resp):
    """Autorise les appels iframe-to-other-port en mode embarqué Electron,
    et les origines listées dans CORS_EXTRA_ORIGINS (déploiement web)."""
    origin = request.headers.get('Origin', '')
    if (origin.startswith('http://127.0.0.1:') or origin.startswith('http://localhost:')
            or origin in _CORS_EXTRA_ORIGINS):
        resp.headers['Access-Control-Allow-Origin'] = origin
        resp.headers['Access-Control-Allow-Methods'] = 'POST, GET, OPTIONS'
        resp.headers['Access-Control-Allow-Headers'] = 'Content-Type'
        resp.headers['Access-Control-Allow-Credentials'] = 'true'
        resp.headers['Vary'] = 'Origin'
    return resp


@app.route('/api/xlsform-import', methods=['POST', 'OPTIONS'])
def xlsform_import():
    """Reçoit un XLSForm .xlsx envoyé par PHAKTS, le stocke et le résume."""
    if request.method == 'OPTIONS':
        return ('', 204)

    if 'file' not in request.files:
        return jsonify({'error': "Aucun fichier 'file' dans la requête."}), 400
    f = request.files['file']
    if not f.filename:
        return jsonify({'error': 'Nom de fichier vide.'}), 400

    fname = secure_filename(f.filename) or 'phakts_xlsform.xlsx'
    if not fname.lower().endswith('.xlsx'):
        fname += '.xlsx'

    target_dir = os.path.join(app.config['UPLOAD_FOLDER'], 'xlsforms')
    os.makedirs(target_dir, exist_ok=True)
    saved_path = os.path.join(target_dir, fname)
    f.save(saved_path)

    # Parse the XLSForm pour le récap
    try:
        survey = pd.read_excel(saved_path, sheet_name='survey')
        try:
            choices = pd.read_excel(saved_path, sheet_name='choices')
        except Exception:
            choices = pd.DataFrame()
        try:
            settings = pd.read_excel(saved_path, sheet_name='settings')
        except Exception:
            settings = pd.DataFrame()
    except Exception as e:
        return jsonify({'error': f'XLSForm invalide : {e}'}), 400

    form_title = ''
    if not settings.empty and 'form_title' in settings.columns:
        form_title = str(settings.iloc[0].get('form_title', '') or '')

    session['xlsform_path'] = saved_path
    session['xlsform_title'] = form_title or fname

    return jsonify({
        'ok': True,
        'form_title': form_title or fname,
        'questions': int(len(survey)),
        'choices': int(len(choices)),
        'preview_url': url_for('xlsform_preview', _external=False)
    })


@app.route('/api/kobo/deploy-xlsform', methods=['POST'])
def kobo_deploy_xlsform():
    """Déploie le XLSForm importé depuis PHAKTS dans le compte KoboToolbox de l'utilisateur."""
    saved_path = session.get('xlsform_path')
    if not saved_path or not os.path.exists(saved_path):
        return jsonify({'success': False, 'error': "Aucun XLSForm à déployer. Importez-le d'abord depuis l'onglet Conception PHAKTS."}), 400

    token = session.get('kobo_token')
    if not token:
        return jsonify({'success': False, 'error': "Connectez-vous d'abord à KoboToolbox (onglet Mes formulaires).",
                        'need_kobo_connect': True}), 401

    name = session.get('xlsform_title') or 'PHAKTS XLSForm'
    instance = session.get('kobo_instance')
    custom = session.get('kobo_custom_instance')

    res = deploy_xlsform(token, saved_path, name=name, instance=instance, custom_instance=custom)
    status = 200 if res.get('success') else 502
    return jsonify(res), status


@app.route('/api/kobo/import-and-deploy-xlsform', methods=['POST', 'OPTIONS'])
def kobo_import_and_deploy_xlsform():
    """Importe ET déploie le XLSForm en une seule requête.

    Remplace l'enchaînement import (/api/xlsform-import) puis déploiement
    (/api/kobo/deploy-xlsform) utilisé par PHAKTS Studio : ce dernier
    dépendait de session['xlsform_path'], fixé par le PREMIER appel, pour
    être encore présent lors du SECOND — deux requêtes cross-origin
    séparées (studio.spad-analyzer... → spad-analyzer...) séparées dans
    le temps, ce qui s'est avéré fragile en pratique (cas réel observé :
    le déploiement échouait avec "Aucun XLSForm à déployer" juste après
    un import qui venait pourtant de réussir). En combinant les deux en
    une seule requête atomique, il n'y a plus de valeur de session à
    faire survivre d'un appel à l'autre pour cette étape.
    """
    if request.method == 'OPTIONS':
        return ('', 204)

    token = session.get('kobo_token')
    if not token:
        return jsonify({'success': False, 'error': "Connectez-vous d'abord à KoboToolbox (onglet Mes formulaires).",
                        'need_kobo_connect': True}), 401

    if 'file' not in request.files:
        return jsonify({'success': False, 'error': "Aucun fichier 'file' dans la requête."}), 400
    f = request.files['file']
    if not f.filename:
        return jsonify({'success': False, 'error': 'Nom de fichier vide.'}), 400

    fname = secure_filename(f.filename) or 'phakts_xlsform.xlsx'
    if not fname.lower().endswith('.xlsx'):
        fname += '.xlsx'

    target_dir = os.path.join(app.config['UPLOAD_FOLDER'], 'xlsforms')
    os.makedirs(target_dir, exist_ok=True)
    saved_path = os.path.join(target_dir, fname)
    f.save(saved_path)

    try:
        pd.read_excel(saved_path, sheet_name='survey')
        try:
            settings = pd.read_excel(saved_path, sheet_name='settings')
        except Exception:
            settings = pd.DataFrame()
    except Exception as e:
        return jsonify({'success': False, 'error': f'XLSForm invalide : {e}'}), 400

    form_title = ''
    if not settings.empty and 'form_title' in settings.columns:
        form_title = str(settings.iloc[0].get('form_title', '') or '')
    name = form_title or fname

    # Même comportement qu'avant pour /xlsform/preview (aperçu post-déploiement).
    session['xlsform_path'] = saved_path
    session['xlsform_title'] = name

    instance = session.get('kobo_instance')
    custom = session.get('kobo_custom_instance')
    res = deploy_xlsform(token, saved_path, name=name, instance=instance, custom_instance=custom)
    status = 200 if res.get('success') else 502
    return jsonify(res), status


@app.route('/xlsform/preview')
def xlsform_preview():
    """Affiche la structure du XLSForm importé depuis PHAKTS."""
    saved_path = session.get('xlsform_path')
    if not saved_path or not os.path.exists(saved_path):
        return render_template('xlsform_preview.html',
                               imported=False,
                               form_title='', survey=[], choices=[])

    survey_df = pd.read_excel(saved_path, sheet_name='survey').fillna('')
    try:
        choices_df = pd.read_excel(saved_path, sheet_name='choices').fillna('')
    except Exception:
        choices_df = pd.DataFrame()

    return render_template(
        'xlsform_preview.html',
        imported=True,
        form_title=session.get('xlsform_title', ''),
        survey=survey_df.to_dict(orient='records'),
        choices=choices_df.to_dict(orient='records'),
        survey_cols=list(survey_df.columns),
        choices_cols=list(choices_df.columns) if not choices_df.empty else [],
    )


# Reprise de la synchronisation Kobo automatique éventuellement interrompue
# par un redémarrage du processus (déploiement, crash) — voir
# _resume_autosync_if_any(). Exécuté une fois à l'import du module, donc
# aussi bien pour `python3 app.py` (local) que pour `gunicorn app:app`
# (production, --workers 1 : un seul processus, donc une seule reprise).
_resume_autosync_if_any()


if __name__ == '__main__':
    app.run(debug=True, port=5050)
