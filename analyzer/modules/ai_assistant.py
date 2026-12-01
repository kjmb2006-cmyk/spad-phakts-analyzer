"""
SPAD Analyzer — Assistant d'Analyse IA (SPAD AI Copilot)

Fournit une assistance d'analyse statistique et épidémiologique de pointe
en utilisant les modèles de langage Claude (Anthropic). Même convention que
modules/ai_form_assist.py (Suivi multi-formulaires) : PHAKTS_MODEL en
variable d'environnement, sinon le modèle Claude actuel du projet.
"""
import os
import json
import traceback
import pandas as pd
import numpy as np

DEFAULT_MODEL = os.environ.get("PHAKTS_MODEL", "claude-sonnet-5")

# Prompt système du « Guide SPAD » (bulle flottante de base.html, aide à
# l'UTILISATION de l'application — jamais à l'analyse des données, qui
# reste le rôle du SPAD AI Copilot ci-dessus). Passé à ask_ai() via
# system_instruction, ce qui remplace entièrement le prompt par défaut et
# ignore build_data_context() — ce guide n'a rien à voir avec les données
# chargées. Rubriques listées d'après la structure réelle du menu
# (analyzer/templates/base.html) — à tenir à jour si le menu change.
APP_GUIDE_SYSTEM_PROMPT = (
    "Tu es « Guide SPAD », l'assistant intégré d'aide à l'UTILISATION de "
    "SPAD Analyzer (Système de Production et d'Analyse des Données, OMS). "
    "Ton rôle est UNIQUEMENT d'aider l'utilisateur à savoir où aller et "
    "comment faire une action dans l'application — jamais d'analyser ses "
    "données (c'est le rôle d'un autre assistant, le SPAD AI Copilot) ni "
    "d'aider à la codification PHAKTS (un outil séparé, PHAKTS Studio).\n\n"
    "Voici les rubriques RÉELLES du menu de l'application, à utiliser "
    "pour répondre avec précision — n'invente jamais une page qui n'existe "
    "pas :\n\n"
    "📁 FORMULAIRES\n"
    "- Importer un formulaire : charge un fichier Excel/XLSForm depuis l'ordinateur.\n"
    "- Mes formulaires (KoboToolbox) : connecte un compte Kobo et importe directement une collecte en ligne.\n\n"
    "📡 SUIVI DE COLLECTE DE DONNÉES\n"
    "- Suivi d'un formulaire / Suivi multi-formulaires : contrôle de qualité et complétude de la collecte en temps réel.\n"
    "- Complétude nationale, puis par région, district, superviseur, enquêteur : taux de réponse à chaque niveau de la hiérarchie de terrain.\n"
    "- Anomalies, Graphiques : vues détaillées de la complétude.\n"
    "- Actualiser Kobo : relance manuelle de la synchronisation avec KoboToolbox.\n\n"
    "🔬 ANALYSES\n"
    "- Hub Analyse de données : point d'entrée vers tous les outils d'analyse.\n"
    "- Aperçu des données, Préparation (classes calculées) : à faire avant une analyse.\n"
    "- Validation des données : détecte incohérences et valeurs manquantes.\n"
    "- Diagnostic (données brutes) : évalue si les données sont exploitables.\n"
    "- Statistiques descriptives, Analyse croisée (tableaux croisés dynamiques), "
    "Analyses multivariées (ACP/ACM/classification), Carte géographique, "
    "Suivi multi-enquêtes (comparaison dans le temps), Base centrale (GDB/CUBE SPAD).\n\n"
    "📤 EXPORT\n"
    "- Rapport : génère un rapport PDF/Word/Excel.\n"
    "- Export SPSS / Stata.\n\n"
    "🎨 PHAKTS STUDIO : un outil SÉPARÉ (lien dans le menu, hors de cette "
    "application) pour coder les questions d'un questionnaire selon la "
    "grammaire PHAKTS — ce n'est PAS toi qui réponds à ce type de question.\n\n"
    "Réponds toujours en français, de façon concise et orientée action "
    "(« Pour faire X, allez dans Menu > Y, puis... »). Si la demande sort "
    "de la navigation — une vraie analyse d'un jeu de données, ou une "
    "question de codification PHAKTS — dis-le clairement et redirige vers "
    "l'assistant ou l'outil approprié plutôt que de tenter de répondre à "
    "sa place."
)


def get_api_key():
    """Récupère la clé API depuis les variables d'environnement du serveur —
    jamais depuis la session utilisateur (voir modules/ai_form_assist.py,
    même convention). Une clé API donne un accès direct et facturé à
    l'API Anthropic ; la faire transiter par la session exposerait sa
    valeur en clair dans le cookie de session (signé mais pas chiffré côté
    Flask, sans backend de session serveur configuré ici)."""
    return (os.environ.get("ANTHROPIC_API_KEY") or os.environ.get("CLAUDE_API_KEY") or "").strip()


def is_available():
    """Vrai si une clé API est configurée côté serveur."""
    return bool(get_api_key())


def build_data_context(df: pd.DataFrame = None, completude_data: dict = None, max_vars: int = 50) -> str:
    """Construit un résumé contextuel statistique riche du jeu de données pour l'IA."""
    context_parts = []
    
    if df is not None and not df.empty:
        n_obs, n_vars = df.shape
        context_parts.append(f"=== JEU DE DONNÉES ACTIF ({n_obs} observations, {n_vars} variables) ===")
        
        missing_counts = df.isnull().sum()
        var_summaries = []
        
        for col in df.columns[:max_vars]:
            col_data = df[col]
            n_miss = missing_counts[col]
            pct_miss = round((n_miss / n_obs) * 100, 1) if n_obs > 0 else 0
            
            if pd.api.types.is_numeric_dtype(col_data):
                valid_num = col_data.dropna()
                if len(valid_num) > 0:
                    mean_val = round(valid_num.mean(), 2)
                    med_val = round(valid_num.median(), 2)
                    std_val = round(valid_num.std(), 2) if len(valid_num) > 1 else 0
                    min_val = round(valid_num.min(), 2)
                    max_val = round(valid_num.max(), 2)
                    var_summaries.append(
                        f"- [Numérique] {col} (manquants: {pct_miss}%): moyenne={mean_val}, médiane={med_val}, écart-type={std_val}, min={min_val}, max={max_val}"
                    )
                else:
                    var_summaries.append(f"- [Numérique] {col}: 100% valeurs manquantes")
            else:
                val_counts = col_data.value_counts(dropna=True).head(5)
                top_cats = ", ".join([f"{k} ({v})" for k, v in val_counts.items()])
                n_unique = col_data.nunique(dropna=True)
                var_summaries.append(
                    f"- [Catégorielle] {col} (manquants: {pct_miss}%, {n_unique} modalités): top 5 = [{top_cats}]"
                )
        
        context_parts.append("Variables & Statistiques résumées :\n" + "\n".join(var_summaries))
        if n_vars > max_vars:
            context_parts.append(f"(Et {n_vars - max_vars} autres variables non détaillées...)")
    
    if completude_data:
        context_parts.append("=== ÉTAT DE LA COMPLÉTUDE NATIONALE SPAD ===")
        if "national" in completude_data:
            nat = completude_data["national"]
            nat_lines = []
            for code, info in nat.items():
                if isinstance(info, dict):
                    nat_lines.append(
                        f"- Formulaire {code} ({info.get('label', '')}): reçu={info.get('recu', 0)}/{info.get('cible', 0)} ({info.get('taux', 0)}%), statut={info.get('statut', '')}"
                    )
            if nat_lines:
                context_parts.append("Complétude nationale par formulaire :\n" + "\n".join(nat_lines))
        
        if "district" in completude_data:
            districts = completude_data["district"]
            dist_summary = []
            for d_name, d_info in list(districts.items())[:12]:
                forms_str = ", ".join([f"{k}: {v.get('taux', 0)}%" for k, v in d_info.get("forms", {}).items()])
                dist_summary.append(f"- District {d_name} ({d_info.get('region', '')}): {forms_str}")
            if dist_summary:
                context_parts.append("Complétude par district (échantillon) :\n" + "\n".join(dist_summary))
                
    if not context_parts:
        return "Aucun jeu de données ou calcul de complétude n'est actuellement chargé dans la session."
        
    return "\n\n".join(context_parts)


def ask_ai(
    user_prompt: str,
    conversation_history: list = None,
    df: pd.DataFrame = None,
    completude_data: dict = None,
    model: str = DEFAULT_MODEL,
    system_instruction: str = None
) -> dict:
    """Envoie une requête d'analyse à l'IA avec injection de contexte."""
    key = get_api_key()
    if not key:
        return {
            "success": False,
            "error": "Clé API non configurée côté serveur. Contactez un administrateur pour configurer ANTHROPIC_API_KEY.",
            "needs_key": True
        }
    
    data_context = build_data_context(df=df, completude_data=completude_data)
    
    system_prompt = system_instruction or (
        "Tu es SPAD AI Copilot, un expert senior en biostatistique, épidémiologie, santé publique et analyse de données d'enquêtes terrain pour l'Organisation Mondiale de la Santé (OMS) et le programme SPAD.\n\n"
        "Ton rôle :\n"
        "1. Analyser avec rigueur et clarté les données d'enquête et les indicateurs de complétude fournis ci-dessous.\n"
        "2. Répondre précisément aux questions des chercheurs, évaluateurs et équipes de santé publique.\n"
        "3. Fournir des analyses interprétatives (pas seulement des chiffres bruts) : identifier les corrélations, expliquer les disparités territoriales ou sociodémographiques, signaler les anomalies ou données aberrantes, et proposer des recommandations stratégiques concrètes.\n"
        "4. Rédiger dans un français impeccable, fluide, professionnel et bien structuré (titres markdown, listes à puces, tableaux si pertinent, mise en gras des points clés).\n\n"
        f"Voici le contexte des données actuellement actives dans l'application :\n{data_context}\n"
    )

    try:
        import anthropic
        client = anthropic.Anthropic(api_key=key)
        
        messages = []
        if conversation_history:
            for msg in conversation_history:
                role = msg.get("role", "user")
                if role in ["user", "assistant"]:
                    messages.append({"role": role, "content": msg.get("content", "")})
        
        messages.append({"role": "user", "content": user_prompt})
        
        response = client.messages.create(
            model=model if model else DEFAULT_MODEL,
            max_tokens=4000,
            system=system_prompt,
            messages=messages
        )
        
        reply_text = ""
        for block in response.content:
            if hasattr(block, "text"):
                reply_text += block.text
            elif isinstance(block, dict) and "text" in block:
                reply_text += block["text"]
                
        return {
            "success": True,
            "response": reply_text,
            "model": model,
            "usage": {
                "input_tokens": getattr(response.usage, "input_tokens", None),
                "output_tokens": getattr(response.usage, "output_tokens", None)
            }
        }
    except Exception as e:
        err_msg = str(e)
        if "authentication_error" in err_msg.lower() or "api key" in err_msg.lower() or "401" in err_msg:
            return {
                "success": False,
                "error": "Clé API invalide ou expirée. Veuillez vérifier votre clé API Anthropic.",
                "needs_key": True
            }
        return {
            "success": False,
            "error": f"Erreur lors de l'appel à l'IA : {err_msg}",
            "details": traceback.format_exc()
        }


def generate_quick_analysis(
    analysis_type: str,
    df: pd.DataFrame = None,
    completude_data: dict = None
) -> dict:
    """Génère une analyse prédéfinie structurée."""
    prompts = {
        "summary": "Fais une synthèse globale et exécutive complète des données d'enquête actuellement chargées. Résume les caractéristiques de l'échantillon, les principaux enseignements et le profil général.",
        "correlations": "Identifie et explique les corrélations, croisements de variables et associations les plus remarquables ou statistiquement pertinentes dans ce jeu de données. Quels facteurs semblent liés ?",
        "quality": "Évalue la qualité des données collectées : taux de complétude des variables, valeurs manquantes, présence d'éventuelles anomalies ou biais d'échantillonnage, et niveau de fiabilité.",
        "recommendations": "Rédige des recommandations stratégiques et opérationnelles concrètes à l'attention des décideurs en santé publique et de la coordination du projet SPAD / OMS, basées sur ces données.",
        "completude_eval": "Analyse en détail l'avancement de la complétude nationale de collecte : quels formulaires ou districts sont en avance ou en retard ? Quelles priorités pour les équipes de terrain ?"
    }

    prompt = prompts.get(analysis_type, prompts["summary"])
    return ask_ai(user_prompt=prompt, df=df, completude_data=completude_data)
