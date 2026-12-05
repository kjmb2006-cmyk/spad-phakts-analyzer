#!/usr/bin/env node
// ─────────────────────────────────────────────────────────────────────────────
//  Garde-fou des dépendances d'exceljs (utilisé par le serveur pour lire un Excel et par
//  les scripts de nettoyage du DPF). Appelé par tests/dependencies.test.js et par
//  scripts/audit-prod.sh. Code de sortie 0 = tout est bon.
//
//  Pourquoi : « minimatch < 11.0.1 » est signalé par npm audit (déni de service sur des
//  motifs forgés). Aucune version de glob/archiver/exceljs n'embarque encore la 11, donc
//  package.json l'impose partout via « overrides » (champ racine, PAS nichée sous "exceljs" —
//  constaté le 03/11/2026 : `npm ci` sous npm 10.9.8, la version du VPS, refuse une override
//  nichée à 3-4 niveaux de profondeur — « Invalid: lock file's minimatch@11.0.4 does not
//  satisfy minimatch@3.1.5 » — alors que la même override posée à la racine fonctionne
//  identiquement sous npm 10.9.8 ET 11.8.0, le poste où le verrou est généré ; reproduit et
//  vérifié dans les deux sens avant de corriger). Ce script vérifie (1) que la version imposée
//  est bien celle qui est chargée, (2) que tout ce qu'exceljs fait réellement fonctionne :
//  lire, écrire, zipper avec motifs. Si une mise à jour d'exceljs/archiver se met un jour à
//  appeler glob@7 (jamais le cas aujourd'hui), ce contrôle échoue.
//
//  N'exécute aucun programme externe (pas de `unzip`, rien qui suppose un outil précis
//  installé sur l'hôte) : constaté le 03/11/2026, le VPS de production n'a pas `unzip` — la
//  lecture du zip de test passe par `unzipper`, déjà une dépendance directe d'exceljs (qui
//  l'utilise lui-même pour LIRE un .xlsx, qui est un zip), donc garantie présente partout.
//
//  scripts/deploy-lws.sh utilise `npm ci` (jamais `npm install`, qui peut laisser un paquet
//  imbriqué d'une install précédente et réécrire package-lock.json au passage) et réécrit
//  package.json/package-lock.json avec le contenu exact de HEAD juste avant, pour ne jamais
//  installer depuis un verrou resté sale sur le disque du serveur par un ancien déploiement.
//
//  2026-12-05 : overrides ajoutés pour glob (^14.0.6), zip-stream (^7.0.5) et rimraf (^6.1.4)
//  — 3 vulnérabilités npm modérées (archiver-utils/glob, zip-stream, rimraf, toutes atteintes
//  via exceljs). Contrairement à minimatch ci-dessus, ce saut casse RÉELLEMENT le paquet brut
//  `archiver` : zip-stream@7 a changé la forme de son export (archiver@5.3.2 fait
//  `new (require('zip-stream'))(options)`, qui échoue maintenant avec « engine is not a
//  constructor »), et readdir-glob (glob@7 only) plante pareillement avec glob@14. Vérifié que
//  ça n'affecte PAS cette appli : grep sur tout le dépôt (api/, scripts/, analyzer/) ne trouve
//  aucun `require('archiver')` ni usage de `ExcelJS.stream.xlsx.WorkbookWriter` (seule
//  fonctionnalité d'exceljs qui passe par archiver — vu dans
//  node_modules/exceljs/lib/stream/xlsx/workbook-writer.js) ; partout ailleurs c'est
//  `new ExcelJS.Workbook()` (writeBuffer/writeFile/load/readFile), qui n'en a jamais eu besoin
//  — confirmé par les 2 tests exceljs ci-dessous, qui passent toujours. D'où le retrait du test
//  « archiver : zip avec motifs glob et directory() » qui suit : il exerçait `archiver` à nu,
//  une fonctionnalité que cette appli n'utilise pas et qui est désormais cassée par construction
//  — si un jour le code se met à utiliser WorkbookWriter ou `archiver` directement, il faudra
//  revalider (et probablement aussi mettre à jour `archiver` vers une version compatible
//  zip-stream@7, si elle existe).
// ─────────────────────────────────────────────────────────────────────────────
const path = require('path');
const fs = require('fs');
const os = require('os');

const ROOT = path.join(__dirname, '..');
const dirOf = (name, from) => path.dirname(require.resolve(name + '/package.json', { paths: [from] }));
const versionOf = dir => JSON.parse(fs.readFileSync(path.join(dir, 'package.json'), 'utf8')).version;
const atLeast = (v, min) => {
  const a = v.split('.').map(Number), b = min.split('.').map(Number);
  for (let i = 0; i < 3; i++) { if ((a[i] || 0) !== (b[i] || 0)) return (a[i] || 0) > (b[i] || 0); }
  return true;
};

const results = [];
const check = async (name, fn) => {
  try { results.push({ ok: true, name, detail: (await fn()) || '' }); }
  catch (e) { results.push({ ok: false, name, detail: String(e && e.message || e).slice(0, 160) }); }
};

(async () => {
  const exceljsDir = dirOf('exceljs', ROOT);
  const archiverDir = dirOf('archiver', exceljsDir);

  await check('minimatch ≥ 11.0.1 chargé par readdir-glob (zip avec motifs)', () => {
    const v = versionOf(dirOf('minimatch', dirOf('readdir-glob', archiverDir)));
    if (!atLeast(v, '11.0.1')) throw new Error('minimatch ' + v);
    return v;
  });
  await check('minimatch ≥ 11.0.1 chargé par archiver-utils → glob', () => {
    const utils = dirOf('archiver-utils', archiverDir);
    const v = versionOf(dirOf('minimatch', dirOf('glob', utils)));
    if (!atLeast(v, '11.0.1')) throw new Error('minimatch ' + v);
    return v;
  });

  const ExcelJS = require(exceljsDir);
  await check('exceljs : écriture mémoire puis relecture', async () => {
    const wb = new ExcelJS.Workbook();
    const ws = wb.addWorksheet('survey');
    ws.addRow(['type', 'name']); ws.addRow(['text', 'Nom__Z']);
    const buf = await wb.xlsx.writeBuffer();
    const back = new ExcelJS.Workbook();
    await back.xlsx.load(buf);
    if (back.getWorksheet('survey').getRow(2).getCell(2).value !== 'Nom__Z') throw new Error('valeur relue différente');
  });
  await check('exceljs : writeFile puis readFile (chemin du serveur)', async () => {
    const f = path.join(os.tmpdir(), 'check-deps-' + process.pid + '.xlsx');
    const wb = new ExcelJS.Workbook();
    const ws = wb.addWorksheet('Q');
    ws.addRow(['Libellé', 'PF/Question']); ws.addRow(['Âge ?', 'Age__1Y!0<N<120']);
    await wb.xlsx.writeFile(f);
    const back = new ExcelJS.Workbook();
    await back.xlsx.readFile(f);
    fs.unlinkSync(f);
    if (back.getWorksheet('Q').getRow(2).getCell(2).value !== 'Age__1Y!0<N<120') throw new Error('valeur relue différente');
  });
  // Pas de test « archiver(...) brut, .glob()/.directory() » ici : retiré le 2026-12-05 avec
  // l'override zip-stream@^7.0.5 (qui change la forme de l'export de zip-stream — voir
  // commentaire d'en-tête) — cette app n'appelle jamais `archiver` directement ni
  // ExcelJS.stream.xlsx.WorkbookWriter, donc rien ici ne l'aurait réellement couvert.

  const bad = results.filter(r => !r.ok);
  results.forEach(r => { if (!r.ok || process.argv.includes('-v')) console.log((r.ok ? '✓ ' : '✗ ') + r.name + (r.detail ? ' — ' + r.detail : '')); });
  process.exit(bad.length ? 1 : 0);
})().catch(e => { console.error('✗ ' + e.message); process.exit(1); });
