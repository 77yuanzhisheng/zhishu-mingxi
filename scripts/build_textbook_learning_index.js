// Export IDs, titles and exercise levels from the deployed textbook data directory.
const { createHash } = require('node:crypto');
const { readFileSync, readdirSync } = require('node:fs');
const { join } = require('node:path');
const { createContext, runInContext } = require('node:vm');

const dataDirectory = process.argv[2];
if (!dataDirectory) {
  throw new Error('Usage: node scripts/build_textbook_learning_index.js /path/to/textbook/data');
}

const sourceFiles = readdirSync(dataDirectory)
  .filter(name => /^kg-(structure|content)-\d+\.js$/.test(name))
  .sort();
const chapterFiles = sourceFiles.filter(name => name.startsWith('kg-structure-'));
if (!chapterFiles.length || chapterFiles.some(name => !sourceFiles.includes(name.replace('structure', 'content')))
  || sourceFiles.length !== 2 * chapterFiles.length) {
  throw new Error('Textbook structure and content files are incomplete');
}

const sourceHash = createHash('sha256');
const context = createContext({ window: {} });
for (const filename of sourceFiles) {
  const source = readFileSync(join(dataDirectory, filename), 'utf8');
  sourceHash.update(filename).update('\0').update(source).update('\0');
  runInContext(source, context, { filename, timeout: 1000 });
}

const { KG_DATA, KG_CONTENT } = context.window;
const chapters = KG_DATA.chapters.map(chapter => ({
  id: chapter.id,
  title: chapter.title,
  sections: chapter.sections.map(section => ({
    id: section.id,
    title: section.title,
    kps: section.kps.map(kp => ({
      id: kp.id,
      title: kp.title,
      points: (kp.points || []).map(({ id, title }) => ({ id, title })),
    })),
    exercises: (KG_CONTENT[section.id]?.questions || []).map((question, index) => ({
      position: index + 1,
      point_id: question.pointId || null,
      level: question.level || null,
    })),
  })),
}));

process.stdout.write(JSON.stringify({ source_sha256: sourceHash.digest('hex'), chapters }, null, 2) + '\n');
