/**
 * מצייר מספר (ברירת מחדל: 024019507) במרכז המיקום — משבצת "מקורי" / שורת "טופס זה:".
 *
 * שימוש:
 *   node scripts/mark-tofes161-original-check.mjs [קלט.pdf] [פלט.pdf]
 *
 * קואורדינטות PDF: רגל שמאלית תחתונה, Y עולה למעלה.
 * לירידה בדף (למטה) — הקטנת MARK_CY.
 *
 *   set MARK_CX=380
 *   set MARK_CY=698
 *   set MARK_NUMBER=024019507
 *   set MARK_FONT_SIZE=5.2
 *
 * ריווח: ערוך DEFAULT_MARK_* בקובץ (אחרי `root`), או בסביבה:
 *   set MARK_CHAR_SPACE=2.5
 *   set MARK_DIGIT_PITCH=9
 *
 * בדיקת מיקום — נקודה אדומה קטנה:
 *   set MARK_TEST=1
 *
 * מידע על הדף:
 *   node scripts/mark-tofes161-original-check.mjs --info path/to.pdf
 *
 * מיקום: DEFAULT_MARK_CX, DEFAULT_MARK_CY_FRAC (בקוד). MARK_CY הוא מוחלט בנק׳ PDF (דורס את היחס).
 * שם עברי: MARK_NAME. גופן ברירת מחדל: Noto Sans Hebrew מ־npm (@fontsource + @pdf-lib/fontkit).
 * גופן ידני: MARK_HEBREW_FONT=נתיב\\לקובץ.ttf או fonts/NotoSansHebrew-Regular.ttf
 */

import { readFileSync, writeFileSync, existsSync } from 'fs';
import { dirname, join } from 'path';
import { fileURLToPath } from 'url';
import { PDFDocument, rgb, StandardFonts } from 'pdf-lib';
import fontkitImport from '@pdf-lib/fontkit';

const fontkit = fontkitImport.default ?? fontkitImport;

const __dirname = dirname(fileURLToPath(import.meta.url));
const root = join(__dirname, '..');

/** Noto Sans Hebrew מהתלות npm (woff + fontkit) — עובד בלי Windows וללא קבצים ידניים */
const BUNDLED_NOTO_HEBREW_WOFF = join(
  root,
  'node_modules',
  '@fontsource',
  'noto-sans-hebrew',
  'files',
  'noto-sans-hebrew-hebrew-400-normal.woff',
);

/** מרכז אופקי לשדה המספר ולשם (נק׳ PDF). */
const DEFAULT_MARK_CX = 520;

/** יחס מגובה הדף ל־CY (~581 על A4=842). MARK_CY בסביבה דורס (ערך מוחלט). */
const DEFAULT_MARK_CY_FRAC = 757;

/** רווח נוסף בין ספרות (נקודות PDF). משתנה הסביבה MARK_CHAR_SPACE דורס. */
const DEFAULT_MARK_CHAR_SPACE = 4.4;

/** שם לציור (עברית — נדרש גופן TTF, ראה tryEmbedHebrewFont). */
const DEFAULT_MARK_NAME = 'חגי זך';

/** רווח בין אותיות בשם. */
const DEFAULT_NAME_CHAR_SPACE = 1;

/** הזחת שורת השם מישור המספר (נק׳ PDF; שלילי = למטה בדף). */
const DEFAULT_NAME_CY_SHIFT = -20;

/**
 * מרחק בין מרכז ספרה למרכז הבאה (משבצות קבועות).
 * 0 = כבוי. ערך חיובי = מצב pitch. MARK_DIGIT_PITCH בסביבה דורס.
 */
const DEFAULT_MARK_DIGIT_PITCH = 0;

function parseArgs(argv) {
  const args = argv.slice(2);
  if (args[0] === '--info') {
    return { mode: 'info', input: args[1] || join(root, '161JasonFiles', 'tofes-161-1-2.pdf') };
  }
  const input =
    args[0] || join(root, '161JasonFiles', 'tofes-161-1-2.pdf');
  const output =
    args[1] ||
    input.replace(/\.pdf$/i, '') + '-marked.pdf';
  return { mode: 'mark', input, output };
}

function numEnv(name, fallback) {
  const v = process.env[name];
  if (v === undefined || v === '') return fallback;
  const n = Number(v);
  return Number.isFinite(n) ? n : fallback;
}

function strEnv(name, fallback) {
  const v = process.env[name];
  if (v === undefined || v === '') return fallback;
  return String(v);
}

/** רק אם המשתנה מוגדר ומספר חיובי */
function optionalPositiveNumEnv(name) {
  const v = process.env[name];
  if (v === undefined || v === '') return undefined;
  const n = Number(v);
  if (!Number.isFinite(n) || n <= 0) return undefined;
  return n;
}

const black = rgb(0, 0, 0);

/**
 * גופן עברית: MARK_HEBREW_FONT, אחר כך fonts/, אחר כך Noto מ־npm (דורש registerFontkit על המסמך),
 * ואז גופני Windows.
 */
async function tryEmbedHebrewFont(doc) {
  const win = process.env.SystemRoot || process.env.WINDIR || 'C:\\Windows';
  const paths = [
    process.env.MARK_HEBREW_FONT,
    join(root, 'fonts', 'NotoSansHebrew-Regular.ttf'),
    BUNDLED_NOTO_HEBREW_WOFF,
    join(win, 'Fonts', 'arial.ttf'),
    join(win, 'Fonts', 'david.ttf'),
    join(win, 'Fonts', 'segoeui.ttf'),
  ].filter(Boolean);
  for (const p of paths) {
    try {
      if (existsSync(p)) {
        const bytes = readFileSync(p);
        try {
          return await doc.embedFont(bytes, { subset: true });
        } catch {
          return await doc.embedFont(bytes);
        }
      }
    } catch {
      /* ניסיון הבא */
    }
  }
  return null;
}

/**
 * ציור טקסט ממורכז סביב (cx, cy) — עם ריווח בין תווים או pitch למשבצות.
 * @param {import('pdf-lib').PDFPage} page
 * @param {import('pdf-lib').PDFFont} font
 * @param {string} label
 * @param {number} digitPitch מרחק בין מרכזי תווים עוקבים (משבצות בטופס)
 * @param {number} charSpace רווח נוסף אחרי כל תו (לפני הרוחב הטבעי של הבא)
 * @param {import('pdf-lib').Color} [ink]
 */
function drawSpacedText(page, font, label, fontSize, cx, cy, charSpace, digitPitch, ink = black) {
  const yText = cy - fontSize * 0.35;
  const chars = Array.from(label);
  const n = chars.length;

  if (digitPitch !== undefined) {
    for (let i = 0; i < n; i++) {
      const ch = chars[i];
      const cw = font.widthOfTextAtSize(ch, fontSize);
      const centerX = cx - ((n - 1) * digitPitch) / 2 + i * digitPitch;
      page.drawText(ch, {
        x: centerX - cw / 2,
        y: yText,
        size: fontSize,
        font,
        color: ink,
      });
    }
    return;
  }

  if (charSpace > 0) {
    let total = 0;
    for (let i = 0; i < n; i++) {
      total += font.widthOfTextAtSize(chars[i], fontSize);
      if (i < n - 1) total += charSpace;
    }
    let x = cx - total / 2;
    for (let i = 0; i < n; i++) {
      const ch = chars[i];
      const cw = font.widthOfTextAtSize(ch, fontSize);
      page.drawText(ch, {
        x,
        y: yText,
        size: fontSize,
        font,
        color: ink,
      });
      x += cw + (i < n - 1 ? charSpace : 0);
    }
    return;
  }

  const tw = font.widthOfTextAtSize(label, fontSize);
  page.drawText(label, {
    x: cx - tw / 2,
    y: yText,
    size: fontSize,
    font,
    color: ink,
  });
}

/**
 * API נוח: מגדירים טקסט, מיקום, מרווח.
 * @param {import('pdf-lib').PDFPage} page
 * @param {import('pdf-lib').PDFFont} font
 * @param {object} o
 * @param {string} o.text
 * @param {number} o.cx
 * @param {number} o.cy
 * @param {number} [o.fontSize=12]
 * @param {number} [o.charSpace=0] רווח נוסף בין תווים (מתעלם כש־digitPitch מוגדר)
 * @param {number} [o.digitPitch] מרחק מרכז־למרכז בין תווים (חיובי — מצב משבצות)
 * @param {import('pdf-lib').Color} [o.color]
 */
function drawMarkedText(page, font, o) {
  const fontSize = o.fontSize ?? 12;
  const charSpace = o.charSpace ?? 0;
  const pitchRaw = o.digitPitch;
  const digitPitch =
    pitchRaw !== undefined && pitchRaw !== null && Number(pitchRaw) > 0 && Number.isFinite(Number(pitchRaw))
      ? Number(pitchRaw)
      : undefined;
  drawSpacedText(page, font, o.text, fontSize, o.cx, o.cy, charSpace, digitPitch, o.color ?? black);
}

async function main() {
  const { mode, input, output } = parseArgs(process.argv);

  if (!existsSync(input)) {
    console.error('קובץ לא נמצא:', input);
    process.exit(1);
  }

  const pdfBytes = readFileSync(input);
  const doc = await PDFDocument.load(pdfBytes, { ignoreEncryption: true });
  doc.registerFontkit(fontkit);
  const pages = doc.getPages();
  if (pages.length === 0) {
    console.error('אין עמודים בקובץ.');
    process.exit(1);
  }

  const page0 = doc.getPage(0);
  const { width, height } = page0.getSize();
  const rot = page0.getRotation().angle;

  if (mode === 'info') {
    console.log('קובץ:', input);
    console.log('עמודים:', pages.length);
    console.log('עמוד 1 — רוחב:', width, 'גובה:', height, 'סיבוב:', rot);
    return;
  }

  if (rot !== 0) {
    console.warn('אזהרה: סיבוב עמוד', rot, '— ייתכן שתידרש התאמת קואורדינטות.');
  }

  const defaultCx = DEFAULT_MARK_CX;
  const defaultCy = DEFAULT_MARK_CY_FRAC * height;
  const cx = numEnv('MARK_CX', defaultCx);
  const cy = numEnv('MARK_CY', defaultCy);
  const label = strEnv('MARK_NUMBER', '024019507');
  const fontSize = numEnv('MARK_FONT_SIZE', 12);
  const nameText = strEnv('MARK_NAME', DEFAULT_MARK_NAME);
  const nameCharSpace = numEnv('MARK_NAME_CHAR_SPACE', DEFAULT_NAME_CHAR_SPACE);
  const nameFontSize = numEnv('MARK_NAME_FONT_SIZE', fontSize);
  const nameCy = numEnv('MARK_CY_NAME', cy + DEFAULT_NAME_CY_SHIFT);

  if (process.env.MARK_GLOW === '1') {
    page0.drawRectangle({
      x: 0,
      y: 0,
      width,
      height,
      color: rgb(1, 0.4, 0.8),
      opacity: 0.06,
    });
  }

  if (process.env.MARK_TEST === '1') {
    page0.drawCircle({
      x: cx,
      y: cy,
      size: 2.5,
      color: rgb(1, 0, 0),
      borderColor: rgb(0.5, 0, 0),
      borderWidth: 0.25,
    });
    page0.drawCircle({
      x: cx,
      y: nameCy,
      size: 2.5,
      color: rgb(0, 0.4, 1),
      borderColor: rgb(0, 0.2, 0.5),
      borderWidth: 0.25,
    });
  }

  const fontDigits = await doc.embedFont(StandardFonts.HelveticaBold);
  const fontHebrew = (await tryEmbedHebrewFont(doc)) || fontDigits;
  if (fontHebrew === fontDigits && /[\u0590-\u05FF]/.test(nameText)) {
    console.warn(
      'אין גופן עברי זמין — הרץ npm install (חבילות @fontsource/noto-sans-hebrew ו־@pdf-lib/fontkit), או הגדר MARK_HEBREW_FONT / שים TTF בתיקיית fonts/',
    );
  }

  const charSpace = numEnv('MARK_CHAR_SPACE', DEFAULT_MARK_CHAR_SPACE);
  const digitPitch =
    optionalPositiveNumEnv('MARK_DIGIT_PITCH') ??
    (DEFAULT_MARK_DIGIT_PITCH > 0 ? DEFAULT_MARK_DIGIT_PITCH : undefined);
  drawMarkedText(page0, fontDigits, {
    text: label,
    cx: 520,
    cy: 757,
    fontSize,
    charSpace,
    digitPitch,
  });
  drawMarkedText(page0, fontHebrew, {
    text: nameText,
    cx: 520,
    cy: 757,
    fontSize: nameFontSize,
    charSpace: nameCharSpace,
  });

  const outBytes = await doc.save({ useObjectStreams: false });
  writeFileSync(output, outBytes);
  console.log('נשמר:', output);
  console.log(
    'מספר:',
    label,
    '(',
    cx,
    ',',
    Number(cy.toFixed(2)),
    ')',
    digitPitch !== undefined
      ? `pitch=${digitPitch}`
      : charSpace > 0
        ? `charSpace=${charSpace}`
        : '',
    'גודל',
    fontSize,
  );
  console.log('שם:', nameText, '(', cx, ',', Number(nameCy.toFixed(2)), ') charSpace=', nameCharSpace, 'גודל', nameFontSize);
  console.log(
    'כוון: MARK_CX, MARK_CY, MARK_NUMBER, MARK_FONT_SIZE, MARK_CHAR_SPACE, MARK_DIGIT_PITCH, MARK_NAME, MARK_NAME_CHAR_SPACE, MARK_NAME_FONT_SIZE, MARK_CY_NAME, MARK_HEBREW_FONT',
  );
}

main().catch((e) => {
  console.error(e);
  process.exit(1);
});
