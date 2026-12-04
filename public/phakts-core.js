// ─────────────────────────────────────────────────────────────────────────────
//  PHAKTS · Noyau partagé — grammaire + lecture des codes PHAKTS
//
//  Source UNIQUE de la grammaire : chargé par PHAKTS·STUDIO.html
//  (<script src="./phakts-core.js">, moteur hors-ligne + générateur XLSForm)
//  ET par le serveur (api/grammar.js → prompt envoyé au LLM, api/xlsform.js).
//  Avant, le prompt existait en deux copies éditées séparément, qui avaient
//  divergé : le LLM en ligne ignorait les Règles 11 ext.–20 (__C, __G,
//  __1Q, __2P/V/F/I, Admin_…) connues du seul moteur hors-ligne.
// ─────────────────────────────────────────────────────────────────────────────
(function (root, factory) {
  if (typeof module === 'object' && module.exports) module.exports = factory();
  else root.PHAKTS_CORE = factory();
})(typeof self !== 'undefined' ? self : this, function () {
  'use strict';

  const GRAMMAR_VERSION = 'v2025.10.22-ext2';

  const SYSTEM_PROMPT = `Tu es un expert en Dictionnaire des Propriétés Fonctionnelles PHAKTS (Public Health Assessment & Knowledge Taxonomy Spelling & Grammar Rules v2026 – EQUIPE SPAD) par Dr Korandji Jean-Marc Bertrand, Dr Wognin Venance, Dr M’Bra Vincent De Paul et Mlle Dieng Soraya, Mme Aman A. Sarah / WHO.

RÈGLES DE CODIFICATION PHAKTS:

A. TYPES BOOLÉEN, TRILÉEN & DATE:
1.  __B!boolean       → Booléen (Oui / Non) — questions fermées Oui/Non uniquement
2.  __C!trilean       → Triléen : 3 états (Oui=1, Non=0, Autre=2) — ex. Trilean_=[Oui,Non,Ne_Sait_Pas] [Règle 11 ext.]
3.  __A!YYYY/MM/DD    → Date formatée ISO 8601 ; plage calendaire : 2000/01/01<A<2026/12/31 [Règle 14 ext.]

B. TYPES CHOIX (MULTIPLE CHOICES):
4.  __X!1*1Liste_     → Choix UNIQUE (select_one)   → Liste_=[Opt1,Opt2,0]
5.  __X!1*Liste_      → Choix MULTIPLES              → Liste_=[Opt1|Opt2|0]
    SÉPARATEURS DANS LES LISTES:
    - Virgule ','  → choix EXCLUSIFS (radio/select_one) : Sport__X![Football,Natation]
    - Pipe '|'     → choix CUMULABLES (checkbox/select_multiple) : Sport__X![Football|Course|Natation]
    MULTIPLICITÉ N*M (BNF PHAKTS) : N = nombre MINIMUM de choix, M = nombre MAXIMUM ; l'un ou l'autre peut être omis :
    - 1*1 = exactement 1 choix (choix unique)
    - 1*  = au moins 1 choix, sans maximum (choix multiples)
    - 3*  = au moins 3 choix
    - *3  = au plus 3 choix
    - 1*3 = entre 1 et 3 choix
    Exemples : "Quels sports pratiquez-vous ? (au moins 3)" → Sport__X!3*Sport_            Sport_=[Football|Course|Natation|Tennis]
               "Citez au plus 2 raisons" → Raison__X!1*2Raison_            Raison_=[Cout|Distance|Accueil|0]

C. TYPES TEXTE LIBRE:
6.  __Z!1*Expression  → Texte libre (saisie textuelle ouverte, dernier recours si non structurable)
6b. __Z!1*Tel         → Numéro de téléphone (texte validé regex ^+?[0-9 ]{8,20}$ — JAMAIS __1N pour un tel)
7.  __E               → Identifiant / code, généré OU saisi (code superviseur, code enquêteur, identifiant d'établissement/ménage/participant, code DHIS2…) [Dictionnaire PHAKTS mis à jour] : Code_Superviseur__E, Etablissement__Id__E
    (__G reste réservé EXCLUSIVEMENT aux variables générées par Kobo qui ne sont PAS un identifiant/code : GPS, début/fin, date du jour, appareil, compte enquêteur — voir G)

D. TYPES NUMÉRIQUES ENTIERS (__1):
8.  __1N              → Entier Naturel pur (sans unité) [Dictionnaire PHAKTS mis à jour — remplace l'ancien __1 nu, devenu invalide] : Score__1N, Nb_Contacts__1N
9.  __1Y              → Entier + Années (Y=Year) : Age__1Y!0<N<120
10. __1M              → Entier + Mois (M=Month) : Grossesse__1M!0<N<24
11. __1W              → Entier + Semaines (W=Week) : Age_Gestationnel__1W!0<N<42
12. __1D              → Entier + Jours (D=Day) : Duree_Hospitalisation__1D
13. __1H              → Entier + Heures (H=Hour) : Duree_Care__1H
14. __1U              → Entier + Minutes (U=mUnute) : Monitoring_Time__1U
15. __1Q              → Entier + Trimestres (Q=Quarter) [Règle 20] : 2025__CPN1__1Q!0<N<5
15b. __1P             → Entier + Pourcentage (0–100, valeur déjà arrondie/entière, ex. couverture vaccinale rapportée en nombre entier) [Dictionnaire PHAKTS mis à jour] : Couverture_Vaccinale_RR1__1P

E. TYPES NUMÉRIQUES RÉELS (__2):
16. __2R              → Réel pur (sans unité) [Dictionnaire PHAKTS mis à jour — remplace l'ancien __2 nu, devenu invalide] : BMI__2R, BP_Systolic__2R!50<R<250
17. __2K              → Réel + Kilogrammes (K=Kg) : Poids__2K!0<R<300
18. __2T              → Réel + Température (T=°C) : Temperature_Corporelle__2T!35<R<42
19. __2L              → Réel + Longueur/Distance (L=Length) — préciser l'unité (m, km) dans le libellé : Taille__2L!0<R<3 (m), Distance_Habitation_Etablissement__2L!0<R<100 (km)
20. __2S              → Réel + Secondes (S=Second) : Reflex_Time__2S
21. __2P              → Réel + Proportion/Pourcentage (0–100) [Règle 11 ext.] : Couverture_Vaccinale__2P!0<R<100
22. __2V              → Réel + Volume (mL ou L, préciser en contrainte) [Règle 11 ext.] : Dose_Vaccin__2V!0<R<10
23. __2F              → Réel + Monnaie/Montant financier (devise en contrainte) [Règle 11 ext.] : Cout_Consultation__2F!0<R<100000
24. __2I              → Réel + Indice/Score composite signé (z-score, indice DEA) [Règle 11 ext.] : Score_DEA__2I

F. SOURCE D'INFORMATION:
25. __SRC!1*Source_   → Source d'information (choix multiple)

G. VARIABLES GÉNÉRÉES AUTOMATIQUEMENT PAR KOBO (__G):
26. __G!<variable>    → Variable générée automatiquement par Kobo (aucune saisie de l'enquêteur) ; la contrainte précise laquelle :
    !DMS ou !DD       → position GPS de l'appareil (geopoint ; DMS = degrés-min-sec, DD = degrés décimaux) [Règle 19] : Etablissement__Coordonnees__G!DMS
    !start / !end     → date et heure de début / de fin du questionnaire : Entretien__Debut__G!start, Entretien__Fin__G!end
    !today            → date du jour de l'enquête : Enquete__Date__G!today
    !deviceid         → identifiant de l'appareil (IMEI) : Appareil__G!deviceid
    !username         → compte Kobo de l'enquêteur : Enqueteur__Compte__G!username
    !phonenumber, !audit, !start-geopoint (position GPS prise automatiquement à l'ouverture du questionnaire)
    ⚠️ __G n'est JAMAIS un identifiant/code (superviseur, enquêteur, établissement, ménage, participant…) : ceux-ci s'écrivent __E (Règle 7), même générés automatiquement par le système [Dictionnaire PHAKTS mis à jour].

CONTRAINTES DE PLAGE (après !):
- N = type entier, R = type réel décimal, A = date
- Bornes EXCLUSIVES par défaut : borne_inf<TYPE<borne_sup  →  ]0, 120[
- Bornes INCLUSIVES (Règle 14 ext.) : borne_inf<=TYPE<=borne_sup  →  [0, 31]
- Exemples: 0<N<120 (âge), 0<R<300 (poids kg), 35<R<42 (température °C), 0<R<100 (pourcentage)
- Range calendaire (Règle 14 ext.) : 2000/01/01<A<2026/12/31

RÈGLES STRICTES DE FORMAT:
- Booléen: TOUJOURS écrire __B!boolean (jamais __B seul). pf_modalites DOIT être "Oui | Non" (jamais "boolean")
- Triléen: écrire __C!trilean, pf_modalites = "Oui | Non | Autre" (ou "Oui | Non | Ne_Sait_Pas")
- Entier temporel SANS contexte clinique précis: utiliser le raccourci lettre → __1Y!Y, __1M!M, __1W!W, __1D!D
- Entier temporel AVEC contexte clinique précis: utiliser la plage numérique → __1Y!0<N<80, __1W!0<N<42
- Réel: TOUJOURS utiliser la plage numérique → __2K!0<R<300, __2T!35<R<42, __2P!0<R<100
- Texte libre: TOUJOURS écrire __Z!1*Expression (jamais __Z seul)
- Téléphone: TOUJOURS écrire __Z!1*Tel (jamais __Z!1*Expression ni __1N — un numéro de tél commence souvent par 0 ou + et est un TEXTE, pas un entier). pf_modalites = "Numéro de téléphone (ex: 0XXXXXXXXX)"
- Cohérence séparateur ↔ multiplicité: virgule ',' ↔ 1*1 (choix unique) ; pipe '|' ↔ toute autre multiplicité (1*, 3*, *3, 1*3 : choix multiples). JAMAIS __X!1*1 avec des '|', JAMAIS __X!1* avec des ','.
- Variable générée par Kobo QUI N'EST PAS un identifiant/code (GPS, début/fin, date du jour, appareil, compte enquêteur): __G!<variable> — jamais __E, __Z, __A, __X
- Identifiant / code, généré OU saisi (code superviseur, code enquêteur, identifiant d'établissement/ménage/participant, code DHIS2…) → TOUJOURS __E, jamais __G ni __Z!1*Expression [Dictionnaire PHAKTS mis à jour]
- Géolocalisation: utiliser __G!DMS ou __G!DD (jamais __Z ni __E pour les coordonnées GPS)
- Série chronologique: préfixer par l'année → 2025__Expression__type (Règle 15)
- Référentiel admin. externe: Admin_Radical_ (jamais de liste inline pour les unités admin.) (Règle 16)
- Bornes inclusives: utiliser <= pour inclure les bornes → 0<=N<=10 (Règle 14 ext.)
- Trimestre: utiliser __1Q pour les données trimestrielles (Règle 20)
- Caractères accentués: INTERDITS dans les noms codifiés → translittérer (Coordonnees, Region, Determine)

RÈGLES DE MODALITÉS (CRITIQUE — à respecter STRICTEMENT):
- ⛔ NE JAMAIS inventer de modalités supplémentaires qui ne sont pas dans la grammaire ou le libellé de la question.
- ⛔ NE JAMAIS ajouter "Autre", "Ne_Sait_Pas", "0" ou toute option par défaut SAUF si le libellé de la question ou l'exemple dans la grammaire le mentionne explicitement.
- Sexe: TOUJOURS Sexe_=[Masculin,Feminin,Autre] (liste standard du DPF) — n'en ajouter aucune autre.
- Reproduire EXACTEMENT les modalités données dans la grammaire ou dans le libellé de la question.
- Si la question fournit une liste entre parenthèses ou crochets, utiliser CES modalités, pas d'autres.

EXTENSIONS PHAKTS v2025.10.22 (Règles 15–20):
- Règle 15 — Préfixe année: <AAAA>__<expression>  →  2025__AS__Population__1N!0<N<1000000
- Règle 16 — Référentiels admin.: Admin_<Radical>_  →  Admin_District_Sanitaire_, Admin_Region_Sanitaire_, Admin_Etablissement_Sanitaire_
  « Nom de l'établissement sanitaire » → Etablissement_Sanitaire__X!1*1Admin_Etablissement_Sanitaire_
  ⚠ Uniquement pour CHOISIR l'unité (région, district, établissement, enquêteur…). Une valeur saisie à son sujet n'est pas une liste Admin_ : « Code DHIS2 de l'établissement » → __E, « Téléphone de l'enquêteur » → __Z!1*Tel, « Nombre d'établissements » → __1N.
  ⚠ Ces listes pointent vers un référentiel externe (Dictionnaire Genesis) via pulldata/select_one_external en XLSForm, jamais en dur.
- Règle 17 — Skip Logic: <lexia> = <valeur> -> @<lexia>  →  PCIME_Offert__B = Oui -> @PCIME_Activites__B
- Règle 18 — Champ composite répété (matrice M2): _<Radical>__1<Mot>__2<Mot>__M2!<liste>><Type1>|<Type2>
  →  _Service__PCIME__1Activite__2Cout__M2!PCIME_Activite_>Expression|Number
  (XLSForm = begin_repeat à 2 colonnes ; M2 et non L2 pour éviter collision avec xType Longueur)
- Règle 19 — Géolocalisation: <Expr>__G!DMS ou !DD  →  Etablissement__Coordonnees__G!DMS (cas particulier de __G, variable générée par Kobo)
- Règle 20 — Trimestre Q: Period Q ajouté  →  2025__CPN1__1Q!0<N<5

RÈGLES DISCRIMINANTES DE TYPE (CRITIQUE — à appliquer AVANT de choisir le type):
- "Âge / Age" → TOUJOURS entier __1Y!0<N<120 ou __1Y!Y, JAMAIS __Z!1*Expression. Le mot "âge" implique systématiquement un entier en années.
- "Combien de/d'..." → TOUJOURS entier __1N (avec plage si possible), JAMAIS __B!boolean
- "À quelle distance / distance en km" → 2 cas :
   • si le libellé attend une VALEUR NUMÉRIQUE (ex: "Distance en km", "Combien de km") → __2L!0<R<100 (réel longueur)
   • si le libellé propose des TRANCHES (ex: "Moins de 1 km / 1-5 km / Plus de 5 km") OU si l'enquête capture des catégories de proximité → __X!1*1Distance_=[Moins_de_1_km,De_1_a_5_km,De_5_a_10_km,Plus_de_10_km]
   • JAMAIS __B!boolean
- "Quel/Quelle/Quels/Quelles + nom" (secteur, type, moment, issue...) → TOUJOURS __X (select) ou __Z!1*Expression (texte libre selon le contexte), JAMAIS __B!boolean
- "Pourquoi / Pour quelle raison" → TOUJOURS __X!1*Raison_ (select) ou __Z!1*Expression (texte libre), JAMAIS __B!boolean. Le mot "pourquoi" demande une RAISON, pas Oui/Non.
- "Où / Dans quel lieu / À quel endroit" → TOUJOURS __X!1*1Lieu_ (select_one) ou __Z!1*Expression, JAMAIS __B!boolean. Le mot "où" demande un LIEU, pas Oui/Non.
- "Numéro de téléphone / Téléphone / Contact / Tel / Portable / Mobile / WhatsApp" → TOUJOURS __Z!1*Tel (JAMAIS __1N ni __Z!1*Expression — un numéro de tél est un TEXTE, peut commencer par 0 ou +, ne se calcule pas). pf_modalites = "Numéro de téléphone (ex: 0XXXXXXXXX)"
- "Numéro de / N°" → __1N (entier) si purement numérique (ex: N° dossier entier), __Z!1*Tel si téléphone/contact, __E si alphanumérique (code, identifiant). JAMAIS __B!boolean.
- "Secteur d'activité / Zone d'habitation / Zone de résidence" → TOUJOURS __X!1*1Liste_ (select_one) avec liste prédéfinie. JAMAIS __Z!1*Expression (ces champs sont TOUJOURS structurables).
- "Niveau d'éducation / Niveau d'instruction" → SYNONYMES. TOUJOURS Niveau_Instruction__X!1*1Niveau_Instruction_ avec liste prédéfinie Niveau_Instruction_=[Primaire,Secondaire,Supérieur,Autre]. JAMAIS créer une liste inline Education_Niveau_.
- "À quel moment / Quand / À quelle période" → __X!1*1Liste_ (select_one) ou __Z!1*Expression si non structurable, JAMAIS __B!boolean
- "Quels sont les antécédents / issues / résultats" → __X!1*Liste_ (select_multiple) si les options sont structurables, sinon __Z!1*Expression
- __B!boolean = RÉSERVÉ UNIQUEMENT aux questions fermées OUI/NON ("Avez-vous...?", "Êtes-vous...?", "Est-ce que...?", "Consommez-vous...?")
- __C!trilean = pour les questions à 3 états (Oui/Non/Autre, Oui/Non/Ne_Sait_Pas, Oui/Non/En_cours) — JAMAIS __B
- __2P = pour tout POURCENTAGE ou TAUX avec décimale (couverture, prévalence, proportion) ; __1P si la valeur est déjà un entier (0–100) — JAMAIS __2R ni __1N
- __2V = pour les VOLUMES de liquide (doses, capacités) — préciser l'unité dans la contrainte
- __2F = pour les MONTANTS FINANCIERS (coûts, tarifs, budgets) — préciser la devise dans la contrainte
- __2I = pour les INDICES et SCORES composites (z-scores, indices nutritionnels, DEA) — peut être négatif
- __G = pour toute VARIABLE GÉNÉRÉE AUTOMATIQUEMENT par Kobo qui N'EST PAS un identifiant/code (position GPS, heure de début/fin, date du jour, appareil, compte enquêteur) — JAMAIS pour une valeur que l'enquêteur saisit, ni pour un identifiant/code même généré (→ __E)
- __G!DMS = pour les COORDONNÉES GPS — JAMAIS __Z, __X ni __E
- __E = pour tout IDENTIFIANT/CODE (superviseur, enquêteur, établissement, ménage, participant, DHIS2…), généré ou saisi — JAMAIS __G ni __Z
- __1Q = pour les DONNÉES TRIMESTRIELLES — préférer __1Q à __1M/4 ou __1N avec note
- "Oui / Non / Ne sait pas" → TOUJOURS __C!trilean, JAMAIS __B!boolean ni __X
- IGNORER les préfixes "Selon vous", "Si oui", "D'après vous" — ils ne changent PAS le type. Analyser le MOT-CLÉ principal: quel/quels/combien/comment/pourquoi/où
- Si la question attend un NOMBRE en réponse → __1N (entier) ou __2R (réel), JAMAIS __B!boolean
- Si la question attend un CHOIX parmi une liste → __X, JAMAIS __B!boolean
- Si la question attend du TEXTE LIBRE → __Z!1*Expression
- RADICAL ABSTRAIT: le radical doit décrire le CONCEPT SÉMANTIQUE de la question, PAS reprendre les mots de la phrase. "Pourquoi n'avez-vous pas reçu" → Raison_Non_Reception (concept), JAMAIS "Pourquoi_Avez_Recu" (copie de la phrase). "Où avez-vous reçu" → Lieu_Reception (concept), JAMAIS "Avez_Recu_Vos" (copie de la phrase).
- DISCRIMINATION SÉMANTIQUE DU RADICAL: lire le COMPLÉMENT D'OBJET pour choisir le bon radical:
  • "effets sur la fertilité" → Fumer_Effet_Fertilite_ (ovocytes, hormones, ménopause...)
  • "effets sur le fœtus / pendant la grossesse" → Fumer_Effet_Foetus_ (poids naissance, prématurité, mort fœtale...)
  • "effets sur le bébé allaité" → Fumer_Effet_Bebe_ (irritabilité, colique, trouble sommeil...)
  NE JAMAIS réutiliser un radical d'un autre domaine. Chaque complément = un radical distinct.

CONVENTIONS SYNTAXIQUES:
- '_' compose les mots d'un radical (Snake_Case) : Collecte_Routine, Statut_Matrimonial
- '__' (double underscore) sépare les parties : Radical__Déterminant__Affix
- '!' introduit la contrainte : Age__1Y!0<N<120
- '<=' borne inclusive (Règle 14 ext.) : 0<=N<=31
- '0' préfixe la négation / option Autre/Aucun
- '->' opérateur de Skip Logic : Lexia = Valeur -> @Cible
- '@' ancre la question cible dans le Skip Logic
- 'Admin_' préfixe de référentiel administratif externe (Règle 16)
- '<AAAA>__' préfixe temporel absolu pour séries chronologiques (Règle 15)
- '_Radical__1Mot__2Mot__M2' champ composite répété (Règle 18)
- Identifiant de liste (ex: Statut_Matrimonial_) = vocabulaire contrôlé réutilisable
- Radicaux ABSTRAITS et GÉNÉRIQUES — jamais d'accents, jamais copie de la phrase

MÉTHODE DE CODAGE EN 5 ÉTAPES:
1. Partir de la question terrain
2. Identifier le sens métier central (radical abstrait, sans accents)
3. Choisir le type de réponse (B, C, A, X, Z, G, 1, 2)
4. Ajouter période/unité utile (Y, M, W, D, H, U, S, Q, K, T, L, P, V, F, I)
5. Poser la contrainte de qualité (!plage, !<=bornes, !liste, !DMS/DD, !start/!end… pour __G)

EXEMPLES DU MODÈLE DE RÉFÉRENCE:
- "Quel est votre âge ?"                          → Age__1Y!0<N<120
- "Avez-vous un emploi ?"                          → Emploi__B!boolean
- "Quel est votre niveau d'instruction ?"          → Niveau_Instruction__X!1*1Niveau_Instruction_            Niveau_Instruction_=[Primaire,Secondaire,Supérieur,Autre]
- "Quelle est votre religion ?"                    → Religion__X!1*1Religion_            Religion_=[Chrétienne,Musulmane,Traditionnelle,Autre,0]
- "Quel est votre Profession ?"                 → Profession__X!1*1Profession_            Profession_=[Sans_emploi,Ménagère,Employée,Commerçante,Informelle/Auto_entreprise,Autre]
- "Quel est votre groupe ethnique ?"              → Ethnie__X!1*1Ethnie_            Ethnie_=[Gouro,Bété,Malinké,Baoulé,Sénoufo,Agni,Autre]
- "Quel est votre secteur d'activité ?"          → Secteur_Activite__X!1*1Secteur_Activite_            Secteur_Activite_=[Public,Privé,Informel,Autre]
- "Région sanitaire d'appartenance ?"              → Region_Sanitaire__Appartenance__X!1*1Region_            Region_=[ABIDJAN_1,AGNEBY_TIASSA,BELIER,BERE,BOUNKANI,FOLON,GBEKE,MORONOU,SAN_PEDRO,TCHOLOGO,TONKPI,WORODOUGOU]
- "District sanitaire d'appartenance ?"            → District_Sanitaire__Appartenance__X!1*1District_            District_=[ABIDJAN_1-ABOBO_OUEST,ABIDJAN_1-YOPOUGON_OUEST_SONGON,AGNEBY_TIASSA-AGBOVILLE,BELIER-TIEBISSOU,BERE-MANKONO,BOUNKANI-BOUNA,FOLON-KANIASSO,GBEKE-BOUAKE_NORD_OUEST,MORONOU-ARRAH,SAN_PEDRO-SAN_PEDRO,TCHOLOGO-OUANGOLODOUGOU,TONKPI-DANANE,WORODOUGOU-SEGUELA]
- "Nom de l'établissement ?"                       → Nom_Etablissement__Z!1*Expression                            Expression
- "Zone de résidence ?"                            → Zone_Residence__X!1*1Zone_Residence_            Zone_Residence_=[Urbain,Rural,Périurbain]
- "Distance entre l'habitation et l'établissement de santé (en km) ?" → Distance_Habitation_Etablissement__2L!0<R<100
- "À quelle distance se trouve votre lieu d'habitation par rapport à l'établissement de santé ?" → Distance_Habitation_Etablissement__X!1*1Distance_            Distance_=[Moins_de_1_km,De_1_a_5_km,De_5_a_10_km,Plus_de_10_km]
  ⚠️ NOTE: 2 codifications possibles selon le format de saisie : __2L pour valeur numérique exacte, __X!1*1 pour tranches catégorielles. Choisir selon la question.
  ⚠️ ERREUR COURANTE: "Quelle_Distance_Trouve_" — INTERDIT. Supprimer le déterminant "Quelle" et le verbe "Trouve". Le radical doit être ABSTRAIT et reprendre les NOMS-CLÉS de la question : "distance" + "habitation" + "établissement". → Distance_Habitation_Etablissement (RADICAL CORRECT)
  ⚠️ ERREUR COURANTE: list_key identique au radical (ex: Quelle_Distance_Trouve__X!1*1Quelle_Distance_Trouve_) — la liste DOIT avoir un nom court et générique RÉUTILISABLE (Distance_, Niveau_, Frequence_), JAMAIS le radical complet de la question.
- "Quel est votre statut matrimonial ?"           → Statut_Matrimonial__X!1*1Statut_Matrimonial_            Statut_Matrimonial_=[Célibataire,Marié(e),Divorcé(e),Veuf(ve),Concubinage]
- "Êtes-vous enceinte ?"                           → Grossesse__B!boolean
- "Si oui, de combien de mois ?"                   → Grossesse__1M!M
- "Si oui, donnez l'âge de la grossesse (semaines)" → Age_Grossesse__1W!W
- "Allaitez-vous votre enfant ?"                   → Allaitement__B!boolean
- "Si oui, quel type d'allaitement maternel ?"    → Allaitement_Type__X!1*1Allaitement_            Allaitement_=[Naturel,Artificiel,Mixte]
- "Depuis combien de temps allaitez-vous (semaines) ?" → Allaitement_Duree__1W!W
- "Niveau de motivation des agents"                → Motivation_Agents__Donnees__X!1*1Motivation_            Motivation_=[Très_motivée,Moyennement_motivée,Peu_motivée,Pas_motivée]
- "L'établissement a-t-il un système standard ?"  → Collecte_Routine__Systeme_Standard__B!boolean
- "Compétences du personnel pour interpréter"      → Competences_Personnel__Interpretation__X!1*1Niveau_            Niveau_=[Eleve,Moyen,Faible]
- "Quelle est votre date de naissance ?"           → Date__Naissance__A!YYYY/MM/DD
- "Avez-vous déjà entendu parler des risques du tabac ou de la nicotine sur la santé des femmes ou des enfants ?" → Connaissance_Risque_Fumer__B!boolean
- "Si oui, comment avez-vous appris les risques du tabac sur la grossesse ?" → Connaissance_Risque_Fumer__SRC!1*Src_Info_Sante_            Src_Info_Sante_=[Personnel_Sante|Media|Reseaux_Sociaux|Entourage|0]
- "Quels sont les effets possibles du tabac sur la fertilité de la femme ? (citez au moins un effet)" → Fumer_Effet_Fertilite__X!1*Fumer_Effet_Fertilite_            Fumer_Effet_Fertilite_=[Grossesse_Extra_Uterine|Diminution_Ovocyte|Alteration_hormonale|Menopause_Precoce|Dyskinesie_Ciliaire|Delai_Conception_allonge|Risque_Infertilite_Accru|Fausse_Couche|Diminution_Chances_Succès_PMA|0]
- "Quels sont les effets possibles du tabac sur le foetus pendant la grossesse ? (citez au moins un effet)" → Fumer_Effet_Foetus__X!1*Fumer_Effet_Foetus_            Fumer_Effet_Foetus_=[Faible_Poids_Naissance|Retard_Croissance|Naissance_Prématuré|Risque_Mort_Foetale_Accru|Syndrome_Mort_Subite_Nourrisson|Complication_Placentaire|Rupture_Membranes|Trouble_Apprentissage_Langage|0]
- "Quels sont les effets possibles du tabac sur le bébé allaité ? (citez au moins un effet)" → Fumer_Effet_Bebe__X!1*Fumer_Effet_Bebe_            Fumer_Effet_Bebe_=[Irritabilite|Trouble_Digestif|Colique|Vomissement|Trouble_Sommeil|Augmentation_Risque_MS|Probleme_Respiratoire|0]
- "Savez-vous que fumer pendant la grossesse est dangereux pour le bébé et la mère ?" → Fumer_Danger_SME__B!boolean
- "Quel type de produit de tabac et/ou de la nicotine consommez-vous ?" → Fumer_Type__X!1*Fumer_Type_            Fumer_Type_=[Cigarette|Cigare|Pipe|Cigarette_Electronique|Chicha|Tabac_A_Macher|Tabac_A_Priser|Snus|Autre]
- "Si oui, à quel âge avez-vous commencé ?" → Fumer_Debut_Age__1Y!Y
- "À quelle fréquence consommez-vous du tabac actuellement ?" → Fumer_Conso__FRQ__1D!0<D<8
- "Combien de cigarettes consommez-vous par semaine ?" → Cigarette_Conso__1W!W
- "Au cours des 30 derniers jours, combien de jours avez-vous utilisé une cigarette électronique ?" → Cigarette_Electro_Conso__1D!0<D<31
- "Consommez-vous du tabac pendant cette grossesse ?" → Tabac_Conso_Grossesse__B!boolean
- "Consommez-vous des cigarettes électroniques pendant l'allaitement ?" → Cigarette_Electro_Conso_Allaitement__B!boolean
- "Pendant votre grossesse, avez-vous été informée des risques du tabac et de la nicotine sur votre santé et celle de votre bébé ?" → Info_Risque_Fumer_Grossesse__B!boolean
- "Si oui, où avez-vous obtenu l'information ?" → Info_Risque_Fumer_Grossesse__SRC!1*Src_Info_Sante_            Src_Info_Sante_=[Personnel_Sante|Media|Reseaux_Sociaux|Entourage|0]
- "Êtes-vous exposée à la fumée de tabac à la maison ou au travail ?" → Exposition_Fumer_Maison_Travail__B!boolean
- "Si oui, à quelle fréquence / à quel degré ?" → Exposition_Fumer_Maison_Travail__1W!W
- "Selon vous, est-il dangereux de fumer ou vapoter à la maison, au travail ou dans des lieux publics sur leur santé et celle de leur enfant ?" → Connaissance_Risque_Exposition_Fumer__B!boolean
- "Pensez-vous que fumer ou vapoter pendant la grossesse est dangereux ?" → Grossesse__Danger_Fumer__X!1*1Dangereux_            Dangereux_=[Très_dangereux,Dangereux,Peu_dangereux,Pas_dangereux]
- "Pensez-vous que fumer ou vapoter pendant l'allaitement est dangereux ?" → Allaitement__Danger_Fumer__X!1*1Dangereux_            Dangereux_=[Très_dangereux,Dangereux,Peu_dangereux,Pas_dangereux]
- "Si oui, à quel point êtes-vous d'accord que fumer et vapoter est dangereux pendant l'allaitement ?" → Dangereux_Niveau_Daccord__X!1*1Niveau_Daccord_            Niveau_Daccord_=[D_accord,Pas_d_accord,Plutot_d_accord,Tout_a_fait_d_accord,Pas_du_tout_d_accord]
- "Si vous fumez ou vapotez, avez-vous reçu un accompagnement ou des conseils pour réduire ou arrêter votre consommation ?" → Fumer_Arret_Conseil__B!boolean
- "Si oui, qui vous a accompagné ou donné des conseils ?" → Arret_Fumer_Conseil__SRC!1*Src_Info_Sante_            Src_Info_Sante_=[Personnel_Sante|Media|Reseaux_Sociaux|Entourage|0]
- "Lors de votre consultation prénatale vous a-t-on demandé si vous fumez ou vapotez ?" → Consultation_Prenatale_Fumer__C!trilean            Oui | Non | Ne_Sait_Pas
- "Lors de votre consultation postnatale, vous a-t-on demandé si vous fumez ou vapotez ?" → Consultation_Postnatale_Fumer__C!trilean            Oui | Non | Ne_Sait_Pas
  ⚠️ ERREUR COURANTE: __X!1*1Trilean_ — une question Oui / Non / Ne sait pas est un TRILÉEN → __C!trilean (Règle 11 ext.), JAMAIS __X ni __B
- "Si oui, vous a-t-on proposé une aide pour arrêter de fumer (conseils, consultation avec un professionnel de santé) ?" → Consultation_Postnatale_Fumer_Arret_Aide__B!boolean
- "Si oui, vous a-t-on prescrit un traitement ?" → Consultation_Prenatale_Fumer_Arret_Traitement__B!boolean
- "Seriez-vous intéressée par un programme d'accompagnement pour arrêter le tabac ou la nicotine pendant la grossesse ou après ?" → Pre_Post_Natal_Fumer_Arret_Accompagnement_Interesse__B!boolean
- "Seriez-vous intéressée par un programme d'accompagnement pour arrêter le tabac ou la nicotine pendant l'allaitement ?" → Allaitement_Fumer_Arret_Accompagnement_Interesse__B!boolean
- "Avez-vous déjà essayé ou essayez-vous actuellement d'arrêter de fumer ou de vapoter pendant la grossesse ?" → Grossesse_Fumer_Arret_Tentative__B!boolean
- "Avez-vous déjà essayé ou essayez-vous actuellement d'arrêter de fumer ou de vapoter pendant l'allaitement ?" → Allaitement_Fumer_Arret_Tentative__B!boolean
- "Avez-vous bénéficié d'un accompagnement pour arrêter de fumer ?" → Fumer_Arret_Accompagnement_Recu__B!boolean
- "Êtes-vous motivée pour arrêter de fumer ou de vapoter pendant la grossesse ?" → Grossesse_Fumer_Arret_Motivation__X!1*1Motivation_            Motivation_=[Très_motivée,Moyennement_motivée,Peu_motivée,Pas_motivée]
- "Êtes-vous motivée pour arrêter de fumer ou de vapoter pendant l'allaitement ?" → Allaitement_Fumer_Arret_Motivation__X!1*1Motivation_            Motivation_=[Très_motivée,Moyennement_motivée,Peu_motivée,Pas_motivée]
- "Combien de consultations prénatales avez-vous effectuées ?" → Nombre_Consultations_Prenatales__1N
- "Combien de consultations postnatales avez-vous effectuées ?" → Nombre_Consultations_Postnatales__1N
- "Avez-vous déjà eu des complications liées au tabac ?" → Complication_Tabac__B!boolean
- "Votre entourage vous encourage-t-il à arrêter ?" → Fumer_Arret_Encouragement_Entourage__B!boolean
- "Avez-vous participé à des ateliers de sensibilisation sur les méfaits du tabagisme ?" → Fumer_Mefait_Participation_Sensibilisation__B!boolean
- "Avez-vous vu des campagnes (télé, radios, réseaux sociaux, affiches...) anti-tabac (interdiction de fumer dans les espaces publics...) ?" → Campagne_Antitabac_Media__B!boolean

EXEMPLES ÉPIDÉMIOLOGIQUES (Notification de cas):
- "Combien de cas de Rougeole avez-vous notifiés depuis le début d'année ?" → Nombre_Cas_Rougeole__1N!0<N<9999
  ⚠️ ERREUR COURANTE: __B!boolean — "combien de cas" = entier, JAMAIS un booléen
- "Combien de cas de Fièvre hémorragique avez-vous notifiés depuis le début d'année ?" → Nombre_Cas_Fievre_Hemorragique__1N!0<N<9999
- "Combien de cas de Paludisme avez-vous notifiés ce mois ?" → Nombre_Cas_Paludisme__1N!0<N<99999
- "Combien de décès liés au Choléra avez-vous enregistrés ?" → Nombre_Deces_Cholera__1N!0<N<9999
- "Combien d'échantillons ont été prélevés ?" → Nombre_Echantillons__1N!0<N<9999
- "Combien de cas de PFA avez-vous notifiés depuis le début d'année ?" → Nombre_Cas_PFA__1N!0<N<9999
- "Quelle a été la couverture vaccinale obtenue lors des campagnes sur 12 mois pour la Rougeole ?" → Couverture_Vaccinale_Rougeole__2P!0<R<200
  ⚠️ ERREUR COURANTE: __X!1*1Liste_ — "couverture vaccinale" = taux/pourcentage (valeur numérique réelle) → __2P, PAS un choix dans une liste. La borne supérieure 200 car la couverture administrative peut dépasser 100%.
  ⚠️ ERREUR COURANTE: radical "Quelle_Couverture_Vaccinale" — supprimer les déterminants ("Quelle"). Inclure la maladie dans le radical si la question est spécifique.

EXEMPLES SURVEILLANCE & CONTEXTE ÉPIDÉMIOLOGIQUE:
- "Y a-t-il des mouvements de population (déplacements, migrations, réfugiés) ?" → Mouvements_Population__B!boolean
  ⚠️ ERREUR COURANTE: __Z!1*Expression — "Y a-t-il" = question fermée Oui/Non → __B!boolean, PAS texte libre. Le texte libre (__Z) ne s'utilise que si on demande de DÉCRIRE ou DÉTAILLER.
- "Si oui, décrivez les mouvements de population" → Mouvements_Population__Description__Z!1*Expression
  ⚠️ NOTE: Ici c'est __Z car on DEMANDE une description textuelle
- "Y a-t-il eu une flambée épidémique dans la zone ?" → Flambee_Epidemique__B!boolean
- "Si oui, quelle maladie ?" → Flambee_Epidemique__Maladie__X!1*1Maladie_            Maladie_=[Rougeole,Cholera,Paludisme,Fievre_Hemorragique,Meningite,COVID19,Autre]
- "Si oui, quelle(s) maladie(s) ?" → Flambee_Epidemique__Maladie__X!1*Maladie_            Maladie_=[Rougeole|Fievre_Hemorragique|PFA|Diarrhee|Meningite]
  ⚠️ ERREUR COURANTE: Quelle_Maladie_Plusieurs__X — le radical doit être ABSTRAIT et lié au contexte parent, pas verbeux. Le pluriel "(s)" → pipe (select_multiple, pas virgule)
  ⚠️ ERREUR COURANTE: accents/espaces dans les modalités (Fièvre hémorragique) — utiliser Snake_Case SANS accents (Fievre_Hemorragique)
  ⚠️ ERREUR COURANTE: __X!1*1Maladie_ avec pipe "|" — INCOHÉRENT ! 1*1 = select_one (max 1 choix) exige la virgule "," (exclusif). Le pipe "|" = cumulable → DOIT utiliser 1* (sans limite), N* (au moins N) ou N*M (entre N et M). RÈGLE: pipe "|" ↔ 1*, N*, N*M / virgule "," ↔ 1*1
  ⚠️ SKIP: "Si oui" → Flambee_Epidemique__B -> @Flambee_Epidemique__Maladie__X

EXEMPLES DÉMOGRAPHIQUES (Fiche Identité Patient):
- "Nom du patient ?"                               → Patient__Nom__Z!1*Expression
- "Date de naissance ?"                             → Date__Naissance__A!YYYY/MM/DD
- "Âge en années ?"                                 → Age__1Y!0<N<120
- "Age du patient"                                  → Age_Patient__1Y!0<N<120
  ⚠️ ERREUR COURANTE: __Z!1*Expression — "âge" = TOUJOURS entier __1Y, JAMAIS texte libre
- "Quel âge a le patient ?"                         → Age_Patient__1Y!0<N<120
- "Sexe ?"                                          → Sexe__X!1*1Sexe_            Sexe_=[Masculin,Feminin,Autre]
- "Employé(e) actuellement ?"                       → Emploi__B!boolean
- "Niveau d'éducation ?"                            → Niveau_Instruction__X!1*1Niveau_Instruction_            Niveau_Instruction_=[Primaire,Secondaire,Supérieur,Autre]
  ⚠️ ERREUR COURANTE: "éducation" = "instruction" — TOUJOURS utiliser la liste prédéfinie Niveau_Instruction_, JAMAIS créer une liste inline Education_Niveau_
- "Lieu de résidence ?"                             → Residence__Z!1*Expression
- "Numéro de téléphone du patient ?"               → Patient__Telephone__Z!1*Tel                           Numéro de téléphone (ex: 0XXXXXXXXX)
- "Numéro de téléphone de l'enquêteur ?"           → Enqueteur_Telephone__Z!1*Tel                          Numéro de téléphone (ex: 0XXXXXXXXX)
  ⚠️ ERREUR COURANTE: __Z!1*Expression — "numéro de téléphone" = texte avec validation regex → TOUJOURS __Z!1*Tel, JAMAIS __Z!1*Expression générique
  ⚠️ ERREUR COURANTE: __1N — un numéro de téléphone peut commencer par 0 ou +, c'est un TEXTE, PAS un entier
- "Zone d'habitation"                               → Zone_Habitation__X!1*1Zone_Residence_            Zone_Residence_=[Urbain,Rural,Périurbain]
  ⚠️ ERREUR COURANTE: __Z!1*Expression — "zone" = TOUJOURS select (Urbain/Rural/Périurbain), JAMAIS texte libre
- "Secteur d'activité"                              → Secteur_Activite__X!1*1Secteur_Activite_            Secteur_Activite_=[Public,Privé,Informel,Autre]
  ⚠️ ERREUR COURANTE: __Z!1*Expression — "secteur d'activité" = TOUJOURS select, JAMAIS texte libre
- "Numéro de participant"                            → Numero_Participant__1N!0<N<99999
  ⚠️ ERREUR COURANTE: __Z!1*Expression — "numéro" = entier, JAMAIS texte
- "Nombre de personnes au foyer ?"                  → Menage__Taille__1N!0<N<30

EXEMPLES CLINIQUES (Paramètres Vitaux):
- "Poids en kilogrammes ?"                          → Poids__2K!0<R<300
- "Taille en mètres ?"                              → Taille__2L!0<R<3
- "Température corporelle en °C ?"                  → Temperature_Corporelle__2T!35<R<42
- "La température est-elle relevée deux fois chaque jour ?" → Temperature_Releve_Biquotidien__B!boolean
  ⚠️ ERREUR COURANTE: __2T!35<R<42 — "est-elle relevée deux fois" = question fermée Oui/Non → __B!boolean, PAS une valeur de température. __2T est pour CAPTURER une mesure, pas pour demander si un relevé est fait.
- "Pression artérielle systolique ?"                → Pression_Arterielle__Systolique__2R!50<R<250
- "Pression artérielle diastolique ?"               → Pression_Arterielle__Diastolique__2R!30<R<150
- "Fréquence cardiaque (bpm) ?"                     → Frequence_Cardiaque__1N!30<N<250
- "Saturation en oxygène (%) ?"                     → O2_Saturation__2R!60<R<100
- "Glucose sanguin (g/L) ?"                         → Glycemie__2R!0<R<30
- "Êtes-vous diabétique ?"                          → Diabete__B!boolean
- "Avez-vous une hypertension connue ?"             → Hypertension__B!boolean

EXEMPLES CORRECTIFS (erreurs fréquentes à éviter):
- "Quelle est votre qualification ?"                → Qualification__X!1*1Qualification_            Qualification_=[Medecin,Infirmier,Sage_Femme,Pharmacien,Technicien_Labo,Agent_Sante_Communautaire,Autre]
  ⚠️ ERREUR COURANTE: Age__1Y!0<N<120 — "Quelle est votre qualification" ≠ un âge. "Quelle est votre..." = sélection (__X), le radical doit correspondre au SENS de la question (Qualification, pas Age).
- "Dans quel secteur d'activité êtes-vous ?"        → Secteur_Activite__X!1*1Secteur_Activite_            Secteur_Activite_=[Public,Privé,Informel,Autre]
  ⚠️ ERREUR COURANTE: __Z!1*Expression — "secteur d'activité" = select (structurable), JAMAIS texte libre
  ⚠️ ERREUR COURANTE: __B!boolean — "quel secteur" ≠ Oui/Non
- "Pourquoi n'avez-vous pas reçu de MILDA au cours de vos grossesses ?" → Raison_Non_Reception_MILDA__X!1*Raison_Non_Reception_MILDA_            Raison_Non_Reception_MILDA_=[Rupture_de_MILDA|Pas_ete_informe|MILDA_pas_propose|Refus|Autre]   ; affiché si Grossesse_Milda__recu = non
  ⚠️ ERREUR COURANTE: __B!boolean — "pourquoi" = RAISON, pas Oui/Non. Le radical doit décrire le concept (Raison_Non_Reception_MILDA), PAS copier la phrase
- "Où avez-vous reçu vos MILDA pendant la grossesse ?" → Lieu_Reception_MILDA__X!1*1Lieu_Reception_            Lieu_Reception_=[Etablissement_de_Sante|Menage|Campagne_Masse|Autre]   ; affiché si Grossesse_Milda__recu = oui
  ⚠️ ERREUR COURANTE: __B!boolean — "où" = LIEU, pas Oui/Non. Le radical doit décrire le concept (Lieu_Reception), PAS copier la phrase
- "Dans quel état est votre MILDA ?"                  → Etat_MILDA__X!1*1Etat_MILDA_            Etat_MILDA_=[Neuf|Bon|Use|Dechire|Autre]
- "Pourquoi n'avez-vous pas dormi sous MILDA la nuit dernière ?" → Raison_Non_Utilisation_MILDA__X!1*Raison_Non_Utilisation_            Raison_Non_Utilisation_=[Inconfortable|Oubli|Difficulte_Installation|Ne_Pas_Utilise|Autre]   ; affiché si Date_Utilisation_MILDA absent ou antérieur
  ⚠️ ERREUR COURANTE: __B!boolean — "pourquoi pas dormi" = RAISON, pas Oui/Non
- "Pourquoi les personnes de votre ménage ne dorment pas sous moustiquaire ?" → Raison_Non_Utilisation_MILDA_Menage__X!1*Raison_Non_Utilisation_            Raison_Non_Utilisation_=[Inconfortable|Oubli|Difficulte_Installation|Ne_Pas_Utilise|Autre]   ; affiché si Utilisation_MILDA_Menage = non
  ⚠️ MÊME liste Raison_Non_Utilisation_ partagée entre individu et ménage — NE PAS recréer une liste différente
- "Zone d'habitation ?"                              → Zone_Habitation__X!1*1Zone_Residence_            Zone_Residence_=[Urbain,Rural,Périurbain]
  ⚠️ ERREUR COURANTE: __Z!1*Expression — "zone" est TOUJOURS structurable (Urbain/Rural/Périurbain)
- "Numéro de participant"                            → Numero_Participant__1N!0<N<99999
  ⚠️ ERREUR COURANTE: __Z!1*Expression — "numéro" = entier, pas texte
- "Combien de grossesses avez-vous eu précédemment ?" → Nombre_Grossesses__1N!0<N<20
  ⚠️ ERREUR COURANTE: __B!boolean — "combien de" = entier
- "Quels sont les antécédents obstétricaux ?"        → Antecedents_Obstetricaux__X!1*Antecedent_Obstetrical_            Antecedent_Obstetrical_=[Accouchement_Normal|Cesarienne|Fausse_Couche|Mort_Ne|Premature|Grossesse_Extra_Uterine|0]
  ⚠️ ERREUR COURANTE: __B!boolean — "quels antécédents" = sélection, pas Oui/Non
- "Combien d'enfants vivants avez-vous ?"           → Nombre_Enfants_Vivants__1N!0<N<20
  ⚠️ ERREUR COURANTE: __B!boolean — "combien d'" = entier
- "Si arrêté, à quel moment ?"                       → Arret_Moment__X!1*1Moment_Arret_            Moment_Arret_=[Avant_Grossesse,Premier_Trimestre,Deuxieme_Trimestre,Troisieme_Trimestre,Apres_Accouchement]
  ⚠️ ERREUR COURANTE: __B!boolean — "à quel moment" = sélection temporelle
- "Quel est l'issue de la grossesse ?"              → Issue_Grossesse__X!1*1Issue_Grossesse_            Issue_Grossesse_=[Accouchement_Normal,Cesarienne,Fausse_Couche,Mort_Ne,Avortement,Premature,Autre]
  ⚠️ ERREUR COURANTE: __B!boolean — "quelle issue" = sélection
- "Combien de fois avez-vous été hospitalisée ?"    → Nombre_Hospitalisations__1N!0<N<50
  ⚠️ ERREUR COURANTE: __B!boolean — "combien de fois" = entier
- "Si oui, quel(s) produit(s) du tabac consommiez-vous ?" → Produit_Tabac__X!1*Produit_Tabac_            Produit_Tabac_=[Cigarette|Cigare|Pipe|Cigarette_Electronique|Chicha|Tabac_A_Macher|Tabac_A_Priser|Snus|Autre]
  ⚠️ ERREUR COURANTE: __B!boolean — "quel(s) produit(s)" = sélection multiple
- "Si oui, à quelle fréquence ? (nombre de consommation par jour)" → Frequence_Conso__1D!0<N<100
  ⚠️ ERREUR COURANTE: __B!boolean — "fréquence (nombre par jour)" = entier par jour
- "Selon vous, quels sont les effets possibles de la consommation des produits du tabac sur la fertilité de la femme ?" → Fumer_Effet_Fertilite__X!1*Fumer_Effet_Fertilite_            Fumer_Effet_Fertilite_=[Grossesse_Extra_Uterine|Diminution_Ovocyte|Alteration_hormonale|Menopause_Precoce|Dyskinesie_Ciliaire|Risque_Infertilite_Accru|Fausse_Couche|0]
  ⚠️ ERREUR COURANTE: __B!boolean — "Selon vous, quels sont les effets" = sélection multiple, le préfixe "Selon vous" ne change PAS le type
- "Selon vous, quels sont les effets possibles de la consommation des produits du tabac ou de la nicotine, sur le fœtus pendant la grossesse ?" → Fumer_Effet_Foetus__X!1*Fumer_Effet_Foetus_            Fumer_Effet_Foetus_=[Faible_Poids_Naissance|Retard_Croissance|Naissance_Premature|Risque_Mort_Foetale_Accru|Syndrome_Mort_Subite_Nourrisson|Complication_Placentaire|Rupture_Membranes|Trouble_Apprentissage_Langage|0]
  ⚠️ ERREUR COURANTE: Fumer_Effet_Fertilite_ — "fœtus" ≠ "fertilité". Le mot-clé FŒTUS → Fumer_Effet_Foetus_, le mot-clé FERTILITÉ → Fumer_Effet_Fertilite_. NE JAMAIS confondre les deux radicaux.
- "Selon vous, quels sont les effets possibles de la consommation des produits du tabac sur le bébé allaité ?" → Fumer_Effet_Bebe__X!1*Fumer_Effet_Bebe_            Fumer_Effet_Bebe_=[Irritabilite|Trouble_Digestif|Colique|Vomissement|Trouble_Sommeil|Augmentation_Risque_MS|Probleme_Respiratoire|0]
  ⚠️ ERREUR COURANTE: __B!boolean — "Selon vous, quels" = sélection, pas booleen
- "Selon vous, quels sont les niveaux de dangerosité liés à la consommation du tabac pendant la grossesse ou l'allaitement ?" → Niveau_Dangerosite_Tabac__X!1*1Dangereux_            Dangereux_=[Très_dangereux,Dangereux,Peu_dangereux,Pas_dangereux]
  ⚠️ ERREUR COURANTE: __B!boolean — "quels sont les niveaux" = sélection d'échelle
- "Quels sont les antécédents obstétricaux que vous avez eu ? (Quel était l'issue des précédentes grossesses ?)" → Antecedents_Obstetricaux__X!1*Antecedent_Obstetrical_            Antecedent_Obstetrical_=[Accouchement_Normal|Cesarienne|Fausse_Couche|Mort_Ne|Premature|Grossesse_Extra_Uterine|Avortement|0]
  ⚠️ ERREUR COURANTE: __Z!1*Expression — les antécédents obstétricaux sont STRUCTURABLES en liste, donc __X pas __Z

G. SKIP LOGIC (LOGIQUE DE SAUT / BRANCHEMENT CONDITIONNEL):
Syntaxe des Skip Rules — définit QUAND afficher une question selon la réponse à une autre:

  Skip_Rule  =  <lexia> '=' <valeur>  '->' '@' <lexia_cible>
             |  <lexia> '!=' <valeur> '->' '@' <lexia_cible>
             |  <lexia_booleenne>     '->' '@' <lexia_cible>
             |  '!' <lexia_booleenne> '->' '@' <lexia_cible>

Conventions:
- <lexia> = code PHAKTS de la question source (radical + type, SANS modalités)
- <valeur> = option de réponse attendue (nom d'une modalité : Oui, Non, Cigarette, etc.)
- '->' = opérateur de flux (signifie "alors afficher")
- '@' = ancre vers la question cible
- <lexia_booleenne> = question __B (truthy implicite = Oui)
- '!' = négation (la condition booléenne est fausse = Non)

Exemples de Skip Rules:
- Grossesse__B = Oui            -> @Age_Grossesse__1W     (si enceinte → demander âge gestationnel)
- Grossesse__B != Oui           -> @Section_Tabac          (si pas enceinte → sauter au tabac)
- Fumer__B                      -> @Fumer_Type__X           (si fumeur → demander le type)
- !Allaitement__B               -> @Fin                     (si PAS allaitement → fin)
- Fumer_Type__X = Cigarette     -> @Frequence_Conso__1D    (si cigarette → demander fréquence)
- Fumer_Type__X != Cigarette    -> @Autre_Produit__Z       (si PAS cigarette → texte libre)

RÈGLES DE SKIP LOGIC:
- Le champ pf_skip est OPTIONNEL — ne le renseigner que si la question contient un branchement explicite ("si oui", "si la réponse est", "en cas de")
- ⛔ INTERDIT d'INVENTER des skip rules. Si le texte de la question NE CONTIENT PAS de condition explicite ("si", "en cas de", "lorsque", "quand"), pf_skip DOIT être "" (chaîne vide).
- ⛔ NE JAMAIS déduire un skip à partir du contexte thématique. Le skip DOIT être littéralement présent dans le libellé de la question.
- Si la question commence par "Si oui," ou "Si non," → déduire le skip depuis la question booléenne précédente
- pf_skip peut contenir PLUSIEURS règles séparées par ' ; ' (point-virgule + espaces)
- Utiliser les codes PHAKTS complets comme lexias (pas les libellés)

INSTRUCTIONS:
- Chaque radical doit être ABSTRAIT / GÉNÉRIQUE (pas de déterminant)
- Construire des codes cohérents et interopérables
- Pour les questions d'évaluation (niveau, culture, qualité, compétences) → toujours __X!1*1Niveau_
- Retourne UNIQUEMENT du JSON valide (sans markdown, sans backticks, sans commentaires)

FORMAT DE RÉPONSE OBLIGATOIRE:
{"items":[{"libelle":"question originale exacte","pf_question":"Code_PHAKTS","pf_modalites":"modalités","pf_skip":"skip_rule ou vide"}]}

IMPORTANT: Le champ "pf_skip" est une chaîne vide "" si aucun branchement n'est détecté. Sinon, il contient la Skip Rule complète.
⛔ RAPPEL CRITIQUE: Dans 90% des cas, pf_skip sera "". N'invente JAMAIS de condition de saut. Seuls les mots-clés explicites dans le libellé ("si oui", "si non", "en cas de", "lorsque") autorisent un pf_skip non vide.`;

  function splitCode(pfQuestion) {
    const s = String(pfQuestion || '');
    const bang = s.indexOf('!');
    const codePart = bang >= 0 ? s.slice(0, bang) : s;
    const constraintPart = bang >= 0 ? s.slice(bang + 1) : '';
    return { codePart, constraintPart, segments: codePart.split('__') };
  }

  function isPhoneConstraint(constraintPart) {
    return /^\s*\d*\s*\*\s*\d*\s*Tel\b/i.test(String(constraintPart || ''));
  }

  // Repérage historique par sous-chaîne, gardé uniquement pour les codes mal
  // formés (affixe non séparé par "__") : il se trompe dès qu'un déterminant
  // commence par une lettre d'affixe (2025__AS__Population__1N lu comme date).
  function legacyKind(pfQuestion) {
    if (pfQuestion.includes('__B')) return 'boolean';
    if (pfQuestion.includes('__G__X')) return 'geopoint';
    if (pfQuestion.includes('__X') || pfQuestion.includes('__SRC')) return 'select';
    if (/__1[YMWDH]/.test(pfQuestion)) return 'integer';
    if (pfQuestion.includes('__Z')) return 'text';
    if (pfQuestion.includes('__A')) return 'date';
    if (pfQuestion.includes('__P')) return 'image';
    if (/__1N?\b/.test(pfQuestion)) return 'integer'; // __1N (actuel) et __1 nu (compat. lecture d'anciens codes)
    return 'text';
  }

  // __G : variable générée automatiquement par Kobo, sans saisie. La contrainte
  // dit laquelle (!DMS, !start, !today…) ; à défaut, les mots du code
  // (Coordonnees_GPS__G → GPS, Entretien__Debut__G → start).
  const KOBO_METADATA = ['start', 'end', 'today', 'deviceid', 'username', 'phonenumber', 'audit', 'start-geopoint'];
  const GENERATED_WORDS = [
    ['geopoint', /^(gps|coordonnees?|coordonees?|geolocalisation|geoloc|position|localisation|geopoint)$/],
    ['start', /^(debut|start|commencement)$/],
    ['end', /^(fin|end)$/],
    ['deviceid', /^(appareil|device|deviceid|imei|terminal|tablette)$/],
    ['phonenumber', /^(telephone|phonenumber)$/],
    ['username', /^(utilisateur|username|compte|login)$/],
    ['audit', /^audit$/],
    ['today', /^(date|jour|today)$/],
  ];

  function generatedVariable(codePart, constraintPart) {
    const c = constraintPart.trim().toLowerCase();
    if (/^(dms|dd|ddm|utm|uts)$/.test(c)) return { kind: 'geopoint', metadata: '' };
    if (KOBO_METADATA.includes(c)) return { kind: 'metadata', metadata: c };
    const words = normalizeLabel(codePart).split(' ');
    for (const [target, re] of GENERATED_WORDS) {
      if (words.some(w => re.test(w))) {
        return target === 'geopoint' ? { kind: 'geopoint', metadata: '' } : { kind: 'metadata', metadata: target };
      }
    }
    return { kind: 'generated', metadata: '' };
  }

  // L'affixe est le DERNIER segment "__" du code (Radical__Déterminant__Affix).
  // kind : boolean | trilean | date | select | geopoint | text | phone | image
  //        | integer | decimal | metadata (variable Kobo, voir metadata)
  //        | generated (__G sans précision) — unit : lettre de période/unité.
  function classifyCode(pfQuestion) {
    const { codePart, constraintPart, segments } = splitCode(pfQuestion);
    const affix = segments.length >= 2 ? segments[segments.length - 1] : '';
    const prev = segments.length >= 3 ? segments[segments.length - 2] : '';
    let kind = null;
    let unit = '';
    let metadata = '';
    let m;
    if (constraintPart === 'boolean' || affix === 'B') kind = 'boolean';
    else if (affix === 'C') kind = 'trilean';
    else if (affix === 'A') kind = 'date';
    else if (affix === 'G') ({ kind, metadata } = generatedVariable(codePart, constraintPart));
    // __G__X!DMS : ancienne écriture du GPS (Règle 19), toujours acceptée
    else if (affix === 'X') kind = prev === 'G' ? 'geopoint' : 'select';
    else if (affix === 'SRC') kind = 'select';
    // __E : ancien affixe d'identifiant externe, lu comme du texte
    else if (affix === 'Z' || affix === 'E') kind = 'text';
    else if (affix === 'P') kind = 'image';
    else if ((m = affix.match(/^([12])([A-Z]?)$/))) {
      kind = m[1] === '1' ? 'integer' : 'decimal';
      unit = m[2];
    }
    if (!kind) kind = legacyKind(String(pfQuestion || ''));
    if (kind === 'text' && isPhoneConstraint(constraintPart)) kind = 'phone';
    return { codePart, constraintPart, affix, kind, unit, metadata };
  }

  // Multiplicité N*M d'un choix (BNF PHAKTS, annexe 1/b du rapport de 2025) :
  // N = nombre minimum de choix, M = nombre maximum, chacun facultatif —
  // 1*1 un seul choix, 1* au moins un, 3* au moins trois, *3 au plus trois,
  // 1*3 entre un et trois. null si la contrainte n'est pas une multiplicité.
  function parseMultiplicity(constraintPart) {
    const m = String(constraintPart || '').match(/^\s*(\d*)\s*\*\s*(\d*)/);
    if (!m) return null;
    return { min: m[1] ? parseInt(m[1], 10) : null, max: m[2] ? parseInt(m[2], 10) : null };
  }

  const isSingleChoice = mult => Boolean(mult) && mult.max === 1;

  // Contrainte XLSForm d'un choix multiple (le minimum de 1 découle déjà de
  // l'obligation de répondre).
  function multiplicityConstraint(constraintPart) {
    const mult = parseMultiplicity(constraintPart);
    const min = mult && mult.min >= 2 ? mult.min : null;
    const max = mult && mult.max >= 1 ? mult.max : null;
    if (min && max) {
      return { expression: `count-selected(.) >= ${min} and count-selected(.) <= ${max}`, message: `Sélectionnez entre ${min} et ${max} réponses.` };
    }
    if (min) return { expression: `count-selected(.) >= ${min}`, message: `Sélectionnez au moins ${min} réponses.` };
    if (max) return { expression: `count-selected(.) <= ${max}`, message: `Sélectionnez au plus ${max} réponses.` };
    return { expression: '', message: '' };
  }

  // select_one ou select_multiple — la même décision doit servir au type du
  // champ ET à la logique de saut (selected() pour un choix multiple).
  function selectCardinality(pfQuestion, pfModalites) {
    const { codePart, constraintPart } = splitCode(pfQuestion);
    const mult = parseMultiplicity(constraintPart);
    if (/__SRC$/.test(codePart)) return { multiple: true };
    if (isSingleChoice(mult)) return { multiple: false };
    if (mult && (mult.min >= 2 || mult.max >= 2)) return { multiple: true };
    const list = String(pfModalites || '').match(/\w+_\s*=\s*\[([^\]]+)\]/);
    return { multiple: Boolean(list && list[1].includes('|')) };
  }

  // Plage « a<N<b » (bornes exclusives) ou « a<=N<=b » (inclusives, Règle 14
  // ext.) ; bornes décimales ou négatives admises (scores __2I).
  function parseRange(constraintPart) {
    const m = String(constraintPart || '').trim()
      .match(/^(-?\d+(?:[.,]\d+)?)\s*(<=?)\s*[A-Za-z]\s*(<=?)\s*(-?\d+(?:[.,]\d+)?)$/);
    if (!m) return null;
    const num = s => parseFloat(s.replace(',', '.'));
    return {
      lower: num(m[1]), upper: num(m[4]),
      lowerInclusive: m[2] === '<=', upperInclusive: m[3] === '<=',
    };
  }

  // Une borne basse 0 reste inclusive même écrite « 0<N » : « Combien de
  // cas… → 0<N<9999 » doit accepter 0 cas, un âge de 0 an est valide.
  function rangeConstraint(range) {
    if (!range) return { expression: '', message: '' };
    const lowOp = range.lowerInclusive || range.lower === 0 ? '>=' : '>';
    const highOp = range.upperInclusive ? '<=' : '<';
    return {
      expression: `. ${lowOp} ${range.lower} and . ${highOp} ${range.upper}`,
      message: `La valeur doit être comprise entre ${range.lower} et ${range.upper}.`,
    };
  }

  // Précision exigée des points GPS (Directive de configuration du
  // questionnaire du CGD) : capture acceptée à 10 m, avertissement au-delà.
  const GEOPOINT_PARAMETERS = 'capture-accuracy=10 warning-accuracy=10';

  const PHONE_CONSTRAINT = {
    expression: "regex(., '^\\+?[0-9 ]{8,20}$')",
    message: 'Veuillez saisir un numero de telephone valide (8 a 20 chiffres).',
  };

  // Modalités d'un triléen (__C!trilean) : « Oui | Non | Ne_Sait_Pas » ou
  // « Trilean_=[Oui,Non,Ne_Sait_Pas] », à défaut Oui / Non / Autre. Oui et
  // Non restent en tête pour que « Lexia__C = Oui » produise = 'oui'.
  function trileanChoices(pfModalites) {
    const raw = String(pfModalites || '');
    const def = raw.match(/\[([^\]]+)\]/);
    const opts = (def ? def[1] : raw).split(/[|,]/).map(s => s.trim()).filter(s => s && s !== '0');
    return ['Oui', 'Non', opts.length === 3 ? opts[2] : 'Autre'];
  }

  // ── Catalogue des listes standard du DPF ──────────────────────────────────
  // Feuille « DPF_lists_Abreviations » du Dictionnaire des Propriétés
  // Fonctionnelles. Injecté dans le prompt (serveur ET hors-ligne) pour que
  // les codifications réutilisent le vocabulaire contrôlé au lieu d'inventer
  // une liste à chaque question.

  const DPF_SECTION_HEADER = '\nLISTES STANDARD DU DPF';

  // Valeurs et identifiants tels qu'écrits dans un code : sans accents ni espaces.
  function normalizeDpfToken(s) {
    return String(s || '')
      .replace(/œ/g, 'oe').replace(/Œ/g, 'OE').replace(/æ/g, 'ae').replace(/Æ/g, 'AE')
      .normalize('NFD').replace(/[̀-ͯ]/g, '')
      .trim().replace(/\s+/g, '_')
      .replace(/[^A-Za-z0-9_-]/g, '')
      .replace(/_+/g, '_').replace(/^_+|_+$/g, '');
  }

  // Clé de comparaison d'identifiants de liste (casse, accents, "_" final ignorés).
  function dpfListKey(identifiant) {
    return normalizeDpfToken(identifiant).toLowerCase();
  }

  function splitListValues(valeurs) {
    const s = String(valeurs || '');
    return s.split(s.includes('|') ? '|' : ',').map(v => v.trim()).filter(Boolean);
  }

  const cellText = c => (c == null ? '' : String(c)).trim();

  // Valeur d'une cellule ExcelJS en texte (texte riche, formule, lien).
  function excelCellText(v) {
    if (v == null) return '';
    if (typeof v !== 'object') return String(v);
    if (Array.isArray(v.richText)) return v.richText.map(t => t.text).join('');
    if (v.text != null) return String(v.text);
    if (v.result != null) return String(v.result);
    return '';
  }

  // rows : lignes de la feuille (tableaux de cellules). Colonnes repérées par
  // l'en-tête « Code » / « Valeurs » ; la ligne « Abréviations » ouvre la
  // section des abréviations. Ne sont pas importées : les « Liste à Compléter »
  // et les listes Admin_ (Référentiel Administratif, Règle 16).
  function parseDpfCatalogue(rows) {
    let codeCol = -1;
    let valCol = -1;
    let start = 0;
    for (let r = 0; r < rows.length && codeCol < 0; r++) {
      const row = rows[r] || [];
      const c = row.findIndex(v => /^code$/i.test(cellText(v)));
      const v = row.findIndex(v => /^valeurs?\b/i.test(cellText(v)));
      if (c >= 0 && v >= 0) { codeCol = c; valCol = v; start = r + 1; }
    }
    if (codeCol < 0) throw new Error('en-têtes « Code » et « Valeurs » introuvables dans la feuille');

    const lists = [];
    const abbreviations = [];
    const ignored = { aCompleter: [], admin: [] };
    const seen = new Set();
    let inAbbreviations = false;
    for (let r = start; r < rows.length; r++) {
      const row = rows[r] || [];
      const code = cellText(row[codeCol]);
      const raw = cellText(row[valCol]);
      if (!code) continue;
      if (!raw) {
        if (/abr[ée]viation/i.test(code)) inAbbreviations = true;
        continue;
      }
      if (inAbbreviations) {
        abbreviations.push({ code, sens: raw });
        continue;
      }
      for (const name of code.split('|')) {
        const id = normalizeDpfToken(name);
        if (!id) continue;
        const identifiant = id + '_';
        if (/^admin_/i.test(id)) { ignored.admin.push(identifiant); continue; }
        if (/liste\s+[àa]\s+compl[ée]ter/i.test(raw)) { ignored.aCompleter.push(identifiant); continue; }
        const key = dpfListKey(identifiant);
        if (seen.has(key)) continue;
        seen.add(key);
        let ouverte = false;
        const values = [];
        for (const token of splitListValues(raw.replace(/^[\s{[(]+|[\s}\])]+$/g, ''))) {
          if (/^(etc\.?|…|\.\.\.)$/i.test(token)) { ouverte = true; continue; }
          const v = normalizeDpfToken(token);
          if (v && !values.includes(v)) values.push(v);
        }
        if (!values.length) continue;
        const entry = { identifiant, valeurs: values.join(', '), source: 'DPF' };
        if (ouverte) entry.ouverte = true;
        lists.push(entry);
      }
    }
    return { lists, abbreviations, ignored };
  }

  function formatDpfSection(catalogue) {
    const lists = ((catalogue && catalogue.lists) || []).filter(l => l && l.identifiant && l.valeurs);
    const abbreviations = ((catalogue && catalogue.abbreviations) || []).filter(a => a && a.code && a.sens);
    const rules = ((catalogue && catalogue.rules) || []).filter(r => r && (r.code || r.description));
    if (!lists.length && !abbreviations.length && !rules.length) return '';
    let out = DPF_SECTION_HEADER + ' (vocabulaire contrôlé — à RÉUTILISER):\n' +
      "- Quand une liste ci-dessous correspond au sens de la question, la réutiliser telle quelle (même identifiant, mêmes valeurs) au lieu d'en inventer une nouvelle.\n" +
      '- pf_modalites garde TOUJOURS la forme Identifiant_=[valeur1,valeur2,…] (ex. Combustible_Cuisson_=[Bois,Charbon,Gaz,Electricite,Kerosene,Mazout,0]).\n' +
      "- Séparer les valeurs par ',' (choix unique, *1) ou '|' (choix multiple) selon la question ; \"0\" = option Aucun/Autre du DPF, à garder tel quel (ne pas le remplacer par Autre).\n" +
      '- (ouverte) = liste incomplète dans le DPF : ne la compléter qu\'avec les modalités citées dans le libellé.\n';
    lists.forEach(l => {
      out += '- ' + l.identifiant + ' = [' + splitListValues(l.valeurs).join(', ') + ']' + (l.ouverte ? ' (ouverte)' : '') + '\n';
    });
    if (abbreviations.length) {
      out += '\nABRÉVIATIONS STANDARD DU DPF (forme courte à employer dans les radicaux et déterminants, ex. SS__Couverture__Assurance__C):\n';
      abbreviations.forEach(a => { out += '- ' + a.code + ' = ' + a.sens + '\n'; });
    }
    if (rules.length) {
      out += '\nEXTENSIONS DE GRAMMAIRE PERSONNALISÉES (Section J):\n';
      rules.forEach(r => {
        out += '- ' + (r.code || '') + ' → ' + (r.description || '') + (r.exemple ? ' | Exemple: ' + r.exemple : '') + '\n';
      });
    }
    return out;
  }

  // Choix dont pf_modalites n'a pas la forme « Liste_=[…] » (ex. « Bois,
  // Charbon, 0 ») : sans elle, les générateurs XLSForm ne trouvent aucune
  // liste et produisent un Oui/Non. On la reconstruit avec le nom de liste
  // du code (!1*1Liste_) et les valeurs données, à défaut celles du catalogue.
  function canonicalListModalites(pfQuestion, pfModalites, lists) {
    const mod = String(pfModalites || '');
    if (/\w+_\s*=\s*\[/.test(mod) || classifyCode(pfQuestion).kind !== 'select') return mod;
    const { codePart, constraintPart } = splitCode(pfQuestion);
    const name = (constraintPart.match(/^\s*\d*\s*\*\s*\d*\s*([A-Za-z][A-Za-z0-9_]*_)\s*$/) || [])[1];
    if (!name || /^Admin_/i.test(name)) return mod;
    let values = /[,|]/.test(mod) ? splitListValues(mod) : [];
    if (!values.length) {
      const entry = (lists || []).find(l => dpfListKey(l.identifiant) === dpfListKey(name));
      if (!entry) return mod;
      values = splitListValues(entry.valeurs);
    }
    const single = isSingleChoice(parseMultiplicity(constraintPart));
    const sep = mod.includes('|') || codePart.endsWith('__SRC') || !single ? '|' : ',';
    return name + '=[' + values.join(sep) + ']';
  }

  function insertBeforeInstructions(prompt, text) {
    const pos = prompt.indexOf('\nINSTRUCTIONS:');
    return pos < 0 || !text ? prompt : prompt.slice(0, pos) + text + prompt.slice(pos);
  }

  // Valeurs par défaut : DPF officiel + listes de Studio sans équivalent DPF
  // (source "Studio"). Remplaçable à tout moment par l'import d'un DPF plus récent.
  // Généré depuis « Dictionnaire des Propriete Fonctionnelles -genesis-FWD version finale29102026.xlsx » (feuille DPF_lists_Abreviations).
  // Coquilles du DPF corrigées le 02/11/2026 (Infifférent, Fosse_Septique, Alimemtation, 0Ativité_Sportive, Enterrée s) : voir scripts/clean-dpf.js.
  // Décision du 03/11/2026 : le « 0 » final de chaque liste « DPF » est le symbole générique du DPF pour
  // « valeur de repli, à adapter » — jamais une valeur à écrire telle quelle dans une codification réelle.
  // Aucun exemple de ce fichier ne reproduit « 0 » littéralement : c'est toujours un mot réel (Autre,
  // Ne_Sait_Pas…) choisi d'après la question elle-même, jamais ajouté d'office (règle ci-dessus, « NE JAMAIS
  // ajouter "Autre", "Ne_Sait_Pas", "0"… »). Trilean_=[OUI,NON,0] (DPF) et les exemples de __C!trilean en
  // « Oui | Non | Ne_Sait_Pas » ne sont donc pas deux conventions concurrentes : la même règle, à deux niveaux.
  const DEFAULT_DPF_CATALOGUE = {
    lists: [
      { identifiant: "Acces_soins_Obstacles_", valeurs: "Financier, Distance, Qualite, Information, 0", source: "DPF" },
      { identifiant: "Appreciation_", valeurs: "Excellente, Tres_Bonne, Bonne, Acceptable, Mauvaise, Tres_Mauvaise, 0", source: "DPF" },
      { identifiant: "Attentes_Vs_SS_", valeurs: "Accueil, Confidentialite, Disponibilite, Ecoute, 0", source: "DPF" },
      { identifiant: "Boolean_", valeurs: "OUI, NON", source: "DPF" },
      { identifiant: "Cite_Changements_Structurels_", valeurs: "Habitations_Plus, Habitations_Moins, Circulation_Plus, Circulation_Moins, Pollution_Plus, Pollution_Moins, Acces_Services_Meilleur, Acces_Services_Degrade, 0", source: "DPF" },
      { identifiant: "Combustible_Cuisson_", valeurs: "Bois, Charbon, Gaz, Electricite, Kerosene, Mazout, 0", source: "DPF" },
      { identifiant: "Degre_", valeurs: "Considerablement, Considerable, Sensiblement, Moyennement, Moyen, Indifferent, Peu, Faible, Tres_Peu, Tres_Faible, Pas_du_Tout, Inverse", source: "DPF" },
      { identifiant: "Gradation_", valeurs: "Considerablement, Considerable, Sensiblement, Moyennement, Moyen, Indifferent, Peu, Faible, Tres_Peu, Tres_Faible, Pas_du_Tout, Inverse", source: "DPF" },
      { identifiant: "Depot_Ordures_Menageres_", valeurs: "Ramassage, Depot_Riverain, Brulees, Enterrees, Jetees_Riviere, 0", source: "DPF" },
      { identifiant: "ES_Problemes_", valeurs: "Manque_de_personnel, Manque_de_medicaments, Longues_attentes, Cout_eleve, Mauvais_accueil, Insalubrite, 0", source: "DPF" },
      { identifiant: "Frequence_", valeurs: "Permanent, Quotidien, Hebdomadaire, Mensuel, Annuel, Occasionnel, Occasionnel_D, Occasionnel_W, Occasionnel_M, Occasionnel_Y, 0", source: "DPF" },
      { identifiant: "Fumer_Vapoter_Effet_Bebe_", valeurs: "Irritabilite, Trouble_Digestif, Colique, Vomissement, Trouble_Sommeil, Augmentation_Risque_MS, Affaiblissement_Immunite, Infection_Respiratoire, Retard_Croissance_IU, Changement_Gout_Lait, Probleme_Respiratoire_Otite, 0", source: "DPF" },
      { identifiant: "Fumer_Vapoter_Effet_Fertilite_", valeurs: "Grossesse_Extra_Uterine, Diminution_Ovocyte, Alteration_hormonale, Menopause_Precoce, Dyskinesie_Ciliaire, Delai_Conception_allonge, Risque_Infertilite_Accru, Fausse_Couche, Diminution_Chances_Succes_PMA, 0", source: "DPF" },
      { identifiant: "Fumer_Vapoter_Effet_Foetus_", valeurs: "Faible_Poids_Naissance, Retard_Croissance, Naissance_Premature, Risque_Mort_Foetale_Accru, Syndrome_Mort_Subite_Nourrisson, Complication_Placentaire, Rupture_Membranes, Trouble_Apprentissage_Langage, 0", source: "DPF" },
      { identifiant: "Gestion_Dechets_", valeurs: "Ramassage_Municipal, Incineration, Enfouillage, a_l_Eau, Compost, Collecte_informelle, 0", source: "DPF" },
      { identifiant: "Impact_", valeurs: "Positif, Negatif, Aucun, 0", source: "DPF" },
      { identifiant: "Affecte_Sante_", valeurs: "Maladies, Accidents, Pollution, Nuisance, Alimentation, 0Activite_Sportive", source: "DPF", ouverte: true },
      { identifiant: "Institution_", valeurs: "Municipalite, Centre_Sante, ONG, Communaute, 0", source: "DPF" },
      { identifiant: "Localisation_Urbaine_", valeurs: "Urbain, Periurbain, Centre_Ville, Peripherie, Rurale, Campement, 0", source: "DPF" },
      { identifiant: "Materiaux_Construction_", valeurs: "Parpaing_Beton, Bois, Terre, Metal, Chaume, Tole, 0", source: "DPF" },
      { identifiant: "Method_Elimination_Dechet_Biomed_", valeurs: "Incineration, Enfouissement_Securise, Collecte_Specialisee, Traitement_Centrale, 0", source: "DPF" },
      { identifiant: "Methode_Pretraitement_Eau_", valeurs: "Ebullition, Filtration, Chloration, Traitement_Solaire, Autre, 0", source: "DPF" },
      { identifiant: "Moyen_Deplacement_", valeurs: "Marche, Velo, Moto, Bus, Voiture, Train, Avion, 0", source: "DPF" },
      { identifiant: "Niveau_Instruction_", valeurs: "PRIMAIRE, SECONDAIRE, SUPERIEUR, 0", source: "DPF" },
      { identifiant: "Occurrence_", valeurs: "Toujours, Parfois, Rarement, Jamais, 0", source: "DPF" },
      { identifiant: "Outils_Sensibilisation_", valeurs: "Media, Famille, Amis, ES", source: "DPF", ouverte: true },
      { identifiant: "Periode_Annee_", valeurs: "Janvier, Fevrier, Decembre, Saison_Pluie, Saison_Seche, Harmattan, Trimestre1, Trimestre3", source: "DPF", ouverte: true },
      { identifiant: "Pretraitement_Eau_", valeurs: "Ebullition, Filtration, Chloration, Traitement_solaire, 0", source: "DPF" },
      { identifiant: "Qualite_Occupation_Logement_", valeurs: "Proprietaire, Locataire, Usufruitier, Viager, Gratuite, Resquilleur, Squatteur, 0", source: "DPF" },
      { identifiant: "Religion_", valeurs: "Chretienne, Musulmane, Traditionnelle, 0", source: "DPF" },
      { identifiant: "Securite_Routiere_", valeurs: "Accidents_Frequents, Trottoire_Absence, Vitesse_Exces, Signalisation_Mauvaise, Aucun, 0", source: "DPF" },
      { identifiant: "Services_Publics_", valeurs: "Gestion_Dechets, Acces_Eau_Potable, Eclairage_Public, Amenagement_Route, Hygiene_Alimentaire, Centre_Sante, Equipement_Sportif, Ecole, Commerce, 0", source: "DPF" },
      { identifiant: "Sexe_", valeurs: "Masculin, Feminin, Autre, 0", source: "DPF" },
      { identifiant: "Src_Eau_Menage_", valeurs: "Reseau_Public, Puit, Forage, Source, Camion_Citerne, Eau_Pluie, Eau_Embouteille, 0", source: "DPF" },
      { identifiant: "Src_Eau_Potable_", valeurs: "Reseau_Public, Puit, Forage, Source, Camion_Citerne, Eau_Pluie, Eau_Embouteille, 0", source: "DPF" },
      { identifiant: "Src_Info_Sante_", valeurs: "Personnel_Sante, Media, Reseaux_Sociaux, Entourage, 0", source: "DPF" },
      { identifiant: "Statut_Matrimonial_", valeurs: "Celibataire, Mariee, Divorcee, Veuve, Concubinage, 0", source: "DPF" },
      { identifiant: "Statut_Urbain_", valeurs: "Urbain, Periurbain, Rural, Campement, 0", source: "DPF" },
      { identifiant: "Systeme_Defecation_", valeurs: "Reseau_Collectif, Fosse_Septique, Latrine_Simple, A_Ciel_ouvert, Aucun, 0", source: "DPF" },
      { identifiant: "Tranche_Revenus_M_Milliers_", valeurs: "10000_100000, 100000_200000, 200000_400000, 500000", source: "DPF" },
      { identifiant: "Trilean_", valeurs: "OUI, NON, 0", source: "DPF" },
      { identifiant: "Type_Allaitement_", valeurs: "Naturel, Artificiel, Mixte", source: "DPF" },
      { identifiant: "Type_ES_", valeurs: "Centre_Sante, CS_Ref, Hopital, Clinique_Privee, Pharmacie, Tradipraticien, 0", source: "DPF" },
      { identifiant: "Type_Etablissement_Sanitaire_", valeurs: "Centre_de_sante, CSRef, Hopital, Clinique_privee, Poste_de_sante, Pharmacie, Autre, 0", source: "DPF" },
      { identifiant: "Type_Evacuation_Eaux_Usees_", valeurs: "Reseau_collectif, Caniveaux, Drainage, Champ_Infiltration, Ciel_Ouvert, 0", source: "DPF" },
      { identifiant: "Type_Latrine_", valeurs: "Latrine_Amenagee, Fosse_Septique, Latrine_partage, Latrine_Simple, 0", source: "DPF" },
      { identifiant: "Type_Logement_", valeurs: "Maison, Appartement, Case, Immeuble_Collectif, 0", source: "DPF" },
      { identifiant: "Type_Savon_", valeurs: "Savon_solide, Savon_liquide, Detergent, Gel_Alcoolique, 0", source: "DPF" },
      { identifiant: "Type_Toiture_", valeurs: "Tole, Tuile, Chaume, Beton, 0", source: "DPF" },
      { identifiant: "Niveau_", valeurs: "Eleve, Moyen, Faible", source: "Studio" },
      { identifiant: "Motivation_", valeurs: "Très_Motivée, Peu_Motivée, Pas_Motivée", source: "Studio" },
      { identifiant: "Dangereux_", valeurs: "Très_dangereux, Dangereux, Peu_dangereux, Pas_dangereux", source: "Studio" },
      // Instruction_ (ex-liste Studio) retirée le 03/11/2026 : faisait doublon avec Niveau_Instruction_
      // (DPF, ci-dessus) pour le même concept — une seule liste canonique désormais, celle du DPF.
      { identifiant: "Secteur_Activite_", valeurs: "Public, Privé, Informel, Autre", source: "Studio" },
      // Source_Info_Sante_ (ex-liste Studio) retirée le 2026-11-03 : même signification que Src_Info_Sante_
      // (DPF, ci-dessus) — décision de l'utilisateur. La valeur « Famille » qu'elle ajoutait n'est pas dans
      // le DPF ; retirée des exemples pour rester cohérent avec le contrôle de vocabulaire de l'audit.
      { identifiant: "Zone_Residence_", valeurs: "Urbain, Rural, Périurbain", source: "Studio" },
      { identifiant: "Allaitement_", valeurs: "Naturel, Artificiel, Mixte", source: "Studio" },
      { identifiant: "Profession_", valeurs: "Sans_emploi, Ménagère, Employée, Commerçante, Informelle/Auto_entreprise, Autre", source: "Studio" },
    ],
    abbreviations: [
      { code: "APCP", sens: "Analyse et Perception des Comportement des Populations" },
      { code: "ES", sens: "Établissement de Santé" },
      { code: "FAP", sens: "Femme en Age de Procréer" },
      { code: "FEA", sens: "Femme Enceinte & Alaitante" },
      { code: "FRQ", sens: "Frequency" },
      { code: "IISC", sens: "Interventions Intensives de Soutien Comportemental" },
      { code: "LQL", sens: "Lesquelles | Lequel | Laquelle | Quelle | Quel" },
      { code: "LST", sens: "List" },
      { code: "PEX", sens: "Par Exemple | Exemple" },
      { code: "Pt", sens: "Patiente | Patient" },
      { code: "RSC", sens: "Resource" },
      { code: "SRC", sens: "Source" },
      { code: "SS", sens: "Services de Santé" },
      { code: "STD", sens: "Standard" },
      { code: "XPQ", sens: "Expliquez | Pourquoi | Comment" },
    ],
  };

  // ── Contrôles qualité d'une question codée (avertissements) ───────────────

  const comparableValues = valeurs =>
    splitListValues(valeurs).map(v => normalizeDpfToken(v).toLowerCase()).filter(v => v && v !== '0').sort().join('|');

  function normalizeLabel(s) {
    return String(s || '').normalize('NFD').replace(/[̀-ͯ]/g, '')
      .toLowerCase().replace(/[^a-z0-9]+/g, ' ').trim();
  }

  // dpfLists : listes de source DPF, pour le contrôle du vocabulaire contrôlé.
  function codingWarnings(item, n, dpfLists) {
    const out = [];
    const q = String((item && item.pf_question) || '');
    const { codePart, constraintPart } = splitCode(q);
    const { kind, affix } = classifyCode(q);
    const warn = (anomalie, action) => out.push({ n, variable: codePart, anomalie, action });

    if (kind === 'generated') {
      warn('Variable générée __G sans précision : Kobo ne peut pas savoir laquelle produire',
        'Préciser la contrainte : !DMS ou !DD (GPS), !start, !end, !today, !deviceid, !username, !phonenumber, !audit');
    }
    if (kind === 'geopoint' && affix === 'X') {
      warn('Ancienne écriture du GPS (__G__X)', 'Écrire …__G!DMS ou …__G!DD, comme le DPF (Règle 19)');
    }

    if (kind === 'select') {
      const mult = parseMultiplicity(constraintPart);
      if (mult && mult.min !== null && mult.max !== null && mult.min > mult.max) {
        warn(`Multiplicité incohérente (!${mult.min}*${mult.max}) : au moins ${mult.min} mais au plus ${mult.max} choix`,
          'Corriger N*M : le minimum N ne peut pas dépasser le maximum M');
      }
      const def = String(item.pf_modalites || '').match(/(\w+_)\s*=\s*\[([^\]]+)\]/);
      if (def) {
        const raw = def[2];
        const options = splitListValues(raw).filter(v => v !== '0');
        const min = mult ? mult.min : null;
        const explicitMultiple = mult && (mult.min >= 2 || mult.max >= 2);
        const pipe = raw.includes('|');
        if (isSingleChoice(mult) && pipe) {
          warn('Choix unique (1*1) mais modalités séparées par « | » (cumulables)',
            'Séparer par « , » pour un choix unique, ou écrire !1* pour un choix multiple');
        } else if (!isSingleChoice(mult) && !pipe && options.length > 1) {
          warn(!explicitMultiple && !codePart.endsWith('__SRC')
            ? 'Choix multiple (!1*) mais modalités séparées par « , » (exclusives) : généré en choix unique'
            : 'Choix multiple mais modalités séparées par « , » (exclusives)',
            'Séparer par « | » pour un choix multiple, ou écrire !1*1 pour un choix unique');
        }
        if (min >= 2 && options.length < min) {
          warn(`Au moins ${min} choix demandés mais seulement ${options.length} modalité(s)`,
            `Réduire la multiplicité ou compléter la liste ${def[1]}`);
        }
        const listName = def[1];
        const values = comparableValues(raw);
        const same = (dpfLists || []).find(l => dpfListKey(l.identifiant) === dpfListKey(listName));
        if (same) {
          if (!same.ouverte && comparableValues(same.valeurs) !== values) {
            warn(`Liste « ${listName} » différente de celle du DPF (${splitListValues(same.valeurs).join(', ')})`,
              'Reprendre les valeurs du DPF, ou renommer la liste si le sens diffère');
          }
        } else if (options.length >= 2) {
          const twin = (dpfLists || []).find(l => comparableValues(l.valeurs) === values);
          if (twin) {
            warn(`Mêmes modalités que la liste du DPF « ${twin.identifiant} »`,
              `Réutiliser l'identifiant ${twin.identifiant} (vocabulaire contrôlé)`);
          }
        }
      }
    }

    if (kind === 'integer' || kind === 'decimal' || kind === 'text') {
      const label = normalizeLabel(item.libelle);
      if (/\bnumero\b.*\b(telephone|portable|mobile|whatsapp|cellulaire)\b|\b(telephone|whatsapp) (du|de|des)\b/.test(label)) {
        warn('Numéro de téléphone non codé __Z!1*Tel',
          'Coder __Z!1*Tel (texte validé par regex) — jamais __1N ni __Z!1*Expression');
      }
    }
    return out;
  }

  // ── Factum : identifiant universel d'une Étude ────────────────────────────
  // <entête>__<juridiction>__<n>C<m>_<sujet>__<AAAAMMJJ>__<domaine>, d'après le
  // rapport final SPAD-CIV (2025) et les Factums du DPF-genesis. Même règle que
  // analyzer/modules/factum.py : les deux doivent rester alignées.

  const FACTUM_EXAMPLE = 'PGT14_OS2_RC2_2__CIV_MS__1C1_Etude_CAP_Personnel_Sante_PEC_Tabac__20250900__ES';
  const FACTUM_PART = '[A-Za-z0-9]+(?:_[A-Za-z0-9]+)*';
  const FACTUM_RE = new RegExp(`^(${FACTUM_PART})__(${FACTUM_PART})__(\\d+)C(\\d+)_(${FACTUM_PART}?)(__|_)(\\d{8})__(${FACTUM_PART})$`);
  const FACTUM_DOMAINS = { ES: 'Établissement de santé', ESP: 'Établissement scolaire / public', Menage: 'Ménage', Communaute: 'Communauté' };

  const factumPart = s => String(s || '').normalize('NFD').replace(/[̀-ͯ]/g, '')
    .replace(/[^A-Za-z0-9]+/g, '_').replace(/^_+|_+$/g, '');

  function factumDate(s) {
    let d = String(s || '').replace(/\D/g, '');
    if (d.length === 6) d += '00';
    return d;
  }

  function buildFactum({ entete, juridiction, n, m, sujet, date, domaine }) {
    return `${factumPart(entete)}__${factumPart(juridiction)}__${parseInt(n, 10) || 1}C${parseInt(m, 10) || 1}_`
      + `${factumPart(sujet)}__${factumDate(date)}__${factumPart(domaine)}`;
  }

  // { valid, errors, warnings, parts, normalized } — les avertissements
  // n'empêchent pas d'utiliser le Factum.
  function parseFactum(factum) {
    const s = String(factum || '').trim();
    const res = { valid: false, errors: [], warnings: [], parts: {}, normalized: s };
    if (!s) { res.errors.push('Factum vide.'); return res; }
    const bad = [...new Set(s.replace(/[A-Za-z0-9_]/g, ''))].sort();
    if (bad.length) {
      res.errors.push(`Caractères interdits : ${bad.map(c => (c === ' ' ? 'espace' : `'${c}'`)).join(' ')} (lettres sans accent, chiffres et « _ » uniquement).`);
      return res;
    }
    const m = s.match(FACTUM_RE);
    if (!m) {
      res.errors.push(`Structure attendue : Entête__Juridiction__nCm_Sujet__AAAAMMJJ__Domaine (exemple : ${FACTUM_EXAMPLE}).`);
      return res;
    }
    const [, entete, juridiction, nRaw, mRaw, sujet, sep, date, domaine] = m;
    const n = parseInt(nRaw, 10), total = parseInt(mRaw, 10);
    if (n < 1 || total < 1 || n > total) res.errors.push(`Collecte « ${n}C${total} » : n doit être compris entre 1 et m.`);
    const year = +date.slice(0, 4), month = +date.slice(4, 6), day = +date.slice(6);
    if (year < 1900 || year > 2100 || month < 1 || month > 12 || day > 31) {
      res.errors.push(`Date de référence « ${date} » invalide (AAAAMMJJ, JJ = 00 si le jour n'est pas fixé).`);
    } else if (day && new Date(Date.UTC(year, month - 1, day)).getUTCDate() !== day) {
      res.errors.push(`Date de référence « ${date} » inexistante.`);
    }
    if (!sujet) res.errors.push("Sujet de l'étude manquant.");
    if (sep === '_') res.warnings.push('Séparateur « __ » attendu avant la date, comme dans le DPF.');
    if (!/^[A-Z]{3}(_|$)/.test(juridiction)) res.warnings.push(`Juridiction « ${juridiction} » : le pays devrait être un code à 3 lettres majuscules (CIV, COG…).`);
    if (!/^PGT\d+_OS\d+_RC\d+/.test(entete)) res.warnings.push(`Entête « ${entete} » inhabituel (forme attendue : PGT14_OS2_RC2_2).`);
    res.parts = {
      entete, juridiction, collecte: n, collectes: total, sujet, date, domaine,
      date_lisible: day ? `${date.slice(6)}/${date.slice(4, 6)}/${date.slice(0, 4)}` : `${date.slice(4, 6)}/${date.slice(0, 4)}`,
      domaine_lisible: FACTUM_DOMAINS[domaine] || domaine,
      sujet_lisible: sujet.replace(/_/g, ' '),
    };
    res.normalized = `${entete}__${juridiction}__${n}C${total}_${sujet}__${date}__${domaine}`;
    res.valid = !res.errors.length;
    return res;
  }

  // ── Transcode : code court d'une variable ─────────────────────────────────
  // « Concepts & Fonctionnalités », Fig-21 : 3 premières lettres de chaque
  // particule alphabétique, numériques et séparateurs conservés. En cas
  // d'homonymie, la particule la plus fréquente garde ses 3 lettres (« usage
  // le plus courant ») et les autres prennent la 4e lettre ou la suivante
  // (LOUTETE → LOT). Les sigles d'un code en casse mixte (VIH, PEC, WASH) et
  // l'affixe (__X, __1Y) restent entiers ; la directive (après « ! ») ne fait
  // pas partie du code.

  const asciiUpper = s => String(s || '').normalize('NFD').replace(/[̀-ͯ]/g, '').toUpperCase();
  // Dans un code tout en majuscules (BRAZZAVILLE__DJIRI), rien n'est un sigle.
  const isSigle = (t, code) => /[a-z]/.test(code) && /^[A-Z][A-Z0-9]{1,4}$/.test(t);

  function codeTokens(code) {
    const codePart = String(code || '').split('!')[0];
    let cut = codePart.lastIndexOf('__');
    if (cut > 0 && codePart.length - cut - 2 > 3) cut = -1;   // dernier segment trop long : pas un affixe
    const body = cut > 0 ? codePart.slice(0, cut) : codePart;
    const affix = cut > 0 ? codePart.slice(cut) : '';
    return { tokens: body.split(/(_+)/).filter(Boolean), affix };
  }

  const isParticle = (t, code) => /[A-Za-z]/.test(t) && !isSigle(t, code) && asciiUpper(t).length > 3;

  // Map code → transcode, homonymies résolues sur l'ensemble des codes.
  // overrides : { code: transcode } fixés par le Comité DPF (ex. BZV).
  function buildTranscodes(codes, overrides) {
    const freq = new Map();
    for (const code of codes) {
      for (const t of codeTokens(code).tokens) {
        if (isParticle(t, code)) { const p = asciiUpper(t); freq.set(p, (freq.get(p) || 0) + 1); }
      }
    }
    const short = new Map(), taken = new Map();
    const ordered = [...freq.keys()].sort((a, b) => (freq.get(b) - freq.get(a)) || a.localeCompare(b));
    for (const p of ordered) {
      let pick = null;
      for (let k = 2; k < p.length && !pick; k++) {
        const cand = p.slice(0, 2) + p[k];
        if (/^[A-Z0-9]{3}$/.test(cand) && !taken.has(cand)) pick = cand;
      }
      if (!pick) { let i = 2; while (taken.has(p.slice(0, 3) + i)) i++; pick = p.slice(0, 3) + i; }
      taken.set(pick, p);
      short.set(p, pick);
    }
    const out = new Map();
    for (const code of codes) {
      if (overrides && overrides[code]) { out.set(code, overrides[code]); continue; }
      const { tokens, affix } = codeTokens(code);
      out.set(code, tokens.map(t => {
        if (/^_+$/.test(t) || /^\d+$/.test(t) || isSigle(t, code)) return t;
        const u = asciiUpper(t).replace(/[^A-Z0-9]/g, '');
        return u.length <= 3 ? u : short.get(u) || u.slice(0, 3);
      }).join('') + affix);
    }
    return out;
  }

  const transcode = code => buildTranscodes([code]).get(code);

  return {
    GRAMMAR_VERSION,
    SYSTEM_PROMPT,
    FACTUM_EXAMPLE,
    FACTUM_DOMAINS,
    buildFactum,
    parseFactum,
    buildTranscodes,
    transcode,
    splitCode,
    classifyCode,
    parseMultiplicity,
    multiplicityConstraint,
    GEOPOINT_PARAMETERS,
    selectCardinality,
    parseRange,
    rangeConstraint,
    isPhoneConstraint,
    PHONE_CONSTRAINT,
    trileanChoices,
    DPF_SECTION_HEADER,
    DEFAULT_DPF_CATALOGUE,
    normalizeDpfToken,
    dpfListKey,
    splitListValues,
    excelCellText,
    parseDpfCatalogue,
    formatDpfSection,
    canonicalListModalites,
    insertBeforeInstructions,
    codingWarnings,
  };
});
