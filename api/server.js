// ─────────────────────────────────────────────────────────────────────────────
//  PHAKTS·STUDIO — Serveur API Express
//  v1.0.0 · Dr Jean-Marc B. KORANDJI / SPAD-WHO
// ─────────────────────────────────────────────────────────────────────────────

require("dotenv").config();
const express = require("express");
const cors = require("cors");
const helmet = require("helmet");
const rateLimit = require("express-rate-limit");
const Anthropic = require("@anthropic-ai/sdk");
const { GoogleGenerativeAI } = require("@google/generative-ai");
const multer = require("multer");
const path = require("path");
const fs = require("fs");
const os = require("os");
const crypto = require("crypto");
const pdf = require("pdf-parse");
const mammoth = require("mammoth");

let { PHAKTS_SYSTEM_PROMPT, PHAKTS_MODEL, PHAKTS_MAX_TOKENS, GRAMMAR_VERSION } = require("./grammar");
const { buildXLSForm } = require("./xlsform");
const { DEFAULT_DPF_CATALOGUE, formatDpfSection, insertBeforeInstructions, dpfListKey, canonicalListModalites, parseFactum } = require("../public/phakts-core.js");

// ── Hot-reload de la grammaire (grammar.js + le noyau partagé qui contient le
// prompt) — dev uniquement : fs.watch échoue dans un bundle asar, ignoré. ──
const GRAMMAR_PATHS = [path.join(__dirname, "grammar.js"), path.join(__dirname, "../public/phakts-core.js")];
for (const grammarPath of GRAMMAR_PATHS) {
  try {
    fs.watch(grammarPath, { persistent: false }, (eventType) => {
      if (eventType !== "change") return;
      try {
        for (const p of GRAMMAR_PATHS) delete require.cache[require.resolve(p)];
        const reloaded = require("./grammar");
        PHAKTS_SYSTEM_PROMPT = reloaded.PHAKTS_SYSTEM_PROMPT;
        PHAKTS_MODEL = reloaded.PHAKTS_MODEL;
        PHAKTS_MAX_TOKENS = reloaded.PHAKTS_MAX_TOKENS;
        GRAMMAR_VERSION = reloaded.GRAMMAR_VERSION;
        console.log("[grammar] ✅ Grammaire rechargée automatiquement");
      } catch (err) {
        console.error("[grammar] ❌ Erreur de rechargement:", err.message);
      }
    });
  } catch (err) {
    console.log("[grammar] hot-reload disabled (packaged mode)");
  }
}

// ── Storage for learned codification examples ──
// In packaged mode the bundled directory is read-only, so the launcher
// (electron-main.js) injects PHAKTS_DATA_DIR pointing to userData.
const DATA_DIR = process.env.PHAKTS_DATA_DIR || path.join(__dirname, "../data");
const LEARNED_FILE = path.join(DATA_DIR, "learned.json");
if (!fs.existsSync(DATA_DIR)) fs.mkdirSync(DATA_DIR, { recursive: true });

function loadLearned() {
  try {
    if (fs.existsSync(LEARNED_FILE)) {
      return JSON.parse(fs.readFileSync(LEARNED_FILE, "utf8"))
        .map(r => ({ ...r, statut: REVIEW_STATUSES.includes(r.statut) ? r.statut : "propose" }));
    }
  } catch (_) {}
  return [];
}

// ── Circuit du Comité DPF ──
// Toute codification mémorisée entre « proposée » ; le Comité la valide ou la
// rejette. Une codification rejetée ne sert plus d'exemple au LLM ni au moteur
// hors ligne ; elle reste au registre avec son motif.
const REVIEW_STATUSES = ["propose", "valide", "rejete"];

/** Entrée du registre nettoyée : champs de codification + Factum + revue. */
function learnedEntry(r, defaults = {}) {
  const factum = parseFactum(r.factum || defaults.factum || "");
  return {
    libelle: String(r.libelle || "").slice(0, 500),
    pf_question: String(r.pf_question || "").slice(0, 200),
    pf_modalites: String(r.pf_modalites || "").slice(0, 1000),
    pf_skip: String(r.pf_skip || "").slice(0, 300),
    factum: factum.valid ? factum.normalized : "",
    statut: REVIEW_STATUSES.includes(r.statut) ? r.statut : "propose",
    motif: String(r.motif || "").slice(0, 500),
    transcode: String(r.transcode || "").replace(/[^A-Za-z0-9_]/g, "").slice(0, 80),
    decided_by: String(r.decided_by || "").slice(0, 100),
    decided_at: r.decided_at ? String(r.decided_at).slice(0, 40) : "",
    learned_at: r.learned_at ? String(r.learned_at).slice(0, 40) : new Date().toISOString(),
  };
}

// ── Référentiel Administratif (Règle 16 : Région/District/Établissement/
// Superviseur/Enquêteur) — persisté côté serveur pour qu'un import fait UNE
// fois (n'importe où) soit disponible pour tous les navigateurs/sessions,
// au lieu de dépendre du localStorage propre à chaque origine (cas réel :
// importé sur un port/domaine, absent — donc listes Kobo vides sans le
// savoir — sur un autre).
const ADMIN_REF_FILE = path.join(DATA_DIR, "admin_referentiel.json");

// Ancien nom de liste (décision SPAD du 04/12/2026) : accepté, réécrit sous le nom actuel.
const ADMIN_LIST_RENAMES = { Admin_Etablissement_Sante_: "Admin_Etablissement_Sanitaire_" };
const renameAdminList = (n) => ADMIN_LIST_RENAMES[n] || n;

function loadAdminRef() {
  try {
    if (fs.existsSync(ADMIN_REF_FILE)) {
      return JSON.parse(fs.readFileSync(ADMIN_REF_FILE, "utf8"))
        .map((r) => (r && r.list_name ? { ...r, list_name: renameAdminList(r.list_name) } : r));
    }
  } catch (_) {}
  return [];
}

function saveAdminRef(rows) {
  fs.writeFileSync(ADMIN_REF_FILE, JSON.stringify(rows, null, 2), "utf8");
}

function saveLearned(arr) {
  fs.writeFileSync(LEARNED_FILE, JSON.stringify(arr, null, 2), "utf8");
}

// ── Catalogue des listes standard du DPF (panneau « D » de l'onglet DPF) —
// côté serveur pour être le même dans tous les navigateurs ET atteindre le
// LLM en ligne. Tant que personne ne l'a enregistré, les valeurs par défaut
// du noyau partagé s'appliquent (saved: false).
const DPF_CATALOGUE_FILE = path.join(DATA_DIR, "dpf_catalogue.json");

function loadDpfCatalogue() {
  try {
    if (fs.existsSync(DPF_CATALOGUE_FILE)) {
      const cat = JSON.parse(fs.readFileSync(DPF_CATALOGUE_FILE, "utf8"));
      if (Array.isArray(cat.lists)) return { ...cat, abbreviations: cat.abbreviations || [], saved: true };
    }
  } catch (_) {}
  return { ...DEFAULT_DPF_CATALOGUE, saved: false };
}

function saveDpfCatalogue(cat) {
  const tmp = DPF_CATALOGUE_FILE + ".tmp";
  fs.writeFileSync(tmp, JSON.stringify(cat, null, 2), "utf8");
  fs.renameSync(tmp, DPF_CATALOGUE_FILE);
}

/** Prompt système + listes standard du DPF + exemples mémorisés */
function buildAugmentedPrompt() {
  let prompt = insertBeforeInstructions(PHAKTS_SYSTEM_PROMPT, formatDpfSection(loadDpfCatalogue()));
  const learned = loadLearned();
  const lines = statut => learned.filter(r => r.statut === statut).map(r => {
    let line = '- "' + (r.libelle || '').replace(/"/g, "'") + '" → ' + (r.pf_question || '');
    if (r.pf_modalites && r.pf_modalites.trim()) line += '            ' + r.pf_modalites.trim();
    return line;
  }).join('\n');
  const valides = lines("valide"), proposes = lines("propose");
  if (valides) prompt = insertBeforeInstructions(prompt, '\n\nEXEMPLES VALIDÉS PAR LE COMITÉ DPF (référence à suivre):\n' + valides);
  if (proposes) prompt = insertBeforeInstructions(prompt, '\n\nEXEMPLES MÉMORISÉS (proposés, pas encore validés par le Comité DPF):\n' + proposes);
  return prompt;
}

// ── Helper : map une erreur LLM (Anthropic/Gemini/OpenCode) vers une réponse
// HTTP avec un CODE stable et un message clair en FR (utilisé par tous les
// endpoints qui codifient). PROVIDER_META est défini plus bas (section
// Config), après les variables d'environnement qu'il utilise.
function respondWithApiError(res, err, route = '') {
  const status = err.status;
  const msg = String(err.message || '');
  const lc = msg.toLowerCase();
  // err.provider : posé par createLLMMessage() sur le fournisseur qui a
  // RÉELLEMENT échoué en dernier (peut différer de LLM_PROVIDER si la
  // bascule de secours a été tentée) — sans ça, un échec de Gemini après
  // bascule depuis Anthropic serait à tort rapporté comme une erreur
  // Anthropic.
  const provider = err.provider || LLM_PROVIDER;
  const meta = PROVIDER_META[provider] || PROVIDER_META.anthropic;
  const providerName = meta.name;
  const isMeteredFree = provider !== 'anthropic'; // Gemini/OpenCode : modèles gratuits ou à quota, contrairement à Anthropic (crédit prépayé only)
  console.error(`[${route}] ${providerName} err ${status}: ${msg.slice(0, 200)}`);

  // Quota gratuit épuisé (Gemini/OpenCode: 429 "quota"/"RESOURCE_EXHAUSTED") ou
  // crédit épuisé (Anthropic: 400 "credit balance")
  if (lc.includes('credit balance') || lc.includes('billing') || lc.includes('payment') ||
      (isMeteredFree && (lc.includes('quota') || lc.includes('resource_exhausted')))) {
    // Bascule de secours tentée : chaque fournisseur a échoué, on les cite tous
    // (sinon seul le dernier essayé apparaît, ex. « crédit Anthropic » alors que
    // Gemini, le principal, est lui aussi épuisé).
    if (Array.isArray(err.attempts) && err.attempts.length > 1) {
      const reason = (a) => {
        const m = a.message.toLowerCase();
        const aMeta = PROVIDER_META[a.provider] || PROVIDER_META.anthropic;
        if (a.provider !== 'anthropic' && (a.status === 429 || m.includes('quota') || m.includes('resource_exhausted'))) {
          return a.provider === 'gemini'
            ? 'quota gratuit Gemini épuisé (renouvelé chaque jour vers 8h GMT)'
            : `quota ${aMeta.name} épuisé pour le moment`;
        }
        if (a.provider === 'anthropic' && (m.includes('credit balance') || m.includes('billing'))) {
          return 'crédit Anthropic insuffisant';
        }
        return `${aMeta.name} indisponible`;
      };
      return res.status(402).json({
        error: 'Aucun fournisseur IA disponible : ' + err.attempts.map(reason).join(' ; ') + '.',
        code: "low_balance",
        help_url: meta.helpUrlBilling,
        details: "Réessayez plus tard (les quotas gratuits se renouvellent périodiquement), ou rechargez/configurez un fournisseur payant pour un usage immédiat.",
      });
    }
    return res.status(402).json({
      error: meta.quotaMsg,
      code: "low_balance",
      help_url: meta.helpUrlBilling,
      details: meta.quotaDetails,
    });
  }

  // Clé invalide
  if (status === 401 || lc.includes('authentication') || lc.includes('invalid api key') ||
      lc.includes('api_key_invalid') || lc.includes('invalid x-api-key') ||
      (lc.includes('not found') && lc.includes('api key'))) {
    return res.status(401).json({
      error: `Clé API ${providerName} invalide ou révoquée.`,
      code: "invalid_key",
      help_url: meta.helpUrlKey,
      details: meta.keyDetails,
    });
  }

  // Quota / rate limit (hors quota gratuit déjà traité ci-dessus)
  if (status === 429 || lc.includes('rate limit') || lc.includes('too many requests')) {
    return res.status(429).json({
      error: `Trop de requêtes en peu de temps (rate limit ${providerName}).`,
      code: "rate_limit",
      details: "Attendez 30 secondes puis réessayez.",
    });
  }

  // Surcharge serveur
  if (status === 529 || status === 503 || lc.includes('overloaded') || lc.includes('unavailable')) {
    return res.status(503).json({
      error: `Les serveurs ${providerName} sont saturés.`,
      code: "overloaded",
      details: "Réessayez dans quelques secondes.",
    });
  }

  // Modèle inconnu / erreur de paramètres
  if (status === 400) {
    return res.status(400).json({
      error: `Paramètres invalides envoyés à ${providerName} : ` + msg.slice(0, 200),
      code: "bad_request",
    });
  }

  return res.status(500).json({ error: `Erreur ${providerName} : ` + msg });
}

// ── Smart radical builder : extrait un radical PHAKTS propre depuis le libellé ──
// Stop-words FR exhaustifs + extraction des noms-clés.
const FR_STOPWORDS = new Set([
  // déterminants
  'le','la','les','l','un','une','des','du','de','d','au','aux',
  // possessifs / démonstratifs / personnels
  'votre','vos','mon','ma','mes','son','sa','ses','notre','nos','leur','leurs',
  'ce','cet','cette','ces','je','tu','il','elle','nous','vous','ils','elles','on','y',
  'me','te','se','lui','leur','moi','toi','soi','eux',
  // mots interrogatifs
  'quel','quelle','quels','quelles','comment','combien','pourquoi','quand','ou','qui','que','qu','quoi',
  // verbes courants
  'est','sont','etre','ete','etais','etait','etiez','etions','etaient','soit','soient',
  'a','as','ai','avez','avons','avoir','aurez','aurai','auront','avais','avait','avaient',
  'fait','faites','font','faire','faut','peut','peuvent','pouvez','peux','pouvoir',
  'doit','doivent','devez','devons','devoir','sait','savez','savons','savoir',
  'va','vas','vont','allez','allons','aller','viens','venez','vient','viennent','venir',
  'trouve','trouvez','trouvent','trouvons','trouver','situe','situee','situees','situes','situer',
  // prépositions
  'a','en','sur','sous','par','pour','avec','sans','rapport','vers','envers','dans','chez',
  'entre','depuis','pendant','apres','avant','contre','selon','dont','des',
  // conjonctions et marqueurs
  'et','ou','mais','donc','or','ni','car','si','que','parce','tant','aussi','meme','tres','plus','moins',
  // négations
  'ne','pas','non','plus','jamais','rien','aucun','aucune','nul','nulle',
  // misc fréquents et non discriminants
  'oui','si','peut','etre','autre','autres','divers','meme','memes',
  // mots de remplissage que PHAKTS ignore historiquement
  'lieu','cas','fois','temps','partie','type','moyen','manière','facon',
]);

function extractRadicalFromLibelle(libelle, maxWords = 4) {
  if (!libelle) return '';
  // Normalise : minuscules, accents, parenthèses, ponctuation
  let s = String(libelle).toLowerCase()
    .normalize('NFD').replace(/[̀-ͯ]/g, '')
    .replace(/\([^)]*\)/g, ' ')
    .replace(/\[[^\]]*\]/g, ' ')
    .replace(/[?!.,;:'"\-—–«»]/g, ' ')
    .replace(/\s+/g, ' ').trim();

  // Tokenise et filtre les stop-words / mots courts
  const tokens = s.split(/\s+/).filter(t => t && t.length >= 2 && !FR_STOPWORDS.has(t));
  if (!tokens.length) return '';

  // Garde les N premiers tokens significatifs, capitalise
  const cap = w => w.charAt(0).toUpperCase() + w.slice(1);
  return tokens.slice(0, maxWords).map(cap).join('_');
}

// Détecte si un radical est jugé "douteux" (issu d'une codification LLM moisie)
// → on tentera une reconstruction depuis le libellé.
function isRadicalSuspect(radical) {
  if (!radical) return true;
  const r = radical;
  // Préfixes de déterminants français (= LLM a oublié la règle)
  if (/^(Quel(?:le)?s?|Combien|Comment|Pourquoi|Quand|Ou|Avez_Vous|Est_Ce_Que)_/i.test(r)) return true;
  // Verbes intercalés (Trouve, Se_Trouve)
  if (/(_Trouvez?_|_Se_Trouve)/i.test(r)) return true;
  return false;
}

// ── Post-processing : nettoyage des codifications PHAKTS ──
// Filet de sécurité côté serveur qui corrige les erreurs courantes du LLM.
// Si le radical produit par le LLM est suspect, on le reconstruit depuis
// le libellé original à l'aide de extractRadicalFromLibelle.
// lists : listes du catalogue DPF (loadDpfCatalogue().lists).
function sanitizePhaktsItem(item, lists = []) {
  if (!item || !item.pf_question || typeof item.pf_question !== 'string') return item;
  const listKeys = new Set(lists.map(l => dpfListKey(l.identifiant)));
  let pf = item.pf_question;
  let modal = String(item.pf_modalites || '');

  const TYPE_RX = /^(.+?)(__(?:B|C|E|G|X|1|2|Z|A|SRC).*)$/;
  const m = pf.match(TYPE_RX);
  if (!m) return item;

  let radical = m[1];
  let rest = m[2]; // tout ce qui commence par __TYPE...
  const oldRadical = radical;

  // 1. Si le radical est suspect, RECONSTRUIRE depuis le libellé original
  if (isRadicalSuspect(radical) && item.libelle) {
    const fromLibelle = extractRadicalFromLibelle(item.libelle, 4);
    if (fromLibelle && fromLibelle.length >= 4) {
      radical = fromLibelle;
    }
  }

  // 2. Strip déterminants/verbes interrogatifs (par sécurité, même si la 1 a tourné)
  radical = radical
    .replace(/^Quel(?:le)?s?_/i, '')        // Quel, Quelle, Quels, Quelles
    .replace(/^Combien_(de_|d_)?/i, '')
    .replace(/^Pourquoi_/i, '')
    .replace(/^Comment_/i, '')
    .replace(/^Quand_/i, '')
    .replace(/^Ou_/i, '')
    .replace(/^Avez_Vous_/i, '')
    .replace(/^Est_Ce_Que_/i, '')
    .replace(/_Trouvez?_/gi, '_')
    .replace(/_Se_Trouve(_|$)/gi, '$1')
    // Retire les segments d'une seule lettre (résidus d', l', n', s', t', j', m', c'),
    // partie par partie : « __ » sépare radical et déterminants
    // (Fumer_Conso__FRQ devenait Fumer_Conso_FRQ).
    .split('__').map(part => part.split('_').filter(s => s.length >= 2 || /^\d/.test(s)).join('_')).filter(Boolean).join('__')
    .replace(/^_+|_+$/g, '');

  if (!radical) radical = oldRadical;  // safety: never empty

  // 3. Détecte list_key = radical complet (ou variante) après __X!N*M
  // ex: "Quelle_Distance_Trouve__X!1*1Quelle_Distance_Trouve_"
  const listMatch = rest.match(/^(__X!\d*\*\d*)([A-Za-z][A-Za-z0-9_]*?_)$/);
  // Ne jamais recalibrer une list_key du référentiel administratif partagé
  // (Admin_Region_Sanitaire_, Admin_District_Sanitaire_, etc. — Règle 16) :
  // ce ne sont pas des radicaux générés par le LLM mais des noms de liste
  // fixes du Dictionnaire Genesis, souvent >18 caractères par construction.
  // Idem pour les listes du catalogue DPF : Combustible_Cuisson__X!1*1
  // Combustible_Cuisson_ est la réutilisation voulue d'un nom officiel, pas
  // l'erreur « liste = radical ».
  if (listMatch && !listMatch[2].startsWith('Admin_') && !listKeys.has(dpfListKey(listMatch[2]))) {
    const oldListKey = listMatch[2].replace(/_$/, '');
    // Si la list_key est trop longue, ou égale (ou très proche) du radical →
    // la remplacer par un nom court basé sur le PREMIER segment du radical.
    if (oldListKey === oldRadical.replace(/_+$/, '') ||
        oldListKey === radical.replace(/_+$/, '') ||
        oldListKey.length > 18 ||
        /^Quelles?_|^Quels_|^Combien_/i.test(oldListKey)) {
      const segments = radical.split('_').filter(Boolean);
      const shortKey = segments[0] + '_';   // ex: Distance_Habitation → Distance_
      rest = listMatch[1] + shortKey;
      // Met à jour les modalités si elles utilisent l'ancien list_key
      const modalRx = new RegExp(
        '\\b' + oldListKey.replace(/[.*+?^${}()|[\]\\]/g, '\\$&') + '_?\\s*=', 'g');
      modal = modal.replace(modalRx, shortKey + '=');
    }
  }

  const newPf = radical + rest;
  // 4. Liste citée sans sa définition « Liste_=[…] » (sinon Oui/Non dans Kobo)
  modal = canonicalListModalites(newPf, modal, lists);
  if (newPf !== pf || modal !== item.pf_modalites) {
    console.log(`[sanitize] "${pf}" → "${newPf}"`);
  }
  return { ...item, pf_question: newPf, pf_modalites: modal };
}

// Nettoie les items d’une réponse LLM avec le catalogue DPF courant (lu une fois)
function sanitizeItems(items) {
  const lists = loadDpfCatalogue().lists;
  return (items || []).map(it => sanitizePhaktsItem(it, lists));
}

// Garde-fou de FORME uniquement pour le bloc "actions" de l'Agent IA (panneau
// permanent, PHAKTS·STUDIO.html) — jamais de validation métier ici : elle a
// lieu côté client juste avant application (_actionCard()/applyFn dans
// PHAKTS·STUDIO.html), qui compare chaque action à l'état RÉEL au moment du
// clic (jamais à ce que l'IA croyait voir). Ce filtre sert uniquement à ce
// qu'une action malformée (ou un tab/op halluciné) ne casse pas le rendu du
// client — purement défensif.
// Les clés "tab" correspondent EXACTEMENT aux noms internes d'onglet déjà
// utilisés côté client (currentTabName dans PHAKTS·STUDIO.html — "input" =
// Codification, pas un 4e nom inventé), pour que tabContext.key et le champ
// "tab" d'une action désignent toujours la même chose sans traduction.
const AGENT_ACTION_OPS = new Set([
  'results.update', 'results.delete', 'results.add',
  'correction.accept', 'correction.reject',
  'grammar.add_list', 'grammar.update_list',
  'input.replace_text',
]);
function sanitizeAgentActions(raw) {
  if (!Array.isArray(raw)) return [];
  return raw
    .filter(a => a && typeof a === 'object' && typeof a.tab === 'string' && typeof a.op === 'string' && AGENT_ACTION_OPS.has(a.tab + '.' + a.op))
    .slice(0, 20);
}

// ── Storage for uploaded files ──
const UPLOAD_DIR = process.env.PHAKTS_UPLOAD_DIR || path.join(__dirname, "../uploads");
if (!fs.existsSync(UPLOAD_DIR)) {
  fs.mkdirSync(UPLOAD_DIR, { recursive: true });
}

// Nettoyage périodique des fichiers orphelins (> 1h)
const UPLOAD_MAX_AGE_MS = 60 * 60 * 1000; // 1 heure
setInterval(() => {
  try {
    const now = Date.now();
    for (const f of fs.readdirSync(UPLOAD_DIR)) {
      const fp = path.join(UPLOAD_DIR, f);
      const stat = fs.statSync(fp);
      if (now - stat.mtimeMs > UPLOAD_MAX_AGE_MS) {
        fs.unlinkSync(fp);
        console.log('[cleanup] Fichier orphelin supprimé:', f);
      }
    }
  } catch (_) {}
}, 30 * 60 * 1000); // Toutes les 30 minutes

// ── Config ────────────────────────────────────────────────────────────────────
const PORT = process.env.PORT || 3000;
const HOST = process.env.HOST || "127.0.0.1";
const ALLOWED_ORIGINS = (process.env.ALLOWED_ORIGINS || "http://localhost:" + PORT).split(",").map((s) => s.trim());
const API_KEY = process.env.ANTHROPIC_API_KEY;
const API_TOKEN = process.env.API_TOKEN || ""; // Bearer token pour protéger l'API

// ── Fournisseur du LLM de codification : "anthropic" (Claude, payant) ou
// "gemini" (Google, gratuit — clé sur https://aistudio.google.com/app/apikey).
// Détecté automatiquement selon la clé présente si LLM_PROVIDER n'est pas
// défini explicitement dans .env.
const GEMINI_API_KEY = process.env.GEMINI_API_KEY || "";
const GEMINI_MODEL = process.env.GEMINI_MODEL || "gemini-3.6-flash";
const LLM_PROVIDER = (process.env.LLM_PROVIDER || (GEMINI_API_KEY ? "gemini" : "anthropic")).toLowerCase();

// ── Fournisseur de secours additionnel n°2, générique : n'importe quelle
// passerelle compatible OpenAI (chat/completions) — OpenRouter par défaut
// (ses modèles gratuits ":free" s'appellent directement par clé API, sans
// compte payant ni client imposé), mais aussi OpenCode Console, Together,
// Groq, un modèle local (Ollama/LM Studio avec leur shim OpenAI), etc.
// Inséré en 2e position de la bascule de secours, entre Gemini (1er) et
// Anthropic (désormais 3e) — voir FALLBACK_PRIORITY plus bas. Nom de
// variable gardé "OPENCODE_*" (OpenCode = 1er fournisseur essayé ici, voir
// mémoire du 2026-12-04), mais OPENCODE_BASE_URL permet de pointer ailleurs
// sans toucher au code — seuls callOpenCode() (format OpenAI standard) et
// l'URL changent, pas la clé/le modèle qui restent ceux du service visé.
//
// OpenCode Console a été essayé en premier (2026-12-04) mais ses modèles
// gratuits (ex. deepseek-v4.1-flash-free) renvoient "FreeUsageLimitError" en
// appel API direct — réservés au CLI OpenCode, sauf abonnement payant
// "OpenCode Go" — et ses modèles payants nécessitent un solde non-vide.
// Basculé sur OpenRouter le même jour : ses modèles ":free" n'ont pas cette
// restriction (juste un rate-limit : 20 req/min, 50/jour, 1000/jour dès 10$
// de crédit cumulé un jour).
const OPENCODE_API_KEY = process.env.OPENCODE_API_KEY || "";
const OPENCODE_MODEL = process.env.OPENCODE_MODEL || "openrouter/free";
const OPENCODE_BASE_URL = (process.env.OPENCODE_BASE_URL || "https://openrouter.ai/api/v1").replace(/\/+$/, "");
// Passerelles connues : messages d'erreur précis (nom, lien tableau de bord).
// Toute autre OPENCODE_BASE_URL (Groq, Together, Ollama local…) retombe sur
// un message générique dans PROVIDER_META ci-dessous plutôt que d'afficher
// un lien opencode.ai/openrouter.ai faux.
const KNOWN_OPENCODE_GATEWAYS = {
  "https://openrouter.ai/api/v1": { name: "OpenRouter", console: "https://openrouter.ai/keys" },
  "https://opencode.ai/inference/openai/v1": { name: "OpenCode", console: "https://opencode.ai/console" },
};
const OPENCODE_GATEWAY = KNOWN_OPENCODE_GATEWAYS[OPENCODE_BASE_URL] || null;
// Ordre de bascule de secours une fois LLM_PROVIDER (1er essai) écarté :
// Gemini → 2e fournisseur (OPENCODE_BASE_URL) → Anthropic. Explicite (plutôt
// que l'ordre des clés de CALL_PROVIDER, non garanti) car Claude/Anthropic
// doit rester le DERNIER recours (le plus cher) — voir demande utilisateur
// du 2026-12-04.
const FALLBACK_PRIORITY = ["gemini", "opencode", "anthropic"];

// ── Métadonnées par fournisseur (nom affiché, liens d'aide, messages FR)
// pour respondWithApiError ci-dessus — un seul endroit à mettre à jour
// quand un fournisseur est ajouté. Pour "opencode", les liens/messages ne
// nomment un service précis (OpenRouter/OpenCode) que si OPENCODE_BASE_URL
// est l'une des passerelles connues (KNOWN_OPENCODE_GATEWAYS) ; sinon message
// générique (sinon ces liens pointeraient vers le mauvais service).
const PROVIDER_META = {
  gemini: {
    name: "Gemini",
    helpUrlBilling: "https://ai.google.dev/gemini-api/docs/rate-limits",
    helpUrlKey: "https://aistudio.google.com/app/apikey",
    quotaMsg: "Quota gratuit Gemini épuisé pour le moment.",
    quotaDetails: "Le quota gratuit de votre clé GEMINI_API_KEY est atteint. Réessayez dans quelques minutes (quota renouvelé par minute/jour), ou passez à un plan payant Gemini.",
    keyDetails: "La clé GEMINI_API_KEY de votre fichier .env est rejetée par Google. Vérifiez ou régénérez la clé sur aistudio.google.com.",
  },
  opencode: OPENCODE_GATEWAY ? {
    name: OPENCODE_GATEWAY.name,
    helpUrlBilling: OPENCODE_GATEWAY.console,
    helpUrlKey: OPENCODE_GATEWAY.console,
    quotaMsg: `Crédit ou quota ${OPENCODE_GATEWAY.name} épuisé pour le moment.`,
    quotaDetails: `Le compte lié à OPENCODE_API_KEY sur ${OPENCODE_GATEWAY.name} n'a plus de crédits/quota disponible pour le modèle OPENCODE_MODEL=${OPENCODE_MODEL}. Vérifiez sur ${OPENCODE_GATEWAY.console}, ou changez OPENCODE_MODEL dans .env.`,
    keyDetails: `La clé OPENCODE_API_KEY de votre fichier .env est rejetée par ${OPENCODE_GATEWAY.name}. Vérifiez ou régénérez la clé sur ${OPENCODE_GATEWAY.console}.`,
  } : {
    name: "Passerelle API (" + OPENCODE_BASE_URL + ")",
    helpUrlBilling: OPENCODE_BASE_URL,
    helpUrlKey: OPENCODE_BASE_URL,
    quotaMsg: "Crédit ou quota épuisé sur la passerelle configurée (OPENCODE_BASE_URL).",
    quotaDetails: `Le compte lié à OPENCODE_API_KEY sur ${OPENCODE_BASE_URL} n'a plus de crédits/quota disponible pour le modèle OPENCODE_MODEL=${OPENCODE_MODEL}. Vérifiez le tableau de bord de ce fournisseur.`,
    keyDetails: `La clé OPENCODE_API_KEY de votre fichier .env est rejetée par la passerelle configurée (${OPENCODE_BASE_URL}). Vérifiez ou régénérez la clé chez ce fournisseur.`,
  },
  anthropic: {
    name: "Anthropic",
    helpUrlBilling: "https://console.anthropic.com/settings/billing",
    helpUrlKey: "https://console.anthropic.com/settings/keys",
    quotaMsg: "Crédit Anthropic insuffisant pour générer la codification.",
    quotaDetails: "Votre clé API n'a plus assez de crédits. Rechargez votre compte Anthropic ou utilisez une autre clé API valide.",
    keyDetails: "La clé ANTHROPIC_API_KEY de votre fichier .env est rejetée par Anthropic. Vérifiez ou régénérez la clé.",
  },
};

// URL publique de SPAD Analyzer, quand PHAKTS Studio et SPAD tournent sur
// des hôtes distincts (ex. déploiement web : studio.spad-analyzer... vs
// spad-analyzer... — deux sous-domaines, pas juste deux ports du même
// hôte). Sans ça, le frontend ne peut deviner l'URL de SPAD que via
// Electron IPC ou l'heuristique locale ":5050" (voir resolveSpadUrl()
// dans PHAKTS·STUDIO.html), qui ne s'applique qu'en usage bureau/local.
const SPAD_URL = process.env.SPAD_URL || "";

if (LLM_PROVIDER === "gemini" && !GEMINI_API_KEY) {
  console.error("\n❌ GEMINI_API_KEY manquante dans le fichier .env (LLM_PROVIDER=gemini)\n");
  process.exit(1);
}
if (LLM_PROVIDER === "anthropic" && !API_KEY) {
  console.error("\n❌ ANTHROPIC_API_KEY manquante dans le fichier .env\n");
  process.exit(1);
}
if (LLM_PROVIDER === "opencode" && !OPENCODE_API_KEY) {
  console.error("\n❌ OPENCODE_API_KEY manquante dans le fichier .env (LLM_PROVIDER=opencode)\n");
  process.exit(1);
}

const client = API_KEY ? new Anthropic({ apiKey: API_KEY }) : null;
const genAI = GEMINI_API_KEY ? new GoogleGenerativeAI(GEMINI_API_KEY) : null;
const configuredProviders = ["gemini", "opencode", "anthropic"].filter(
  (p) => (p === "gemini" && GEMINI_API_KEY) || (p === "opencode" && OPENCODE_API_KEY) || (p === "anthropic" && API_KEY)
);
console.log(`[LLM] Fournisseur actif : ${LLM_PROVIDER}${LLM_PROVIDER === "gemini" ? " (" + GEMINI_MODEL + ")" : LLM_PROVIDER === "opencode" ? " (" + OPENCODE_MODEL + ")" : ""}` +
  (configuredProviders.length > 1
    ? ` — bascule de secours activée, ordre : ${[LLM_PROVIDER, ...FALLBACK_PRIORITY.filter((p) => p !== LLM_PROVIDER)].filter((p) => configuredProviders.includes(p)).join(" → ")}.`
    : ""));

async function callGemini({ model, max_tokens, system, messages, jsonMode }) {
  const geminiModel = genAI.getGenerativeModel({
    model: GEMINI_MODEL,
    systemInstruction: system,
    generationConfig: {
      maxOutputTokens: max_tokens,
      ...(jsonMode ? { responseMimeType: "application/json" } : {}),
    },
  });
  const history = messages.slice(0, -1).map((m) => ({
    role: m.role === "assistant" ? "model" : "user",
    parts: [{ text: m.content }],
  }));
  const last = messages[messages.length - 1];
  const chat = geminiModel.startChat({ history });
  const result = await chat.sendMessage(last.content);
  const response = result.response;
  const text = response.text();
  const usage = response.usageMetadata || {};
  const finishReason = response.candidates?.[0]?.finishReason;
  return {
    content: [{ type: "text", text }],
    stop_reason: finishReason === "MAX_TOKENS" ? "max_tokens" : "end_turn",
    usage: {
      input_tokens: usage.promptTokenCount,
      output_tokens: usage.candidatesTokenCount,
    },
  };
}

/**
 * Appelle un modèle via la passerelle configurée (format OpenAI chat/completions
 * standard — voir OPENCODE_BASE_URL, OpenRouter par défaut). `model`/
 * `disableThinking` reçus ne sont PAS utilisés : comme callGemini, ce
 * fournisseur a son propre modèle fixe (OPENCODE_MODEL), indépendant de
 * PHAKTS_MODEL qui est un identifiant Claude. jsonMode n'est pas transmis à
 * l'appel : contrairement à Gemini, les modèles tiers de la passerelle ne
 * garantissent pas tous `response_format: json_object` (voir callAnthropic,
 * même choix) — la sortie JSON repose sur le prompt système.
 */
async function callOpenCode({ max_tokens, system, messages }) {
  const res = await fetch(`${OPENCODE_BASE_URL}/chat/completions`, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      "Authorization": `Bearer ${OPENCODE_API_KEY}`,
    },
    body: JSON.stringify({
      model: OPENCODE_MODEL,
      max_tokens,
      messages: [{ role: "system", content: system }, ...messages],
    }),
    signal: AbortSignal.timeout(280000), // gros questionnaires = réponses longues (voir PHAKTS_MAX_TOKENS)
  });

  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    const err = new Error(data?.error?.message || data?.error || `HTTP ${res.status}`);
    err.status = res.status;
    throw err;
  }

  const choice = data.choices?.[0];
  return {
    content: [{ type: "text", text: choice?.message?.content || "" }],
    stop_reason: choice?.finish_reason === "length" ? "max_tokens" : "end_turn",
    usage: {
      input_tokens: data.usage?.prompt_tokens,
      output_tokens: data.usage?.completion_tokens,
    },
  };
}

async function callAnthropic({ model, max_tokens, system, messages, disableThinking }) {
  // disableThinking : pour les tâches de codification pure (extraction
  // structurée vers un JSON déterministe), pas un problème ouvert à
  // raisonner — sur claude-sonnet-5, la réflexion adaptative (activée par
  // défaut, même sans la demander) peut consommer tout le budget
  // max_tokens sur le raisonnement interne et ne laisser plus RIEN pour le
  // texte/JSON réellement attendu (observé en prod le 2026-12-01 : un
  // questionnaire de 118 questions a renvoyé stop_reason="max_tokens" avec
  // un texte de réponse entièrement VIDE). La désactiver ici redonne tout
  // le budget à la sortie réelle ; jamais désactivée pour /api/agent, qui
  // bénéficie réellement du raisonnement pour une demande en langage libre.
  //
  // .stream().finalMessage() plutôt que .create() : même avec disableThinking,
  // un très gros questionnaire (118+ questions) peut encore tronquer à
  // PHAKTS_MAX_TOKENS (observé en prod le 2026-12-01, juste après la hausse à
  // 20000 — réponse complète mais stop_reason="max_tokens" quand même). Le
  // SDK Anthropic interdit par ailleurs tout appel NON-streaming dont
  // max_tokens dépasse ~21333 (node_modules/@anthropic-ai/sdk/core.js::
  // _calculateNonstreamingTimeout) — c'est ce qui limitait PHAKTS_MAX_TOKENS
  // à 20000 jusqu'ici. Passer en streaming lève cette limite et permet de
  // monter PHAKTS_MAX_TOKENS bien au-delà, sans toucher à la latence réelle
  // (le modèle met le même temps à générer les mêmes tokens ; streaming
  // évite seulement le timeout HTTP non-streaming, pas le temps de calcul).
  // .finalMessage() réassemble la réponse complète — même forme de retour
  // que .create(), donc rien à changer côté appelants.
  const stream = client.messages.stream({
    model, max_tokens, system, messages,
    ...(disableThinking ? { thinking: { type: 'disabled' } } : {}),
  });
  return stream.finalMessage();
}

// ── Bascule automatique entre fournisseurs ──────────────────────────────────
// Les clés (ANTHROPIC_API_KEY, GEMINI_API_KEY, OPENCODE_API_KEY) sont déjà
// configurées ensemble en prod (voir mémoire project-llm-provider-phakts-studio)
// — avant ce changement, une seule était réellement utilisée : LLM_PROVIDER ne
// faisait que CHOISIR laquelle, et si celle-là tombait en rate limit/quota/
// surcharge, l'appel échouait purement et simplement malgré une autre clé
// disponible et valide juste à côté. CALL_PROVIDER route vers l'implémentation
// réelle de chaque fournisseur ; PROVIDER_AVAILABLE reflète quelles clés sont
// effectivement configurées (pas juste lesquelles LLM_PROVIDER voudrait).
const CALL_PROVIDER = { anthropic: callAnthropic, gemini: callGemini, opencode: callOpenCode };
const PROVIDER_AVAILABLE = { anthropic: !!client, gemini: !!genAI, opencode: !!OPENCODE_API_KEY };

/**
 * Adaptateur provider-agnostique : même signature/forme de retour que
 * `client.messages.create()` (Anthropic), que le backend actif soit
 * Anthropic, Gemini ou OpenCode/OpenRouter. Ça évite de dupliquer la logique
 * de retry/parsing JSON dans chacun des 4 endpoints qui codifient via LLM.
 *
 * Essaie LLM_PROVIDER en premier ; si l'appel échoue (rate limit, quota
 * épuisé, surcharge, clé invalide…) ET qu'un autre fournisseur est
 * configuré, bascule automatiquement sur lui (dans l'ordre FALLBACK_PRIORITY)
 * avant d'abandonner — réessayer sur le MÊME fournisseur en panne ne sert à
 * rien si un autre, disponible, peut répondre tout de suite. Si tous
 * échouent, l'erreur du DERNIER fournisseur essayé est relancée (avec
 * `.provider` et `.attempts` pour que respondWithApiError rapporte TOUS les
 * fournisseurs ayant échoué à l'utilisateur), car c'est elle qui décrit le
 * problème qu'il reste à résoudre.
 *
 * Retour : { content: [{type:'text', text}], stop_reason, usage:{input_tokens,output_tokens} }
 */
async function createLLMMessage(opts) {
  const order = [LLM_PROVIDER, ...FALLBACK_PRIORITY.filter((p) => p !== LLM_PROVIDER)]
    .filter((p) => PROVIDER_AVAILABLE[p]);
  let lastErr;
  const attempts = [];
  for (let i = 0; i < order.length; i++) {
    const provider = order[i];
    try {
      const result = await CALL_PROVIDER[provider](opts);
      if (i > 0) {
        console.warn(`[LLM] Bascule de secours réussie : ${order[i - 1]} a échoué, ${provider} a répondu.`);
      }
      return result;
    } catch (err) {
      lastErr = err;
      err.provider = provider;
      attempts.push({ provider, status: err.status, message: String(err.message || '') });
      err.attempts = attempts.slice();
      const nextProvider = order[i + 1];
      console.error(`[LLM] ${provider} a échoué (${err.status || "?"} ${String(err.message || "").slice(0, 150)})` +
        (nextProvider ? ` — bascule vers ${nextProvider}.` : " — aucun fournisseur de secours disponible, abandon."));
    }
  }
  throw lastErr;
}

/**
 * Extrait la liste d'« items » PHAKTS d'une réponse LLM, y compris quand
 * elle est tronquée (stop_reason="max_tokens") ou entourée de texte
 * parasite — partagé par /api/codify, /api/extract-and-codify et
 * /api/codify-and-convert, qui dupliquaient chacun leur propre variante de
 * cette logique. Stratégie, du plus fiable au moins fiable :
 *  1) JSON.parse direct.
 *  2) Isole le bloc `{"items": […]}` si du texte l'entoure.
 *  3) Si tronqué : ne garde que les items COMPLETS déjà écrits avant la
 *     coupure — repère le dernier "}" situé APRÈS l'ouverture du tableau
 *     "items" (jamais un "}" d'un préambule ou d'une valeur de modalité),
 *     puis referme le tableau et l'objet racine. Mieux vaut quelques
 *     questions codifiées que zéro sur un gros questionnaire.
 * Retourne { items, partial } ou null si rien d'exploitable (texte vide,
 * ou coupé avant même la fin du tout premier item).
 */
function repairTruncatedItemsJson(raw) {
  const text = String(raw || '').replace(/```json\n?|\n?```/g, '').trim();
  if (!text) return null;

  const tryParse = (s) => {
    try {
      const parsed = JSON.parse(s);
      return Array.isArray(parsed.items) ? parsed.items : null;
    } catch (_) {
      return null;
    }
  };

  let items = tryParse(text);
  if (items) return { items, partial: false };

  // Texte parasite autour du JSON (ex. un fence ```json mal retiré en
  // laissant un préambule) : isole le bloc utile et retente AVANT de
  // supposer une troncature — sinon l'étape suivante rajouterait "]}" à
  // un JSON déjà complet et le casserait.
  const start = text.search(/\{\s*"items"/);
  const candidate = start > 0 ? text.slice(start) : text;
  items = tryParse(candidate);
  if (items) return { items, partial: false };

  const itemsOpen = candidate.search(/"items"\s*:\s*\[/);
  if (itemsOpen === -1) return null;
  const lastBrace = candidate.lastIndexOf('}');
  if (lastBrace <= itemsOpen) return null; // pas un seul item complet écrit

  items = tryParse(candidate.substring(0, lastBrace + 1) + ']}');
  return items && items.length ? { items, partial: true } : null;
}

/** true si l'erreur correspond à une surcharge temporaire du LLM (retry conseillé) */
function isOverloadError(err) {
  const msg = String(err?.message || "").toLowerCase();
  return err?.status === 529 || err?.status === 503 || msg.includes("overloaded") || msg.includes("unavailable");
}

const app = express();

// En prod, nginx proxifie vers ce process en clair sur 127.0.0.1 et transmet
// le vrai protocole via X-Forwarded-Proto (voir /etc/nginx/sites-available/
// studio-spad-analyzer). Sans "trust proxy", Express IGNORE cet en-tête et
// req.protocol renvoie toujours "http" (la connexion réelle nginx→Node),
// jamais "https" — ce qui cassait silencieusement /api/config dès qu'un
// vrai API_TOKEN est configuré : son contrôle d'origine compare
// `${req.protocol}://${req.get('host')}` à l'Origin envoyée par le
// navigateur (https://…), toujours en désaccord sans ce réglage → 403,
// jeton jamais délivré au frontend, tous les appels /api/* suivants
// échouent en « Token d'authentification manquant ou invalide » (bug
// trouvé en direct le 2026-12-01, juste après l'activation d'API_TOKEN en
// prod — resté invisible tant que la vérification par jeton était inactive).
// Sert aussi à ce que req.ip (utilisé par le limiteur de débit ci-dessous)
// reflète la vraie IP du client plutôt que celle, unique, de nginx.
app.set("trust proxy", 1);

// ── Headers de sécurité ───────────────────────────────────────────────────────
app.use(helmet({
  contentSecurityPolicy: false, // désactivé car le frontend inline du JS
  crossOriginEmbedderPolicy: false,
  // Par défaut Helmet met "no-referrer", ce qui supprime aussi le Referer
  // envoyé par le frontend vers SA PROPRE API (fetch same-origin) — utilisé
  // par /api/config pour vérifier que la requête vient bien d'une page
  // chargée par ce serveur. "same-origin" envoie le Referer complet pour le
  // même origine et rien du tout vers un site tiers : aussi protecteur que
  // "no-referrer" pour la navigation externe, mais compatible avec ce contrôle.
  referrerPolicy: { policy: "same-origin" },
}));

function getAccessibleUrls(port) {
  const urls = [`http://localhost:${port}`];
  const networkInterfaces = os.networkInterfaces();

  for (const interfaces of Object.values(networkInterfaces)) {
    for (const networkInterface of interfaces || []) {
      if (networkInterface.family === "IPv4" && !networkInterface.internal) {
        urls.push(`http://${networkInterface.address}:${port}`);
      }
    }
  }

  return [...new Set(urls)];
}

const ACCESSIBLE_URLS = getAccessibleUrls(PORT);

// ── Configure Multer pour les uploads ──────────────────────────────────────────
const upload = multer({
  storage: multer.memoryStorage(),
  limits: { fileSize: 50 * 1024 * 1024 }, // 50MB max
  fileFilter: (req, file, cb) => {
    // Accepte PDF, Word, Excel, images, texte
    const allowed = [
      "application/pdf",
      "application/msword",
      "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
      "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
      "application/vnd.ms-excel",
      "image/jpeg",
      "image/png",
      "text/plain",
      "text/csv",
      "application/octet-stream" // fallback navigateurs anciens (.xlsx)
    ];
    const name = (file.originalname || '').toLowerCase();
    const extOk = /\.(xlsx|xls|xlsm)$/.test(name);
    if (allowed.includes(file.mimetype) || extOk) {
      cb(null, true);
    } else {
      cb(new Error(`Type de fichier non autorisé: ${file.mimetype}`));
    }
  },
});

// ── Middlewares ───────────────────────────────────────────────────────────────
app.use(express.json({ limit: "512kb" }));

app.use(
  cors({
    origin: ALLOWED_ORIGINS.includes("*") ? "*" : ALLOWED_ORIGINS,
    methods: ["GET", "POST", "DELETE", "OPTIONS"],
    allowedHeaders: ["Content-Type", "Authorization"],
  })
);

const limiter = rateLimit({
  windowMs: 15 * 60 * 1000,
  max: parseInt(process.env.RATE_LIMIT_MAX || "50", 10),
  standardHeaders: true,
  legacyHeaders: false,
  message: { error: "Trop de requêtes. Réessayez dans 15 minutes." },
});
app.use("/api/", limiter);

// ── Authentification par Bearer token (si configuré) ──────────────────────────
if (API_TOKEN) {
  app.use("/api/", (req, res, next) => {
    // Exempter /api/health et /api/config de l'authentification
    if (req.path === "/health" || req.path === "/config") return next();
    const auth = req.headers.authorization;
    if (!auth || auth !== `Bearer ${API_TOKEN}`) {
      return res.status(401).json({ error: "Token d'authentification manquant ou invalide." });
    }
    next();
  });
}

// ── Config endpoint (fournit le token au frontend servi localement) ──────────
// Cette route est volontairement exemptée du Bearer token ci-dessus car le
// frontend en a besoin pour s'authentifier lui-même — mais rester ouverte à
// QUICONQUE atteint le port (un simple `curl`, un autre processus local)
// viderait le jeton de toute utilité : n'importe qui pourrait se le
// procurer ici puis s'en servir partout ailleurs. On exige donc un en-tête
// Origin/Referer correspondant à l'origine RÉELLE de ce serveur (protocole
// + host + port vus par la requête elle-même) — un navigateur qui charge
// réellement PHAKTS·STUDIO l'envoie automatiquement ; un script ou process
// tiers ne l'a pas par défaut. Comparé à l'origine effective de la requête
// plutôt qu'à ALLOWED_ORIGINS (qui sert à un usage différent : autoriser
// d'AUTRES origines à appeler l'API en CORS, et peut légitimement pointer
// vers un port différent de celui réellement utilisé). Pas une preuve
// d'identité absolue, mais ça ferme l'accès « gratuit » qui rendait le
// jeton sans objet.
app.get("/api/config", (req, res) => {
  if (API_TOKEN) {
    const selfOrigin = `${req.protocol}://${req.get("host")}`;
    let requestOrigin = req.headers.origin || null;
    if (!requestOrigin && req.headers.referer) {
      try { requestOrigin = new URL(req.headers.referer).origin; } catch (_) {}
    }
    if (!requestOrigin || requestOrigin !== selfOrigin) {
      return res.status(403).json({ error: "Origine non autorisée." });
    }
  }
  res.json({ token: API_TOKEN || "", spadUrl: SPAD_URL || undefined });
});

// ── Servir le frontend HTML ───────────────────────────────────────────────────
// Disable caching for HTML files so edits are reflected immediately
app.use((req, res, next) => {
  if (req.path.endsWith('.html')) {
    res.setHeader('Cache-Control', 'no-store, no-cache, must-revalidate');
    res.setHeader('Pragma', 'no-cache');
    res.setHeader('Expires', '0');
  }
  next();
});
app.use(express.static(path.join(__dirname, "../public")));

app.get("/", (req, res) => {
  res.redirect("/PHAKTS\u00B7STUDIO.html");
});

// ─────────────────────────────────────────────────────────────────────────────
//  FONCTIONS D'EXTRACTION DE TEXTE
// ─────────────────────────────────────────────────────────────────────────────

/**
 * Extrait le texte depuis un PDF
 */
async function extractTextFromPDF(filePath) {
  const dataBuffer = fs.readFileSync(filePath);
  const data = await pdf.default(dataBuffer);
  return data.text;
}

/**
 * Extrait le texte depuis un document Word (.doc ou .docx)
 */
async function extractTextFromWord(filePath) {
  const dataBuffer = fs.readFileSync(filePath);
  const result = await mammoth.extractRawText({ buffer: dataBuffer });
  return result.value;
}

/**
 * Extrait le texte depuis un fichier texte brut
 */
function extractTextFromPlainText(filePath) {
  return fs.readFileSync(filePath, 'utf8');
}

/**
 * Extrait les questions depuis un classeur Excel (.xlsx / .xls / .xlsm).
 * Stratégie : cherche en-tête « question / libellé / item / intitulé »
 * (et éventuellement « modalités / choix / réponses ») dans les 5 premières
 * lignes ; sinon utilise la 1ʳᵉ colonne.
 */
async function extractTextFromExcel(filePath) {
  const ExcelJS = require("exceljs");
  const QUESTION_HEADERS = /(question|libell|intitul|item|énonc|enonc|texte)/i;
  const MODALITY_HEADERS = /(modal|choix|r[eé]ponse|valeur|option)/i;

  const workbook = new ExcelJS.Workbook();
  await workbook.xlsx.readFile(filePath);
  const lines = [];

  workbook.eachSheet((sheet) => {
    if (!sheet || !sheet.rowCount) return;
    let questionCol = null;
    let modalityCol = null;
    let headerRow = null;

    for (let r = 1; r <= Math.min(5, sheet.rowCount); r++) {
      const row = sheet.getRow(r);
      row.eachCell((cell, col) => {
        const v = String(cell.value == null ? "" : (cell.value.text || cell.value)).trim();
        if (QUESTION_HEADERS.test(v) && questionCol == null) { questionCol = col; headerRow = r; }
        if (MODALITY_HEADERS.test(v) && modalityCol == null) { modalityCol = col; headerRow = r; }
      });
      if (questionCol) break;
    }

    const startRow = headerRow ? headerRow + 1 : 1;
    const useCol = questionCol || 1;

    for (let r = startRow; r <= sheet.rowCount; r++) {
      const row = sheet.getRow(r);
      const qCell = row.getCell(useCol);
      let q = qCell && qCell.value != null
        ? String(qCell.value.text || qCell.value).trim()
        : "";
      if (!q) continue;
      if (modalityCol) {
        const mCell = row.getCell(modalityCol);
        const mod = mCell && mCell.value != null
          ? String(mCell.value.text || mCell.value).trim()
          : "";
        if (mod) q += "   [" + mod + "]";
      }
      lines.push(q);
    }
  });

  if (!lines.length) {
    throw new Error("Aucune question lisible détectée dans le fichier Excel.");
  }
  return lines.join("\n");
}

/**
 * Extrait le texte en fonction du type MIME
 */
async function extractTextFromFile(filePath, mimeType) {
  try {
    const name = (filePath || "").toLowerCase();
    const isExcelByExt = /\.(xlsx|xls|xlsm)$/.test(name);
    const isExcelByMime = mimeType === 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
      || mimeType === 'application/vnd.ms-excel';

    if (mimeType === 'application/pdf') {
      return await extractTextFromPDF(filePath);
    } else if (mimeType === 'application/msword' ||
               mimeType === 'application/vnd.openxmlformats-officedocument.wordprocessingml.document') {
      return await extractTextFromWord(filePath);
    } else if (isExcelByMime || isExcelByExt) {
      return await extractTextFromExcel(filePath);
    } else if (mimeType === 'text/plain' || mimeType === 'text/csv') {
      return extractTextFromPlainText(filePath);
    } else if (mimeType.startsWith('image/')) {
      // Pour images: retourner un message indiquant que OCR est nécessaire
      return `[Image: ${path.basename(filePath)}] - OCR non encore implémenté`;
    } else {
      throw new Error(`Type de fichier non supporté pour extraction: ${mimeType}`);
    }
  } catch (err) {
    throw new Error(`Erreur extraction texte: ${err.message}`);
  }
}

// ─────────────────────────────────────────────────────────────────────────────
//  ROUTES API
// ─────────────────────────────────────────────────────────────────────────────

/**
 * GET /api/health
 * Vérifie que le serveur tourne et que la clé API est configurée
 */
app.get("/api/health", (req, res) => {
  const learned = loadLearned();
  res.json({
    status: "ok",
    version: "1.0.0",
    service: "PHAKTS·STUDIO API",
    model: PHAKTS_MODEL,
    grammar: GRAMMAR_VERSION,
    host: HOST,
    port: Number(PORT),
    accessible_urls: ACCESSIBLE_URLS,
    learned_count: learned.length,
    timestamp: new Date().toISOString(),
  });
});

// ─────────────────────────────────────────────────────────────────────────────

/**
 * GET /api/learned
 * Retourne la liste des codifications mémorisées sur le serveur
 */
app.get("/api/learned", (req, res) => {
  const learned = loadLearned();
  res.json({ count: learned.length, items: learned });
});

/**
 * POST /api/learn
 * Corps: { items: [{libelle, pf_question, pf_modalites, pf_skip?}] }
 * Enregistre de nouvelles codifications validées pour enrichir la grammaire
 */
app.post("/api/learn", (req, res) => {
  const { items } = req.body;
  if (!items || !Array.isArray(items) || !items.length) {
    return res.status(400).json({ error: "Le champ 'items' doit être un tableau non vide." });
  }
  // Validate & sanitize
  const cleaned = items.map(r => learnedEntry(r));

  const existing = loadLearned();
  // Deduplicate by pf_question
  const existingKeys = new Set(existing.map(e => e.pf_question));
  const newItems = cleaned.filter(c => !existingKeys.has(c.pf_question));
  if (!newItems.length) {
    return res.json({ message: "Toutes les codifications existent déjà.", count: existing.length, added: 0 });
  }
  const updated = existing.concat(newItems);
  saveLearned(updated);
  console.log(`[/api/learn] +${newItems.length} codification(s) mémorisée(s) (total: ${updated.length})`);
  return res.json({ count: updated.length, added: newItems.length, items: updated });
});

/**
 * POST /api/learned/review
 * Corps: { items: [{pf_question, statut?, motif?, transcode?}], reviewer?: string }
 * Décision du Comité DPF sur des codifications du registre : statut
 * (propose | valide | rejete), motif, code court (Transcode) imposé.
 */
app.post("/api/learned/review", (req, res) => {
  const { items, reviewer } = req.body || {};
  if (!Array.isArray(items) || !items.length) {
    return res.status(400).json({ error: "Le champ 'items' doit être un tableau non vide." });
  }
  const bad = items.find(it => it.statut !== undefined && !REVIEW_STATUSES.includes(it.statut));
  if (bad) return res.status(400).json({ error: `Statut inconnu : ${bad.statut}` });
  const byKey = new Map(items.map(it => [String(it.pf_question || ""), it]));
  const now = new Date().toISOString();
  let updated = 0;
  const all = loadLearned().map(r => {
    const d = byKey.get(r.pf_question);
    if (!d) return r;
    updated += 1;
    const next = { ...r };
    if (d.statut !== undefined && d.statut !== r.statut) {
      next.statut = d.statut;
      next.decided_by = String(reviewer || "").slice(0, 100);
      next.decided_at = now;
    }
    if (d.motif !== undefined) next.motif = d.motif;
    if (d.transcode !== undefined) next.transcode = d.transcode;
    return learnedEntry(next);
  });
  saveLearned(all);
  console.log(`[/api/learned/review] ${updated} codification(s) mise(s) à jour`);
  return res.json({ updated, count: all.length, items: all });
});

/**
 * DELETE /api/learned
 * Supprime toutes les codifications mémorisées
 */
app.delete("/api/learned", (req, res) => {
  saveLearned([]);
  console.log("[/api/learned] Toutes les codifications mémorisées supprimées");
  return res.json({ message: "Codifications mémorisées supprimées.", count: 0 });
});

// ─────────────────────────────────────────────────────────────────────────────

/**
 * GET /api/admin-referentiel
 * Référentiel Administratif partagé (Règle 16) : régions, districts,
 * établissements, superviseurs, enquêteurs.
 */
app.get("/api/admin-referentiel", (req, res) => {
  const rows = loadAdminRef();
  res.json({ count: rows.length, rows });
});

/**
 * POST /api/admin-referentiel
 * Corps: { rows: [{list_name, name, label, code_id, region_code,
 *                   district_code, enqueteur_code}] }
 * REMPLACE le référentiel existant (comme l'import "Importer / Remplacer"
 * côté client) — ce n'est pas un ajout incrémental comme /api/learn, le
 * référentiel doit refléter exactement la dernière source importée.
 */
app.post("/api/admin-referentiel", (req, res) => {
  const { rows } = req.body;
  if (!Array.isArray(rows)) {
    return res.status(400).json({ error: "Le champ 'rows' doit être un tableau." });
  }
  const cleaned = rows.map(r => ({
    list_name: renameAdminList(String(r.list_name || '').slice(0, 100)),
    name: String(r.name || '').slice(0, 100),
    label: String(r.label || '').slice(0, 200),
    code_id: String(r.code_id || '').slice(0, 100),
    region_code: String(r.region_code || '').slice(0, 100),
    district_code: String(r.district_code || '').slice(0, 100),
    enqueteur_code: String(r.enqueteur_code || '').slice(0, 100),
  }));
  saveAdminRef(cleaned);
  console.log(`[/api/admin-referentiel] Référentiel mis à jour (${cleaned.length} lignes)`);
  return res.json({ count: cleaned.length, rows: cleaned });
});

/**
 * GET /api/dpf-catalogue
 * Listes standard du DPF + abréviations ; saved=false = valeurs par défaut.
 */
app.get("/api/dpf-catalogue", (req, res) => {
  res.json(loadDpfCatalogue());
});

/**
 * POST /api/dpf-catalogue
 * Corps: { lists: [{identifiant, valeurs, source?, ouverte?}], abbreviations: [{code, sens}],
 *         rules?: [{code, description, exemple}] }  (rules = extensions de grammaire, section J)
 * REMPLACE le catalogue (édition dans le panneau ou import d'un DPF). Sans
 * "rules" (page ouverte avant cette version), les règles enregistrées sont gardées.
 */
app.post("/api/dpf-catalogue", (req, res) => {
  const { lists, abbreviations, rules } = req.body;
  if (!Array.isArray(lists) || (abbreviations != null && !Array.isArray(abbreviations)) ||
      (rules != null && !Array.isArray(rules))) {
    return res.status(400).json({ error: "Les champs 'lists', 'abbreviations' et 'rules' doivent être des tableaux." });
  }
  const keptRules = Array.isArray(rules) ? rules : (loadDpfCatalogue().rules || []);
  const cat = {
    lists: lists.slice(0, 500)
      .filter(l => l && String(l.identifiant || '').trim())
      .map(l => ({
        identifiant: String(l.identifiant).trim().slice(0, 100),
        valeurs: String(l.valeurs || '').slice(0, 2000),
        source: ['DPF', 'Studio', 'local'].includes(l.source) ? l.source : 'local',
        ...(l.ouverte ? { ouverte: true } : {}),
      })),
    abbreviations: (abbreviations || []).slice(0, 300)
      .filter(a => a && String(a.code || '').trim())
      .map(a => ({ code: String(a.code).trim().slice(0, 30), sens: String(a.sens || '').slice(0, 200) })),
    rules: keptRules.slice(0, 200)
      .filter(r => r && (String(r.code || '').trim() || String(r.description || '').trim()))
      .map(r => ({
        code: String(r.code || '').trim().slice(0, 60),
        description: String(r.description || '').slice(0, 300),
        exemple: String(r.exemple || '').slice(0, 200),
      })),
    updated_at: new Date().toISOString(),
  };
  saveDpfCatalogue(cat);
  console.log(`[/api/dpf-catalogue] Catalogue mis à jour (${cat.lists.length} listes, ${cat.abbreviations.length} abréviations, ${cat.rules.length} extension(s))`);
  return res.json({ ...cat, saved: true });
});

// ─────────────────────────────────────────────────────────────────────────────

/**
 * POST /api/upload
 * Upload un fichier (PDF, Word, images, texte) pour l'analyse
 * Corps: FormData avec clé 'file'
 * Réponse: { fileId, fileName, mimeType, size, uploadedAt }
 */
app.post("/api/upload", upload.single("file"), async (req, res) => {
  try {
    if (!req.file) {
      return res.status(400).json({ error: "Aucun fichier fourni." });
    }

    // ── Générer un ID unique pour le fichier
    const fileId = crypto.randomBytes(12).toString("hex");
    const ext = path.extname(req.file.originalname);
    const fileName = `${fileId}${ext}`;
    const filePath = path.join(UPLOAD_DIR, fileName);

    // ── Sauvegarder le fichier sur le disque
    fs.writeFileSync(filePath, req.file.buffer);

    return res.json({
      fileId,
      fileName: req.file.originalname,
      mimeType: req.file.mimetype,
      size: req.file.size,
      uploadedAt: new Date().toISOString(),
    });
  } catch (err) {
    console.error("[/api/upload] Erreur:", err.message);
    if (err.status === 401) return res.status(401).json({ error: "Clé API Anthropic invalide." });
    return res.status(500).json({ error: "Erreur upload : " + err.message });
  }
});

// ─────────────────────────────────────────────────────────────────────────────

/**
 * POST /api/extract
 * Extrait le texte d'un fichier uploadé (PDF, Word, texte, images)
 * Corps: { fileId, fileName, mimeType }
 * Réponse: { extracted_text, fileId, fileName, textLength, success }
 */
app.post("/api/extract", async (req, res) => {
  const { fileId, fileName, mimeType } = req.body;

  if (!fileId || !mimeType) {
    return res.status(400).json({ error: "Les champs 'fileId' et 'mimeType' sont requis." });
  }

  try {
    // Construire le chemin du fichier
    const ext = path.extname(fileName);
    const upFile = `${fileId}${ext}`;
    const filePath = path.join(UPLOAD_DIR, upFile);

    // Vérifier que le fichier existe
    if (!fs.existsSync(filePath)) {
      return res.status(404).json({ error: `Fichier non trouvé: ${fileId}` });
    }

    // Extraire le texte
    const extractedText = await extractTextFromFile(filePath, mimeType);

    // Supprimer le fichier après extraction
    try { fs.unlinkSync(filePath); } catch (_) {}

    return res.json({
      success: true,
      fileId,
      fileName,
      mimeType,
      extracted_text: extractedText,
      textLength: extractedText.length,
      extractedAt: new Date().toISOString(),
    });
  } catch (err) {
    console.error("[/api/extract] Erreur:", err.message);
    return res.status(500).json({ error: "Erreur extraction : " + err.message });
  }
});

// ─────────────────────────────────────────────────────────────────────────────

/**
 * POST /api/extract-and-codify
 * Extrait le texte d'un fichier ET le codifie en une seule requête
 * Corps: { fileId, fileName, mimeType, formTitle?: string }
 * Réponse: { items, extracted_text, fileId, fileName, usage }
 */
app.post("/api/extract-and-codify", async (req, res) => {
  const { fileId, fileName, mimeType, formTitle } = req.body;

  if (!fileId || !mimeType) {
    return res.status(400).json({ error: "Les champs 'fileId' et 'mimeType' sont requis." });
  }

  try {
    // Construire le chemin du fichier
    const ext = path.extname(fileName || "file");
    const upFile = `${fileId}${ext}`;
    const filePath = path.join(UPLOAD_DIR, upFile);

    // Vérifier que le fichier existe
    if (!fs.existsSync(filePath)) {
      return res.status(404).json({ error: `Fichier non trouvé: ${fileId}` });
    }

    // Extraire le texte
    const extractedText = await extractTextFromFile(filePath, mimeType);

    // Codifier avec Claude (avec retry pour 529)
    let message;
    const maxRetries = 3;
    for (let attempt = 1; attempt <= maxRetries; attempt++) {
      try {
        message = await createLLMMessage({
          model: PHAKTS_MODEL,
          max_tokens: PHAKTS_MAX_TOKENS,
          system: buildAugmentedPrompt(),
          jsonMode: true,
          disableThinking: true,
          messages: [
            {
              role: "user",
              content: `Extrait du fichier: ${fileName}\n\nCodifie ces questions selon la grammaire PHAKTS:\n\n${extractedText.trim()}`,
            },
          ],
        });
        break;
      } catch (retryErr) {
        if (isOverloadError(retryErr) && attempt < maxRetries) {
          const delay = attempt * 10000;
          console.log(`[/api/extract-and-codify] ${LLM_PROVIDER} surchargé – retry ${attempt}/${maxRetries} dans ${delay / 1000}s...`);
          await new Promise((r) => setTimeout(r, delay));
        } else {
          throw retryErr;
        }
      }
    }

    // Parse JSON from Claude response (voir repairTruncatedItemsJson pour
    // la récupération partielle en cas de réponse tronquée)
    const raw = (message.content?.find(b => b.type === 'text')?.text || "").trim();
    if (message.stop_reason === 'max_tokens') {
      console.warn('[/api/extract-and-codify] Réponse tronquée (max_tokens atteint). Tentative de récupération partielle...');
    }
    const repaired = repairTruncatedItemsJson(raw);
    if (!repaired) {
      console.error("[/api/extract-and-codify] Réponse non exploitable :", raw.substring(0, 200));
      return res.status(502).json({
        error: "Réponse Claude non parsable. Réessayez, ou découpez un gros questionnaire en plusieurs fichiers.",
        raw: raw.substring(0, 300),
      });
    }

    const items = sanitizeItems(repaired.items);
    const title = formTitle || fileName || "Questionnaire";

    // Supprimer le fichier après extraction + codification
    try { fs.unlinkSync(filePath); } catch (_) {}

    return res.json({
      success: true,
      fileId,
      fileName,
      mimeType,
      extracted_text: extractedText,
      textLength: extractedText.length,
      formTitle: title,
      count: items.length,
      items,
      truncated: repaired.partial,
      usage: {
        input_tokens: message.usage?.input_tokens,
        output_tokens: message.usage?.output_tokens,
      },
      extractedAt: new Date().toISOString(),
    });
  } catch (err) {
    return respondWithApiError(res, err, '/api/extract-and-codify');
  }
});

// ─────────────────────────────────────────────────────────────────────────────
/**
 * POST /api/codify
 * Corps: { questions: string, formTitle?: string }
 * Réponse: { formTitle, count, items: [{libelle, pf_question, pf_modalites, pf_skip}] }
 */
app.post("/api/codify", async (req, res) => {
  const { questions, formTitle } = req.body;

  // ── Validation
  if (!questions || typeof questions !== "string" || !questions.trim()) {
    return res.status(400).json({ error: "Le champ 'questions' est requis et ne peut pas être vide." });
  }
  if (questions.length > 20000) {
    return res.status(400).json({ error: "Texte trop long (max 20 000 caractères)." });
  }

  try {
    // Retry logic for 529 (Anthropic overloaded)
    let message;
    const maxRetries = 3;
    for (let attempt = 1; attempt <= maxRetries; attempt++) {
      try {
        message = await createLLMMessage({
          model: PHAKTS_MODEL,
          max_tokens: PHAKTS_MAX_TOKENS,
          system: buildAugmentedPrompt(),
          jsonMode: true,
          disableThinking: true,
          messages: [
            {
              role: "user",
              content: `Codifie ces questions selon la grammaire PHAKTS:\n\n${questions.trim()}`,
            },
          ],
        });
        break; // success
      } catch (retryErr) {
        if (isOverloadError(retryErr) && attempt < maxRetries) {
          const delay = attempt * 10000; // 10s, 20s, 30s
          console.log(`[/api/codify] ${LLM_PROVIDER} surchargé – retry ${attempt}/${maxRetries} dans ${delay / 1000}s...`);
          await new Promise((r) => setTimeout(r, delay));
        } else {
          throw retryErr;
        }
      }
    }

    // ── Parse JSON from Claude response (voir repairTruncatedItemsJson
    // pour la récupération partielle en cas de réponse tronquée)
    if (message.stop_reason === 'max_tokens') {
      console.warn('[/api/codify] Réponse tronquée (max_tokens atteint). Tentative de récupération partielle...');
    }
    const raw = (message.content?.find(b => b.type === 'text')?.text || "").trim();
    const repaired = repairTruncatedItemsJson(raw);
    if (!repaired) {
      console.error("[/api/codify] Réponse non exploitable :", raw.substring(0, 200));
      return res.status(502).json({
        error: "Réponse Claude non parsable. Réessayez, ou découpez un gros questionnaire en plusieurs envois.",
        raw: raw.substring(0, 300),
      });
    }

    const items = sanitizeItems(repaired.items);
    const title = formTitle || "Questionnaire";

    return res.json({
      formTitle: title,
      count: items.length,
      items,
      truncated: repaired.partial,
      usage: {
        input_tokens: message.usage?.input_tokens,
        output_tokens: message.usage?.output_tokens,
      },
    });
  } catch (err) {
    return respondWithApiError(res, err, '/api/codify');
  }
});

// ─────────────────────────────────────────────────────────────────────────────

/**
 * POST /api/agent
 * Agent IA conversationnel expert en codification PHAKTS.
 * Corps: { messages: [{role:"user"|"assistant", content:string}], autoSave?: boolean, factum?: string }
 * Réponse: { reply: string, items?: [...], saved?: number }
 *
 * - Si la réponse contient un bloc JSON `{"items":[...]}`, ils sont extraits.
 * - Si autoSave === true, les items extraits sont écrits dans le DPF (learned).
 */
app.post("/api/agent", async (req, res) => {
  const { messages, autoSave, factum, tabContext } = req.body;
  if (!Array.isArray(messages) || !messages.length) {
    return res.status(400).json({ error: "Le champ 'messages' doit être un tableau non vide." });
  }

  // Garde uniquement les rôles valides + limite à 20 derniers messages
  const cleaned = messages
    .filter(m => m && (m.role === 'user' || m.role === 'assistant') && typeof m.content === 'string')
    .slice(-20)
    .map(m => ({ role: m.role, content: String(m.content).slice(0, 8000) }));

  if (!cleaned.length || cleaned[cleaned.length - 1].role !== 'user') {
    return res.status(400).json({ error: "Le dernier message doit provenir de l'utilisateur." });
  }

  // Système : grammaire PHAKTS + ton conversationnel
  const agentSystem = buildAugmentedPrompt() + `

INTERACTION CONVERSATIONNELLE (Agent IA PHAKTS) :
Tu es l'« Agent IA Expert PHAKTS » du PHAKTS · STUDIO. Tu réponds en français,
de façon concise et pédagogique.
- Quand l'utilisateur soumet UNE OU PLUSIEURS questions à codifier,
  réponds par une brève explication EN PROSE (1-3 phrases) PUIS un bloc JSON
  strict de la forme :
  \`\`\`json
  {"items":[{"libelle":"…","pf_question":"…","pf_modalites":"…","pf_skip":""}]}
  \`\`\`
- Quand l'utilisateur pose une question conceptuelle (règles de grammaire,
  bonne pratique, choix entre deux codes), réponds en prose sans bloc JSON.
- Quand l'utilisateur te corrige (« non c'est plutôt X »), reconnais et
  reformule la nouvelle codification dans un bloc JSON pour qu'elle soit
  enregistrée dans le DPF.
- Si tu n'es pas sûr, propose 2 options et demande validation.

DPF = **Dictionnaire des Propriétés Fonctionnelles** — c'est la base de
connaissance vivante où sont stockées toutes les codifications PHAKTS validées.
Tout bloc JSON \`items\` que tu produis enrichit AUTOMATIQUEMENT le DPF (visible
dans l'onglet ⊘ DPF, section « I. Codifications apprises par l'Agent IA ») si
l'utilisateur a coché « Sauvegarder automatiquement dans le DPF ». Tu peux donc
activement proposer de NOUVEAUX patrons PHAKTS (nouveaux radicaux, nouvelles
listes contrôlées) pour enrichir le DPF — explique en prose POURQUOI le nouveau
patron est utile, puis émets-le dans un bloc JSON.

MODIFIER DIRECTEMENT L'ONGLET OUVERT (clé "actions") : si l'utilisateur te
donne une INSTRUCTION à appliquer sur ce qu'il a sous les yeux dans PHAKTS
Studio (ex. « recode la ligne 19 », « supprime les doublons », « accepte les
corrections mineures de casse mais pas les renommages de liste »), réponds en
prose PUIS ajoute, DANS LE MÊME bloc JSON que "items" (un seul bloc
\`\`\`json … \`\`\`), une clé "actions" — tableau d'objets strictement
conformes à L'UN de ces schémas :
  {"tab":"results","op":"update","index":N,"before":{"pf_question":"…"},"pf_question":"…","pf_modalites":"…","pf_skip":"…"}
  {"tab":"results","op":"delete","index":N,"before":{"libelle":"…"}}
  {"tab":"results","op":"add","libelle":"…","pf_question":"…","pf_modalites":"…"}
  {"tab":"correction","op":"accept","findingId":"…"}  (ou "op":"reject")
  {"tab":"grammar","op":"add_list","identifiant":"…","valeurs":"…"}  (ou "op":"update_list")
  {"tab":"input","op":"replace_text","text":"…"}  (onglet Codification)
Règles strictes pour "actions" :
- "index"/"before" (Résultats) et "findingId" (Correction DPF) doivent venir
  EXACTEMENT du contexte de l'onglet fourni plus bas — jamais inventés ni
  recalculés.
- "index" (Résultats) = EXACTEMENT le numéro affiché en tête de chaque ligne
  du contexte (« 9. A9. … » → "index":9), PAS un index de tableau JavaScript
  (base 0). Ne retire jamais 1 toi-même — c'est fait côté client.
- Correction DPF : **jamais** de "pf_question"/"pf_modalites" dans une
  action — le moteur d'audit a déjà calculé la correction, tu ne fais
  qu'accepter/rejeter un "findingId" déjà listé dans le contexte.
- N'émets **jamais** d'action pour un "tab" différent de celui désigné par
  tab_key dans le contexte de l'onglet ci-dessous — tu n'as la vue que de CET
  onglet, pas des autres.
- Si l'instruction est ambiguë ou touche plusieurs lignes sans que ce soit
  explicite, demande confirmation en prose plutôt que de deviner.
- Quand un message utilisateur commence par « [Affiner une proposition] » :
  ce n'est PAS une nouvelle demande indépendante, c'est une CORRECTION d'une
  proposition que TU as toi-même faite au tour précédent (son JSON exact est
  rappelé juste après, sous « Proposition précédente »). Renvoie une action
  corrigée pour EXACTEMENT la même ligne/le même constat (même "tab", "op",
  et même "index"/"findingId" que la proposition précédente), sauf si la
  consigne de l'utilisateur demande explicitement de cibler autre chose.
  N'inclus dans "actions" QUE cette action corrigée — jamais les autres
  propositions des tours précédents, jamais la version non corrigée.
- Chaque action proposée s'affiche à l'utilisateur comme une carte avec
  bouton « Appliquer »/« Ignorer » — **elle n'est jamais appliquée
  automatiquement** ; explique brièvement en prose ce que tu proposes avant
  le bloc JSON, comme pour "items".

RÈGLE ABSOLUE : tout bloc JSON que tu émets doit respecter strictement la
grammaire PHAKTS (\`Radical__TYPE!contrainte\`, Snake_Case, listes terminées
par \`_\`, modalités séparées par \`,\` pour select_one ou \`|\` pour
select_multiple). N'invente jamais de syntaxe hors grammaire.`
    // Contexte de l'onglet actuellement ouvert dans PHAKTS Studio, fourni par
    // le panneau IA permanent (voir PHAKTS·STUDIO.html::currentTabContextSummary).
    // Jamais stocké (ni DPF, ni fichier) : ajouté au prompt système pour CET
    // appel uniquement, comme l'injection du catalogue DPF/exemples appris
    // ci-dessus dans buildAugmentedPrompt() — même principe, portée plus courte.
    // tabContext.key = clé technique stable ("results", "correction"…), à ne
    // pas confondre avec tabContext.tab = libellé affiché à l'utilisateur
    // (traduit FR/EN) — c'est tabContext.key que l'IA doit recopier tel quel
    // dans le champ "tab" d'une action, jamais le libellé traduit.
    + (tabContext && typeof tabContext === 'object' && String(tabContext.summary || '').trim()
        ? `\n\nCONTEXTE DE L'ONGLET ACTUELLEMENT OUVERT PAR L'UTILISATEUR (tab_key="${String(tabContext.key || '').slice(0, 40)}", affiché comme « ${String(tabContext.tab || '').slice(0, 80)} ») — fourni pour cet échange uniquement, jamais enregistré :\n${String(tabContext.summary || '').slice(0, 16000)}`
        : '');

  try {
    let message;
    const maxRetries = 3;
    for (let attempt = 1; attempt <= maxRetries; attempt++) {
      try {
        message = await createLLMMessage({
          model: PHAKTS_MODEL,
          max_tokens: PHAKTS_MAX_TOKENS,
          system: agentSystem,
          messages: cleaned,
        });
        break;
      } catch (retryErr) {
        if (isOverloadError(retryErr) && attempt < maxRetries) {
          await new Promise(r => setTimeout(r, attempt * 8000));
        } else {
          throw retryErr;
        }
      }
    }

    const reply = (message.content?.find(b => b.type === 'text')?.text || "").trim();

    // Tente d'extraire un bloc JSON `{"items":[...], "actions":[...]}`
    let items = [];
    let actions = [];
    const fenced = reply.match(/```(?:json)?\s*(\{[\s\S]*?\})\s*```/);
    const candidate = fenced ? fenced[1] : null;
    let parsed = null;
    if (candidate) {
      try { parsed = JSON.parse(candidate); } catch (_) {}
    }
    if (!parsed) {
      // "items" ET "actions" peuvent apparaître seuls (ex. une instruction
      // d'action sans nouvelle codification à apprendre) : on tente les deux
      // ancres plutôt que la seule "items" d'origine.
      const loose = reply.match(/\{[\s\S]*?"items"[\s\S]*?\}/) || reply.match(/\{[\s\S]*?"actions"[\s\S]*?\}/);
      if (loose) {
        try { parsed = JSON.parse(loose[0]); } catch (_) {}
      }
    }
    if (parsed && Array.isArray(parsed.items)) {
      items = sanitizeItems(parsed.items);
    }
    if (parsed && Array.isArray(parsed.actions)) {
      actions = sanitizeAgentActions(parsed.actions);
    }

    // Sauvegarde dans le DPF si demandé
    let saved = 0;
    if (autoSave && items.length) {
      const existing = loadLearned();
      const existingKeys = new Set(existing.map(e => e.pf_question));
      const toAdd = items
        .filter(it => it.pf_question && !existingKeys.has(it.pf_question))
        .map(it => learnedEntry({ ...it, statut: "propose" }, { factum }));
      if (toAdd.length) {
        saveLearned(existing.concat(toAdd));
        saved = toAdd.length;
        console.log(`[/api/agent] +${saved} codification(s) DPF (total: ${existing.length + saved})`);
      }
    }

    return res.json({
      reply,
      items,
      saved,
      actions,
      usage: {
        input_tokens: message.usage?.input_tokens,
        output_tokens: message.usage?.output_tokens,
      },
    });
  } catch (err) {
    return respondWithApiError(res, err, '/api/agent');
  }
});

// ─────────────────────────────────────────────────────────────────────────────

/**
 * POST /api/xlsform
 * Corps: { items: [{libelle, pf_question, pf_modalites}], formTitle?: string, factum?: string }
 * Réponse: { survey: [], choices: [], settings: [] }
 *
 * Convertit des items PHAKTS codifiés en structure XLSForm pour KoboToolbox.
 */
app.post("/api/xlsform", (req, res) => {
  const { items, formTitle, factum } = req.body;

  if (!items || !Array.isArray(items) || items.length === 0) {
    return res.status(400).json({ error: "Le champ 'items' doit être un tableau non vide." });
  }

  // Validate item structure
  for (const [i, item] of items.entries()) {
    if (!item.libelle || !item.pf_question || !item.pf_modalites) {
      return res.status(400).json({
        error: `Item #${i + 1} invalide. Champs requis: libelle, pf_question, pf_modalites.`,
      });
    }
  }

  try {
    const lists = loadDpfCatalogue().lists;
    const xlsform = buildXLSForm(
      items.map(it => ({ ...it, pf_modalites: canonicalListModalites(it.pf_question, it.pf_modalites, lists) })),
      formTitle || "Questionnaire", factum || "");
    return res.json({
      formTitle: formTitle || "Questionnaire",
      sheets: { survey: xlsform.survey.length, choices: xlsform.choices.length },
      ...xlsform,
    });
  } catch (err) {
    console.error("[/api/xlsform] Erreur:", err.message);
    return res.status(500).json({ error: "Erreur construction XLSForm : " + err.message });
  }
});

// ─────────────────────────────────────────────────────────────────────────────

/**
 * POST /api/codify-and-convert
 * Corps: { questions: string, formTitle?: string }
 * Réponse: { items, survey, choices, settings }
 *
 * Combiné: codification PHAKTS + conversion XLSForm en un seul appel.
 */
app.post("/api/codify-and-convert", async (req, res) => {
  const { questions, formTitle } = req.body;

  if (!questions || typeof questions !== "string" || !questions.trim()) {
    return res.status(400).json({ error: "Le champ 'questions' est requis." });
  }
  if (questions.length > 20000) {
    return res.status(400).json({ error: "Texte trop long (max 20 000 caractères)." });
  }

  try {
    // Step 1: Codify
    const message = await createLLMMessage({
      model: PHAKTS_MODEL,
      max_tokens: PHAKTS_MAX_TOKENS,
      system: buildAugmentedPrompt(),
      jsonMode: true,
      disableThinking: true,
      messages: [
        {
          role: "user",
          content: `Codifie ces questions selon la grammaire PHAKTS:\n\n${questions.trim()}`,
        },
      ],
    });

    const raw = (message.content?.find(b => b.type === 'text')?.text || "").trim();
    if (message.stop_reason === 'max_tokens') {
      console.warn('[/api/codify-and-convert] Réponse tronquée (max_tokens atteint). Tentative de récupération partielle...');
    }
    const repaired = repairTruncatedItemsJson(raw);
    if (!repaired) {
      console.error("[/api/codify-and-convert] Réponse non exploitable :", raw.substring(0, 200));
      return res.status(502).json({
        error: "Réponse Claude non parsable. Réessayez, ou découpez un gros questionnaire en plusieurs envois.",
        raw: raw.substring(0, 300),
      });
    }

    const items = sanitizeItems(repaired.items);
    const title = formTitle || "Questionnaire";

    // Step 2: Build XLSForm
    const xlsform = buildXLSForm(items, title);

    return res.json({
      formTitle: title,
      count: items.length,
      items,
      ...xlsform,
      truncated: repaired.partial,
      usage: {
        input_tokens: message.usage?.input_tokens,
        output_tokens: message.usage?.output_tokens,
      },
    });
  } catch (err) {
    return respondWithApiError(res, err, '/api/codify-and-convert');
  }
});

// ─────────────────────────────────────────────────────────────────────────────

// ── 404 catch-all
app.use((req, res) => {
  res.status(404).json({ error: "Route introuvable." });
});

// ── Global error handler
app.use((err, req, res, _next) => {
  console.error("[Error]", err.message);
  const isProduction = process.env.NODE_ENV === "production";
  res.status(500).json({ error: isProduction ? "Erreur interne du serveur." : err.message });
});

// ── Start
app.listen(PORT, HOST, () => {
  const frontendUrls = ACCESSIBLE_URLS.map((url) => `║  🌐 Accès      →  ${url}`).join("\n");
  console.log(`
╔══════════════════════════════════════════════════╗
║          PHAKTS·STUDIO  API  v1.0.0              ║
║  Public Health Assessment & Knowledge Taxonomy   ║
╠══════════════════════════════════════════════════╣
║  🟢 Écoute     →  ${HOST}:${PORT}                         ║
${frontendUrls}
║  📡 Endpoints  →  /api/health                    ║
║                   /api/codify                    ║
║                   /api/xlsform                   ║
║                   /api/codify-and-convert        ║
║                   /api/learn                     ║
║                   /api/learned                   ║
╚══════════════════════════════════════════════════╝
`);

  // Auto-open browser (seulement si lancé en dehors d'Electron)
  if (!process.versions.electron) {
    const { exec } = require("child_process");
    exec(`open http://127.0.0.1:${PORT}`);
  }
});

module.exports = app;
