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
// ~100-150 tokens). Une première hausse à 20000 restait sous le plafond
// NON-STREAMING du SDK Anthropic (node_modules/@anthropic-ai/sdk/core.js::
// _calculateNonstreamingTimeout, formule (60*60*maxTokens)/128000 comparée
// à 600s — au-delà d'environ 21333 le SDK refusait purement et simplement
// l'appel, testé en direct avec 32768), mais s'est révélée encore
// insuffisante en prod le 2026-12-01 pour un questionnaire de 118 questions
// (stop_reason="max_tokens" malgré disableThinking — voir plus bas). Le
// vrai correctif : createLLMMessage() (api/server.js) appelle désormais
// client.messages.stream(...).finalMessage() au lieu de .create(), ce qui
// lève complètement ce plafond non-streaming — plus de raison de rester
// sous 21333. 64000 laisse une large marge (claude-sonnet-5 accepte jusqu'à
// 128000 en sortie) sans s'en approcher.
const PHAKTS_MAX_TOKENS = 64000;

module.exports = { PHAKTS_SYSTEM_PROMPT, PHAKTS_MODEL, PHAKTS_MAX_TOKENS, GRAMMAR_VERSION };
