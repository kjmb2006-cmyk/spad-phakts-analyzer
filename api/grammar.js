// ─────────────────────────────────────────────────────────────────────────────
//  PHAKTS Grammar — System Prompt & Constants
//  La grammaire elle-même vit dans public/phakts-core.js, partagé avec le
//  moteur hors-ligne de PHAKTS·STUDIO.html : ne pas la recopier ici.
// ─────────────────────────────────────────────────────────────────────────────

const { SYSTEM_PROMPT, GRAMMAR_VERSION } = require("../public/phakts-core.js");

const PHAKTS_SYSTEM_PROMPT = SYSTEM_PROMPT;
const PHAKTS_MODEL = process.env.PHAKTS_MODEL || "claude-sonnet-5";
// 16384 coupait la réponse (stop_reason="max_tokens") pour un gros
// questionnaire (~100+ questions, chaque item codifié en JSON pesant
// ~100-150 tokens) — relevé pour laisser de la marge. Plafond non-streaming
// du SDK Anthropic (node_modules/@anthropic-ai/sdk/core.js::_calculateNonstreamingTimeout,
// formule (60*60*maxTokens)/128000 comparée à 600s) : au-delà d'environ
// 21333, le SDK refuse purement et simplement l'appel ("Streaming is
// strongly recommended…", AnthropicError) — testé en direct, 32768 cassait
// tout. Rester nettement en dessous plutôt que de passer en streaming
// (inutile désormais : voir disableThinking ci-dessous, qui règle la vraie
// cause — la réflexion adaptative qui consommait tout le budget avant même
// d'écrire la moindre réponse, laissant 0 token pour le JSON attendu).
const PHAKTS_MAX_TOKENS = 20000;

module.exports = { PHAKTS_SYSTEM_PROMPT, PHAKTS_MODEL, PHAKTS_MAX_TOKENS, GRAMMAR_VERSION };
